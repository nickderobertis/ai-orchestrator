"""The plan store this host locks carries a document's images through a copy.

A visual plan's spike report and design document reference paired and single screenshots
and SVG diagrams as `![alt](./<name>)`, are written into the drafting source with each image
as an `--asset`, and are copied onward from there. This drives that sequence through the
locked `node_modules/.bin/onetaskgraph`, run from this checkout's root, over two scratch `local-md`
sources declared the way the store's own environment layer declares a source. The
screenshots are generated per test from seeded pseudo-random pixels, so compression cannot
shrink them below the size a real screenshot has and no two are alike; the diagrams are drawn
by the real `just render-diagram`, as a design writer draws them, and a design document is
rendered from this host's real `design-doc` template by the engine's `template resolve`.

The second source is public to the store, so each copy first asks the host's private
sources about the addresses its text names, here on a loopback board: a copy lands only
once they answer, and one that cannot read them is refused before it writes anything.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import struct
import subprocess
import zlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

import github_board
from published_tools import ENGINE_BIN, ONETASKGRAPH_BIN

from orchestrator.root import REPO_ROOT

#: The two scratch sources: the one a plan is drafted in, and the one it is copied to.
DRAFTED = "drafted"
COPIED = "copied"
PROJECT = "visual-plan"
DOCUMENT = "spike-report"
#: An address the report names. The adopted store asks a private source only about the
#: addresses a public copy names, so a report naming none is copied with no inventory read.
TICKET = "https://github.com/nickderobertis/ai-orchestrator/issues/1"


def _png(path: Path, seed: int, side: int = 200) -> bytes:
    """Write an RGB PNG of seeded random pixels to ``path`` and answer its bytes.

    At the default side that is 120,200 bytes of random scanlines, which zlib cannot shrink,
    so the file is about 120 KB: inside the 50 KB to 500 KB a real screenshot spans.
    """
    pixels = random.Random(seed)
    raw = b"".join(b"\x00" + pixels.randbytes(side * 3) for _ in range(side))

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = struct.pack(">I", zlib.crc32(kind + data))
        return struct.pack(">I", len(data)) + kind + data + crc

    header = struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)
    image = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(image)
    return image


#: What the store reports each image's content type as, by its suffix.
CONTENT_TYPES = {".png": "image/png", ".svg": "image/svg+xml"}


def _diagram(source: str, path: Path) -> bytes:
    """Draw the Mermaid ``source`` to the SVG ``path`` with the real `just render-diagram`."""
    mermaid = path.with_suffix(".mmd")
    mermaid.write_text(source, encoding="utf-8")
    drawn = subprocess.run(
        ["just", "render-diagram", str(mermaid), str(path)],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=180,
    )
    assert drawn.returncode == 0, (drawn.stdout, drawn.stderr)
    mermaid.unlink()
    image = path.read_bytes()
    assert image.startswith(b"<svg"), image[:80]
    return image


def _environment(root: Path) -> dict[str, str]:
    """This process's environment with the two scratch sources declared under ``root``."""
    sources: dict[str, str] = {}
    for name in (DRAFTED, COPIED):
        (root / name).mkdir(parents=True)
        variable = f"ONETASKGRAPH_SOURCES__{name.upper()}__"
        sources[f"{variable}PLUGIN"] = "local-md"
        sources[f"{variable}CONFIG__ROOT"] = str(root / name)
    return {**os.environ, **sources}


