"""Shell-level tests for session setup behavior."""

from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from published_tools import NPM_TOOLS, PUBLISHED_TOOLS, PYPI_TOOLS, PublishedTool
from waits import until

from orchestrator.root import REPO_ROOT

ADOPTED_ONEJUDGE_VERSION = (
    (REPO_ROOT / "config" / "onejudge.version").read_text(encoding="utf-8").strip()
)
ADOPTED_ONEHARNESS_VERSION = (
    (REPO_ROOT / "config" / "oneharness.version").read_text(encoding="utf-8").strip()
)
#: What the fake `python` these fixtures install answers `importlib.metadata.version`
#: with, per distribution — the published tools alongside oneharness, since session
#: setup now verifies every one of them as a distribution as well as a CLI.
ADOPTED_DISTRIBUTION_VERSIONS = {
    "oneharness-cli": ADOPTED_ONEHARNESS_VERSION,
    **{tool.distribution: tool.adopted_version for tool in PYPI_TOOLS},
}


def test_onejudge_dependency_pin_matches_authoritative_version() -> None:
    """DRIFT-GATE the executable SDK dependency against config/onejudge.version."""
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = pyproject["project"]["dependencies"]
    onejudge_specs = [
        dependency for dependency in dependencies if dependency.startswith("onejudge")
    ]

    assert len(onejudge_specs) == 1, (
        "pyproject.toml must declare exactly one exact onejudge dependency; "
        f"found {onejudge_specs!r}"
    )
    package, separator, pinned_version = onejudge_specs[0].partition("==")
    assert package == "onejudge" and separator and pinned_version, (
        "pyproject.toml must pin the onejudge distribution exactly as onejudge==<version>; "
        f"found {onejudge_specs[0]!r}"
    )
    assert pinned_version == ADOPTED_ONEJUDGE_VERSION, (
        f"pyproject.toml pins onejudge=={pinned_version}, but config/onejudge.version "
        f"declares {ADOPTED_ONEJUDGE_VERSION}"
    )


def test_oneharness_dependency_pin_matches_authoritative_version() -> None:
    """DRIFT-GATE the worktree-local CLI against config/oneharness.version."""
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = pyproject["project"]["dependencies"]
    specs = [item for item in dependencies if item.startswith("oneharness-cli")]

    assert specs == [f"oneharness-cli=={ADOPTED_ONEHARNESS_VERSION}"], (
        "pyproject.toml must pin oneharness-cli exactly to config/oneharness.version; "
        f"found {specs!r}"
    )


def _write_executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def _write_adopted_version_files(config_dir: Path) -> None:
    """Give a copied session-setup the same adopted-release declarations the real one reads.

    Copied rather than enumerated, so adopting a further tool needs no fixture edit.
    """
    config_dir.mkdir(parents=True, exist_ok=True)
    for declared in (REPO_ROOT / "config").glob("*.version"):
        (config_dir / declared.name).write_bytes(declared.read_bytes())


def _write_onejudge(path: Path, version: str) -> None:
    _write_executable(path, f"#!/bin/sh\nprintf 'onejudge {version}\\n'\n")


def _write_oneharness(path: Path, version: str) -> None:
    _write_executable(path, f"#!/bin/sh\nprintf 'oneharness {version}\\n'\n")


def _write_bun(path: Path, version: str = "1.2.3") -> None:
    _write_executable(path, f"#!/bin/sh\nprintf '{version}\\n'\n")


def _write_published_tool_clis(bin_dir: Path) -> None:
    """Install a stand-in for every PyPI tool session setup verifies as a CLI."""
    for tool in PYPI_TOOLS:
        _write_executable(
            bin_dir / tool.binary,
            f"#!/bin/sh\nprintf '{tool.binary} {tool.adopted_version}\\n'\n",
        )


def _fake_install_commands(tmp_path: Path) -> None:
    tools = tmp_path / "tools"
    _write_published_tool_clis(tmp_path / "pinned-tools")
    uv = tools / "uv"
    _write_executable(
        uv,
        """#!/bin/sh
printf '%s\n' "$*" >"$TEST_UV_ARGS"
if [ "${TEST_UV_FAIL:-0}" = 1 ]; then
  exit 1
fi
mkdir -p "$TEST_REPO/.venv/bin"
cp "$TEST_ONEJUDGE_BINARY" "$TEST_REPO/.venv/bin/onejudge"
cp "$TEST_ONEHARNESS_BINARY" "$TEST_REPO/.venv/bin/oneharness"
cp "$TEST_SDK_PYTHON" "$TEST_REPO/.venv/bin/python"
cp "$TEST_PUBLISHED_TOOL_DIR"/* "$TEST_REPO/.venv/bin/"
chmod +x "$TEST_REPO/.venv/bin/"*
""",
    )


