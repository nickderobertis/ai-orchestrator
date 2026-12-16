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

Everything is real but the paid model: the recipes, the engine, the plan-edit hook and the
plan store run as installed in a copy of this checkout.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NamedTuple

import design_approval
import plan_words
import pytest
from copied_clearance import node_states
from drafting import RESOLVE, STORE, design_commands, fixed_words_commands, plan_commands
from planning_bench import Bench, bench, just, mark, run, runs_of
from post_launch import said
from waits import until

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

Build = Callable[[str, str], list[dict[str, object]]]


class Sent(NamedTuple):
    """One reply: what it answered, and the run's committed edits before and after it."""

    result: subprocess.CompletedProcess[str]
    before: int
    after: int


class Walked(NamedTuple):
    """One run's edits by op and outcome, and its nodes once driven to its end."""

    run: str
    live_while_edited: bool
    sent: dict[str, dict[str, Sent]]
    nodes: dict[str, str]


class Both(NamedTuple):
    live: Walked
    ended: Walked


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


def _committed(bench_: Bench, run_id: str) -> int:
    journal = bench_.runs / run_id / "events.jsonl"
    return sum(
        1
        for line in journal.read_text(encoding="utf-8").splitlines()
        if line.strip() and json.loads(line).get("kind") == "edit-committed"
    )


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


def _settled(bench_: Bench, run_id: str) -> None:
    watched = run(
        bench_,
        *("scripts/onepipeline.sh", "watch", run_id, "--until", "settled"),
        *("--timeout", "900"),
        seconds=1000,
    )
    assert watched.returncode in (0, 3), said(watched)


def _live(bench_: Bench, native: str, down: Path) -> Walked:
    released = bench_.tmp / f"release-{native}"
    mark(bench_, HOLD_MARKER, f'until [ -f "{released}" ]; do sleep 1; done')
    plan = _planned(bench_, native, "hold", HOLD_MARKER, ("extra",))
    before = set(runs_of(bench_))
    launched = just(bench_, "orchestrate", plan, "--dag-graph", "off", "--detach")
    assert launched.returncode == 0, said(launched)
    run_id = _started(bench_, before)
    until(
        "hold's worker to start",
        lambda: node_states(bench_, run_id).get("hold") == "running",
        seconds=300,
        state=lambda: str(node_states(bench_, run_id)),
    )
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
    return Walked(run_id, live, sent, node_states(bench_, run_id))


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
    assert node_states(bench_, run_id).get("flaky") == "failed", said(launched)
    _parked(bench_, run_id, "extra")
    sent, _ = _edited(bench_, run_id, _ops("extra", "flaky", "docs", "route"), down, lambda: True)
    adopted = just(bench_, "orchestrate", "--adopt", run_id, seconds=1500)
    assert adopted.returncode in (0, 1), said(adopted)
    _settled(bench_, run_id)
    return Walked(run_id, False, sent, node_states(bench_, run_id))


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
            _live(bench_, f"parity-live-{os.getpid()}", down),
            _ended(bench_, f"parity-ended-{os.getpid()}", down),
        )
    finally:
        for one in runs_of(bench_):
            if not one.startswith("."):
                just(bench_, "stop", one, seconds=120)


def test_the_live_runs_edits_were_sent_while_its_driver_drove_it(both: Both) -> None:
    assert both.live.live_while_edited, both.live.nodes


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
    assert walked.nodes.get("probe-b") == "done", walked.nodes
    assert walked.nodes.get(f"{replaced}-b") == "done", walked.nodes
    assert walked.nodes.get("extra") == "done", walked.nodes
    assert walked.nodes.get("docs") == "done", walked.nodes
    rejected = [f"probe-{suffix}" for suffix in "au"] + [f"{replaced}-{suffix}" for suffix in "au"]
    assert not [node for node in rejected if node in walked.nodes], walked.nodes
