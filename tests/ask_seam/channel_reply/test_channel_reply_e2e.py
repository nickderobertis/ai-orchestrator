"""`just channel-reply` over real runs' channels: this host's wiring of the planner channel.

The recipe is the engine's own submission verb, `onepipeline reply`, and everything it does
with an envelope — binding a verdict by its correlation, refusing one no pending question
holds, routing an envelope's halves, applying an edit to a run nothing drives, waiting on a
driver that holds one — is the installed engine's and bus's, proven by their own suites. What
these journeys prove is the **wiring**: that the recipe reaches that behaviour over runs `just
orchestrate` really launched, under the bus configuration `config/onemessagebus.yaml` those
launches recorded, and that the recipe's whole output is the engine's receipt and exit status.
How the launch config's plan-edit hook judges an edit's task prose is
`tests/e2e/planning/test_live_correction_e2e.py`'s. The journeys:

* a `complete` command, and separately a completion verdict, close a settled run whose
  driver has exited: before the reply the real `just unfinished` and the real `Stop` hook
  both hold the session to the run, after it neither does, and the run's journal records
  the completion with the reason sent;
* a ruling bound to a real question by its correlation answers it; the same ruling again,
  one naming a correlation nothing raised, and a commands-only envelope naming a
  correlation are each refused with nothing appended;
* a valid edit is applied by the driver holding a run, or by the reply itself where nothing
  drives the run, and is recorded as the planner's when it names no author; an envelope
  read from a file and one read from stdin are both taken;
* an edit the driver has not reconciled within the reply's wait returns `queued` inside
  that bound, says it is not to be sent again, and stays on the run's command queue;
* an undeclared author, and the monitor naming an op it is not granted, are refused — a
  `withdraw-note` with the reason `config/onemessagebus.yaml` declares for it;
* a `deliver: "turn-end"` note carrying a `delivery_timeout_seconds` passes the bar and
  is reported delivering by `just status` until a `withdraw-note`, which passes the bar
  too, takes it back live and its envelope is answered refused for the withdrawal;
* an envelope naming another node is applied beside a live note no turn takes, a note
  passing its `delivery_timeout_seconds` untaken is carried or, under `persist: false`,
  refused naming the deadline, and a carried note is taken back by a `withdraw-note`;
* two runs' envelopes, written to the per-run paths the manager allowlist grants and both
  written before either is sent, each reach only their own run.

Only the paid model is doubled, at the `oneharness` seam, exactly as
`tests/ask_seam/ask_manager/test_ask_manager_e2e.py` doubles it. A channel is read through
the bus's own `status` and `subscribe` verbs and through `just channel-next`, never through
its files; a run's journal is read off its `events.jsonl`, as the other launch journeys
read it.

llmlint: ignore-file[expensive_tests_stay_behind_their_own_edge] This *is* the edge: every
journey here spends a real launch and is behind its own — this directory is an Nx project
of its own, keyed on `askSeamChannelReply` and selected by directory, which
`tests/ask_seam/AGENTS.md` states as the settled design and `tests/conftest.py` enforces.
That key names, file by file, what these journeys were measured reading — the review
script the engine runs as the launch config's plan-edit hook, the base config and the
planner persona its judge reads, the
graphs and harness configs a launch and its one dispatch read, and the Stop hook and the
`unfinished` view the completion journeys ask — and nothing wider, so an edit outside it
replays a green this tier already earned and an edit inside it re-runs the journey that
read it.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple, NewType, cast

import pytest
import short_state
from fake_backend import TURN_GATE_ENV, TURN_GATE_REACHED, TURN_GATE_RELEASED
from planner_channel import BUS_CONFIG, next_surface_record, reply, ruling
from project_fixtures import helper, project_from_plan
from waits import deadline, until
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

#: The wrapper a dispatched agent asks through, which is what raises the real question.
ASK_MANAGER = REPO_ROOT / "scripts" / "ask-manager.sh"

#: The stand-in for the paid model and the provider binary beneath it.
FAKE_BACKEND = helper("fake_backend.py")
FAKE_CODEX = helper("fake_codex.py")

#: The guard over the identities `ONEHARNESS_BIN_*` cannot reach. The judged review the
#: plan-edit hook spends on an edit's task goes through its harness chain, whose
#: Codex identities are doubled by the stand-in above and whose Claude ones are only
#: reached by a chain that fell through — and where a billed turn and a free one look
#: identical from a journey's assertions, this is what makes the difference loud.
PAID_PROVIDER_GUARD = helper("no-paid-provider")

#: The settings file whose `Stop` entry the completion journeys run, as the harness runs it.
SETTINGS = REPO_ROOT / ".claude" / "settings.json"

#: What the doubled provider answers a review turn with: the judge-only run's supervisor
#: decision, a pass. The plan checklist's llmlint batches are answered apart from it, every
#: rule holding (`tests/e2e/fake_codex.py`).
PASSING_VERDICT = {"completion": True, "reason": "the stand-in reviewer passes it"}

#: A launching session these journeys state rather than inherit: this suite runs inside
#: a dispatch whose own harness session would otherwise own the runs.
LAUNCHING_SESSION = "e2e-channel-reply"

#: Every name a launcher identity reaches `scripts/onepipeline.sh` through, plus the run
#: and the asker the enclosing dispatch belongs to — which `scripts/ask-manager.sh` reads,
#: so a journey that did not clear them would be asking the *outer* run's channel — and
#: the reply wait, which only the journey about it sets.
INHERITED_ENVIRONMENT = (
    "ONEPIPELINE_LAUNCHER",
    "ONEPIPELINE_LAUNCHER_SESSION",
    "ONEPIPELINE_RUN_ID",
    "ONEPIPELINE_CHANNEL_ASKER",
    "ONEPIPELINE_REPLY_TIMEOUT_SECONDS",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_SESSION_ID",
    "CODEX_THREAD_ID",
    "CODEX_SESSION_ID",
)

#: What makes this suite run's run ids its own. Keyed on the checkout and this worker's
#: process, because both collide: two checkouts of this repository run at once here, and
#: so do two suites of one checkout.
SUITE = hashlib.sha256(f"{REPO_ROOT}\0{os.getpid()}".encode()).hexdigest()[:8]

#: The agent node every gated plan below carries, and the human gate that holds it. Nothing
#: is ever dispatched from the gated plan — the node exists so an edit has a real node to be
#: addressed to.
WORK_NODE = "work"
GATE_NODE = "gate"

#: The one node of the driven plan, whose worker turn is held at the stand-in's gate for
#: as long as the journeys need a driver holding the run.
HELD_NODE = "held"

#: What `just channel-reply` exits with for every refusal: the engine's `reply` exits 2,
#: whether the channel, the author's grants, the plan-edit hook or the graph refused.
REPLY_REFUSED = 2

#: The reply window a question is asked under while a journey answers it: long enough that
#: the shim never gives up first and reports the bus's `timeout` instead of the subject.
ASK_WINDOW_SECONDS = int(e2e_timeout(300))


#: A onepipeline run id. Distinguished from the prose it is built out of, because what
#: makes a string a run id is where it came from.
RunId = NewType("RunId", str)


class Replying(NamedTuple):
    """A launched run to reply on, and the environment every verb needs to see it."""

    environment: dict[str, str]
    run: RunId
    #: The run's channel directory, which every bus verb here is pointed at.
    channel: Path
    #: The run's own directory, whose journal says what the run recorded.
    root: Path


def _environment(tmp_path: Path) -> dict[str, str]:
    """The environment one launched run and every verb against it share."""
    environment = dict(os.environ)
    for name in INHERITED_ENVIRONMENT:
        environment.pop(name, None)
    environment.pop("VIRTUAL_ENV", None)
    environment["CLAUDE_CODE_SESSION_ID"] = LAUNCHING_SESSION
    environment["ONEPIPELINE_RUNS_DIR"] = str(tmp_path / "runs")
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment["ONEAGENTGRAPH_ONEHARNESS_BIN"] = str(FAKE_BACKEND)
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment["ONEHARNESS_BIN_CODEX"] = str(FAKE_CODEX)
    # And the identities that seam cannot reach; see `PAID_PROVIDER_GUARD`.
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment["PATH"] = f"{PAID_PROVIDER_GUARD}{os.pathsep}{environment['PATH']}"
    # The judged review the plan-edit hook spends on an added node's task, scripted to pass.
    # llmlint: ignore[e2e_not_mocked] Only the paid provider's answer is scripted.
    environment["FAKE_CODEX_ANSWERS"] = json.dumps([json.dumps(PASSING_VERDICT)])
    environment["XDG_STATE_HOME"] = str(short_state.state_home(tmp_path))
    # Host state under the real `HOME` reaches a launch these journeys make, so a
    # sandbox is what makes them answer about this checkout.
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    environment["HOME"] = str(home)
    environment["UV_CACHE_DIR"] = os.environ.get("UV_CACHE_DIR") or str(
        Path.home() / ".cache" / "uv"
    )
    return environment


def _just(
    *arguments: str, environment: dict[str, str], stdin: str | None = None, seconds: float = 180
) -> subprocess.CompletedProcess[str]:
    """Run one real recipe from this checkout."""
    return subprocess.run(
        ["just", *arguments],
        cwd=REPO_ROOT,
        env=environment,
        input=stdin,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(seconds),
        check=False,
    )


def _named(request: pytest.FixtureRequest, prefix: str) -> RunId:
    """A run id of this journey's own, sanitized to what `onepipeline` mints unchanged."""
    named = re.sub(r"[^A-Za-z0-9]+", "-", request.node.name)[-32:].strip("-")
    return RunId(f"{prefix}-{SUITE}-{named}")


