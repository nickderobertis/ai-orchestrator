"""A spikes run is labelled with the run it was launched for, in full, by the real engine.

The browser view nests a run under the one its `parent=<run id>` label names, so `just spikes`
labels the spikes run it starts with the planning or finishing run whose command step it is —
the run the engine names in that step's `ONEPIPELINE_RUN_ID` — beside its `kind=spikes`. A run
id is a directory name the engine mints up to 255 characters long, and a planning run's id
carries the plan's whole title, so the label has to hold the id whole rather than a prefix.

Each case runs the real `just spikes` in a copy of this checkout over a one-command spikes
project, through the installed `onepipeline`, and reads the label back through the engine's
own `runs --json`. Nothing is doubled: the spikes project's one node runs `true` and dispatches
no agent. A recipe run by hand, outside any run's command step, names no parent.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from planning_bench import Bench, bench, just, run, store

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


def test_a_spikes_run_carries_the_full_id_of_the_planning_run_it_is_a_step_of(
    host: Bench,
) -> None:
    """The step's run is titled long enough that the engine mints its longest run id, and
    the spikes run its command step starts carries that id whole as its `parent`."""
    _spikes_project(host, "long-parent")
    parent = _parent_run(host, "long-parent")

    labels = _labels(host, "long-parent-spikes")

    assert len(parent) == LONGEST_RUN_ID, parent
    assert labels.get("parent") == parent, labels
    assert labels.get("kind") == "spikes", labels
    assert "parent" not in _labels(host, parent), "a planning-like run carries a parent"


def test_a_spikes_run_started_outside_any_run_names_no_parent(host: Bench) -> None:
    spikes_run = _spikes(host, "by-hand")

    labels = _labels(host, spikes_run)

    assert "parent" not in labels, labels
    assert labels.get("kind") == "spikes", labels
