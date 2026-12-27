"""A plan's run takes the same reviewed edits whether it is live or has ended.

Two reviewed, approved plans are launched through `just orchestrate` on one bench
(`planning_bench`):

* **Live.** `hold` is a worker that waits for a file the journey writes, so the run's driver
  is still driving it, `hold` still running, as every edit is sent; `route` and `extra` wait
  behind it, and the `retry` supersedes `hold` itself.
* **Ended.** `flaky`'s every worker turn is lost, so it fails, its dependents are skipped, and
  the run ends with nothing driving it, as a finished plan's run does.

To each, through `just channel-reply` exactly as a manager sends them, the same four edits
that carry task prose — an `add` of a node, an `amend` of a node's criteria, a `retry` of a
node with a replacement task, and a `requeue` of a parked node carrying a new task — are sent
three times: with a task the doubled judge refuses, while the judge cannot answer, and with a
task it passes. The plan-edit hook judges each the same way in both states: the refused and
the unjudged reply exit 2 and commit nothing, the passing one applies. Then both runs are
driven to their end — the live one by releasing `hold`, the ended one by `just orchestrate
--adopt` — and every node a passing edit added or replaced is dispatched, while none a refused
or unjudged edit named exists.

Every assertion about a run's nodes says why each failed one failed, read while the run still
exists: the fixture stops the runs, and their directory goes with it.

Everything is real but the paid model: the recipes, the engine, the plan-edit hook and the
plan store run as installed in a copy of this checkout.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import design_approval
import plan_words
import pytest
from copied_clearance import node_states
from drafting import RESOLVE, STORE, design_commands, fixed_words_commands, plan_commands
from planning_bench import Bench, bench, just, mark, run, runs_of
from post_launch import said
from waits import until

from orchestrator.redaction import redact

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("edit-parity")]

#: The text the doubled judge refuses wherever a judged task carries it, and the rule.
REFUSED_TEXT = "Run the exact command `just gate` before reporting."
REFUSED_RULE = "plan_criteria_state_properties"
#: What `just channel-reply` exits with for every refusal.
REFUSED = 2
#: In the order they are sent: a live run's `retry` supersedes the worker holding it live, so
#: it goes last.
OPS = ("add", "amend", "requeue", "retry")
OUTCOMES = ("refused", "unjudged", "accepted")
#: The marker the held worker's task carries.
HOLD_MARKER = "Hold the route."
#: The most characters of one log a failure message carries.
LOG_EXCERPT_LIMIT = 4000
#: A log as a settlement's prose names it: `preserved at /…/gate-0001.log.`
NAMED_LOG = re.compile(r"/[^\s`'\"]+\.log\b")

Build = Callable[[str, str], list[dict[str, object]]]


class Sent(NamedTuple):
    """One reply: what it answered, and the run's committed edits before and after it."""

    result: subprocess.CompletedProcess[str]
    before: int
    after: int


class Walked(NamedTuple):
    """One run's edits by op and outcome, and its nodes once driven to its end; ``standing``
    is those nodes and why any failed, for an assertion to say."""

    run: str
    live_while_edited: bool
    sent: dict[str, dict[str, Sent]]
    nodes: dict[str, str]
    standing: str


class Both(NamedTuple):
    bench: Bench
    live: Walked
    ended: Walked

    def __repr__(self) -> str:
        """The runs alone: pytest prints this on a failure, and the bench holds an environment."""
        return f"Both(live={self.live.run}, ended={self.ended.run})"


def _task(what: str) -> str:
    return (
        f"## What\n\n{what}\n\n## Why\n\nOperators need it.\n\n"
        "## Acceptance criteria\n\n- A request-level test drives the route.\n"
    )


def _sh(bench_: Bench, script: str) -> None:
    done = run(bench_, "bash", "-c", f"set -euo pipefail; {script}")
    assert done.returncode == 0, f"{script}\n{said(done)}"


