"""A plan's first launch waits for its design approval; every later launch does not.

One plan is authored, designed and reviewed in `authoring` and copied onto a board, and every
launch is `just orchestrate` over the board copy, as a manager launches a plan:

* **First launches refuse before dispatch.** With the design never approved, with its
  approval a person gave on the design question withdrawn by reopening that question, and with the
  approval stale because the document changed after it, each launch is refused naming the
  design document's approval, starts no run, and leaves the board copy without the
  `onepipeline.driver` key a launch writes.
* **The approved launch writes the key.** Approved for the document as it stands, the launch
  runs and its driver claims the board copy in `onepipeline.driver`; the driver is killed
  while its worker runs, so the claim stays as a dead driver leaves it.
* **Later launches are held to reviews alone.** The launch over that dead driver's claim,
  taking it over as the engine asks, runs with no approval question raised, and its driver
  retains its identity with `released: true` as it exits. Then the design document changes
  in `authoring` and is reviewed and copied — `just copy-plan` of an `authoring` copy
  holding no run-written key, which leaves the board's key in place — the design-doc
  template changes, and the bench's session history is emptied; the launch over the
  released key runs with no approval
  question raised. A task added on the board without a review, and
  a done task's body edited there, are still refused for the reviews they void, and for nothing
  about the design.
* **A read the gate cannot make refuses.** The gate given a project the store cannot show
  exits non-zero, answering no refusals document a launch could pass on.

Everything is real but the paid model: the recipes, the engine, the plan store, the approval
adapter and the launch gate run as installed in a copy of this checkout (`planning_bench`).
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import copied_clearance as road
import design_approval
import plan_words
import pytest
from copied_clearance import APPROVAL, REVIEW, Launch, QualifiedId, Records
from drafting import RESOLVE, STORE
from planning_bench import BOARD, Bench, bench, just, mark, run, runs_of
from post_launch import (
    DRIVER,
    GATE,
    approval_questions,
    launched_before,
    project_metadata,
    said,
)
from waits import until

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("launch-approval-continuity"),
]

#: What the board edit writes into `route`'s body without a review.
UNREVIEWED_EDIT = "Answer the health route with its build number."
#: What a read of the driver key answers when the key is not there.
ABSENT = "absent"
#: The node id of the task added on the board without a review.
UNREVIEWED_TASK = "probe"


class Refused(NamedTuple):
    """One first launch the gate refused, and whether the copy held the key after it."""

    launch: Launch
    keyed: bool


class Continuing(NamedTuple):
    """One launch after the first, and the approval questions it left open."""

    launch: Launch
    questions_before: int
    questions_after: int


class Road(NamedTuple):
    copy: Records
    absent: Refused
    withdrawn: Refused
    stale: Refused
    approved: Launch
    live_claim: Any
    keyed_after_approved: bool
    claimed: Continuing
    driver_after_claimed: Any
    keyed_after_copy: bool
    changed: Continuing
    unreviewed: Launch
    added: QualifiedId
    unreadable: subprocess.CompletedProcess[str]


def _recipe(bench_: Bench, *arguments: str) -> None:
    done = just(bench_, *arguments)
    assert done.returncode == 0, f"just {' '.join(arguments)}\n{said(done)}"


def _refused(bench_: Bench, copy: Records) -> Refused:
    launch = road.launched(bench_, copy.project)
    return Refused(launch, launched_before(bench_, copy.project))


def _continuing(bench_: Bench, copy: Records, *flags: str) -> Continuing:
    before = len(approval_questions(bench_))
    runs = set(runs_of(bench_))
    result = just(bench_, "orchestrate", copy.project, "--dag-graph", "off", *flags, seconds=1500)
    started = [
        one
        for one in runs_of(bench_)
        if one not in runs and one != "human-items" and not one.endswith("-follow-ups")
    ]
    launch = Launch(result, started[0] if len(started) == 1 else None)
    return Continuing(launch, before, len(approval_questions(bench_)))


def _withdrawn(bench_: Bench, plan: QualifiedId, native: str) -> None:
    """The approval a person gave on the design question, withdrawn by reopening that question
    with `just human-items reopen`; the approval run asking it is stopped afterwards."""
    waiting = design_approval.launched(bench_, plan, native, "finishing", BOARD)
    answered = design_approval.approved_by_person(bench_, str(waiting.item["id"]))
    assert answered.returncode == 0, said(answered)
    reopened = design_approval.reopened(bench_, str(waiting.item["id"]))
    assert reopened.returncode == 0, said(reopened)
    stopped = just(bench_, "stop", waiting.run_id, seconds=120)
    assert stopped.returncode == 0, said(stopped)


def _emptied_history(bench_: Bench) -> None:
    history = bench_.tmp / "history"
    shutil.rmtree(history)
    history.mkdir()


def _template_changed(bench_: Bench) -> None:
    template = bench_.checkout / "templates" / "design-doc.md.j2"
    template.write_text(
        template.read_text(encoding="utf-8") + "{# an edit to the design-doc template #}\n",
        encoding="utf-8",
    )


def _edited_on_board(bench_: Bench, task: QualifiedId) -> None:
    body = bench_.tmp / "unreviewed-route.md"
    body.write_text(f"{road.item(bench_, 'task', task)['content']}\n\n{UNREVIEWED_EDIT}\n")
    road.sh(
        bench_,
        f"{STORE} task update {task} --body-file {shlex.quote(str(body))} "
        "--no-interactive > /dev/null",
    )


def _added_on_board(bench_: Bench, project: QualifiedId) -> QualifiedId:
    """A task created on the board copy from the plan-task template, and never reviewed."""
    created = road.sh(
        bench_,
        f"{RESOLVE} plan-task --json | {STORE} task create {BOARD} --project {project} "
        f"--title 'feat: probe the route' --template-loader - {plan_words.task_flags()} "
        "--var 'what=Probe the route.' --var 'why=Operators need it.' "
        "--var 'acceptance_criteria=[\"A request-level test drives the probe.\"]' "
        f"--metadata 'onepipeline.id=\"{UNREVIEWED_TASK}\"' "
        "--metadata 'onepipeline.persona=\"engineer\"' "
        "--metadata 'orchestrator.unit=\"API\"' --no-interactive --json | jq -r '.items[0].id'",
    )
    return QualifiedId(created.strip())


def _killed_live(bench_: Bench, copy: Records) -> tuple[Launch, Any]:
    """The approved launch, detached while its `route` worker takes its time, its driver killed
    once it claims the board copy: the launch, and the claim the dead driver left there."""
    mark(bench_, "Do route.", "sleep 8")
    before = set(runs_of(bench_))
    result = just(bench_, "orchestrate", copy.project, "--dag-graph", "off", "--detach")
    started = [one for one in runs_of(bench_) if one not in before and one != "human-items"]
    launch = Launch(result, started[0] if len(started) == 1 else None)
    assert result.returncode == 0 and launch.run is not None, said(result)
    claims: list[Any] = []

    def claimed() -> bool:
        claims.append(project_metadata(bench_, copy.project).get(DRIVER, ABSENT))
        return claims[-1] not in (None, ABSENT)

    until("the driver's claim", claimed, seconds=120, state=lambda: f"{DRIVER} reads {claims[-1:]}")
    live = claims[-1]
    driver = int(live["pid"])
    # The process the claim names, and only it, after checking it is this run's driver.
    command = Path(f"/proc/{driver}/cmdline").read_bytes().replace(b"\0", b" ").decode()
    assert "onepipeline" in command and launch.run in command, command
    os.kill(driver, signal.SIGKILL)
    until(
        "the driver's exit",
        lambda: (
            not Path(f"/proc/{driver}").exists()
            or Path(f"/proc/{driver}/stat").read_text().rsplit(")", 1)[1].split()[0] in ("Z", "X")
        ),
        seconds=60,
        state=lambda: f"driver {driver} still runs",
    )
    return launch, live


def _released(bench_: Bench, copy: Records) -> Any:
    """The driver key once the last run's driver has released it, as it does on exiting."""
    held: list[Any] = []

    def released() -> bool:
        held.append(project_metadata(bench_, copy.project).get(DRIVER, ABSENT))
        claim = held[-1]
        return isinstance(claim, dict) and claim.get("released") is True

    until(
        "the driver's claim released",
        released,
        seconds=120,
        state=lambda: f"{DRIVER} reads {held[-1:]}",
    )
    return held[-1]


