"""The suite's plan-store reader: this checkout's installed CLI, asked for `--json`.

No production code reads the plan store through Python; the host's readers run the store's
CLI from their scripts. What is left here serves the journeys that set up or read back a
store of their own — always through the `onetaskgraph` `bun.lock` installed in this
checkout (`published_tools.ONETASKGRAPH_BIN`), never one from `PATH` — together with the
shapes those journeys write a plan and find its records by.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import NamedTuple, NewType, NotRequired, TypedDict

from published_tools import ONETASKGRAPH_BIN

from orchestrator.root import REPO_ROOT

#: The writable plugin a journey's scratch source is declared with.
WRITABLE_PLUGIN = "local-md"
#: The directories of a `local-md` root a record sits in: `<root>/projects/<project>.md`
#: and `<root>/tasks/…`. The store owns the layout; these are what a journey finds them by.
PROJECTS_DIRECTORY = "projects"
TASKS_DIRECTORY = "tasks"


class PlanNode(TypedDict):
    """One node of a plan a journey writes."""

    id: str
    task: NotRequired[str]
    title: NotRequired[str]
    deps: NotRequired[list[str]]
    repo: NotRequired[str]
    delivers: NotRequired[list[str]]
    unit: NotRequired[str]


class PlanDocument(TypedDict):
    """A plan a journey writes: its name and its nodes."""

    name: str
    tasks: list[PlanNode]


#: An item's `<source>:<native>` id, as the store answers it.
QualifiedId = NewType("QualifiedId", str)


class StoredTask(NamedTuple):
    """One task a listing answered, in the fields these journeys read."""

    id: QualifiedId
    content: str | None
    metadata: dict[str, object]
    #: The `local-md` file holding it; None on a source that keeps no files.
    path: Path | None


class Edge(NamedTuple):
    """One dependency a project's graph draws: ``dependent`` waits on ``dependency``."""

    dependency: QualifiedId
    dependent: QualifiedId


# llmlint: ignore-block[modern_domain_modeling] The documents' shape has one source, the
# schema the installed CLI emits; each reader below takes the fields it names out of one and
# hands its callers a typed record, so a restatement of the whole document would be a second
# copy of that contract.
def _answer(*arguments: str) -> dict[str, object]:
    """One store read's whole JSON document, refused as :class:`OSError` unless complete.

    The store exits non-zero when it refuses a read and when any source failed to answer
    one, with what the others said still on stdout, so nothing partial is read.
    """
    asked = f"onetaskgraph {' '.join(arguments)}"
    ran = subprocess.run(  # noqa: S603 - the pinned store this checkout installs
        [str(ONETASKGRAPH_BIN), *arguments, "--no-interactive"],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if ran.returncode != 0:
        raise OSError(f"{asked} exited {ran.returncode}: {ran.stderr.strip()}")
    answer = json.loads(ran.stdout)
    if not isinstance(answer, dict):
        raise OSError(f"{asked} answered no JSON object: {ran.stdout}")
    if answer.get("errors"):
        raise OSError(f"{asked} could not read every source: {json.dumps(answer['errors'])}")
    return answer


def _rows(answer: dict[str, object], key: str) -> list[dict[str, object]]:
    """The list of objects ``answer`` holds under ``key``, which every such answer carries."""
    rows = answer.get(key)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise OSError(f"the plan store answered no list of {key}: {json.dumps(answer)}")
    return rows


def configured_settings() -> dict[str, object]:
    """Every setting the store resolves for this checkout, by its dotted key."""
    return {
        str(setting["key"]): setting["value"]
        for setting in _rows(_answer("config", "show", "--json"), "settings")
    }


def reachable(source: str) -> tuple[str, ...]:
    """`sources route`'s `reachable` for ``source``: itself, then each source it routes to."""
    found = _answer("sources", "route", source, "--json").get("reachable")
    if not isinstance(found, list):
        raise OSError(f"the plan store answered no sources reachable from {source!r}: {found!r}")
    return tuple(str(name) for name in found)


def project_tasks(project: str) -> list[StoredTask]:
    """Every task of the qualified ``project``, in the store's order.

    A listing is a page, so `--all` follows each one to the last; the store refuses a page
    cursor it has already followed rather than walking it for ever.
    """
    source, _, native = project.partition(":")
    listed = _answer("task", "list", "--source", source, "--project", native, "--all", "--json")
    return [_stored_task(row) for row in _rows(listed, "items")]


def _stored_task(row: dict[str, object]) -> StoredTask:
    item = row.get("item")
    if not isinstance(item, dict):
        raise OSError(f"the plan store listed a task with no item: {json.dumps(row)}")
    location = item.get("location") or {}
    return StoredTask(
        id=QualifiedId(str(row["id"])),
        content=item.get("content"),
        metadata=item["metadata"],
        path=Path(location["path"]) if "path" in location else None,
    )


def project_edges(project: str) -> list[Edge]:
    """Every dependency edge of the qualified ``project``, refused if any source went unasked."""
    graph = _answer("project", "graph", project, "--complete", "--format", "json")
    return [
        Edge(QualifiedId(str(edge["from"])), QualifiedId(str(edge["to"])))
        for edge in _rows(graph, "edges")
    ]


# llmlint: ignore-end[modern_domain_modeling]


def ensure_writable_source_root(source: str) -> Path:
    """The writable `local-md` root the store resolves for ``source``, created if absent."""
    values = configured_settings()
    plugin = values.get(f"sources.{source}.plugin")
    configured = values.get(f"sources.{source}.config.root")
    if plugin != WRITABLE_PLUGIN:
        raise OSError(f"source {source!r} is a {plugin!r} source")
    if not isinstance(configured, str) or not configured or "\0" in configured:
        raise OSError(f"source {source!r} names no valid root")
    root = Path(configured) if Path(configured).is_absolute() else REPO_ROOT / configured
    if root.exists() and not root.is_dir():
        raise OSError(f"source {source!r} root {root} is not a directory")
    root.mkdir(parents=True, exist_ok=True)
    if not os.access(root, os.W_OK | os.X_OK):
        raise OSError(f"source {source!r} root {root} is not writable")
    return root
