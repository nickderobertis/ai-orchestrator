"""Each planning document reaches the board titled as its own template says.

A design document, a spike report and a spike brief are rendered from this host's templates by
the pinned engine's `template resolve` and the locked plan store, and copied with their plan
onto the loopback GitHub board (`tests/github_board.py`). Each is an issue titled through its
template's `title_template`, and the board answers all three as documents and none as a task.

The second journey is the upgrade a host makes: a report copied to the board before its
template stated a title is an issue titled `DESIGN: ` recording no title template. The store's
own migration records it as a document, and regenerating it from today's template has the next
copy retitle that same issue.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from github_board import BOARD, BOARD_TASK_TITLE, _serving_board
from planning_bench import local_source

from orchestrator.root import REPO_ROOT

STORE = str(REPO_ROOT / "node_modules" / ".bin" / "onetaskgraph")
PLAN = "scratch:plan"
TASK = "feat: add the health route"
TITLE_KEY = "onetaskgraph.title_template"

#: Each document's own title and answers, by the template it is rendered from.
DOCUMENTS: dict[str, tuple[str, dict[str, object]]] = {
    "design-doc": (
        "Health route",
        {
            "what": "A health route.",
            "why": "Operators cannot see an outage.",
            "goals": ["Operators can poll the route."],
            "architecture": "One route.",
            "units": [],
            "acceptance_criteria": ["Operators can poll the route."],
        },
    ),
    "spike-report": (
        "Probe latency under load",
        {
            "spike": "spike-latency",
            "branch": "plan/spike-latency",
            "harness": "`just probe` at the root.",
            "method": "A loopback server.",
            "candidates": [],
            "findings": [],
        },
    ),
    "spike-brief": ("What the probe costs", {"overview": "Measure the probe.", "spikes": []}),
}


def _run(environment: dict[str, str], *argv: str, stdin: str | None = None) -> str:
    done = subprocess.run(  # noqa: S603 - this checkout's own wrapper and locked plan store
        list(argv),
        cwd=REPO_ROOT,
        env=environment,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, f"{argv}:\n{done.stdout}\n{done.stderr}"
    return done.stdout


def _store(environment: dict[str, str], *argv: str, stdin: str | None = None) -> Any:
    answered = json.loads(
        _run(environment, STORE, *argv, "--json", "--no-interactive", stdin=stdin)
    )
    assert not answered.get("errors"), answered
    return answered


def _plan(tmp_path: Path) -> dict[str, str]:
    """A drafting source holding a plan of one task, and the environment that reaches it."""
    root = tmp_path / "store"
    root.mkdir()
    environment = os.environ | local_source("scratch", root)
    _store(
        environment,
        *("project", "create", "scratch", "--id", "plan", "--title", "Health plan"),
        *("--body-file", "/dev/null"),
    )
    _store(
        environment,
        *("task", "create", "scratch", "--project", PLAN, "--title", TASK),
        stdin="## What\n\nA task.\n",
    )
    return environment


def _resolved(environment: dict[str, str], template: str) -> str:
    """This host's ``template`` as the pinned engine hands it to the store."""
    resolver = str(REPO_ROOT / "scripts" / "onepipeline.sh")
    return _run(environment, resolver, "template", "resolve", template, "--json")


def _before_it_stated_a_title(loader: str, directory: Path) -> str:
    """The resolved template as it was before its front matter stated a title, its source
    read from ``directory`` in place of this host's template directory."""
    resolved = json.loads(loader)
    (host,) = resolved["search_path"]
    directory.mkdir()
    source = (Path(host) / resolved["entry"]).read_text(encoding="utf-8")
    source, dropped = re.subn(r"(?m)^title_template: .*\n", "", source)
    assert dropped == 1, source[:200]
    (directory / resolved["entry"]).write_text(source, encoding="utf-8")
    del resolved["digest"]
    return json.dumps(resolved | {"search_path": [str(directory)]})


def _write(environment: dict[str, str], tmp_path: Path, template: str, loader: str) -> None:
    """Create the plan's document of ``template`` from ``loader``, as its writer does."""
    title, answers = DOCUMENTS[template]
    answered = tmp_path / f"{template}.json"
    answered.write_text(json.dumps(answers), encoding="utf-8")
    _store(
        environment,
        *("document", "create", "scratch", "--project", PLAN, "--id", f"plan-{template}"),
        *("--title", title, "--template-loader", "-", "--answers", str(answered)),
        stdin=loader,
    )