def _road(bench_: Bench, native: str) -> Road:
    plan = road.authored(bench_, native)
    road.designed(bench_, native)
    _recipe(bench_, "review-plan", plan, BOARD)
    copy = road.copied(bench_, plan, BOARD)
    source = road.records(bench_, plan)

    absent = _refused(bench_, copy)
    _withdrawn(bench_, plan, native)
    withdrawn = _refused(bench_, copy)
    road.approved_on_question(bench_, plan, native, BOARD, "planning")
    road.design_edited(bench_, source.design)
    _recipe(bench_, "review-plan", plan, BOARD)
    assert road.copied(bench_, plan, BOARD) == copy
    stale = _refused(bench_, copy)

    road.approved_on_question(bench_, plan, f"{native}-renewed", BOARD, "planning")
    approved, live_claim = _killed_live(bench_, copy)
    keyed_after_approved = launched_before(bench_, copy.project)
    # A claim its driver never released names a run on this host, so the engine's own claim
    # check asks for `--take-over`, as it does of any launch over a dead driver's claim.
    claimed = _continuing(bench_, copy, "--take-over")
    driver_after_claimed = _released(bench_, copy)

    # The design and its template change, and nothing this host remembers of the session
    # stays; the change is reviewed and copied as any update's is, and nothing approves it.
    road.design_edited(bench_, source.design)
    _template_changed(bench_)
    _recipe(bench_, "review-plan", plan, BOARD)
    assert road.copied(bench_, plan, BOARD) == copy
    keyed_after_copy = launched_before(bench_, copy.project)
    _emptied_history(bench_)
    changed = _continuing(bench_, copy)

    _edited_on_board(bench_, copy.route)
    added = _added_on_board(bench_, copy.project)
    unreviewed = road.launched(bench_, copy.project)

    unreadable = run(
        bench_,
        GATE,
        input_text=json.dumps({"project": f"{BOARD}:no-such-plan-{native}"}),
        seconds=300,
    )
    return Road(
        copy,
        absent,
        withdrawn,
        stale,
        approved,
        live_claim,
        keyed_after_approved,
        claimed,
        driver_after_claimed,
        keyed_after_copy,
        changed,
        unreviewed,
        added,
        unreadable,
    )


