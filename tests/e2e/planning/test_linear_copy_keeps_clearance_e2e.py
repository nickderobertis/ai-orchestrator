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

import json
import os
from collections.abc import Iterator
from typing import NamedTuple

import copied_clearance as road
import pytest
from copied_clearance import APPROVAL, REVIEW
from linear_board import MEASURED_REWRITES, linear_stored

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("linear-copy-clearance"),
]

LINEAR = road.LINEAR


class RecordContents(NamedTuple):
    authored: str
    copied: str


class Kept(NamedTuple):
    road: road.Kept
    #: Every record the wire stored other than as it was sent, by its native id.
    rewritten: frozenset[str]
    #: The body of every comment Linear holds on the design document's project, once the road
    #: has launched.
    project_comments: list[str]
    design_url: str
    contents: dict[str, RecordContents]


@pytest.fixture(scope="module")
def kept(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Kept]:
    tmp = tmp_path_factory.mktemp("linear-kept")
    with road.linear_hosted(tmp, oneharness_bin, "e2e-linear-kept") as hosted:
        travelled = road.kept(hosted.bench, f"kept-{os.getpid()}", LINEAR)
        rewritten = frozenset(
            str(request["written"]) for request in hosted.board.requests() if request["rewritten"]
        )
        native = travelled.copy.design.split(":", 1)[1]
        contents = {
            role: RecordContents(
                str(road.item(hosted.bench, kind, travelled.source.named()[role])["content"]),
                str(road.item(hosted.bench, kind, copied)["content"]),
            )
            for role, copied in travelled.copy.named().items()
            for kind in [
                "project" if role == "project" else "document" if role == "design" else "task"
            ]
        }
        yield Kept(
            travelled,
            rewritten,
            hosted.board.document_project_comments(native),
            str(road.item(hosted.bench, "document", travelled.copy.design)["url"]),
            contents,
        )


@pytest.fixture(scope="module")
def edited(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[road.Edited]:
    """Its own host and team: the two plans' tasks carry the same titles."""
    tmp = tmp_path_factory.mktemp("linear-edited")
    with road.linear_hosted(tmp, oneharness_bin, "e2e-linear-edited") as hosted:
        yield road.edited(hosted.bench, f"edited-{os.getpid()}", LINEAR)


def test_linear_stores_every_record_of_the_plan_in_its_own_markdown(kept: Kept) -> None:
    """The wire rewrote the project, both tasks and the design document, not echoed them."""
    natives = {role: one.split(":", 1)[1] for role, one in kept.road.copy.named().items()}
    echoed = sorted(role for role, native in natives.items() if native not in kept.rewritten)
    assert not echoed, f"Linear stored {echoed} exactly as sent, so no rewrite was survived"


def test_every_record_exercises_all_seven_measured_rewrites(kept: Kept) -> None:
    stored = linear_stored(road.LINEAR_CONSTRUCTS, MEASURED_REWRITES)
    assert stored != road.LINEAR_CONSTRUCTS
    for role, (authored, copied) in kept.contents.items():
        assert road.LINEAR_CONSTRUCTS in authored, (role, authored)
        assert stored in copied, (role, copied)


def test_the_review_travels_to_the_copy_and_the_engine_reads_it_valid(kept: Kept) -> None:
    """Each record's review is the one recorded in `authoring`, and the engine judges nothing."""
    travelled = kept.road
    # judged_since uses judge_only_turns, which filters on the task/project framing.
    # Registered-output turns are counted separately by test_review_outputs_e2e.py.
    assert len(travelled.reviewed) == 3, travelled.reviewed
    for role in ("project", "route", "docs"):
        ours, theirs = travelled.source_attested[role], travelled.copy_attested[role]
        assert isinstance(ours, dict) and isinstance(theirs, dict), (role, ours, theirs)
        for field in ("kind", "by", "at", "bar", "excludes"):
            assert theirs[REVIEW][field] == ours[REVIEW][field], (role, field, theirs, ours)
    read = travelled.engine_read
    assert read.returncode == 0, read.stdout + read.stderr
    assert "reviewed 0 records" in read.stdout, read.stdout
    assert "4 already held a valid plan-review attestation" in read.stdout, read.stdout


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
    assert isinstance(approval, dict), approval
    said = json.loads(approval[APPROVAL]["note"])
    assert said["actor"].startswith("user:") and said["on_behalf_of"] is None, approval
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
    assert refused.refusals(edited.copy) == {
        REVIEW: ["design", "project", "route"],
        APPROVAL: [],
    }, refused.result.stderr
    for role in ("project", "route"):
        assert (
            f"{edited.copy.named()[role]}: plan-review is void (content-moved)"
            in refused.result.stderr
        ), refused.result.stderr
    assert len(edited.rereviewed) == 2, edited.rereviewed
    assert sum(road.TASK_EDIT in prompt for prompt in edited.rereviewed) == 1
    assert sum(road.PROJECT_EDIT in prompt for prompt in edited.rereviewed) == 1


def test_an_edited_design_alone_needs_approval_again_before_the_launch(
    edited: road.Edited,
) -> None:
    """The renewed reviews stand, the changed design is refused, and its approval launches it."""
    refused = edited.design_edited
    assert refused.result.returncode != 0 and refused.run is None, refused.result.stderr
    assert refused.refusals(edited.copy) == {REVIEW: ["design"], APPROVAL: ["design"]}, (
        refused.result.stderr
    )
    assert (
        f"{edited.copy.design}: design-approval is void (content-moved)" in refused.result.stderr
    ), refused.result.stderr
    launch = edited.launch.result
    assert launch.returncode == 0, launch.stdout + launch.stderr
    assert edited.nodes == {road.ROUTE: "done", road.DOCS: "done"}, edited.nodes
    assert edited.judged_after_rereview == [], edited.judged_after_rereview


def test_the_copy_carries_one_approval_comment_naming_its_approver(kept: Kept) -> None:
    """Linear refuses a comment thread on the document, so the approval is one comment on its
    project, linking the document and naming the approver; the re-copy and the launch added none."""
    approval = kept.road.approved["design"]
    assert isinstance(approval, dict), approval
    approver = road.approver(approval[APPROVAL])
    (comment,) = kept.project_comments
    line = road.linear_approval_line(comment, kept.design_url)
    assert "Design" in line and approver in line, (line, approver, comment)
