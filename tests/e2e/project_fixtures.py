"""Materialize test-owned local Markdown projects for real onepipeline launches.

The root is this process's own for the `test-fixtures` source, resolved at each write
rather than at import: `tests/conftest.py` states it per test process at session scope,
which is after this module is imported. Nothing here removes what it wrote, and nothing
has to — the root goes with the process that owns it, under pytest's own temporary-root
retention. `tests/plan_fixture_source.py` says why no test process shares one.
"""

from __future__ import annotations

import atexit
import functools
import itertools
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, TypedDict

import boundary_home
import engine_writeback_keys
import plan_fixture_source
import plan_words
from published_tools import ONETASKGRAPH_BIN

from orchestrator.record_shapes import hosted_origin
from orchestrator.root import REPO_ROOT

#: The plan-store record keys and templates a plan's budgets live under, as this host's
#: `templates/plan-description.md.j2` and `templates/plan-task-budgets.md.j2` declare them.
PLAN_RECORD = "orchestrator.plan-budgets"
TASK_RECORD = "orchestrator.budgets"
DESCRIPTION_TEMPLATE = "plan-description"
DESCRIPTION_REFERENCE = f"onepipeline:{DESCRIPTION_TEMPLATE}"
TEMPLATE_ROOT = REPO_ROOT / "templates"
TASK_PARTIAL = TEMPLATE_ROOT / "plan-task-budgets.md.j2"

#: The scratch source a plan is written through: a private local Markdown source declared
#: over the root a caller names, for that one invocation.
_WRITER_SOURCE = "plan-records"


def _store(
    root: Path, *arguments: str, stdin: str | None = None, source: str = _WRITER_SOURCE
) -> dict[str, Any]:
    """Run the locked plan store against the private local source ``source`` over ``root``.

    Answers the store's `--json` document as parsed, `Any`-valued because its callers read
    the record ids it reports by key and the store's own CLI declares no typed answer.
    """
    settings = [
        f"sources.{source}.plugin=local-md",
        f"sources.{source}.config.root={root.resolve()}",
        f"sources.{source}.visibility=private",
    ]
    done = subprocess.run(
        [str(ONETASKGRAPH_BIN), *(word for one in settings for word in ("--set", one))]
        + [*arguments, "--json", "--no-interactive"],
        cwd=REPO_ROOT,
        input=stdin,
        text=True,
        capture_output=True,
        check=False,
    )
    if done.returncode != 0:
        raise AssertionError(f"the plan store refused {arguments[:3]}: {done.stderr}")
    answer = json.loads(done.stdout)
    assert isinstance(answer, dict)
    return answer


# llmlint: ignore[suppressions_justified] A plan fixture is the engine's open plan shape.
def write_plan_project(
    root: Path,
    plan: Mapping[str, Any],
    *,
    native_id: str | None = None,
    source: str = _WRITER_SOURCE,
) -> str:
    """Write the engine-shaped ``plan`` under the local Markdown ``root`` through the store.

    Written through a scratch source over ``root`` unless ``source`` names the configured
    source a launch will read it through: a task that delivers a ticket records that
    relation under the source it was written through, so a plan whose tasks deliver
    tickets is written through the source its run reads.

    Each task through `task create`, dependencies first, its fields as the engine's
    reserved `onepipeline.<field>` metadata (its `unit` as `orchestrator.unit`, a hosted
    `repo` as the record's own repositories), then the project, its plan-level fields as
    the same reserved keys. A project the root already holds is replaced whole. Answers the
    project's native id.
    """
    name = plan["name"]
    project = re.sub(r"[^a-z0-9-]+", "-", (native_id or name).lower()).strip("-")
    root.mkdir(parents=True, exist_ok=True)
    (root / "projects" / f"{project}.md").unlink(missing_ok=True)
    for record in sorted((root / "tasks").rglob("*.md")) if (root / "tasks").is_dir() else []:
        if f'\nproject: "{project}"\n' in record.read_text(encoding="utf-8") or (
            f"\nproject: {project}\n" in record.read_text(encoding="utf-8")
        ):
            record.unlink()
    nodes = [dict(task) for task in plan["tasks"]]
    ids = {node["id"] for node in nodes}
    created: dict[str, str] = {}
    waiting = nodes
    while waiting:
        ready = [
            node
            for node in waiting
            if all(dep in created for dep in node.get("deps", []) if dep in ids)
        ]
        if not ready:
            raise ValueError("the fixture plan's tasks depend on each other in a cycle")
        for node in ready:
            fields = dict(node)
            node_id = fields.pop("id")
            body = str(fields.pop("task", "")).rstrip()
            title = fields.pop("title", node_id)
            deps = fields.pop("deps", [])
            repo = fields.pop("repo", None)
            delivers = fields.pop("delivers", [])
            unit = fields.pop("unit", None)
            arguments = ["task", "create", source, "--project", project]
            arguments += ["--title", title, "--status", "todo"]
            metadata: dict[str, object] = {"onepipeline.id": node_id}
            metadata |= {f"onepipeline.{key}": value for key, value in fields.items()}
            cross = [dep for dep in deps if dep not in ids]
            if cross:
                metadata["onepipeline.deps"] = cross
            if unit is not None:
                metadata["orchestrator.unit"] = unit
            if repo is not None:
                hosted = hosted_origin(repo)
                if hosted is not None:
                    arguments += ["--repository", hosted]
                else:
                    metadata["onepipeline.repo"] = repo
            for key, value in metadata.items():
                arguments += ["--metadata", f"{key}={json.dumps(value)}"]
            for dep in deps:
                if dep in ids:
                    arguments += ["--depends-on", f"{source}:{created[dep]}"]
            for ticket in delivers:
                arguments += ["--delivers", ticket]
            answer = _store(root, *arguments, stdin=body, source=source)
            created[node_id] = str(answer["items"][0]["id"]).removeprefix(f"{source}:")
        waiting = [node for node in waiting if node["id"] not in created]
    arguments = ["project", "create", source, "--id", project, "--title", name]
    arguments += ["--body-file", "/dev/null"]
    for key, value in plan.items():
        if key not in {"name", "tasks"}:
            arguments += ["--metadata", f"onepipeline.{key}={json.dumps(value)}"]
    _store(root, *arguments, source=source)
    return project


