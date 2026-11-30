"""A project's own budgets, run by `just check`: deterministic ones by its diff, host ones always.

A project that holds a `budgets.yaml` declares the `budgets` and `budgets-host` targets,
which `nx.json`'s `targetDefaults` defines, each checking that one file with the installed
onebudgetspec and excluding every `onepipeline`-labelled budget. `budgets` skips the
budgets labelled `host` — the `elapsed` ones and those reading the host — and is cached on
the project's tree, its dependencies' production inputs and the onebudgetspec pin; `just
check` runs it among the targets its diff selection picks, so a project's deterministic
budgets run only when a change touches that project. `budgets-host` runs exactly the `host`
ones, uncached, among the targets the recipe runs whatever the diff, beside
`workspace:validate-budgets`, which validates every budgets file in the tree. A `host`
budget also labelled `host-variable` is measured and reported there like any other, but its
over result warns rather than fails, because this repository has no CI and a wall clock on a
shared host is no consistent measurement (`scripts/budgets-host.sh`); one whose measurement
errors still fails.

These journeys build a scratch workspace — this checkout's `nx.json`, root
`project.json`, `scripts/` and locked installs, and two projects of their own, each
registering a budget whose command records that it ran and reports the value a file of
that project holds, and a `host` one timed as it runs. What a budget target does is proven
by running its command as `nx.json` declares it, read at test time (`declared_target`);
what `just check` asks of Nx is read off the shared Nx stand-in the workspace's
`node_modules/.bin/nx` is, because Nx is a published CLI doubled at its binary like the
others. Which change selects, re-runs or replays a budget is Nx's behaviour over the keys
`tests/tree_scans/test_nx_cache_scope.py` holds.

llmlint: ignore-file[e2e_not_mocked] Nx is substituted at its binary, as `tests/AGENTS.md`
permits for a published CLI a recipe delegates to; the two projects are the subject, every
command they register, the budget scripts and the recipe are real, and what a budget
measures is a file the journey writes so that each measurement is known.

llmlint: ignore-file[expensive_tests_stay_behind_their_own_edge] What these spend is a
scratch workspace of a few files and a handful of budget checks over it — no launch and
no paid turn — and what they read is `nx.json`, `project.json` and `scripts/`, which the
code tier's key already covers.

llmlint: ignore-file[shell_test_tiers_stay_split] For the same cost: these journeys spend
seconds, against a scratch workspace and nothing outside it, so a test project of their own
would narrow the key of a few seconds of work at the price of a catalog entry in each of
the places `tests/nx_inputs.py` and `tests/tree_scans/test_nx_cache_scope.py` hold every project to.

"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from nx_inputs import SELECTED_TARGETS
from nx_workspace import NxStandIn, declared_target, double_nx, share_this_checkouts_node_modules
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

#: What the scratch workspace takes from this checkout: the Nx configuration and the root
#: project the validation tier belongs to, the manifests and lockfiles of the install it
#: links to, the onebudgetspec pin the `budgets` key names, and the scripts the recipe runs.
COPIED = (
    "justfile",
    "nx.json",
    "project.json",
    "package.json",
    "bun.lock",
    "pyproject.toml",
    "uv.lock",
    "config/onebudgetspec.version",
)
PROJECTS = ("alpha", "beta")
THRESHOLD = 10
#: The remote the scratch workspace's base is published to; never fetched.
ORIGIN = "https://example.invalid/budget-target.git"


def _budgets(project: str, marker: Path) -> dict:
    """A project's own file: one budget measured from `value`, one `host`, one `onepipeline`,
    one `host-variable` measured from `variable`, and one `accepted-overrun` measured from
    `accepted`."""
    return {
        "schema_version": 1,
        "budgets": [
            {
                "id": f"{project}-size",
                "measure": "reported",
                "command": [
                    "sh",
                    "-c",
                    f'echo {project}-size >>"{marker}"; '
                    'printf \'{"value": %s}\' "$(cat value)" >"$ONEBUDGETSPEC_RESULT"',
                ],
                "unit": "bytes",
                "direction": "max",
                "threshold": THRESHOLD,
            },
            {
                "id": f"{project}-wall",
                "labels": ["host"],
                "measure": "elapsed",
                "command": ["sh", "-c", f'echo {project}-wall >>"{marker}"'],
                "unit": "seconds",
                "direction": "max",
                "threshold": THRESHOLD,
            },
            {
                "id": f"{project}-variable",
                "labels": ["host", "host-variable"],
                "measure": "reported",
                "command": [
                    "sh",
                    "-c",
                    'printf \'{"value": %s}\' "$(cat variable)" >"$ONEBUDGETSPEC_RESULT"',
                ],
                "unit": "seconds",
                "direction": "max",
                "threshold": THRESHOLD,
            },
            {
                "id": f"{project}-accepted",
                "labels": ["accepted-overrun"],
                "measure": "reported",
                "command": [
                    "sh",
                    "-c",
                    'printf \'{"value": %s}\' "$(cat accepted)" >"$ONEBUDGETSPEC_RESULT"',
                ],
                "unit": "points",
                "direction": "max",
                "threshold": THRESHOLD,
            },
            {
                "id": f"{project}-telemetry",
                "labels": ["onepipeline"],
                "measure": "elapsed",
                "command": ["sh", "-c", f'echo {project}-telemetry >>"{marker}"'],
                "unit": "seconds",
                "direction": "max",
                "threshold": THRESHOLD,
            },
        ],
    }


@dataclass(frozen=True)
class Workspace:
    """The scratch workspace, its recording Nx, and the file each budget run writes to."""

    root: Path
    cache: Path
    marker: Path
    nx: NxStandIn

    def environment(self) -> dict[str, str]:
        dropped = {
            "NX_SKIP_NX_CACHE",
            "NX_DISABLE_NX_CACHE",
            "ORCHESTRATOR_COMPARISON_BASE",
            "ORCHESTRATOR_COMPARISON_REMOTE",
            "ONEVCS_COMPARISON_BASE",
            "ONEVCS_COMPARISON_REMOTE",
        }
        return {
            **{key: value for key, value in os.environ.items() if key not in dropped},
            "XDG_CACHE_HOME": str(self.cache),
            "UV_NO_SYNC": "1",
            "UV_PROJECT_ENVIRONMENT": str(REPO_ROOT / ".venv"),
        }

    def _run(self, *argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            list(argv),
            cwd=self.root,
            env=self.environment(),
            text=True,
            capture_output=True,
            timeout=e2e_timeout(300),
            check=False,
        )

    # llmlint: ignore-block[tests_mirror_real_usage] Running a budget target is Nx's step, and Nx is a published CLI doubled at its binary as tests/AGENTS.md permits, so the command runs as `nx.json` declares it, read at test time rather than copied, with the real budget scripts and onebudgetspec; what `just check` asks Nx for is proven separately through the real recipe and `scripts/nx.sh` against the stand-in.  # noqa: E501 - a directive is one line
    def target(self, project: str, target: str) -> subprocess.CompletedProcess[str]:
        """``project``'s ``target``, its command as the declarations state it."""
        return declared_target(self.root, project, target).run(
            self.environment(), timeout=e2e_timeout(300)
        )

    # llmlint: ignore-end[tests_mirror_real_usage]

    def ran(self) -> list[str]:
        if not self.marker.exists():
            return []
        return self.marker.read_text(encoding="utf-8").splitlines()

    def measure(self, project: str, value: int) -> None:
        """Write what ``project``'s size budget measures."""
        self.write(f"{project}/value", f"{value}\n")

    def write(self, relative: str, text: str) -> None:
        (self.root / relative).write_text(text, encoding="utf-8")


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
    (root / ".gitignore").write_text("node_modules\n.nx\n.logs\n", encoding="utf-8")
    share_this_checkouts_node_modules(root)
    nx = double_nx(root, tmp_path / "nx")
    marker = tmp_path / "ran"
    for project in PROJECTS:
        (root / project).mkdir()
        (root / project / "project.json").write_text(
            f'{{"name": "{project}", "projectType": "library", '
            '"targets": {"budgets": {}, "budgets-host": {}}}\n',
            encoding="utf-8",
        )
        (root / project / "budgets.yaml").write_text(
            yaml.safe_dump(_budgets(project, marker)), encoding="utf-8"
        )
        (root / project / "value").write_text("5\n", encoding="utf-8")
        (root / project / "variable").write_text("5\n", encoding="utf-8")
        (root / project / "accepted").write_text("5\n", encoding="utf-8")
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
    return Workspace(root=root, cache=tmp_path / "cache", marker=marker, nx=nx)


