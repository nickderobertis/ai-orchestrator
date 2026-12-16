"""A launched plan's node is withdrawn by an edit to its run, live or ended alike.

A plan completes its first launch with `route` and `docs` as stacked draft change requests
(`drafts_bench`), and its run ends with nothing driving it. As `docs/repo-lifecycle.md` says,
a node is withdrawn by a `drop` sent with `just channel-reply`, the same edit whether its run
is live or has ended, never by cancelling its board task and launching the plan again:

* **Ended.** A closing drop (`close_change_request: true`) of `route`, while `docs`'s
  unlanded draft is stacked on it, is refused and both drafts stay open. A closing drop of
  `docs` closes its change request and deletes its branch, and leaves `route`'s open.
* **Live.** `notes` and `extra` are added behind `route`, and `hold`, a worker that waits for a
  file the journey writes, beside them; `just orchestrate --adopt --detach` drives the run
  again, so its driver is still driving `hold` while `notes` and `extra` settle as drafts
  stacked on `route`. A closing drop of `route` is refused again; a closing drop of `notes`
  closes its draft; an ordinary drop of `extra` takes it out of the graph and leaves its
  draft and branch as they were.
* **Ended again.** Once `hold` is released and the run settles, an ordinary drop of `route`
  leaves its draft open too.

No edit asks for the design's approval, dispatches a design writer or changes the design
document's bytes.

Everything is real but the paid model and the host's transport and decisioning
(`drafts_bench`): the recipes and the engine run as installed in a copy of this checkout.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from typing import NamedTuple

import copied_clearance as road
import pytest
from copied_clearance import node_states
from drafts_bench import (
    EXECUTION,
    REPOSITORY,
    Drafts,
    changes,
    drafts_bench,
    launched_with_drafts,
    mark_commit,
)
from planning_bench import mark, run
from post_launch import approval_questions, said
from waits import until

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("withdrawal-edit"),
]

#: Phrases only a design writer's task carries.
DESIGN_TASKS = ("Write the design document a person", "Refresh the design document a person")
#: What `just channel-reply` exits with for every refusal.
REFUSED = 2
#: The markers the added nodes' workers are scripted by.
HOLD, NOTES, EXTRA = "Hold the run.", "Write the route notes.", "Write the extra route."


class Sent(NamedTuple):
    """One reply, and every change request and origin branch once it was answered."""

    result: subprocess.CompletedProcess[str]
    changes: dict[str, str]
    branches: list[str]


class Walked(NamedTuple):
    launched: dict[str, str]
    sent: dict[str, Sent]
    #: Whether `hold` was still running after every live edit was answered.
    live: bool
    nodes: dict[str, str]
    questions: tuple[int, int]
    design: tuple[str, str]
    design_turns: list[str]


def _drop(node: str, *, closing: bool) -> dict[str, object]:
    command: dict[str, object] = {"op": "drop", "id": node, "dependents": "detach"}
    if closing:
        command["close_change_request"] = True
    return {"version": 4, "author": "planner", "commands": [command]}


def _task(what: str) -> str:
    return (
        f"## What\n\n{what}\n\n## Why\n\nOperators need it.\n\n"
        "## Acceptance criteria\n\n- A request-level test drives the route.\n"
    )


def _added(node: str, what: str, deps: list[str], *, lifecycle: bool) -> dict[str, object]:
    spec: dict[str, object] = {"id": node, "persona": "engineer", "task": _task(what)}
    spec["deps"] = deps
    if lifecycle:
        spec["repo"] = f"github.com/{REPOSITORY}"
        spec["execution_checkout"] = EXECUTION
    return {"op": "add", "node": spec}


def _by_head(drafts: Drafts) -> dict[str, str]:
    return {str(one["head"]).rsplit("/", 1)[-1]: str(one["state"]) for one in changes(drafts)}


def _branches(drafts: Drafts) -> list[str]:
    done = run(
        drafts.bench,
        *("git", "--git-dir", str(drafts.origin), "for-each-ref", "--format=%(refname:short)"),
        "refs/heads",
    )
    assert done.returncode == 0, said(done)
    return [one.rsplit("/", 1)[-1] for one in done.stdout.split()]


def _reply(drafts: Drafts, run_id: str, envelope: dict[str, object]) -> Sent:
    sent = run(drafts.bench, "just", "channel-reply", run_id, input_text=json.dumps(envelope))
    return Sent(sent, _by_head(drafts), _branches(drafts))


def _live(drafts: Drafts, run_id: str, sent: dict[str, Sent]) -> bool:
    bench_ = drafts.bench
    released = bench_.tmp / "release-hold"
    mark(bench_, HOLD, f'until [ -f "{released}" ]; do sleep 1; done')
    mark_commit(bench_, NOTES, "notes.txt", "docs: add the route notes")
    mark_commit(bench_, EXTRA, "extra.txt", "feat: add the extra route")
    added = {
        "version": 4,
        "author": "planner",
        "commands": [
            _added("notes", NOTES, ["route"], lifecycle=True),
            _added("extra", EXTRA, ["route"], lifecycle=True),
            _added("hold", HOLD, [], lifecycle=False),
        ],
    }
    replied = run(bench_, "just", "channel-reply", run_id, input_text=json.dumps(added))
    assert replied.returncode in (0, 1), said(replied)
    adopted = run(bench_, "just", "orchestrate", "--adopt", run_id, "--detach")
    assert adopted.returncode == 0, said(adopted)

    def stacked() -> bool:
        states = node_states(bench_, run_id)
        heads = _by_head(drafts)
        return (
            states.get("hold") == "running"
            and states.get("notes") == states.get("extra") == "done"
            and heads.get("notes") == heads.get("extra") == "OPEN"
        )

    until(
        "notes and extra to settle as drafts while hold runs",
        stacked,
        seconds=900,
        state=lambda: f"{node_states(bench_, run_id)} {_by_head(drafts)}",
    )
    sent["live-unsafe"] = _reply(drafts, run_id, _drop("route", closing=True))
    sent["live-closed"] = _reply(drafts, run_id, _drop("notes", closing=True))
    sent["live-ordinary"] = _reply(drafts, run_id, _drop("extra", closing=False))
    live = node_states(bench_, run_id).get("hold") == "running"
    released.write_text("", encoding="utf-8")
    watched = run(
        bench_,
        *("scripts/onepipeline.sh", "watch", run_id, "--until", "settled"),
        *("--timeout", "900"),
        seconds=1000,
    )
    assert watched.returncode in (0, 3), said(watched)
    return live


def _walk(drafts: Drafts, native: str) -> Walked:
    bench_ = drafts.bench
    _, copy, launch = launched_with_drafts(drafts, native)
    assert launch.run is not None, said(launch.result)
    run_id = launch.run
    launched = _by_head(drafts)
    asked = len(approval_questions(bench_))
    designed = str(road.item(bench_, "document", copy.design)["content"])
    turns = len(bench_.turn_log.read_text(encoding="utf-8").splitlines())

    sent = {
        "ended-unsafe": _reply(drafts, run_id, _drop("route", closing=True)),
        "ended-closed": _reply(drafts, run_id, _drop("docs", closing=True)),
    }
    live = _live(drafts, run_id, sent)
    sent["ended-ordinary"] = _reply(drafts, run_id, _drop("route", closing=False))

    prompts = [
        str(json.loads(line).get("prompt"))
        for line in bench_.turn_log.read_text(encoding="utf-8").splitlines()[turns:]
    ]
    return Walked(
        launched,
        sent,
        live,
        node_states(bench_, run_id),
        (asked, len(approval_questions(bench_))),
        (designed, str(road.item(bench_, "document", copy.design)["content"])),
        [prompt[:200] for prompt in prompts if any(task in prompt for task in DESIGN_TASKS)],
    )


@pytest.fixture(scope="module")
def walked(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Walked]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("withdrawal-edit")
    # llmlint: ignore[e2e_not_mocked] Only the remote host's decisioning and transport, at onevcs's own seam; the recipes and engine under test run unmocked.  # noqa: E501 - a directive is one line
    drafts = drafts_bench(tmp, oneharness_bin, "e2e-withdrawal-edit")
    try:
        yield _walk(drafts, f"withdrawn-{os.getpid()}")
    finally:
        road.stopped(drafts.bench)


def _refused(sent: Sent, kept: dict[str, str]) -> None:
    assert sent.result.returncode == REFUSED, said(sent.result)
    assert all(sent.changes[node] == "OPEN" for node in kept), (sent.changes, said(sent.result))


def test_the_first_launch_left_two_open_drafts(walked: Walked) -> None:
    assert walked.launched == {"route": "OPEN", "docs": "OPEN"}, walked.launched


def test_a_closing_drop_under_a_retained_stacked_draft_is_refused_on_an_ended_run(
    walked: Walked,
) -> None:
    _refused(walked.sent["ended-unsafe"], {"route": "OPEN", "docs": "OPEN"})


def test_a_closing_drop_closes_the_draft_of_an_ended_run(walked: Walked) -> None:
    sent = walked.sent["ended-closed"]
    assert sent.result.returncode == 0, said(sent.result)
    assert sent.changes == {"route": "OPEN", "docs": "CLOSED"}, (sent.changes, said(sent.result))
    assert "docs" not in sent.branches and "route" in sent.branches, sent.branches


def test_the_live_edits_were_answered_while_the_driver_still_drove_the_run(
    walked: Walked,
) -> None:
    assert walked.live, walked.nodes


def test_a_closing_drop_under_a_retained_stacked_draft_is_refused_on_a_live_run(
    walked: Walked,
) -> None:
    _refused(walked.sent["live-unsafe"], {"route": "OPEN", "notes": "OPEN", "extra": "OPEN"})


def test_a_closing_drop_closes_the_draft_of_a_live_run(walked: Walked) -> None:
    sent = walked.sent["live-closed"]
    assert sent.result.returncode == 0, said(sent.result)
    assert sent.changes["notes"] == "CLOSED", (sent.changes, said(sent.result))
    assert sent.changes["route"] == sent.changes["extra"] == "OPEN", sent.changes
    assert "notes" not in sent.branches and "extra" in sent.branches, sent.branches


def test_an_ordinary_drop_preserves_the_draft_on_a_live_run(walked: Walked) -> None:
    sent = walked.sent["live-ordinary"]
    assert sent.result.returncode == 0, said(sent.result)
    assert sent.changes["extra"] == "OPEN", (sent.changes, said(sent.result))
    assert "extra" in sent.branches, sent.branches
    assert "extra" not in walked.nodes, walked.nodes


def test_an_ordinary_drop_preserves_the_draft_on_an_ended_run(walked: Walked) -> None:
    sent = walked.sent["ended-ordinary"]
    assert sent.result.returncode == 0, said(sent.result)
    assert sent.changes["route"] == "OPEN", (sent.changes, said(sent.result))
    assert "route" in sent.branches, sent.branches
    assert set(walked.nodes) == {"hold"}, walked.nodes


def test_no_withdrawal_asks_for_approval_or_writes_the_design(walked: Walked) -> None:
    before, after = walked.questions
    assert after == before, walked.questions
    assert walked.design_turns == [], walked.design_turns
    assert walked.design[1] == walked.design[0]
    assert all("design-approval" not in said(one.result) for one in walked.sent.values())