def _setup_script(tmp_path: Path) -> Path:
    """A copy of `scripts/session-setup.sh`, in a checkout of the journey's own.

    The script provisions the checkout it sits in — a `uv sync` against it, its plan root —
    so a journey sourcing one of its steps sources this copy, never this checkout's own,
    whose toolchain every other worker's recipes read. It reads the adopted versions as
    it loads, so the copy carries them.
    """
    checkout = tmp_path / "checkout"
    script = checkout / "scripts" / "session-setup.sh"
    if not script.exists():
        script.parent.mkdir(parents=True)
        (checkout / "config").mkdir()
        _write_adopted_version_files(checkout / "config")
        script.write_text(
            (REPO_ROOT / "scripts" / "session-setup.sh").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    return script


def _run_project_install(tmp_path: Path, **extra_env: str) -> subprocess.CompletedProcess[str]:
    test_repo = tmp_path / "repo"
    (test_repo / "scripts").mkdir(parents=True)
    (test_repo / "config").mkdir()
    script = test_repo / "scripts" / "session-setup.sh"
    script.write_text(
        (REPO_ROOT / "scripts" / "session-setup.sh").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    _write_adopted_version_files(test_repo / "config")
    tools = tmp_path / "tools"
    env = {
        "HOME": str(tmp_path),
        "PATH": f"{tools}:/usr/bin:/bin",
        "TEST_REPO": str(test_repo),
        "TEST_UV_ARGS": str(tmp_path / "uv.args"),
        "TEST_PUBLISHED_TOOL_DIR": str(tmp_path / "pinned-tools"),
        **extra_env,
    }
    return subprocess.run(
        ["bash", "-c", 'source "$1"; install_project_dependencies', "test-install", str(script)],
        text=True,
        capture_output=True,
        env=env,
    )


def _run_bun_install(
    tmp_path: Path, *, with_npm: bool = True, **extra_env: str
) -> subprocess.CompletedProcess[str]:
    script = _setup_script(tmp_path)
    tools = tmp_path / "tools"
    npm = tools / "npm"
    if with_npm:
        _write_executable(
            npm,
            """#!/bin/sh
printf '%s\n' "$*" >"$TEST_NPM_ARGS"
if [ "${TEST_NPM_FAIL:-0}" = 1 ]; then
  exit 1
fi
mkdir -p "$HOME/.local/node/bin"
cp "$TEST_BUN_BINARY" "$HOME/.local/node/bin/bun"
chmod +x "$HOME/.local/node/bin/bun"
""",
        )
    env = {
        "HOME": str(tmp_path),
        "PATH": f"{tools}:/usr/bin:/bin",
        "TEST_NPM_ARGS": str(tmp_path / "npm.args"),
        **extra_env,
    }
    return subprocess.run(
        ["bash", "-c", 'source "$1"; install_bun', "test-install", str(script)],
        text=True,
        capture_output=True,
        env=env,
    )


#: Where the stand-in for `scripts/workspace-install.sh` records each call's arguments.
WORKSPACE_INSTALL_CALLS = "workspace-install.calls"


def _write_workspace_install_double(scripts: Path, tmp_path: Path) -> None:
    """Stand in for `scripts/workspace-install.sh`: record each call, fail on request."""
    _write_executable(
        scripts / "workspace-install.sh",
        f'#!/bin/sh\nprintf \'[%s]\\n\' "$*" >>"{tmp_path / WORKSPACE_INSTALL_CALLS}"\n'
        'if [ "${TEST_WORKSPACE_INSTALL_FAIL:-0}" = 1 ]; then\n'
        '  echo "workspace-install: install locked workspace dependencies and retry" >&2\n'
        "  exit 1\n"
        "fi\n",
    )


#: The scripts every full run of session setup sources beside its own: the timing record's
#: one writer, and the redaction rule that writer runs what it records through.
RECORD_SCRIPTS = ("setup-record.sh", "preserved-log.sh")
#: The scripts the two detached starts run, copied when a journey drives them for real.
DETACHED_START_SCRIPTS = ("host-sweep.sh", "repos-bootstrap.sh", "registered-checkouts.sh")
#: A justfile of the fixture's own for the two detached starts: the `sweep` the host sweep's
#: job runs is a stand-in echo, and `repos-bootstrap` runs the real script over the list
#: the journey names.
DETACHED_START_JUSTFILE = (
    "sweep:\n"
    '    @echo "stand-in sweep"\n'
    "repos-bootstrap *args:\n"
    "    @bash scripts/repos-bootstrap.sh {{args}}\n"
)


def _prepare_full_setup(  # noqa: PLR0913 - each is one way a journey shapes the fixture host
    tmp_path: Path,
    *,
    declared: Mapping[str, str | None] | None = None,
    real_workspace_install: bool = False,
    args: Sequence[str] = (),
    npm_reports: Mapping[str, str] | None = None,
    npm_programs: Mapping[str, str | None] | None = None,
    preinstalled: bool = True,
    detached_starts: bool = False,
    environment: Mapping[str, str] | None = None,
    **extra_env: str,
) -> tuple[list[str], dict[str, str]]:
    """The command and environment of a whole-script run on a fixture host.

    `preinstalled` puts the project environment's stand-ins in place before the run; a
    journey that turns it off installs them through the doubled `uv` instead (see
    `_write_installers`). `detached_starts` gives the fixture a justfile, the real `just`
    and the real scripts the two detached starts run, so both starts happen.
    """
    test_repo = tmp_path / "repo"
    scripts = test_repo / "scripts"
    config = test_repo / "config"
    scripts.mkdir(parents=True)
    config.mkdir()
    session_setup = scripts / "session-setup.sh"
    session_setup.write_text(
        (REPO_ROOT / "scripts" / "session-setup.sh").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    for script in RECORD_SCRIPTS:
        shutil.copy2(REPO_ROOT / "scripts" / script, scripts / script)
    if real_workspace_install:
        for script in ("workspace-install.sh", "preserved-log.sh", "install-lock.sh"):
            copied = scripts / script
            copied.write_text(
                (REPO_ROOT / "scripts" / script).read_text(encoding="utf-8"), encoding="utf-8"
            )
            copied.chmod(0o755)
    else:
        _write_workspace_install_double(scripts, tmp_path)
    path = "/usr/bin:/bin"
    # llmlint: ignore-block[shell_test_tiers_stay_split] The journeys that start both
    # detached jobs (the fast start's stderr, the redacted record, concurrent rotation)
    # each take about a second with no network, over the fixture's own cache home.
    if detached_starts:
        for script in DETACHED_START_SCRIPTS:
            shutil.copy2(REPO_ROOT / "scripts" / script, scripts / script)
        (test_repo / "justfile").write_text(DETACHED_START_JUSTFILE, encoding="utf-8")
        just = shutil.which("just")
        assert just is not None, "these journeys need `just` on PATH"
        just_bin = tmp_path / "just-bin"
        just_bin.mkdir(exist_ok=True)
        # A dangling link still occupies the name; this guard's behaviour is proven once, by
        # the session-setup regression over a repeated PATH directory holding one.
        if not ((just_bin / "just").is_symlink() or (just_bin / "just").exists()):
            (just_bin / "just").symlink_to(Path(just).resolve())
        path = f"{just_bin}:{path}"
    # llmlint: ignore-end[shell_test_tiers_stay_split]
    if (tmp_path / "tools").is_dir():
        path = f"{tmp_path / 'tools'}:{path}"
    _write_adopted_version_files(config)
    for name, adopted in (declared or {}).items():
        if adopted is None:
            (config / name).unlink()
        else:
            (config / name).write_text(adopted, encoding="utf-8")
    if preinstalled:
        _write_onejudge(test_repo / ".venv" / "bin" / "onejudge", ADOPTED_ONEJUDGE_VERSION)
        _write_sdk_python(test_repo / ".venv" / "bin" / "python", ADOPTED_ONEJUDGE_VERSION)
        _write_oneharness(test_repo / ".venv" / "bin" / "oneharness", ADOPTED_ONEHARNESS_VERSION)
        _write_published_tool_clis(test_repo / ".venv" / "bin")
    # The npm tools, where the locked Bun install puts them; a journey
    # restates one's version answer through `npm_reports`, or names its whole program —
    # `None` for one the install never put there — through `npm_programs`.
    for tool in NPM_TOOLS:
        reported = (npm_reports or {}).get(tool.binary, tool.adopted_version)
        program = (npm_programs or {}).get(
            tool.binary, f"#!/bin/sh\nprintf '{tool.binary} {reported}\\n'\n"
        )
        if program is not None:
            _write_executable(tool.executable(test_repo), program)
    return ["bash", str(session_setup), *args], {
        "HOME": str(tmp_path),
        "PATH": path,
        # Where a `uv tool install` the whole setup reaches would land: the journey's own.
        "UV_TOOL_DIR": str(tmp_path / "uv-tools"),
        "UV_TOOL_BIN_DIR": str(tmp_path / "uv-tool-bin"),
        **(environment or {}),
        **extra_env,
    }


def _run_full_setup_without_bun(  # noqa: PLR0913 - the fixture host's shape, forwarded
    tmp_path: Path,
    *,
    stdin: str | None = None,
    declared: Mapping[str, str | None] | None = None,
    real_workspace_install: bool = False,
    args: Sequence[str] = (),
    npm_reports: Mapping[str, str] | None = None,
    npm_programs: Mapping[str, str | None] | None = None,
    preinstalled: bool = True,
    detached_starts: bool = False,
    environment: Mapping[str, str] | None = None,
    **extra_env: str,
) -> subprocess.CompletedProcess[str]:
    """Run the whole script against a fixture host that has every tool but bun.

    `declared` restates one `config/<tool>.version` after the real ones are copied in:
    a string replaces its contents, and `None` removes the file outright. The locked
    workspace install is the repository's own script, which reaches the real Bun, so it
    is doubled like `uv` and `bun`: it records each call and fails on request.
    `real_workspace_install` copies in the real script and the two it sources instead,
    so it runs against whichever `bun` the fixture host puts first. `stdin` is what the
    hook would write; none is a hand run's empty input.
    """
    command, env = _prepare_full_setup(
        tmp_path,
        declared=declared,
        real_workspace_install=real_workspace_install,
        args=args,
        npm_reports=npm_reports,
        npm_programs=npm_programs,
        preinstalled=preinstalled,
        detached_starts=detached_starts,
        environment=environment,
        **extra_env,
    )
    if stdin is None:
        return subprocess.run(
            command, text=True, capture_output=True, stdin=subprocess.DEVNULL, env=env
        )
    return subprocess.run(command, text=True, capture_output=True, input=stdin, env=env)


def _write_sdk_python(
    path: Path,
    onejudge_version: str,
    oneharness_version: str = ADOPTED_ONEHARNESS_VERSION,
    distribution_versions: Mapping[str, str] | None = None,
) -> None:
    """Install a stand-in `python` answering every metadata query session setup makes.

    One branch per distribution, so a test can move one version without moving the
    rest; the default branch answers the `onejudge_sdk` import instead of metadata.
    """
    answers = {
        **ADOPTED_DISTRIBUTION_VERSIONS,
        "oneharness-cli": oneharness_version,
        **(distribution_versions or {}),
    }
    branches = "".join(
        f"*{distribution}*) printf '{version}\\n' ;; " for distribution, version in answers.items()
    )
    _write_executable(
        path,
        f"#!/bin/sh\ncase \"$*\" in {branches}*) printf '{onejudge_version}\\n' ;; esac\n",
    )


@pytest.mark.parametrize("retired", [None, *(tool.binary for tool in NPM_TOOLS)])
def test_project_install_syncs_a_compliant_venv_only_to_drop_a_command_npm_now_installs(
    tmp_path: Path, retired: str | None
) -> None:
    """A compliant venv needs no sync, unless it still holds a PyPI copy of an npm tool.

    Left there, that copy would answer a bare call ahead of the release `bun.lock` pins.
    """
    _fake_install_commands(tmp_path)
    binaries = tmp_path / "repo" / ".venv" / "bin"
    _write_onejudge(binaries / "onejudge", ADOPTED_ONEJUDGE_VERSION)
    _write_sdk_python(binaries / "python", ADOPTED_ONEJUDGE_VERSION)
    _write_oneharness(binaries / "oneharness", ADOPTED_ONEHARNESS_VERSION)
    _write_published_tool_clis(binaries)
    for tool, source in (
        ("TEST_ONEJUDGE_BINARY", "onejudge"),
        ("TEST_ONEHARNESS_BINARY", "oneharness"),
        ("TEST_SDK_PYTHON", "python"),
    ):
        shutil.copy2(binaries / source, tmp_path / tool)
    if retired is not None:
        _write_executable(binaries / retired, "#!/bin/sh\nexit 0\n")

    proc = _run_project_install(
        tmp_path,
        **{
            name: str(tmp_path / name)
            for name in ("TEST_ONEJUDGE_BINARY", "TEST_ONEHARNESS_BINARY", "TEST_SDK_PYTHON")
        },
    )

    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "uv.args").exists() is (retired is not None)


def test_project_install_syncs_pinned_tools_into_worktree_venv(tmp_path: Path) -> None:
    _fake_install_commands(tmp_path)
    replacement = tmp_path / f"onejudge-{ADOPTED_ONEJUDGE_VERSION}"
    sdk_python = tmp_path / "sdk-python"
    harness = tmp_path / "oneharness"
    _write_onejudge(replacement, ADOPTED_ONEJUDGE_VERSION)
    _write_sdk_python(sdk_python, ADOPTED_ONEJUDGE_VERSION)
    _write_oneharness(harness, ADOPTED_ONEHARNESS_VERSION)

    proc = _run_project_install(
        tmp_path,
        TEST_ONEJUDGE_BINARY=str(replacement),
        TEST_ONEHARNESS_BINARY=str(harness),
        TEST_SDK_PYTHON=str(sdk_python),
    )

    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "uv.args").read_text(encoding="utf-8").strip() == (
        f"sync --project {tmp_path}/repo"
    )


def test_project_install_fails_loudly_when_uv_is_unavailable(tmp_path: Path) -> None:
    proc = _run_project_install(tmp_path)

    assert proc.returncode == 1
    assert "cannot install required project dependencies: uv is not installed" in proc.stderr


def test_project_install_surfaces_uv_sync_failure(tmp_path: Path) -> None:
    _fake_install_commands(tmp_path)

    proc = _run_project_install(tmp_path, TEST_UV_FAIL="1")

    assert proc.returncode == 1
    assert (tmp_path / "uv.args").read_text(encoding="utf-8").strip() == (
        f"sync --project {tmp_path}/repo"
    )
    assert "project dependency sync failed" in proc.stderr
    assert (
        "required pinned onejudge, oneharness, and published-tool dependencies are unavailable"
        in proc.stderr
    )


def test_project_install_rejects_wrong_sdk_version(tmp_path: Path) -> None:
    _fake_install_commands(tmp_path)
    replacement = tmp_path / f"onejudge-{ADOPTED_ONEJUDGE_VERSION}"
    sdk_python = tmp_path / "sdk-python"
    harness = tmp_path / "oneharness"
    wrong_version = "99.99.99"  # never the adopted pin, so the mismatch is guaranteed
    _write_onejudge(replacement, ADOPTED_ONEJUDGE_VERSION)
    _write_sdk_python(sdk_python, wrong_version)
    _write_oneharness(harness, ADOPTED_ONEHARNESS_VERSION)

    proc = _run_project_install(
        tmp_path,
        TEST_ONEJUDGE_BINARY=str(replacement),
        TEST_ONEHARNESS_BINARY=str(harness),
        TEST_SDK_PYTHON=str(sdk_python),
    )

    assert proc.returncode == 1
    assert f"expected '{ADOPTED_ONEJUDGE_VERSION}', got '{wrong_version}'" in proc.stderr
    assert "required pinned onejudge, oneharness, and published-tool dependencies" in proc.stderr


def _run_project_install_with_real_pins(
    tmp_path: Path, **extra_env: str
) -> subprocess.CompletedProcess[str]:
    """Install with every adopted release compliant except what the caller staged."""
    onejudge = tmp_path / "onejudge"
    sdk_python = tmp_path / "sdk-python"
    harness = tmp_path / "oneharness"
    _write_onejudge(onejudge, ADOPTED_ONEJUDGE_VERSION)
    _write_oneharness(harness, ADOPTED_ONEHARNESS_VERSION)
    if not sdk_python.exists():
        _write_sdk_python(sdk_python, ADOPTED_ONEJUDGE_VERSION)
    return _run_project_install(
        tmp_path,
        TEST_ONEJUDGE_BINARY=str(onejudge),
        TEST_ONEHARNESS_BINARY=str(harness),
        TEST_SDK_PYTHON=str(sdk_python),
        **extra_env,
    )


def test_project_install_rejects_a_published_tool_left_at_a_stale_release(tmp_path: Path) -> None:
    """A CLI still on a previous release fails setup rather than passing unnoticed.

    These four tools are the published implementations this repository configures, so
    a venv holding a stale one is a working host quietly running different code —
    exactly the drift onejudge's own version check has always refused.
    """
    _fake_install_commands(tmp_path)
    stale = PUBLISHED_TOOLS[0]
    _write_executable(
        tmp_path / "pinned-tools" / stale.binary,
        f"#!/bin/sh\nprintf '{stale.binary} 99.99.99\\n'\n",
    )

    proc = _run_project_install_with_real_pins(tmp_path)

    assert proc.returncode == 1
    assert (
        f"{stale.binary} verification failed: expected '{stale.binary} {stale.adopted_version}', "
        f"got '{stale.binary} 99.99.99'"
    ) in proc.stderr
    assert "required pinned onejudge, oneharness, and published-tool dependencies" in proc.stderr


def test_project_install_rejects_a_published_tool_whose_distribution_drifted(
    tmp_path: Path,
) -> None:
    """The wheel and the console script it installs are checked separately.

    A distribution that no longer matches the CLI beside it means the venv holds two
    releases at once, which is a resolution failure rather than a stale binary.
    """
    _fake_install_commands(tmp_path)
    drifted = PUBLISHED_TOOLS[-1]
    sdk_python = tmp_path / "sdk-python"
    _write_sdk_python(
        sdk_python,
        ADOPTED_ONEJUDGE_VERSION,
        distribution_versions={drifted.distribution: "99.99.99"},
    )

    proc = _run_project_install_with_real_pins(tmp_path)

    assert proc.returncode == 1
    assert (
        f"{drifted.binary} distribution verification failed: "
        f"expected '{drifted.adopted_version}', got '99.99.99'"
    ) in proc.stderr


def test_full_setup_reports_every_published_tool_it_verified(tmp_path: Path) -> None:
    """The session log names each adopted release, so an operator can read the host."""
    result = _run_full_setup_without_bun(tmp_path)

    # Bun is deliberately absent from this fixture; the published tools still verified.
    assert result.returncode == 1
    for tool in PUBLISHED_TOOLS:
        assert f"ready ({tool.binary}: {tool.adopted_version} at " in result.stderr
    assert "releases are required" not in result.stderr
    assert (tmp_path / "repo" / ".plans" / "tasks").is_dir()
    assert (tmp_path / "repo" / ".plans" / "projects").is_dir()


@pytest.mark.parametrize("args", [(), ("--provision-only",)], ids=["session", "provision-only"])
@pytest.mark.parametrize("stale", NPM_TOOLS, ids=[tool.binary for tool in NPM_TOOLS])
def test_full_setup_refuses_an_npm_tool_reporting_another_release(
    tmp_path: Path, stale: PublishedTool, args: Sequence[str]
) -> None:
    """Each npm tool the locked Bun install left is held to its pin by name."""
    binary, adopted = stale.binary, stale.adopted_version

    result = _run_full_setup_without_bun(tmp_path, args=args, npm_reports={binary: "99.99.99"})

    assert result.returncode == 1
    assert (
        f"{binary} verification failed: expected '{binary} {adopted}', got '{binary} 99.99.99'"
    ) in result.stderr, result.stderr
    assert f"ready ({binary}:" not in result.stderr


@pytest.mark.parametrize(
    ("program", "said"),
    [(None, "installed from bun.lock"), ("#!/bin/sh\nexit 3\n", "could not report its version")],
    ids=["absent", "version-fails"],
)
@pytest.mark.parametrize("broken", NPM_TOOLS, ids=[tool.binary for tool in NPM_TOOLS])
def test_full_setup_refuses_an_npm_tool_it_cannot_ask_for_its_release(
    tmp_path: Path, broken: PublishedTool, program: str | None, said: str
) -> None:
    """An npm tool the install left absent, or that cannot answer, is refused by name."""
    binary = broken.binary

    result = _run_full_setup_without_bun(tmp_path, npm_programs={binary: program})

    assert result.returncode == 1
    assert f"{binary} verification failed: " in result.stderr, result.stderr
    assert said in result.stderr, result.stderr
    assert f"ready ({binary}:" not in result.stderr


@pytest.mark.parametrize(
    ("adopted", "reported"),
    [("0.2\n", "0.2"), ("v0.2.2\n", "v0.2.2"), (None, "")],
    ids=["not-semver", "tagged", "absent"],
)
def test_full_setup_refuses_a_published_tool_without_one_adopted_release(
    tmp_path: Path, adopted: str | None, reported: str
) -> None:
    """An undeclared or unreadable pin aborts setup by name before anything is installed.

    The version file is the pin, so a host that could not read one has no adopted
    release to hold its CLI to — provisioning on anyway would install whatever
    `uv sync` resolved and then verify it against nothing.
    """
    undeclared = PUBLISHED_TOOLS[0]

    result = _run_full_setup_without_bun(tmp_path, declared={undeclared.version_file: adopted})

    assert result.returncode == 1
    assert (
        f"invalid adopted {undeclared.binary} version in "
        f"{tmp_path / 'repo' / 'config' / undeclared.version_file}: '{reported}'"
    ) in result.stderr
    # Aborting means aborting: no tool is verified and no provisioning is attempted.
    assert "ready (" not in result.stderr


def test_install_bun_skips_invocable_binary(tmp_path: Path) -> None:
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")

    proc = _run_bun_install(tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert not (tmp_path / "npm.args").exists()


def test_install_bun_installs_with_npm_and_verifies_binary(tmp_path: Path) -> None:
    replacement = tmp_path / "bun-current"
    _write_bun(replacement)

    proc = _run_bun_install(tmp_path, TEST_BUN_BINARY=str(replacement))

    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "npm.args").read_text(encoding="utf-8").strip() == "install -g bun"
    version = subprocess.run(
        [tmp_path / ".local" / "node" / "bin" / "bun", "--version"],
        text=True,
        capture_output=True,
        check=True,
    )
    assert version.stdout.strip() == "1.2.3"


def test_install_bun_failure_is_required(tmp_path: Path) -> None:
    proc = _run_bun_install(tmp_path, TEST_NPM_FAIL="1")

    assert proc.returncode == 1
    assert (tmp_path / "npm.args").read_text(encoding="utf-8").strip() == "install -g bun"
    assert "bun npm install failed" in proc.stderr


def test_install_bun_fails_loudly_when_npm_is_unavailable(tmp_path: Path) -> None:
    proc = _run_bun_install(tmp_path, with_npm=False)

    assert proc.returncode == 1
    assert "cannot install required bun: npm is not installed" in proc.stderr


def test_install_bun_rejects_unusable_binary_after_npm_succeeds(tmp_path: Path) -> None:
    replacement = tmp_path / "broken-bun"
    _write_executable(replacement, "#!/bin/sh\nexit 1\n")

    proc = _run_bun_install(tmp_path, TEST_BUN_BINARY=str(replacement))

    assert proc.returncode == 1
    assert "could not report its version" in proc.stderr
    assert "required bun is unavailable after npm install" in proc.stderr


def test_full_setup_reports_missing_bun_and_returns_failure(tmp_path: Path) -> None:
    proc = _run_full_setup_without_bun(tmp_path)

    assert proc.returncode == 1
    assert "cannot install required bun: npm is not installed" in proc.stderr
    assert "bun is required — the oneharness sdk-check gate will fail" in proc.stderr
    # With no Bun there is nothing to install the workspace with, so it is not attempted.
    assert not (tmp_path / WORKSPACE_INSTALL_CALLS).exists()


def test_full_setup_installs_the_locked_workspace_once_bun_is_ready(tmp_path: Path) -> None:
    """Setup is what provisions `node_modules`: one plain, non-forced locked install."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")

    proc = _run_full_setup_without_bun(tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / WORKSPACE_INSTALL_CALLS).read_text(encoding="utf-8").splitlines() == ["[]"]


def test_full_setup_fails_when_the_locked_workspace_install_fails(tmp_path: Path) -> None:
    """No Nx target runs without `node_modules`, so a failed install fails the session's setup."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")

    proc = _run_full_setup_without_bun(tmp_path, TEST_WORKSPACE_INSTALL_FAIL="1")

    assert proc.returncode == 1
    assert "workspace-install: install locked workspace dependencies and retry" in proc.stderr
    assert "the locked workspace install failed — no Nx target can run" in proc.stderr
    # The steps after it still ran: a failed install is reported, not an abort.
    assert "ready (onejudge: " in proc.stderr


def test_full_setup_reports_the_real_installers_failure_and_carries_on(tmp_path: Path) -> None:
    """The real `scripts/workspace-install.sh`, over a Bun whose install fails, fails setup
    with the installer's own diagnostic and Bun's output, and the later steps still run."""
    _write_executable(
        tmp_path / ".local" / "node" / "bin" / "bun",
        "#!/bin/sh\n"
        'if [ "$1" = install ]; then\n'
        '  echo "error: lockfile had changes, but lockfile is frozen" >&2\n'
        "  exit 1\n"
        "fi\n"
        "printf '1.2.3\\n'\n",
    )

    proc = _run_full_setup_without_bun(tmp_path, real_workspace_install=True)

    assert proc.returncode == 1, proc.stderr
    assert "error: lockfile had changes, but lockfile is frozen" in proc.stderr
    assert "workspace-install: install locked workspace dependencies and retry" in proc.stderr
    assert "the locked workspace install failed — no Nx target can run" in proc.stderr
    assert "ready (onejudge: " in proc.stderr
    # Nothing but the fixture's own npm tool stand-ins: the failed install
    # wrote no package.
    assert [path.name for path in (tmp_path / "repo" / "node_modules").iterdir()] == [".bin"]


def _write_plan_store_document(repo: Path, absolute_root: Path) -> None:
    """A `onetaskgraph.yaml` whose `local-md` roots take each spelling the setup must read:
    relative, nested, quoted, absolute and commented, beside a source that has no root and
    a top-level key after the `sources:` block whose `root` is no source's."""
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "onetaskgraph.yaml").write_text(
        "# A header comment.\n"
        "default_sources: [authoring]\n"
        "sources:\n"
        "  authoring:\n"
        "    plugin: local-md\n"
        "    config:\n"
        "      root: .plans\n"
        "  runs:\n"
        "    plugin: local-md\n"
        "    config:\n"
        "      # A comment inside the source.\n"
        '      root: ".follow-ups/runs"  # trailing comment\n'
        "  elsewhere:\n"
        "    plugin: 'local-md'\n"
        "    config:\n"
        f"      root: {absolute_root}\n"
        "  board:\n"
        "    plugin: github-projects\n"
        "    config:\n"
        "      owner: someone\n"
        "cache:\n"
        "  root: not-a-plan-root\n",
        encoding="utf-8",
    )