def _ran(
    environment: Mapping[str, str], *arguments: str, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the locked plan-store CLI from this checkout, answering however it ended."""
    return subprocess.run(
        [str(ONETASKGRAPH_BIN), *arguments, "--json"],
        cwd=REPO_ROOT,
        env=dict(environment),
        input=stdin,
        text=True,
        capture_output=True,
        check=False,
        timeout=120,
    )


def _store(environment: Mapping[str, str], *arguments: str, stdin: str | None = None) -> Any:
    """Run the locked plan-store CLI from this checkout and answer its JSON document."""
    ran = _ran(environment, *arguments, stdin=stdin)
    assert ran.returncode == 0, (arguments, ran.stdout, ran.stderr)
    return json.loads(ran.stdout)


class Asset(NamedTuple):
    """One asset as `document show --json` lists it."""

    name: str
    sha256: str
    content_type: str
    path: Path


class ShownDocument(NamedTuple):
    """What `document show --json` answers for one document: its content and its assets."""

    content: str
    assets: tuple[Asset, ...]


def _shown(environment: Mapping[str, str], qualified: str) -> ShownDocument:
    """The document `document show --json` answers for ``qualified``.

    The assets are a member of the answer beside its one item rather than of the item.
    """
    shown = _store(environment, "document", "show", qualified)
    (item,) = shown["items"]
    content = item["item"]["content"]
    assert isinstance(content, str), (qualified, item)
    assets = tuple(
        Asset(
            name=str(asset["name"]),
            sha256=str(asset["sha256"]),
            content_type=str(asset["content_type"]),
            path=Path(asset["path"]),
        )
        for asset in shown["assets"]
    )
    return ShownDocument(content=content, assets=assets)


def _draft_the_document(
    environment: Mapping[str, str], body: Path, images: Path, generated: Mapping[str, bytes]
) -> None:
    """Create the project and the document, with each generated image as an asset."""
    _store(environment, "project", "create", DRAFTED, "--id", PROJECT, "--title", "Visual plan")
    _store(
        environment,
        *("document", "create", DRAFTED, "--project", PROJECT, "--title", "Spike report"),
        *("--id", DOCUMENT, "--body-file", str(body), "--no-interactive"),
        *(arg for name in generated for arg in ("--asset", str(images / name))),
    )


# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] The plan-store-assets
# leaf owns this real-store journey. Its support-conftest dependency supplies shared pytest
# isolation; consumers of that support do not depend on this leaf or run its subprocesses.
def test_a_documents_images_survive_its_copy_into_a_second_source(tmp_path: Path) -> None:
    """Each image is listed on both copies with one sha256 and the original bytes on disk.

    The document is created with four `--asset` screenshots and one SVG diagram its content
    references, copied into the second source, and read back from each with `document show
    --json`: both list the five assets in the order the content references them, each with
    the sha256 of the bytes made here, the content type its kind is served as, and a `path`
    holding exactly those bytes, and the copy's content is the content written.
    """
    images = tmp_path / "screenshots"
    images.mkdir()
    generated = {
        name: _png(images / name, seed)
        for seed, name in enumerate(("before.png", "after.png", "variant.png", "compact.png"))
    }
    generated["settings-flow.svg"] = _diagram(
        'flowchart LR\n  open["Open the settings"] --> save["Save the variant"]\n',
        images / "settings-flow.svg",
    )
    assert len({hashlib.sha256(image).hexdigest() for image in generated.values()}) == 5
    content = (
        "# Spike report\n\n"
        "![The settings page before](./before.png)\n\n"
        "![The settings page after](./after.png)\n\n"
        "![New variant](./variant.png)\n\n![Compact variant](./compact.png)\n\n"
        "![How a variant is saved](./settings-flow.svg)\n\n"
        f"Tracked as [the settings ticket]({TICKET}).\n"
    )
    body = tmp_path / "report.md"
    body.write_text(content, encoding="utf-8")
    with github_board.answering_private_inventory() as inventory_reads:
        environment = _environment(tmp_path / "sources")
        _draft_the_document(environment, body, images, generated)
        copied = _store(environment, "document", "copy", f"{DRAFTED}:{DOCUMENT}", "--to", COPIED)
    assert inventory_reads, "the copy wrote without checking the private addresses"
    (outcome,) = copied["items"]
    assert outcome["destination"] == f"{COPIED}:{DOCUMENT}", copied

    paths: set[Path] = set()
    for qualified in (f"{DRAFTED}:{DOCUMENT}", outcome["destination"]):
        shown = _shown(environment, qualified)
        assert shown.content == content, (qualified, shown.content)
        assert [asset.name for asset in shown.assets] == list(generated), (qualified, shown)
        for asset in shown.assets:
            image = generated[asset.name]
            assert asset.sha256 == hashlib.sha256(image).hexdigest(), (qualified, asset)
            assert asset.content_type == CONTENT_TYPES[Path(asset.name).suffix], (qualified, asset)
            assert asset.path.read_bytes() == image, (qualified, asset)
            paths.add(asset.path)
    assert len(paths) == 10, f"each source holds its own copy of each image: {paths}"


def _created(environment: Mapping[str, str], title: str, unit: str, *after: str) -> str:
    """Create a task of the drafted plan in ``unit``, after ``after``, and answer its id."""
    created = _store(
        environment,
        *("task", "create", DRAFTED, "--project", f"{DRAFTED}:{PROJECT}", "--title", title),
        *("--body-file", "/dev/null", "--metadata", f"orchestrator.unit={json.dumps(unit)}"),
        *(arg for task in after for arg in ("--depends-on", task)),
    )
    (item,) = created["items"]
    return str(item["id"])


def test_a_design_documents_dependency_graph_is_an_svg_asset_kept_through_its_copy(
    tmp_path: Path,
) -> None:
    """The Planned tasks graph a design writer draws is stored and copied as the same SVG.

    A plan of two tasks in two units, one depending on the other, is read through the store's
    own `project graph`, as the planning flow's design step reads it; its Mermaid is drawn by
    the real `just render-diagram`, and the design document is rendered from this host's real
    `design-doc` template with that graph and `dag_image` naming the SVG, given as `--asset`.
    The document opens Planned tasks with the graph's reference, and both it and its copy into
    the second source hold the SVG byte for byte as `image/svg+xml`.
    """
    environment = _environment(tmp_path / "sources")
    _store(environment, "project", "create", DRAFTED, "--id", PROJECT, "--title", "SVG plan")
    first = _created(environment, "Render the diagram as an SVG", "Renderer")
    second = _created(environment, "Store the diagram as an asset", "Store", first)
    graph = [str(ONETASKGRAPH_BIN), "project", "graph", f"{DRAFTED}:{PROJECT}"]
    graph += ["--group-by", "orchestrator.unit"]
    read = subprocess.run(
        graph, cwd=REPO_ROOT, env=environment, text=True, capture_output=True, check=True
    )
    images = tmp_path / "images"
    images.mkdir()
    drawn = _diagram(read.stdout, images / "plan-dag.svg")

    def unit(name: str) -> dict[str, object]:
        return {
            "name": name,
            "repository": "ai-orchestrator",
            "part": "",
            "summary": f"The {name.lower()} of the plan's diagrams.",
            "reversible": [],
            "decisions": [],
        }

    answers = tmp_path / "answers.json"
    answers.write_text(
        json.dumps(
            {
                "what": "Design documents show their diagrams as SVG.",
                "why": "A diagram stays sharp at any zoom.",
                "goals": ["A reader can zoom a plan's diagram without it blurring."],
                "architecture": "A renderer draws the graph, and the store keeps it.",
                "units": [unit("Renderer"), unit("Store")],
                "acceptance_criteria": ["The copy keeps the graph's bytes."],
                "graph": _store(environment, *graph[1:], "--format", "json"),
                "delivers": {first: "the graph as an SVG", second: "the SVG as an asset"},
                "dag_image": "plan-dag.svg",
            }
        ),
        encoding="utf-8",
    )
    resolved = subprocess.run(
        [str(ENGINE_BIN), "template", "resolve", "design-doc", "--json"]
        + ["--template-root", str(REPO_ROOT / "templates")],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=True,
    )
    design = f"{PROJECT}-design"
    with github_board.answering_private_inventory():
        _store(
            environment,
            *("document", "create", DRAFTED, "--project", PROJECT, "--id", design),
            *("--title", "Design: SVG plan", "--template-loader", "-"),
            *("--answers", str(answers), "--no-interactive"),
            *("--asset", str(images / "plan-dag.svg")),
            stdin=resolved.stdout,
        )
        copied = _store(environment, "document", "copy", f"{DRAFTED}:{design}", "--to", COPIED)
    (outcome,) = copied["items"]

    reference = "## Planned tasks\n\n![Dependency graph of the plan's tasks](./plan-dag.svg)\n"
    for qualified in (f"{DRAFTED}:{design}", outcome["destination"]):
        shown = _shown(environment, qualified)
        assert reference in shown.content, (qualified, shown.content)
        (asset,) = shown.assets
        assert (asset.name, asset.content_type) == ("plan-dag.svg", "image/svg+xml"), asset
        assert asset.sha256 == hashlib.sha256(drawn).hexdigest(), (qualified, asset)
        assert asset.path.read_bytes() == drawn, (qualified, asset)


def test_a_public_copy_whose_private_addresses_cannot_be_read_writes_nothing(
    tmp_path: Path,
) -> None:
    """With no credential for the private source the copy is refused and its destination empty."""
    images = tmp_path / "screenshots"
    images.mkdir()
    generated = {"before.png": _png(images / "before.png", 0)}
    body = tmp_path / "report.md"
    body.write_text("# Spike report\n\n![The page](./before.png)\n", encoding="utf-8")
    sources = tmp_path / "sources"
    with github_board.answering_private_inventory() as inventory_reads:
        environment = _environment(sources)
        _draft_the_document(environment, body, images, generated)
        del environment[github_board.PRIVATE_INVENTORY_TOKEN]
        refused = _ran(environment, "document", "copy", f"{DRAFTED}:{DOCUMENT}", "--to", COPIED)
    told = refused.stdout + refused.stderr
    assert refused.returncode != 0, told
    assert "source human-private" in told and github_board.PRIVATE_INVENTORY_TOKEN in told, told
    assert not inventory_reads, "nothing could authenticate, yet the inventory board was read"
    written = [path for path in (sources / COPIED).rglob("*") if path.is_file()]
    assert not written, f"the refused copy wrote {written}: {told}"


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]
