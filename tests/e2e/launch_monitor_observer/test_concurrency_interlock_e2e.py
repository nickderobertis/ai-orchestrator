"""Only landing work meets the launch interlock, and a dependency on a holder waits for it.

`docs/orchestration.md`'s *The concurrency interlock, and when to depend instead* is
what a manager decides a refused launch with, and every branch of it is driven here
through the installed engine under `just orchestrate`: a first run holds a lifecycle
node live on a scratch repository identity — its session open, its stand-in worker
taking its time — and four second launches meet it. One whose every node on that
identity depends on `run:<first>#<node>` launches unacknowledged and records the holder
it waits for as `concurrent-deferred`; the same plan without the dependency is refused,
naming the holding run, its node and the dependency that would acknowledge it; that
plan with `--acknowledge-concurrent` launches, recording `concurrent-acknowledged` over
the holder; and a plan whose one node there states `publish: "preserve"` — a spike's
shape — launches with neither, recording nothing, because work that keeps its branch is
outside the interlock's scope. The dependency is written the way a plan authored here
carries one, as the `onepipeline.deps` task metadata a cross-DAG reference is stored
under.

The other side of that scope is held on an identity of its own: while the only live
holder is the session the engine opened for another run's preserve node, a landing plan
there launches with no flag and no dependency and records neither word. And the
dependency is held to what it promises past the launch: a dependent run, detached, stays
driven while the holder's node is unsettled and dispatches its own node once that one
settles `done`, rather than ending unfinished.

Everything is real — the recipes, `scripts/onepipeline.sh`, the installed `onepipeline`,
`onevcs`'s session registry and the identity's checkouts — and the only thing doubled is
the paid model, at the boundary every launch journey here doubles it. The identity, its
registry and the runs root are this journey's scratch, so no host session is ever a
holder here.
"""

# Placed beside every other launch of the installed engine in `tests/e2e`, whose shared
# fixtures and stand-ins it uses; the xdist group below keeps it off the toolchain lock.
# llmlint: ignore-file[expensive_tests_stay_behind_their_own_edge] see above
# llmlint: ignore-file[test_tiers_split_by_project_not_by_marker] see above
# llmlint: ignore-file[shell_test_tiers_stay_split] a pytest journey, not a shell suite

from __future__ import annotations

import json
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NamedTuple, NewType, TypedDict, cast

import pytest
import yaml
from fake_backend import (
    AGENT_DELAY_ENV,
    RUN_ON_MARKER_ENV,
    TURN_GATE_ENV,
    TURN_GATE_REACHED,
    TURN_GATE_RELEASED,
)
from project_fixtures import project_from_plan
from scratch_identity import seeded
from test_orchestrate_launch_e2e import _environment as _launched_environment
from waits import deadline
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

# Every run here is stopped while it may still be opening its node's session, and onevcs
# keeps git's trace of that checkout in the temporary directory until it returns, so a
# stopped run leaves the file behind. It is this module's own, and goes with it
# (`tests/short_state.py`).
pytestmark = [pytest.mark.usefixtures("module_tmpdir")]

#: The identifiers the interlock records are keyed by: a run's id, a node's id within its
#: plan, an `onevcs` session token, and a cross-DAG reference `run:<run>#<node>`.
RunId = NewType("RunId", str)
NodeId = NewType("NodeId", str)
SessionToken = NewType("SessionToken", str)
Dependency = NewType("Dependency", str)

#: A launching session this journey states rather than inherits, so every run here is
#: one `just stop` treats as this session's own.
LAUNCHING_SESSION = "e2e-concurrency-interlock"

#: The first run, and the node whose open session is the live holder.
HOLDER_RUN = RunId("interlock-holder")
HOLDING_NODE = NodeId("holding")
#: The one reference that acknowledges the holder: a dependency on another node of the
#: holding run, even one downstream of it, does not.
DEPENDENCY = Dependency(f"run:{HOLDER_RUN}#{HOLDING_NODE}")

