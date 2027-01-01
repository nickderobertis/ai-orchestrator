"""Acceptance criteria that name their verifier, as the host's templates render them.

A plan task's one `acceptance_criteria` list holds strings and `{criterion, verifier}`
objects, `verifier` `judge` or `merge-path`, the shape the adopted engine's own `plan-task`
declares. Everything here goes through what a planner and a design writer run: the pinned
engine's `template resolve` piped into the locked plan store's `template render` (or `task
create`), then the engine's own `plan check` and `plan task` over a scratch `local-md` plan.

Two renderings are held byte for byte against what the toolchain before this adoption
(onepipeline 0.121.0, onetaskgraph 0.17.3) rendered from the same answers, kept under
`goldens/`: a plan task with no merge-path-verified entry, and a follow-up task. The
plan task is rendered against a copy of `templates/` whose shared `dispatch-appendix.md` is
a fixed stub, because the appendix's wording is prose this repository rewrites on its own
schedule and not the shape these goldens hold.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

from orchestrator.root import REPO_ROOT

STORE = str(REPO_ROOT / "node_modules" / ".bin" / "onetaskgraph")
WRAPPER = str(REPO_ROOT / "scripts" / "onepipeline.sh")
GOLDEN = Path(__file__).parent / "goldens"
#: What the stub appendix holds, so a rendering's tail is known exactly.
STUB_APPENDIX = "APPENDIX STUB\n"
WORDS = [{"quote": "Give the service a health route operators can poll."}]


def _budget(budget_id: str, file: str) -> dict[str, object]:
    return {
        "schema_version": 3,
        "id": budget_id,
        "name": "Health route latency",
        "basis": "measured",
        "repository": "github.com/example/service",
        "file": file,
        "file_change": "add",
        "measure": "latency",
        "inner_measure_reason": "",
        "unit": "ms",
        "direction": "max",
        "threshold": 100,
        "workload": "200 operators at the busiest hour",
        "evidence": "A spike measured it.",
        "command": "scripts/measure.sh",
        "source": "direct",
        "check_runtime_seconds": 5,
    }


#: A task of judge-verified criteria only, with a project budget, a root budget and a
#: public node of a mixed plan, so every derived criterion the host's override adds renders.
JUDGE_ONLY: dict[str, object] = {
    "what": "Add a health route.",
    "why": "Operators poll it.",
    "goals": ["The route answers."],
    "acceptance_criteria": ["The route answers 200.", "A second line\nwrapped."],
    "budgets": [
        _budget("health-latency", "services/api/budgets.yaml"),
        _budget("gate-latency", "budgets.yaml"),
    ],
    "boundary": {"mixed": True, "clearance": "public"},
}
#: The same task, its criteria interleaving strings, `judge` objects and `merge-path` objects.
CRITERIA: list[str | dict[str, str]] = [
    "The route answers 200.",
    {
        "criterion": "The route's body is JSON.",
        "verifier": "merge-path",
        "check": "tests/test_health.py",
        "merge_path": "pre-push",
    },
    {"criterion": "The report quotes one request's timing.", "verifier": "judge"},
    {
        "criterion": "The route is listed in the API index.",
        "verifier": "merge-path",
        "check": "tests/test_index.py::test_lists_health",
        "merge_path": "test (ubuntu-latest)",
    },
    "A second line\nwrapped.",
]
MIXED: dict[str, object] = JUDGE_ONLY | {"acceptance_criteria": CRITERIA}
FOLLOW_UP = {
    "mode": "initial",
    "batch": "run-1",
    "checkout": "/srv/checkout",
    "task_file": "/srv/batch/task.md",
}


def _local_source(source: str, root: Path) -> dict[str, str]:
    """The plan store's environment layer declaring ``source`` a private `local-md` source."""
    prefix = "ONETASKGRAPH_SOURCES__" + source.upper().replace("-", "_")
    return {
        f"{prefix}__PLUGIN": "local-md",
        f"{prefix}__CONFIG__ROOT": str(root),
        f"{prefix}__VISIBILITY": "private",
    }


