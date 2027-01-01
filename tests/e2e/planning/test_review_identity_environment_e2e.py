"""Every plan review starts its judges with the identity environment its harness configs name.

`scripts/review-plan-item.sh` is the one review command: the engine's `plan_edit_hook`, run
for a live edit and for each record `just review-plan`'s `onepipeline plan review` offers.
Its judges run under `oneharness.judge.toml` and its chain,
whose `env_from` names the alternate Codex home and every Claude identity's config
directory, and whose run-level grant names `$ORCHESTRATOR_DECLINE_RULING`; the real
`oneharness` refuses before judging when any is unset (ai-orchestrator#2547). So this
journey runs every command from a shell that carries **none** of them — the bench's
environment with every indirection `harness_indirections` establishes taken back out —
through the real recipes, the real hook and the real pinned `oneharness`, the paid model
alone doubled (`planning_bench`). That shell lacks the `plans` board's credential too, which
the checkout's own `.env` defines, as a manager's does (ai-orchestrator#2985):

* `just review-plan` judges a two-task plan and records its `plan-review` attestations, and
  `just copy-plan` copies it to the `plans` board, whose first launch raises the design
  question a person answers Approve on;
* a launch of the board copy from that shell holds its first worker turn at the doubled
  provider's gate, and an `amend` sent with `just channel-reply` to the run its live driver
  holds is judged by the hook and applied;
* once every worker turn is lost and the run ends with nothing driving it, a `retry` sent
  the same way — whose replying process reads the plan from the board and runs the hook — is
  judged and applied.

Each edit's judgment is read off the doubled reviewer: the edit's own text reached a
judge-only reviewer turn on Codex. Only GitHub's Projects API is substituted beside the
model, by the loopback board `tests/github_board.py` serves.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple, cast

import copied_clearance as road
import design_approval
import onetaskgraph_user_layer
import pytest
from drafting import design_commands, fixed_words_commands, plan_commands
from fake_backend import TURN_GATE_ENV, TURN_GATE_REACHED, TURN_GATE_RELEASED
from github_board import _serving_board
from harness_indirections import INDIRECTIONS
from judging_codex import JudgeInput
from planning_bench import (
    Bench,
    assert_reviewed_on_codex,
    bench,
    judge_inputs,
    judge_only_turns,
    just,
    run,
    runs_of,
)
from waits import until

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("review-identity-environment"),
]

STORE = "node_modules/.bin/onetaskgraph"
ROUTE, DOCS = "route", "docs"
#: What the passing amend and retry carry, so their reviewer turns are found by it.
AMENDED = "LIVE-AMEND: a request-level test reads the route's JSON body."
RETRIED = "UNDRIVEN-RETRY: the route answers its health JSON."
#: The identity families a stripped shell carries nothing of, beside the configured names.
IDENTITY_PREFIXES = ("ORCHESTRATOR_CLAUDE_", "ORCHESTRATOR_CODEX_")
#: The board the plan is copied to and launched from, and the credential its source names
#: (`onetaskgraph.yaml`'s `token_env`), which only the checkout's `.env` defines here.
PLANS = "plans"
STORE_CREDENTIAL = "GH_PROJECTS_TOKEN"


class Edit(NamedTuple):
    """One correction sent with `just channel-reply`, and what judged it."""

    sent: subprocess.CompletedProcess[str]
    #: The reviewer turns, and the Codex inputs, that the reply reached.
    reviewer: list[str]
    codex: list[JudgeInput]


class Sequence(NamedTuple):
    bench: Bench
    plan: str
    #: The board copy that was launched.
    copy: str
    run: str
    reviewed: subprocess.CompletedProcess[str]
    states: dict[str, str]
    project_state: int
    launched: subprocess.CompletedProcess[str]
    live: Edit
    #: Whether the run's driver was alive when the live edit was sent, and after the run ended.
    driven_at_live_edit: bool
    undriven: Edit
    driven_at_undriven_edit: bool


def _stripped(environment: dict[str, str]) -> dict[str, str]:
    """``environment`` with every identity indirection, and the board's credential, taken out."""
    return {
        name: value
        for name, value in environment.items()
        if name not in INDIRECTIONS
        and name != STORE_CREDENTIAL
        and not name.startswith(IDENTITY_PREFIXES)
    }


def _sh(bench: Bench, script: str) -> None:
    done = run(bench, "bash", "-c", f"set -euo pipefail; {script}")
    assert done.returncode == 0, f"{script}\n{done.stdout}{done.stderr}"


def _bar(bench: Bench) -> str:
    bar = run(
        bench,
        ".venv/bin/oneagentgraph",
        *("run", "graphs/planner.yaml", "--judge-only", "--member", "worker"),
        "--persona",
        "graphs/../personas/planner.yaml",
        "--bar-fingerprint",
    )
    assert bar.returncode == 0, bar.stdout + bar.stderr
    return bar.stdout.strip()