_PROJECT_SEQUENCE = itertools.count()

#: Where the suite's shared stand-ins live: this module's own directory, and the only
#: spelling of it that survives a test module moving to another project.
HELPERS = Path(__file__).resolve().parent


def helper(name: str) -> Path:
    """One shared stand-in, refused by name when this checkout does not have it.

    Every caller reaches a stand-in through here rather than deriving it from its own
    `__file__`, because a caller that derives it is one move away from naming a path
    that does not exist — and a *paid provider's* stand-in that does not exist is not a
    stand-in at all. `ONEHARNESS_BIN_CODEX` naming nothing makes oneharness fall through
    to a real identity, and a `PATH` entry that is not a directory guards nothing, so
    the journey spends real turns and passes while doing it. That is not hypothetical:
    moving these two suites into their own project broke exactly this, and the first
    thing that said so was a review verdict no fixture had scripted.
    """
    found = HELPERS / name
    if not found.exists():
        raise AssertionError(
            f"the suite's shared stand-in {name!r} is not at {found}; a journey "
            f"substituting a path this checkout does not have routes its turn to the "
            f"real provider and spends it"
        )
    return found


#: The paid provider's stand-in and the guard covering the identities `ONEHARNESS_BIN_*`
#: cannot reach, so `reviewed` below spends a real review turn without spending money.
_FAKE_CODEX = helper("fake_codex.py")
_PAID_PROVIDER_GUARD = helper("no-paid-provider")

#: What the scripted reviewer answers: the judge-only run's supervisor decision, a pass,
#: repeated for every record — `tests/e2e/fake_codex.py` reuses its last scripted answer
#: once the list runs out. The plan checklist's llmlint batches are answered apart from it,
#: every rule holding.
_PASSING_VERDICT = json.dumps({"completion": True, "reason": "the stand-in reviewer passes it"})

#: Where the review turns this fixture spends keep their harness history, so they do not
#: land in the host's. One directory per process that imports this module, created at
#: import, and removed by the `TemporaryDirectory` finalizer when the interpreter that
#: imported it exits — the object is held at module scope for exactly that lifetime.
#: `tests/test_fixture_history_lifetime.py` starts a real interpreter and reads both ends.
_HISTORY_DIR = tempfile.TemporaryDirectory(prefix="ai-orchestrator-fixture-history-")
_HISTORY = Path(_HISTORY_DIR.name)


#: The scratch `onevcs` state roots registering a fixture's repositories public, one per set
#: of repositories and kept for the process, because each costs a real registration.
_PUBLIC_HOMES: dict[frozenset[str], Path] = {}


# llmlint: ignore[suppressions_justified] A plan fixture is the engine's open plan shape.
def written_as_planned(root: Path, plan: Mapping[str, Any], native_id: str | None) -> None:
    """Write ``plan`` under ``root`` through the store, its repositories registered public.

    The store's boundary classifies each task by what the registry answers for the
    repositories it names, and this process's registry answers none of a fixture's — which
    it would read as private — where the planner a fixture stands in for writes under a
    registry that knows them public. So the write runs against a scratch state root that
    registers them, and every task is classified as that planner's write would be.
    """
    repositories = frozenset(
        repository for repository in plan_repositories(plan) if hosted_origin(repository)
    )
    home = _PUBLIC_HOMES.get(repositories)
    if home is None:
        scratch = Path(tempfile.mkdtemp(prefix="fixture-registry-"))
        atexit.register(shutil.rmtree, scratch, ignore_errors=True)
        home = boundary_home.registered_home(scratch, public=sorted(repositories))
        _PUBLIC_HOMES[repositories] = home
    saved = dict(os.environ)
    os.environ.update(boundary_home.environment(None, home, transports=False))
    try:
        write_plan_project(root, plan, native_id=native_id)
    finally:
        os.environ.clear()
        os.environ.update(saved)


