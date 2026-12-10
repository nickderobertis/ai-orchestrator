"""The skilltest release `config/skilltest.version` pins is the one this checkout runs.

`skilltest-sdk` installs no console script: its CLI is the binary bundled inside the
package, which `scripts/skilltest-sealed.sh` runs, so `tests/published_tools.py` lists the
pin among those gated separately and this module is that gate. It runs the installed
binary, which is why it lives in this project rather than the offline unit one.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import re
import subprocess
import tomllib

import pytest

from orchestrator.root import REPO_ROOT

#: What a PyPI-resolved lockfile entry names as its source: a git ref or path is not a pin.
PYPI_REGISTRY = "https://pypi.org/simple"


def test_the_bundled_skilltest_cli_is_the_pinned_release() -> None:
    """`skilltest-sdk` and the CLI it bundles are both the release `config/skilltest.version` names.

    `scripts/skilltest-sealed.sh` runs the binary inside the package rather than a console
    script, so the pin means something only if that binary reports it.
    """
    adopted = (REPO_ROOT / "config" / "skilltest.version").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", adopted), adopted
    try:
        installed = importlib.metadata.version("skilltest-sdk")
    except importlib.metadata.PackageNotFoundError:
        pytest.fail("skilltest-sdk is not installed here — run 'just bootstrap'")
    assert installed == adopted, f"skilltest-sdk {installed} installed, {adopted} pinned"
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert f"skilltest-sdk=={adopted}" in pyproject["project"]["dependencies"]
    lock = tomllib.loads((REPO_ROOT / "uv.lock").read_text(encoding="utf-8"))
    (locked,) = [package for package in lock["package"] if package["name"] == "skilltest-sdk"]
    assert (locked["version"], locked["source"]) == (adopted, {"registry": PYPI_REGISTRY})

    package = importlib.util.find_spec("skilltest_sdk")
    assert package is not None and package.origin is not None
    binary = REPO_ROOT.joinpath(package.origin).parent / "_bin" / "skilltest"
    if not binary.is_file():
        pytest.fail(f"skilltest-sdk bundles no CLI at {binary} — run 'just bootstrap'")
    reported = subprocess.run([binary, "--version"], text=True, capture_output=True, check=False)
    assert reported.returncode == 0, reported.stderr
    assert reported.stdout.strip() == f"skilltest {adopted}"