#: The second plan's node on the shared identity, in every launch below.
SECOND_NODE = NodeId("second")

#: The publication a node states to keep its branch rather than land it — every spike's.
PRESERVE = "preserve"

#: The run whose preserve node's session is the only holder of the second identity.
PRESERVE_HOLDER_RUN = RunId("interlock-preserve-holder")

#: The run whose landing node is released to settle `done` under a waiting dependent,
#: and the reference that dependent waits on.
RELEASED_RUN = RunId("interlock-released")
RELEASED_DEPENDENCY = Dependency(f"run:{RELEASED_RUN}#{HOLDING_NODE}")

#: The line a held worker's task carries to have its stand-in commit one file, so the
#: released node lands a change and settles `done` rather than `empty-branch`.
COMMIT_MARKER = "Leave one file behind, and commit it."
COMMIT_COMMANDS = [
    [
        "sh",
        "-c",
        "[ -f RELEASED.md ] || { echo released > RELEASED.md && git add RELEASED.md "
        "&& git -c user.email=test@example.com -c user.name=ai-orchestrator-test "
        "commit -qm 'feat: record the released holder'; }",
    ]
]

EXECUTION_ALIAS = "execution"

#: How long the stand-in worker holds each dispatch: far longer than the journey takes,
#: so the holder is live for every launch below; the fixture stops every run it started.
HELD_SECONDS = 600
PATIENCE_SECONDS = 240
#: The journal record the engine writes once a run-end hook has exited, and the bound on
#: waiting for it: the `hook_timeout` of the launch config `just orchestrate` names, past
#: which the engine ends the hook itself.
RUN_HOOK_FINISHED = "run-hook-finished"
HOOK_SECONDS = int(
    yaml.safe_load((REPO_ROOT / "config" / "onepipeline.launch.yaml").read_text(encoding="utf-8"))[
        "hook_timeout"
    ]
)

REFUSED = 2
#: The refusal's opening, as the engine writes it — `tests/test_engine_contracts.py`
#: reconciles this and the three words below against the engine's source at the pin.
REFUSAL = "concurrent project work refused for run "
FLAG_REMEDY = "pass --acknowledge-concurrent"
DEFERRED = "concurrent-deferred"
ACKNOWLEDGED = "concurrent-acknowledged"


class DeferredHolder(TypedDict):
    """One holder a dependency covers, as `concurrent-deferred` names it."""

    identity: str
    session: SessionToken
    owner_pid: int
    run: RunId
    node: NodeId
    dependency: Dependency
    dependents: list[NodeId]


class DeferredRecord(TypedDict):
    """The `concurrent-deferred` payload: the launching run and every covered holder."""

    launching: RunId
    holders: list[DeferredHolder]


class AcknowledgedHolder(TypedDict, total=False):
    """One live holder the flag acknowledged; the keys past `owner_pid` are optional."""

    session: SessionToken
    owner_pid: int
    identity: str
    run: RunId
    node: NodeId
    dependency: Dependency


class AcknowledgedRuns(TypedDict):
    """The launching run and the sessions it was launched alongside."""

    launching: RunId
    holding_sessions: list[SessionToken]


class AcknowledgedRecord(TypedDict):
    """The `concurrent-acknowledged` payload."""

    shared_identities: list[str]
    runs: AcknowledgedRuns
    holders: list[AcknowledgedHolder]


#: Each record's keys as the engine's contract states them, which a read holds a payload
#: to before typing it, so an added or dropped key fails here rather than reading as absent.
DEFERRED_KEYS = frozenset(DeferredRecord.__annotations__)
DEFERRED_HOLDER_KEYS = frozenset(DeferredHolder.__annotations__)
ACKNOWLEDGED_KEYS = frozenset(AcknowledgedRecord.__annotations__)
ACKNOWLEDGED_HOLDER_KEYS = frozenset(AcknowledgedHolder.__annotations__)
ACKNOWLEDGED_HOLDER_REQUIRED = frozenset({"session", "owner_pid"})


