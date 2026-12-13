"""What selects `phi-domain-real`, the project whose journeys load the real detector models.

Its journeys run the installed `oneanonymizer` with the Stanford model, about ten seconds
a scan, so `just check`'s affected selection must run them for a change to what those
detectors read and for nothing else. A target is selected by a changed path its key covers,
resolved through the project graph by `tests/nx_inputs.py` exactly as the tier guards
resolve it. `nx.json` reaches every test project through the support unit
`tests/conftest.py`'s read guard imports, so it is held to that one shared edge rather than
to this project's own input. The uncached `test-host` target, which
`budgets-host` runs on every check, collects the timed quick-scan journey alone, and the
`test` target everything else.
"""

from __future__ import annotations

import json
import shlex
import subprocess

import pytest
from nx_inputs import (
    covers,
    dependency_roots,
    named_inputs,
    project_declaration,
    project_declarations,
    repository_relative_globs,
    target_input_globs,
)

from orchestrator.root import REPO_ROOT

pytestmark = [pytest.mark.reads_docs]

ROOT = "tests/phi_domain_real"
OWN_INPUT = "phiDomainRealWorkspace"
QUICK_SCAN = "tests/phi_domain_real/test_phi_real_quick_scan_host_e2e.py"
TARGETS = ("test", "test-host")

#: What the real detectors read: a change to any of these runs the journeys.
SELECTING = (
    "docs/phi-domain.md",
    "config/phi/export.yaml",
    "config/phi/quick.yaml",
    "scripts/phi-export-check.sh",
    "scripts/phi-scan.sh",
    "scripts/phi-quick-scan.sh",
    "scripts/phi-sealed-env.sh",
    "graphs/phi-node-scope.yaml",
    "config/oneanonymizer.version",
    "config/onepipeline.version",
    "tests/phi_domain/synthetic_words.py",
)
#: An unrelated recipe and script, prose, and the shared globals other than `nx.json`.
NOT_SELECTING = (
    "justfile",
    "scripts/render-diagram.sh",
    "scripts/review-plan-item.sh",
    "docs/budgets.md",
    "pyproject.toml",
    "uv.lock",
    "package.json",
    "bun.lock",
)


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("path", SELECTING)
def test_a_change_to_what_the_detectors_read_selects_the_project(target: str, path: str) -> None:
    assert (REPO_ROOT / path).exists(), path
    assert covers(target_input_globs(ROOT, target), path), (target, path)


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("path", NOT_SELECTING)
def test_an_unrelated_change_does_not_select_the_project(target: str, path: str) -> None:
    assert (REPO_ROOT / path).exists(), path
    assert not covers(target_input_globs(ROOT, target), path), (target, path)


def test_the_project_keys_on_its_own_input_and_never_on_default() -> None:
    for target in TARGETS:
        inputs = project_declaration(ROOT)["targets"][target]["inputs"]
        assert OWN_INPUT in inputs and "default" not in inputs, (target, inputs)
        assert "sharedGlobals" not in json.dumps(inputs), (target, inputs)


def test_nx_json_reaches_the_project_only_through_the_shared_conftest_unit() -> None:
    own = repository_relative_globs(named_inputs(ROOT)[OWN_INPUT], project_root=ROOT)
    assert not covers(own, "nx.json"), own
    assert covers(own, "config/onepipeline.version"), own
    carriers = sorted(
        project["name"]
        for root, project in project_declarations().items()
        if root in dependency_roots(ROOT)
        and covers(
            repository_relative_globs(named_inputs(root).get("testSupport", []), project_root=root),
            "nx.json",
        )
    )
    assert carriers == ["support-nx-inputs"], carriers


def _collected(target: str) -> set[str]:
    """The test ids the target's own pytest command collects, its deselection applied."""
    command = project_declaration(ROOT)["targets"][target]["command"]
    words = shlex.split(command.split("&&")[-1])
    arguments = words[words.index("pytest") + 1 :]
    # Run in this one process: which tests are collected does not depend on the workers.
    kept: list[str] = []
    words_left = iter(arguments)
    for word in words_left:
        if word in ("-n", "--dist"):
            next(words_left)
        else:
            kept.append(word)
    ran = subprocess.run(
        ["uv", "run", "--no-sync", "pytest", *kept, "--collect-only", "-p", "no:xdist"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return {line for line in ran.stdout.splitlines() if "::" in line}


def test_test_host_collects_the_quick_scan_journey_alone_and_test_never_does() -> None:
    host = _collected("test-host")
    test = _collected("test")
    assert host and all(test_id.startswith(f"{QUICK_SCAN}::") for test_id in host), host
    assert test and not any(test_id.startswith(f"{QUICK_SCAN}::") for test_id in test), test


def test_test_host_sets_no_plugin_directory() -> None:
    declared = project_declaration(ROOT)["targets"]["test-host"]
    assert "ONEANONYMIZER_PLUGINS_DATA_DIR" not in json.dumps(declared), declared
