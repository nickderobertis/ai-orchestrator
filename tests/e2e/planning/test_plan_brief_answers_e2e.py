"""`just plan` starts only from the brief template's answers, holding the user's words.

The recipe renders the brief from its answers file through `templates/brief.md.j2`, so an
answers file missing a variable, an empty `user_words`, a blank quote, or a file that is not
a mapping of the brief's variables at all — a Markdown brief among them — is refused at
exit 2 naming what is wrong, before anything is created or launched.

The recipe, its wrapper scripts, the shell and the plan store are real: the projects listed
here are the pinned `onetaskgraph`'s own. The engine is doubled at its published CLI's
boundary, recording every call, because a real `onepipeline start` would launch agents, and
`llmlint` prints the checklist the recipe composes.

llmlint: ignore-file[e2e_not_mocked] The engine is doubled at the published CLI's boundary,
since a real `onepipeline start` would launch agents; this journey is about what the recipe
refuses before it reaches the engine at all, which the empty call record shows.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import plan_root_variable
import pytest
from delegation_checkout import ENGINE, PINNED_ENGINE, run_recipe
from delegation_checkout import at as engine_at
from delegation_checkout import delegation_checkout as checkout_for
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

PLAN = "authoring:brief-answers-2026-11-29"
BRIEF = "briefs/brief-answers.yaml"

#: The engine: one JSON argument vector per call, so a journey reads which were made, and
#: the release the pin names on `--version`.
RECORDING_ENGINE = f"""#!/usr/bin/env python3
import json, os, sys

with open(os.environ["TRACE_FILE"], "a", encoding="utf-8") as trace:
    trace.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1:] == ["--version"]:
    print("onepipeline {PINNED_ENGINE}")
"""

#: `llmlint rules`, answering the checklist `just plan` composes into the draft's task.
CHECKLIST_LLMLINT = """#!/usr/bin/env bash
printf -- '- **plan_rule**: the plan is written to the checklist.\\n'
"""

#: A brief's whole answers, each refusal below departing from them in one variable.
ANSWERS: dict[str, object] = {
    "title": "Keep the user's words apart",
    "plan_project": PLAN,
    "user_words": [{"quote": "Keep my words apart from yours."}],
    "manager_guidance": "Render the brief from a template.",
}

#: A Markdown brief, as `just plan` took one before.
MARKDOWN_BRIEF = (
    "# Keep the user's words apart\n\n"
    f"Plan project: {PLAN}\n\n"
    "## What\n\nKeep my words apart from yours.\n\n"
    "## Why\n\nA planner builds what only the manager suggested.\n"
)


class Bench(NamedTuple):
    """A checkout running the real recipe over the real store, with the engine traced."""

    checkout: Path
    trace: Path
    environment: dict[str, str]


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    checkout, trace = checkout_for(tmp_path)
    shutil.copytree(REPO_ROOT / "templates/planning", checkout / "templates/planning")
    shutil.copy2(REPO_ROOT / "templates/brief.md.j2", checkout / "templates/brief.md.j2")
    store = checkout / "node_modules/.bin/onetaskgraph"
    store.write_text(f'#!/bin/sh\nexec {REPO_ROOT / "node_modules/.bin/onetaskgraph"} "$@"\n')
    store.chmod(0o755)
    # `just plan` runs this checkout's own llmlint, from its `.venv`.
    llmlint = checkout / ".venv/bin/llmlint"
    llmlint.write_text(CHECKLIST_LLMLINT)
    llmlint.chmod(0o755)
    Path(engine_at(checkout, ENGINE)).write_text(RECORDING_ENGINE)
    (checkout / ".plans").mkdir()
    config_home = tmp_path / "config-home"
    config_home.mkdir()
    environment = {
        plan_root_variable.plugin_name(): "local-md",
        # No user layer of this host's reaches the store: only the authoring root above.
        "XDG_CONFIG_HOME": str(config_home),
        # The manager session `just plan` names as whose words the brief quotes.
        "CLAUDE_CODE_SESSION_ID": "e2e-plan-brief-answers",
    }
    return Bench(checkout, trace, environment)


def _planned(bench: Bench, brief: str) -> subprocess.CompletedProcess[str]:
    (bench.checkout / BRIEF).write_text(brief, encoding="utf-8")
    return run_recipe(bench.checkout, bench.trace, "plan", BRIEF, env=bench.environment)


def _projects(bench: Bench) -> list[object]:
    """Every project the real store holds in the checkout's authoring root."""
    listed = subprocess.run(  # noqa: S603 - the pinned store this checkout installs
        [
            str(REPO_ROOT / "node_modules/.bin/onetaskgraph"),
            "project",
            "list",
            "--source",
            "authoring",
        ]
        + ["--json", "--no-interactive"],
        cwd=bench.checkout,
        env={
            **os.environ,
            **bench.environment,
            plan_root_variable.name(): str(bench.checkout / ".plans"),
        },
        text=True,
        capture_output=True,
        timeout=e2e_timeout(120),
        check=False,
    )
    assert listed.returncode == 0, listed.stdout + listed.stderr
    items = json.loads(listed.stdout)["items"]
    assert isinstance(items, list), items
    return items


