"""A note waiting on a busy turn's end leaves the run recording.

A `live` note — the default — interrupts the addressed party's running turn where that
turn can be interrupted (`test_live_note_interrupts_a_controlled_turn_e2e.py` drives that),
and a note waits for the turn to end where it cannot or where it is sent `deliver:
"turn-end"`, which the run records as `turn: turn-end`. The pinned oneharness runs every
Codex turn on the shared app-server, which it can interrupt, so this sends the note
`turn-end` and it waits through all of the busy turn. The engine used
to wait on that answer on the run's single writer, so for as long as the turn ran the
run's journal took nothing: no heartbeat, no turn activity, no checkpoint — and a healthy
run read as an abandoned one, which invites exactly the wrong intervention
(https://github.com/nickderobertis/onepipeline/issues/447). The fix —
https://github.com/nickderobertis/onepipeline/pull/573 — delivers the note off that writer.
`config/onepipeline.version` is what puts it in force here, so this drives it the way a
manager meets it: a run launched by the real `just orchestrate`, a note sent by the real
`just channel-reply`, and the run read back through the real `just status`, its own
journal and its liveness file while the note waits. From onepipeline 0.95.0 a member's
heartbeat is kept in `<run>/liveness.json` rather than journalled (its
`docs/contract-divergences.md`, §142), so a beat is read there as the member's entry
advancing.

Everything between the recipes and the model is real — the engine, `oneagentgraph`, the
onejudge conversation, the `oneharness` CLI and its stream. The paid model is
`tests/e2e/fake_backend.py`, whose worker turn here is held open on the shared Codex
app-server for `ACTIVITY_CALLS` intervals of `ACTIVITY_INTERVAL_MS`, an agent message each
interval through the real oneharness stream, before answering, and takes the `turn-end`
note only when that turn ends;
`tests/e2e/fake_codex.py`
stands in at the provider binary for the members that reach one there.

llmlint: ignore-file[expensive_tests_stay_behind_their_own_edge] One launch of the
installed engine, about forty seconds, sharing the fixtures and stand-ins of the
code-keyed tier every other launch journey in this directory sits in; what it reads —
the engine pin, the recipes, the wrapper scripts and the graphs — is what that tier's key
already covers, so a project of its own would be keyed on the same workspace twice.

llmlint: ignore-file[test_tiers_split_by_project_not_by_marker] No marker selects a tier
here: the module carries only the xdist group that keeps its one launch together, and the
split it declines is the project one, for the reason above.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, cast

import pytest
import short_state
from fake_backend import (
    AGENT_ACTIVITY_ENV,
    AGENT_ACTIVITY_INTERVAL_ENV,
    AGENT_ACTIVITY_MARKER_ENV,
)
from harness_indirections import established_indirections
from planner_channel import BUS_CONFIG
from project_fixtures import helper, project_from_plan
from waits import patient_replies
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

# What the recipes these journeys run leave in the temporary directory, by design or
# from a published tool they run, is this module's own and goes with it
# (`tests/short_state.py`).
pytestmark = [pytest.mark.usefixtures("module_tmpdir")]

FAKE_BACKEND = helper("fake_backend.py")
FAKE_CODEX = helper("fake_codex.py")
PAID_PROVIDER_GUARD = helper("no-paid-provider")
INDIRECTION_CALLER = (
    "tests/e2e/launch_monitor_observer/test_turn_end_note_leaves_the_run_journalling_e2e.py"
)

RUN_NAME = "turn-end-note-busy-turn"
NODE_ID = "build"
TASK_MARKER = "Keep working until the turn is done."
NOTE = "the fixture this node reads moved"

#: How long the worker's first turn is busy: this many tool calls, this far apart. Long
#: enough that a note sent once the turn has reported its first call waits through several
#: heartbeats and several more calls before the turn ends.
ACTIVITY_CALLS = 12
ACTIVITY_INTERVAL_MS = 2500
#: How long a member lets its supervision go unconfirmed before it says so, in seconds.
#: Short, so the member publishes `member-heartbeat` every few seconds and a journey can
#: watch the run keep recording one while the note waits. `oneagentgraph`'s own variable.
HEARTBEAT_BOUND_SECONDS = "8"

LAUNCHER_ENVIRONMENT = (
    "ONEPIPELINE_LAUNCHER",
    "ONEPIPELINE_LAUNCHER_SESSION",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_SESSION_ID",
    "CODEX_THREAD_ID",
    "CODEX_SESSION_ID",
)

#: A journal record, in the fields these journeys read. `onepipeline` pins the whole record.
Event = dict[str, object]


class Counted(NamedTuple):
    """How many of one record the run held at two moments."""

    #: When the note was sent.
    when_sent: int
    #: Once the run had gone on recording past it with the note still undelivered.
    while_waiting: int


class WhileWaiting(NamedTuple):
    """What the run recorded and reported between the note's sending and its delivery."""

    heartbeats: Counted
    activity: Counted
    #: The first line of `just status` for the run, read with the note still waiting.
    status: str