def _check(bench: Bench, plan: str, *tasks: str) -> subprocess.CompletedProcess[str]:
    return run(
        bench,
        STORE,
        *("project", "attestation", "check", plan, "--kind", "plan-review", *tasks),
        *("--bar", _bar(bench), "--json", "--no-interactive"),
    )


def _states(bench: Bench, plan: str) -> dict[str, str]:
    """Each task's `plan-review` state under the bar the review attests under."""
    checked = _check(bench, plan, "--tasks")
    assert checked.returncode in (0, 3), checked.stdout + checked.stderr
    return {str(one["id"]): str(one["state"]) for one in json.loads(checked.stdout)["tasks"]}


def _reply(bench: Bench, run_id: str, *commands: dict[str, object]) -> Edit:
    reviewer, codex = len(judge_only_turns(bench)), len(judge_inputs(bench))
    envelope = {"version": 4, "author": "planner", "commands": list(commands)}
    sent = run(bench, "just", "channel-reply", run_id, input_text=json.dumps(envelope))
    return Edit(
        sent,
        [str(turn.get("prompt")) for turn in judge_only_turns(bench)[reviewer:]],
        judge_inputs(bench)[codex:],
    )


def _status(bench: Bench, run_id: str) -> dict[str, Any]:
    """`just status <run> --json`, the reading a manager branches on."""
    answered = run(bench, "just", "status", run_id, "--json", "--no-providers", seconds=120)
    assert answered.returncode == 0, answered.stdout + answered.stderr
    return cast(dict[str, Any], json.loads(answered.stdout))


def _driven(bench: Bench, run_id: str) -> bool:
    """Whether a live driver holds the run right now."""
    return _status(bench, run_id)["driven"] is True


def _task(what: str) -> str:
    return (
        f"## What\n\n{what}\n\n## Why\n\nOperators need it.\n\n## Acceptance criteria\n\n- {what}\n"
    )


@pytest.fixture(scope="module")
def sequence(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Sequence]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("review-identity")
    home = onetaskgraph_user_layer.installed(tmp / "config-home", {"sources": {}})
    # llmlint: ignore[e2e_not_mocked] Only GitHub's Projects API is substituted, by a board that stores what the plan store writes.  # noqa: E501 - a directive is one line
    with _serving_board() as remote:
        established = bench(
            tmp,
            oneharness_bin,
            "e2e-review-identity",
            **remote,
            XDG_CONFIG_HOME=str(home),
            # How fast a copy writes is the pacing journey's subject, not this one's.
            ONETASKGRAPH_SOURCES__PLANS__CONFIG__PACING__MIN_MUTATION_INTERVAL_MS="0",
        )
        # The board's credential is the checkout's, as on a manager's host: in its `.env`, and
        # in no shell a recipe is run from.
        (established.checkout / ".env").write_text(
            f"{STORE_CREDENTIAL}={remote[STORE_CREDENTIAL]}\n", encoding="utf-8"
        )
        bench_ = established._replace(environment=_stripped(established.environment))
        yield from _sequence(bench_, established, tmp)