class Scratch(NamedTuple):
    """A scratch identity, its registry and runs root, and the environment launching there."""

    root: Path
    environment: dict[str, str]
    publication: Path


class Holder(NamedTuple):
    """The first run, live and holding the scratch identity through its node's session."""

    root: Path
    environment: dict[str, str]
    publication: Path
    session: SessionToken


class Released(NamedTuple):
    """A landing holder whose worker waits at a gate, and the gate that lets it go."""

    scratch: Scratch
    gate: Path


class Launch(NamedTuple):
    """One second launch: the recipe's own answer, and the run id it would mint."""

    run: RunId
    completed: subprocess.CompletedProcess[str]

    @property
    def said(self) -> str:
        return self.completed.stdout + self.completed.stderr


def _just(
    *arguments: str, environment: dict[str, str], seconds: float = 300
) -> subprocess.CompletedProcess[str]:
    """Run one real recipe from this checkout."""
    return subprocess.run(
        ["just", *arguments],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(seconds),
        check=False,
        stdin=subprocess.DEVNULL,
    )


def _plan(
    root: Path,
    run: RunId,
    node: NodeId,
    publication: Path,
    deps: list[Dependency],
    *,
    publish: str | None = None,
    what: str = "Report, taking your time.",
) -> str:
    """A one-node lifecycle plan on the scratch identity, stored as a local project.

    ``publish`` is the node's `onepipeline.publish`, omitted — a landing node — when
    ``None``; stating it takes plan schema 3, the first that admits the field.
    """
    task: dict[str, object] = {
        "id": node,
        "repo": str(publication),
        "execution_checkout": EXECUTION_ALIAS,
        "persona": "engineer",
        "deps": deps,
        "task": (
            f"## What\n{what}\n\n## Why\nSo the session "
            "this node opens is live while another launch meets it.\n\n"
            "## Acceptance criteria\n- Reported.\n"
        ),
    }
    if publish is not None:
        task["publish"] = publish
    plan = root / f"{run}.json"
    plan.write_text(
        json.dumps(
            {
                "schema_version": 2 if publish is None else 3,
                "goal": {"text": f"Work the shared repository as {run}"},
                "name": run,
                "tasks": [task],
            }
        ),
        encoding="utf-8",
    )
    return project_from_plan(plan, run)


def _records(root: Path, run: RunId, kind: str) -> list[dict[str, object]]:
    """Every record of ``kind`` in the run's own journal, in the order it was written.

    Read off the journal rather than through `just monitor`, because what is asserted is
    the payload of a launch record — which holder it names, under which dependency — and
    where a node's dispatch falls among the driver's own records, and no view renders
    either.
    """
    journal = root / "runs" / run / "events.jsonl"
    if not journal.is_file():
        return []
    found = []
    # llmlint: ignore[tests_mirror_real_usage] No view renders a launch record's payload.
    for line in journal.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if isinstance(event, dict) and event.get("kind") == kind:
            found.append(event)
    return found


def _payloads(root: Path, run: RunId, kind: str) -> list[dict[str, object]]:
    """The payload of every record of ``kind`` in the run's own journal."""
    found = []
    for event in _records(root, run, kind):
        payload = event.get("payload")
        assert isinstance(payload, dict), f"a {kind} record carries no payload: {event}"
        found.append(payload)
    return found


def _about(root: Path, run: RunId, kind: str, node: NodeId) -> list[dict[str, object]]:
    """Every record of ``kind`` the run's journal labels with ``node``."""
    return [
        event
        for event in _records(root, run, kind)
        if isinstance(labels := event.get("labels"), dict) and labels.get("node") == node
    ]


