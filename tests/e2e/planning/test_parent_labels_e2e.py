"""A spikes run is listed under its plan and recorded as launched by the step that started it.

The browser view nests a run under the one the engine recorded as having started it, which the
engine reads from the `ONEPIPELINE_RUN_ID` and `ONEPIPELINE_NODE_ID` of the command step running
`just spikes`. So the recipe passes no `parent` label, and its environment has to reach the
engine: the record naming the planning run and its step is what proves it did. A planning run's
id carries the plan's whole title, up to the 255 characters a directory name holds, and the
record names it whole.

Each case runs the real `just spikes` in a copy of this checkout over a one-command spikes
project, through the installed `onepipeline`, and reads the labels back through the engine's own
`status --json` and the launcher from the run's launch record. Nothing is doubled: the spikes
project's one node runs `true` and dispatches no agent. A recipe run by hand, outside any run's
command step, is recorded with no launcher.

The spikes run names `--group=<plan>`, so its effective group, read back through `status
--json` the same way, is the plan it spikes for rather than the `<plan>-spikes` project its
tasks are stored in: a question a spike raises is then answered to every run of the plan. The
success hook selects the spike branches by the `kind=spikes` label instead.

A follow-up run `just follow-ups` starts for that spikes run, a run of the plan, is listed
under the plan too, with the run it verifies as its parent. It is stopped as soon as it has
launched, before its first step reaches an agent.

`just plan`, `just finish-plan` and `just orchestrate` launch runs that dispatch agents, so their
launches are read off the engine's boundary instead: each real recipe runs over the real plan
store in `recorded_launches`' checkout, the bench `test_plan_names_e2e.py` drives them on too,
whose engine double records the argument vector each `start` was handed. The planning and
finishing launches name the plan's qualified project as their `--group` beside their unchanged
`kind=planning` label, and `just orchestrate` names no `--group` at all.

One journey runs both on the real engine from a board copy: an authoring plan reviewed,
copied to the bench's local board by `just copy-plan`, finished with `just finish-plan` from
that copy, its design approved on the copy by a person answering the planning road's design
question, and launched with `just orchestrate` from the same copy. The finishing
run's effective group, which `finish-plan` names from the copy's recorded origin, and the
main run's, which the engine resolves through that origin, are both the authoring plan.

llmlint: ignore-file[e2e_not_mocked] Only the recorded-launch journeys double anything, the engine
at the published CLI's boundary, since a real `onepipeline start` of a planning or main run would
dispatch agents; what it records is the argument vector the recipe handed it, which is the
group and labels under test.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterator
from pathlib import Path

import copied_clearance as road
import design_approval
import pytest
import recorded_launches
from planning_bench import BOARD, Bench, bench, just, run, store
from waits import timeout as e2e_timeout

#: A follow-up draft's body, in the four headings onefollowup's draft verb takes.
DRAFT_BODY = (
    "## What happened\nA probe hid its failure.\n\n## Where\n`src/probe.py`.\n\n"
    "## Why it is out of scope\nThe spike measured something else.\n\n"
    "## Evidence\nSeen in the run's own log.\n"
)

#: The longest run id the engine can mint: one directory name.
LONGEST_RUN_ID = 255

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
]


@pytest.fixture(scope="module")
def host(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Bench]:
    yield bench(
        tmp_path_factory.mktemp("parent-labels"),
        oneharness_bin,
        "e2e-parent-labels",
        rendered_only_as_configured=False,
    )


def _spikes_project(host: Bench, native: str) -> None:
    """A spikes project of one command node, as a plan's spikes project is stored."""
    body = host.tmp / f"{native}.md"
    body.write_text("Measures nothing.\n", encoding="utf-8")
    project = f"authoring:{native}-spikes"
    for created in (
        store(
            host,
            "project",
            "create",
            "authoring",
            "--id",
            f"{native}-spikes",
            "--title",
            f"{native} spikes",
            "--metadata",
            "onepipeline.schema_version=3",
        ),
        store(
            host,
            "task",
            "create",
            "authoring",
            "--project",
            project,
            "--title",
            "Probe",
            "--body-file",
            str(body),
            "--metadata",
            'onepipeline.id="probe"',
            "--metadata",
            'onepipeline.kind="command"',
            "--metadata",
            'onepipeline.command=["true"]',
        ),
    ):
        assert created.returncode == 0, created.stdout + created.stderr