def _task(what: str) -> str:
    """One node's prose, in the template every plan this repository ships uses."""
    return f"## What\n{what}\n\n## Why\nHold the run.\n\n## Acceptance criteria\n- Done."


#: A node that settles without a dispatch: no persona, and nothing for it to change.
SETTLES_ON_ITS_OWN = "Report.\n\n## Acceptance criteria\n- Reported."


def _require_just() -> None:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")


def _launched(
    tmp_path: Path,
    environment: dict[str, str],
    run: RunId,
    tasks: list[dict[str, object]],
    *flags: str,
) -> Replying:
    """Launch `tasks` as run `run` through the real `just orchestrate`, and hand it back.

    `--dag-graph off` deliberately: with this host's observer graph attached, the monitor
    raises surfaces of its own on the same channel, and what is pending
    and what the journal records are part of the subject here.
    """
    plan = tmp_path / f"{run}.plan.json"
    plan.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "goal": {"text": "hold a channel open for a manager's reply"},
                "name": run,
                "tasks": tasks,
            }
        ),
        encoding="utf-8",
    )
    launch = _just(
        "orchestrate",
        project_from_plan(plan, environment=environment),
        "--dag-graph",
        "off",
        *flags,
        environment=environment,
        seconds=600,
    )
    assert launch.returncode == 0, f"the launch failed:\n{launch.stdout}\n{launch.stderr}"
    runs = Path(environment["ONEPIPELINE_RUNS_DIR"])
    return Replying(environment, run, runs / run / "channel", runs / run)


@contextlib.contextmanager
def _gated(tmp_path: Path, oneharness_bin: str, run: RunId) -> Iterator[Replying]:
    """A launched run whose frontier is a human gate.

    Nothing is ever dispatched — `work` depends on the gate and nobody attests it — so this
    run costs a launch and no provider turn at all, and the launch hands the run back at the
    gate to the driver it retains over the decision, which `_held_at_its_gate` asks the run.
    An edit adding a node is judged by the plan-edit hook, whose judge turn the stand-in
    answers through the real `oneharness`.
    """
    _require_just()
    environment = _environment(tmp_path)
    environment["REAL_ONEHARNESS_BIN"] = oneharness_bin
    launched = _launched(
        tmp_path,
        environment,
        run,
        [
            {"id": GATE_NODE, "kind": "human", "task": _task("Approve.")},
            {
                "id": WORK_NODE,
                "persona": "engineer",
                "deps": [GATE_NODE],
                "task": _task("Report."),
            },
        ],
    )
    try:
        yield launched
    finally:
        _just("stop", run, environment=launched.environment, seconds=60)


@pytest.fixture
def replying(
    tmp_path: Path, oneharness_bin: str, request: pytest.FixtureRequest
) -> Iterator[Replying]:
    """A run held at its gate; see `_gated`."""
    with _gated(tmp_path, oneharness_bin, _named(request, "channel-reply")) as launched:
        yield launched