def _deferred(root: Path, run: RunId) -> list[DeferredRecord]:
    """Every `concurrent-deferred` the run journalled, each held to the contract's keys."""
    records = []
    for payload in _payloads(root, run, DEFERRED):
        assert set(payload) == DEFERRED_KEYS, f"{DEFERRED} carries {sorted(payload)}"
        holders = payload["holders"]
        assert isinstance(holders, list), payload
        for entry in holders:
            assert isinstance(entry, dict) and set(entry) == DEFERRED_HOLDER_KEYS, payload
        records.append(cast(DeferredRecord, payload))
    return records


def _acknowledged(root: Path, run: RunId) -> list[AcknowledgedRecord]:
    """Every `concurrent-acknowledged` the run journalled, held to the contract's keys."""
    records = []
    for payload in _payloads(root, run, ACKNOWLEDGED):
        assert set(payload) == ACKNOWLEDGED_KEYS, f"{ACKNOWLEDGED} carries {sorted(payload)}"
        holders = payload["holders"]
        assert isinstance(holders, list), payload
        for entry in holders:
            assert isinstance(entry, dict), payload
            assert ACKNOWLEDGED_HOLDER_REQUIRED <= set(entry) <= ACKNOWLEDGED_HOLDER_KEYS, entry
        records.append(cast(AcknowledgedRecord, payload))
    return records


def _until[T](what: str, ready: Callable[[], T | None], *, seconds: float = PATIENCE_SECONDS) -> T:
    """Poll ``ready`` until it answers something, or fail naming what never arrived."""
    limit = deadline(seconds)
    while time.monotonic() < limit:
        if (answer := ready()) is not None:
            return answer
        time.sleep(1.0)
    raise AssertionError(f"{what} never arrived within {seconds}s")


def _opened_session(root: Path, run: RunId) -> SessionToken | None:
    """The token of the session the run's node opened, once the run has recorded one."""
    for payload in _payloads(root, run, "session-opened"):
        token = payload.get("token")
        if isinstance(token, str) and token:
            return SessionToken(token)
    return None


def _scratch(factory: pytest.TempPathFactory, oneharness_bin: str, name: str) -> Scratch:
    """A scratch identity of its own, and the environment every launch against it shares."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    root = factory.mktemp(name)
    identity = seeded(root, execution=EXECUTION_ALIAS)
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment = _launched_environment(root, oneharness_bin, session=LAUNCHING_SESSION)
    environment.update(identity.environment)
    # The registry every launch here reads its holders from is this journey's own.
    environment["ONEVCS_HOME"] = str(identity.home)
    return Scratch(root, environment, identity.publication)


def _launch_holder(scratch: Scratch, run: RunId, **plan: str) -> SessionToken:
    """Launch ``run`` detached on the scratch identity and wait for its node's session."""
    project = _plan(scratch.root, run, HOLDING_NODE, scratch.publication, [], **plan)
    launched = _just(
        "orchestrate", project, "--detach", "--dag-graph", "off", environment=scratch.environment
    )
    assert launched.returncode == 0, f"the {run} launch failed:\n{launched.stdout}{launched.stderr}"
    return _until(f"the {run} node's session", lambda: _opened_session(scratch.root, run))


@pytest.fixture(scope="module")
def holder(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Holder]:
    """Launch the first run detached and hold it until its node's session is open."""
    scratch = _scratch(tmp_path_factory, oneharness_bin, "concurrency-interlock")
    scratch.environment[AGENT_DELAY_ENV] = str(HELD_SECONDS)
    try:
        session = _launch_holder(scratch, HOLDER_RUN)
        yield Holder(scratch.root, scratch.environment, scratch.publication, session)
    finally:
        _just("stop", HOLDER_RUN, environment=scratch.environment, seconds=120)


def _second(
    holder: Holder | Scratch,
    run: RunId,
    deps: list[Dependency],
    *flags: str,
    publish: str | None = None,
) -> Iterator[Launch]:
    """Launch a second plan against the held identity, and stop it if it started."""
    project = _plan(holder.root, run, SECOND_NODE, holder.publication, deps, publish=publish)
    completed = _just(
        "orchestrate",
        project,
        "--detach",
        "--dag-graph",
        "off",
        *flags,
        environment=holder.environment,
    )
    try:
        yield Launch(run, completed)
    finally:
        if completed.returncode == 0:
            _just("stop", run, environment=holder.environment, seconds=120)