#: Every declared command a journey of this suite runs, as `(project root, target)` in this
#: checkout's own declarations: the judged tier's and the budget validation's.
JOURNEY_TARGETS = (("", "lint-llm-diff"), ("", "validate-budgets"))


def test_every_declared_command_a_journey_runs_resolves_from_this_checkouts_declarations(
    workspace: Workspace,
) -> None:
    """Read from the declarations as a journey reads them, each names a command and a cwd.

    The scratch workspace carries this checkout's `nx.json` and root `project.json`, and
    `alpha` inherits `budgets` and `budgets-host` from `nx.json` alone.
    """
    for project, target in (*JOURNEY_TARGETS, ("alpha", "budgets"), ("alpha", "budgets-host")):
        resolved = declared_target(workspace.root, project, target)
        assert resolved.command.strip(), (project, target)
        assert resolved.cwd == workspace.root, (project, target, resolved.cwd)
    budgets = declared_target(workspace.root, "alpha", "budgets")
    assert budgets.command == "./scripts/budgets.sh alpha/budgets.yaml", budgets.command


def _edit_json(path: Path, change: Callable[[dict], None]) -> None:
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document)
    path.write_text(json.dumps(document), encoding="utf-8")


def test_a_declared_command_renamed_or_removed_is_refused_naming_the_target(
    workspace: Workspace,
) -> None:
    """A journey running a command the declarations no longer state fails here, by name."""
    _edit_json(
        workspace.root / "project.json",
        lambda project: project["targets"].update(
            {"lint-llm-check": project["targets"].pop("lint-llm-diff")}
        ),
    )
    with pytest.raises(LookupError, match="workspace declares no 'lint-llm-diff' target"):
        declared_target(workspace.root, "", "lint-llm-diff")

    _edit_json(
        workspace.root / "nx.json", lambda nx: nx["targetDefaults"]["budgets"].pop("command")
    )
    with pytest.raises(LookupError, match="alpha:budgets declares no command to run"):
        declared_target(workspace.root, "alpha", "budgets")


