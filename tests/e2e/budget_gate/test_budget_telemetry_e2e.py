"""A budget read from the telemetry its project's test target recorded.

A cost figure here is a budget whose command analyses what a test recorded during its
normal run (`tests/budget_telemetry.py`), never a threshold a test asserts. These journeys
prove that arrangement end to end in a scratch workspace taking this checkout's `nx.json`
— so its project's `budgets` target is the default `nx.json` ships — with one project
whose test target records parts through the real recorder, and whose `budgets` target
runs the real analysis through the installed onebudgetspec. Each target runs its command
as the declarations state it, read at test time (`declared_target`). Over its threshold
the functional test passes while the budget fails, naming its figure and every part of
its breakdown; within it both pass; with nothing recorded the budget fails rather than
reporting a default. That a replayed test restores the telemetry is Nx's behaviour over
the target's declared `outputs`, which `tests/tree_scans/test_nx_cache_scope.py` holds.

llmlint: ignore-file[e2e_not_mocked] Nothing is substituted: the scratch project is the
subject, and its test target, the recorder, the analysis and onebudgetspec all run for
real; no Nx runs, because which target Nx orders, runs or replays is Nx's own behaviour;
what the project measures is a file the journey writes, so each figure is known.

llmlint: ignore-file[expensive_tests_stay_behind_their_own_edge] A scratch workspace of a
few files and a handful of target commands over it — no launch and no paid turn — which is
what `tests/e2e/budget_gate/test_budget_target_e2e.py` beside it spends for the same reason.

llmlint: ignore-file[shell_test_tiers_stay_split] For the same cost: these journeys spend
seconds against a scratch workspace and nothing outside it, so a test project of their own
would narrow the key of a few seconds of work at the price of a catalog entry in each of
the places `tests/nx_inputs.py` and `tests/tree_scans/test_nx_cache_scope.py` hold every
project to, as `tests/e2e/budget_gate/test_budget_target_e2e.py` says of the same journeys'
shape.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from nx_workspace import declared_target
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

#: What the scratch workspace takes from this checkout: the Nx configuration and root
#: project, the manifests and lockfiles of the install it links to, the onebudgetspec pin, and the
#: recorder and analysis every budget here runs.
COPIED = (
    "justfile",
    "nx.json",
    "project.json",
    "package.json",
    "bun.lock",
    "pyproject.toml",
    "uv.lock",
    "config/onebudgetspec.version",
    "tests/budget_telemetry.py",
)
PROJECT = "alpha"
BUDGET = "alpha-points"
#: Where the project's test target records, which its `budgets` target reads.
TELEMETRY = f".telemetry/{PROJECT}/test"
#: The parts the project's test records: two that make the figure, one that explains it.
PARTS = {"phase reads": 3, "phase writes": 4}
EXPLAINING = ("per-step journey, not in the total: copy", 2)
MEASURED = sum(PARTS.values())
WITHIN = MEASURED + 3
BELOW = MEASURED - 2
ORIGIN = "https://example.invalid/budget-telemetry.git"

#: The project's one test: it records each part through the recorder, as a journey does.
RECORDING_TEST = f"""\
import json
from pathlib import Path

import budget_telemetry


def test_records_what_it_measured():
    parts = json.loads(Path(__file__).with_name("parts.json").read_text(encoding="utf-8"))
    for label, value in parts["counted"].items():
        assert budget_telemetry.record("{BUDGET}", label, value, unit="points", requests=value)
    for label, value in parts["explaining"].items():
        assert budget_telemetry.record(
            "{BUDGET}", label, value, unit="points", counted=False, requests=value
        )
"""


def _project() -> dict:
    """The project's targets: a cached recording test, and `budgets` depending on it."""
    return {
        "name": PROJECT,
        "projectType": "library",
        "targets": {
            "test": {
                "command": f"rm -rf {TELEMETRY} && BUDGET_TELEMETRY_DIR={TELEMETRY} "
                f"uv run pytest {PROJECT} -p no:cacheprovider",
                "options": {"cwd": "."},
                "cache": True,
                "outputs": [f"{{workspaceRoot}}/{TELEMETRY}"],
                "inputs": [
                    "{projectRoot}/test_alpha.py",
                    "{projectRoot}/parts.json",
                    "{workspaceRoot}/tests/budget_telemetry.py",
                ],
            },
            "budgets": {
                "dependsOn": ["test"],
                "options": {"cwd": ".", "env": {"BUDGET_TELEMETRY_SOURCES": TELEMETRY}},
                "inputs": [
                    "default",
                    "{workspaceRoot}/tests/budget_telemetry.py",
                    {"dependentTasksOutputFiles": "**/*.json"},
                ],
            },
        },
    }


def _budgets(threshold: int) -> dict:
    return {
        "schema_version": 1,
        "budgets": [
            {
                "id": BUDGET,
                "description": (
                    "Points the scratch project's journey records. It protects that "
                    "journey's recorded cost."
                ),
                "measure": "reported",
                "command": [
                    "uv",
                    "run",
                    "--directory",
                    "..",
                    "python",
                    "-m",
                    "tests.budget_telemetry",
                ],
                "unit": "points",
                "direction": "max",
                "threshold": threshold,
            }
        ],
    }