def test_provision_only_installs_the_checkouts_toolchain_and_nothing_about_the_host(
    tmp_path: Path,
) -> None:
    """The mode the pre-push hook runs in a publication worktree: this checkout's `.venv`
    and `node_modules`, the plan store's configured roots its gate budgets read, and none
    of the session's host steps."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")
    repo = tmp_path / "repo"
    _write_plan_store_document(repo, tmp_path / "absolute-root")

    proc = _run_full_setup_without_bun(tmp_path, args=("--provision-only",))

    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / WORKSPACE_INSTALL_CALLS).read_text(encoding="utf-8").splitlines() == ["[]"]
    assert "host sweep" not in proc.stderr
    assert "sibling checkout bootstrap" not in proc.stderr
    assert (repo / ".plans" / "tasks").is_dir()
    assert (repo / ".follow-ups" / "runs").is_dir()
    assert (tmp_path / "absolute-root").is_dir()
    assert not (repo / "not-a-plan-root").exists()


def test_setup_creates_the_tracked_private_local_roots_in_a_fresh_checkout(tmp_path: Path) -> None:
    """The actual tracked document provisions both private drafting roots before any read."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "onetaskgraph.yaml").write_text(
        (REPO_ROOT / "onetaskgraph.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    assert not (repo / ".plans").exists()
    assert not (repo / ".follow-ups" / "runs").exists()

    proc = _run_full_setup_without_bun(tmp_path, args=("--provision-only",))

    assert proc.returncode == 0, proc.stderr
    assert (repo / ".plans").is_dir()
    assert (repo / ".follow-ups" / "runs").is_dir()


def test_setup_fails_naming_a_configured_plan_root_it_cannot_create(tmp_path: Path) -> None:
    """A root the store will refuse every read for is a provisioning failure, said by name."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where a directory must go\n", encoding="utf-8")
    _write_plan_store_document(tmp_path / "repo", blocker / "root")

    proc = _run_full_setup_without_bun(tmp_path, args=("--provision-only",))

    assert proc.returncode == 1
    assert (
        f"plan roots: {blocker / 'root'}, a local-md root onetaskgraph.yaml configures,"
        " could not be created"
    ) in proc.stderr


def test_provision_only_fails_when_the_locked_workspace_install_fails(tmp_path: Path) -> None:
    """A publication gate with no `node_modules` cannot run, so the hook is told so."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")

    proc = _run_full_setup_without_bun(
        tmp_path, args=("--provision-only",), TEST_WORKSPACE_INSTALL_FAIL="1"
    )

    assert proc.returncode == 1
    assert "the locked workspace install failed — no Nx target can run" in proc.stderr


