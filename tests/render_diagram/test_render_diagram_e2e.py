"""`just render-diagram` draws a Mermaid source to an SVG carrying its font, or writes nothing.

A design document's Architecture shows a diagram as an image asset, because a Linear board
does not render Mermaid code, and an SVG so it stays sharp at any zoom. The image has to be
the same bytes on every provisioned host, so that a budget over its label size can be cached
on the files that decide it: the source, the committed `config/mermaid/` files, `bun.lock`
(mermaid-cli, Playwright and so the Chromium revision, and the font), `uv.lock` (the fontTools
that subsets the font into the SVG) and the script.

Everything here is real: the recipe, `scripts/render-diagram.sh`, the locked mermaid-cli, the
locked `pyftsubset` and the Chromium the locked Playwright names, which also shows a render
through an `<img>` the way a board does. Several journeys run the same script out of a scratch
copy of the files it reads, whose `node_modules` links every locked package back to this
checkout's install except the one being varied, so the copy is what differs and nothing in
this checkout is changed.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from typing import NamedTuple

import pytest
from fontTools import subset
from fontTools.ttLib import TTFont
from waits import timeout as e2e_timeout

from orchestrator import gate_impact
from orchestrator.root import REPO_ROOT

pytestmark = pytest.mark.xdist_group("render-diagram")


def _declared(name: str) -> int:
    """A width `scripts/render-diagram.sh` declares, which the SVGs it writes are held to."""
    script = (REPO_ROOT / "scripts" / "render-diagram.sh").read_text(encoding="utf-8")
    found = re.search(rf"^{name}=(\d+)$", script, re.MULTILINE)
    assert found is not None, f"scripts/render-diagram.sh declares no {name}"
    return int(found.group(1))


PAGE_WIDTH = _declared("PAGE_WIDTH")

#: The body margin mermaid-cli's page keeps on each side, which a full-width graph loses.
BODY_MARGIN = _declared("BODY_MARGIN")

#: The widest an SVG is stated: the page less its two margins, a board column's picture.
SHOWN_WIDTH = PAGE_WIDTH - 2 * BODY_MARGIN

#: A source wider than the page, with a unit box, so wrapping, spacing and the title
#: margin the committed configuration sets all take part in the render.
SOURCE = """flowchart LR
  subgraph unit["Design document flow"]
    write["Write the design document from the plan"] --> render["Render the architecture diagram"]
  end
  render --> approve["Approve the document with every image it shows"]
  approve --> launch["Launch the plan once its document is approved"]
  launch --> settle["Settle every node and report where each change landed"]
