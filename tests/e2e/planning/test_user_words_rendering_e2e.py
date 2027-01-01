"""The brief, a plan task and a plan description render the user's words where agents read them.

Each is rendered as its reader receives it: the brief by the locked `onetaskgraph` from
`templates/brief.md.j2`, as `just plan` renders it; a task and a description by the engine's
resolution of `plan-task` and `plan-description` piped into the store, as a planner renders
them, into a scratch `local-md` source the engine's own `plan check` then loads. A rendering
that leaves out the user's words or the manager's guidance is refused, naming the variable.

A task and a design document each state at least one goal: rendered with one they hold a
`## Goals` section, and created with none the store refuses them, naming `goals`, and writes
no record.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from planning_bench import local_source

from orchestrator.root import REPO_ROOT

STORE = str(REPO_ROOT / "node_modules" / ".bin" / "onetaskgraph")
WRAPPER = str(REPO_ROOT / "scripts" / "onepipeline.sh")

#: The brief's answers: a context on the second entry, a quote over three lines in the third.
WORDS = [
    {"quote": "Give the service a health route."},
    {
        "context": "The agent asked whether the route should report the database.",
        "quote": "Yes, and name the part that is down.",
    },
    {"quote": "Keep it cheap:\nno authentication,\nno body beyond the status."},
]
GUIDANCE = (
    "Suggested approach: `GET /health` beside the existing routes.\n\n"
    "### Constraints\n\n"
    "Answer within 50 ms."
)
BRIEF = {
    "title": "Give the service a health route",
    "plan_project": "authoring:health-route",
    "repositories": ["github.com/example/service", "github.com/example/docs"],
    "user_words": WORDS,
    "manager_guidance": GUIDANCE,
}

#: The brief those answers render, byte for byte.
RENDERED_BRIEF = (
    "# Give the service a health route\n\n"
    "Plan project: authoring:health-route\n"
    "Repositories: github.com/example/service, github.com/example/docs\n\n"
    "## User request (the user's exact words; these bind)\n\n"
    "> Give the service a health route.\n\n"
    "*Context, paraphrased by the manager: The agent asked whether the route should report "
    "the database.*\n\n"
    "> Yes, and name the part that is down.\n\n"
    "> Keep it cheap:\n> no authentication,\n> no body beyond the status.\n\n"
    "## Manager guidance (overridable when a better way reaches the user's goals)\n\n"
    f"{GUIDANCE}\n"
)

#: The two entries a task and a description are rendered with, one carrying a context.
PLAN_WORDS = WORDS[:2]
#: Their section's entries as rendered: each context the line before its quote.
RENDERED_WORDS = (
    "> Give the service a health route.\n\n"
    "*Context, paraphrased by the manager: The agent asked whether the route should report "
    "the database.*\n\n"
    "> Yes, and name the part that is down.\n"
)
#: The fixed preface the user's-words section opens with, whitespace collapsed.
WORDS_PREFACE = (
    "These quotes are the user's own words, and they bind absolutely. A context line is the "
    "manager's paraphrase of what the user was replying to, there only so the reply can be "
    "understood, and it never binds. The rest of this document restates the user's words and "
    "the manager's guidance; that guidance is a strong default that yields wherever it "
    "conflicts with the user's words. Raise such a conflict to the manager, and never settle "
    "it silently."
)
#: The fixed preface the manager-guidance section opens with, whitespace collapsed.
GUIDANCE_PREFACE = (
    "This is the manager's guidance, verbatim. It is a suggestion only: it yields wherever a "
    "better way reaches the user's words, except for any part the user's words confirm, "
    "which binds."
)

#: The one goal a task and a design document are rendered with.
GOAL = "Operators can tell whether the service is up."
TASK: dict[str, object] = {
    "what": "Add the health route.",
    "why": "Operators cannot tell whether the service is up.",
    "goals": [GOAL],
    "acceptance_criteria": ["A request-level test drives the route end to end."],
    "user_words": PLAN_WORDS,
}
DESCRIPTION = {
    "overview": "Add a health route.",
    "user_words": PLAN_WORDS,
    "manager_guidance": GUIDANCE,
}

DESIGN: dict[str, object] = {
    "what": "A health route.",
    "why": "Operators cannot tell whether the service is up.",
    "goals": [GOAL],
    "architecture": "One route beside the existing ones.",
    "units": [],
    "acceptance_criteria": ["Operators can poll the route."],
}


def _run(arguments: list[str], environment: dict[str, str], stdin: str | None = None) -> str:
    done = subprocess.run(  # noqa: S603 - this repository's wrapper and the locked store
        arguments,
        cwd=REPO_ROOT,
        env=environment,
        input=stdin,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def _render_brief(tmp_path: Path, answers: dict[str, object]) -> str:
    written = tmp_path / "brief.json"
    written.write_text(json.dumps(answers), encoding="utf-8")
    shown = _run(
        [STORE, "template", "render", str(REPO_ROOT / "templates/brief.md.j2")]
        + ["--answers", str(written), "--json", "--no-interactive"],
        dict(os.environ),
    )
    return str(json.loads(shown)["body"])


def test_the_brief_renders_its_answers_in_fixed_sections(tmp_path: Path) -> None:
    assert _render_brief(tmp_path, BRIEF) == RENDERED_BRIEF


def test_a_brief_with_no_guidance_and_no_repositories_still_renders(tmp_path: Path) -> None:
    body = _render_brief(tmp_path, {**BRIEF, "repositories": [], "manager_guidance": ""})
    assert "Repositories:" not in body, body
    assert body.endswith(
        "## Manager guidance (overridable when a better way reaches the user's goals)\n"
    ), body


def _loader(name: str) -> str:
    return _run([WRAPPER, "template", "resolve", name, "--json"], dict(os.environ))


def _rendered(
    tmp_path: Path, name: str, answers: dict[str, object]
) -> subprocess.CompletedProcess[str]:
    written = tmp_path / f"{name}.json"
    written.write_text(json.dumps(answers), encoding="utf-8")
    return subprocess.run(  # noqa: S603 - the locked store, rendering the engine's loader
        [STORE, "template", "render", "--template-loader", "-", "--answers", str(written)]
        + ["--no-interactive"],
        cwd=REPO_ROOT,
        input=_loader(name),
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


def _section(body: str, heading: str, until: str) -> str:
    start = body.index(f"{heading}\n")
    return body[start + len(heading) : body.index(f"\n{until}", start)].strip("\n")


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_a_task_and_a_description_render_the_words_and_guidance_where_agents_read_them(
    tmp_path: Path,
) -> None:
    """The task's section stands just before its Why; the description's right after its
    overview, then the guidance. Each opens with its fixed preface and holds the answers
    verbatim, and the engine's own `plan check` loads the plan they make."""
    root = tmp_path / "store"
    root.mkdir()
    environment = os.environ | local_source("scratch", root)
    task = _rendered(tmp_path, "plan-task", TASK)
    assert task.returncode == 0, task.stderr
    words = _section(task.stdout, "## The user's words", "## Why")
    assert _flat(words).startswith(WORDS_PREFACE), words
    assert words.endswith("\n\n" + RENDERED_WORDS.rstrip("\n")), words
    assert task.stdout.index("## What") < task.stdout.index("## The user's words"), task.stdout

    description = _rendered(tmp_path, "plan-description", DESCRIPTION)
    assert description.returncode == 0, description.stderr
    body = description.stdout
    assert body.startswith("Add a health route.\n\n## The user's words\n"), body
    words = _section(body, "## The user's words", "## Manager guidance")
    assert _flat(words).startswith(WORDS_PREFACE), words
    assert words.endswith("\n\n" + RENDERED_WORDS.rstrip("\n")), words
    guidance = body.split("\n## Manager guidance\n", 1)[1]
    assert _flat(guidance).startswith(GUIDANCE_PREFACE), guidance
    assert f"binds.\n\n{GUIDANCE}\n" in guidance, guidance

    for name, answers, verb in (
        ("plan-description", DESCRIPTION, ["project", "create", "scratch", "--id", "probe"]),
        ("plan-task", TASK, ["task", "create", "scratch", "--project", "scratch:probe"]),
    ):
        written = tmp_path / f"{name}.json"
        written.write_text(json.dumps(answers), encoding="utf-8")
        metadata = (
            ["--metadata", "onepipeline.schema_version=3"]
            if name == "plan-description"
            else [
                "--metadata",
                'onepipeline.id="route"',
                "--metadata",
                'onepipeline.persona="engineer"',
            ]
        )
        _run(
            [STORE, *verb, "--title", "feat: the health route", "--template-loader", "-"]
            + ["--answers", str(written), *metadata, "--no-interactive"],
            environment,
            _loader(name),
        )
    checked = _run(
        [WRAPPER, "plan", "check", "scratch:probe", "--require-rendered", "true"], environment
    )
    assert "scratch:probe: accepted" in checked, checked