def test_setup_refuses_an_argument_it_does_not_take_and_installs_nothing(tmp_path: Path) -> None:
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")

    proc = _run_full_setup_without_bun(tmp_path, args=("--provision",))

    assert proc.returncode == 2
    assert "unknown argument '--provision'" in proc.stderr
    assert "--provision-only" in proc.stderr
    assert not (tmp_path / WORKSPACE_INSTALL_CALLS).exists()


def test_ensure_codex_exposes_asdf_install_on_stable_worker_path(tmp_path: Path) -> None:
    script = _setup_script(tmp_path)
    asdf_bin = tmp_path / ".asdf" / "installs" / "nodejs" / "26.5.0" / "bin"
    codex = asdf_bin / "codex"
    _write_executable(codex, "#!/bin/sh\nprintf 'subscription codex\\n'\n")

    proc = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; ensure_codex; PATH="$HOME/.local/bin:/usr/bin:/bin" codex',
            "test-ensure-codex",
            str(script),
        ],
        text=True,
        capture_output=True,
        env={
            "HOME": str(tmp_path),
            "PATH": f"{asdf_bin}:/usr/bin:/bin",
        },
    )

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "subscription codex\n"
    assert (tmp_path / ".local" / "bin" / "codex").resolve() == codex


def test_ensure_codex_exposes_new_npm_install_on_stable_worker_path(tmp_path: Path) -> None:
    script = _setup_script(tmp_path)
    tools = tmp_path / "tools"
    npm = tools / "npm"
    installed_codex = tools / "codex"
    _write_executable(
        npm,
        """#!/bin/sh
 printf '#!/bin/sh\nprintf "npm subscription codex\\\\n"\n' >"$(dirname "$0")/codex"
 chmod +x "$(dirname "$0")/codex"
""",
    )

    proc = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; ensure_codex; PATH="$HOME/.local/bin:/usr/bin:/bin" codex',
            "test-install-codex",
            str(script),
        ],
        text=True,
        capture_output=True,
        env={"HOME": str(tmp_path), "PATH": f"{tools}:/usr/bin:/bin"},
    )

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "npm subscription codex\n"
    assert (tmp_path / ".local" / "bin" / "codex").resolve() == installed_codex


