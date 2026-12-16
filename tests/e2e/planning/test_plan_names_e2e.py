"""`just plan` and `just finish-plan` store names that open with what the plan is about.

The navigation lists runs and projects by their stored names, often truncated after a couple
of dozen characters, so a planning or finishing run whose name opens with the plan's slug
cannot be told from its siblings. Each recipe titles the project it creates, and names the
flow it launches it in, from the plan's own title followed by one word: `plan` takes that
title from the brief's `title` answer, and `finish-plan` from the plan project's stored title.
A flow name takes only letters, digits, `.`, `_` and `-`, so the flow is named for the title
with every other character a `-`. Project ids keep their slug-and-timestamp form, because no view
lists them.

The recipes, their wrapper scripts and the shell are real, and so is the plan store: the
projects read back here are the ones the pinned `onetaskgraph` created from this checkout's
own `templates/planning/`. The published CLIs the store does not stand in for are doubled at
their boundary: the engine, which records each call's argument vector one word to an entry
and runs a flow's program as `flow run` does, and `llmlint`, which prints the checklist
`just plan` resolves.

llmlint: ignore-file[e2e_not_mocked] The engine is doubled at the published CLI's boundary,
since a real `onepipeline start` would launch agents; what it records is the argument vector
the recipe handed it, which is the flow name under test.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
from delegation_checkout import ENGINE
from delegation_checkout import at as engine_at
from recorded_launches import (
    ARGV_RECORDING_ENGINE,
    BRIEF,
    NATIVE,
    PLAN,
    TITLE,
    Bench,
    brief,
    engine_calls,
    just,
    make_bench,
    store_json,
)
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return make_bench(tmp_path)


class Created(NamedTuple):
    """A project a recipe created, as the store holds it."""

    project: str
    title: str


def _created(bench: Bench, kind: str) -> Created:
    """The one `<kind>` project the recipe created: its qualified id and its stored title."""
    listed = store_json(bench, "project", "list", "--source", "authoring")
    found = [
        Created(str(one["id"]), str(one["item"]["title"]))
        for one in listed["items"]
        if f"-{kind}-" in str(one["id"])
    ]
    assert len(found) == 1, listed
    return found[0]


def _flow_name(bench: Bench) -> str:
    flows = [call for call in engine_calls(bench) if call[:2] == ["flow", "run"]]
    assert len(flows) == 1, engine_calls(bench)
    return flows[0][flows[0].index("--name") + 1]


def _started(bench: Bench) -> list[str]:
    return [call[1] for call in engine_calls(bench) if call[:1] == ["start"]]


def test_plan_titles_its_planning_project_and_flow_with_the_briefs_title(bench: Bench) -> None:
    (bench.checkout / BRIEF).write_text(brief(TITLE), encoding="utf-8")

    planned = just(bench, "plan", BRIEF)

    assert planned.returncode == 0, planned.stdout + planned.stderr
    project, title = _created(bench, "planning")
    assert title == f"{TITLE} planning"
    assert _flow_name(bench) == "Make-run-names-readable-planning"
    assert re.fullmatch(rf"authoring:{NATIVE}-planning-\d{{14}}", project), project
    assert _started(bench) == [project]
    # The draft's task names the title the planner gives the plan and its spikes project.
    members = store_json(bench, "task", "list", "--source", "authoring", "--project", project)
    (draft,) = [
        one for one in members["items"] if one["item"]["metadata"]["onepipeline.id"] == "draft"
    ]
    shown = store_json(bench, "task", "show", str(draft["id"]))
    task = " ".join(str(shown["items"][0]["item"]["content"]).split())
    assert f"titled with the brief's title, `{TITLE}`" in task, task
    assert f"title it with the plan's title plus ` spikes`, `{TITLE} spikes`" in task, task


def test_plan_refuses_a_brief_with_no_title_before_it_creates_or_launches_anything(
    bench: Bench,
) -> None:
    (bench.checkout / BRIEF).write_text(brief(None), encoding="utf-8")

    refused = just(bench, "plan", BRIEF)

    assert refused.returncode == 2, refused.stdout + refused.stderr
    assert "a required variable is unanswered: title" in refused.stderr, refused.stderr
    assert store_json(bench, "project", "list", "--source", "authoring")["items"] == []
    assert engine_calls(bench) == []


def test_finish_plan_titles_its_finishing_project_and_flow_with_the_plans_title(
    bench: Bench,
) -> None:
    store_json(bench, "project", "create", "authoring", "--id", NATIVE, "--title", TITLE)

    finished = just(bench, "finish-plan", PLAN)

    assert finished.returncode == 0, finished.stdout + finished.stderr
    project, title = _created(bench, "finishing")
    assert title == f"{TITLE} finishing"
    assert _flow_name(bench) == "Make-run-names-readable-finishing"
    assert re.fullmatch(rf"authoring:{NATIVE}-finishing-\d{{14}}", project), project
    assert _started(bench) == [project]


@pytest.mark.parametrize(
    "name",
    [f"{TITLE} planning", "Make-run-names-readable-planning", "Make: run, names", "a.b_c-d"],
)
def test_the_engine_double_refuses_a_flow_name_exactly_when_the_pinned_engine_does(
    tmp_path: Path, name: str
) -> None:
    """The double's flow-name check is held to the pinned engine's own, name by name.

    The engine checks a name only for a flow some session owns, so each call names one; the
    flow it registers lives under the throwaway runs root this test names.
    """
    double = tmp_path / "engine"
    double.write_text(ARGV_RECORDING_ENGINE)
    double.chmod(0o755)
    environment = {**os.environ, "TRACE_FILE": str(tmp_path / "trace"), "HOME": str(tmp_path)}
    for inherited in ("ONEPIPELINE_LAUNCHER_SESSION", "ONEPIPELINE_FLOW", "ONEPIPELINE_LAUNCHER"):
        environment.pop(inherited, None)
    environment["XDG_STATE_HOME"] = str(tmp_path / "state")
    environment["ONEPIPELINE_RUNS_DIR"] = str(tmp_path / "runs")
    answers = [
        subprocess.run(  # noqa: S603 - the pinned engine and its double, each running `true`
            [engine, "flow", "run", "--session", "names-probe", "--name", name, "--", "true"],
            env=environment,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=e2e_timeout(60),
            check=False,
        ).returncode
        == 0
        for engine in (engine_at(REPO_ROOT, ENGINE), str(double))
    ]
    assert answers[0] == answers[1], (name, answers)