def _labels(host: Bench, run_id: str) -> dict[str, str]:
    """The labels the installed engine reports for ``run_id``, read through `status --json`."""
    shown = run(host, "scripts/onepipeline.sh", "status", run_id, "--json")
    assert shown.returncode == 0, shown.stdout + shown.stderr
    document = json.loads(shown.stdout)
    labels = document.get("labels")
    assert isinstance(labels, dict), json.dumps(document)[:4000]
    return {str(key): str(value) for key, value in labels.items()}


def _launched_by(host: Bench, run_id: str) -> object:
    """What the installed engine recorded as having started ``run_id``, `None` for a run
    started outside any other. Read from the run's `launch.json`, the record the engine's
    contract publishes it in and the view reads, since no verb prints it."""
    launch = json.loads((host.runs / run_id / "launch.json").read_text(encoding="utf-8"))
    launcher: object = launch.get("launched_by")
    return launcher


def _group(host: Bench, run_id: str) -> str:
    """The effective group the installed engine reports for ``run_id``, read through
    `status --json`: the project the navigation draws the run under."""
    shown = run(host, "scripts/onepipeline.sh", "status", run_id, "--json")
    assert shown.returncode == 0, shown.stdout + shown.stderr
    document = json.loads(shown.stdout)
    group = document.get("group")
    assert isinstance(group, str), json.dumps(document)[:4000]
    return group


def _spikes(host: Bench, native: str, **environment: str) -> str:
    """Run `just spikes` over ``native``'s spikes project; answer the spikes run's id."""
    _spikes_project(host, native)
    stepped = Bench(host.checkout, {**host.environment, **environment}, *host[2:])
    answered = just(stepped, "spikes", f"authoring:{native}")
    assert answered.returncode == 0, answered.stdout + answered.stderr
    spikes_run = f"{native}-spikes"
    assert (host.runs / spikes_run / "launch.json").is_file(), answered.stderr
    return spikes_run


def _parent_run(host: Bench, native: str) -> str:
    """Launch a planning-like project titled at the longest run id, whose one command step
    is `just spikes authoring:<native>`, exactly as a planning run's `spikes` step is;
    answer the run id the engine minted for it."""
    title = ("Briefs separate the user's exact words from manager guidance " * 6)[:LONGEST_RUN_ID]
    assert len(title) == LONGEST_RUN_ID and not title.endswith(" "), title
    body = host.tmp / f"{native}-parent.md"
    body.write_text("Runs the spikes.\n", encoding="utf-8")
    parent = f"authoring:{native}-parent"
    for created in (
        store(
            host,
            "project",
            "create",
            "authoring",
            "--id",
            f"{native}-parent",
            "--title",
            title,
            "--metadata",
            "onepipeline.schema_version=3",
        ),
        store(
            host,
            "task",
            "create",
            "authoring",
            "--project",
            parent,
            "--title",
            "Spikes",
            "--body-file",
            str(body),
            "--metadata",
            'onepipeline.id="spikes"',
            "--metadata",
            'onepipeline.kind="command"',
            "--metadata",
            f'onepipeline.command=["just", "spikes", "authoring:{native}"]',
        ),
    ):
        assert created.returncode == 0, created.stdout + created.stderr
    before = {path.name for path in host.runs.iterdir()} if host.runs.is_dir() else set()
    started = run(
        host,
        "scripts/onepipeline.sh",
        "start",
        parent,
        "--launch-config",
        "config/onepipeline.workflows.yaml",
        "--dag-graph",
        "off",
        seconds=600,
    )
    assert started.returncode == 0, started.stdout + started.stderr
    (minted,) = [
        path.name
        for path in host.runs.iterdir()
        if path.name not in before
        and not path.name.endswith("-spikes")
        and (path / "launch.json").is_file()
    ]
    return minted