def _extra_task(plan: str, node: str, what: str) -> str:
    """A plan-task rendering of ``node`` into ``plan``, its id saved to `.plan-<node>.id`."""
    return (
        f"{RESOLVE} plan-task --json | {STORE} task create authoring --project {plan} "
        f"--title 'feat: {node} the route' --template-loader - {plan_words.task_flags()} "
        f"--var 'what={what}' --var 'why=Operators need it.' "
        "--var 'acceptance_criteria=[\"A request-level test drives the route.\"]' "
        f"--metadata 'onepipeline.id=\"{node}\"' --metadata 'onepipeline.persona=\"engineer\"' "
        "--metadata 'orchestrator.unit=\"API\"' --no-interactive --json "
        f"| jq -r '.items[0].id' > .plan-{node}.id"
    )


def _depends(child: str, parent: str) -> str:
    return (
        f'{STORE} task update "$(cat .plan-{child}.id)" --depends-on "$(cat .plan-{parent}.id)" '
        "--no-interactive > /dev/null"
    )


def _planned(bench_: Bench, native: str, first: str, what: str, extra: tuple[str, ...]) -> str:
    """`first` <- `route` <- `docs`, and each of ``extra`` behind `first`; designed, approved and
    reviewed."""
    plan = f"authoring:{native}"
    words = bench_.tmp / f"words-{native}.json"
    claimed = fixed_words_commands(words, bench_.environment["CLAUDE_CODE_SESSION_ID"])
    for line in [*claimed, *plan_commands(native, words)[:-1]]:
        _sh(bench_, line)
    lines = [_extra_task(plan, first, what), _depends("route", first)]
    for node in extra:
        lines += [_extra_task(plan, node, f"Back {node} up."), _depends(node, first)]
    _sh(bench_, "; ".join([*lines, "rm -f .plan-*.id"]))
    for line in design_commands(native):
        _sh(bench_, line)
    # An `authoring` plan launched where it was written has no copy step, so no planning run
    # raises a question to answer; this runs the real adapter an Approve answer runs.
    # llmlint: ignore[tests_mirror_real_usage] No planning run asks for an authoring plan.
    design_approval.approved_without_a_run(bench_, plan)
    reviewed = just(bench_, "review-plan", plan)
    assert reviewed.returncode == 0, said(reviewed)
    return plan


def _journal(bench_: Bench, run_id: str) -> Path:
    return bench_.runs / run_id / "events.jsonl"


# `Any` because an event's payload is the engine's JSON, shaped by its kind.
def _events(journal: Path) -> list[dict[str, Any]]:
    """The events in ``journal``, but for a last line its live driver is still writing."""
    complete = journal.read_text(encoding="utf-8").split("\n")[:-1]
    return [json.loads(line) for line in complete if line.strip()]


def _committed(bench_: Bench, run_id: str) -> int:
    events = _events(_journal(bench_, run_id))
    return sum(1 for event in events if event.get("kind") == "edit-committed")


def _log_end(log: Path) -> str:
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError as unread:
        return f"(could not be read: {unread})"
    # Redacted before it is cut, or a cut through a credential would leave part of it.
    return redact(text)[-LOG_EXCERPT_LIMIT:]


def _failures(journal: Path) -> str:
    """Each node whose last settlement in ``journal`` is a failure, superseded ones included:
    its outcome, its detail, and the end of every log that detail names.

    A dispatch its provider killed settles with a `cause` and no `detail`; the detail is on the
    `member-died` event behind that settlement, so it is read from there.
    """
    deaths: dict[str, str] = {}
    failed: dict[str, str] = {}
    for event in _events(journal):
        node, payload = event.get("labels", {}).get("node"), event.get("payload", {})
        match event.get("kind"):
            case "node-dispatched":
                deaths.pop(node, None)
            case "member-died":
                deaths[node] = payload.get("detail") or ""
            case "node-settled":
                failed.pop(node, None)
                if payload.get("status") != "failed":
                    continue
                outcome = ", ".join(filter(None, (payload.get("outcome"), payload.get("cause"))))
                detail = "\n".join(filter(None, (payload.get("detail"), deaths.get(node))))
                logs = [
                    f"\nthe end of {log}:\n{_log_end(Path(log))}"
                    for log in dict.fromkeys(NAMED_LOG.findall(detail))
                ]
                failed[node] = (
                    f"{node} failed ({outcome or 'no outcome recorded'}): "
                    f"{redact(detail) or 'no detail recorded'}{''.join(logs)}"
                )
    return "\n".join(failed.values())