def test_expose_codex_logs_stable_path_failure_without_blocking(tmp_path: Path) -> None:
    script = _setup_script(tmp_path)
    local_path_blocker = tmp_path / ".local"
    local_path_blocker.write_text("not a directory", encoding="utf-8")

    proc = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; expose_codex /asdf/bin/codex',
            "test-expose-codex-failure",
            str(script),
        ],
        text=True,
        capture_output=True,
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
    )

    assert proc.returncode == 0
    assert f"could not expose /asdf/bin/codex at {tmp_path}/.local/bin/codex" in proc.stderr


def test_persist_session_env_writes_worker_sandbox_environment_once(tmp_path: Path) -> None:
    env_file = tmp_path / "claude-env"
    script = _setup_script(tmp_path)
    for live_path in ("/usr/bin:/bin", f"{tmp_path}/.local/node/bin:/usr/bin:/bin"):
        proc = subprocess.run(
            [
                "bash",
                "-c",
                'source "$1"; persist_session_env',
                "test-persist-session-env",
                str(script),
            ],
            text=True,
            capture_output=True,
            env={
                "HOME": str(tmp_path),
                "PATH": live_path,
                "CLAUDE_ENV_FILE": str(env_file),
            },
        )
        assert proc.returncode == 0, proc.stderr

    lines = env_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("export PATH=")
    assert f"{tmp_path}/.local/node/bin" in lines[0]


@pytest.mark.parametrize(("installed", "overridden"), [(True, False), (False, False), (True, True)])
def test_the_gh_usage_shim_goes_ahead_of_the_real_gh_on_a_sessions_path(
    tmp_path: Path, installed: bool, overridden: bool
) -> None:
    """Once `just github-usage-install` has written the shim, every agent session's persisted
    PATH names its directory — `ONEVCS_USAGE_SHIM_DIR` when exported — ahead of
    `~/.local/bin`, where this host's real `gh` lives; a host without it gets no such entry."""
    default = tmp_path / ".local" / "share" / "onevcs" / "shim"
    shim_directory = tmp_path / "custom-shim" if overridden else default
    if installed:
        shim_directory.mkdir(parents=True)
        (shim_directory / "gh").write_text("#!/bin/sh\n", encoding="utf-8")
    env_file = tmp_path / "claude-env"
    environment = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "CLAUDE_ENV_FILE": str(env_file)}
    if overridden:
        environment["ONEVCS_USAGE_SHIM_DIR"] = str(shim_directory)

    proc = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; persist_session_env',
            "test-shim",
            str(_setup_script(tmp_path)),
        ],
        text=True,
        capture_output=True,
        env=environment,
    )

    assert proc.returncode == 0, proc.stderr
    (line,) = env_file.read_text(encoding="utf-8").splitlines()
    entries = shlex.split(line.removeprefix("export PATH="))[0].split(":")
    assert (str(shim_directory) in entries) is installed, entries
    assert str(default) not in entries or not overridden, entries
    if installed:
        assert entries.index(str(shim_directory)) < entries.index(f"{tmp_path}/.local/bin")


@pytest.mark.parametrize("identity_directory", [".claude-alt2", ".claude-alt3", ".claude-alt4"])
def test_persist_session_env_creates_the_first_sessions_absent_parent(
    tmp_path: Path, identity_directory: str
) -> None:
    """The state a freshly authenticated config directory is in on its first session.

    Claude Code names `<config-dir>/session-env/<session-id>/sessionstart-hook-0.sh`,
    and on that first session neither directory exists yet, so the appends used to
    fail with a raw shell redirect error and the session lost its toolchain PATH.
    """
    env_file = (
        tmp_path / identity_directory / "session-env" / "a-session-id" / "sessionstart-hook-0.sh"
    )

    proc = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; persist_session_env',
            "test-persist",
            str(_setup_script(tmp_path)),
        ],
        text=True,
        capture_output=True,
        env={
            "HOME": str(tmp_path),
            "PATH": f"{tmp_path}/.local/node/bin:/usr/bin:/bin",
            "CLAUDE_ENV_FILE": str(env_file),
        },
    )

    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == "", "the absent parent must not leak a raw shell redirect error"
    lines = env_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("export PATH=")
    assert f"{tmp_path}/.local/node/bin" in lines[0]


def test_persist_session_env_reports_an_unwritable_env_file_without_shell_noise(
    tmp_path: Path,
) -> None:
    """Persistence stays optional: an append it cannot make is this script's own log."""
    # A directory in the file's place is unwritable regardless of privilege, and
    # `mkdir -p` on its parent still succeeds, so this reaches the append itself.
    env_file = tmp_path / "session-env" / "a-session-id" / "sessionstart-hook-0.sh"
    env_file.mkdir(parents=True)

    proc = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; persist_session_env; echo "rc=$?"',
            "test-persist",
            str(_setup_script(tmp_path)),
        ],
        text=True,
        capture_output=True,
        env={
            "HOME": str(tmp_path),
            "PATH": f"{tmp_path}/.local/node/bin:/usr/bin:/bin",
            "CLAUDE_ENV_FILE": str(env_file),
        },
    )

    assert proc.stdout == "rc=0\n", proc.stderr
    assert "No such file or directory" not in proc.stderr
    assert "Is a directory" not in proc.stderr
    assert (
        f"session-setup: cannot persist the session environment: {env_file} is not writable"
        in proc.stderr
    )
    assert list(env_file.iterdir()) == []


def test_persist_session_env_reports_a_parent_it_cannot_create(tmp_path: Path) -> None:
    """Creating the parent is best effort; failing to must not fail session setup."""
    # A regular file where `session-env` belongs makes `mkdir -p` fail for any uid.
    (tmp_path / "session-env").write_text("not a directory", encoding="utf-8")
    env_file = tmp_path / "session-env" / "a-session-id" / "sessionstart-hook-0.sh"

    proc = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; persist_session_env; echo "rc=$?"',
            "test-persist",
            str(_setup_script(tmp_path)),
        ],
        text=True,
        capture_output=True,
        env={
            "HOME": str(tmp_path),
            "PATH": f"{tmp_path}/.local/node/bin:/usr/bin:/bin",
            "CLAUDE_ENV_FILE": str(env_file),
        },
    )

    assert proc.stdout == "rc=0\n", proc.stderr
    assert (
        "session-setup: cannot persist the session environment: "
        f"{env_file.parent} could not be created" in proc.stderr
    )
    assert not env_file.exists()


def test_persist_session_env_adds_nothing_when_path_was_already_saved(tmp_path: Path) -> None:
    env_file = tmp_path / "claude-env"
    saved_path = f"{tmp_path}/.local/node/bin:/usr/bin:/bin"
    env_file.write_text(f"export PATH={saved_path}\n", encoding="utf-8")
    script = _setup_script(tmp_path)

    proc = subprocess.run(
        ["bash", "-c", 'source "$1"; persist_session_env', "test-persist", str(script)],
        text=True,
        capture_output=True,
        env={
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin",
            "CLAUDE_ENV_FILE": str(env_file),
        },
    )

    assert proc.returncode == 0, proc.stderr
    assert env_file.read_text(encoding="utf-8").splitlines() == [f"export PATH={saved_path}"]