def test_a_spikes_run_is_recorded_as_launched_by_the_planning_step_that_ran_it(
    host: Bench,
) -> None:
    """The step's run is titled long enough that the engine mints its longest run id, and
    the spikes run its command step starts records that id whole and the step, with no label."""
    _spikes_project(host, "long-parent")
    parent = _parent_run(host, "long-parent")

    labels = _labels(host, "long-parent-spikes")

    assert len(parent) == LONGEST_RUN_ID, parent
    assert _launched_by(host, "long-parent-spikes") == {"run_id": parent, "node_id": "spikes"}
    assert "parent" not in labels, labels
    assert labels.get("kind") == "spikes", labels
    assert _launched_by(host, parent) is None, "a planning-like run names a launcher"
    # Listed under the plan it spikes for; a launch naming no `--group` keeps the project it
    # was launched from.
    assert _group(host, "long-parent-spikes") == "authoring:long-parent"
    assert _group(host, parent) == "authoring:long-parent-parent"


def test_a_spikes_run_started_outside_any_run_names_no_parent(host: Bench) -> None:
    spikes_run = _spikes(host, "by-hand")

    labels = _labels(host, spikes_run)

    assert _launched_by(host, spikes_run) is None
    assert "parent" not in labels, labels
    assert labels.get("kind") == "spikes", labels
    assert _group(host, spikes_run) == "authoring:by-hand"


def test_a_follow_up_run_of_a_spikes_run_is_listed_under_the_same_plan(host: Bench) -> None:
    """`just follow-ups` over a run of the plan: the follow-up run it launches is listed
    under the plan itself, neither the spikes project nor its own."""
    spikes_run = _spikes(host, "followed-up")
    drafted = subprocess.run(  # noqa: S603 - the checkout copy's own recipe
        ["just", "follow-up", spikes_run, "--title", "The probe hides its failure"]  # noqa: S607
        + ["--repository", "github.com/nickderobertis/some-service"],
        cwd=host.checkout,
        env=host.environment,
        input=DRAFT_BODY,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(120),
        check=False,
    )
    assert drafted.returncode == 0, drafted.stdout + drafted.stderr
    follow_up = f"{spikes_run}-follow-ups"

    try:
        launched = just(host, "follow-ups", spikes_run)
        assert launched.returncode == 0, launched.stdout + launched.stderr
        assert f"follow-up run: {follow_up};" in launched.stdout, launched.stdout
        labels, group = _labels(host, follow_up), _group(host, follow_up)
    finally:
        if (host.runs / follow_up).exists():
            just(host, "stop", follow_up, seconds=120)

    assert group == _group(host, spikes_run) == "authoring:followed-up"
    assert labels.get("kind") == "follow-ups", labels
    assert labels.get("parent") == spikes_run, labels


def _start(launched: recorded_launches.Bench) -> list[str]:
    """The one `start` argument vector the recipe handed the doubled engine."""
    (start,) = [call for call in recorded_launches.engine_calls(launched) if call[:1] == ["start"]]
    return start


def _grouped_into_the_plan(start: list[str]) -> None:
    """``start`` names the plan's own qualified project as its one `--group`, joined to its
    flag as every group this host names is written, beside its unchanged `kind=planning`."""
    assert [word for word in start if word.startswith("--group")] == [
        f"--group={recorded_launches.PLAN}"
    ], start
    assert [start[at + 1] for at, word in enumerate(start) if word == "--label"] == [
        "kind=planning"
    ], start


