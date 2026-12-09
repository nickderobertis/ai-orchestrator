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
    `accepted`, each command noting its budget's id in ``marker`` as it runs, so which
    budgets were measured, and how often, is read from what ran rather than from the
    check's text."""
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
                    f'echo {project}-variable >>"{marker}"; '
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
                    f'echo {project}-accepted >>"{marker}"; '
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
    def target(self, project: str, target: str, **extra: str) -> subprocess.CompletedProcess[str]:
        """``project``'s ``target``, its command as the declarations state it, with
        ``extra`` set over the workspace's environment."""
        return declared_target(self.root, project, target).run(
            {**self.environment(), **extra}, timeout=e2e_timeout(300)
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
    assert workspace.ran() == ["alpha-size", "alpha-accepted"], workspace.ran()
    assert "alpha-size" in deterministic.stdout, deterministic.stdout
    assert "6 bytes" in deterministic.stdout, deterministic.stdout
    assert "warning:" not in deterministic.stderr, deterministic.stderr

    host = workspace.target("alpha", "budgets-host")

    assert host.returncode == 0, host.stdout + host.stderr
    assert workspace.ran() == [
        "alpha-size",
        "alpha-accepted",
        "alpha-wall",
        "alpha-variable",
    ], workspace.ran()
    assert "warning:" not in host.stderr, host.stderr


def test_an_over_budget_result_in_the_touched_project_fails_the_check(
    workspace: Workspace,
) -> None:
    workspace.measure("alpha", THRESHOLD + 5)

    over = workspace.target("alpha", "budgets")

    assert over.returncode != 0, over.stdout + over.stderr
    assert "alpha-size" in over.stdout, over.stdout
    assert f"{THRESHOLD + 5} bytes" in over.stdout, over.stdout
    assert "is over, as its result above says, so this check fails" in over.stderr, over.stderr
    assert workspace.ran() == ["alpha-size", "alpha-accepted"], workspace.ran()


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
    assert "alpha-variable" in always.stdout, always.stdout
    assert f"{THRESHOLD + 5} seconds" in always.stdout, always.stdout
    assert "warning: budget alpha-variable is over" in always.stderr, said
    assert "labelled host-variable" in always.stderr, said
    assert workspace.ran() == ["alpha-wall", "alpha-variable"], workspace.ran()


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
    assert "alpha-wall" in always.stdout, always.stdout
    assert "a host budget" in always.stderr and "is over" in always.stderr, always.stderr
    assert "warning:" not in said, said
    assert "optimize what it measures until it is within" in said, said
    assert workspace.ran() == ["alpha-wall", "alpha-variable"], workspace.ran()


def test_an_accepted_overrun_budget_over_its_threshold_warns_and_fails_nothing(
    workspace: Workspace,
) -> None:
    """Over on the touched project's `budgets` target, which still passes, and says why."""
    workspace.write("alpha/accepted", f"{THRESHOLD + 5}\n")

    checked = workspace.target("alpha", "budgets")

    said = checked.stdout + checked.stderr
    assert checked.returncode == 0, said
    assert "alpha-accepted" in checked.stdout, checked.stdout
    assert f"{THRESHOLD + 5} points" in checked.stdout, checked.stdout
    assert "warning: budget alpha-accepted is over" in checked.stderr, said
    assert "labelled accepted-overrun" in checked.stderr, said
    assert workspace.ran() == ["alpha-size", "alpha-accepted"], workspace.ran()


def test_an_accepted_overrun_budget_beside_a_strict_one_over_still_fails_the_check(
    workspace: Workspace,
) -> None:
    """The label exempts only its own budget: a strict one over in the same file fails."""
    workspace.write("alpha/accepted", f"{THRESHOLD + 5}\n")
    workspace.measure("alpha", THRESHOLD + 5)

    checked = workspace.target("alpha", "budgets")

    said = checked.stdout + checked.stderr
    assert checked.returncode != 0, said
    assert "alpha-size" in checked.stdout and "alpha-accepted" in checked.stdout, said
    assert "this check fails" in checked.stderr, said
    assert "warning:" not in checked.stderr, said
    assert workspace.ran() == ["alpha-size", "alpha-accepted"], workspace.ran()


def test_an_accepted_overrun_budget_whose_measurement_errors_fails_the_check(
    workspace: Workspace,
) -> None:
    """A figure that could not be taken is never read as within, labelled or not."""
    workspace.write("alpha/accepted", "not-a-number\n")

    checked = workspace.target("alpha", "budgets")

    said = checked.stdout + checked.stderr
    assert checked.returncode != 0, said
    assert "accepted-overrun budgets errored" in said, said


def _path_without_jq(root: Path) -> str:
    """A `PATH` finding every command this host's own `PATH` finds, except `jq`.

    The budget scripts read the ids of the budgets over from the check's JSON report with
    `jq`, so a host without it is what makes that read fail; each other command is linked
    from the directory the real `PATH` would find it in first, so everything else the
    scripts and the check run is the real one.
    """
    linked = root / "path-without-jq"
    linked.mkdir()
    for directory in os.environ["PATH"].split(os.pathsep):
        if not os.path.isdir(directory):
            continue
        for entry in os.scandir(directory):
            target = linked / entry.name
            if entry.name == "jq" or os.path.lexists(target):
                continue
            if entry.is_file() and os.access(entry.path, os.X_OK):
                target.symlink_to(entry.path)
    return str(linked)


#: Each budget target, the file its lenient budget reads, that budget's id and its label.
LENIENT = (
    pytest.param("budgets", "accepted", "alpha-accepted", "accepted-overrun", id="budgets"),
    pytest.param("budgets-host", "variable", "alpha-variable", "host-variable", id="host"),
)


@pytest.mark.parametrize(("target", "file", "budget", "label"), LENIENT)
def test_an_over_budget_whose_id_cannot_be_read_still_warns_and_says_why(
    workspace: Workspace, tmp_path: Path, target: str, file: str, budget: str, label: str
) -> None:
    """With no `jq` to read the JSON report, the verdict stands and the cause is named."""
    workspace.write(f"alpha/{file}", f"{THRESHOLD + 5}\n")

    checked = workspace.target("alpha", target, PATH=_path_without_jq(tmp_path))

    said = checked.stdout + checked.stderr
    assert checked.returncode == 0, said
    assert budget in checked.stdout, checked.stdout
    assert f"{target}: warning: budget is over" in checked.stderr, said
    assert f"labelled {label}" in checked.stderr, said
    assert "could not be read from the check's JSON report" in checked.stderr, said
    assert "install jq" in checked.stderr, said


@pytest.mark.parametrize(("target", "file", "budget", "label"), LENIENT)
def test_a_target_with_nowhere_to_save_the_report_fails_saying_how_to_repair_it(
    workspace: Workspace, tmp_path: Path, target: str, file: str, budget: str, label: str
) -> None:
    """A temporary directory that is not there fails the target before any budget runs."""
    missing = tmp_path / "no-such-tmp"

    checked = workspace.target("alpha", target, TMPDIR=str(missing))

    said = checked.stdout + checked.stderr
    assert checked.returncode == 1, said
    assert "no temporary directory could be made for the check's JSON report" in said, said
    assert "make TMPDIR (or /tmp) a writable directory" in checked.stderr, said
    assert workspace.ran() == [], workspace.ran()


@pytest.mark.parametrize(("target", "file", "budget", "label"), LENIENT)
def test_a_report_that_cannot_be_removed_is_named_for_removal_by_hand(
    workspace: Workspace, tmp_path: Path, target: str, file: str, budget: str, label: str
) -> None:
    """The lenient budget locks the temporary directory its report was made in, so the
    report cannot be removed once the check is done: the target keeps its verdict and
    names the report for removal by hand."""
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    document = yaml.safe_load((workspace.root / "alpha" / "budgets.yaml").read_text("utf-8"))
    (lenient,) = [entry for entry in document["budgets"] if entry["id"] == budget]
    lenient["measure"] = "elapsed"
    lenient["unit"] = "seconds"
    lenient["command"] = ["sh", "-c", 'chmod 555 "$TMPDIR"']
    workspace.write("alpha/budgets.yaml", yaml.safe_dump(document))

    try:
        checked = workspace.target("alpha", target, TMPDIR=str(temporary))
        left = sorted(temporary.glob("tmp.*"))
    finally:
        temporary.chmod(0o755)

    said = checked.stdout + checked.stderr
    assert checked.returncode == 0, said
    assert budget in checked.stdout, said
    assert len(left) == 1, left
    assert f"{target}: the JSON report at {left[0]} could not be removed" in checked.stderr, said
    assert "remove that directory by hand" in checked.stderr, said
