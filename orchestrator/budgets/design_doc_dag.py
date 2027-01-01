"""Measure the Planned tasks graph a design document shows, over four committed plan shapes.

The measurement behind the `design-doc-dag-label-size` and `design-doc-dag-natural-width`
budgets `orchestrator/budgets.yaml` registers, run by `design-doc-dag-label-size.sh` and
`design-doc-dag-natural-width.sh` beside this file. Each fixture under `fixtures/` here — 10,
21, 48 and 100 tasks copying real plan shapes — is first held to how it was made, then loaded
into a scratch `local-md` store through the store's own `task create`, read by the
pinned plan store's real `onetaskgraph project graph --format mermaid --direction auto
--group-by orchestrator.unit`, the graph a planning run's design writer is told to read
(`templates/planning/design.md.j2`), and drawn to an SVG by the real `just render-diagram`, as
the flow draws it. That one SVG states every figure read here: its natural width — the
`viewBox` before fitting to the page — the size its labels are drawn at, and the width a
reader sees it at, which its root states.

**How a fixture was made**, and what each is held to before it is measured: every task has
one or two prerequisites from the rank before and a 66-79-character title, the ranks hold the
tasks :data:`SHAPES` states, and each task's `orchestrator.unit` follows the fixture unit rule
— the root task is its own unit, each rank-1 task starts one, and each later task joins its
first prerequisite's unit. A fixture that drifted from that would measure a picture no plan
draws, so it is refused rather than measured.

`label-size` reports the smallest on-screen label size across the fixtures, in pixels: the
label font size times the displayed width (the SVG's stated width, capped at a board column's
880 px)
over the natural width, capped at the font size. `natural-width` reports the largest natural
width. Each reports its figure and each fixture's breakdown through the onebudgetspec SDK, and
never compares with a threshold: `orchestrator/budgets.yaml` is the one statement of each.
Both run whole, through `onebudgetspec check`, as the `orchestrator` project's cached
`budgets` target whenever anything they read moves, which is what proves the figures;
`test_design_doc_dag.py` beside this file drives each step, its refusals and both modes over a
small fixture through the same real tools.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from onebudgetspec_sdk import report

from orchestrator.record_shapes import NodeId
from orchestrator.root import REPO_ROOT

#: The task metadata key a plan's graph is grouped into units by.
UNIT_KEY = "orchestrator.unit"


class Shape(NamedTuple):
    """How one fixture was made: the tasks each rank holds, and the units the rule gives it."""

    ranks: tuple[int, ...]
    units: int


class FixtureTask(NamedTuple):
    """One task of a fixture, once held to how it was made."""

    id: NodeId
    title: str
    depends_on: tuple[NodeId, ...]
    unit: str


#: Each fixture by its task count.
SHAPES: Mapping[int, Shape] = {
    10: Shape((1, 4, 2, 1, 2), 5),
    21: Shape((1, 13, 4, 2, 1), 14),
    48: Shape((1, 28, 15, 4), 29),
    100: Shape((1, 56, 33, 10), 57),
}
FIXTURES = Path(__file__).resolve().parent / "fixtures"

#: The script whose page width a board column is, and every render here is laid out at.
RENDER_SCRIPT = REPO_ROOT / "scripts" / "render-diagram.sh"

#: The scratch source each fixture is loaded into.
SOURCE = "dagbudget"

#: Where an SVG's root states its natural size and the size it is shown at, and where its
#: style states its labels' font size.
ROOT = re.compile(r"<svg\b[^>]*>")
VIEW_BOX = re.compile(r'\sviewBox="[-\d.]+ [-\d.]+ ([\d.]+) ([\d.]+)"')
WIDTH = re.compile(r'\swidth="([\d.]+)"')
HEIGHT = re.compile(r'\sheight="([\d.]+)"')
FONT_SIZE = re.compile(r"font-size:\s*([\d.]+)px")


class Drawn(NamedTuple):
    """The figures one rendered SVG states, all positive."""

    natural: float
    tall: float
    font: float
    width: float
    height: float


class Unmeasured(Exception):
    """A measurement that could not be taken, saying what to repair."""


def graph_shape(answered: str) -> tuple[int, str]:
    """The unit count and direction of the store's `project graph --format json` answer.

    Held to the shape read here — an object whose `nodes` are objects and whose `direction`
    is text — so an answer of another shape is refused naming it, rather than read as zero
    units or a missing direction.
    """
    try:
        graph = json.loads(answered)
    except ValueError as error:
        raise Unmeasured(
            f"the store's graph answer is not JSON ({error}); {_GRAPH_REPAIR}"
        ) from None
    nodes = graph.get("nodes") if isinstance(graph, dict) else None
    direction = graph.get("direction") if isinstance(graph, dict) else None
    if (
        not isinstance(nodes, list)
        or not all(isinstance(node, dict) for node in nodes)
        or not all(isinstance(node.get("group", ""), str) for node in nodes)
        or not isinstance(direction, str)
    ):
        raise Unmeasured(
            "the store's graph answer is not an object of `nodes` objects, each `group` text, "
            "and a `direction`; " + _GRAPH_REPAIR
        )
    return len({node["group"] for node in nodes if node.get("group")}), direction


def created_id(answered: str) -> str:
    """The id the store's `task create --json` answer gives the one task it created."""
    try:
        answer = json.loads(answered)
    except ValueError as error:
        raise Unmeasured(
            f"the store's task-create answer is not JSON ({error}); {_GRAPH_REPAIR}"
        ) from None
    items = answer.get("items") if isinstance(answer, dict) else None
    held = items[0] if isinstance(items, list) and len(items) == 1 else None
    identifier = held.get("id") if isinstance(held, dict) else None
    if not isinstance(identifier, str) or not identifier:
        raise Unmeasured(
            "the store's task-create answer names no one created task by id; " + _GRAPH_REPAIR
        )
    return identifier