@pytest.fixture
def depending(holder: Holder) -> Iterator[Launch]:
    """The second plan, its one node on the identity depending on the holding node."""
    yield from _second(holder, RunId("interlock-depending"), [DEPENDENCY])


@pytest.fixture
def undeclared(holder: Holder) -> Iterator[Launch]:
    """The second plan with no dependency, launched as a manager first would."""
    yield from _second(holder, RunId("interlock-undeclared"), [])


@pytest.fixture
def acknowledging(holder: Holder) -> Iterator[Launch]:
    """The same undeclared plan, launched past the refusal with the flag."""
    yield from _second(holder, RunId("interlock-acknowledging"), [], "--acknowledge-concurrent")


@pytest.fixture
def preserving(holder: Holder) -> Iterator[Launch]:
    """A plan whose one node on the held identity keeps its branch, as every spike does."""
    yield from _second(holder, RunId("interlock-preserving"), [], publish=PRESERVE)


@pytest.fixture(scope="module")
def preserve_held(
    tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str
) -> Iterator[Scratch]:
    """An identity whose only live holder is the session opened for a preserve node."""
    scratch = _scratch(tmp_path_factory, oneharness_bin, "concurrency-preserve-holder")
    scratch.environment[AGENT_DELAY_ENV] = str(HELD_SECONDS)
    try:
        _launch_holder(scratch, PRESERVE_HOLDER_RUN, publish=PRESERVE)
        yield scratch
    finally:
        _just("stop", PRESERVE_HOLDER_RUN, environment=scratch.environment, seconds=120)


@pytest.fixture
def landing_beside_preserve(preserve_held: Scratch) -> Iterator[Launch]:
    """A landing plan on that identity, with no dependency and no flag."""
    yield from _second(preserve_held, RunId("interlock-landing-beside-preserve"), [])


@pytest.fixture
def released(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Released]:
    """A landing holder whose worker is held at a gate the journey opens, so it can settle."""
    scratch = _scratch(tmp_path_factory, oneharness_bin, "concurrency-released-holder")
    gate = scratch.root / "gate"
    gate.mkdir()
    scratch.environment[TURN_GATE_ENV] = str(gate)
    keyed = scratch.root / "commands.json"
    keyed.write_text(json.dumps({COMMIT_MARKER: COMMIT_COMMANDS}), encoding="utf-8")
    scratch.environment[RUN_ON_MARKER_ENV] = str(keyed)
    try:
        _launch_holder(scratch, RELEASED_RUN, what=COMMIT_MARKER)
        _until("the held worker at its gate", lambda: (gate / TURN_GATE_REACHED).exists() or None)
        yield Released(scratch, gate)
    finally:
        (gate / TURN_GATE_RELEASED).touch()
        # A holder that settled fires the run-end hook, whose `just follow-ups` writes its
        # loader to a temporary file and removes it on exit. `just stop` ends the run's whole
        # tree, a hook still running included, before that removal runs, so the stop waits
        # for the journal's record that the hook finished.
        if _about(scratch.root, RELEASED_RUN, "node-settled", HOLDING_NODE):
            _until(
                "the released holder's run-end hook to finish",
                lambda: _records(scratch.root, RELEASED_RUN, RUN_HOOK_FINISHED) or None,
                seconds=HOOK_SECONDS,
            )
        _just("stop", RELEASED_RUN, environment=scratch.environment, seconds=120)