@pytest.fixture(scope="module")
def walked(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Road]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("launch-approval-continuity")
    bench_ = bench(tmp, oneharness_bin, "e2e-launch-approval-continuity")
    try:
        yield _road(bench_, f"continuity-{os.getpid()}")
    finally:
        road.stopped(bench_)


@pytest.mark.parametrize("name", ["absent", "withdrawn", "stale"])
def test_a_first_launch_without_a_current_approval_refuses_before_dispatch(
    walked: Road, name: str
) -> None:
    refused: Refused = getattr(walked, name)
    result = refused.launch.result
    assert result.returncode != 0 and refused.launch.run is None, said(result)
    assert refused.launch.refusals(walked.copy) == {REVIEW: [], APPROVAL: ["design"]}, said(result)
    assert not refused.keyed, f"the {name} launch left {DRIVER} on the board copy"


def test_the_approved_first_launch_runs_and_writes_the_driver_key(walked: Road) -> None:
    result = walked.approved.result
    assert result.returncode == 0 and walked.approved.run is not None, said(result)
    assert isinstance(walked.live_claim, dict), walked.live_claim
    assert walked.live_claim.get("run") == walked.approved.run, walked.live_claim
    assert walked.keyed_after_approved, f"the approved launch wrote no {DRIVER}"


def test_copying_a_key_free_authoring_plan_over_the_board_keeps_the_key(walked: Road) -> None:
    assert walked.keyed_after_copy, f"just copy-plan removed the board copy's {DRIVER}"


@pytest.mark.parametrize("name", ["claimed", "changed"])
def test_a_later_launch_runs_without_an_approval_whatever_the_key_holds(
    walked: Road, name: str
) -> None:
    continuing: Continuing = getattr(walked, name)
    result = continuing.launch.result
    assert result.returncode == 0 and continuing.launch.run is not None, said(result)
    assert "plan-attestation-check" not in result.stderr, result.stderr
    assert continuing.questions_after == continuing.questions_before, said(result)


def test_a_run_releases_its_key_while_retaining_its_last_driver(walked: Road) -> None:
    """The later launch sees a released identity that still proves supersession."""
    claim = walked.driver_after_claimed
    assert isinstance(claim, dict), claim
    assert claim["record_version"] == 1 and claim["released"] is True, claim
    assert claim["run"] == walked.claimed.launch.run, claim
    assert claim["host"] and claim["claimed_at"], claim


def test_a_later_launch_is_still_held_to_the_review_of_changed_work(walked: Road) -> None:
    result = walked.unreviewed.result
    assert result.returncode != 0 and walked.unreviewed.run is None, said(result)
    # `route` is done on the board, so its own review is skipped by its status as the review
    # skips it; its edit voids the design document's review, bound to every task's content.
    assert walked.unreviewed.refusals(walked.copy) == {
        REVIEW: ["design"],
        APPROVAL: [],
    }, said(result)
    assert f"{walked.added}: plan-review is absent" in said(result), said(result)


def test_a_gate_that_cannot_read_the_plan_refuses_rather_than_passing(walked: Road) -> None:
    done = walked.unreadable
    assert done.returncode != 0, said(done)
    assert "could not read" in done.stderr, done.stderr
    assert '"refusals"' not in done.stdout, done.stdout