#: What to do about a graph answer of another shape.
_GRAPH_REPAIR = "re-provision the checkout with 'just bootstrap' so the pinned store answers"


def page_width() -> int:
    """The page width `scripts/render-diagram.sh` declares: a board column's, which a picture is
    fitted to and an SVG is laid out at too."""
    script = RENDER_SCRIPT.read_text(encoding="utf-8")
    found = re.search(r"^PAGE_WIDTH=(\d+)$", script, re.MULTILINE)
    if found is None or not int(found.group(1)):
        raise Unmeasured(
            "scripts/render-diagram.sh declares no positive PAGE_WIDTH; restore it with "
            "'git checkout -- scripts/render-diagram.sh' and retry"
        )
    return int(found.group(1))


def run(
    command: list[str],
    repair: str,
    env: Mapping[str, str] | None = None,
    cwd: Path = REPO_ROOT,
) -> str:
    """``command``'s output, or :class:`Unmeasured` naming its failure and ``repair``."""
    done = subprocess.run(command, cwd=cwd, env=env, text=True, capture_output=True, check=False)
    if done.returncode != 0:
        raise Unmeasured(
            f"{' '.join(command[:4])} exited {done.returncode}: {done.stderr.strip()}; {repair}"
        )
    return done.stdout


def shaped(tasks: int, shape: Shape, fixtures: Path) -> list[FixtureTask]:
    """The fixture of ``tasks`` tasks under ``fixtures``, held to ``shape``, as its tasks."""
    named = fixtures / f"plan-{tasks}.json"
    restore = f"restore it with 'git checkout -- orchestrator/budgets/fixtures/{named.name}'"
    document = json.loads(named.read_text(encoding="utf-8"))
    held = document.get("tasks") if isinstance(document, dict) else None
    if not isinstance(held, list) or len(held) != tasks:
        raise Unmeasured(f"{named} does not hold {tasks} tasks; {restore}")
    rank: dict[str, int] = {}
    made: list[FixtureTask] = []
    for task in held:
        match task:
            case {
                "id": str() as node,
                "title": str() as title,
                "depends_on": list() as deps,
                "unit": str() as unit,
            } if (
                66 <= len(title) <= 79
                and len(deps) <= 2
                and all(isinstance(dep, str) and dep in rank for dep in deps)
                and unit.strip() == unit != ""
                and len(unit) <= 60
            ):
                made.append(
                    FixtureTask(NodeId(node), title, tuple(NodeId(dep) for dep in deps), unit)
                )
            case _:
                raise Unmeasured(f"{named} holds a task not shaped as a fixture task; {restore}")
        rank[node] = 1 + max(rank[dep] for dep in deps) if deps else 0
    unit_of = {task.id: task.unit for task in made}
    for task in made:
        if any(rank[dep] != rank[task.id] - 1 for dep in task.depends_on) or (
            rank[task.id] > 1 and task.unit != unit_of[task.depends_on[0]]
        ):
            raise Unmeasured(f"{named}'s task {task.id} breaks the fixture rule; {restore}")
    starting = [task.unit for task in made if rank[task.id] <= 1]
    counted = tuple(sorted(rank.values()).count(at) for at in range(len(shape.ranks)))
    if (
        counted != shape.ranks
        or len(set(starting)) != len(starting)
        or len(set(unit_of.values())) != shape.units
    ):
        raise Unmeasured(f"{named}'s ranks or units are not the ones it was made with; {restore}")
    return made