def _standing(bench_: Bench, run_id: str) -> str:
    """Every node's status in ``run_id``, and why each failed one failed."""
    return f"{node_states(bench_, run_id)}\n{_failures(_journal(bench_, run_id))}"


def _reply(bench_: Bench, run_id: str, *commands: dict[str, object]) -> Sent:
    before = _committed(bench_, run_id)
    envelope = {"version": 4, "author": "planner", "commands": list(commands)}
    result = run(bench_, "just", "channel-reply", run_id, input_text=json.dumps(envelope))
    return Sent(result, before, _committed(bench_, run_id))


def _ops(parked: str, replaced: str, amended: str, behind: str) -> dict[str, Build]:
    """Each op's command for one outcome's text and id suffix."""

    def add(text: str, suffix: str) -> list[dict[str, object]]:
        node = {
            "id": f"probe-{suffix}",
            "persona": "engineer",
            "task": _task(text),
            "deps": [behind],
        }
        return [{"op": "add", "node": node}]

    def amend(text: str, _: str) -> list[dict[str, object]]:
        return [{"op": "amend", "id": amended, "text": f"- {text}"}]

    def retry(text: str, suffix: str) -> list[dict[str, object]]:
        node = {"id": f"{replaced}-{suffix}", "persona": "engineer", "task": _task(text)}
        return [{"op": "retry", "id": replaced, "node": node}]

    def requeue(text: str, _: str) -> list[dict[str, object]]:
        return [{"op": "requeue", "id": parked, "amend": {"task": _task(text)}}]

    return {"add": add, "amend": amend, "retry": retry, "requeue": requeue}


def _edited(
    bench_: Bench, run_id: str, ops: dict[str, Build], down: Path, alive: Callable[[], bool]
) -> tuple[dict[str, dict[str, Sent]], list[bool]]:
    """Every op sent refused, unjudged and accepted, in that order; and, read just before each
    reply, whether ``alive`` held."""
    sent: dict[str, dict[str, Sent]] = {}
    held: list[bool] = []
    texts = {
        "refused": REFUSED_TEXT,
        "unjudged": "the route answers JSON.",
        "accepted": "the route answers JSON.",
    }
    for name in OPS:
        sent[name] = {}
        for outcome, suffix in zip(OUTCOMES, "aub", strict=True):
            commands = ops[name](f"{name.upper()}-{outcome.upper()}: {texts[outcome]}", suffix)
            held.append(alive())
            if outcome == "unjudged":
                down.write_text("", encoding="utf-8")
            try:
                sent[name][outcome] = _reply(bench_, run_id, *commands)
            finally:
                down.unlink(missing_ok=True)
    return sent, held


def _parked(bench_: Bench, run_id: str, *nodes: str) -> None:
    for node in nodes:
        parked = _reply(bench_, run_id, {"op": "cancel", "id": node, "reason": "re-scoped below"})
        assert parked.result.returncode == 0, said(parked.result)


def _started(bench_: Bench, before: set[str]) -> str:
    found = [
        one
        for one in runs_of(bench_)
        if one not in before
        and not one.startswith(".")
        and one != "human-items"
        and not one.endswith("-follow-ups")
    ]
    assert len(found) == 1, found
    return found[0]