@pytest.mark.parametrize(
    ("name", "answers", "variable"),
    [
        ("plan-task", {k: v for k, v in TASK.items() if k != "user_words"}, "user_words"),
        ("plan-task", {**TASK, "user_words": []}, "user_words"),
        (
            "plan-description",
            {k: v for k, v in DESCRIPTION.items() if k != "user_words"},
            "user_words",
        ),
        ("plan-description", {**DESCRIPTION, "user_words": []}, "user_words"),
        (
            "plan-description",
            {k: v for k, v in DESCRIPTION.items() if k != "manager_guidance"},
            "manager_guidance",
        ),
    ],
    ids=[
        "task-omits-words",
        "task-answers-no-words",
        "description-omits-words",
        "description-answers-no-words",
        "description-omits-guidance",
    ],
)
def test_a_rendering_without_the_words_or_guidance_is_refused_naming_it(
    tmp_path: Path, name: str, answers: dict[str, object], variable: str
) -> None:
    refused = _rendered(tmp_path, name, answers)
    assert refused.returncode == 2, refused.stdout + refused.stderr
    assert variable in refused.stderr, refused.stderr


#: How a record that must state goals can state none; ``None`` leaves the answer out.
NO_GOALS: dict[str, list[str] | None] = {"missing": None, "empty": [], "blank": [" "]}


