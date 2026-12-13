"""The oneanonymizer plugin directory stays out of the tree's machinery, and has one default.

`scripts/phi-sealed-env.sh` names `.oneanonymizer-plugins` in the canonical checkout as the
host's one plugin directory, about 1.6 GB that `just bootstrap` installs. So it must be no
repository content: gitignored by this repository's own `.gitignore`, and an input of no
Nx project's targets, so installing or updating a plugin invalidates no cache. The
affected selection `just check` runs (`nx affected --base`) takes its changed files from
git, which never lists an ignored one, and Nx hashes no ignored file; it is modelled here
as that filter followed by each target's key, resolved through `tests/nx_inputs.py`.

The directory moved there from `/var/lib/oneanonymizer` (and, on macOS,
`/Library/Application Support/oneanonymizer`), which only sudo can create; no tracked file
names either as the default any more, but for the PHI docs saying it moved.
"""

from __future__ import annotations

import subprocess

import pytest
from nx_inputs import covers, project_declarations, target_input_globs

from orchestrator.root import REPO_ROOT

#: Every file this scan reads is one git tracks, prose among them.
pytestmark = pytest.mark.reads_docs

DIRECTORY = ".oneanonymizer-plugins"
#: A file the plugin install writes deep inside the directory.
INSIDE = f"{DIRECTORY}/stanford/1.0.0/lib/python3.12/site-packages/stanza/__init__.py"
#: A tracked file beside it that does select projects, so the model can select at all.
CONTROL = "scripts/phi-plugins.sh"
#: The defaults the directory moved from.
OLD_DEFAULTS = ("/var/lib/oneanonymizer", "/Library/Application Support/oneanonymizer")
#: The one file allowed to name them: the PHI docs, saying the directory moved.
MOVED_FROM = "docs/phi-domain.md"


def _ignore_source(relative: str) -> str | None:
    """The ignore file and line git matches ``relative`` with, or `None` where it is not
    ignored. A global excludes file is left out, and a `.gitignore` entry takes precedence
    over a host's `.git/info/exclude`, so the source named is this checkout's own where it
    carries one."""
    ran = subprocess.run(
        ["git", "-c", "core.excludesFile=/dev/null", "check-ignore", "-v", relative],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode in (0, 1), ran.stderr
    return ran.stdout.split("\t")[0] if ran.returncode == 0 else None


def _affected(relative: str) -> list[tuple[str, str]]:
    """Every project target a change to ``relative`` selects, as `nx affected` selects it:
    nothing for a path git ignores, else each target whose key covers it."""
    if _ignore_source(relative) is not None:
        return []
    return [
        (root, target)
        for root, declared in sorted(project_declarations().items())
        for target in declared.get("targets", {})
        if covers(target_input_globs(root, target), relative)
    ]


@pytest.mark.parametrize("relative", [f"{DIRECTORY}/", INSIDE])
def test_the_plugin_directory_is_ignored_by_this_repositorys_gitignore(relative: str) -> None:
    source = _ignore_source(relative)
    assert source is not None and source.startswith(".gitignore:"), (relative, source)


def test_a_change_under_the_plugin_directory_selects_no_project() -> None:
    assert _affected(INSIDE) == []
    assert _affected(CONTROL), "the model selects nothing at all, so it proves nothing"


def test_no_project_lives_under_or_names_the_plugin_directory() -> None:
    for root, declared in project_declarations().items():
        assert not root.startswith(DIRECTORY), root
        for target in declared.get("targets", {}):
            named = [glob for glob in target_input_globs(root, target) if DIRECTORY in glob]
            assert named == [], (root, target, named)


def test_no_file_names_the_old_plugin_directory_as_its_default() -> None:
    found = subprocess.run(
        ["git", "grep", "-n", "-F", *(arg for old in OLD_DEFAULTS for arg in ("-e", old))],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert found.returncode in (0, 1), found.stderr
    this = str(__file__).removeprefix(f"{REPO_ROOT}/")
    lines = [line for line in found.stdout.splitlines() if not line.startswith(f"{this}:")]
    stray = [line for line in lines if not line.startswith(f"{MOVED_FROM}:")]
    assert stray == [], stray
    assert all("moved" in line for line in lines), lines