def _copy(environment: dict[str, str]) -> None:
    _store(environment, "project", "copy", PLAN, "--to", "plans", "--documents")


def _listed(environment: dict[str, str], kind: str) -> list[str]:
    """The own title of every item of ``kind`` the board lists, whatever plan it is in."""
    answered = _store(environment, kind, "list", "--source", "plans")
    return sorted(one["item"]["title"] for one in answered["items"])


# llmlint: ignore-block[e2e_not_mocked] GitHub's Projects API is the one boundary doubled,
# because a copy onto it writes to a live board; the templates, the pinned engine's `template
# resolve`, and the locked plan store's render, copy, listing and migration are real.
# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] These journeys sit in the
# planning project, which keys its inputs on `templates/`, `scripts/` and `config/` whole: the
# trees the renders read.
def test_each_planning_document_is_titled_on_the_board_by_its_own_template(
    tmp_path: Path,
) -> None:
    environment = _plan(tmp_path)
    for template in DOCUMENTS:
        _write(environment, tmp_path, template, _resolved(environment, template))

    with _serving_board() as remote:
        board = environment | remote
        _copy(board)
        titles = sorted(issue.title for issue in BOARD.issues_created_and_kept())
        documents, tasks = _listed(board, "document"), _listed(board, "task")

    assert titles == sorted(
        [
            "DESIGN: Health route",
            "SPIKE: Probe latency under load",
            "SPIKE BRIEF: What the probe costs",
            "Health plan",
            TASK,
        ]
    )
    assert documents == sorted(title for title, _ in DOCUMENTS.values())
    assert tasks == sorted([BOARD_TASK_TITLE, TASK])


def test_a_report_an_earlier_release_titled_design_is_retitled_in_place(tmp_path: Path) -> None:
    environment = _plan(tmp_path)
    own_title = DOCUMENTS["spike-report"][0]
    loader = _resolved(environment, "spike-report")
    earlier = _before_it_stated_a_title(loader, tmp_path / "templates")
    _write(environment, tmp_path, "spike-report", earlier)

    with _serving_board() as remote:
        board = environment | remote
        _copy(board)
        (issue,) = [one for one in BOARD.issues if one.title == own_title]
        # What an earlier release left: the label in the title and nothing in the record.
        issue.title = f"DESIGN: {own_title}"
        issue.body, dropped = re.subn(rf',"{re.escape(TITLE_KEY)}":"[^"]*"', "", issue.body)
        assert dropped == 1, issue.body
        held = len(BOARD.issues)

        # Until it is recorded it reads as a task, and a copy of its plan is refused.
        assert _listed(board, "document") == []
        assert f"DESIGN: {own_title}" in _listed(board, "task")
        refused = subprocess.run(  # noqa: S603 - this checkout's own locked plan store
            [STORE, "project", "copy", PLAN, "--to", "plans", "--documents", "--no-interactive"],
            cwd=REPO_ROOT,
            env=board,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert refused.returncode != 0, refused.stdout
        assert "sources migrate" in refused.stdout + refused.stderr, refused.stderr

        migrate = ("sources", "migrate", "plans", "--document-title", "DESIGN: {{ title }}")
        named = json.dumps(_store(board, *migrate, "--dry-run"))
        assert f"DESIGN: {own_title}" in named and TASK not in named, named
        assert _listed(board, "document") == [], "a dry run records nothing"
        _store(board, *migrate)
        assert _listed(board, "document") == [own_title]
        assert issue.title == f"DESIGN: {own_title}"

        _store(
            board,
            *("document", "render", "scratch:plan-spike-report", "--template-loader", "-"),
            stdin=loader,
        )
        _copy(board)
        assert issue in BOARD.issues and issue.title == f"SPIKE: {own_title}"
        assert len(BOARD.issues) == held, [one.title for one in BOARD.issues]
        assert _listed(board, "document") == [own_title]
        assert _listed(board, "task") == sorted([BOARD_TASK_TITLE, TASK])


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]
# llmlint: ignore-end[e2e_not_mocked]
