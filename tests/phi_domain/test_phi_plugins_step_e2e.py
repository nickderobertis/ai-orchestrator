"""`just bootstrap`'s plugin step, `just phi-plugins`, driven through the real recipe.

The step installs oneanonymizer's `presidio` and `stanford` plugins into the one plugin
directory `scripts/phi-sealed-env.sh`'s path helper names. Only `oneanonymizer` is doubled,
at its binary on `PATH`, recording the argv and plugin directory each call sees; the
recipe, its script and the helper it sources are this checkout's. The plugins themselves
are installed for real by `tests/phi_domain_real`, which loads their models.
"""

# llmlint: ignore-file[e2e_not_mocked] The task's criterion for this step names a doubled oneanonymizer binary on PATH recording its argv, so the recipe, its script and the path helper are proven without installing gigabytes of plugins; tests/phi_domain_real provisions the real plugins through this same recipe and scans with them.  # noqa: E501 - a directive is one line

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from orchestrator.root import REPO_ROOT

pytestmark = pytest.mark.xdist_group("phi-plugins")

#: The doubled `oneanonymizer`: records each call's argv and plugin directory to
#: `$DOUBLE_RECORD`, and fails an install with the refusal the real CLI prints for a
#: directory it may not create — which names no plugin — when `$DOUBLE_FAIL` is set.
DOUBLE = """
import json, os, sys
with open(os.environ["DOUBLE_RECORD"], "a", encoding="utf-8") as record:
    record.write(json.dumps({
        "argv": sys.argv[1:],
        "plugins_dir": os.environ.get("ONEANONYMIZER_PLUGINS_DATA_DIR"),
    }) + "\\n")
if os.environ.get("DOUBLE_FAIL") and sys.argv[1:3] == ["plugins", "install"]:
    print("Permission denied (os error 13)", file=sys.stderr)
    sys.exit(2)
if os.environ.get("DOUBLE_FAIL") and sys.argv[1:3] == ["plugins", "check"]:
    print("plugin stanford environment missing; run oneanonymizer plugins install stanford")
    sys.exit(2)
for name in sys.argv[3:]:
    print(json.dumps({"name": name, "installed": True}))
"""


class Stepped(NamedTuple):
    """One run of the step, and every call the doubled `oneanonymizer` recorded."""

    ran: subprocess.CompletedProcess[str]
    # llmlint: ignore[modern_domain_modeling] Each call is the double's own JSON line, read back for its two keys; a typed copy would restate the double's shape beside it.  # noqa: E501 - a directive is one line
    calls: list[dict[str, object]]