"""

#: A source narrower than the page, whose labels hold characters past ASCII and an escaped one.
NARROW = 'flowchart LR\n  a["Déjà vu & co"] --> b["Naïve 3 < 4"]\n'

SVG_NAMESPACE = "{http://www.w3.org/2000/svg}"

#: Where the embedded font sits in the SVG's own style.
FONT_FACE = re.compile(
    r'<style>@font-face\{font-family:"Noto Sans";src:url\(data:font/ttf;base64,'
    r'([A-Za-z0-9+/=]+)\) format\("truetype"\);\}</style>'
)

#: The locked font package, and the one of its files a regular-weight label is drawn in.
FONT_PACKAGE = Path("@expo-google-fonts") / "noto-sans"
REGULAR = Path("400Regular") / "NotoSans_400Regular.ttf"

#: A different typeface's file the locked install already holds, to swap in for it.
OTHER_FONT = (
    REPO_ROOT
    / "node_modules"
    / "@mermaid-js"
    / "mermaid-cli"
    / "dist"
    / "assets"
    / "KaTeX_Main-Regular-ypZvNtVU.ttf"
)

#: Shows one SVG through an `<img>` in the Chromium the locked Playwright names, and writes
#: what it paints once two screenshots a quarter-second apart agree, so a font still loading
#: is never mistaken for what the image settles on.
SHOW = """
const { chromium } = require("playwright");
const fs = require("fs");
(async () => {
  const [svg, out] = process.argv.slice(1);
  const browser = await chromium.launch({ executablePath: chromium.executablePath() });
  try {
    const page = await browser.newPage();
    const data = fs.readFileSync(svg).toString("base64");
    await page.setContent(
      `<body style="margin:0"><img id="d" src="data:image/svg+xml;base64,${data}"></body>`
    );
    await page.evaluate(() => document.getElementById("d").decode());
    let last = null;
    for (let tries = 0; tries < 40; tries++) {
      await page.waitForTimeout(250);
      const shot = await page.locator("#d").screenshot();
      if (last && shot.equals(last)) {
        fs.writeFileSync(out, shot);
        return;
      }
      last = shot;
    }
    throw new Error("the image never painted the same twice");
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
"""


def _render(
    source: Path,
    output: Path,
    *,
    environment: dict[str, str] | None = None,
    root: Path = REPO_ROOT,
) -> subprocess.CompletedProcess[str]:
    """Render ``source`` to ``output`` through the recipe ``root``'s justfile declares."""
    return subprocess.run(
        ["just", "render-diagram", str(source), str(output)],
        cwd=root,
        env=environment if environment is not None else dict(os.environ),
        text=True,
        capture_output=True,
        timeout=e2e_timeout(120),
        check=False,
    )


def _root(svg: bytes) -> ElementTree.Element:
    """The root of ``svg``, which has to be well-formed XML and an SVG."""
    root = ElementTree.fromstring(svg)
    assert root.tag == f"{SVG_NAMESPACE}svg", root.tag
    return root


def _label_text(svg: bytes) -> str:
    """Every character the SVG's text holds, its styles aside: what its labels draw."""
    root = _root(svg)
    for style in root.iter(f"{SVG_NAMESPACE}style"):
        style.text = ""
    return "".join(root.itertext())


def _embedded_font(svg: bytes) -> bytes:
    found = FONT_FACE.search(svg.decode("utf-8"))
    assert found is not None, "the SVG carries no data: @font-face of Noto Sans"
    return base64.b64decode(found.group(1))


def _source(tmp_path: Path, text: str = SOURCE, name: str = "diagram.mmd") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _copied_workspace(
    tmp_path: Path,
    font: Path | None = None,
    *,
    without_mermaid_cli: bool = False,
    without_playwright: bool = False,
    without_subsetter: bool = False,
    without_font: bool = False,
) -> Path:
    """A scratch copy of what the recipe reads, its packages linked back to this install.

    ``font``, when given, is the file the copy's locked Noto Sans regular is replaced by;
    every other package, and every other file of the font package, is this checkout's own.
    ``without_mermaid_cli`` leaves the copy's install without mermaid-cli's `mmdc`, as a
    workspace nobody provisioned since mermaid-cli was locked would be;
    ``without_playwright`` leaves it without the locked Playwright package;
    ``without_subsetter`` leaves it without the locked Python environment holding
    `pyftsubset`; and ``without_font`` leaves the font package without its regular file.
    """
    root = tmp_path / "workspace"
    (root / "scripts").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "justfile", root / "justfile")
    shutil.copy2(REPO_ROOT / "scripts" / "render-diagram.sh", root / "scripts")
    shutil.copytree(REPO_ROOT / "config" / "mermaid", root / "config" / "mermaid")
    if not without_subsetter:
        (root / ".venv").symlink_to(REPO_ROOT / ".venv")
    installed = REPO_ROOT / "node_modules"
    linked = root / "node_modules"
    linked.mkdir()
    for entry in installed.iterdir():
        if entry.name not in (FONT_PACKAGE.parts[0], ".bin") and not (
            without_playwright and entry.name == "playwright"
        ):
            (linked / entry.name).symlink_to(entry)
    (linked / ".bin").mkdir()
    for entry in (installed / ".bin").iterdir():
        if not (without_mermaid_cli and entry.name == "mmdc"):
            (linked / ".bin" / entry.name).symlink_to(entry.resolve())
    scope = linked / FONT_PACKAGE.parts[0]
    scope.mkdir()
    shutil.copytree(installed / FONT_PACKAGE, scope / FONT_PACKAGE.name)
    if font is not None:
        shutil.copyfile(font, scope / FONT_PACKAGE.name / REGULAR)
    if without_font:
        (scope / FONT_PACKAGE.name / REGULAR).unlink()
    return root


def _no_fonts_conf(directory: Path, fonts: Path | None = None) -> Path:
    """A fontconfig whose one font directory is ``fonts``, or that names none at all."""
    named = f"<dir>{fonts}</dir>" if fonts is not None else ""
    conf = directory / "fonts.conf"
    conf.write_text(
        '<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
        f"<fontconfig>{named}</fontconfig>\n",
        encoding="utf-8",
    )
    return conf


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    """One render of :data:`SOURCE` through this checkout's recipe."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp_path = tmp_path_factory.mktemp("render-diagram")
    output = tmp_path / "diagram.svg"
    done = _render(_source(tmp_path), output)
    assert done.returncode == 0, (done.stdout, done.stderr)
    return output.read_bytes()


@pytest.fixture(scope="module")
def narrow(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    """One render of :data:`NARROW`, narrower than the page, through this checkout's recipe."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp_path = tmp_path_factory.mktemp("render-diagram-narrow")
    output = tmp_path / "narrow.svg"
    done = _render(_source(tmp_path, NARROW, "narrow.mmd"), output)
    assert done.returncode == 0, (done.stdout, done.stderr)
    return output.read_bytes()


class Stated(NamedTuple):
    """The size an SVG's root states: natural by its `viewBox`, and shown in pixels."""

    natural: float
    tall: float
    width: int
    height: int


def _stated(svg: bytes) -> Stated:
    root = _root(svg)
    _, _, natural, tall = (float(figure) for figure in root.attrib["viewBox"].split())
    width, height = root.attrib["width"], root.attrib["height"]
    assert width.isdigit() and height.isdigit(), (width, height)
    return Stated(natural, tall, int(width), int(height))


def test_a_source_wider_than_the_page_is_stated_at_a_column_s_width(rendered: bytes) -> None:
    """The root keeps mermaid-cli's `viewBox` and is stated at the width a column shows it.

    The source is wider than the page, so its natural width passes the 864 px the page less
    its two margins leaves: the stated width is that cap, and the height keeps the proportion.
    """
    stated = _stated(rendered)
    assert stated.natural > SHOWN_WIDTH, stated
    assert stated.width == min(round(stated.natural), SHOWN_WIDTH) == SHOWN_WIDTH, stated
    assert stated.height == round(stated.tall * stated.width / stated.natural), stated
    # mermaid-cli's own responsive sizing is what the stated size replaces.
    assert 'width="100%"' not in rendered.decode("utf-8")


def test_a_source_narrower_than_the_page_is_stated_at_its_natural_size(narrow: bytes) -> None:
    stated = _stated(narrow)
    assert stated.natural < SHOWN_WIDTH, stated
    assert (stated.width, stated.height) == (round(stated.natural), round(stated.tall)), stated


@pytest.mark.parametrize("which", ["rendered", "narrow"])
def test_the_svg_embeds_a_noto_sans_subset_holding_every_glyph_its_labels_draw(
    which: str, request: pytest.FixtureRequest
) -> None:
    """A reader's device needs no font of its own: the SVG carries every glyph it draws.

    The embedded font is the locked Noto Sans cut down to the labels' characters, not the
    whole 629 KB file, under the family name the labels already use.
    """
    svg: bytes = request.getfixturevalue(which)
    embedded = TTFont(BytesIO(_embedded_font(svg)))
    held = embedded.getBestCmap()
    drawn = {character for character in _label_text(svg) if not character.isspace()} | {" "}
    assert len(drawn) > 5, drawn
    assert all(ord(character) in held for character in drawn), drawn - {
        chr(point) for point in held
    }
    assert embedded["name"].getDebugName(1) == "Noto Sans"
    # A subset: past what the labels draw, it holds nothing a reader needs.
    assert len(held) <= len(drawn) + 2, sorted(chr(point) for point in held)
    assert 'font-family:"Noto Sans"' in svg.decode("utf-8")


def test_the_narrow_labels_escaped_and_accented_characters_are_held(narrow: bytes) -> None:
    held = TTFont(BytesIO(_embedded_font(narrow))).getBestCmap()
    assert all(ord(character) in held for character in "éàï&<"), sorted(map(chr, held))


@pytest.fixture
def short_tmp() -> Iterator[Path]:
    """A temporary directory short enough for Chromium to bind its singleton socket under."""
    held = Path(tempfile.mkdtemp(prefix="r", dir=os.environ.get("TMPDIR") or "/tmp"))
    try:
        yield held
    finally:
        shutil.rmtree(held, ignore_errors=True)


def _shown(svg: Path, fonts: Path, short_tmp: Path, name: str) -> bytes:
    """What the locked Chromium paints showing ``svg`` through an `<img>` under ``fonts``."""
    out = short_tmp / f"{name}.png"
    done = subprocess.run(
        ["node", "-e", SHOW, str(svg), str(out)],
        cwd=REPO_ROOT,
        env=dict(os.environ) | {"TMPDIR": str(short_tmp), "FONTCONFIG_FILE": str(fonts)},
        text=True,
        capture_output=True,
        timeout=e2e_timeout(120),
        check=False,
    )
    assert done.returncode == 0, (done.stdout, done.stderr)
    return out.read_bytes()


def test_shown_through_an_img_on_a_device_with_no_usable_font_it_paints_as_in_noto_sans(
    rendered: bytes, short_tmp: Path, tmp_path: Path
) -> None:
    """Displayed as a board displays it, the SVG draws its labels in the font it carries.

    The device here offers one font, and that font draws no character at all: a `.notdef`-only
    cut of Noto Sans renamed to another family. (A fontconfig offering no font whatever is no
    device Chromium paints text on: the locked Chromium then loads no web font at all, so it is
    not a reader's device this can speak for.) Under it, the SVG paints exactly what it paints
    under the locked Noto Sans; with its embedded font removed it paints other pixels, so the
    embedded font is what the labels are drawn in.
    """
    svg = tmp_path / "diagram.svg"
    svg.write_bytes(rendered)
    stripped = tmp_path / "stripped.svg"
    stripped.write_bytes(FONT_FACE.sub("", rendered.decode("utf-8"), count=1).encode("utf-8"))
    assert stripped.read_bytes() != rendered

    glyphless = tmp_path / "glyphless"
    glyphless.mkdir()
    font = TTFont(REPO_ROOT / "node_modules" / FONT_PACKAGE / REGULAR)
    cutter = subset.Subsetter(subset.Options())
    cutter.populate(unicodes=[])
    cutter.subset(font)
    for record in font["name"].names:
        if record.nameID in (1, 4, 6, 16):
            record.string = "Glyphless"
    font.save(glyphless / "glyphless.ttf")
    assert not font.getBestCmap()
    no_usable_font = _no_fonts_conf(tmp_path, glyphless)

    locked = REPO_ROOT / "config" / "mermaid" / "fonts.conf"
    in_noto = _shown(svg, locked, short_tmp, "in-noto")
    carried = _shown(svg, no_usable_font, short_tmp, "carried")
    unfonted = _shown(stripped, no_usable_font, short_tmp, "unfonted")

    assert carried == in_noto
    assert unfonted != in_noto


def test_a_render_inside_the_gate_s_root_beneath_the_longest_bounded_home_succeeds(
    rendered: bytes, tmp_path: Path
) -> None:
    """Chromium binds its singleton socket under the gate's `TMPDIR`, and the gate root is
    short enough for it under a `HOME` of `gate_impact.SOCKET_HOME_BOUND` bytes.

    The render runs inside the real recorder, which makes its root under the host's cache,
    named `XDG_CACHE_HOME` and exactly as long as such a `HOME` plus `/.cache`. This
    suite's own temporary directory is deeper than that, so the name is a link under the
    literal `/tmp` to a directory under `tmp_path`, where the suite holds every cache home a
    recipe is handed: a socket address is measured as the string it is bound at. A root
    that leaves Chromium too little room fails the render with `Socket path too long`, so
    the bound is held by Chromium's own socket rather than by a restatement of its layout.
    The recorder's own record holds the render to leaving nothing in the gate's root.
    """
    base = Path(tempfile.mkdtemp(prefix="aio-sock-", dir="/tmp"))
    try:
        cache = base / ("c" * (gate_impact.SOCKET_HOME_BOUND + len("/.cache") - len(f"{base}/")))
        assert len(str(cache).encode()) == gate_impact.SOCKET_HOME_BOUND + len("/.cache")
        (tmp_path / "cache").mkdir()
        cache.symlink_to(tmp_path / "cache")
        environment = dict(os.environ)
        # Playwright finds its browser under the cache this test moves.
        environment.setdefault(
            "PLAYWRIGHT_BROWSERS_PATH",
            str(Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ms-playwright"),
        )
        environment["XDG_CACHE_HOME"] = str(cache)
        # Inside an outer recorder, this one would make its root in that one's TMPDIR.
        environment.pop(gate_impact.SCRATCH_VARIABLE, None)
        output = tmp_path / "in-gate.svg"
        summary = tmp_path / "in-gate.json"
        done = subprocess.run(
            [
                sys.executable,
                "-m",
                "orchestrator.gate_impact",
                "run",
                "--summary",
                str(summary),
                "--",
                "just",
                "render-diagram",
                str(_source(tmp_path)),
                str(output),
            ],
            cwd=REPO_ROOT,
            env=environment,
            text=True,
            capture_output=True,
            timeout=e2e_timeout(180),
            check=False,
        )
        assert done.returncode == 0, (done.stdout, done.stderr)
        assert output.read_bytes() == rendered
        # Chromium's own temporary directories go with the render's, so the gate keeps none.
        record = json.loads(summary.read_text())
        assert (record["leftover_entries"], record["leftover_top"]) == (0, []), record
        assert not any((tmp_path / "cache" / gate_impact.ROOT_PARENT_NAME).iterdir())
    finally:
        shutil.rmtree(base)


def test_two_renders_of_one_source_are_the_same_bytes(rendered: bytes, tmp_path: Path) -> None:
    """Nothing but the workspace's files decides a render, so a second one is identical."""
    output = tmp_path / "again.svg"
    done = _render(_source(tmp_path), output)
    assert done.returncode == 0, (done.stdout, done.stderr)
    assert output.read_bytes() == rendered


def test_a_callers_fontconfig_hiding_every_host_font_changes_no_byte(
    rendered: bytes, tmp_path: Path
) -> None:
    """A caller whose fontconfig names no font at all gets the very same render.

    The script hands Chromium its own fontconfig, naming the locked font alone, so what a
    caller's environment offers — every host font, or none — never reaches a label.
    """
    environment = dict(os.environ)
    environment["FONTCONFIG_FILE"] = str(_no_fonts_conf(tmp_path))
    environment.pop("FONTCONFIG_PATH", None)
    output = tmp_path / "hidden.svg"
    done = _render(_source(tmp_path), output, environment=environment)
    assert done.returncode == 0, (done.stdout, done.stderr)
    assert output.read_bytes() == rendered


def test_swapping_the_locked_fonts_file_changes_the_render(rendered: bytes, tmp_path: Path) -> None:
    """The labels are drawn in the locked font's file: another typeface there is another image.

    The same copy with the locked file left in place renders the very same bytes, so what
    the swapped render differs by is the font file alone and not the copy.
    """
    kept = _copied_workspace(tmp_path / "kept")
    output = tmp_path / "kept.svg"
    done = _render(_source(tmp_path), output, root=kept)
    assert done.returncode == 0, (done.stdout, done.stderr)
    assert output.read_bytes() == rendered

    swapped = _copied_workspace(tmp_path / "swapped", font=OTHER_FONT)
    output = tmp_path / "swapped.svg"
    done = _render(_source(tmp_path), output, root=swapped)
    assert done.returncode == 0, (done.stdout, done.stderr)
    _root(output.read_bytes())
    assert output.read_bytes() != rendered
    assert _embedded_font(output.read_bytes()) != _embedded_font(rendered)


def test_an_absent_browser_is_named_with_its_provisioning_command(tmp_path: Path) -> None:
    """With no Chromium where the locked Playwright looks, nothing is drawn and the fix is named."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    browsers = tmp_path / "no-browsers"
    browsers.mkdir()
    environment = dict(os.environ)
    environment["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers)
    output = tmp_path / "diagram.svg"
    done = _render(_source(tmp_path), output, environment=environment)
    assert done.returncode == 3, (done.stdout, done.stderr)
    assert f"no Chromium at {browsers}/" in done.stderr, done.stderr
    assert "provision it with 'just bootstrap'" in done.stderr, done.stderr
    assert "the locked Playwright's 'install chromium'" in done.stderr, done.stderr
    assert not output.exists()


def test_a_source_mermaid_refuses_writes_nothing_and_shows_its_diagnostic(tmp_path: Path) -> None:
    """A source mermaid cannot parse ends in mermaid's own words, with no SVG left behind."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    source = _source(tmp_path, "flowchart LR\n  A[one] -->\n  }}}\n", "broken.mmd")
    output = tmp_path / "broken.svg"
    done = _render(source, output)
    assert done.returncode == 1, (done.stdout, done.stderr)
    assert "Lexical error on line 3" in done.stderr, done.stderr
    assert f"could not render '{source}'" in done.stderr, done.stderr
    assert "where its diagnostic above points into the source, correct the source" in done.stderr
    assert not output.exists()


@pytest.mark.parametrize("name", ["diagram.png", "diagram.svg.png", "diagram.txt", "diagram"])
def test_an_output_that_is_not_an_svg_is_refused_and_an_existing_one_kept(
    tmp_path: Path, name: str
) -> None:
    """A design document references its diagrams as SVG images, so no other path is written."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    output = tmp_path / name
    done = _render(_source(tmp_path), output)
    assert done.returncode == 2, (done.stdout, done.stderr)
    assert f"'{output}' does not end in .svg" in done.stderr, done.stderr
    assert not output.exists()
    output.write_bytes(b"an image a document already shows")
    done = _render(_source(tmp_path), output)
    assert done.returncode == 2, (done.stdout, done.stderr)
    assert output.read_bytes() == b"an image a document already shows"
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(["diagram.mmd", name])


@pytest.mark.parametrize("arguments", [[], ["only.mmd"], ["a.mmd", "a.svg", "extra"]])
def test_a_wrong_number_of_arguments_is_refused_naming_the_usage(
    arguments: list[str], tmp_path: Path
) -> None:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    done = subprocess.run(
        ["just", "render-diagram", *arguments],
        cwd=tmp_path,
        env=dict(os.environ) | {"JUST_JUSTFILE": str(REPO_ROOT / "justfile")},
        text=True,
        capture_output=True,
        timeout=e2e_timeout(60),
        check=False,
    )
    assert done.returncode == 2, (done.stdout, done.stderr)
    assert f"got {len(arguments)} argument(s)" in done.stderr, done.stderr
    assert "just render-diagram <source.mmd> <output.svg>" in done.stderr, done.stderr
    assert list(tmp_path.iterdir()) == []


def test_a_source_that_is_not_a_readable_file_is_refused(tmp_path: Path) -> None:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    output = tmp_path / "diagram.svg"
    done = _render(tmp_path / "absent.mmd", output)
    assert done.returncode == 2, (done.stdout, done.stderr)
    assert "is not a readable file; name an existing .mmd file" in done.stderr, done.stderr
    assert not output.exists()


def test_an_absent_mermaid_cli_is_named_with_its_provisioning_command(tmp_path: Path) -> None:
    """A workspace never provisioned since mermaid-cli was locked is told to bootstrap."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    unprovisioned = _copied_workspace(tmp_path, without_mermaid_cli=True)
    output = tmp_path / "diagram.svg"
    done = _render(_source(tmp_path), output, root=unprovisioned)
    assert done.returncode == 3, (done.stdout, done.stderr)
    assert f"not installed at {unprovisioned}/node_modules/.bin/mmdc" in done.stderr, done.stderr
    assert "'just bootstrap'" in done.stderr, done.stderr
    assert not output.exists()


@pytest.mark.parametrize(
    ("missing", "named"),
    [
        ("subsetter", "the locked fontTools subsetter is not installed at {root}/.venv/bin/"),
        ("font", "the locked Noto Sans is not installed at {root}/node_modules/@expo-google"),
    ],
)
def test_an_absent_subsetter_or_font_is_named_with_its_provisioning_command(
    tmp_path: Path, missing: str, named: str
) -> None:
    """A workspace whose install lacks what the SVG's font is cut from is told to bootstrap."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    unprovisioned = _copied_workspace(
        tmp_path, without_subsetter=missing == "subsetter", without_font=missing == "font"
    )
    output = tmp_path / "diagram.svg"
    output.write_bytes(b"the diagram a document already shows")
    done = _render(_source(tmp_path), output, root=unprovisioned)
    assert done.returncode == 3, (done.stdout, done.stderr)
    assert named.format(root=unprovisioned) in done.stderr, done.stderr
    assert "'just bootstrap'" in done.stderr, done.stderr
    assert output.read_bytes() == b"the diagram a document already shows"


def test_a_font_the_subsetter_cannot_read_writes_nothing_and_names_the_repair(
    tmp_path: Path,
) -> None:
    """A locked font file that is no font is refused after the render, leaving the output be."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    not_a_font = tmp_path / "not-a-font.ttf"
    not_a_font.write_bytes(b"not a font")
    damaged = _copied_workspace(tmp_path, font=not_a_font)
    output = tmp_path / "diagram.svg"
    output.write_bytes(b"the diagram a document already shows")
    done = _render(_source(tmp_path), output, root=damaged)
    assert done.returncode == 1, (done.stdout, done.stderr)
    assert "could not be sized or given its font" in done.stderr, done.stderr
    assert "re-provision with 'just bootstrap'" in done.stderr, done.stderr
    assert output.read_bytes() == b"the diagram a document already shows"
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "diagram.mmd",
        "diagram.svg",
        "not-a-font.ttf",
        "workspace",
    ]


def test_a_failed_render_leaves_an_existing_output_and_a_good_one_replaces_it(
    rendered: bytes, tmp_path: Path
) -> None:
    """The output is only ever replaced whole, by a render that succeeded."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    output = tmp_path / "diagram.svg"
    output.write_bytes(b"the diagram a document already shows")
    broken = _source(tmp_path, "flowchart LR\n  A[one] -->\n  }}}\n", "broken.mmd")
    failed = _render(broken, output)
    assert failed.returncode == 1, (failed.stdout, failed.stderr)
    assert output.read_bytes() == b"the diagram a document already shows"
    replaced = _render(_source(tmp_path), output)
    assert replaced.returncode == 0, (replaced.stdout, replaced.stderr)
    assert output.read_bytes() == rendered
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "broken.mmd",
        "diagram.mmd",
        "diagram.svg",
    ]


def test_an_output_in_a_directory_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    output = tmp_path / "absent" / "diagram.svg"
    done = _render(_source(tmp_path), output)
    assert done.returncode == 2, (done.stdout, done.stderr)
    assert "is not a writable directory" in done.stderr, done.stderr
    assert not output.parent.exists()


def test_a_playwright_that_cannot_name_its_browser_is_told_to_bootstrap(tmp_path: Path) -> None:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    unprovisioned = _copied_workspace(tmp_path, without_playwright=True)
    output = tmp_path / "diagram.svg"
    done = _render(_source(tmp_path), output, root=unprovisioned)
    assert done.returncode == 3, (done.stdout, done.stderr)
    assert "could not name its Chromium" in done.stderr, done.stderr
    assert "'just bootstrap'" in done.stderr, done.stderr
    assert not output.exists()


def test_an_output_that_is_a_directory_is_refused(tmp_path: Path) -> None:
    """A directory named like an SVG would otherwise receive the render inside it."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    output = tmp_path / "diagram.svg"
    output.mkdir()
    done = _render(_source(tmp_path), output)
    assert done.returncode == 2, (done.stdout, done.stderr)
    assert f"'{output}' is a directory" in done.stderr, done.stderr
    assert list(output.iterdir()) == []


def test_a_source_this_user_cannot_read_is_refused(tmp_path: Path) -> None:
    """An existing source without read permission is refused as unreadable, not rendered."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    source = _source(tmp_path)
    source.chmod(0)
    if os.access(source, os.R_OK):
        pytest.skip("this user reads a file whatever its mode")
    output = tmp_path / "diagram.svg"
    try:
        done = _render(source, output)
    finally:
        source.chmod(0o644)
    assert done.returncode == 2, (done.stdout, done.stderr)
    assert f"'{source}' is not a readable file" in done.stderr, done.stderr
    assert not output.exists()


def test_an_output_in_a_directory_this_user_cannot_write_is_refused(tmp_path: Path) -> None:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    closed = tmp_path / "closed"
    closed.mkdir()
    closed.chmod(0o555)
    if os.access(closed, os.W_OK):
        pytest.skip("this user writes a directory whatever its mode")
    output = closed / "diagram.svg"
    try:
        done = _render(_source(tmp_path), output)
    finally:
        closed.chmod(0o755)
    assert done.returncode == 2, (done.stdout, done.stderr)
    assert f"'{closed}' is not a writable directory" in done.stderr, done.stderr
    assert list(closed.iterdir()) == []
