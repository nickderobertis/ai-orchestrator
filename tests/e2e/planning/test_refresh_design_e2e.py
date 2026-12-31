"""`just refresh-design` regenerates a plan's design document in place, and nothing else.

One plan is authored, designed with its dependency-graph image and reviewed in `authoring`,
and copied onto a board. `just refresh-design` runs twice, each time through the real flow:
the recipe creates `templates/planning/refresh-design.md.j2`'s project and launches it, the
design step is dispatched on `graphs/design-doc.yaml` with the real `templates/planning/
design.md.j2` task, and its doubled writer runs exactly what that task names — `onepipeline
template resolve design-doc` piped into `onetaskgraph document render <document>` — before the
output review renews the document's review.

* **Before the first launch**, over the `authoring` plan whose design the user approved: the
  document is rewritten in place with its image kept, no task or the description changes, no
  approval question is raised, and the launch is then refused until the user approves the
  document as it now stands.
* **After the first launch**, over the board copy itself: the board's document is rewritten
  where it lives with its image kept, the `authoring` document it was copied from is left as
  it was, nothing else changes, no question is raised, and the plan launches again at once.

Everything is real but the paid model: the recipes, the engine, the plan store and the launch
gate run as installed in a copy of this checkout (`planning_bench`).
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from collections.abc import Iterator
from typing import Any, NamedTuple

import copied_clearance as road
import design_approval
import plan_words
import pytest
from copied_clearance import APPROVAL, REVIEW, Launch, QualifiedId, Records
from drafting import RESOLVE, STORE
from planning_bench import BOARD, Bench, bench, just, mark, runs_of, store_json
from post_launch import approval_questions, launched_before, said

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("refresh-design"),
]

#: The phrase only the refresh's design task carries, which the doubled writer acts on.
REFRESH_MARKER = "Refresh the design document a person reviews the plan"
#: The dependency-graph image the design document holds as its asset.
IMAGE = "dag.svg"
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8"/></svg>\n'


class Snapshot(NamedTuple):
    """What a refresh must leave alone, and the document it must change."""

    tasks: dict[str, Any]
    project: Any
    document: str
    assets: list[str]


class Refreshed(NamedTuple):
    before: Snapshot
    done: subprocess.CompletedProcess[str]
    after: Snapshot
    questions_before: int
    questions_after: int
    #: Each run the refresh started, by id, with each of its nodes' status.
    runs: dict[str, dict[str, str]]


class Road(NamedTuple):
    source: Records
    copy: Records
    unlaunched: Refreshed
    refused: Launch
    first: Launch
    launched: Refreshed
    source_document_after_board_refresh: str
    continued: Launch


def _recipe(bench_: Bench, *arguments: str) -> None:
    done = just(bench_, *arguments)
    assert done.returncode == 0, f"just {' '.join(arguments)}\n{said(done)}"


def _snapshot(bench_: Bench, held: Records) -> Snapshot:
    tasks = {
        role: {
            key: road.item(bench_, "task", task).get(key)
            for key in ("title", "content", "depends_on")
        }
        for role, task in (("route", held.route), ("docs", held.docs))
    }
    project = road.item(bench_, "project", held.project)
    shown = store_json(bench_, "document", "show", held.design)
    items, assets = shown["items"], shown.get("assets") or []
    assert isinstance(items, list) and len(items) == 1 and isinstance(assets, list), shown
    return Snapshot(
        tasks,
        {key: project.get(key) for key in ("title", "content")},
        str(items[0]["item"]["content"]),
        sorted(str(asset["name"]) for asset in assets),
    )


def _with_image(bench_: Bench, native: str) -> None:
    """The design document re-rendered with its dependency-graph image as an asset."""
    image = bench_.checkout / IMAGE
    image.write_text(SVG, encoding="utf-8")
    road.sh(
        bench_,
        f"{RESOLVE} design-doc --json | {STORE} document render authoring:{native}-design "
        f"--template-loader - --var dag_image={IMAGE} --asset {shlex.quote(str(image))} "
        "--no-interactive > /dev/null",
    )
    image.unlink()


def _refreshed(bench_: Bench, plan: QualifiedId, held: Records, words: str) -> Refreshed:
    """`just refresh-design` over ``plan``, its doubled writer rendering ``words`` as `what`.

    The writer answers every variable, as its task says, since a board copy keeps no stored
    answers to fill the rest from, and gives no `--asset`, its image unchanged.
    """
    mark(
        bench_,
        REFRESH_MARKER,
        f"{STORE} project graph {plan} --format json --group-by orchestrator.unit "
        "--no-interactive > .refresh-graph.json",
        f"{RESOLVE} design-doc --json | {STORE} document render {held.design} "
        f"--template-loader - --var {shlex.quote('what=' + words)} --var why=Y "
        f"{plan_words.goals_flags()} --var architecture=A --var 'units=[]' "
        """--var 'acceptance_criteria=["Operators can poll the route."]' """
        f'--var "graph=$(cat .refresh-graph.json)" --var dag_image={IMAGE} --no-interactive',
        "rm -f .refresh-graph.json",
    )
    before = _snapshot(bench_, held)
    asked = len(approval_questions(bench_))
    runs = set(runs_of(bench_))
    done = just(bench_, "refresh-design", plan, BOARD, seconds=1500)
    started = [
        one
        for one in runs_of(bench_)
        if one not in runs and one != "human-items" and not one.startswith(".")
    ]
    return Refreshed(
        before,
        done,
        _snapshot(bench_, held),
        asked,
        len(approval_questions(bench_)),
        {one: road.node_states(bench_, one) for one in started},
    )


def _road(bench_: Bench, native: str) -> Road:
    plan = road.authored(bench_, native)
    road.designed(bench_, native)
    _with_image(bench_, native)
    _recipe(bench_, "review-plan", plan, BOARD)
    copy = road.copied(bench_, plan, BOARD)
    source = road.records(bench_, plan)

    # An `authoring` plan launched where it was written has no copy step, so no planning run
    # raises a question to answer; this runs the real adapter an Approve answer runs.
    # llmlint: ignore[tests_mirror_real_usage] No planning run asks for an authoring plan.
    design_approval.approved_without_a_run(bench_, plan)
    unlaunched = _refreshed(bench_, plan, source, f"REFRESHED-BEFORE-LAUNCH {native}")
    refused = road.launched(bench_, plan)

    road.approved_on_question(bench_, plan, native, BOARD, "planning")
    first = road.launched(bench_, copy.project)
    assert launched_before(bench_, copy.project), said(first.result)
    source_before = _snapshot(bench_, source).document
    launched = _refreshed(bench_, copy.project, copy, f"REFRESHED-AFTER-LAUNCH {native}")
    source_after = _snapshot(bench_, source).document
    assert source_after == source_before, "the board refresh rewrote the authoring document"
    continued = road.launched(bench_, copy.project)
    return Road(source, copy, unlaunched, refused, first, launched, source_after, continued)


@pytest.fixture(scope="module")
def walked(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Road]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("refresh-design")
    bench_ = bench(tmp, oneharness_bin, "e2e-refresh-design")
    try:
        yield _road(bench_, f"refresh-{os.getpid()}")
    finally:
        road.stopped(bench_)


@pytest.mark.parametrize("name", ["unlaunched", "launched"])
def test_a_refresh_rewrites_the_document_in_place_keeping_its_image(
    walked: Road, name: str
) -> None:
    refreshed: Refreshed = getattr(walked, name)
    assert refreshed.done.returncode == 0, said(refreshed.done)
    words = {"unlaunched": "REFRESHED-BEFORE-LAUNCH", "launched": "REFRESHED-AFTER-LAUNCH"}[name]
    assert words not in refreshed.before.document, refreshed.before.document[:400]
    assert words in refreshed.after.document, refreshed.after.document[:400]
    assert refreshed.before.assets == [IMAGE], refreshed.before.assets
    assert refreshed.after.assets == [IMAGE], refreshed.after.assets
    assert f"./{IMAGE}" in refreshed.after.document, refreshed.after.document[:400]


@pytest.mark.parametrize("name", ["unlaunched", "launched"])
def test_a_refresh_rewrites_no_task_nor_the_description_and_asks_nothing(
    walked: Road, name: str
) -> None:
    refreshed: Refreshed = getattr(walked, name)
    assert refreshed.after.tasks == refreshed.before.tasks
    assert refreshed.after.project == refreshed.before.project
    assert refreshed.questions_after == refreshed.questions_before, said(refreshed.done)


@pytest.mark.parametrize("name", ["unlaunched", "launched"])
def test_a_refresh_runs_the_design_writer_and_the_output_review_alone(
    walked: Road, name: str
) -> None:
    refreshed: Refreshed = getattr(walked, name)
    assert list(refreshed.runs.values()) == [{"design": "done", "review-outputs": "done"}], (
        refreshed.runs,
        said(refreshed.done)[-3000:],
    )


def test_before_the_first_launch_the_refreshed_document_still_needs_approval(walked: Road) -> None:
    refused = walked.refused
    assert refused.result.returncode != 0 and refused.run is None, said(refused.result)
    assert refused.refusals(walked.source) == {REVIEW: [], APPROVAL: ["design"]}, said(
        refused.result
    )


def test_after_the_first_launch_a_refresh_holds_no_work_back(walked: Road) -> None:
    assert walked.first.result.returncode == 0, said(walked.first.result)
    continued = walked.continued
    assert continued.result.returncode == 0 and continued.run is not None, said(continued.result)
    assert "plan-attestation-check" not in continued.result.stderr, continued.result.stderr