class Journey(NamedTuple):
    sent: subprocess.CompletedProcess[str]
    waiting: WhileWaiting
    journal: list[Event]
    #: The engine's outcome for the note's envelope on the channel's `command-outcomes`.
    outcome: dict[str, object]


def _environment(root: Path, oneharness_bin: str) -> dict[str, str]:
    environment = dict(os.environ)
    for name in LAUNCHER_ENVIRONMENT:
        environment.pop(name, None)
    environment["CLAUDE_CODE_SESSION_ID"] = "e2e-turn-end-note-busy-turn"
    environment.update(patient_replies())
    environment["ONEPIPELINE_RUNS_DIR"] = str(root / "runs")
    environment["XDG_STATE_HOME"] = str(short_state.state_home(root))
    environment["ONEAGENTGRAPH_HEARTBEAT_TIMEOUT"] = HEARTBEAT_BOUND_SECONDS
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment["ONEAGENTGRAPH_ONEHARNESS_BIN"] = str(FAKE_BACKEND)
    environment["REAL_ONEHARNESS_BIN"] = oneharness_bin
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment["ONEHARNESS_BIN_CODEX"] = str(FAKE_CODEX)
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment["PATH"] = f"{PAID_PROVIDER_GUARD}{os.pathsep}{environment['PATH']}"
    environment.update(established_indirections(INDIRECTION_CALLER))
    environment[AGENT_ACTIVITY_ENV] = str(ACTIVITY_CALLS)
    environment[AGENT_ACTIVITY_INTERVAL_ENV] = str(ACTIVITY_INTERVAL_MS)
    environment[AGENT_ACTIVITY_MARKER_ENV] = TASK_MARKER
    return environment