def _run(
    argv: list[str], environment: dict[str, str] | None = None, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - this checkout's wrapper and the locked store
        argv,
        cwd=REPO_ROOT,
        env=environment if environment is not None else dict(os.environ),
        input=stdin,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


def _ok(done: subprocess.CompletedProcess[str]) -> str:
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def _loader(name: str, root: Path) -> str:
    return _ok(_run([WRAPPER, "template", "resolve", name, "--json", "--template-root", str(root)]))


def _stubbed(tmp_path: Path) -> Path:
    root = tmp_path / "templates"
    shutil.copytree(REPO_ROOT / "templates", root)
    (root / "dispatch-appendix.md").write_text(STUB_APPENDIX, encoding="utf-8")
    return root


def _render(tmp_path: Path, name: str, answers: dict[str, object], root: Path) -> str:
    written = tmp_path / f"{name}-{len(list(tmp_path.iterdir()))}.json"
    written.write_text(json.dumps(answers), encoding="utf-8")
    words = ["--var", f"user_words={json.dumps(WORDS)}"] if name == "plan-task" else []
    return _ok(
        _run(
            [STORE, "template", "render", "--template-loader", "-", "--answers", str(written)]
            + [*words, "--no-interactive"],
            stdin=_loader(name, root),
        )
    )


def _criteria(body: str) -> str:
    start = body.index("## Acceptance criteria\n")
    return body[start : body.index(STUB_APPENDIX, start)]


def test_a_mixed_list_renders_the_budget_criteria_judge_verified_and_each_check_line(
    tmp_path: Path,
) -> None:
    body = _render(tmp_path, "plan-task", MIXED, _stubbed(tmp_path))
    judged = body.split("### Judge-verified\n\n", 1)[1].split("\n### Merge-path-verified", 1)[0]
    assert judged.startswith(
        "- The route answers 200.\n"
        "- The report quotes one request's timing.\n"
        "- A second line\n  wrapped.\n"
        "- Budget `health-latency` is registered in `services/api/budgets.yaml`"
    ), judged
    assert "- Budget `gate-latency` is registered in `budgets.yaml`" in judged, judged
    assert "- Nothing this task produces names anything private" in judged, judged
    assert _criteria(body).endswith(
        "### Merge-path-verified\n\n"
        "- The route's body is JSON.\n"
        "  Check: `tests/test_health.py`, run on the merge path by `pre-push`.\n"
        "- The route is listed in the API index.\n"
        "  Check: `tests/test_index.py::test_lists_health`, run on the merge path by "
        "`test (ubuntu-latest)`.\n\n"
    ), _criteria(body)


def test_a_task_with_no_merge_path_entry_renders_exactly_as_before(tmp_path: Path) -> None:
    body = _render(tmp_path, "plan-task", JUDGE_ONLY, _stubbed(tmp_path))
    assert "### " not in _criteria(body), body
    assert body == (GOLDEN / "plan-task-judge-only.md").read_text(encoding="utf-8")


def test_a_follow_up_task_renders_exactly_as_before(tmp_path: Path) -> None:
    body = _render(tmp_path, "follow-up-task", dict(FOLLOW_UP), REPO_ROOT / "templates")
    assert body == (GOLDEN / "follow-up-task.md").read_text(encoding="utf-8")


def test_plan_check_accepts_both_and_plan_task_composes_the_groups(tmp_path: Path) -> None:
    """Both tasks are created through the real templates; the engine loads the plan, and
    the task it would dispatch for the mixed node carries both groups."""
    store = tmp_path / "store"
    store.mkdir()
    # The repository below is registered into a copy of this process's state root, never
    # into the root itself: every later test in this process reads that root, and the plan
    # store's public boundary cannot decide a write once it registers a checkout it removed.
    home = tmp_path / "onevcs-home"
    shutil.copytree(os.environ["ONEVCS_HOME"], home)
    environment = os.environ | _local_source("scratch", store) | {"ONEVCS_HOME": str(home)}
    root = REPO_ROOT / "templates"
    description = tmp_path / "description.json"
    description.write_text(
        json.dumps(
            {"overview": "Add a health route.", "user_words": WORDS, "manager_guidance": "None."}
        ),
        encoding="utf-8",
    )
    _ok(
        _run(
            [STORE, "project", "create", "scratch", "--id", "criteria", "--title", "Criteria"]
            + ["--template-loader", "-", "--answers", str(description)]
            + ["--metadata", "onepipeline.schema_version=3", "--no-interactive"],
            environment,
            _loader("plan-description", root),
        )
    )
    # A merge-path-verified criterion names a check its node's repository's merge path runs,
    # so the grouped node works a local repository, whose merge path is its pre-push hook.
    repository = tmp_path / "service"
    origin = tmp_path / "service.git"
    _ok(_run(["git", "init", "-q", "--bare", str(origin)]))
    _ok(_run(["git", "init", "-q", str(repository)]))
    _ok(_run(["git", "-C", str(repository), "remote", "add", "origin", str(origin)]))
    hook = repository / ".git" / "hooks" / "pre-push"
    hook.write_text("#!/bin/sh\nexec pytest\n", encoding="utf-8")
    hook.chmod(0o755)
    _ok(
        _run(
            [str(REPO_ROOT / ".venv" / "bin" / "onevcs"), "register", str(repository)], environment
        )
    )
    local = [
        entry | {"merge_path": "pre-push"}
        if isinstance(entry, dict) and "merge_path" in entry
        else entry
        for entry in CRITERIA
    ]
    for node, answers in (
        ("judged", JUDGE_ONLY),
        ("grouped", MIXED | {"acceptance_criteria": local}),
    ):
        written = tmp_path / f"{node}.json"
        written.write_text(json.dumps(answers | {"user_words": WORDS}), encoding="utf-8")
        repo = ["--metadata", f"onepipeline.repo={json.dumps(str(repository))}"]
        _ok(
            _run(
                [STORE, "task", "create", "scratch", "--project", "scratch:criteria"]
                + ["--title", f"feat: the {node} route", "--template-loader", "-"]
                + ["--answers", str(written), "--no-interactive"]
                + ["--metadata", f"onepipeline.id={json.dumps(node)}"]
                + ["--metadata", 'onepipeline.persona="engineer"']
                + (repo if node == "grouped" else []),
                environment,
                _loader("plan-task", root),
            )
        )
    checked = _ok(
        _run(
            [WRAPPER, "plan", "check", "scratch:criteria", "--require-rendered", "true"],
            environment,
        )
    )
    assert "scratch:criteria: accepted" in checked, checked

    task = _ok(
        _run([WRAPPER, "plan", "task", "scratch:criteria", "--node", "grouped"], environment)
    )
    judged, merged = task.split("### Judge-verified\n", 1)[1].split("### Merge-path-verified\n")
    assert "- The report quotes one request's timing.\n" in judged, task
    assert "- The route's body is JSON.\n" not in judged, task
    assert (
        "- The route's body is JSON.\n"
        "  Check: `tests/test_health.py`, run on the merge path by `pre-push`.\n"
    ) in merged, task
    # The engine's instruction to the judge for that group rides with the dispatched task.
    assert "Never require that the worker ran that check" in merged, task


#: The design document's answers besides its criteria: one unit, a two-task graph.
DESIGN: dict[str, object] = {
    "what": "W.",
    "why": "Y.",
    "goals": ["The route answers."],
    "architecture": "A.",
    "units": [
        {
            "name": "service",
            "repository": "service",
            "part": "",
            "summary": "s",
            "reversible": [],
            "decisions": [],
        }
    ],
    "graph": {
        "nodes": [
            {
                "id": "p:t1",
                "title": "Add the route",
                "group": "service",
                "location": {"path": "tasks/t1.md"},
                "external": False,
            },
            {
                "id": "p:t2",
                "title": "Document it",
                "group": "docs",
                "location": {"path": "tasks/t2.md"},
                "external": False,
            },
        ],
        "edges": [{"from": "p:t1", "to": "p:t2"}],
    },
    "delivers": {"p:t1": "the route", "p:t2": "its page"},
    "dag_image": "",
}
#: The Planned-tasks section the toolchain before this adoption rendered from `DESIGN`.
PLANNED_TASKS = (
    "## Planned tasks\n\n"
    "<details>\n<summary>All 2 planned tasks</summary>\n\n"
    "| Task | Unit | What it delivers | Depends on | Where it lives |\n"
    "| --- | --- | --- | --- | --- |\n"
    "| Add the route | service | the route | none | tasks/t1.md |\n"
    "| Document it | docs | its page | [Add the route](tasks/t1.md) | tasks/t2.md |\n\n"
    "</details>\n"
)


def _design(tmp_path: Path, criteria: Sequence[object]) -> tuple[str, str]:
    body = _render(
        tmp_path,
        "design-doc",
        DESIGN | {"acceptance_criteria": list(criteria)},
        REPO_ROOT / "templates",
    )
    section = body[body.index("## Acceptance criteria\n") : body.index("## Planned tasks\n")]
    return section, body[body.index("## Planned tasks\n") :]


def test_a_design_document_lists_each_criterion_under_its_verifiers_heading(
    tmp_path: Path,
) -> None:
    section, planned = _design(tmp_path, CRITERIA)
    assert section == (
        "## Acceptance criteria\n\n"
        "### Judge-verified\n\n"
        "- The route answers 200.\n"
        "- The report quotes one request's timing.\n"
        "- A second line\n  wrapped.\n\n"
        "### Merge-path-verified\n\n"
        "- The route's body is JSON.\n"
        "- The route is listed in the API index.\n\n"
    ), section
    assert planned == PLANNED_TASKS, planned


def test_a_plain_list_of_strings_is_judge_verified_and_keeps_an_empty_merge_path_heading(
    tmp_path: Path,
) -> None:
    section, planned = _design(tmp_path, ["The route answers 200.", "It is documented."])
    assert section == (
        "## Acceptance criteria\n\n"
        "### Judge-verified\n\n"
        "- The route answers 200.\n"
        "- It is documented.\n\n"
        "### Merge-path-verified\n\n"
    ), section
    assert planned == PLANNED_TASKS, planned


def test_only_merge_path_criteria_keep_an_empty_judge_heading(tmp_path: Path) -> None:
    only = [entry for entry in CRITERIA if isinstance(entry, dict) and "check" in entry]
    section, _ = _design(tmp_path, only)
    assert section == (
        "## Acceptance criteria\n\n"
        "### Judge-verified\n\n"
        "### Merge-path-verified\n\n"
        "- The route's body is JSON.\n"
        "- The route is listed in the API index.\n\n"
    ), section


def test_the_design_step_asks_for_one_list_each_entry_with_its_task_criteria_verifier(
    tmp_path: Path,
) -> None:
    written = tmp_path / "design-step.json"
    written.write_text(
        json.dumps({"plan": "authoring:p", "native": "p", "brief_text": "B."}), encoding="utf-8"
    )
    prompt = " ".join(
        _ok(
            _run(
                [STORE, "template", "render", str(REPO_ROOT / "templates/planning/design.md.j2")]
                + ["--answers", str(written), "--no-interactive"]
            )
        ).split()
    )
    assert (
        "Answer `acceptance_criteria` with the plan's one criteria list, each entry with the "
        "verifier of the task criteria it summarizes"
    ) in prompt, prompt
    assert "`{criterion, verifier: merge-path, check, merge_path}`" in prompt, prompt
