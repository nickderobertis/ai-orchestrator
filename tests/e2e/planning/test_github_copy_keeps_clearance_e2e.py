"""A plan reviewed here and copied to the `plans` GitHub board launches after its approval.

The same road `test_linear_copy_keeps_clearance_e2e.py` takes to Linear, onto the board every
plan of this repository is copied to: review in `authoring`, `just copy-plan`, the engine's
own review of the copy, `just approve-design` on the copy, an unchanged re-copy, and `just
orchestrate` from the copy. GitHub keeps a long form as it is sent, so this is the road with
no rewrite to survive, held so the store that carries a review across Linear's formatting
still carries it here.

Everything is real but the paid model and GitHub's API: the board is the loopback GitHub
Projects board `tests/github_board.py` serves as the `plans` source, under a onetaskgraph user
layer of the journey's own so no host source is built.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator

import copied_clearance as road
import onetaskgraph_user_layer
import pytest
from copied_clearance import APPROVAL, REVIEW
from github_board import _serving_board
from planning_bench import bench

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("github-copy-clearance"),
]

PLANS = "plans"


@pytest.fixture(scope="module")
def kept(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[road.Kept]:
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
            yield road.kept(bench_, f"kept-{os.getpid()}", PLANS)
        finally:
            road.stopped(bench_)


def test_the_review_travels_to_the_board_and_the_engine_reads_it_valid(kept: road.Kept) -> None:
    assert len(kept.reviewed) == 3, kept.reviewed
    for role in ("project", "route", "docs"):
        assert kept.copy_attested[role] == kept.source_attested[role], role
    read = kept.engine_read
    assert read.returncode == 0, read.stdout + read.stderr
    assert "reviewed 0 records" in read.stdout, read.stdout
    assert "3 already held a valid plan-review attestation" in read.stdout, read.stdout


def test_the_board_copy_is_refused_only_for_its_missing_approval(kept: road.Kept) -> None:
    unapproved = kept.unapproved
    assert unapproved.result.returncode != 0 and unapproved.run is None, unapproved.result.stderr
    assert unapproved.refusals(kept.copy) == {REVIEW: [], APPROVAL: ["design"]}


def test_the_approved_board_copy_launches_with_no_second_review_or_approval(
    kept: road.Kept,
) -> None:
    """The approval survives the re-copy, and the launch settles with nothing judged again."""
    approval = kept.approved["design"]
    assert isinstance(approval, dict) and approval[APPROVAL]["by"] == "approve-design", approval
    assert kept.recopied == kept.approved
    assert kept.launch.result.returncode == 0, kept.launch.result.stdout + kept.launch.result.stderr
    assert kept.nodes == {road.ROUTE: "done", road.DOCS: "done"}, kept.nodes
    assert kept.judged_after_review == [], kept.judged_after_review
    assert kept.finished == kept.approved
    assert kept.human_items == [], kept.human_items
