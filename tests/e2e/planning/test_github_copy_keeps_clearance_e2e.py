"""A plan reviewed here and copied to the `plans` GitHub board launches after its approval.

The same road `test_linear_copy_keeps_clearance_e2e.py` takes to Linear, onto the board every
plan of this repository is copied to: review in `authoring`, `just copy-plan`, the engine's
own review of the copy, the design question answered Approve, an unchanged re-copy, and `just
orchestrate` from the copy. GitHub keeps a long form as it is sent, so this is the road with
no rewrite to survive, held so the store that carries a review across Linear's formatting
still carries it here.

Everything is real but the paid model and GitHub's API: the board is the loopback GitHub
Projects board `tests/github_board.py` serves as the `plans` source, under a onetaskgraph user
layer of the journey's own so no host source is built.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterator
from typing import NamedTuple

import copied_clearance as road
import onetaskgraph_user_layer
import pytest
from copied_clearance import APPROVAL, REVIEW
from github_board import BOARD, _serving_board
from planning_bench import bench

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("github-copy-clearance"),
]

PLANS = "plans"


class Kept(NamedTuple):
    road: road.Kept
    #: The body of every comment the board holds on the design document's copy, once the
    #: road has launched.
    design_comments: list[str]


@pytest.fixture(scope="module")
def kept(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Kept]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("github-clearance")
    home = onetaskgraph_user_layer.installed(tmp / "config-home", {"sources": {}})
    # llmlint: ignore[e2e_not_mocked] Only GitHub's Projects API is substituted, by a board that stores what the plan store writes.  # noqa: E501 - a directive is one line
    with _serving_board() as remote:
        bench_ = bench(
            tmp,
            oneharness_bin,
            "e2e-github-clearance",
            **remote,
            XDG_CONFIG_HOME=str(home),
            # How fast a copy writes is the pacing journey's subject, not this one's.
            ONETASKGRAPH_SOURCES__PLANS__CONFIG__PACING__MIN_MUTATION_INTERVAL_MS="0",
        )
        try:
            travelled = road.kept(bench_, f"kept-{os.getpid()}", PLANS)
            native = travelled.copy.design.split(":", 1)[1]
            yield Kept(travelled, BOARD.comments_on(native))
        finally:
            road.stopped(bench_)


def _unbound(attested: object) -> object:
    """``attested`` with each record's content digest, which binds it to one source, left out."""
    assert isinstance(attested, dict), attested
    return {
        kind: {key: value for key, value in record.items() if "digest" not in key}
        for kind, record in attested.items()
    }


def test_the_review_travels_to_the_board_and_the_engine_reads_it_valid(kept: Kept) -> None:
    # This helper counts the task/project framing; outputs have their own framing.
    assert len(kept.road.reviewed) == 3, kept.road.reviewed
    for role in ("project", "route"):
        assert kept.road.copy_attested[role] == kept.road.source_attested[role], role
    # A review of a task with dependencies is rebound on the copy to the board's own
    # dependency graph (onetaskgraph's digest version 3), so its content digest is the
    # board's while every other field travels unchanged.
    assert _unbound(kept.road.copy_attested["docs"]) == _unbound(kept.road.source_attested["docs"])
    read = kept.road.engine_read
    assert read.returncode == 0, read.stdout + read.stderr
    assert "reviewed 0 records" in read.stdout, read.stdout
    assert "4 already held a valid plan-review attestation" in read.stdout, read.stdout


def test_the_board_copy_is_refused_only_for_its_missing_approval(kept: Kept) -> None:
    unapproved = kept.road.unapproved
    assert unapproved.result.returncode != 0 and unapproved.run is None, unapproved.result.stderr
    assert unapproved.refusals(kept.road.copy) == {REVIEW: [], APPROVAL: ["design"]}


def test_the_approved_board_copy_launches_with_no_second_review_or_approval(
    kept: Kept,
) -> None:
    """The approval survives the re-copy, and the launch settles with nothing judged again."""
    approval = kept.road.approved["design"]
    assert isinstance(approval, dict), approval
    said = json.loads(approval[APPROVAL]["note"])
    assert said["actor"].startswith("user:") and said["on_behalf_of"] is None, approval
    assert kept.road.recopied == kept.road.approved
    assert kept.road.launch.result.returncode == 0, (
        kept.road.launch.result.stdout + kept.road.launch.result.stderr
    )
    assert kept.road.nodes == {road.ROUTE: "done", road.DOCS: "done"}, kept.road.nodes
    assert kept.road.judged_after_review == [], kept.road.judged_after_review
    assert kept.road.finished == kept.road.approved
    assert kept.road.human_items == [], kept.road.human_items


def test_the_board_copy_carries_one_approval_comment_naming_its_approver(kept: Kept) -> None:
    """The approval is one comment on the copy, its one visible line naming the approver; the
    re-copy and the launch added none."""
    approval = kept.road.approved["design"]
    assert isinstance(approval, dict), approval
    approver = road.approver(approval[APPROVAL])
    (comment,) = [
        one for one in kept.design_comments if approver in "\n".join(road.visible_lines(one))
    ]
    (line,) = road.visible_lines(comment)
    assert "Design" in line and approver in line, (line, approver, comment)