def _helper_directory(env: dict[str, str]) -> str:
    """The directory the path helper names under `env`, asked of the helper itself."""
    return subprocess.run(
        [
            "bash",
            "-c",
            ". scripts/phi-sealed-env.sh && export_phi_plugins_dir && "
            'printf %s "$ONEANONYMIZER_PLUGINS_DATA_DIR"',
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _step(tmp_path: Path, **extra: str) -> Stepped:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "double.py").write_text(DOUBLE, encoding="utf-8")
    double = bin_dir / "oneanonymizer"
    double.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{bin_dir / "double.py"}" "$@"\n')
    double.chmod(0o755)
    record = tmp_path / "calls.jsonl"
    record.unlink(missing_ok=True)
    just = shutil.which("just")
    assert just is not None, "just is installed: the step is a recipe"
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("ONEANONYMIZER_", "DOUBLE_"))
    }
    env.update(PATH=f"{bin_dir}:{Path(just).parent}:/usr/bin:/bin", DOUBLE_RECORD=str(record))
    env.update(extra)
    ran = subprocess.run(
        [just, "--justfile", str(REPO_ROOT / "justfile"), "phi-plugins"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    calls = (
        [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []
    )
    return Stepped(ran, calls)


def test_bootstrap_runs_the_plugin_step_last() -> None:
    """`just bootstrap`'s last line runs this recipe, so the step driven here is its own."""
    shown = subprocess.run(
        ["just", "--justfile", str(REPO_ROOT / "justfile"), "--show", "bootstrap"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert shown.rstrip().splitlines()[-1].strip() == "just phi-plugins", shown


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        ("Linux", "/var/lib/oneanonymizer"),
        ("Darwin", "/Library/Application Support/oneanonymizer"),
    ],
)
def test_the_step_installs_both_plugins_into_the_platforms_host_directory(
    tmp_path: Path, platform: str, expected: str
) -> None:
    """With no directory exported, the helper names the host's own for the platform `uname`
    reports, and the step installs both plugins there."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uname").write_text(f"#!/bin/sh\necho {platform}\n", encoding="utf-8")
    (bin_dir / "uname").chmod(0o755)
    ran, calls = _step(tmp_path)
    assert ran.returncode == 0, ran.stderr
    assert calls == [
        {"argv": ["plugins", "install", "presidio", "stanford"], "plugins_dir": expected}
    ]


def test_a_relative_exported_directory_fails_the_step_before_installing(tmp_path: Path) -> None:
    ran, calls = _step(tmp_path, ONEANONYMIZER_PLUGINS_DATA_DIR="plugins")
    assert ran.returncode != 0
    assert calls == []
    assert "not an absolute path" in ran.stderr, ran.stderr


def test_the_step_installs_into_the_directory_an_exported_value_names(tmp_path: Path) -> None:
    chosen = str(tmp_path / "plugins")
    ran, calls = _step(tmp_path, ONEANONYMIZER_PLUGINS_DATA_DIR=chosen)
    assert ran.returncode == 0, ran.stderr
    assert (
        _helper_directory({"PATH": "/usr/bin:/bin", "ONEANONYMIZER_PLUGINS_DATA_DIR": chosen})
        == chosen
    )
    assert calls == [
        {"argv": ["plugins", "install", "presidio", "stanford"], "plugins_dir": chosen}
    ]


def test_a_failing_install_fails_the_step_naming_the_plugins(tmp_path: Path) -> None:
    chosen = str(tmp_path / "plugins")
    ran, calls = _step(tmp_path, ONEANONYMIZER_PLUGINS_DATA_DIR=chosen, DOUBLE_FAIL="1")
    assert ran.returncode != 0
    assert [call["argv"][:2] for call in calls] == [["plugins", "install"], ["plugins", "check"]]
    assert "plugins presidio stanford" in ran.stderr, ran.stderr
    assert "plugin stanford environment missing" in ran.stderr, ran.stderr
    assert chosen in ran.stderr and "just bootstrap" in ran.stderr, ran.stderr


def test_a_platform_the_helper_cannot_read_fails_the_step_before_installing(
    tmp_path: Path,
) -> None:
    """With no directory exported, the helper reads the platform to name the host's; a
    `uname` that fails leaves it unnamed, and the step stops rather than guess one."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uname").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    (bin_dir / "uname").chmod(0o755)
    ran, calls = _step(tmp_path)
    assert ran.returncode != 0
    assert calls == []
    assert "uname could not name this platform" in ran.stderr, ran.stderr
    assert "ONEANONYMIZER_PLUGINS_DATA_DIR" in ran.stderr, ran.stderr


def _copied_checkout(tmp_path: Path, *, with_venv: bool) -> Path:
    """The step's script and the helper it sources in a checkout of their own, so where it
    finds `oneanonymizer` is that checkout's `.venv` or nothing, never this one's."""
    checkout = tmp_path / "checkout"
    (checkout / "scripts").mkdir(parents=True)
    for script in ("phi-plugins.sh", "phi-sealed-env.sh"):
        shutil.copy2(REPO_ROOT / "scripts" / script, checkout / "scripts" / script)
    if with_venv:
        venv_bin = checkout / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        (venv_bin / "double.py").write_text(DOUBLE, encoding="utf-8")
        double = venv_bin / "oneanonymizer"
        double.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" -I "{venv_bin / "double.py"}" "$@"\n'
        )
        double.chmod(0o755)
    return checkout


def _run_copied(checkout: Path, tmp_path: Path) -> Stepped:
    record = tmp_path / "calls.jsonl"
    ran = subprocess.run(
        ["bash", str(checkout / "scripts" / "phi-plugins.sh")],
        cwd=checkout,
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": str(tmp_path),
            "DOUBLE_RECORD": str(record),
            "ONEANONYMIZER_PLUGINS_DATA_DIR": str(tmp_path / "plugins"),
        },
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    calls = (
        [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []
    )
    return Stepped(ran, calls)


def test_the_step_falls_back_to_the_checkouts_pinned_cli_when_none_is_on_path(
    tmp_path: Path,
) -> None:
    assert shutil.which("oneanonymizer", path="/usr/bin:/bin") is None
    ran, calls = _run_copied(_copied_checkout(tmp_path, with_venv=True), tmp_path)
    assert ran.returncode == 0, ran.stderr
    assert [call["argv"] for call in calls] == [["plugins", "install", "presidio", "stanford"]]


def test_the_step_fails_naming_session_setup_when_no_cli_is_installed(tmp_path: Path) -> None:
    ran, calls = _run_copied(_copied_checkout(tmp_path, with_venv=False), tmp_path)
    assert ran.returncode != 0
    assert calls == []
    assert "oneanonymizer is not installed" in ran.stderr, ran.stderr
    assert "scripts/session-setup.sh" in ran.stderr, ran.stderr