@pytest.mark.parametrize(
    ("name", "kind", "answers"),
    [("plan-task", "task", TASK), ("design-doc", "document", DESIGN)],
    ids=["task", "design-document"],
)
def test_a_task_and_a_design_document_are_written_only_with_a_goal(
    tmp_path: Path, name: str, kind: str, answers: dict[str, object]
) -> None:
    """Created without a goal each is refused naming `goals`, with no record written; created
    with one, the stored body holds a `## Goals` section of exactly that goal."""
    root = tmp_path / "store"
    root.mkdir()
    environment = os.environ | local_source("scratch", root)
    _run(
        [STORE, "project", "create", "scratch", "--id", "probe", "--title", "Probe"]
        + ["--no-interactive"],
        environment,
    )
    loader = _loader(name)
    written = tmp_path / "answers.json"

    def create(goals: list[str] | None) -> subprocess.CompletedProcess[str]:
        kept = {key: value for key, value in answers.items() if key != "goals"}
        written.write_text(
            json.dumps(kept if goals is None else {**kept, "goals": goals}), encoding="utf-8"
        )
        return subprocess.run(  # noqa: S603 - the locked store, rendering the engine's loader
            [STORE, kind, "create", "scratch", "--project", "scratch:probe", "--title", "Health"]
            + ["--template-loader", "-", "--answers", str(written), "--no-interactive", "--json"],
            cwd=REPO_ROOT,
            env=environment,
            input=loader,
            text=True,
            capture_output=True,
            timeout=120,
            check=False,
        )

    def stored() -> list[dict[str, dict[str, str]]]:
        listed = [STORE, kind, "list", "--source", "scratch", "--project", "scratch:probe"]
        items = json.loads(_run([*listed, "--json", "--no-interactive"], environment))["items"]
        assert isinstance(items, list), items
        return items

    for how, goals in NO_GOALS.items():
        refused = create(goals)
        assert refused.returncode == 2, f"{how}: {refused.stdout}{refused.stderr}"
        assert "goals" in refused.stdout + refused.stderr, f"{how}: {refused.stderr}"
        assert stored() == [], how
    created = create([GOAL])
    assert created.returncode == 0, created.stdout + created.stderr
    (record,) = stored()
    body = record["item"]["content"]
    assert _section(body, "## Goals", "## ") == f"- {GOAL}", body