def load(tasks: int, shape: Shape, fixtures: Path, env: Mapping[str, str], work: Path) -> str:
    """Load the fixture of ``tasks`` tasks into the scratch store, and answer its project id.

    Through the store's own command line, dependencies first, so each task names the ids the
    store gave the tasks it waits on.
    """
    native = f"plan-{tasks}"
    store = [str(REPO_ROOT / "node_modules" / ".bin" / "onetaskgraph"), "--no-interactive"]
    repair = "provision the checkout with 'just bootstrap' and retry"
    run(
        [
            *store,
            "project",
            "create",
            SOURCE,
            "--id",
            native,
            "--title",
            native,
            "--body-file",
            "/dev/null",
        ],
        repair,
        env,
        work,
    )
    created: dict[NodeId, str] = {}
    for task in shaped(tasks, shape, fixtures):
        command = [
            *store,
            "task",
            "create",
            SOURCE,
            "--project",
            f"{SOURCE}:{native}",
            "--title",
            task.title,
            "--body-file",
            "/dev/null",
            "--json",
            "--metadata",
            f"{UNIT_KEY}={json.dumps(task.unit)}",
        ]
        for dep in task.depends_on:
            command += ["--depends-on", created[dep]]
        created[task.id] = created_id(run(command, repair, env, work))
    return f"{SOURCE}:{native}"


def svg_size(svg: Path, named: str) -> Drawn:
    """What the SVG `just render-diagram` wrote for ``named`` states: its natural width and
    height, its label font size, and the width and height its root shows it at."""
    drawn = svg.read_text(encoding="utf-8")
    root = ROOT.search(drawn)
    opening = root.group(0) if root else ""
    figures = [
        float(found.group(index)) if found else 0.0
        for found, index in (
            (VIEW_BOX.search(opening), 1),
            (VIEW_BOX.search(opening), 2),
            (FONT_SIZE.search(drawn), 1),
            (WIDTH.search(opening), 1),
            (HEIGHT.search(opening), 1),
        )
    ]
    if not all(figures):
        raise Unmeasured(
            f"the SVG of {named} states no positive viewBox, label font size, width or height "
            "on its root, so render-diagram drew nothing measurable; re-provision with 'just "
            "bootstrap', or restore scripts/render-diagram.sh and config/mermaid/ from this "
            "checkout's history, and retry"
        )
    return Drawn(*figures)


