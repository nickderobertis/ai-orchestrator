"""A plan reviewed here and copied to Linear launches after its one design approval.

Linear stores a task, a project and a document in Markdown of its own spelling, so the text
a review judged is not, byte for byte, the text its Linear copy holds. The adopted plan store
(`config/onetaskgraph.version`) carries each review onto the copy for the content the tracker
stores, and keeps an approval recorded on the copy through an unchanged re-copy, where the
rewrite keeps the meaning; an edit that changes the meaning still voids the record it touches
and no other.

Everything is real but the paid model and Linear's API: this host's recipes, templates,
review hook and launch gate on a `planning_bench` host, the locked plan-store CLI the recipes
run, and the pinned engine, whose own linked plan store reads the copied records twice —
`just review-plan-records` over the copy and the launch itself. Linear is the loopback wire
`tests/linear_board.py` serves, which stores each long form as `MEASURED_REWRITES` records
Linear storing it, declared as the example user layer declares an organization's plans
tracker and keyed by the one Linear credential a launch hands its driver.

`kept` is the road with nothing edited, and `edited` a second plan, on a host and team of
its own, whose task, description and design document change after its approval.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NamedTuple

import copied_clearance as road
import onetaskgraph_user_layer
import pytest
from copied_clearance import APPROVAL, REVIEW
from linear_board import LinearBoard, linear_board
from planning_bench import Bench, bench

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("linear-copy-clearance"),
]

#: The example user layer's Linear source an organization's plans land on.
LINEAR = onetaskgraph_user_layer.ORGANIZATION_PLANS
#: The one Linear credential name `scripts/dispatch-env.sh` hands a launch's driver, which
#: the journey's layer names in place of the example's own so the launch can read the copy.
DRIVER_LINEAR_KEY_ENV = "HELLOPATIENT_LINEAR_API_KEY"


def _layer(endpoint: str) -> dict[str, Any]:
    """A user layer declaring the example's Linear plans source alone, served at ``endpoint``."""
    declared = dict(onetaskgraph_user_layer.example()["sources"][LINEAR])
    declared["config"] = {
        **declared["config"],
        "endpoint": endpoint,
        "api_key_env": DRIVER_LINEAR_KEY_ENV,
    }
    # Human tasks go to the bench's own local source, so the tracker projects none.
    del declared["task_projection"]
    return {"sources": {LINEAR: declared}}


class Hosted(NamedTuple):
    """A planning host whose user layer declares the Linear tracker, and that tracker's wire."""

    bench: Bench
    board: LinearBoard


@contextmanager
def _hosted(tmp: Path, oneharness_bin: str, session: str) -> Iterator[Hosted]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    # llmlint: ignore[e2e_not_mocked] Only Linear's HTTP API is substituted, by a wire that stores what the plan store writes as Linear stores it.  # noqa: E501 - a directive is one line
    with linear_board() as board:
        layer = _layer(board.endpoint)
        settings = {
            f"sources.{LINEAR}.config.{key}": value
            for key, value in layer["sources"][LINEAR]["config"].items()
        }
        bench_ = bench(
            tmp,
            oneharness_bin,
            session,
            **board.environment(LINEAR, settings),
            XDG_CONFIG_HOME=str(onetaskgraph_user_layer.installed(tmp / "config-home", layer)),
        )
        try:
            yield Hosted(bench_, board)
        finally:
            road.stopped(bench_)


class Kept(NamedTuple):
    road: road.Kept
    #: Every record the wire stored other than as it was sent, by its native id.
    rewritten: frozenset[str]


@pytest.fixture(scope="module")
def kept(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Kept]:
    tmp = tmp_path_factory.mktemp("linear-kept")
    with _hosted(tmp, oneharness_bin, "e2e-linear-kept") as hosted:
        travelled = road.kept(hosted.bench, f"kept-{os.getpid()}", LINEAR)
        rewritten = frozenset(
            str(request["written"]) for request in hosted.board.requests() if request["rewritten"]
        )
        yield Kept(travelled, rewritten)