@pytest.mark.parametrize(
    ("declaration", "refusal"),
    [
        ({"executor": "nx:noop"}, "runs the executor nx:noop"),
        ({"options": {"args": "--x"}}, "options this reader does not model"),
        ({"command": "echo {args.x}"}, r"interpolates \['\{args.x\}'\]"),
    ],
    ids=["executor", "option", "token"],
)
def test_a_declaration_outside_what_the_reader_models_is_refused(
    workspace: Workspace, declaration: dict, refusal: str
) -> None:
    """Where Nx would run something the reader does not restate, it refuses to guess."""
    _edit_json(
        workspace.root / "alpha" / "project.json",
        lambda project: project["targets"]["budgets"].update(declaration),
    )

    with pytest.raises(LookupError, match=refusal):
        declared_target(workspace.root, "alpha", "budgets")


def test_an_environment_file_nx_would_load_is_refused(workspace: Workspace) -> None:
    (workspace.root / ".env").write_text("BUDGET=1\n", encoding="utf-8")

    with pytest.raises(LookupError, match=r"Nx would load \['.env'\] into alpha:budgets"):
        declared_target(workspace.root, "alpha", "budgets")


def test_a_projects_budget_targets_measure_its_own_budgets_and_never_an_onepipeline_one(
    workspace: Workspace,
) -> None:
    """`budgets` measures the unlabelled ones, `budgets-host` the `host` ones, neither the rest."""
    workspace.measure("alpha", 6)

    deterministic = workspace.target("alpha", "budgets")

    assert deterministic.returncode == 0, deterministic.stdout + deterministic.stderr
    assert workspace.ran() == ["alpha-size"], workspace.ran()
    assert "budget alpha-size: actual 6 bytes" in deterministic.stdout, deterministic.stdout

    host = workspace.target("alpha", "budgets-host")

    assert host.returncode == 0, host.stdout + host.stderr
    assert workspace.ran() == ["alpha-size", "alpha-wall"], workspace.ran()


def test_an_over_budget_result_in_the_touched_project_fails_the_check(
    workspace: Workspace,
) -> None:
    workspace.measure("alpha", THRESHOLD + 5)

    over = workspace.target("alpha", "budgets")

    assert over.returncode != 0, over.stdout + over.stderr
    assert "budget alpha-size:" in over.stdout + over.stderr
    assert "— over" in over.stdout + over.stderr, over.stdout + over.stderr
    assert workspace.ran() == ["alpha-size"], workspace.ran()


def test_the_validation_tier_refuses_a_malformed_nested_budgets_file(
    workspace: Workspace,
) -> None:
    """Whatever the diff selects, a budgets file anywhere that will not parse is refused."""
    passed = workspace.target("", "validate-budgets")
    assert passed.returncode == 0, passed.stdout + passed.stderr

    nested = workspace.root / "beta" / "budgets.yaml"
    document = yaml.safe_load(nested.read_text(encoding="utf-8"))
    document["budgets"][0]["thresold"] = THRESHOLD
    nested.write_text(yaml.safe_dump(document), encoding="utf-8")

    refused = workspace.target("", "validate-budgets")

    assert refused.returncode != 0, refused.stdout + refused.stderr
    reported = refused.stdout + refused.stderr
    assert "beta/budgets.yaml" in reported and "thresold" in reported, reported
    assert workspace.ran() == [], "validation ran a budget's command"