def _calls(bench: Bench) -> list[list[str]]:
    """Every engine call but a `--version` read, in order."""
    if not bench.trace.is_file():
        return []
    calls = [json.loads(line) for line in bench.trace.read_text(encoding="utf-8").splitlines()]
    return [call for call in calls if call != ["--version"]]


def _without(name: str) -> str:
    return json.dumps({key: value for key, value in ANSWERS.items() if key != name})


def _with(name: str, value: object) -> str:
    return json.dumps({**ANSWERS, name: value})


#: Each refused brief, and the words its refusal names.
REFUSED = {
    "missing-user-words": (_without("user_words"), "a required variable is unanswered: user_words"),
    "empty-user-words": (_with("user_words", []), 'the answer to "user_words"'),
    "blank-quote": (_with("user_words", [{"quote": "  \n"}]), 'the answer to "user_words"'),
    "missing-manager-guidance": (
        _without("manager_guidance"),
        "a required variable is unanswered: manager_guidance",
    ),
    "missing-title": (_without("title"), "a required variable is unanswered: title"),
    "missing-plan-project": (
        _without("plan_project"),
        "a required variable is unanswered: plan_project",
    ),
    "markdown-brief": (MARKDOWN_BRIEF, "is not the brief template's answers"),
}


@pytest.mark.parametrize("case", list(REFUSED))
def test_plan_refuses_a_brief_that_is_not_whole_answers_and_creates_nothing(
    bench: Bench, case: str
) -> None:
    brief, named = REFUSED[case]

    refused = _planned(bench, brief)

    said = refused.stdout + refused.stderr
    assert refused.returncode == 2, said
    assert named in refused.stderr, said
    assert "templates/brief.md.j2" in refused.stderr, said
    assert _projects(bench) == []
    assert _calls(bench) == [], said


def test_plan_accepts_whole_answers_and_starts_planning(bench: Bench) -> None:
    """The same bench and answers, whole, create one planning project and start it."""
    planned = _planned(bench, json.dumps(ANSWERS))

    assert planned.returncode == 0, planned.stdout + planned.stderr
    (project,) = _projects(bench)
    assert isinstance(project, dict), project
    assert str(project["id"]).startswith(f"{PLAN}-planning-"), project
    # The claim the engine checks before a planner is dispatched: this session said each quote.
    item = project["item"]
    assert isinstance(item, dict), project
    metadata = item["metadata"]
    assert isinstance(metadata, dict), project
    assert metadata["onepipeline.user_words"] == {
        "session": "e2e-plan-brief-answers",
        "quotes": ["Keep my words apart from yours."],
    }, metadata
    flows = [call for call in _calls(bench) if call[:2] == ["flow", "run"]]
    assert len(flows) == 1, _calls(bench)


def test_plan_with_no_launcher_session_is_refused_naming_it_and_creates_nothing(
    bench: Bench,
) -> None:
    """Nothing identifies whose words the brief quotes, so nothing is created or launched."""
    unidentified = Bench(
        bench.checkout,
        bench.trace,
        {key: value for key, value in bench.environment.items() if key != "CLAUDE_CODE_SESSION_ID"},
    )

    refused = _planned(unidentified, json.dumps(ANSWERS))

    assert refused.returncode == 2, refused.stdout + refused.stderr
    assert "no launcher session identifies this process" in refused.stderr, refused.stderr
    assert "ONEPIPELINE_LAUNCHER_SESSION is unset" in refused.stderr, refused.stderr
    assert _projects(bench) == []
    assert _calls(bench) == [], refused.stderr
