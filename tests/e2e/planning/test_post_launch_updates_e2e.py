"""A plan whose run has completed is updated through that run, exactly as a live one is.

A plan is authored, designed, reviewed and copied onto a board, its board copy approved, and
launched with `just orchestrate`; it completes with `route` and `docs` as stacked draft change
requests (`drafts_bench`). Then, with nothing driving the run, each update is a live edit sent
with `just channel-reply` and driven with `just orchestrate --adopt`, as
`docs/repo-lifecycle.md` says an update after the first launch is:

* **Rework.** `route` is reworked: its replacement continues `route`'s branch and its draft
  change request, which moves rather than being replaced, and `docs`'s draft, stacked on it,
  is restacked onto the reworked branch.
* **An added step.** A node added behind `docs` runs as new work, opening its own draft
  stacked on `docs`'s.
* **A landed follow-on.** Once a person merges `route`'s change request, a node added behind
  it runs on a fresh branch with a change request of its own onto the base.

None of it dispatches the design writer or raises an approval question, and the design
document's bytes, in `authoring` and on the board, are what they were at launch.

Everything is real but the paid model and the host's transport and decisioning
(`drafts_bench`).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from typing import Any, NamedTuple

import copied_clearance as road
import fake_gh
import pytest
from copied_clearance import Records
from drafts_bench import (
    REPOSITORY,
    Drafts,
    changes,
    drafts_bench,
    journal,
    launched_with_drafts,
    mark_commit,
    origin_log,
    settlements,
)
from planning_bench import just, run
from post_launch import Design, DesignPair, Questions, approval_questions, said

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("post-launch-updates"),
]

#: The markers each update's worker acts on, and the subjects of the commits it makes.
REWORK, REWORKED = "REWORK-ROUTE: report uptime too.", "feat: report uptime from the route"
ADDED, ADDED_COMMIT = "ADDED-STEP: link the docs.", "docs: link the health route docs"
FOLLOW, FOLLOW_COMMIT = "FOLLOW-ON: time the route.", "feat: time the health route"
#: Phrases only a design writer's task carries.
DESIGN_TASKS = ("Write the design document a person", "Refresh the design document a person")


class Step(NamedTuple):
    """One update: the reply that carried it, the adoption that drove it, and what the run and
    the host held afterwards."""

    reply: subprocess.CompletedProcess[str]
    adopted: subprocess.CompletedProcess[str]
    nodes: dict[str, dict[str, Any]]
    changes: list[dict[str, Any]]
    #: The commit subjects each open change request's branch held on the origin, by branch.
    logs: dict[str, list[str]]


class Walked(NamedTuple):
    drafts: Drafts
    run: str
    copy: Records
    launched_nodes: dict[str, dict[str, Any]]
    launched_changes: list[dict[str, Any]]
    reworked: Step
    added: Step
    followed: Step
    questions: Questions
    #: The design documents at launch, then once every update was driven.
    design_before: DesignPair
    design_after: DesignPair
    design_turns: list[str]
    runs: list[str]


def _node(op: dict[str, object]) -> dict[str, object]:
    return {"version": 4, "author": "planner", "commands": [op]}


def _task(what: str) -> str:
    return (
        f"## What\n\n{what}\n\n## Why\n\nOperators need it.\n\n"
        "## Acceptance criteria\n\n- A request-level test drives the route.\n"
    )


def _added(node: str, what: str, deps: list[str]) -> dict[str, object]:
    return _node(
        {
            "op": "add",
            "node": {
                "id": node,
                "persona": "engineer",
                "task": _task(what),
                "deps": deps,
                "repo": f"github.com/{REPOSITORY}",
                "execution_checkout": "execution",
            },
        }
    )


def _step(drafts: Drafts, run_id: str, envelope: dict[str, object]) -> Step:
    bench_ = drafts.bench
    reply = run(bench_, "just", "channel-reply", run_id, input_text=json.dumps(envelope))
    adopted = just(bench_, "orchestrate", "--adopt", run_id, seconds=1500)
    found = changes(drafts)
    logs = {
        str(one["head"]): origin_log(drafts, str(one["head"]))
        for one in found
        if one["state"] == "OPEN"
    }
    return Step(reply, adopted, settlements(bench_, run_id), found, logs)


def _design(drafts: Drafts, held: Records) -> Design:
    item = road.item(drafts.bench, "document", held.design)
    template = json.dumps(item.get("metadata", {}).get("onetaskgraph.template"))
    return Design(str(item["content"]), template)


def _walk(drafts: Drafts, native: str) -> Walked:
    bench_ = drafts.bench
    plan, copy, launch = launched_with_drafts(drafts, native)
    assert launch.run is not None
    run_id = launch.run
    source = road.records(bench_, plan)
    launched_nodes, launched_changes = settlements(bench_, run_id), changes(drafts)
    asked = len(approval_questions(bench_))
    designed = DesignPair(_design(drafts, source), _design(drafts, copy))
    turns = len(bench_.turn_log.read_text(encoding="utf-8").splitlines())
    before = set(os.listdir(bench_.runs))

    mark_commit(bench_, REWORK, "uptime.txt", REWORKED)
    reworked = _step(
        drafts,
        run_id,
        _node(
            {
                "op": "rework",
                "id": "route",
                "reason": "it should report uptime",
                "instruction": REWORK,
            }
        ),
    )
    mark_commit(bench_, ADDED, "links.txt", ADDED_COMMIT)
    added = _step(drafts, run_id, _added("links", ADDED, ["docs"]))

    route = next(one for one in reworked.changes if one["base"] == "main")
    fake_gh.merged_by_person(
        drafts.state, REPOSITORY, drafts.origin, number=int(route["number"]), closes=[]
    )
    mark_commit(bench_, FOLLOW, "timing.txt", FOLLOW_COMMIT)
    followed = _step(drafts, run_id, _added("timing", FOLLOW, ["route-rework-1"]))

    prompts = [
        str(json.loads(line).get("prompt"))
        for line in bench_.turn_log.read_text(encoding="utf-8").splitlines()[turns:]
    ]
    return Walked(
        drafts,
        run_id,
        copy,
        launched_nodes,
        launched_changes,
        reworked,
        added,
        followed,
        Questions(asked, len(approval_questions(bench_))),
        designed,
        DesignPair(_design(drafts, source), _design(drafts, copy)),
        [prompt[:200] for prompt in prompts if any(task in prompt for task in DESIGN_TASKS)],
        sorted(set(os.listdir(bench_.runs)) - before),
    )


@pytest.fixture(scope="module")
def walked(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Walked]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("post-launch-updates")
    drafts = drafts_bench(tmp, oneharness_bin, "e2e-post-launch-updates")
    try:
        yield _walk(drafts, f"post-{os.getpid()}")
    finally:
        road.stopped(drafts.bench)


def _change(found: list[dict[str, Any]], head_suffix: str) -> dict[str, Any]:
    (change,) = [one for one in found if str(one["head"]).endswith(head_suffix)]
    return change


def test_the_first_launch_left_two_stacked_drafts(walked: Walked) -> None:
    nodes = walked.launched_nodes
    assert {node: nodes[node]["outcome"] for node in ("route", "docs")} == {
        "route": "change-review-draft",
        "docs": "change-review-draft",
    }, nodes
    route, docs = (
        _change(walked.launched_changes, "/route"),
        _change(walked.launched_changes, "/docs"),
    )
    assert route["base"] == "main" and docs["base"] == route["head"], walked.launched_changes
    assert route["isDraft"] and docs["isDraft"], walked.launched_changes


def test_a_rework_of_a_completed_run_moves_the_same_draft(walked: Walked) -> None:
    step = walked.reworked
    assert step.reply.returncode == 0, said(step.reply)
    assert step.adopted.returncode == 0, said(step.adopted)
    assert step.nodes["route-rework-1"]["status"] == "done", step.nodes
    before, after = _change(walked.launched_changes, "/route"), _change(step.changes, "/route")
    assert len(step.changes) == len(walked.launched_changes) == 2, step.changes
    assert after["number"] == before["number"] and after["state"] == "OPEN", after
    # The same branch, continued: the first dispatch's commit with the rework's on top.
    assert after["head"] == before["head"], after
    log = step.logs[after["head"]]
    assert log[:1] == [REWORKED] and "feat: add the health route" in log, log


def test_the_draft_stacked_on_a_reworked_one_is_restacked(walked: Walked) -> None:
    step = walked.reworked
    restacked = [
        one
        for one in journal(walked.drafts.bench, walked.run)
        if one.get("kind") == "node-restacked" and "docs" in json.dumps(one.get("payload"))
    ]
    assert restacked, [one.get("kind") for one in journal(walked.drafts.bench, walked.run)]
    docs = _change(step.changes, "/docs")
    assert docs["number"] == _change(walked.launched_changes, "/docs")["number"], docs
    assert REWORKED in step.logs[docs["head"]], docs


def test_an_added_step_runs_as_new_work_stacked_on_the_draft_it_depends_on(
    walked: Walked,
) -> None:
    step = walked.added
    assert step.reply.returncode == 0, said(step.reply)
    assert step.adopted.returncode == 0, said(step.adopted)
    assert step.nodes["links"]["status"] == "done", step.nodes
    links = _change(step.changes, "/links")
    assert links["base"] == _change(step.changes, "/docs")["head"], step.changes
    assert ADDED_COMMIT in step.logs[links["head"]], links


def test_a_step_added_behind_landed_work_runs_as_a_follow_on_onto_the_base(
    walked: Walked,
) -> None:
    step = walked.followed
    assert step.reply.returncode == 0, said(step.reply)
    assert step.adopted.returncode == 0, said(step.adopted)
    assert step.nodes["timing"]["status"] == "done", step.nodes
    timing = _change(step.changes, "/timing")
    assert timing["base"] == "main", step.changes
    assert timing["number"] not in [one["number"] for one in walked.added.changes], timing
    assert FOLLOW_COMMIT in step.logs[timing["head"]], timing


def test_no_update_dispatches_a_design_writer_or_asks_for_approval(walked: Walked) -> None:
    assert walked.design_turns == [], walked.design_turns
    assert walked.questions.after == walked.questions.before, walked.questions
    assert not [one for one in walked.runs if one.endswith(("-design", "-finishing"))], walked.runs


def test_no_update_changes_the_design_documents_bytes(walked: Walked) -> None:
    assert walked.design_after == walked.design_before