@pytest.fixture
def other_replying(
    tmp_path: Path, oneharness_bin: str, request: pytest.FixtureRequest
) -> Iterator[Replying]:
    """A second gated run beside `replying`, as another manager's would be."""
    with _gated(tmp_path / "other", oneharness_bin, _named(request, "other-reply")) as launched:
        yield launched


@pytest.fixture
def settled(
    tmp_path: Path, oneharness_bin: str, request: pytest.FixtureRequest
) -> Iterator[Replying]:
    """A run that settled complete and whose attached driver has exited.

    One node that settles without a dispatch, launched attached, so the launch returns
    once the run has settled. The run-end hooks are named empty, because the success hook
    would launch a follow-up run this session would then owe as well. An edit adding a
    node is judged by the plan-edit hook, as `_gated`'s is.
    """
    _require_just()
    run = _named(request, "settled")
    environment = _environment(tmp_path)
    environment["REAL_ONEHARNESS_BIN"] = oneharness_bin
    launched = _launched(
        tmp_path,
        environment,
        run,
        [{"id": "only", "task": SETTLES_ON_ITS_OWN, "expects_no_diff": True}],
        "--success-hook=",
        "--failure-hook=",
    )
    try:
        yield launched
    finally:
        _just("stop", run, environment=launched.environment, seconds=60)


def _held(tmp_path: Path, oneharness_bin: str, run: RunId) -> Iterator[Replying]:
    """A run a live driver holds, its one node's worker turn waiting at the stand-in's gate.

    The node is dispatched, and the worker's turn waits at the gate until this releases
    it, so the driver stays alive reconciling the run's channel.
    """
    _require_just()
    environment = _environment(tmp_path)
    environment["REAL_ONEHARNESS_BIN"] = oneharness_bin
    gate = tmp_path / "turn-gate"
    gate.mkdir()
    environment[TURN_GATE_ENV] = str(gate)
    try:
        launched = _launched(
            tmp_path,
            environment,
            run,
            [{"id": HELD_NODE, "persona": "engineer", "task": _task("Report.")}],
            "--detach",
            "--success-hook=",
            "--failure-hook=",
        )
        limit = deadline(300)
        while not (gate / TURN_GATE_REACHED).exists():
            assert time.monotonic() < limit, "the held worker's turn never reached its gate"
            time.sleep(0.5)
        yield launched
    finally:
        (gate / TURN_GATE_RELEASED).touch()
        _just("stop", run, environment=environment, seconds=120)


@pytest.fixture(scope="module")
def driven(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Replying]:
    """A run a live driver holds for as long as the journeys need it.

    One run serves every journey that needs a driver, each reading what it changed against
    what the run held before it sent anything.
    """
    yield from _held(
        tmp_path_factory.mktemp("channel-reply-driven"),
        oneharness_bin,
        RunId(f"channel-reply-{SUITE}-driven"),
    )


@pytest.fixture
def delivering(
    tmp_path: Path, oneharness_bin: str, request: pytest.FixtureRequest
) -> Iterator[Replying]:
    """A held run of the journey's own, so no other journey's note is outstanding on it.

    `driven` cannot serve here: these journeys leave a live note in the held node's inbox
    that no turn ever takes, or starve the run's reconciler of its command queue.
    """
    yield from _held(tmp_path, oneharness_bin, _named(request, "delivering"))


def _bus(replying: Replying, *arguments: str, seconds: float = 60) -> str:
    """One reading verb of the bus over this run's channel, its stdout on success."""
    read = subprocess.run(
        [
            "onemessagebus",
            *arguments,
            "--config",
            str(BUS_CONFIG),
            "--transport-dir",
            str(replying.channel),
        ],
        cwd=REPO_ROOT,
        env=replying.environment,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(seconds),
        check=False,
    )
    assert read.returncode == 0, f"`onemessagebus {' '.join(arguments)}` failed:\n{read.stderr}"
    return read.stdout


def _records(replying: Replying, queue: str) -> int:
    """How many records the run's `queue` holds, as the bus's own `status` counts them.

    The count is of the log, not of what is still waiting, so a record a driver has since
    claimed still counts: "nothing was appended" is this number not moving.
    """
    # `cast` rather than a validating read: `status` is the bus's own answer, one object
    # per queue named, and the one member read here is converted where it is read.
    (status,) = cast(list[dict[str, Any]], json.loads(_bus(replying, "status", queue)))
    return int(status["records"])


def _waiting(replying: Replying, queue: str) -> list[Any]:
    """What the run's `queue` still holds for a consumer, as the bus's own `status` names it.

    `waiting` and `pending` together: a record nobody has claimed, and the one claimed and
    not yet answered.
    """
    # `cast` for the reason `_records` gives: the bus's own answer, one object per queue.
    (status,) = cast(list[dict[str, Any]], json.loads(_bus(replying, "status", queue)))
    held = list(status["waiting"])
    if status["pending"] is not None:
        held.append(status["pending"])
    return held


