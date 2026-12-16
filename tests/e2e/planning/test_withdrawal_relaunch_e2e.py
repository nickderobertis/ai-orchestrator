"""A node of a launched plan is withdrawn on its board copy, and the relaunch closes its draft.

A plan completes its first launch with `route` and `docs` as stacked draft change requests
(`drafts_bench`). Until the engine takes a withdrawal as a live edit, withdrawing a node is
setting its board task `cancelled` with `just plans task status set`, renewing the reviews
that voids with `just review-plan` over the board copy, and launching the board copy again with
`just orchestrate`, as `docs/repo-lifecycle.md` says — never `just finish-plan`:

* **Stack safety.** With `route` withdrawn while `docs`'s unlanded draft is stacked on it, the
  relaunch is refused by the engine's own load of the plan, and both drafts stay open.
* **Withdrawal.** With `route` kept and `docs` withdrawn, the relaunch closes `docs`'s change
  request and deletes its branch, and leaves `route`'s draft open.

Neither relaunch asks for the design's approval, dispatches a design writer or changes the
design document's bytes.

Everything is real but the paid model and the host's transport and decisioning
(`drafts_bench`).
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterator
from typing import Any, NamedTuple

import copied_clearance as road
import pytest
from copied_clearance import Launch, QualifiedId, Records
from drafts_bench import Drafts, changes, drafts_bench, launched_with_drafts, settlements
from planning_bench import BOARD, just, run
from post_launch import Questions, approval_questions, said

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("withdrawal-relaunch"),
]

#: Phrases only a design writer's task carries.
DESIGN_TASKS = ("Write the design document a person", "Refresh the design document a person")


class Walked(NamedTuple):
    drafts: Drafts
    copy: Records
    launched: list[dict[str, Any]]
    unsafe: Launch
    after_unsafe: list[dict[str, Any]]
    withdrawn: Launch
    after_withdrawn: list[dict[str, Any]]
    withdrawn_nodes: dict[str, dict[str, Any]]
    branches: list[str]
    questions: Questions
    #: The board copy's design document content at the first launch, then after the relaunches.
    design_before: str
    design_after: str
    design_turns: list[str]


def _status(drafts: Drafts, task: QualifiedId, status: str) -> None:
    done = just(drafts.bench, "plans", "task", "status", "set", task, status, "--no-interactive")
    assert done.returncode == 0, said(done)


def _branches(drafts: Drafts) -> list[str]:
    done = run(
        drafts.bench,
        *("git", "--git-dir", str(drafts.origin), "for-each-ref", "--format=%(refname:short)"),
        "refs/heads",
    )
    assert done.returncode == 0, said(done)
    return done.stdout.split()


def _relaunched(drafts: Drafts, copy: Records) -> Launch:
    reviewed = just(drafts.bench, "review-plan", copy.project, BOARD)
    assert reviewed.returncode == 0, said(reviewed)
    return road.launched(drafts.bench, copy.project)


def _walk(drafts: Drafts, native: str) -> Walked:
    bench_ = drafts.bench
    _, copy, launch = launched_with_drafts(drafts, native)
    launched = changes(drafts)
    asked = len(approval_questions(bench_))
    designed = str(road.item(bench_, "document", copy.design)["content"])
    turns = len(bench_.turn_log.read_text(encoding="utf-8").splitlines())
    route_status = str(road.item(bench_, "task", copy.route)["status"]["category"])

    _status(drafts, copy.route, "cancelled")
    unsafe = road.launched(bench_, copy.project)
    after_unsafe = changes(drafts)

    _status(drafts, copy.route, route_status)
    _status(drafts, copy.docs, "cancelled")
    withdrawn = _relaunched(drafts, copy)
    prompts = [
        str(json.loads(line).get("prompt"))
        for line in bench_.turn_log.read_text(encoding="utf-8").splitlines()[turns:]
    ]
    return Walked(
        drafts,
        copy,
        launched,
        unsafe,
        after_unsafe,
        withdrawn,
        changes(drafts),
        settlements(bench_, withdrawn.run) if withdrawn.run else {},
        _branches(drafts),
        Questions(asked, len(approval_questions(bench_))),
        designed,
        str(road.item(bench_, "document", copy.design)["content"]),
        [prompt[:200] for prompt in prompts if any(task in prompt for task in DESIGN_TASKS)],
    )


@pytest.fixture(scope="module")
def walked(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Walked]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("withdrawal-relaunch")
    drafts = drafts_bench(tmp, oneharness_bin, "e2e-withdrawal-relaunch")
    try:
        yield _walk(drafts, f"withdrawn-{os.getpid()}")
    finally:
        road.stopped(drafts.bench)


def _by_head(found: list[dict[str, Any]]) -> dict[str, str]:
    return {str(one["head"]).rsplit("/", 1)[-1]: str(one["state"]) for one in found}


def test_the_first_launch_left_two_open_drafts(walked: Walked) -> None:
    assert _by_head(walked.launched) == {"route": "OPEN", "docs": "OPEN"}, walked.launched


def test_withdrawing_a_node_a_retained_draft_is_stacked_on_is_refused(walked: Walked) -> None:
    unsafe = walked.unsafe
    assert unsafe.result.returncode != 0 and unsafe.run is None, said(unsafe.result)
    # The engine's own load refuses it, naming the draft and the withdrawn parent.
    assert "moving a stacked draft off a removed parent is not supported" in said(unsafe.result), (
        said(unsafe.result)
    )
    assert str(walked.copy.docs) in said(unsafe.result), said(unsafe.result)
    assert _by_head(walked.after_unsafe) == {"route": "OPEN", "docs": "OPEN"}


def test_the_relaunch_closes_the_withdrawn_draft_and_keeps_the_rest(walked: Walked) -> None:
    withdrawn = walked.withdrawn
    assert withdrawn.result.returncode == 0 and withdrawn.run is not None, said(withdrawn.result)
    assert _by_head(walked.after_withdrawn) == {"route": "OPEN", "docs": "CLOSED"}, (
        walked.after_withdrawn,
        said(withdrawn.result),
    )
    # The withdrawal settles nothing new: only the kept node's settlement is continued.
    assert set(walked.withdrawn_nodes) == {"route"}, walked.withdrawn_nodes
    assert not [one for one in walked.branches if one.endswith("/docs")], walked.branches
    assert [one for one in walked.branches if one.endswith("/route")], walked.branches


def test_no_relaunch_asks_for_approval_or_writes_the_design(walked: Walked) -> None:
    assert walked.questions.after == walked.questions.before, walked.questions
    assert walked.design_turns == [], walked.design_turns
    assert walked.design_after == walked.design_before
    assert "design-approval" not in said(walked.withdrawn.result), said(walked.withdrawn.result)