# The fixture also reads uv.lock and the checker pin, which `budget-gate`'s
# `budgetGateWorkspace` key names, so this journey runs in `budget-gate:test` beside the rest.
def test_real_check_asks_for_every_host_budget_when_no_project_is_touched(
    workspace: Workspace,
) -> None:
    """A file outside all project roots still has `just check` ask for every host budget.

    The diff phase is the selection `scripts/nx-selection.sh` makes against the origin's
    base; the second phase names the host budgets and the validation of every budgets file
    whatever that selection reached.
    """
    (workspace.root / "operator-note.txt").write_text("outside projects\n", encoding="utf-8")

    checked = workspace._run("just", "check")

    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "all deterministic checks passed" in checked.stdout, checked.stdout
    assert workspace.nx.argvs() == [
        ["affected", "--base", "origin/main", "-t", ",".join(SELECTED_TARGETS)],
        ["run-many", "-t", "test-checkouts,coverage,validate-budgets,budgets-host"],
    ], workspace.nx.argvs()
    assert workspace.ran() == [], "the recipe measured a budget itself rather than through Nx"


def test_a_host_variable_budget_over_its_threshold_warns_and_fails_nothing(
    workspace: Workspace,
) -> None:
    """Measured and reported over by `budgets-host`, which still passes, and says why."""
    workspace.write("alpha/variable", f"{THRESHOLD + 5}\n")

    always = workspace.target("alpha", "budgets-host")

    said = always.stdout + always.stderr
    assert always.returncode == 0, said
    assert f"budget alpha-variable: actual {THRESHOLD + 5} seconds" in said, said
    assert "— over" in said, said
    assert "warning: budget alpha-variable is over" in said, said
    assert "labelled host-variable" in said, said


def test_a_host_variable_budget_whose_measurement_errors_fails_the_check(
    workspace: Workspace,
) -> None:
    """A measurement that could not be taken is never read as within, however it is labelled."""
    workspace.write("alpha/variable", "not a number\n")

    always = workspace.target("alpha", "budgets-host")

    said = always.stdout + always.stderr
    assert always.returncode != 0, said
    assert "host-variable budgets errored" in said, said


def test_a_strict_host_budget_over_its_threshold_still_fails_the_check(
    workspace: Workspace,
) -> None:
    """Only the `host-variable` label warns: a `host` budget without it fails when over."""
    budgets = yaml.safe_load((workspace.root / "alpha" / "budgets.yaml").read_text("utf-8"))
    (wall,) = [budget for budget in budgets["budgets"] if budget["id"] == "alpha-wall"]
    wall["threshold"] = 0
    workspace.write("alpha/budgets.yaml", yaml.safe_dump(budgets))

    always = workspace.target("alpha", "budgets-host")

    said = always.stdout + always.stderr
    assert always.returncode != 0, said
    assert "budget alpha-wall:" in said and "— over" in said, said
    assert "warning: budget alpha-wall" not in said, said
    assert "optimize what it measures until it is within" in said, said


def test_an_accepted_overrun_budget_over_its_threshold_warns_and_fails_nothing(
    workspace: Workspace,
) -> None:
    """Over on the touched project's `budgets` target, which still passes, and says why."""
    workspace.write("alpha/accepted", f"{THRESHOLD + 5}\n")

    checked = workspace.target("alpha", "budgets")

    said = checked.stdout + checked.stderr
    assert checked.returncode == 0, said
    assert f"budget alpha-accepted: actual {THRESHOLD + 5} points" in said, said
    assert "— over" in said, said
    assert "warning: budget alpha-accepted is over" in said, said
    assert "labelled accepted-overrun" in said, said


def test_an_accepted_overrun_budget_beside_a_strict_one_over_still_fails_the_check(
    workspace: Workspace,
) -> None:
    """The label exempts only its own budget: a strict one over in the same file fails."""
    workspace.write("alpha/accepted", f"{THRESHOLD + 5}\n")
    workspace.measure("alpha", THRESHOLD + 5)

    checked = workspace.target("alpha", "budgets")

    said = checked.stdout + checked.stderr
    assert checked.returncode != 0, said
    assert "budget alpha-size:" in said and "budget alpha-accepted:" in said, said
    assert "this check fails" in said, said


def test_an_accepted_overrun_budget_whose_measurement_errors_fails_the_check(
    workspace: Workspace,
) -> None:
    """A figure that could not be taken is never read as within, labelled or not."""
    workspace.write("alpha/accepted", "not-a-number\n")

    checked = workspace.target("alpha", "budgets")

    said = checked.stdout + checked.stderr
    assert checked.returncode != 0, said
    assert "accepted-overrun budgets errored" in said, said