def local_project(
    content: str,
    name: str,
    *,
    approve: bool = True,
    environment: Mapping[str, str] | None = None,
) -> str:
    """Write one unique authoring project, with its design document approved, and answer its id.

    **The approval is part of what a launchable project is**, which is why it is here and
    not left to each journey to remember. A launch is refused against a project whose
    design document is missing or unapproved, so a fixture that wrote only the plan would
    produce a project no `just orchestrate` could start — and every journey that launches
    one would be asserting about that refusal instead of about what it came to test.

    Each task records the fixture's one unit unless it names its own, because a task
    without one is refused by `just check-plan`.

    The document is rendered the way a design-doc dispatch renders one — the pinned
    engine's `template resolve design-doc` piped into the pinned store's `document create`
    — and the approval is recorded by the registered `design-approval` adapter
    (:func:`approve_design`), the seam a person's Approve reaches, so no journey built on
    this begins from state the exercised interface cannot produce. What the approval
    *decides* is proven in `tests/e2e/planning/test_design_url_step_output_e2e.py`; what it
    does here is put a fixture project into the one state a launch accepts.
    ``approve=False`` leaves the document unapproved, for a journey whose subject is that
    approval's own answer.
    """
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    native = f"test-{os.getpid()}-{next(_PROJECT_SEQUENCE)}-{slug}"
    plan = json.loads(content)
    if not isinstance(plan, dict):
        raise ValueError("a plan fixture must be a JSON object")
    plan.setdefault("name", native)
    # Every task records the unit it changes, as a planner's do, which `just check-plan`
    # refuses a task without; a fixture's task that names none changes the fixture itself.
    for task in plan.get("tasks", []):
        if isinstance(task, dict):
            task.setdefault("unit", FIXTURE_UNIT)
    written_as_planned(plan_fixture_source.root(), plan, native)
    project = f"test-fixtures:{native}"
    budgeted(
        plan_fixture_source.SOURCE, native, no_budgets(plan_repositories(plan)), resolving(project)
    )
    _designed(native)
    if approve:
        approved(project, environment)
    return project


#: The concerns every fixture plan's checklist answers, each as not applicable: a fixture
#: plan does no work at any scale, and the plan-level budget answers are what every plan
#: carries.
FIXTURE_CONCERNS = (
    "latency",
    "quota and rate-limit headroom",
    "scaling with data",
    "spend",
    "resource use",
    "gate time",
    "change cycle time",
)


# llmlint: ignore[suppressions_justified] A plan fixture is the engine's open plan shape.
def plan_repositories(plan: Mapping[str, Any]) -> list[str]:
    """Every repository ``plan``'s tasks name, as the origin a repo-wide effect states it."""
    tasks = plan.get("tasks")
    return sorted(
        {
            hosted_origin(task["repo"]) or task["repo"]
            for task in (tasks if isinstance(tasks, list) else [])
            if isinstance(task, dict) and isinstance(task.get("repo"), str)
        }
    )


def no_budgets(repositories: Iterable[str]) -> dict[str, object]:
    """The plan-level budget answers of a plan that needs no budget, and says why for each.

    Every concern of the checklist answered not applicable, and one repo-wide effect of
    `none` for each repository the plan changes — the answers `just check-plan` passes for a
    plan whose work moves nothing anybody measures. Its tasks own no budget.
    """
    return {
        "overview": "A fixture plan.",
        "sizing": "One fixture run, over a handful of records.",
        "workload": "One fixture run, over a handful of records.",
        "ten_x_summary": "Nothing: ten fixture runs are still a handful of records.",
        "ten_x": "Nothing: ten fixture runs are still a handful of records.",
        "checklist": [
            {
                "concern": concern,
                "budget": "",
                "not_applicable": f"n/a because the fixture does no work {concern} measures",
                "summary": f"The fixture does no work {concern} measures.",
            }
            for concern in FIXTURE_CONCERNS
        ],
        "repo_wide_effects": [
            {"repository": repository, "budget": "", "effect": "none", "summary": ""}
            for repository in sorted(set(repositories))
        ],
        "realistic_data": [],
        "spike_findings": [],
    }


def _resolved(name: str, environment: Mapping[str, str] | None = None) -> str:
    """The loader document the pinned engine states for the host template ``name``."""
    resolved = subprocess.run(
        [str(_ENGINE), "template", "resolve", name, "--json"]
        + ["--template-root", str(REPO_ROOT / "templates")],
        cwd=REPO_ROOT,
        env=None if environment is None else dict(environment),
        text=True,
        capture_output=True,
        check=False,
    )
    if resolved.returncode != 0:
        raise AssertionError(f"the {name} template did not resolve: {resolved.stderr}")
    return resolved.stdout


def budgeted(
    source: str,
    native: str,
    answers: Mapping[str, object],
    environment: Mapping[str, str] | None = None,
    *,
    analysis: bool = True,
) -> str:
    """State ``native``'s plan-level budget ``answers`` the way a planner writes them.

    The pinned engine's `template resolve plan-description` piped into the pinned store's
    `project create --id`, which replaces the project's description with the rendering and
    keeps its metadata, beside `--metadata orchestrator.plan-budgets=<the same answers>`.
    With ``analysis=False``, render overview alone without recording project analysis.
    The project keeps its title. Answers the project's qualified id.
    """
    if environment is None:
        environment = resolving(f"{source}:{native}")
    shown = subprocess.run(
        [str(ONETASKGRAPH_BIN), "project", "show", f"{source}:{native}", "--json"],
        cwd=REPO_ROOT,
        env=None if environment is None else dict(environment),
        text=True,
        capture_output=True,
        check=False,
    )
    if shown.returncode != 0:
        raise AssertionError(f"the fixture's project could not be read: {shown.stderr}")
    title = json.loads(shown.stdout)["items"][0]["item"]["title"]
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as written:
        json.dump({**_words(description=True), **answers}, written)
        written.flush()
        created = subprocess.run(
            [str(ONETASKGRAPH_BIN), "project", "create", source, "--id", native]
            + ["--title", title, "--template-loader", "-", "--answers", written.name]
            + (["--metadata", f"{PLAN_RECORD}={json.dumps(answers)}"] if analysis else [])
            + ["--metadata", f"onepipeline.user_words={json.dumps(plan_words.claim())}"]
            + ["--no-interactive"],
            cwd=REPO_ROOT,
            env=None if environment is None else dict(environment),
            input=_resolved(DESCRIPTION_TEMPLATE, environment),
            text=True,
            capture_output=True,
            check=False,
        )
    if created.returncode != 0:
        raise AssertionError(f"the fixture's plan description was not created: {created.stderr}")
    return f"{source}:{native}"