def _plan(root: Path) -> Path:
    plan = root / "plan.json"
    plan.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "goal": {"text": "Send a live note to a turn that is still working"},
                "name": RUN_NAME,
                "tasks": [
                    {
                        "id": NODE_ID,
                        "persona": "engineer",
                        "task": (
                            f"## What\n\n{TASK_MARKER}\n\n"
                            "## Why\n\nThe run's record while a note waits is the subject.\n\n"
                            "## Acceptance criteria\n\n- The dispatch reports.\n"
                        ),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return plan


def _journal(root: Path) -> list[Event]:
    written = root / "runs" / RUN_NAME / "events.jsonl"
    if not written.exists():
        return []
    # `onepipeline` writes this file; its schema is the engine's, and the cast says so.
    return [
        cast(Event, json.loads(line))
        for line in written.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _count(journal: list[Event], kind: str) -> int:
    return sum(
        1
        for event in journal
        if event.get("kind") == kind
        and cast(dict[str, object], event.get("labels", {})).get("node") == NODE_ID
    )


def _beats(root: Path) -> frozenset[str]:
    """The latest heartbeat of each dispatch member of the node, off the run's liveness file.

    The engine writes the file whole and atomically, one entry per member holding its last
    beat, and drops an entry once its dispatch settles.
    """
    written = root / "runs" / RUN_NAME / "liveness.json"
    if not written.exists():
        return frozenset()
    # `onepipeline` writes this file; its schema is the engine's, and the cast says so.
    members = cast(list[dict[str, str]], json.loads(written.read_text(encoding="utf-8"))["members"])
    return frozenset(
        f"{member['member']}@{member['last_heartbeat_at']}"
        for member in members
        if member["node"] == NODE_ID
    )


def _note_recorded(journal: list[Event]) -> bool:
    return any(
        event.get("kind") == "edit-committed"
        and cast(
            dict[str, object], cast(dict[str, object], event["payload"]).get("command", {})
        ).get("op")
        == "note"
        for event in journal
    )


def _outcome(root: Path, environment: dict[str, str], reply: int) -> dict[str, object]:
    """The engine's outcome for envelope `reply`, read through the bus's own `subscribe`."""
    streamed = subprocess.run(
        [
            "onemessagebus",
            "subscribe",
            "command-outcomes",
            "--until",
            json.dumps({"field": "id", "equals": reply}),
            "--timeout",
            "60",
            "--config",
            str(BUS_CONFIG),
            "--transport-dir",
            str(root / "runs" / RUN_NAME / "channel"),
        ],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(120),
        check=False,
    )
    assert streamed.returncode == 0, streamed.stderr
    # The bus wraps each streamed record with its position in the queue.
    return cast(dict[str, object], json.loads(streamed.stdout.splitlines()[-1])["record"])


def _until(what: str, condition: Callable[[], bool], seconds: float) -> None:
    deadline = time.monotonic() + e2e_timeout(seconds)
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.5)


@pytest.fixture(scope="module")
def journey(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Journey]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    root = tmp_path_factory.mktemp("turn-end-note-busy-turn")
    environment = _environment(root, oneharness_bin)

    def just(*arguments: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["just", *arguments],
            cwd=REPO_ROOT,
            env=environment,
            input=stdin,
            text=True,
            capture_output=True,
            timeout=e2e_timeout(300),
            check=False,
        )

    launched = just("orchestrate", project_from_plan(_plan(root), RUN_NAME), "--detach")
    try:
        assert launched.returncode == 0, launched.stdout + launched.stderr
        _until(
            "the worker's turn to report its first tool call",
            lambda: _count(_journal(root), "turn-activity") >= 1,
            180,
        )
        before = _journal(root)
        # Sent beside the reads below rather than ahead of them: the reply waits on the
        # driver's decision about the note for up to its reply timeout, and the note is
        # only decided once the busy turn ends — the window those reads are about.
        sending = ThreadPoolExecutor(max_workers=1)
        sending_note = sending.submit(
            just,
            "channel-reply",
            RUN_NAME,
            stdin=json.dumps(
                {
                    "version": 3,
                    "author": "planner",
                    "commands": [
                        {
                            "op": "note",
                            "id": NODE_ID,
                            "addressee": "worker",
                            "text": NOTE,
                            "deliver": "turn-end",
                        }
                    ],
                }
            ),
        )
        sending.shutdown(wait=False)
        # Every beat seen so far, since the file holds only each member's latest.
        beats = set(_beats(root))
        heartbeats = len(beats)
        activity = _count(before, "turn-activity")

        def recorded_while_waiting() -> bool:
            journal = _journal(root)
            # The defect this exists for reads exactly here: a writer waiting on the note
            # appends nothing until the turn ends, and then the held heartbeats and tool
            # calls arrive in one flush behind the note's own record.
            assert not _note_recorded(journal), (
                "the note was recorded before the run recorded two more heartbeats and two "
                "more tool calls: the run took nothing while the note waited on the "
                f"busy turn\n{[event.get('kind') for event in journal]}"
            )
            beats.update(_beats(root))
            return len(beats) >= heartbeats + 2 and _count(journal, "turn-activity") >= activity + 2

        _until(
            "the run to go on recording heartbeats and turn activity", recorded_while_waiting, 60
        )
        status = just("status", RUN_NAME)
        during = _journal(root)
        beats.update(_beats(root))
        waiting = WhileWaiting(
            heartbeats=Counted(heartbeats, len(beats)),
            activity=Counted(activity, _count(during, "turn-activity")),
            status=(status.stdout.splitlines() or [""])[0],
        )
        assert not _note_recorded(during), (
            "the busy turn ended before the run was read while the note waited; lengthen the turn"
        )
        sent = sending_note.result(timeout=e2e_timeout(300))
        assert sent.returncode == 0, sent.stdout + sent.stderr
        _until(
            "the node to settle",
            lambda: any(event.get("kind") == "node-settled" for event in _journal(root)),
            300,
        )
        yield Journey(
            sent=sent,
            waiting=waiting,
            journal=_journal(root),
            outcome=_outcome(root, environment, json.loads(sent.stdout)["reply"]),
        )
    finally:
        just("stop", RUN_NAME)


@pytest.mark.xdist_group("turn-end-note-busy-turn")
def test_the_run_goes_on_recording_heartbeats_and_turn_activity_while_the_note_waits(
    journey: Journey,
) -> None:
    """Both records the frozen writer used to hold back keep arriving during the wait."""
    for counted in (journey.waiting.heartbeats, journey.waiting.activity):
        assert counted.while_waiting >= counted.when_sent + 2, journey.waiting


@pytest.mark.xdist_group("turn-end-note-busy-turn")
def test_the_status_view_reports_the_run_live_while_the_note_waits(journey: Journey) -> None:
    """A manager reading the run while the note waits sees it driven, not abandoned."""
    assert RUN_NAME in journey.waiting.status, journey.waiting.status
    assert "ACTIVE" in journey.waiting.status.split(), journey.waiting.status


@pytest.mark.xdist_group("turn-end-note-busy-turn")
def test_the_note_is_delivered_when_the_turn_ends_and_then_shown(journey: Journey) -> None:
    """Once the busy turn ends, the delivery is recorded, and then its presentation."""
    kinds = [event.get("kind") for event in journey.journal]
    committed = next(
        (
            index
            for index, event in enumerate(journey.journal)
            if event.get("kind") == "edit-committed" and _note_recorded([event])
        ),
        None,
    )
    assert committed is not None, kinds
    payload = cast(dict[str, object], journey.journal[committed]["payload"])
    operations = cast(list[dict[str, object]], payload["operations"])
    assert operations[0]["kind"] == "note-delivered", payload
    assert operations[0]["text"] == NOTE, payload
    assert operations[0]["reached"] == "worker", payload
    # A note sent to wait for the turn's end is recorded as reaching its end,
    # never as interrupting it. The channel acknowledges the earlier inbox handoff.
    assert operations[0]["turn"] == "turn-end", payload
    # The reply is answered as soon as the note is queued in the worker's inbox, however
    # long the busy turn runs on, and that answer is never rewritten by what the turn makes
    # of the note: the channel's outcome for the id the receipt names says `queued`.
    receipt = json.loads(journey.sent.stdout)
    assert receipt["state"] == "applied", receipt
    assert receipt.get("notes") == {NODE_ID: "queued"}, receipt
    assert journey.outcome["id"] == receipt["reply"], (journey.outcome, receipt)
    results = cast(list[dict[str, object]], journey.outcome["results"])
    assert [(result["op"], result["outcome"], result.get("turn")) for result in results] == [
        ("note", "queued", None)
    ], journey.outcome

    shown = next(
        (
            index
            for index, event in enumerate(journey.journal)
            if event.get("kind") == "note-shown"
            and cast(dict[str, object], event["payload"]).get("text") == NOTE
        ),
        None,
    )
    assert shown is not None and committed < shown, kinds
    # llmlint: ignore-block[shell_test_tiers_stay_split] This block changes only how an
    # existing assertion orders two journal records; it adds no test and moves none, so the
    # module's tier, which this edit leaves as it was, is not what these lines decide.
    # And the delivery waited for the busy turn to end, rather than overtaking it. The
    # turn's end is relayed from the member's stream and the commit is the driver's own
    # record, so their places in the journal race under load; what orders them is when
    # each happened, and which turn the note was shown in.
    first_turn = next(
        cast(dict[str, object], event["payload"])
        for event in journey.journal
        if event.get("kind") == "turn-completed"
        and cast(dict[str, object], event.get("labels", {})).get("node") == NODE_ID
    )
    assert _instant(cast(str, first_turn["finished_at"])) <= _instant(
        cast(str, journey.journal[committed]["ts"])
    ), (first_turn, journey.journal[committed])
    shown_payload = cast(dict[str, object], journey.journal[shown]["payload"])
    assert cast(int, shown_payload["turn"]) > cast(int, first_turn["turn"]), shown_payload
    # llmlint: ignore-end[shell_test_tiers_stay_split]


def _instant(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp)