def _running(bench_: Bench, run_id: str, node: str, *, seconds: float) -> None:
    until(
        f"{node}'s worker to start",
        lambda: node_states(bench_, run_id).get(node) == "running",
        seconds=seconds,
        state=lambda: _standing(bench_, run_id),
    )


def _settled(bench_: Bench, run_id: str) -> None:
    watched = run(
        bench_,
        *("scripts/onepipeline.sh", "watch", run_id, "--until", "settled"),
        *("--timeout", "900"),
        seconds=1000,
    )
    assert watched.returncode in (0, 3), f"{said(watched)}\n{_standing(bench_, run_id)}"


def _live(bench_: Bench, native: str, down: Path) -> Walked:
    released = bench_.tmp / f"release-{native}"
    mark(bench_, HOLD_MARKER, f'until [ -f "{released}" ]; do sleep 1; done')
    plan = _planned(bench_, native, "hold", HOLD_MARKER, ("extra",))
    before = set(runs_of(bench_))
    launched = just(bench_, "orchestrate", plan, "--dag-graph", "off", "--detach")
    assert launched.returncode == 0, said(launched)
    run_id = _started(bench_, before)
    _running(bench_, run_id, "hold", seconds=300)
    _parked(bench_, run_id, "extra")
    sent, held = _edited(
        bench_,
        run_id,
        _ops("extra", "hold", "docs", "route"),
        down,
        lambda: node_states(bench_, run_id).get("hold") == "running",
    )
    live = all(held)
    released.write_text("", encoding="utf-8")
    _settled(bench_, run_id)
    return Walked(run_id, live, sent, node_states(bench_, run_id), _standing(bench_, run_id))


def _ended(bench_: Bench, native: str, down: Path) -> Walked:
    plan = _planned(bench_, native, "flaky", "Probe the route.", ("extra",))
    before = set(runs_of(bench_))
    losing = {
        **bench_.environment,
        "FAKE_BACKEND_OBSERVER_MEMBER": "worker",
        "FAKE_BACKEND_OBSERVER_LOSES": "1",
    }
    launched = just(
        bench_._replace(environment=losing), "orchestrate", plan, "--dag-graph", "off", seconds=1500
    )
    run_id = _started(bench_, before)
    assert node_states(bench_, run_id).get("flaky") == "failed", (
        f"{said(launched)}\n{_standing(bench_, run_id)}"
    )
    _parked(bench_, run_id, "extra")
    sent, _ = _edited(bench_, run_id, _ops("extra", "flaky", "docs", "route"), down, lambda: True)
    adopted = just(bench_, "orchestrate", "--adopt", run_id, seconds=1500)
    assert adopted.returncode in (0, 1), f"{said(adopted)}\n{_standing(bench_, run_id)}"
    _settled(bench_, run_id)
    return Walked(run_id, False, sent, node_states(bench_, run_id), _standing(bench_, run_id))


@pytest.fixture(scope="module")
def both(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Both]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("edit-parity")
    down = tmp / "judge-down"
    bench_ = bench(
        tmp,
        oneharness_bin,
        "e2e-edit-parity",
        FAKE_PLANNING_JUDGE_REFUSES=json.dumps({REFUSED_RULE: REFUSED_TEXT}),
        FAKE_PLANNING_JUDGE_DOWN=str(down),
    )
    try:
        yield Both(
            bench_,
            _live(bench_, f"parity-live-{os.getpid()}", down),
            _ended(bench_, f"parity-ended-{os.getpid()}", down),
        )
    finally:
        for one in runs_of(bench_):
            if not one.startswith("."):
                just(bench_, "stop", one, seconds=120)


def test_the_live_runs_edits_were_sent_while_its_driver_drove_it(both: Both) -> None:
    assert both.live.live_while_edited, both.live.standing


