"""The `phi-scan` judge in a freshly opened live area, scanning with the real detectors.

The plugins are provisioned once, outside the domain, by the real `just bootstrap` plugin
step into a directory standing in for the host's (`real_cli.provision_plugins`). A live
area the installed oneharness opens routes its `HOME` and XDG directories into itself,
away from the provisioning process's, and `scripts/phi-scan.sh` run there must still find
both plugins through the path helper alone, flag a street address only Presidio catches and
a patient name only the Stanford model catches, pass the clean diff, and leave the plugin
directory exactly as it was. Every value is synthetic, drawn from `synthetic_words`.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from real_cli import (
    ANONYMIZER,
    HOME_VARIABLES,
    PLUGINS,
    REPO_ROOT,
    Provisioned,
    calls,
    pinned_version,
    provision_plugins,
    real_host,
    snapshot,
)

from phi_host import PhiHost, key_check_stub  # isort: skip - importable once real_cli runs

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("phi-real-plugin-directory"),
]

#: A street address with no city or ZIP, which Presidio labels ADDRESS and, masked for it,
#: the Stanford model never sees.
ADDRESS = "4821 Juniper Lane"
#: A patient's name in free text, which only the Stanford model labels (Presidio here runs
#: no trained model, so it has no PERSON label).
PATIENT = "Kwame Fairbanks"

#: Opens a repository with a bare origin in the live area, adds `$FIXTURE` as its diff, and
#: runs the judge over it with a `supervisor` request, printing its answer; then prints the
#: live area's home and XDG directories after a separator.
SCAN = r"""
set -e
L=$_ONEHARNESS_DOMAIN_LIVE
git init -q --bare "$L/origin.git"
mkdir -p "$L/work/repo" && cd "$L/work/repo"
git init -q -b main
git commit -q --allow-empty -m base
git remote add origin "$L/origin.git"
git push -q origin main
printf '%s\n' "$FIXTURE" > note.md
export ONEVCS_COMPARISON_REMOTE=origin ONEVCS_COMPARISON_BASE=main
set +e
printf '%s' '{"op": "supervisor", "task": "clean the notes", "messages": []}' |
    "$CHECKOUT/scripts/phi-scan.sh"
echo "status=$?"
echo "---home---"
for name in HOME XDG_CONFIG_HOME XDG_CACHE_HOME XDG_DATA_HOME XDG_STATE_HOME; do
    eval "printf '%s=%s\n' \"\$name\" \"\${$name:-}\""
done
"""


@dataclass(frozen=True)
class World:
    host: PhiHost
    record: Path
    provisioned: Provisioned


@dataclass(frozen=True)
class Judged:
    status: int
    # llmlint: ignore[modern_domain_modeling] onejudge's command-judge answer, read for its three keys; onejudge owns that schema.  # noqa: E501 - a directive is one line
    answer: dict[str, Any]
    home: dict[str, str]
    stderr: str


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    provisioned = provision_plugins(tmp_path_factory.getbasetemp().parent / "phi-real-plugins")
    base = tmp_path_factory.mktemp("phi-real-plugin-directory")
    short = Path(tempfile.mkdtemp(prefix="phi.", dir="/tmp"))
    try:
        with key_check_stub() as url:
            host, record = real_host(base, short, url, provisioned.directory)
            yield World(host, record, provisioned)
    finally:
        shutil.rmtree(short, ignore_errors=True)


def _judge(world: World, fixture: str) -> Judged:
    ran = world.host.domain_exec(
        SCAN, env={"FIXTURE": fixture, "CHECKOUT": str(world.host.checkout)}
    )
    assert ran.returncode == 0, ran.stderr
    judged, _, home = ran.stdout.partition("---home---")
    *answer, status = judged.strip().splitlines()
    return Judged(
        int(status.removeprefix("status=")),
        json.loads(answer[-1]),
        dict(line.split("=", 1) for line in home.split()),
        ran.stderr,
    )


def test_the_installed_cli_is_the_pinned_release_with_both_plugins_healthy(world: World) -> None:
    version = world.host.run(ANONYMIZER, "--version")
    assert version.stdout.strip() == f"oneanonymizer-cli {pinned_version()}", version
    checked = world.host.domain_exec("oneanonymizer plugins check")
    assert checked.returncode == 0, checked.stderr
    healthy = [json.loads(line) for line in checked.stdout.splitlines()]
    assert [(p["name"], p["installed"]) for p in healthy] == [(name, True) for name in PLUGINS]
    assert all(p["environment"].startswith(f"{world.provisioned.directory}/") for p in healthy)


def test_the_real_cli_accepts_every_workflow_the_domain_scans_with(world: World) -> None:
    workflows = sorted(path.name for path in (REPO_ROOT / "config" / "phi").glob("*.yaml"))
    workflows.remove("privateterms.template.yaml")
    assert workflows == ["export.yaml", "paths.yaml", "quick.yaml", "touched.yaml"], workflows
    for workflow in workflows:
        validated = world.host.run(
            ANONYMIZER, "workflow", "validate", REPO_ROOT / "config" / "phi" / workflow
        )
        assert validated.returncode == 0, (workflow, validated.stdout, validated.stderr)


def test_a_live_area_scan_flags_what_each_plugin_alone_catches_and_passes_the_clean_diff(
    world: World,
) -> None:
    before = len(calls(world.record))

    flagged = _judge(world, f"Seen at {ADDRESS} today.\nSpoke with {PATIENT} about the plan.")
    clean = _judge(world, "Follow-up visit scheduled; no acute distress.")

    assert flagged.status == 0, flagged.stderr
    assert flagged.answer["completion"] is False, flagged.answer
    findings = [line for line in flagged.answer["message"].splitlines() if '"' in line]
    assert any("ADDRESS presidio" in line and ADDRESS in line for line in findings), findings
    assert any("stanford" in line and PATIENT in line for line in findings), findings
    assert clean.status == 0, clean.stderr
    assert clean.answer["completion"] is True, clean.answer

    scans = calls(world.record)[before:]
    assert scans, "the judge ran the installed oneanonymizer"
    # Nothing installed a plugin inside the live area, and no flag chose another directory.
    assert all(call["argv"][:1] == ["scan"] for call in scans), [c["argv"] for c in scans]
    assert not any(
        flag in call["argv"] for call in scans for flag in ("--plugins-data-dir", "--plugins-paths")
    )
    # The helper's directory is the one path variable set for them, beside the domain's list.
    for call in scans:
        assert call["oneanonymizer"]["ONEANONYMIZER_PLUGINS_DATA_DIR"] == str(
            world.provisioned.directory
        )
        assert set(call["oneanonymizer"]) <= {
            "ONEANONYMIZER_PLUGINS_DATA_DIR",
            "ONEANONYMIZER_PRIVATETERMS_LEVELS",
        }, call["oneanonymizer"]
        assert call["env"]["HF_HOME"] is None and call["env"]["TRANSFORMERS_CACHE"] is None
        for name in HOME_VARIABLES:
            assert call["env"][name], (name, call["env"])
            assert call["env"][name] != world.provisioned.home[name], (name, call["env"])
    # The live area's own routing, read in the same shell the judge ran in.
    for name in HOME_VARIABLES:
        assert flagged.home[name] != world.provisioned.home[name], (name, flagged.home)
    assert snapshot(world.provisioned.directory) == world.provisioned.files