@dataclass(frozen=True)
class Workspace:
    """The scratch workspace and its own Nx cache."""

    root: Path
    cache: Path

    def environment(self) -> dict[str, str]:
        dropped = {
            "NX_SKIP_NX_CACHE",
            "NX_DISABLE_NX_CACHE",
            "BUDGET_TELEMETRY_DIR",
            "BUDGET_TELEMETRY_SOURCES",
            "BUDGET_TELEMETRY_MEASURE",
        }
        return {
            **{key: value for key, value in os.environ.items() if key not in dropped},
            "XDG_CACHE_HOME": str(self.cache),
            "UV_NO_SYNC": "1",
            "UV_PROJECT_ENVIRONMENT": str(REPO_ROOT / ".venv"),
        }

    # llmlint: ignore-block[tests_mirror_real_usage] Running a project target is Nx's step, and Nx is a published CLI doubled at its binary as tests/AGENTS.md permits, so the command runs as the declarations state it, read at test time rather than copied, with the real recorder, analysis and onebudgetspec; Nx's dependency ordering is proven in Nx's own repository.  # noqa: E501 - a directive is one line
    def target(self, target: str) -> subprocess.CompletedProcess[str]:
        """One project target, its command as the declarations state it."""
        return declared_target(self.root, PROJECT, target).run(
            self.environment(), timeout=e2e_timeout(300)
        )

    # llmlint: ignore-end[tests_mirror_real_usage]

    def write(self, relative: str, text: str) -> None:
        (self.root / relative).write_text(text, encoding="utf-8")

    def threshold(self, value: int) -> None:
        self.write(f"{PROJECT}/budgets.yaml", yaml.safe_dump(_budgets(value), sort_keys=False))

    def records(self, counted: dict[str, int], explaining: dict[str, int]) -> None:
        parts = {"counted": counted, "explaining": explaining}
        self.write(f"{PROJECT}/parts.json", json.dumps(parts))


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    root = tmp_path / "workspace"
    root.mkdir()
    for relative in COPIED:
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / relative, root / relative)
    listing = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "scripts"],
        cwd=REPO_ROOT,
        check=True,
        text=True,
        capture_output=True,
    ).stdout
    for relative in filter(None, listing.split("\0")):
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / relative, root / relative)
    (root / ".gitignore").write_text(
        "node_modules\n.nx\n.logs\n.telemetry\n__pycache__\n", encoding="utf-8"
    )
    (root / PROJECT).mkdir()
    (root / PROJECT / "project.json").write_text(json.dumps(_project(), indent=2), "utf-8")
    (root / PROJECT / "test_alpha.py").write_text(RECORDING_TEST, encoding="utf-8")
    scratch = Workspace(root=root, cache=tmp_path / "cache")
    scratch.records(PARTS, dict([EXPLAINING]))
    scratch.threshold(WITHIN)
    for args in (
        ("init", "-q"),
        ("config", "user.name", "test"),
        ("config", "user.email", "test.invalid"),
        ("remote", "add", "origin", ORIGIN),
        ("add", "-A"),
        ("-c", "commit.gpgsign=false", "commit", "-qm", "base"),
        ("update-ref", "refs/remotes/origin/main", "HEAD"),
    ):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    return scratch


def _breakdown_lines() -> list[str]:
    """The breakdown the budget's command reports, one detail line per part, as printed."""
    label, value = EXPLAINING
    counted = [f"{name}: {points} points, {points} requests" for name, points in PARTS.items()]
    return [*counted, f"{label}: {value} points, {value} requests"]


def _printed(stdout: str) -> list[str]:
    """The check's text lines, each without the indent onebudgetspec lays its detail out in."""
    return [line.strip() for line in stdout.splitlines()]


def test_over_its_threshold_the_test_passes_and_the_budget_fails_naming_its_breakdown(
    workspace: Workspace,
) -> None:
    """Below the recorded figure the budget alone fails; with the threshold restored, it passes."""
    workspace.threshold(BELOW)

    tested = workspace.target("test")
    over = workspace.target("budgets")

    assert tested.returncode == 0, tested.stdout + tested.stderr
    reported = over.stdout + over.stderr
    assert over.returncode == 1, reported
    assert "is over, as its result above says, so this check fails" in over.stderr, reported
    assert BUDGET in over.stdout, reported
    assert f"{MEASURED} points" in over.stdout and f"{BELOW} points" in over.stdout, reported
    for line in _breakdown_lines():
        assert line in _printed(over.stdout), (line, reported)

    workspace.threshold(WITHIN)
    within = workspace.target("budgets")

    reported = within.stdout + within.stderr
    assert within.returncode == 0, reported
    assert "is over" not in within.stderr and "warning:" not in within.stderr, reported
    assert f"{MEASURED} points" in within.stdout and f"{WITHIN} points" in within.stdout


def test_a_budget_whose_test_recorded_nothing_fails_rather_than_reporting_a_default(
    workspace: Workspace,
) -> None:
    workspace.records({}, {})

    tested = workspace.target("test")
    assert tested.returncode == 0, tested.stdout + tested.stderr
    missing = workspace.target("budgets")

    reported = missing.stdout + missing.stderr
    assert missing.returncode != 0, reported
    assert "errored" in missing.stderr, reported
    assert BUDGET in missing.stdout and "nothing was recorded" in missing.stdout, reported
