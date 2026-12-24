"""`uv.lock` installs on every platform `tool.uv.required-environments` names.

`uv lock` refuses a release missing a required platform's wheel, but `uv lock --check`
accepts a lock that has already lost one, and a host's own sync reads only its own platform's
wheels. So the real uv plans the tracked lock's install for each platform here, and a lock
that would leave another host's worktrees unprovisioned fails on whichever host lands it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from orchestrator.root import REPO_ROOT

#: Each required environment, with the uv platform that stands for it. The Linux ones name
#: glibc 2.39 because uv's generic Linux targets mean 2.28, which `oneanonymizer-cli`'s
#: wheels do not support.
UV_PLATFORMS = {
    "sys_platform == 'linux' and platform_machine == 'x86_64'": "x86_64-manylinux_2_39",
    "sys_platform == 'linux' and platform_machine == 'aarch64'": "aarch64-manylinux_2_39",
    "sys_platform == 'darwin' and platform_machine == 'arm64'": "aarch64-apple-darwin",
}


def test_required_environments_are_the_platforms_planned_here() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    required = pyproject["tool"]["uv"]["required-environments"]
    assert set(required) == set(UV_PLATFORMS), (
        "pyproject.toml's `required-environments` and UV_PLATFORMS name different platforms: "
        "restore one the list lost, and give one it gained its uv platform here"
    )


@pytest.mark.parametrize("platform", UV_PLATFORMS.values())
def test_the_lock_installs_on(platform: str, tmp_path: Path) -> None:
    """Planned into an absent environment, so nothing already installed hides a missing wheel."""
    environment = tmp_path / "venv"
    planned = subprocess.run(
        [
            *("uv", "sync", "--locked", "--dry-run", "--offline"),
            *("--python", sys.executable, "--python-platform", platform),
        ],
        cwd=REPO_ROOT,
        env={
            **os.environ,
            "UV_PROJECT_ENVIRONMENT": str(environment),
            "UV_CACHE_DIR": str(tmp_path / "cache"),
        },
        text=True,
        capture_output=True,
        check=False,
    )
    assert planned.returncode == 0, (
        f"uv.lock does not install on {platform}; re-lock once every wheel of the release uv "
        f"names is uploaded:\n{planned.stderr}"
    )
    assert "Would install " in planned.stderr, planned.stderr