def test_a_dependency_on_the_holding_node_launches_and_records_the_deferral(
    holder: Holder, depending: Launch
) -> None:
    """Every node on the identity reaches `run:<first>#<node>`, so the launch is not refused.

    And the run says why it was not: `concurrent-deferred` names the holder by its
    session, run and node, the dependency that covers it and the plan nodes that wait on
    it. Without the flag, so no `concurrent-acknowledged` is written.
    """
    assert depending.completed.returncode == 0, (
        f"the dependent launch was refused:\n{depending.said}"
    )
    assert REFUSAL not in depending.said, depending.said
    deferred = _deferred(holder.root, depending.run)
    assert len(deferred) == 1, f"the run journalled {len(deferred)} {DEFERRED} records"
    (record,) = deferred
    assert record["launching"] == depending.run, record
    (named,) = record["holders"]
    assert named["session"] == holder.session, record
    assert named["run"] == HOLDER_RUN, record
    assert named["node"] == HOLDING_NODE, record
    assert named["dependency"] == DEPENDENCY, record
    assert named["dependents"] == [SECOND_NODE], record
    assert not _acknowledged(holder.root, depending.run), (
        "a launch made without the flag journalled an acknowledgement"
    )


def test_the_same_plan_without_the_dependency_is_refused_naming_the_remedy(
    holder: Holder, undeclared: Launch
) -> None:
    """Refused before a run is minted, naming the holding run, its node and the dependency.

    The refusal is what a manager decides from, so each part it is documented to carry is
    asserted on its own: whose run the holder belongs to, which node, which plan node does
    not reach it, the reference that would acknowledge it, and the flag.
    """
    said = undeclared.said
    assert undeclared.completed.returncode == REFUSED, (
        f"the undeclared launch exited {undeclared.completed.returncode}:\n{said}"
    )
    assert f"{REFUSAL}'{undeclared.run}':" in said, said
    assert f"for run '{HOLDER_RUN}' node '{HOLDING_NODE}'" in said, said
    assert f"plan node(s) '{SECOND_NODE}' do not depend on it" in said, said
    assert f"`{DEPENDENCY}` under `onepipeline.deps`" in said, said
    assert FLAG_REMEDY in said, said
    assert not (holder.root / "runs" / undeclared.run).exists(), "a refused launch minted a run"


def test_the_flag_launches_past_the_holder_and_records_the_acknowledgement(
    holder: Holder, acknowledging: Launch
) -> None:
    """`--acknowledge-concurrent` launches the undeclared plan and records whom it races.

    The holder is no dependency's, so its entry names its session, run and node and no
    `dependency`, and nothing is deferred.
    """
    assert acknowledging.completed.returncode == 0, (
        f"the acknowledged launch was refused:\n{acknowledging.said}"
    )
    acknowledged = _acknowledged(holder.root, acknowledging.run)
    assert len(acknowledged) == 1, f"the run journalled {len(acknowledged)} {ACKNOWLEDGED}"
    (record,) = acknowledged
    assert record["runs"]["launching"] == acknowledging.run, record
    assert record["runs"]["holding_sessions"] == [holder.session], record
    (named,) = record["holders"]
    assert named.get("session") == holder.session, record
    assert named.get("run") == HOLDER_RUN, record
    assert named.get("node") == HOLDING_NODE, record
    assert "dependency" not in named, record
    assert not _deferred(holder.root, acknowledging.run), (
        "a holder no dependency covers was journalled as deferred"
    )


def test_a_preserve_plan_launches_beside_the_holder_with_no_acknowledgement(
    holder: Holder, preserving: Launch
) -> None:
    """A node that keeps its branch cannot race a landing, so it is outside the interlock.

    The plan states no dependency and the launch no flag — exactly the launch the
    undeclared plan above is refused for — and it launches, with nothing to acknowledge
    and nothing deferred.
    """
    assert preserving.completed.returncode == 0, (
        f"the preserve launch was refused:\n{preserving.said}"
    )
    assert REFUSAL not in preserving.said, preserving.said
    assert (holder.root / "runs" / preserving.run).is_dir(), "the preserve launch minted no run"
    assert not _acknowledged(holder.root, preserving.run), (
        "a preserve launch journalled an acknowledgement"
    )
    assert not _deferred(holder.root, preserving.run), "a preserve launch journalled a deferral"