@pytest.fixture(scope="module")
def edited(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[road.Edited]:
    """Its own host and team: the two plans' tasks carry the same titles."""
    tmp = tmp_path_factory.mktemp("linear-edited")
    with _hosted(tmp, oneharness_bin, "e2e-linear-edited") as hosted:
        yield road.edited(hosted.bench, f"edited-{os.getpid()}", LINEAR)


def test_linear_stores_every_record_of_the_plan_in_its_own_markdown(kept: Kept) -> None:
    """The wire rewrote the project, both tasks and the design document, not echoed them."""
    natives = {role: one.split(":", 1)[1] for role, one in kept.road.copy.named().items()}
    echoed = sorted(role for role, native in natives.items() if native not in kept.rewritten)
    assert not echoed, f"Linear stored {echoed} exactly as sent, so no rewrite was survived"


def test_the_review_travels_to_the_copy_and_the_engine_reads_it_valid(kept: Kept) -> None:
    """Each record's review is the one recorded in `authoring`, and the engine judges nothing."""
    travelled = kept.road
    assert len(travelled.reviewed) == 3, travelled.reviewed
    for role in ("project", "route", "docs"):
        ours, theirs = travelled.source_attested[role], travelled.copy_attested[role]
        assert isinstance(ours, dict) and isinstance(theirs, dict), (role, ours, theirs)
        for field in ("kind", "by", "at", "bar", "excludes"):
            assert theirs[REVIEW][field] == ours[REVIEW][field], (role, field, theirs, ours)
    read = travelled.engine_read
    assert read.returncode == 0, read.stdout + read.stderr
    assert "reviewed 0 records" in read.stdout, read.stdout
    assert "3 already held a valid plan-review attestation" in read.stdout, read.stdout


def test_the_copy_is_refused_only_for_its_missing_approval(kept: Kept) -> None:
    unapproved = kept.road.unapproved
    assert unapproved.result.returncode != 0 and unapproved.run is None, unapproved.result.stderr
    assert unapproved.refusals(kept.road.copy) == {REVIEW: [], APPROVAL: ["design"]}, (
        unapproved.result.stderr
    )


def test_an_approval_recorded_on_the_copy_survives_the_unchanged_recopy(kept: Kept) -> None:
    """The approval is the copy's alone, and the re-copy leaves every record's clearance."""
    travelled = kept.road
    assert travelled.source_attested["design"] is None, travelled.source_attested
    approval = travelled.approved["design"]
    assert isinstance(approval, dict) and approval[APPROVAL]["by"] == "approve-design", approval
    assert travelled.recopied == travelled.approved


def test_the_copy_launches_with_no_second_review_or_approval(kept: Kept) -> None:
    """One launch, settled, after which nothing was judged, attested again or asked of a person."""
    travelled = kept.road
    launch = travelled.launch.result
    assert launch.returncode == 0, launch.stdout + launch.stderr
    assert travelled.nodes == {road.ROUTE: "done", road.DOCS: "done"}, travelled.nodes
    assert travelled.judged_after_review == [], travelled.judged_after_review
    assert travelled.finished == travelled.approved
    assert travelled.human_items == [], travelled.human_items


def test_an_edited_task_and_description_alone_need_review_again(edited: road.Edited) -> None:
    """The gate names the two edited records; the review judges those two and no sibling."""
    refused = edited.text_edited
    assert refused.result.returncode != 0 and refused.run is None, refused.result.stderr
    assert refused.refusals(edited.copy) == {REVIEW: ["project", "route"], APPROVAL: []}, (
        refused.result.stderr
    )
    assert len(edited.rereviewed) == 2, edited.rereviewed
    assert sum(road.TASK_EDIT in prompt for prompt in edited.rereviewed) == 1
    assert sum(road.PROJECT_EDIT in prompt for prompt in edited.rereviewed) == 1


def test_an_edited_design_alone_needs_approval_again_before_the_launch(
    edited: road.Edited,
) -> None:
    """The renewed reviews stand, the changed design is refused, and its approval launches it."""
    refused = edited.design_edited
    assert refused.result.returncode != 0 and refused.run is None, refused.result.stderr
    assert refused.refusals(edited.copy) == {REVIEW: [], APPROVAL: ["design"]}, (
        refused.result.stderr
    )
    launch = edited.launch.result
    assert launch.returncode == 0, launch.stdout + launch.stderr
    assert edited.nodes == {road.ROUTE: "done", road.DOCS: "done"}, edited.nodes
    assert edited.judged_after_rereview == [], edited.judged_after_rereview