@pytest.mark.parametrize("state", ["live", "ended"])
@pytest.mark.parametrize("name", OPS)
def test_a_refused_edit_exits_two_and_commits_nothing(both: Both, state: str, name: str) -> None:
    sent = getattr(both, state).sent[name]["refused"]
    assert sent.result.returncode == REFUSED, said(sent.result)
    assert "the plan-edit hook `scripts/review-plan-item.sh` refused node" in sent.result.stderr
    assert sent.after == sent.before


@pytest.mark.parametrize("state", ["live", "ended"])
@pytest.mark.parametrize("name", OPS)
def test_an_unjudged_edit_exits_two_and_commits_nothing(both: Both, state: str, name: str) -> None:
    sent = getattr(both, state).sent[name]["unjudged"]
    assert sent.result.returncode == REFUSED, said(sent.result)
    assert "scripts/review-plan-item.sh" in sent.result.stderr, sent.result.stderr
    assert sent.after == sent.before


@pytest.mark.parametrize("state", ["live", "ended"])
@pytest.mark.parametrize("name", OPS)
def test_an_accepted_edit_applies(both: Both, state: str, name: str) -> None:
    sent = getattr(both, state).sent[name]["accepted"]
    assert sent.result.returncode == 0, said(sent.result)
    assert sent.after > sent.before


@pytest.mark.parametrize("state", ["live", "ended"])
def test_accepted_work_is_dispatched_and_rejected_work_never_exists(both: Both, state: str) -> None:
    walked: Walked = getattr(both, state)
    replaced = {"live": "hold", "ended": "flaky"}[state]
    assert walked.nodes.get("probe-b") == "done", walked.standing
    assert walked.nodes.get(f"{replaced}-b") == "done", walked.standing
    assert walked.nodes.get("extra") == "done", walked.standing
    assert walked.nodes.get("docs") == "done", walked.standing
    rejected = [f"probe-{suffix}" for suffix in "au"] + [f"{replaced}-{suffix}" for suffix in "au"]
    assert not [node for node in rejected if node in walked.nodes], walked.standing


def _assert_says_why_flaky_failed(message: str) -> None:
    assert "flaky failed (provider-failed, overloaded): " in message
    assert "no oneharness fallback candidate could run the turn" in message


def test_a_node_state_failure_says_why_the_node_failed(both: Both) -> None:
    _assert_says_why_flaky_failed(both.ended.standing)


def test_a_wait_that_expires_mid_walk_says_why_the_node_failed(both: Both) -> None:
    with pytest.raises(AssertionError) as expired:
        _running(both.bench, both.ended.run, "flaky", seconds=0)
    _assert_says_why_flaky_failed(str(expired.value))


def test_a_failure_carries_the_bounded_redacted_end_of_the_log_its_settlement_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = secrets.token_hex(16)
    monkeypatch.setenv("EDIT_PARITY_PROBE_TOKEN", secret)
    log, journal = tmp_path / "gate-0001.log", tmp_path / "events.jsonl"
    # Nothing but the secret for longer than the limit, so any cut of the raw text splits one.
    log.write_text(f"the first line\n{secret * LOG_EXCERPT_LIMIT}\nthe last line", "utf-8")
    settlement = {
        "kind": "node-settled",
        "labels": {"node": "docs"},
        "payload": {
            "status": "failed",
            "outcome": "push-rejected",
            "detail": f"the push was rejected. Its output is preserved at {log}.",
        },
    }
    journal.write_text(f"{json.dumps(settlement)}\n", encoding="utf-8")

    said_why, _, excerpt = _failures(journal).partition(f"\nthe end of {log}:\n")

    assert said_why.startswith("docs failed (push-rejected): the push was rejected.")
    assert excerpt.endswith("<redacted:EDIT_PARITY_PROBE_TOKEN>\nthe last line")
    assert len(excerpt) <= LOG_EXCERPT_LIMIT
    assert "the first line" not in excerpt
    assert secret[-6:] not in excerpt
