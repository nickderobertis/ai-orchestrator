"""`uv lock` refuses a release with no wheel for a platform this workspace provisions on.

A release is locked while its wheels are still uploading, and `uv sync --frozen` reads the
lock alone, so only `[tool.uv] required-environments` stops the platforms whose wheels were
late from failing on every later sync. The declaration is read from the workspace's own
`pyproject.toml`, and the real `uv lock` resolves it against a package index on disk.
"""

from __future__ import annotations

import json
import os
import subprocess
import tomllib
import zipfile
from pathlib import Path

from orchestrator.root import REPO_ROOT

PACKAGE = "late-wheels"
VERSION = "1.0.0"

LINUX_AARCH64 = "manylinux_2_17_aarch64"
LINUX_X86_64 = "manylinux_2_17_x86_64"
MACOS_ARM64 = "macosx_11_0_arm64"


def _publish_wheel(index: Path, platform_tag: str) -> str:
    """Publish the fixture release's wheel for `platform_tag`, returning its file name."""
    stem = f"{PACKAGE.replace('-', '_')}-{VERSION}"
    tag = f"py3-none-{platform_tag}"
    wheel = index / f"{stem}-{tag}.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(
            f"{stem}.dist-info/METADATA",
            f"Metadata-Version: 2.1\nName: {PACKAGE}\nVersion: {VERSION}\n",
        )
        archive.writestr(
            f"{stem}.dist-info/WHEEL",
            f"Wheel-Version: 1.0\nGenerator: fixture\nRoot-Is-Purelib: false\nTag: {tag}\n",
        )
        archive.writestr(f"{stem}.dist-info/RECORD", "")
    return wheel.name


def _fixture_project(root: Path, index: Path) -> Path:
    """A project under this workspace's required environments, depending on the fixture."""
    workspace = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = root / "project"
    project.mkdir()
    # A JSON string, or an array of them, is also a TOML one.
    (project / "pyproject.toml").write_text(
        f"""\
[project]
name = "locks-the-fixture"
version = "0.0.0"
requires-python = {json.dumps(workspace["project"]["requires-python"])}
dependencies = ["{PACKAGE}=={VERSION}"]

[tool.uv]
required-environments = {json.dumps(workspace["tool"]["uv"]["required-environments"])}

[[tool.uv.index]]
name = "fixture"
url = {json.dumps(index.as_uri())}
format = "flat"
default = true
""",
        encoding="utf-8",
    )
    return project


def _uv_lock(project: Path, state: Path) -> subprocess.CompletedProcess[str]:
    """Run the real `uv lock` offline, under none of the caller's own uv settings."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("UV_")}
    env["XDG_CONFIG_HOME"] = str(state / "config")
    return subprocess.run(
        ["uv", "lock", "--offline", "--cache-dir", str(state / "cache")],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_a_release_with_only_a_linux_aarch64_wheel_is_refused_at_lock(tmp_path: Path) -> None:
    index = tmp_path / "index"
    index.mkdir()
    _publish_wheel(index, LINUX_AARCH64)
    project = _fixture_project(tmp_path, index)

    locked = _uv_lock(project, tmp_path)

    assert locked.returncode != 0, locked.stderr
    assert f"{PACKAGE}=={VERSION} has no " in locked.stderr, locked.stderr
    assert "-compatible wheels" in locked.stderr, locked.stderr
    assert not (project / "uv.lock").exists()


def test_a_release_with_a_wheel_for_every_required_environment_locks(tmp_path: Path) -> None:
    index = tmp_path / "index"
    index.mkdir()
    published = {_publish_wheel(index, tag) for tag in (LINUX_X86_64, LINUX_AARCH64, MACOS_ARM64)}
    project = _fixture_project(tmp_path, index)

    locked = _uv_lock(project, tmp_path)

    assert locked.returncode == 0, locked.stderr
    lock = tomllib.loads((project / "uv.lock").read_text(encoding="utf-8"))
    (release,) = [package for package in lock["package"] if package["name"] == PACKAGE]
    assert {Path(wheel["path"]).name for wheel in release["wheels"]} == published