# The timing record: `scripts/setup-record.sh` writes it, and every journey below reads it
# back from the fixture host's own `$HOME/.cache`, never this host's.

#: One record line: the fields every writer opens with, then the event's own.
RECORD_LINE = re.compile(
    r"^(?P<time>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z) pid=(?P<pid>\d+)"
    r" entry=(?P<entry>\S+) session=(?P<session>\S+) checkout=(?P<checkout>.+?)"
    r" event=(?P<event>\S+)(?: (?P<rest>.*))?$"
)
#: Every step a full session start records, in the order it runs them.
SESSION_STEPS = (
    "ensure_just",
    "install_project_dependencies",
    "create_plan_root",
    "host_sweep",
    "install_bun",
    "install_workspace_dependencies",
    "ensure_codex",
    "ensure_codex_gate",
    "persist_session_env",
    "verify_onejudge",
    "verify_oneharness",
    "verify_published_tools",
    "warm_schema_cache",
    "report_npm_tools",
    "verify_bun",
    "repos_bootstrap",
)
#: The steps `--provision-only` runs, in order.
PROVISION_ONLY_STEPS = (
    "ensure_just",
    "install_project_dependencies",
    "create_plan_root",
    "install_bun",
    "install_workspace_dependencies",
    "report_npm_tools",
)
#: The variables the record's cap and the slow-start threshold are lowered through.
RECORD_CAP = "ORCHESTRATOR_SETUP_RECORD_CAP_BYTES"
SLOW_SECONDS = "ORCHESTRATOR_SETUP_SLOW_SECONDS"
#: What the SessionStart hook writes on setup's stdin.
HOOK_INPUT = (
    '{"session_id":"4f1c-hook-session","transcript_path":"/x.jsonl","cwd":"/x",'
    '"hook_event_name":"SessionStart","source":"resume"}'
)