def label_size(size: float, width: float, natural: float, column: int) -> float:
    """The on-screen size of a label drawn at ``size`` once its picture is fitted to ``column``.

    The picture shows at the width its SVG states, capped at the column, and its labels shrink
    by that width over its natural one; a picture shown wider than its natural width never
    grows them.
    """
    return min(size, size * min(width, column) / natural)


def measure(mode: str, shapes: Mapping[int, Shape], fixtures: Path) -> tuple[float, str]:
    """The figure ``mode`` names across the fixtures ``shapes`` names, and each's breakdown."""
    with tempfile.TemporaryDirectory(prefix="dagbudget-") as held:
        work = Path(held)
        store = work / "store"
        store.mkdir()
        user_layer = work / "config"
        user_layer.mkdir()
        # The scratch source is the only default, so a host's `ONETASKGRAPH_DEFAULT_SOURCES`
        # naming sources this directory does not configure cannot refuse the read. The store
        # reads an empty user layer of its own, so the host's — its sources, and a public
        # write boundary that refuses or cannot decide a write — never answers for synthetic
        # fixtures.
        env = {
            **os.environ,
            "XDG_CONFIG_HOME": str(user_layer),
            "ONETASKGRAPH_DEFAULT_SOURCES": SOURCE,
            f"ONETASKGRAPH_SOURCES__{SOURCE.upper()}__PLUGIN": "local-md",
            f"ONETASKGRAPH_SOURCES__{SOURCE.upper()}__CONFIG__ROOT": str(store),
        }
        provision = "provision the checkout with 'just bootstrap' and retry"
        figures: list[float] = []
        parts: list[str] = []
        for tasks, shape in shapes.items():
            project = load(tasks, shape, fixtures, env, work)
            read = [str(REPO_ROOT / "node_modules" / ".bin" / "onetaskgraph"), "project", "graph"]
            read += [project, "--direction", "auto", "--group-by", UNIT_KEY]
            mermaid = work / f"plan-{tasks}.mmd"
            # Read from the scratch directory, which holds no `onetaskgraph.yaml`: a graph
            # read asks every configured source, and the checkout's gitignored `local-md`
            # roots are absent from a publication worktree, which the store refuses.
            mermaid.write_text(run([*read, "--format", "mermaid"], provision, env, work), "utf-8")
            units, direction = graph_shape(run([*read, "--format", "json"], provision, env, work))
            svg = work / f"plan-{tasks}.svg"
            run(
                ["just", "--justfile", str(REPO_ROOT / "justfile"), "render-diagram"]
                + [str(mermaid), str(svg)],
                "repair what render-diagram names, then retry",
            )
            drawn = svg_size(svg, f"plan-{tasks}")
            if mode == "natural-width":
                figures.append(drawn.natural)
                parts.append(
                    f"plan-{tasks}: {drawn.natural:.0f} x {drawn.tall:.0f} px natural, "
                    f"{direction}, {units} units"
                )
                continue
            label = label_size(drawn.font, drawn.width, drawn.natural, page_width())
            figures.append(label)
            parts.append(
                f"plan-{tasks}: {label:.1f} px labels, SVG {drawn.width:.0f} x "
                f"{drawn.height:.0f} px, {svg.stat().st_size} bytes"
            )
        value = min(figures) if mode == "label-size" else max(figures)
        return round(value, 1), "; ".join(parts)


def main(argv: list[str]) -> int:
    if argv not in (["label-size"], ["natural-width"]):
        print(
            "design-doc-dag: name the one figure to measure, label-size or natural-width; run "
            "it as the budget's command through 'onebudgetspec check'",
            file=sys.stderr,
        )
        return 2
    try:
        report(*measure(argv[0], SHAPES, FIXTURES))
    except Unmeasured as exc:
        said = str(exc)
    except (OSError, ValueError) as exc:
        said = (
            f"{exc}; restore orchestrator/budgets/fixtures/ from this checkout's history and "
            "provision the checkout with 'just bootstrap', then retry"
        )
    else:
        return 0
    print(
        f"design-doc-dag: the {argv[0]} of the Planned tasks graph could not be measured: {said}",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