# llmlint: ignore[suppressions_justified] A plan fixture is the engine's open plan shape.
def store_written(plan: Mapping[str, Any], *, native_id: str | None = None) -> dict[str, str]:
    """The records the pinned store writes for ``plan``, by root-relative path.

    For a stand-in planner that writes its plan's records as files: they are created by
    :func:`write_plan_project` through the store's own `project create` and `task
    create` in a scratch root, and read back as the store wrote them, so the stand-in leaves
    exactly what a planner's own store commands leave rather than a shape only it produces.
    The repositories the plan names are registered public in a scratch `onevcs` state root
    for the write, as the planner the stand-in plays has them, so the store's boundary
    classifies each task as that planner's write would.
    """
    with tempfile.TemporaryDirectory(prefix="store-written-") as scratch:
        root = Path(scratch) / "records"
        written_as_planned(root, plan, native_id)
        return {
            path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
            for path in sorted(root.rglob("*"))
            if path.is_file()
        }


# llmlint: ignore[suppressions_justified] A plan fixture is the engine's open plan shape.
def described_record(
    plan: Mapping[str, Any], native: str, answers: Mapping[str, object]
) -> tuple[Path, str]:
    """``native``'s project record, describing ``answers``, as a local Markdown store keeps it.

    For a stand-in planner that writes its plan's records as files: the record is the
    pinned store's own, created through :func:`write_plan_project` and then `budgeted`
    into a scratch local source of its own and read back, so the stand-in leaves exactly what
    a planner's `project create` leaves. Answers its path under a source's root, and its
    content.
    """
    with tempfile.TemporaryDirectory(prefix="described-record-") as scratch:
        root = Path(scratch)
        write_plan_project(root, plan, native_id=native)
        variables = {
            "ONETASKGRAPH_SOURCES__DESCRIBEDRECORD__PLUGIN": "local-md",
            "ONETASKGRAPH_SOURCES__DESCRIBEDRECORD__CONFIG__ROOT": str(root),
        }
        budgeted("describedrecord", native, answers, {**os.environ, **variables})
        relative = Path("projects") / f"{native}.md"
        return relative, (root / relative).read_text(encoding="utf-8")


def _words(*, description: bool) -> dict[str, object]:
    """What every fixture's rendering answers, as `plan_words` states it: the `user_words`,
    with a task's `goals` or a description's `manager_guidance` beside them."""
    words: dict[str, object] = {"user_words": plan_words.USER_WORDS}
    if description:
        words["manager_guidance"] = plan_words.MANAGER_GUIDANCE
    else:
        words["goals"] = plan_words.GOALS
    return words


def described(answers: Mapping[str, object]) -> dict[str, object]:
    """A project record as the store answers one whose description renders ``answers``.

    The content is the pinned tools' own rendering of the `plan-description` template, and
    the metadata the record and the provenance the store keeps beside it: what a unit test
    stands in at the store CLI without writing a store. Rendered once per answers.
    """
    return {
        "content": _rendered_description(
            json.dumps({**_words(description=True), **answers}, sort_keys=True)
        ),
        "metadata": {
            PLAN_RECORD: dict(answers),
            "onetaskgraph.template": {"template": DESCRIPTION_REFERENCE},
            "onepipeline.user_words": plan_words.stated_claim(),
        },
    }


@functools.cache
def _rendered_description(answers: str) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as written:
        written.write(answers)
        written.flush()
        rendered = subprocess.run(
            [str(ONETASKGRAPH_BIN), "template", "render", "--template-loader", "-"]
            + ["--answers", written.name, "--no-interactive"],
            cwd=REPO_ROOT,
            input=_resolved(DESCRIPTION_TEMPLATE),
            text=True,
            capture_output=True,
            check=False,
        )
    if rendered.returncode != 0:
        raise AssertionError(f"the plan description did not render: {rendered.stderr}")
    return rendered.stdout