@dataclass(frozen=True)
class RecordLine:
    """One parsed line of the timing record."""

    time: datetime
    pid: int
    entry: str
    session: str
    checkout: str
    event: str
    fields: dict[str, str]

    @classmethod
    def parse(cls, text: str) -> RecordLine:
        match = RECORD_LINE.match(text)
        assert match is not None, f"not a whole record line: {text!r}"
        fields: dict[str, str] = {}
        words = (match.group("rest") or "").split(" ")
        for index, word in enumerate(words):
            if not word:
                continue
            key, _, value = word.partition("=")
            if key == "line":
                # Free text from here on: what a detached start printed.
                fields[key] = " ".join([value, *words[index + 1 :]])
                break
            fields[key] = value
        return cls(
            time=datetime.strptime(match.group("time"), "%Y-%m-%dT%H:%M:%S.%fZ").replace(
                tzinfo=UTC
            ),
            pid=int(match.group("pid")),
            entry=match.group("entry"),
            session=match.group("session"),
            checkout=match.group("checkout"),
            event=match.group("event"),
            fields=fields,
        )

    def started(self) -> datetime:
        return datetime.strptime(self.fields["started"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(
            tzinfo=UTC
        )

    def seconds(self, key: str = "seconds") -> float:
        return float(self.fields[key])


def _record_dir(home: Path) -> Path:
    return home / ".cache" / "ai-orchestrator" / "session-setup"


def _record(home: Path, name: str = "timing.log") -> list[RecordLine]:
    path = _record_dir(home) / name
    if not path.exists():
        return []
    return [RecordLine.parse(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _setup_lines(lines: list[RecordLine]) -> list[RecordLine]:
    """The lines session setup itself wrote, not those of the jobs it started."""
    return [line for line in lines if line.entry in {"session-start", "provision-only", "manual"}]


def _steps(lines: list[RecordLine]) -> list[str]:
    return [line.fields["step"] for line in lines if line.event == "step"]


def _statuses(lines: list[RecordLine]) -> list[tuple[str, str]]:
    return [(line.fields["step"], line.fields["status"]) for line in lines if line.event == "step"]


def _write_installers(tmp_path: Path) -> None:
    """`uv` and `npm` doubled at their PATH boundary, as real installs would land.

    `uv sync` sleeps `TEST_UV_DELAY` seconds and then puts the project environment's
    stand-ins in place, exiting 1 afterwards when `TEST_UV_FAIL_AFTER_INSTALL` is set: a
    sync that failed after installing. `npm install -g bun` sleeps `TEST_NPM_DELAY` and
    installs a stand-in Bun; any other install (codex) is refused, as an offline npm would.
    """
    staged = tmp_path / "staged-venv"
    _write_onejudge(staged / "onejudge", ADOPTED_ONEJUDGE_VERSION)
    _write_sdk_python(staged / "python", ADOPTED_ONEJUDGE_VERSION)
    _write_oneharness(staged / "oneharness", ADOPTED_ONEHARNESS_VERSION)
    _write_published_tool_clis(staged)
    _write_bun(tmp_path / "staged-bun")
    tools = tmp_path / "tools"
    _write_executable(
        tools / "uv",
        "#!/bin/sh\n"
        '[ "$1" = sync ] || exit 1\n'
        'sleep "${TEST_UV_DELAY:-0}"\n'
        f'mkdir -p "{tmp_path}/repo/.venv/bin"\n'
        f'cp "{staged}"/* "{tmp_path}/repo/.venv/bin/"\n'
        '[ -z "${TEST_UV_FAIL_AFTER_INSTALL:-}" ] || exit 1\n',
    )
    _write_executable(
        tools / "npm",
        "#!/bin/sh\n"
        '[ "$*" = "install -g bun" ] || exit 1\n'
        'sleep "${TEST_NPM_DELAY:-0}"\n'
        'mkdir -p "$HOME/.local/node/bin"\n'
        f'cp "{tmp_path / "staged-bun"}" "$HOME/.local/node/bin/bun"\n',
    )


def _await_jobs(home: Path, count: int) -> list[RecordLine]:
    """Until `count` detached jobs have written their `job-end`; the record then."""

    def ended() -> int:
        return sum(1 for line in _record(home) if line.event == "job-end")

    until(
        f"{count} detached job(s) to record their ending",
        lambda: ended() >= count,
        seconds=60,
        state=lambda: f"{ended()} ended",
    )
    return _record(home)


def test_a_hand_run_records_a_manual_entry_with_no_session(tmp_path: Path) -> None:
    """With no hook input the record says a person ran it, and names no session."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")

    proc = _run_full_setup_without_bun(tmp_path)

    assert proc.returncode == 0, proc.stderr
    lines = _record(tmp_path)
    assert lines[0].event == "begin" and lines[-1].event == "end", lines
    assert {(line.entry, line.session, line.pid) for line in lines} == {
        ("manual", "-", lines[0].pid)
    }
    assert lines[0].checkout == str(tmp_path / "repo")
    assert lines[0].fields["source"] == "-"
    assert re.fullmatch(r"[\d.]+,[\d.]+,[\d.]+", lines[0].fields["load"]), lines[0]
    assert lines[0].fields["live"] == "-"
    # No `just` on this fixture host, so the two detached starts are skipped, by name.
    assert _steps(lines) == list(SESSION_STEPS)
    skipped = [line.fields["step"] for line in lines if line.fields.get("status") == "skipped"]
    assert skipped == ["host_sweep", "repos_bootstrap"]
    assert lines[-1].fields["exit"] == "0"


def test_the_hooks_input_names_the_session_and_its_source(tmp_path: Path) -> None:
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")

    proc = _run_full_setup_without_bun(tmp_path, stdin=HOOK_INPUT)

    assert proc.returncode == 0, proc.stderr
    lines = _record(tmp_path)
    assert {(line.entry, line.session) for line in lines} == {
        ("session-start", "4f1c-hook-session")
    }
    assert lines[0].fields["source"] == "resume"


@pytest.mark.parametrize(
    "hook_input",
    [
        '{"session_id":"two words","hook_event_name":"SessionEnd","source":"Resume"}',
        '{"session_id":"a\\"quote","hook_event_name":"SessionStart ","source":"res ume"}',
    ],
    ids=["spaced-and-capitalized", "quoted-and-padded"],
)
def test_hook_values_in_another_shape_are_not_recorded(tmp_path: Path, hook_input: str) -> None:
    """A session, source or event in any shape the record does not take is read as absent."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")

    proc = _run_full_setup_without_bun(tmp_path, stdin=hook_input)

    assert proc.returncode == 0, proc.stderr
    begin = _record(tmp_path)[0]
    assert (begin.entry, begin.session, begin.fields["source"]) == ("manual", "-", "-")


def test_stdin_left_open_never_stalls_setup(tmp_path: Path) -> None:
    """A caller that leaves stdin open and writes nothing costs setup a bounded wait, and
    the run records itself as a hand run."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")
    command, environment = _prepare_full_setup(tmp_path)
    with (tmp_path / "stderr").open("w", encoding="utf-8") as stderr:
        started = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=stderr,
            env=environment,
        )
        try:
            status = started.wait(timeout=60)
        finally:
            assert started.stdin is not None
            started.stdin.close()
            started.wait(timeout=60)

    assert status == 0, (tmp_path / "stderr").read_text(encoding="utf-8")
    lines = _record(tmp_path)
    assert (lines[0].entry, lines[-1].event) == ("manual", "end"), lines


def _normalized_stderr(proc: subprocess.CompletedProcess[str], root: Path) -> list[str]:
    return proc.stderr.replace(str(root), "<root>").splitlines()


@pytest.mark.parametrize("blocked", ["directory", "record", "relative"])
def test_an_unwritable_record_costs_one_line_and_changes_nothing_else(
    tmp_path: Path, blocked: str
) -> None:
    """A record directory that cannot be made, a record that cannot be appended to, or a
    relative cache home is one stderr line naming it, and every step runs to the same exit
    status as the same run with a writable record."""
    writable, unwritable = tmp_path / "writable", tmp_path / "unwritable"
    for root in (writable, unwritable):
        _write_bun(root / ".local" / "node" / "bin" / "bun")
    blocker = _record_dir(unwritable)
    environment: dict[str, str] = {}
    match blocked:
        case "directory":
            blocker.parent.mkdir(parents=True)
            blocker.write_text("a file where the record's directory goes\n", encoding="utf-8")
            reason = f"cannot create {blocker}; make it a directory this user can write"
        case "record":
            blocker = _record_dir(unwritable) / "timing.log"
            blocker.mkdir(parents=True)
            reason = f"cannot append to {blocker}; make it a file this user can write"
        case _:
            environment["XDG_CACHE_HOME"] = "relative/cache"
            reason = (
                "the cache home 'relative/cache' is relative; export XDG_CACHE_HOME as an"
                " absolute path, or unset it beside an absolute HOME"
            )

    recorded = _run_full_setup_without_bun(writable, TEST_WORKSPACE_INSTALL_FAIL="1")
    refused = _run_full_setup_without_bun(
        unwritable, environment=environment, TEST_WORKSPACE_INSTALL_FAIL="1"
    )

    said = [line for line in refused.stderr.splitlines() if "timing record" in line]
    assert said == [f"session-setup: timing record not written: {reason}; carrying on"]
    others = [
        line for line in _normalized_stderr(refused, unwritable) if "timing record" not in line
    ]
    assert others == _normalized_stderr(recorded, writable)
    assert refused.returncode == recorded.returncode == 1
    for root in (writable, unwritable):
        assert (root / WORKSPACE_INSTALL_CALLS).exists()
    assert not (_record_dir(unwritable) / "timing.log").is_file()
    assert not Path("relative").exists()


def test_a_record_at_its_cap_is_rotated_and_the_run_opens_a_fresh_one(tmp_path: Path) -> None:
    """At or over the cap the record moves to `.1`, replacing the older one, and this
    invocation's lines open a new `timing.log`."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")
    record = _record_dir(tmp_path)
    record.mkdir(parents=True)
    full = "2026-01-01T00:00:00.000Z pid=1 entry=manual session=- checkout=/x event=end\n" * 30
    (record / "timing.log").write_text(full, encoding="utf-8")
    (record / "timing.log.1").write_text("an older rotation\n", encoding="utf-8")

    proc = _run_full_setup_without_bun(tmp_path, environment={RECORD_CAP: str(len(full))})

    assert proc.returncode == 0, proc.stderr
    assert (record / "timing.log.1").read_text(encoding="utf-8") == full
    lines = _record(tmp_path)
    assert lines[0].event == "begin" and lines[-1].event == "end"
    assert {line.pid for line in lines} == {lines[0].pid}
    assert sorted(path.name for path in record.iterdir() if path.name.startswith("timing.log")) == [
        "timing.log",
        "timing.log.1",
    ]


@pytest.mark.parametrize("cap", ["0", "18446744073709551615"])
def test_a_cap_that_is_no_positive_byte_count_is_the_default(tmp_path: Path, cap: str) -> None:
    """An override that is not a positive byte count bash can hold is ignored: a cap of 0,
    which every record is at, and one past 64 bits, which bash wraps to -1, would each
    rotate at every start, and a small record is not rotated."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")
    record = _record_dir(tmp_path)
    record.mkdir(parents=True)
    kept = "2026-01-01T00:00:00.000Z pid=1 entry=manual session=- checkout=/x event=end\n"
    (record / "timing.log").write_text(kept, encoding="utf-8")

    proc = _run_full_setup_without_bun(tmp_path, environment={RECORD_CAP: cap})

    assert proc.returncode == 0, proc.stderr
    assert (record / "timing.log").read_text(encoding="utf-8").startswith(kept)
    assert not (record / "timing.log.1").exists()


@pytest.mark.parametrize("blocked", ["lock", "rotation"])
def test_a_record_that_cannot_be_rotated_is_said_once_and_still_written(
    tmp_path: Path, blocked: str
) -> None:
    """A lock that cannot be opened, or an older rotation that cannot be replaced, is one
    stderr line saying the record grows past its cap; the run's lines are still appended."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")
    record = _record_dir(tmp_path)
    record.mkdir(parents=True)
    full = "2026-01-01T00:00:00.000Z pid=1 entry=manual session=- checkout=/x event=end\n" * 30
    (record / "timing.log").write_text(full, encoding="utf-8")
    if blocked == "lock":
        (record / "timing.lock").mkdir()
        reason = (
            f"cannot open {record / 'timing.lock'}, so {record / 'timing.log'} grows past its"
            " cap; make the lock a file this user can write"
        )
    else:
        (record / "timing.log.1" / "kept").mkdir(parents=True)
        reason = (
            f"cannot replace {record / 'timing.log.1'}, so {record / 'timing.log'} grows past"
            " its cap; make it a file this user can replace, or remove it"
        )

    proc = _run_full_setup_without_bun(tmp_path, environment={RECORD_CAP: str(len(full))})

    assert proc.returncode == 0, proc.stderr
    said = [line for line in proc.stderr.splitlines() if "timing record" in line]
    assert said == [f"session-setup: timing record not rotated: {reason}; carrying on"]
    assert (record / "timing.log").read_text(encoding="utf-8").startswith(full)
    lines = _record(tmp_path)[30:]
    assert (lines[0].event, lines[-1].event) == ("begin", "end"), lines


def test_delayed_steps_are_timed_and_the_longest_is_named_slowest(tmp_path: Path) -> None:
    """A delay injected at the `uv` and `npm` boundaries is recorded on its own step, and a
    run over the slow-start threshold names that step in its one `slow start` line."""
    _write_installers(tmp_path)

    proc = _run_full_setup_without_bun(
        tmp_path,
        preinstalled=False,
        TEST_UV_DELAY="1.2",
        TEST_NPM_DELAY="0.4",
        environment={SLOW_SECONDS: "0.75"},
    )

    assert proc.returncode == 0, proc.stderr
    lines = _record(tmp_path)
    begin, end = lines[0], lines[-1]
    steps = {line.fields["step"]: line for line in lines if line.event == "step"}
    assert steps["install_project_dependencies"].seconds() >= 1.2
    assert steps["install_bun"].seconds() >= 0.4
    for name in ("install_project_dependencies", "install_bun"):
        assert begin.time <= steps[name].started() <= end.time, steps[name]
    assert end.fields["slowest"] == "install_project_dependencies"
    assert end.seconds("slowest_seconds") >= 1.2
    slow = [line for line in proc.stderr.splitlines() if "slow start" in line]
    assert len(slow) == 1, proc.stderr
    assert re.fullmatch(
        r"session-setup: slow start: [\d.]+s, most of it in install_project_dependencies"
        rf" \([\d.]+s\); per-step timings in {re.escape(str(_record_dir(tmp_path)))}/timing\.log",
        slow[0],
    ), slow


def test_a_failing_step_is_recorded_and_the_steps_after_it_still_run(tmp_path: Path) -> None:
    """A sync that fails is its step's status; every later step is recorded as on a run
    where it succeeded, the end line carries the script's own exit, and an unwritable
    record changes neither the steps run nor that exit."""
    runs: dict[str, tuple[Path, subprocess.CompletedProcess[str]]] = {}
    for name, sync_fails, record_blocked in (
        ("succeeding", False, False),
        ("failing", True, False),
        ("failing-unwritable", True, True),
    ):
        root = tmp_path / name
        _write_installers(root)
        if record_blocked:
            _record_dir(root).parent.mkdir(parents=True)
            _record_dir(root).write_text("", encoding="utf-8")
        extra = {"TEST_UV_FAIL_AFTER_INSTALL": "1"} if sync_fails else {}
        runs[name] = (
            root,
            _run_full_setup_without_bun(root, preinstalled=False, environment=extra),
        )

    _, succeeded = runs["succeeding"]
    failed_root, failed = runs["failing"]
    blocked_root, blocked = runs["failing-unwritable"]
    assert succeeded.returncode == 0, succeeded.stderr
    assert failed.returncode == 1, failed.stderr
    succeeded_lines = _record(tmp_path / "succeeding")
    failed_lines = _record(failed_root)
    steps = {line.fields["step"]: line for line in failed_lines if line.event == "step"}
    assert steps["install_project_dependencies"].fields["status"] == "1"
    assert steps["install_project_dependencies"].seconds() >= 0
    after = list(SESSION_STEPS).index("install_project_dependencies") + 1
    assert _statuses(failed_lines)[after:] == _statuses(succeeded_lines)[after:]
    assert failed_lines[-1].fields["exit"] == str(failed.returncode)
    # Without a record, the same later steps say the same things and the exit is the same.
    assert blocked.returncode == failed.returncode
    assert [
        line for line in _normalized_stderr(blocked, blocked_root) if "timing record" not in line
    ] == _normalized_stderr(failed, failed_root)
    assert _record(blocked_root) == []


def _with_sibling_list(tmp_path: Path, *paths: str) -> dict[str, str]:
    listing = tmp_path / "checkouts"
    listing.write_text("".join(f"{path}\n" for path in paths), encoding="utf-8")
    return {"ORCHESTRATOR_REPOS_BOOTSTRAP_CHECKOUTS": str(listing)}


def _is_subsequence(wanted: list[str], lines: list[str]) -> bool:
    remaining = iter(lines)
    return all(any(line.startswith(prefix) for line in remaining) for prefix in wanted)


def test_a_fast_starts_stderr_is_what_setup_always_printed(tmp_path: Path) -> None:
    """Every line a fast start printed before the record existed is still there, in order —
    the readiness lines, the host sweep's and the sibling summary — and nothing the record
    adds is."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")

    proc = _run_full_setup_without_bun(
        tmp_path,
        detached_starts=True,
        # A threshold in no shape of seconds is the default ten, which a fast start is under.
        environment={
            SLOW_SECONDS: "soon",
            **_with_sibling_list(tmp_path, str(tmp_path / "absent-sibling")),
        },
    )

    assert proc.returncode == 0, proc.stderr
    stderr = proc.stderr.splitlines()
    wanted = [
        "host-sweep: started job ",
        "session-setup: ready (onejudge: ",
        *(f"session-setup: ready ({tool.binary}: " for tool in PYPI_TOOLS),
        *(f"session-setup: ready ({tool.binary}: " for tool in NPM_TOOLS),
        "repos-bootstrap: memo ",
        f"  skip       not on this host     {tmp_path / 'absent-sibling'}",
        "repos-bootstrap: 0 started, 0 running, 0 stale, 0 unchanged, 1 skipped, 0 refused,"
        " 0 failed",
    ]
    assert _is_subsequence(wanted, stderr), proc.stderr
    assert not [line for line in stderr if "slow start" in line or "event=" in line], proc.stderr
    lines = _await_jobs(tmp_path, 1)
    found = [line for line in lines if line.event == "found"]
    assert [line.fields["step"] for line in found if line.fields["step"] == "host_sweep"] == [
        "host_sweep"
    ]
    assert found[0].fields["line"].startswith("host-sweep: started job ")


def test_a_credential_a_detached_start_echoes_is_recorded_redacted(tmp_path: Path) -> None:
    """What a detached start prints reaches stderr as it is, and the record holds a
    credential in it only as its redacted name."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")
    secret = "s3cr3t-value-for-the-record"
    echoed = tmp_path / secret
    # A path a record line cannot hold whole: an escape byte, and longer than a line. It
    # is rooted outside `tmp_path`, whose length varies with the host's temporary root,
    # so its run of `a`s always falls inside the cut line rather than past its end.
    unruly = Path("/") / ("a" * 200) / ("b" * 200) / "esc\x1b[31mape"

    proc = _run_full_setup_without_bun(
        tmp_path,
        detached_starts=True,
        environment={
            "STAND_IN_API_TOKEN": secret,
            **_with_sibling_list(tmp_path, str(echoed), str(unruly)),
        },
    )

    assert proc.returncode == 0, proc.stderr
    assert str(echoed) in proc.stderr
    _await_jobs(tmp_path, 1)
    text = (_record_dir(tmp_path) / "timing.log").read_text(encoding="utf-8")
    assert secret not in text
    redacted = [
        line
        for line in _record(tmp_path)
        if line.event == "found" and "<redacted:STAND_IN_API_TOKEN>" in line.fields["line"]
    ]
    assert [line.fields["step"] for line in redacted] == ["repos_bootstrap"], text
    # The unruly path reached stderr as printed, and the record as one whole line: its
    # escape byte a space and the line cut at the longest a record line is.
    assert str(unruly) in proc.stderr
    raw = (_record_dir(tmp_path) / "timing.log").read_bytes().splitlines(keepends=True)
    assert all(len(line) <= LINE_BYTES for line in raw)
    assert not any(re.search(rb"[\x00-\x09\x0b-\x1f\x7f]", line) for line in raw)
    # Found by the start of its long segment rather than all of it: a longer temporary
    # root moves where the cut falls, and the cut may land inside that segment.
    cut = [line for line in raw if b"/" + b"a" * 20 in line]
    assert [len(line) for line in cut] == [LINE_BYTES], cut


#: How many session starts the concurrent-rotation journey runs at once.
CONCURRENT_STARTS = 4
#: The lowered cap that journey rotates at: far above every line those starts and their
#: jobs write together, so the new file never reaches it again.
CONCURRENT_CAP = 256 * 1024
#: The in-flight allowance: each setup's lines and each job's, at the longest a line is.
LINE_BYTES = 512


def test_concurrent_starts_rotate_the_record_once_and_lose_no_line(tmp_path: Path) -> None:
    """Several starts at once over a record just under a lowered cap, with the host sweep's
    detached job appending too, cross the cap once: two files, every line whole and within
    the bound, and every invocation's lines each present exactly once."""
    _write_bun(tmp_path / ".local" / "node" / "bin" / "bun")
    record = _record_dir(tmp_path)
    record.mkdir(parents=True)
    filler = "2026-01-01T00:00:00.000Z pid=1 entry=manual session=- checkout=/x event=end\n"
    prefill = filler * ((CONCURRENT_CAP - 64) // len(filler))
    (record / "timing.log").write_text(prefill, encoding="utf-8")
    command, environment = _prepare_full_setup(
        tmp_path,
        detached_starts=True,
        environment={**_with_sibling_list(tmp_path), RECORD_CAP: str(CONCURRENT_CAP)},
    )
    starts = [
        subprocess.Popen(
            command,
            text=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment,
        )
        for _ in range(CONCURRENT_STARTS)
    ]
    outcomes = [start.communicate(timeout=120) for start in starts]
    assert all(start.returncode == 0 for start in starts), outcomes
    _await_jobs(tmp_path, 1)

    files = sorted(path.name for path in record.iterdir() if path.name.startswith("timing.log"))
    assert files == ["timing.log", "timing.log.1"]
    rotated = (record / "timing.log.1").read_text(encoding="utf-8")
    assert rotated.startswith(prefill)
    allowance = (CONCURRENT_STARTS * (len(SESSION_STEPS) + 10) + 2) * LINE_BYTES
    lines = []
    # Oldest file first: stamps are to the millisecond, so a start's `begin` in the rotated
    # file and its first `step` in the new one can tie, and the stable sort below keeps them
    # in the order they were read.
    for name in reversed(files):
        assert (record / name).stat().st_size <= CONCURRENT_CAP + allowance
        lines += [line for line in _record(tmp_path, name) if line.pid != 1]
    setups = {start.pid for start in starts}
    for pid in setups:
        own = sorted((line for line in lines if line.pid == pid), key=lambda line: line.time)
        events = [line.event for line in own]
        assert events[0] == "begin" and events[-1] == "end", events
        assert events.count("begin") == events.count("end") == 1, events
        assert _steps(own) == list(SESSION_STEPS), _steps(own)
    jobs = [line for line in lines if line.entry == "host-sweep"]
    assert [line.event for line in jobs] == ["job-start", "job-end"], jobs
    assert int(jobs[0].fields["parent"]) in setups
    texts = [f"{line.pid} {line.time} {line.event} {line.fields}" for line in lines]
    assert len(texts) == len(set(texts))