def test_a_live_preserve_session_refuses_no_landing_launch(
    preserve_held: Scratch, landing_beside_preserve: Launch
) -> None:
    """The session the engine opened for a preserve node holds its identity and blocks nobody.

    The landing plan states no dependency and the launch no flag; were that session a
    landing node's, the launch would be refused exactly as the undeclared one above is.
    """
    assert _opened_session(preserve_held.root, PRESERVE_HOLDER_RUN) is not None
    assert not _about(preserve_held.root, PRESERVE_HOLDER_RUN, "node-settled", HOLDING_NODE), (
        "the preserve holder settled before the landing launch met it"
    )
    launch = landing_beside_preserve
    assert launch.completed.returncode == 0, (
        f"a landing launch was refused by a preserve session:\n{launch.said}"
    )
    assert REFUSAL not in launch.said, launch.said
    assert not _acknowledged(preserve_held.root, launch.run), (
        "a launch beside a preserve session journalled an acknowledgement"
    )
    assert not _deferred(preserve_held.root, launch.run), (
        "a launch beside a preserve session journalled a deferral"
    )


def _status(scratch: Scratch, run: RunId) -> dict[str, object]:
    """`just status <run> --json`, the reading a manager branches on."""
    reading = _just(
        "status", run, "--json", "--no-providers", environment=scratch.environment, seconds=120
    )
    assert reading.returncode == 0, reading.stdout + reading.stderr
    return cast(dict[str, object], json.loads(reading.stdout))


@pytest.fixture
def waiting(released: Released) -> Iterator[Launch]:
    """The dependent plan, every node on the identity depending on the released holder's node."""
    yield from _second(released.scratch, RunId("interlock-waiting"), [RELEASED_DEPENDENCY])


def test_a_dependent_run_stays_driven_until_the_holder_settles_done_then_dispatches(
    released: Released, waiting: Launch
) -> None:
    """A dependency on a live holder is a wait the run keeps, not a step that ends unfinished.

    While the holder's worker is held at its gate, the dependent run — nothing else in it
    able to move — is still driven and has dispatched nothing. Once the gate opens and the
    holder's node settles `done`, the same driver dispatches the dependent's node: no
    `driver-exited` comes before that dispatch.
    """
    root = released.scratch.root
    assert waiting.completed.returncode == 0, f"the dependent launch was refused:\n{waiting.said}"
    (deferral,) = _deferred(root, waiting.run)
    assert deferral["holders"][0]["dependency"] == RELEASED_DEPENDENCY, deferral

    assert not _about(root, RELEASED_RUN, "node-settled", HOLDING_NODE), (
        "the holder settled while its worker was held at the gate"
    )
    reading = _status(released.scratch, waiting.run)
    assert reading["driven"] is True, f"the dependent run let go of an awaited upstream: {reading}"
    assert reading["ending"] is None, reading
    assert not _about(root, waiting.run, "node-dispatched", SECOND_NODE), (
        "the dependent node dispatched before the node it depends on settled"
    )

    (released.gate / TURN_GATE_RELEASED).touch()
    settled = _until(
        "the holder's settlement",
        lambda: _about(root, RELEASED_RUN, "node-settled", HOLDING_NODE) or None,
        seconds=HELD_SECONDS,
    )
    payload = settled[-1].get("payload")
    assert isinstance(payload, dict) and payload.get("status") == "done", settled
    _until(
        "the dependent node's dispatch",
        lambda: _about(root, waiting.run, "node-dispatched", SECOND_NODE) or None,
    )
    assert not _records(root, waiting.run, "driver-exited"), (
        "the dependent run's driver let go before it dispatched the awaited node: "
        f"{_records(root, waiting.run, 'driver-exited')}"
    )