def _sequence(bench_: Bench, reading: Bench, tmp: Path) -> Iterator[Sequence]:
    """The journey on ``bench_``; ``reading`` carries the board's credential, for this test's
    own reads of the board copy, which no recipe makes."""
    native = f"plan-ri-{os.getpid()}"
    plan = f"authoring:{native}"
    words = tmp / f"words-{native}.json"
    for line in [
        *fixed_words_commands(words, bench_.environment["CLAUDE_CODE_SESSION_ID"]),
        *plan_commands(native, words),
    ]:
        _sh(bench_, line)

    reviewed = just(bench_, "review-plan", plan, PLANS)
    states = _states(bench_, plan)
    project_state = _check(bench_, plan).returncode
    assert reviewed.returncode == 0, reviewed.stdout + reviewed.stderr

    for line in design_commands(native):
        _sh(bench_, line)
    assert just(bench_, "review-plan", plan, PLANS).returncode == 0
    copied = just(bench_, "copy-plan", plan, PLANS)
    assert copied.returncode == 0, copied.stdout + copied.stderr
    copy = str(road.copy_of(reading, "project", road.QualifiedId(plan), PLANS))
    # The copy's design is unapproved, so its first launch is refused and raises the question
    # the person answers Approve on, as the Action items page answers it.
    unapproved = just(bench_, "orchestrate", copy, "--dag-graph", "off")
    asked = re.findall(
        r"raised human item (\S+) \('design-approval:", unapproved.stdout + unapproved.stderr
    )
    assert len(asked) == 1, unapproved.stdout + unapproved.stderr
    approved = design_approval.approved_by_person(reading, asked[0])
    assert approved.returncode == 0, approved.stdout + approved.stderr

    # Every worker turn is held at the gate until released, then lost, so `route` fails and
    # `docs` behind it is skipped: the run ends with nothing driving it.
    gate = tmp / "turn-gate"
    gate.mkdir()
    launching = bench_._replace(
        environment={
            **bench_.environment,
            TURN_GATE_ENV: str(gate),
            "FAKE_BACKEND_OBSERVER_MEMBER": "worker",
            "FAKE_BACKEND_OBSERVER_LOSES": "1",
        }
    )
    before = set(runs_of(bench_))
    launched = just(launching, "orchestrate", copy, "--dag-graph", "off", "--detach")
    assert launched.returncode == 0, launched.stdout + launched.stderr
    started = [
        one
        for one in runs_of(bench_)
        if one not in before and one != "human-items" and not one.endswith("-follow-ups")
    ]
    assert len(started) == 1, (started, launched.stdout, launched.stderr)
    run_id = started[0]
    try:
        until(
            f"{ROUTE}'s worker turn to reach the gate",
            (gate / TURN_GATE_REACHED).exists,
            seconds=300,
            state=lambda: json.dumps(_status(bench_, run_id)),
        )
        driven_at_live_edit = _driven(bench_, run_id)
        live = _reply(bench_, run_id, {"op": "amend", "id": DOCS, "text": f"- {AMENDED}"})
        (gate / TURN_GATE_RELEASED).touch()
        until(
            "the run to end with nothing driving it",
            lambda: _status(bench_, run_id)["ending"] is not None and not _driven(bench_, run_id),
            seconds=900,
            state=lambda: json.dumps(_status(bench_, run_id)),
            interval=2.0,
        )
        driven_at_undriven_edit = _driven(bench_, run_id)
        replacement = {"id": f"{ROUTE}-b", "persona": "engineer", "task": _task(RETRIED)}
        undriven = _reply(bench_, run_id, {"op": "retry", "id": ROUTE, "node": replacement})
        yield Sequence(
            bench_,
            plan,
            copy,
            run_id,
            reviewed,
            states,
            project_state,
            launched,
            live,
            driven_at_live_edit,
            undriven,
            driven_at_undriven_edit,
        )
    finally:
        (gate / TURN_GATE_RELEASED).touch()
        for one in runs_of(bench_):
            if not one.startswith("."):
                just(bench_, "stop", one, seconds=120)


def _receipt(sent: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    """The engine's one-line receipt for a reply it accepted."""
    assert sent.returncode == 0, sent.stdout + sent.stderr
    return cast(dict[str, Any], json.loads(sent.stdout.splitlines()[-1]))


def test_the_shell_every_journey_runs_from_carries_no_identity_indirection(
    sequence: Sequence,
) -> None:
    environment = sequence.bench.environment
    assert INDIRECTIONS, "no identity indirection is configured, so nothing is being stripped"
    carried = [
        name for name in environment if name in INDIRECTIONS or name.startswith(IDENTITY_PREFIXES)
    ]
    assert not carried, carried


def test_the_board_credential_is_the_checkouts_and_no_shells(sequence: Sequence) -> None:
    assert STORE_CREDENTIAL not in sequence.bench.environment
    credentials = (sequence.bench.checkout / ".env").read_text(encoding="utf-8")
    assert credentials.startswith(f"{STORE_CREDENTIAL}="), "the checkout's .env defines no token"
    assert sequence.copy.startswith(f"{PLANS}:"), sequence.copy


def test_a_standalone_review_judges_the_plan_and_attests_what_passes(sequence: Sequence) -> None:
    assert_reviewed_on_codex(judge_inputs(sequence.bench), sequence.reviewed)
    assert sequence.states and set(sequence.states.values()) == {"valid"}, sequence.states
    assert sequence.project_state == 0


def test_an_edit_to_a_run_its_live_driver_holds_is_judged_and_applied(
    sequence: Sequence,
) -> None:
    assert sequence.driven_at_live_edit
    live = sequence.live
    assert _receipt(live.sent)["state"] == "applied", live.sent.stdout
    assert any(AMENDED in prompt for prompt in live.reviewer), [
        prompt[-300:] for prompt in live.reviewer
    ]
    assert_reviewed_on_codex(live.codex, live.sent)


def test_a_retry_sent_to_a_run_no_driver_holds_is_judged_and_applied(
    sequence: Sequence,
) -> None:
    assert not sequence.driven_at_undriven_edit
    undriven = sequence.undriven
    assert _receipt(undriven.sent)["state"] == "applied", undriven.sent.stdout
    assert any(RETRIED in prompt for prompt in undriven.reviewer), [
        prompt[-300:] for prompt in undriven.reviewer
    ]
    assert_reviewed_on_codex(undriven.codex, undriven.sent)