def budget_section(budgets: list[dict[str, object]]) -> str:
    """The `## Budgets` section a task owning ``budgets`` renders, through the pinned store.

    The partial `templates/plan-task-budgets.md.j2` alone, exactly as `plan-task` includes
    it, so a fixture task's body carries what a rendered task's does.
    """
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as written:
        json.dump({"budgets": budgets}, written)
        written.flush()
        rendered = subprocess.run(
            [str(ONETASKGRAPH_BIN), "template", "render", str(TASK_PARTIAL)]
            + ["--search-path", str(TEMPLATE_ROOT)]
            + ["--answers", written.name, "--no-interactive"],
            cwd=REPO_ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
    if rendered.returncode != 0:
        raise AssertionError(f"the budgets section did not render: {rendered.stderr}")
    return rendered.stdout


def owning(
    source: str,
    native: str,
    node: str,
    budgets: object,
    environment: Mapping[str, str] | None = None,
    answers: Mapping[str, object] | None = None,
) -> str:
    """Record ``budgets`` as the `orchestrator.budgets` metadata of ``native``'s task ``node``.

    Through the store's own `task metadata set`, the way a planner records them beside a
    task it rendered with them; the task is found by its node id. With ``answers``, the task
    is first regenerated the way a planner renders it — the pinned engine's `template resolve
    plan-task` piped into the store's own `task render`, with ``budgets`` as its `budgets`
    answer beside ``answers`` — so its body carries their `## Budgets` section. Answers its
    qualified id.
    """
    env = None if environment is None else dict(environment)
    listed = subprocess.run(
        [str(ONETASKGRAPH_BIN), "task", "list", "--source", source, "--project", native]
        + ["--limit", "1000", "--json"],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    if listed.returncode != 0:
        raise AssertionError(f"the fixture's tasks could not be listed: {listed.stderr}")
    (task,) = [
        held["id"]
        for held in json.loads(listed.stdout)["items"]
        if held["item"]["metadata"].get("onepipeline.id") == node
    ]
    if answers is not None:
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as written:
            json.dump({**_words(description=False), **answers, "budgets": budgets}, written)
            written.flush()
            rendered = subprocess.run(
                [str(ONETASKGRAPH_BIN), "task", "render", task, "--template-loader", "-"]
                + ["--answers", written.name, "--no-interactive"],
                cwd=REPO_ROOT,
                env=env,
                input=_resolved("plan-task", environment),
                text=True,
                capture_output=True,
                check=False,
            )
        if rendered.returncode != 0:
            raise AssertionError(f"the fixture's task was not rendered: {rendered.stderr}")
    recorded = subprocess.run(
        [str(ONETASKGRAPH_BIN), "task", "metadata", "set", task, TASK_RECORD]
        + [json.dumps(budgets)],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    if recorded.returncode != 0:
        raise AssertionError(f"the fixture's task budgets were not recorded: {recorded.stderr}")
    return str(task)


#: The variable naming the `onevcs` registry a process reads.
ONEVCS_HOME = "ONEVCS_HOME"

#: A registry of this process's own, holding a stand-in checkout for each origin a fixture
#: plan names alone that the registry the suite runs under does not resolve. Removed with
#: the interpreter that imported this module, as :data:`_HISTORY_DIR` is.
_STAND_IN_DIR = tempfile.TemporaryDirectory(prefix="ai-orchestrator-fixture-registry-")


def register_stand_in(home: Path, origin: str, checkout: Path) -> Path:
    """Register a checkout at ``checkout`` whose origin is ``origin``, in the registry ``home``.

    A stand-in carries no repository layer of its own, so a design-doc chain resolved
    through it is the host template alone — the chain a repository carrying no override
    resolves to. Nothing fetches its origin. Answers the checkout.
    """
    environment = {**os.environ, ONEVCS_HOME: str(home)}
    for command in (
        ["git", "init", "-q", "-b", "main", str(checkout)],
        ["git", "-C", str(checkout), "remote", "add", "origin", f"https://{origin}.git"],
        ["git", "-C", str(checkout), "-c", "user.name=Fixture"]
        + ["-c", "user.email=fixture@example.invalid"]
        + ["commit", "-q", "--allow-empty", "-m", "chore: seed"],
        ["onevcs", "register", str(checkout)],
    ):
        done = subprocess.run(command, env=environment, text=True, capture_output=True)
        if done.returncode != 0:
            raise AssertionError(f"the stand-in for {origin} was not registered: {done.stderr}")
    return checkout


def _plan_repository(project: str, environment: Mapping[str, str]) -> str | None:
    """The one origin every task of ``project`` names, or ``None`` when they name no one."""
    source, native = project.split(":", 1)
    listed = subprocess.run(
        [str(ONETASKGRAPH_BIN), "task", "list", "--source", source, "--project", native]
        + ["--limit", "1000", "--json", "--no-interactive"],
        cwd=REPO_ROOT,
        env=dict(environment),
        text=True,
        capture_output=True,
        check=False,
    )
    if listed.returncode != 0:
        return None
    items = json.loads(listed.stdout)["items"]
    named = {tuple(held["item"].get("repositories") or []) for held in items}
    match sorted(named):
        case [(origin,)]:
            return str(origin)
        case _:
            return None


def resolving(project: str, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment ``project``'s design-doc chain resolves in, from ``base``.

    A plan whose tasks all name one repository resolves through that repository's
    registered checkout, and a fixture plan may name an
    origin no registry here holds. Its approval and its launch then read a registry of this
    process's own, where that origin is a layerless stand-in — the chain such a checkout
    without an override of its own resolves to. ``base`` defaults to this process's
    environment, and is answered unchanged when its registry already resolves the origin.
    """
    environment = dict(os.environ if base is None else base)
    repository = _plan_repository(project, environment)
    if repository is None:
        home = boundary_home.registered_home(
            Path(_STAND_IN_DIR.name), public=boundary_home.FIXTURE_REPOSITORIES
        )
        return boundary_home.environment(environment, home)
    resolved = subprocess.run(
        ["onevcs", "resolve", repository],
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if resolved.returncode == 0:
        return environment
    # These are public fixture repositories. Register their visibility as well as a
    # layerless checkout so the store can screen the document regenerated below.
    home = boundary_home.registered_home(
        Path(_STAND_IN_DIR.name), public=(*boundary_home.FIXTURE_REPOSITORIES, repository)
    )
    return boundary_home.environment(environment, home)


def review_bar(environment: Mapping[str, str] | None = None) -> str:
    """The bar a plan review attests under: the planner member's judge fingerprint."""
    env = dict(os.environ if environment is None else environment)
    env["PATH"] = f"{REPO_ROOT / '.venv' / 'bin'}{os.pathsep}{env['PATH']}"
    return subprocess.run(
        [str(REPO_ROOT / ".venv" / "bin" / "oneagentgraph"), "run", "graphs/planner.yaml"]
        + [
            "--judge-only",
            "--member",
            "worker",
            "--persona",
            "graphs/../personas/planner.yaml",
            "--bar-fingerprint",
        ],
        cwd=REPO_ROOT,
        # Match plan-attestation-check.sh: llmlint's resolved release is part of the bar.
        env=env,
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()


def attested_reviewed(project: str, environment: Mapping[str, str] | None = None) -> str:
    """Record `plan-review` on the project, its tasks and its registered outputs.

    Through the store's own `attest` verbs, under the bar `just review-plan` attests under,
    which is the state a review that passed leaves: a journey about something other than the
    review starts from it without spending a judged turn. Answers the project's id.
    """
    env = dict(os.environ if environment is None else environment)
    source, native = project.split(":", 1)
    listed = subprocess.run(
        [str(ONETASKGRAPH_BIN), "task", "list", "--source", source, "--project", native]
        + ["--limit", "1000", "--json", "--no-interactive"],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    records = [("task", held["id"]) for held in json.loads(listed.stdout)["items"]]
    outputs = subprocess.run(
        ["scripts/onepipeline.sh", "plan", "outputs", project, "--json"],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    records.extend(("document", held["id"]) for held in json.loads(outputs.stdout)["outputs"])
    bar = review_bar(env)
    for kind, item in [*records, ("project", project)]:
        done = subprocess.run(
            [str(ONETASKGRAPH_BIN), kind, "attest", item, "--kind", "plan-review"]
            + ["--by", "review-plan", "--bar", bar, *engine_writeback_keys.excludes()]
            + ["--no-interactive"],
            cwd=REPO_ROOT,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
        if done.returncode != 0:
            raise AssertionError(f"the fixture could not attest {item}: {done.stderr}")
    return project


def approved(project: str, environment: Mapping[str, str] | None = None) -> str:
    """Make ``project`` launchable: every record reviewed, its design document approved.

    `just orchestrate`'s registered check refuses a plan unless every task and the project
    carry a valid `plan-review` attestation and its design document a valid
    `design-approval`. The review is attested through the store's own verb
    (:func:`attested_reviewed`); the approval through :func:`approve_design`, the adapter
    the engine runs when a person answers Approve. Answers the project's id.
    """
    environment = resolving(project, environment)
    attested_reviewed(project, environment)
    approve_design(project, environment)
    return project


class ApprovalBinding(TypedDict):
    """The board copy's design document and the key an approval of it is taken over: what a
    design question's `approval` holds and what the `design-approval` adapter answers."""

    board_copy: str
    key: str


class ApprovalRequest(ApprovalBinding):
    """What the engine hands the adapter on Approve: the binding and who is approving."""

    actor: str
    on_behalf_of: str | None


#: Who a fixture's approval is recorded for: a person, acting for nobody else.
FIXTURE_APPROVER = "user:fixture"


# llmlint: ignore-block[tests_mirror_real_usage] A person approves by answering a planning run's bound design question, and the engine refuses an approval-bound item raised any other way ("an approval reference is accepted only from a configured phase"), so a fixture plan with no planning run reaches the approval only through the adapter the engine runs on that answer, handed the request the engine hands it. Its callers are journeys whose subject is a launch, not the approval; the answer itself is driven through the item by tests/e2e/planning/test_design_url_step_output_e2e.py and the planning journeys.  # noqa: E501 - a directive is one line
def approve_design(
    project: str,
    environment: Mapping[str, str] | None = None,
    checkout: Path = REPO_ROOT,
    actor: str = FIXTURE_APPROVER,
) -> ApprovalBinding:
    """Approve ``project``'s one design document through the registered adapter.

    What the engine does when a person answers the design question's Approve, without a
    planning run around it: the store's `document approval snapshot` names the document's
    current key under this host's design-doc template, and that request, with ``actor`` as
    the person approving, is handed to `scripts/design-approval.sh record`, the adapter
    `.onepipeline/config.yaml` registers, on its standard input, run in ``checkout``.
    Answers the adapter's answer, ``{board_copy, key}``.
    """
    if environment is None:
        environment = resolving(project)
    env = dict(environment)

    def run(argv: list[str], stdin: str | None = None) -> str:
        done = subprocess.run(
            argv, cwd=checkout, env=env, input=stdin, text=True, capture_output=True, check=False
        )
        if done.returncode != 0:
            raise AssertionError(
                f"the fixture could not approve {project}'s design document: "
                f"{' '.join(argv)}: {done.stdout}{done.stderr}"
            )
        return done.stdout

    store = ["scripts/plan-store.sh", "node_modules/.bin/onetaskgraph"]
    listed = json.loads(
        run(
            [
                *store,
                *("document", "list", "--source", project.split(":", 1)[0]),
                *("--project", project),
                *("--metadata", "onetaskgraph.template/template=onepipeline:design-doc"),
                *("--json", "--no-interactive"),
            ]
        )
    )
    documents = [item["id"] for item in listed["items"]]
    if len(documents) != 1:
        raise AssertionError(f"{project} holds {len(documents)} design documents, not one")
    bar = json.loads(run(["scripts/onepipeline.sh", "template", "resolve", "design-doc", "--json"]))
    snapshot = json.loads(
        run(
            [
                *store,
                *("document", "approval", "snapshot", documents[0]),
                *("--kind", "design-approval", "--bar", bar["digest"]),
                *("--json", "--no-interactive"),
            ]
        )
    )
    request = ApprovalRequest(
        board_copy=snapshot["board_copy"], key=snapshot["key"], actor=actor, on_behalf_of=None
    )
    answered: ApprovalBinding = json.loads(
        run(["scripts/design-approval.sh", "record"], json.dumps(request))
    )
    return answered


# llmlint: ignore-end[tests_mirror_real_usage]


#: The pinned engine, whose `template resolve` states the design-doc template a fixture's
#: document is rendered from.
_ENGINE = REPO_ROOT / "node_modules" / ".bin" / "onepipeline"


def _designed(native: str) -> None:
    """Render the design document a fixture project is launched against.

    Its title carries the project's own unique native id, and that is load-bearing rather
    than cosmetic: a record is copied over the destination it matches **by title**, and
    one test process writes every one of its projects into one root, so two documents
    sharing a title would let one project's approval land on another's document. The store
    writes it through a staging file and a rename, so a read walking `documents/` while the
    next fixture writes never meets one half-written.
    """
    root = plan_fixture_source.root()
    designed(
        plan_fixture_source.SOURCE,
        native,
        [
            {
                "task": "the plan's own tasks",
                "delivers": "the fixture",
                "depends_on": "none",
                "location": f"{root}/tasks/{native}",
            }
        ],
    )


#: The one unit a fixture's design document says changes.
FIXTURE_UNIT = "Fixture"


class GraphImage(TypedDict):
    """What :func:`designed` takes to open a document's Planned tasks with a graph image."""

    answers: Mapping[str, object]
    assets: Sequence[Path]


def graph_image(directory: Path) -> GraphImage:
    """What a fixture document of a plan with a dependency edge carries to open with its graph.

    The design-doc template refuses a document listing more than one planned task with a
    dependency between them unless its Planned tasks section opens with an image of the
    plan's graph held as its asset; `just finish-plan` renders that image from the plan. A
    fixture that writes its document directly stands in for the render with one small SVG
    written into ``directory``, given as :func:`designed`'s ``answers`` and ``assets``.
    """
    image = directory / "plan-dag.svg"
    directory.mkdir(parents=True, exist_ok=True)
    image.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20" viewBox="0 0 40 20">'
        '<rect x="1" y="1" width="12" height="18"/><rect x="27" y="1" width="12" height="18"/>'
        '<line x1="13" y1="10" x2="27" y2="10" stroke="black"/></svg>\n',
        encoding="utf-8",
    )
    return GraphImage(answers={"dag_image": image.name}, assets=[image])


def designed(
    source: str,
    native: str,
    planned_tasks: list[dict[str, str]],
    environment: dict[str, str] | None = None,
    budget_answers: Mapping[str, object] | None = None,
    answers: Mapping[str, object] | None = None,
    assets: Sequence[Path] = (),
) -> None:
    """Render ``native``'s design document into ``source`` the way a design-doc dispatch does.

    The pinned engine's `template resolve design-doc` piped into the pinned store's
    `document create`, titled and identified after the project, so the launch check
    reads it as a rendering of this host's template rather than a hand-written body it
    refuses. ``environment`` is the store's, for a journey that points ``source`` at a
    root of its own; the planned tasks are the one answer a journey states, because each
    row's location is where that journey's store put the task. Every row changes the one
    unit the fixture is, unless it names its own. ``budget_answers`` are the document's
    budget answers (`plan_budgets` and `budgets`), when given;
    ``answers`` replace any of the others, and each of ``assets`` is given with `--asset`.
    """
    if environment is None:
        environment = resolving(f"{source}:{native}")
    composed = {
        "what": f"The fixture plan {native}.",
        "why": "A journey needs a project it can launch.",
        "goals": ["The journey launches the project."],
        "architecture": "One project, its tasks, and this document.",
        "units": [
            {
                "name": FIXTURE_UNIT,
                "repository": "ai-orchestrator",
                "part": "",
                "summary": "Nothing outside this fixture reads it.",
                "reversible": [],
                "decisions": [],
            }
        ],
        "acceptance_criteria": ["The journey that launched it passes."],
        "planned_tasks": [{"unit": FIXTURE_UNIT, **row} for row in planned_tasks],
        **(budget_answers or {}),
        **(answers or {}),
    }
    resolved = subprocess.run(
        [str(_ENGINE), "template", "resolve", "design-doc", "--json"]
        + ["--template-root", str(REPO_ROOT / "templates")],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if resolved.returncode != 0:
        raise AssertionError(f"the design-doc template did not resolve: {resolved.stderr}")
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as written:
        json.dump(composed, written)
        written.flush()
        created = subprocess.run(
            [str(ONETASKGRAPH_BIN), "document", "create", source]
            + ["--project", native, "--title", f"Design: {native}", "--id", f"{native}-design"]
            + ["--template-loader", "-", "--answers", written.name, "--no-interactive"]
            + [flag for asset in assets for flag in ("--asset", str(asset))],
            cwd=REPO_ROOT,
            env=environment,
            input=resolved.stdout,
            text=True,
            capture_output=True,
            check=False,
        )
    if created.returncode != 0:
        raise AssertionError(f"the fixture's design document was not created: {created.stderr}")


def project_from_plan(
    plan: Path,
    name: str | None = None,
    *,
    approve: bool = True,
    environment: Mapping[str, str] | None = None,
) -> str:
    """Store a JSON plan as a local project through the committed source layout."""
    return local_project(
        plan.read_text(encoding="utf-8"),
        name or plan.stem,
        approve=approve,
        environment=environment,
    )


def reviewed(project: str) -> str:
    """Review ``project`` through the real `just review-plan`, and answer its id.

    A plan `just orchestrate` launches is one something has already reviewed, so a journey
    about any *other* refusal has to start from that state. It is reached the way an
    operator reaches it — the real recipe, the real `scripts/review-plan-item.sh`, the real
    judge-only run and llmlint — rather than by writing the attestation directly, so no
    journey built on this begins from state the exercised interface
    cannot produce. Only the paid provider is scripted, at the seam every other journey
    here scripts it at.
    """
    environment = dict(os.environ)
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment["ONEHARNESS_BIN_CODEX"] = str(_FAKE_CODEX)
    # And the identities that seam cannot reach; see `no_paid_provider`.
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment["PATH"] = f"{_PAID_PROVIDER_GUARD}{os.pathsep}{environment['PATH']}"
    environment["FAKE_CODEX_ANSWERS"] = json.dumps([_PASSING_VERDICT])
    environment["XDG_STATE_HOME"] = str(_HISTORY)
    # A Codex home of its own too: over this host's, whose thread index the stand-in cannot
    # seed a granted judge from, the review would end on oneharness's `codex-reindex` line.
    codex_home = _HISTORY / "codex-home"
    codex_home.mkdir(parents=True, exist_ok=True)
    environment["CODEX_HOME"] = str(codex_home)
    # The review keeps its run state under the runs root, so it is given this process's own
    # rather than whichever one the caller's names.
    environment["ONEPIPELINE_RUNS_DIR"] = str(_HISTORY / "runs")
    reviewing = subprocess.run(
        ["just", "review-plan", project],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if reviewing.returncode != 0:
        raise AssertionError(
            f"the fixture could not review {project} through `just review-plan`: "
            f"{reviewing.stdout}{reviewing.stderr}"
        )
    return project


# llmlint: ignore[suppressions_justified] The fixture reconstructs open plan metadata.
def read_project_plan(project: str) -> dict[str, Any]:
    """Read a stored project through onetaskgraph's public JSON command surface."""
    source, native = project.split(":", 1)

    # llmlint: ignore[suppressions_justified] The CLI owns this open JSON schema.
    def read(*arguments: str) -> dict[str, Any]:
        completed = subprocess.run(
            [str(ONETASKGRAPH_BIN), *arguments, "--json"],
            cwd=REPO_ROOT,
            text=True,
            capture_output=True,
            check=True,
        )
        payload = json.loads(completed.stdout)
        assert isinstance(payload, dict)
        return payload

    project_item = read("project", "show", project)["items"][0]["item"]
    plan = {
        key.removeprefix("onepipeline."): value
        for key, value in project_item.get("metadata", {}).items()
        if key.startswith("onepipeline.")
    }
    plan.setdefault("name", project_item["title"])
    listed = read("task", "list", "--source", source, "--project", native, "--limit", "1000")[
        "items"
    ]
    ids = {record["id"]: record["item"]["metadata"]["onepipeline.id"] for record in listed}
    # llmlint: ignore[suppressions_justified] Tasks include open round-tripped metadata.
    tasks: list[dict[str, Any]] = []
    for record in listed:
        item = record["item"]
        node = {
            key.removeprefix("onepipeline."): value
            for key, value in item.get("metadata", {}).items()
            if key.startswith("onepipeline.")
        }
        node.update(title=item.get("title"), task=item.get("content"))
        if item.get("repositories"):
            node["repo"] = item["repositories"][0]
        dependencies = [
            ids[edge["to"]["id"]] for edge in read("task", "deps", record["id"])["items"]
        ]
        if dependencies:
            node["deps"] = dependencies
        tasks.append(node)
    plan["tasks"] = tasks
    return plan