def _journal(replying: Replying) -> list[dict[str, Any]]:
    """Every record the run's own journal holds, oldest first.

    `Any` because the journal is the engine's own record, read unvalidated; each journey
    asserts the members it is about.
    """
    written = replying.root / "events.jsonl"
    if not written.exists():
        return []
    return [
        cast(dict[str, Any], json.loads(line))
        for line in written.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _recorded(replying: Replying, *kinds: str) -> list[dict[str, Any]]:
    """The journal's records of the kinds named, oldest first."""
    return [event for event in _journal(replying) if event.get("kind") in kinds]


#: The journal kinds a reply writes when it is taken: an edit applied or refused once
#: reconciled, and the verdict half's own records.
WRITTEN_BY_A_REPLY = ("edit-committed", "edit-rejected", "planner-replied", "completion-requested")


def _committed(replying: Replying, mentioning: str) -> list[dict[str, Any]]:
    """The journal's `edit-committed` records whose command mentions `mentioning`."""
    return [
        event
        for event in _recorded(replying, "edit-committed")
        if mentioning in json.dumps(event.get("payload", {}).get("command"))
    ]


#: One node's row in `just results`: the node id two spaces in, then a column gap.
NODE_ROW = re.compile(r"^  (\S+)\s{2,}\S")


def _nodes(replying: Replying) -> list[str]:
    """The run's nodes, in the order `just results` renders them."""
    results = _just("results", replying.run, environment=replying.environment, seconds=60)
    assert results.returncode == 0, results.stderr
    return [
        row.group(1) for line in results.stdout.splitlines()[1:] if (row := NODE_ROW.match(line))
    ]


# `Any` in the envelopes and commands below because an envelope is the channel's open JSON
# contract: its values are whatever JSON each op carries, and the engine, the bus and the
# plan-edit hook each read the members they own.
def _send(
    replying: Replying,
    envelope: dict[str, Any],
    *arguments: str,
    environment: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Send one envelope as a manager types it: piped into `just channel-reply <run>`.

    `environment` replaces the run's own for this one send, which is how a journey shortens
    the wait.
    """
    return _just(
        "channel-reply",
        replying.run,
        *arguments,
        environment=replying.environment if environment is None else environment,
        stdin=json.dumps(envelope),
        seconds=300,
    )


def _receipt(sent: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    """The engine's receipt, which is the whole of a successful send's stdout: one JSON line."""
    assert sent.returncode == 0, f"the reply was refused:\n{sent.stdout}{sent.stderr}"
    printed = sent.stdout.splitlines()
    assert len(printed) == 1, (
        f"a successful reply printed {len(printed)} line(s) where the engine's receipt is "
        f"the whole of the output:\n{sent.stdout}"
    )
    # `cast` rather than a validating read: the engine owns this shape, and each journey
    # asserts the members it is about.
    return cast(dict[str, Any], json.loads(printed[0]))


def _refused(sent: subprocess.CompletedProcess[str]) -> str:
    """Hold a send to a refusal — exit 2 and no receipt — and hand back what it said."""
    assert sent.returncode == REPLY_REFUSED, (
        f"the reply exited {sent.returncode} where a refusal exits {REPLY_REFUSED}:\n"
        f"{sent.stdout}{sent.stderr}"
    )
    assert sent.stdout == "", f"a refused reply printed a receipt anyway: {sent.stdout}"
    return sent.stderr


def _settling(node: str, *deps: str) -> dict[str, Any]:
    """An envelope adding one node that settles without a dispatch, naming no author."""
    return {
        "version": 3,
        "commands": [
            {
                "op": "add",
                "node": {
                    "id": node,
                    "task": SETTLES_ON_ITS_OWN,
                    "expects_no_diff": True,
                    "deps": list(deps),
                },
            }
        ],
    }


def _note(node: str, text: str) -> dict[str, Any]:
    """One `note` command, spelled with the `addressee` the op requires."""
    return {"op": "note", "id": node, "addressee": "worker", "text": text}


def _reaped(started: subprocess.Popen[str]) -> None:
    """End a process group this journey started, whether or not it has already ended."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(os.getpgid(started.pid), signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired, ValueError):
        started.communicate(timeout=e2e_timeout(60))


def _undriven(replying: Replying) -> dict[str, Any]:
    """Wait until the run itself says nothing drives it, and hand back its reading.

    Read off `just status --json`, the engine's one-object reading of the run: `driven` is
    whether anything drives it, `ending` how it ended, and `paused` the decision it waits on.
    The field rather than the printed word, because the word for one standing has moved
    between engine releases while `driven` says the one thing this premise is about.
    """
    limit = deadline(120)
    while True:
        status = _just("status", replying.run, "--json", environment=replying.environment)
        assert status.returncode == 0, f"`just status --json` failed:\n{status.stderr}"
        # `cast` and no validation: the reading is the engine's own document, and each
        # journey asserts the members it is about.
        reading = cast(dict[str, Any], json.loads(status.stdout))
        if reading["driven"] is False:
            return reading
        assert time.monotonic() < limit, f"run {replying.run} is still driven:\n{status.stdout}"
        time.sleep(0.5)


def _held_at_its_gate(replying: Replying) -> bool:
    """Whether the run has not ended and waits on its gate, driven by a retained driver or not."""
    status = _just("status", replying.run, "--json", environment=replying.environment)
    assert status.returncode == 0, f"`just status --json` failed:\n{status.stderr}"
    # `cast` and no validation, as `_undriven` reads it.
    reading = cast(dict[str, Any], json.loads(status.stdout))
    return reading["ending"] is None and reading["paused"] is not None


def _unfinished_and_undriven(replying: Replying) -> bool:
    """Whether nothing drives the run and it has not ended — reopened, not settled."""
    return _undriven(replying)["ending"] is None


def _asking(replying: Replying, question: str) -> subprocess.Popen[str]:
    """Raise a real blocking question on the run's channel, as a dispatched agent does."""
    environment = dict(replying.environment)
    environment["ONEPIPELINE_RUN_ID"] = replying.run
    return subprocess.Popen(  # noqa: S603 - the real wrapper, as an agent runs it
        [str(ASK_MANAGER), "--timeout", str(ASK_WINDOW_SECONDS), question],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )


def _question(replying: Replying) -> str:
    """The correlation of the blocking question the run's channel hands a manager next."""
    limit = deadline(120)
    while True:
        assert time.monotonic() < limit, "the shim's question never reached channel-next"
        surface = next_surface_record(replying.run, replying.environment)
        if surface is not None and surface.get("correlation") and surface["blocking"]:
            return str(surface["correlation"])
        time.sleep(0.5)


ANSWER = "Key it on the whole workspace; the narrower key would replay a stale verdict."


def test_a_ruling_binds_to_its_question_and_one_no_pending_question_holds_is_refused(
    driven: Replying,
) -> None:
    """The manager's mistakes a correlation exists to catch, on a run a driver holds.

    The shim asks a real blocking question on the run's channel; the manager reads it
    through `just channel-next`, which hands out the correlation the bus stamped on it, and
    answers with `--correlation`. That answer is the one the asking agent reads back, and
    the engine's one-line receipt is the whole of what the recipe printed. Then three
    refusals, each exit 2 with nothing appended: the same ruling again, whose correlation
    nothing pending holds any more; a ruling naming a correlation nothing ever raised; and
    a commands-only envelope naming a correlation, which has no verdict to answer it with
    and is neither queued nor applied.
    """
    asking = _asking(driven, "Should the test key cover docs?")
    try:
        correlation = _question(driven)

        answered = reply(driven.run, driven.environment, ruling(ANSWER), correlation)

        receipt = _receipt(answered)
        assert receipt["state"] == "delivered" and receipt.get("verdict") == "delivered", receipt
        assert "commands" not in receipt, receipt
        out, err = asking.communicate(timeout=e2e_timeout(120))
        assert asking.returncode == 0, f"the asking agent read no reply:\n{err}{out}"
        read_back = json.loads(out)
        assert read_back["answer"] == "reply", read_back
        assert read_back["reply"]["reply"]["message"] == ANSWER, read_back

        replies, commands = _records(driven, "replies"), _records(driven, "commands")
        written = len(_recorded(driven, *WRITTEN_BY_A_REPLY))
        nodes = _nodes(driven)

        again = _refused(reply(driven.run, driven.environment, ruling(ANSWER), correlation))
        assert correlation in again, f"the refusal does not name the correlation:\n{again}"

        never = f"c-never-raised-{SUITE}"
        unknown = _refused(reply(driven.run, driven.environment, ruling(ANSWER), never))
        assert never in unknown, f"the refusal does not name the correlation:\n{unknown}"

        edit = {"version": 3, "commands": [_note(HELD_NODE, "this note answers nothing")]}
        unbound = _refused(_send(driven, edit, "--correlation", correlation))
        assert "carries no verdict" in unbound, unbound

        assert _records(driven, "replies") == replies, "a refused reply was appended anyway"
        assert _records(driven, "commands") == commands, "a refused edit reached the queue"
        assert len(_recorded(driven, *WRITTEN_BY_A_REPLY)) == written, (
            "a refused reply left a record in the run's journal"
        )
        assert _nodes(driven) == nodes, "a refused reply changed the graph"
    finally:
        _reaped(asking)


def _authored_by_the_planner(replying: Replying, node: str) -> str:
    """The edit adding `node` is journalled once, committed, and as the planner's.

    Hands back the journal stream the record was written on, which names the process
    that applied it.
    """
    (committed,) = _committed(replying, node)
    assert committed["payload"]["author"] == "planner", committed
    assert node in _nodes(replying), f"{node} never reached the run's graph"
    return str(committed["stream"])


def _driver_stream(replying: Replying, kind: str) -> str:
    """The journal stream the run's driver wrote its first `kind` record on."""
    return str(_recorded(replying, kind)[0]["stream"])


def test_a_valid_edit_is_applied_by_the_driver_holding_the_run(
    driven: Replying, tmp_path: Path
) -> None:
    """An edit to a driven run is applied by its driver, inside the reply's wait.

    The envelope names no author, so it is the planner's, and it is read from a file named
    on the command line rather than piped in. The reply queues it, because the driver holds
    the run, and the receipt says the commands were applied; the journal's own
    `edit-committed` record says by whom — the planner — and was written by the driver,
    on the stream the driver writes the rest of the run on.
    """
    node = "added-driven"
    envelope = tmp_path / "edit.json"
    envelope.write_text(json.dumps(_settling(node)), encoding="utf-8")
    commands = _records(driven, "commands")

    sent = _just(
        "channel-reply", driven.run, str(envelope), environment=driven.environment, seconds=300
    )

    receipt = _receipt(sent)
    assert receipt["state"] == "applied" and receipt.get("commands") == "applied", receipt
    assert "verdict" not in receipt, receipt
    assert _records(driven, "commands") == commands + 1, "the edit never reached the driver"
    assert _authored_by_the_planner(driven, node) == _driver_stream(driven, "node-dispatched"), (
        "the edit was applied by some process other than the driver holding the run"
    )


def test_a_valid_edit_to_a_run_nothing_drives_is_applied_by_the_reply_itself(
    settled: Replying,
) -> None:
    """With nothing driving the run, the reply is its single writer and applies the edit.

    The run settled and its attached driver exited — a run held at a human gate keeps the
    launch's driver, retained over the decision, so it is not one nothing drives. No adopt,
    and no queue left waiting for one: the envelope is piped in, the receipt says the
    commands were applied — by this process, which records the envelope in the run's
    command record under the next id that record numbers envelopes by and answers it there,
    so the receipt names that durable id and nothing is left waiting for a driver — the
    journal records the edit as the planner's, on a stream other than the one the launch's
    driver wrote, and the run, reopened by the added node, is still one nothing drives.
    """
    assert _undriven(settled)["word"] == "SETTLED", "the premise is a run nothing drives"
    node = "added-undriven"
    commands = _records(settled, "commands")

    receipt = _receipt(_send(settled, _settling(node)))

    assert receipt == {"reply": commands, "state": "applied", "commands": "applied"}, receipt
    assert _records(settled, "commands") == commands + 1, "the envelope was never recorded"
    assert not _waiting(settled, "commands"), "the edit was left queued for a driver"
    assert _authored_by_the_planner(settled, node) != _driver_stream(settled, "node-settled"), (
        "the edit was journalled on the launch driver's stream, which had exited"
    )
    assert _unfinished_and_undriven(settled), "the reply left something driving the run"


def _monitor_refusal(op: str) -> str:
    """The reason `config/onemessagebus.yaml` declares for refusing the monitor `op`.

    Read off the committed file's one `authors.monitor.refusals` line for it, so the
    journey holds the refusal to what the configuration says rather than to a copy.
    """
    line = re.search(
        rf'^      {re.escape(op)}: "(?P<reason>[^"]+)"$',
        BUS_CONFIG.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert line is not None, f"config/onemessagebus.yaml declares no monitor refusal of {op}"
    return line["reason"]


def test_an_author_the_configuration_does_not_declare_or_grant_is_refused(
    replying: Replying,
) -> None:
    """Who may speak, and what each may ask for, is the recorded configuration's to say.

    A `stranger` is declared nowhere in `config/onemessagebus.yaml`, so an envelope under
    that name is refused for the author. The monitor is declared and is not granted
    `complete` or `withdraw-note`, so an envelope of its asking for either is refused for
    the op — the withdrawal with the reason the configuration declares for it. None appends
    anything or leaves a record in the run's journal.
    """
    assert _held_at_its_gate(replying), "the premise is a run held at its gate"
    commands = _records(replying, "commands")
    written = len(_recorded(replying, *WRITTEN_BY_A_REPLY))

    undeclared = _refused(
        _send(
            replying,
            {"version": 3, "author": "stranger", "commands": [_note(WORK_NODE, "hello")]},
        )
    )
    ungranted = _refused(
        _send(
            replying,
            {
                "version": 3,
                "author": "monitor",
                "commands": [{"op": "complete", "reason": "the monitor thinks it is done"}],
            },
        )
    )

    withdrawing = _refused(
        _send(
            replying,
            {
                "version": 3,
                "author": "monitor",
                "commands": [
                    {"op": "withdraw-note", "envelope": "0", "index": 0, "reason": "stale"}
                ],
            },
        )
    )

    assert "`stranger` is not declared" in undeclared, undeclared
    assert "'complete' is not an op the monitor may issue" in ungranted, ungranted
    declared = _monitor_refusal("withdraw-note")
    assert f"'withdraw-note' is not an op the monitor may issue: {declared}" in withdrawing, (
        withdrawing
    )
    assert _records(replying, "commands") == commands, "a refused envelope reached the queue"
    assert len(_recorded(replying, *WRITTEN_BY_A_REPLY)) == written, (
        "a refused envelope left a record in the run's journal"
    )


def _operations(replying: Replying, kind: str) -> list[dict[str, Any]]:
    """Every `edit-committed` operation of `kind` the run's journal holds, oldest first."""
    return [
        operation
        for event in _recorded(replying, "edit-committed")
        for operation in event.get("payload", {}).get("operations", [])
        if operation.get("kind") == kind
    ]


def test_a_turn_end_note_with_a_deadline_waits_in_its_inbox_until_a_withdrawal_takes_it_back(
    delivering: Replying,
) -> None:
    """The note's new delivery fields and `withdraw-note`, sent the way a manager sends them.

    Both envelopes carry commands, so each is held to this host's criteria bar before
    anything is appended. The note — `deliver: "turn-end"` with a
    `delivery_timeout_seconds` — is to the held worker, whose turn never ends, so the
    driver hands it to that worker's inbox and answers the envelope at once: the receipt
    is `applied` with the note `queued` for its receiver, and `just status` reports the
    note waiting in that inbox until its deadline. The withdrawal names it by its
    envelope and position, is never held behind it, and is applied: the run records the
    note taken back live for the withdrawal's reason, and — the withdrawal being a later
    command rather than the receiver's answer — the note's own envelope is answered again,
    after its `queued` answer, with that note refused for the withdrawal's reason.
    """
    said = f"the fixture this node reads moved, {SUITE}"
    note = {**_note(HELD_NODE, said), "deliver": "turn-end", "delivery_timeout_seconds": 600}

    noted = _receipt(_send(delivering, {"version": 3, "commands": [note]}))
    assert noted["state"] == "applied" and noted.get("notes") == {HELD_NODE: "queued"}, noted

    status = _just("status", delivering.run, environment=delivering.environment, seconds=60)
    assert status.returncode == 0, status.stderr
    assert (
        f"inbox: envelope {noted['reply']}'s note 0 to {HELD_NODE} (turn-end), admitted "
        in status.stdout
    ), status.stdout
    assert ", waiting " in status.stdout and "until its deadline" in status.stdout, status.stdout

    reason = "the fixture moved back"
    withdrawal = {
        "op": "withdraw-note",
        "envelope": str(noted["reply"]),
        "index": 0,
        "reason": reason,
    }
    withdrew = _receipt(_send(delivering, {"version": 3, "commands": [withdrawal]}))

    assert withdrew["state"] == "applied" and withdrew.get("commands") == "applied", withdrew
    (withdrawn,) = _operations(delivering, "note-withdrawn")
    assert withdrawn["from"] == "live", withdrawn
    assert withdrawn["reason"] == reason and withdrawn["node"] == HELD_NODE, withdrawn
    reanswered = json.dumps(
        {"all": [{"field": "id", "equals": noted["reply"]}, {"field": "applied", "equals": False}]}
    )
    streamed = _bus(
        delivering, "subscribe", "command-outcomes", "--until", reanswered, "--timeout", "60"
    )
    # The bus wraps each streamed record with its position in the queue; the stream ends on
    # the envelope's second answer, after the `queued` one it was given as the note was
    # handed to the worker's inbox.
    answers = [json.loads(line)["record"] for line in streamed.splitlines()]
    mine = [answer for answer in answers if answer["id"] == noted["reply"]]
    assert [result["outcome"] for answer in mine for result in answer["results"]] == [
        "queued",
        "refused",
    ], mine
    assert reason in json.dumps(mine[-1]), mine[-1]
    assert not _operations(delivering, "note-delivered"), "a turn was presented with the note"


#: How long the deadline journey's notes may wait untaken: far inside the reply's own wait,
#: so the run decides each before the recipe returns.
NOTE_DEADLINE_SECONDS = 2


def test_a_note_waits_only_behind_its_own_receiver_and_its_deadline_hands_it_to_persist(
    delivering: Replying,
) -> None:
    """Holds per receiver, a passed deadline decided by `persist`, and a carried withdrawal.

    A live note to the held worker is never taken, so it is outstanding for as long as it
    is not withdrawn — and an envelope naming another node is applied beside it rather than
    waiting behind it. Once it is withdrawn, a `turn-end` note given a short
    `delivery_timeout_seconds` passes it untaken. Each envelope is answered as its note is
    queued for the worker, so what the deadline decides is the note's own record after the
    reply has returned: under the default `persist: true` it is carried, its reason naming
    the deadline, and under `persist: false` it is refused in an `edit-rejected` record
    naming it. The carried note, composed into no dispatch yet, is then taken back
    by a `withdraw-note`, from the carried notes.
    """
    short = {
        **delivering.environment,
        "ONEPIPELINE_REPLY_TIMEOUT_SECONDS": str(SHORT_REPLY_TIMEOUT_SECONDS),
    }
    outstanding = _receipt(
        _send(
            delivering,
            {"version": 3, "commands": [_note(HELD_NODE, f"outstanding, {SUITE}")]},
            environment=short,
        )
    )
    assert outstanding["state"] == "applied", outstanding
    assert outstanding.get("notes") == {HELD_NODE: "queued"}, outstanding

    beside = _receipt(_send(delivering, _settling("beside")))
    assert beside["state"] == "applied" and beside.get("commands") == "applied", (
        "an envelope naming another node waited behind the held worker's note",
        beside,
    )

    def withdraw(envelope: object, reason: str) -> None:
        command = {"op": "withdraw-note", "envelope": str(envelope), "index": 0, "reason": reason}
        withdrew = _receipt(_send(delivering, {"version": 3, "commands": [command]}))
        assert withdrew["state"] == "applied", withdrew

    withdraw(outstanding["reply"], "superseded by the bounded notes")

    def bounded(text: str, **fields: object) -> dict[str, Any]:
        return {
            **_note(HELD_NODE, text),
            "deliver": "turn-end",
            "delivery_timeout_seconds": NOTE_DEADLINE_SECONDS,
            **fields,
        }

    carried_text = f"carried past its deadline, {SUITE}"
    carried = _receipt(_send(delivering, {"version": 3, "commands": [bounded(carried_text)]}))
    assert carried["state"] == "applied", carried
    assert carried.get("notes") == {HELD_NODE: "queued"}, carried

    def delivered_as_carried() -> list[dict[str, Any]]:
        return [
            op for op in _operations(delivering, "note-delivered") if op["text"] == carried_text
        ]

    until(
        "the note past its deadline to be carried",
        lambda: bool(delivered_as_carried()),
        seconds=60,
        state=lambda: json.dumps(_operations(delivering, "note-delivered")),
    )
    (delivered,) = delivered_as_carried()
    assert delivered["reached"] == "carried", delivered
    assert "delivery_timeout_seconds" in str(delivered.get("reason")), delivered

    refused_text = f"refused past its deadline, {SUITE}"
    refused = _receipt(
        _send(delivering, {"version": 3, "commands": [bounded(refused_text, persist=False)]})
    )
    assert refused.get("notes") == {HELD_NODE: "queued"}, refused

    def rejected() -> list[str]:
        return [
            payload
            for payload in (
                json.dumps(event.get("payload", {}))
                for event in _recorded(delivering, "edit-rejected")
            )
            if refused_text in payload
        ]

    until(
        "the note past its deadline under `persist: false` to be refused",
        lambda: bool(rejected()),
        seconds=60,
        state=lambda: json.dumps(_recorded(delivering, "edit-rejected")),
    )
    (rejection,) = rejected()
    assert "delivery_timeout_seconds" in rejection, rejection

    withdraw(carried["reply"], "the carried note is stale")
    from_carried = [
        op for op in _operations(delivering, "note-withdrawn") if op["from"] == "carried"
    ]
    assert [op["text"] for op in from_carried] == [carried_text], from_carried


#: The reply wait the queued journey shortens to, and the margin it allows the recipe, the
#: wrapper and `uv run` around the engine's own wait.
SHORT_REPLY_TIMEOUT_SECONDS = 3
RETURN_MARGIN_SECONDS = 30


def test_an_edit_the_driver_has_not_reconciled_in_time_is_reported_queued(
    delivering: Replying,
) -> None:
    """The reply returns `queued` once its wait elapses, rather than hanging.

    The driver answers an envelope as soon as it reads it off the run's command queue, so
    a reply is left unanswered only by a reconciler that has not reached it — a driver on
    its way out, or one busy past the wait. No command a manager types guarantees that
    timing, so the run's reconciler is starved of the queue on purpose. With the wait
    shortened through `ONEPIPELINE_REPLY_TIMEOUT_SECONDS`, the recipe returns inside that
    bound, exits 0 with a receipt whose `state` is `queued`, and says on stderr that the
    edit is durable and not to be sent again — and the envelope is on the run's command
    queue under the id its receipt named.
    """
    environment = {
        **delivering.environment,
        "ONEPIPELINE_REPLY_TIMEOUT_SECONDS": str(SHORT_REPLY_TIMEOUT_SECONDS),
    }
    commands = _records(delivering, "commands")
    said = f"a note no reconciler has read, {SUITE}"
    # llmlint: ignore[tests_mirror_real_usage] Advancing the reconciler's cursor past this reply is how onepipeline's own `live_edit::edits_accepted_but_not_reconciled_in_time_are_reported_queued` arranges a reader-starved queue: the `queued` receipt exists for a reconciler that did not reach the command in time, and no invocation a manager can type guarantees that timing.  # noqa: E501
    (delivering.channel / "commands-cursor.json").write_text("99", encoding="utf-8")

    started = time.monotonic()
    sent = _send(
        delivering,
        {"version": 3, "commands": [_note(HELD_NODE, said)]},
        environment=environment,
    )
    took = time.monotonic() - started

    receipt = _receipt(sent)
    assert receipt["state"] == "queued" and receipt.get("commands") == "queued", receipt
    assert took >= SHORT_REPLY_TIMEOUT_SECONDS, f"the reply returned after {took:.1f}s"
    assert took < SHORT_REPLY_TIMEOUT_SECONDS + e2e_timeout(RETURN_MARGIN_SECONDS), (
        f"the reply took {took:.1f}s against a {SHORT_REPLY_TIMEOUT_SECONDS}s wait"
    )
    assert "not to be sent again" in sent.stderr, sent.stderr
    assert _records(delivering, "commands") == commands + 1, "the queued edit is not on the queue"
    queued = json.dumps({"field": "id", "equals": receipt["reply"]})
    streamed = _bus(delivering, "subscribe", "commands", "--until", queued, "--timeout", "30")
    assert said in streamed.splitlines()[-1], f"the queue holds no such edit:\n{streamed}"


def _stop_hook(replying: Replying) -> subprocess.CompletedProcess[str]:
    """Run the one `Stop` command `.claude/settings.json` registers, as the harness runs it.

    Through a shell, with `CLAUDE_PROJECT_DIR` naming this checkout and a Stop payload on
    standard input naming the launching session, under the bound the settings file gives.
    """
    settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    (registered,) = [
        hook
        for matcher in settings["hooks"]["Stop"]
        for hook in matcher["hooks"]
        # The stop guard, beside the `turn-end` recording hook the same event runs.
        if hook["type"] == "command" and "stop-guard" in hook["command"]
    ]
    payload = {
        "session_id": LAUNCHING_SESSION,
        "transcript_path": "/dev/null",
        "hook_event_name": "Stop",
        "stop_hook_active": False,
    }
    return subprocess.run(  # noqa: S603 - the tracked hook command, run as the harness runs it
        ["/bin/sh", "-c", str(registered["command"])],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
        env={**replying.environment, "CLAUDE_PROJECT_DIR": str(REPO_ROOT)},
        cwd=REPO_ROOT,
        timeout=e2e_timeout(int(registered["timeout"])),
    )


def _owed(replying: Replying) -> None:
    """The session owes the run: `just unfinished` lists it, and the Stop hook blocks on it."""
    unfinished = _just("unfinished", environment=replying.environment, seconds=120)
    assert replying.run in unfinished.stdout, (
        f"`just unfinished` does not list the settled run, so nothing here is owed:\n"
        f"{unfinished.stdout}{unfinished.stderr}"
    )
    hooked = _stop_hook(replying)
    assert hooked.returncode == 0, f"the hook failed:\n{hooked.stdout}{hooked.stderr}"
    decision = json.loads(hooked.stdout)
    assert decision.get("decision") == "block", f"the hook let the turn end: {hooked.stdout}"
    assert replying.run in decision["reason"], f"the hook did not name the run: {decision}"


def _no_longer_owed(replying: Replying) -> None:
    """Neither `just unfinished` nor the Stop hook holds the session to the run any more."""
    unfinished = _just("unfinished", environment=replying.environment, seconds=120)
    assert replying.run not in unfinished.stdout + unfinished.stderr, (
        f"`just unfinished` still lists the run:\n{unfinished.stdout}{unfinished.stderr}"
    )
    hooked = _stop_hook(replying)
    assert hooked.returncode == 0, f"the hook failed:\n{hooked.stdout}{hooked.stderr}"
    assert replying.run not in hooked.stdout + hooked.stderr, (
        f"the Stop hook still holds the session to the run:\n{hooked.stdout}{hooked.stderr}"
    )


def _completion_requested(replying: Replying, reason: str) -> None:
    """The run's journal records the completion, with the reason the reply carried."""
    requested = _recorded(replying, "completion-requested")
    assert [event["payload"].get("reason") for event in requested] == [reason], requested


def test_a_complete_command_closes_a_settled_run_whose_driver_has_exited(
    settled: Replying,
) -> None:
    """`complete` is the versioned spelling of the verdict that closes a run, and it closes one.

    The run settled and its attached driver exited, so it is owed: `just unfinished` lists
    it and the Stop hook refuses to end the turn naming it. Nothing is pending on its
    channel. The `complete` command, sent through the recipe with a reason, is applied by
    the reply itself, journalled as the completion the reason states, and the session owes
    the run nothing afterwards — with nothing adopting, acknowledging, stopping or watching
    the run in between.
    """
    assert _undriven(settled)["word"] == "SETTLED", "the premise is a settled run"
    _owed(settled)
    reason = "every node settled done and the report is on the issue"

    receipt = _receipt(
        _send(settled, {"version": 3, "commands": [{"op": "complete", "reason": reason}]})
    )

    assert receipt["state"] == "applied" and receipt.get("commands") == "applied", receipt
    _completion_requested(settled, reason)
    _no_longer_owed(settled)


def test_a_completion_verdict_closes_a_settled_run_whose_driver_has_exited(
    settled: Replying,
) -> None:
    """The verdict a manager is told to close a settled run with, with no ask pending.

    The same before and after as the `complete` command above, through an envelope carrying
    a verdict and nothing else: the receipt says the verdict was delivered — to the run's
    own record, since no question is pending for it to answer.
    """
    assert _undriven(settled)["word"] == "SETTLED", "the premise is a settled run"
    _owed(settled)
    reason = "verified: every node settled done and nothing is left to land"

    receipt = _receipt(_send(settled, {"completion": True, "reason": reason}))

    assert receipt["state"] == "delivered" and receipt.get("verdict") == "delivered", receipt
    assert "commands" not in receipt, receipt
    _completion_requested(settled, reason)
    _no_longer_owed(settled)


#: The manager's allowlist, whose one file-write grant says where a reply's envelope goes.
MANAGER_ALLOWLIST = REPO_ROOT / "config" / "manager-allowlist.toml"


def _envelope_path(run: RunId) -> Path:
    """Where a manager writes `run`'s envelope: the allowlist's one write grant, for `run`.

    Read off the grant rather than restated, so the journey below is about the path a
    manager is actually granted; a grant naming one file for every run fails here.
    """
    (grant,) = [
        rule
        for rule in tomllib.loads(MANAGER_ALLOWLIST.read_text(encoding="utf-8"))["sync"][
            "allowed_tools"
        ]
        if rule.startswith("Edit(")
    ]
    glob = grant.removeprefix("Edit(").removesuffix(")")
    assert glob.count("*") == 1, f"the envelope grant {grant} does not name one file per run"
    return Path(glob.replace("*", run))


def test_two_runs_envelopes_written_before_either_send_each_reach_only_their_own_run(
    replying: Replying, other_replying: Replying, tmp_path: Path
) -> None:
    """Two managers' replies never share a file, so an interleaving cannot cross them.

    Each run's envelope is written to the path the allowlist grants for that run, both
    writes landing before either send — the interleaving a shared file turned into one
    manager's commands reaching the other's run — and each is then sent through the real
    recipe by its path, as a manager sends it. Each run's journal records the node its own
    envelope added and nothing of the other's. The grant's paths are laid out under a
    stand-in checkout rather than this one, so the journey leaves nothing in the tree.
    """
    sends = {replying.run: replying, other_replying.run: other_replying}
    paths = {run: _envelope_path(run) for run in sends}
    assert len(set(paths.values())) == len(sends), f"two runs share an envelope path: {paths}"
    checkout = tmp_path / "checkout"
    for run, path in paths.items():
        written = checkout / path
        written.parent.mkdir(parents=True, exist_ok=True)
        written.write_text(json.dumps(_settling(f"from-{run}", GATE_NODE)), encoding="utf-8")

    for run, path in paths.items():
        sent = _just("channel-reply", run, str(checkout / path), environment=sends[run].environment)
        assert _receipt(sent)["state"] == "applied", sent.stdout

    for run, own in sends.items():
        (other,) = set(sends) - {run}
        assert len(_committed(own, f"from-{run}")) == 1, (
            f"run {run} did not record the node its own envelope added"
        )
        assert _committed(own, f"from-{other}") == [], (
            f"run {run} recorded the node run {other}'s envelope added"
        )
