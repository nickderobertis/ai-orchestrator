"""The `llmlint` this checkout runs is the pinned one, and it runs under the pinned `oneharness`.

`pyproject.toml` pins `llmlint-cli` exactly and `uv.lock` installs it into this checkout's
`.venv`, at the release `config/llmlint.version` names; every consumer here runs
`.venv/bin/llmlint` rather than whatever `llmlint` a caller's PATH offers.
`tests/release_pins/test_published_tools.py` holds the version file, the pin, the lock and the
installed CLI to one release, as it does every other pinned wheel. What this adds is particular
to llmlint: the release declares an `oneharness-cli` requirement that the release
`config/oneharness.version` pins satisfies, so no judged run refuses on the version, and it
carries `llmlint rules`, which `just plan` and every worker's rule preview run.
"""

from __future__ import annotations

import importlib.metadata
import json
import subprocess
from pathlib import Path

import pytest
import yaml
from packaging.requirements import Requirement
from packaging.version import Version

from orchestrator.root import REPO_ROOT

LLMLINT_DISTRIBUTION = "llmlint-cli"
ONEHARNESS_DISTRIBUTION = "oneharness-cli"
#: This checkout's own llmlint, where `uv.lock` installs it.
LLMLINT = REPO_ROOT / ".venv" / "bin" / "llmlint"
#: The first `llmlint-cli` carrying `llmlint rules`, which prints the rules that would
#: judge given paths with no harness started and no model called
#: (https://github.com/nickderobertis/llmlint/pull/268).
RULES_COMMAND_RELEASE = Version("0.4.13")
PLAN_CHECKLIST = REPO_ROOT / "config" / "plan-checklist.llmlint.yml"
#: A task document the plan store would write, named before it exists: the command takes
#: paths that need not exist, which is the point of asking it before a task is written.
HYPOTHETICAL_TASK = "tasks/a-task-not-yet-written.md"


def _pinned(name: str) -> Version:
    return Version((REPO_ROOT / "config" / f"{name}.version").read_text(encoding="utf-8").strip())


def _installed() -> importlib.metadata.Distribution:
    try:
        return importlib.metadata.distribution(LLMLINT_DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        pytest.fail(f"{LLMLINT_DISTRIBUTION} is not installed here — run 'just bootstrap'")


def test_the_pinned_llmlint_declares_a_oneharness_requirement_the_pin_satisfies() -> None:
    """Read off the installed release's `Requires-Dist`, naming both versions when they part."""
    llmlint = _installed()
    assert Version(llmlint.version) == _pinned("llmlint"), llmlint.version
    declared = [
        Requirement(spec)
        for spec in llmlint.metadata.get_all("Requires-Dist") or ()
        if Requirement(spec).name == ONEHARNESS_DISTRIBUTION
    ]
    assert len(declared) == 1, [str(requirement) for requirement in declared]
    pinned = _pinned("oneharness")
    assert declared[0].specifier.contains(pinned, prereleases=True), (
        f"{LLMLINT_DISTRIBUTION} {llmlint.version} requires {declared[0]}, and "
        f"config/oneharness.version pins {ONEHARNESS_DISTRIBUTION} {pinned}; adopt an llmlint "
        "release that runs under the pinned oneharness, or move both pins in one change"
    )


def test_the_pinned_llmlint_carries_the_rules_command() -> None:
    assert _pinned("llmlint") >= RULES_COMMAND_RELEASE, (
        f"config/llmlint.version pins {_pinned('llmlint')}, below {RULES_COMMAND_RELEASE}, the "
        f"first {LLMLINT_DISTRIBUTION} carrying `llmlint rules`"
    )


def test_the_venv_rules_command_names_a_plan_checklist_rule_for_a_task_path(
    tmp_path: Path,
) -> None:
    """This checkout's llmlint lists the checklist's rules for a task document not yet written.

    Run as `just plan` runs it for the planner's task: from this checkout's root, so the
    checklist's `oneharness.config` resolves, with `--cwd` at an empty directory, since the
    path is asked about before anything is written.
    """
    if not LLMLINT.is_file():
        pytest.fail(f"this checkout's llmlint is missing at {LLMLINT} — run 'just bootstrap'")
    declared = yaml.safe_load(PLAN_CHECKLIST.read_text(encoding="utf-8"))
    checklist_rules = {rule["name"] for rule in declared["rules"]}
    completed = subprocess.run(
        [
            str(LLMLINT),
            "rules",
            "-c",
            str(PLAN_CHECKLIST),
            "--cwd",
            str(tmp_path),
            "--files",
            HYPOTHETICAL_TASK,
            "--format",
            "json",
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=120,
    )
    assert completed.returncode == 0, f"`llmlint rules` failed:\n{completed.stderr}"
    listed = {rule["name"] for rule in json.loads(completed.stdout)["rules"]}
    assert listed & checklist_rules, (
        f"`llmlint rules` listed {sorted(listed)} for {HYPOTHETICAL_TASK}, none of them a "
        f"rule {PLAN_CHECKLIST.name} declares ({sorted(checklist_rules)})"
    )
