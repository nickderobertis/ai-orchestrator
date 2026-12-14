"""Select the real host scan on a host with an empty plugin directory."""

from __future__ import annotations

import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import onevcs_state_snapshot
import pytest

from orchestrator.root import REPO_ROOT


@pytest.mark.parametrize("registered_host", [True, False], ids=["empty-plugins", "no-canonical"])
def test_selection_skips_the_host_journey_when_plugins_are_unavailable(
    tmp_path: Path,
    registered_host: bool,
) -> None:
    """Select the actual host journey under pytest with a scratch host registry.

    The journey, domain commands and plugin check all run unchanged.
    """
    canonical = tmp_path / "canonical"
    registry = tmp_path / "onevcs"
    env = {**os.environ, "ONEVCS_HOME": str(registry)}
    origin = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    subprocess.run(["git", "init", "-q", str(canonical)], check=True, env=env)
    subprocess.run(
        ["git", "-C", str(canonical), "remote", "add", "origin", origin],
        check=True,
        env=env,
    )
    registered = subprocess.run(
        [str(REPO_ROOT / ".venv/bin/onevcs"), "register", str(canonical)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert registered.returncode == 0, registered.stderr
    if not registered_host:
        registry = tmp_path / "unregistered-onevcs"
    plugins = canonical / ".oneanonymizer-plugins"
    plugins.mkdir()
    env[onevcs_state_snapshot.HOST_REGISTRY_ENV] = str(registry)
    report = tmp_path / "selection.xml"
    target = (
        "tests/phi_domain_real/test_phi_real_quick_scan_host_e2e.py::"
        "test_the_quick_scan_flags_each_seed_by_its_detector_and_passes_the_diff_made_clean"
    )
    ran = subprocess.run(
        [sys.executable, "-m", "pytest", target, "--no-cov", "-rs", f"--junitxml={report}"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    cases = ET.parse(report).findall(".//testcase")
    assert len(cases) == 1
    skipped = cases[0].find("skipped")
    assert skipped is not None, ran.stdout + ran.stderr
    reason = skipped.attrib["message"]
    assert "presidio and stanford" in reason, reason
    if registered_host:
        assert str(plugins) in reason, reason
    else:
        assert "canonical checkout" in reason, reason
        assert "plugin directory" in reason, reason
    assert "not ready for the phi domain" in reason, reason
    assert not list(plugins.iterdir())
    print(reason)