def test_plan_launches_its_planning_run_grouped_into_the_plan(tmp_path: Path) -> None:
    launched = recorded_launches.make_bench(tmp_path)
    brief = launched.checkout / recorded_launches.BRIEF
    brief.write_text(recorded_launches.brief(recorded_launches.TITLE), encoding="utf-8")

    planned = recorded_launches.just(launched, "plan", recorded_launches.BRIEF)

    assert planned.returncode == 0, planned.stdout + planned.stderr
    _grouped_into_the_plan(_start(launched))


def test_finish_plan_launches_its_finishing_run_grouped_into_the_plan(tmp_path: Path) -> None:
    launched = recorded_launches.make_bench(tmp_path)
    recorded_launches.store_json(
        launched,
        "project",
        "create",
        "authoring",
        "--id",
        recorded_launches.NATIVE,
        "--title",
        recorded_launches.TITLE,
    )

    finished = recorded_launches.just(launched, "finish-plan", recorded_launches.PLAN)

    assert finished.returncode == 0, finished.stdout + finished.stderr
    _grouped_into_the_plan(_start(launched))


def test_orchestrate_names_no_group(tmp_path: Path) -> None:
    """The main run keeps the group the engine resolves through a board copy's origin."""
    launched = recorded_launches.make_bench(tmp_path)

    orchestrated = recorded_launches.just(launched, "orchestrate", recorded_launches.PLAN)

    assert orchestrated.returncode == 0, orchestrated.stdout + orchestrated.stderr
    start = _start(launched)
    assert recorded_launches.PLAN in start, start
    assert not [word for word in start if word.startswith("--group")], start
    assert "kind=main" in start, start


def _launched(host: Bench, before: set[str]) -> dict[str, str]:
    """Each run launched since ``before`` was read, by the `kind` label it carries."""
    minted = {
        path.name
        for path in host.runs.iterdir()
        if path.name not in before and (path / "launch.json").is_file()
    }
    return {_labels(host, run_id).get("kind", ""): run_id for run_id in minted}


def test_a_plan_finished_from_its_board_copy_is_grouped_with_its_main_run_from_that_copy(
    host: Bench,
) -> None:
    """An authoring plan reviewed and copied to the board by `just copy-plan`, finished from
    that board copy, its design approved on the copy by a person's Approve, and launched from
    the same copy: the finishing run's effective group, which `just finish-plan` names from
    the copy's recorded origin, is the one the engine resolves for the main run, the
    authoring plan's own project, never the board id it was given."""
    native = "board-copied"
    plan = road.authored(host, native)
    road.designed(host, native)
    reviewed = just(host, "review-plan", plan, BOARD)
    assert reviewed.returncode == 0, reviewed.stdout + reviewed.stderr
    copy = road.copied(host, plan, BOARD).project
    assert copy != plan and copy.startswith(f"{BOARD}:"), copy
    before = {path.name for path in host.runs.iterdir()} if host.runs.is_dir() else set()

    try:
        finished = just(host, "finish-plan", copy, BOARD, seconds=1500)
        # The copy's design approved as the person approves it: the copy step and the design
        # question the planning road raises for the authoring plan's board copy, answered
        # Approve through the engine's item verb.
        waiting = design_approval.launched(host, plan, native, "finishing", BOARD)
        approved = design_approval.approved_by_person(host, str(waiting.item["id"]))
        assert approved.returncode == 0, approved.stdout + approved.stderr
        orchestrated = just(host, "orchestrate", copy, "--dag-graph", "off", seconds=1500)
        launched = _launched(host, before)
    finally:
        # Stop each run this journey launched, so none outlives it, whatever step it reached.
        for run_id in _launched(host, before).values():
            just(host, "stop", run_id, seconds=120)
    said = (launched, finished.stdout + finished.stderr, orchestrated.stdout + orchestrated.stderr)
    assert {"planning", "main"} <= set(launched), said
    finishing, main = launched["planning"], launched["main"]
    assert _group(host, main) == plan, said
    assert _group(host, finishing) == _group(host, main), said
    assert "parent" not in _labels(host, finishing), _labels(host, finishing)
    assert "parent" not in _labels(host, main), _labels(host, main)
