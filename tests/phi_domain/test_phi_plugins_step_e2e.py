"""`just bootstrap`'s plugin step, `just phi-plugins`, driven through the real recipe.

The step installs oneanonymizer's `presidio` and `stanford` plugins into the one plugin
directory `scripts/phi-sealed-env.sh`'s path helper names: unless exported, the gitignored
`.oneanonymizer-plugins` in the canonical checkout onevcs resolves for this repository.
Only `oneanonymizer` is doubled, at its binary on `PATH`, recording the argv and plugin
directory each call sees; the recipe, its script, the helper it sources, git and onevcs
are real. The canonical checkout is a scratch one registered in a scratch `ONEVCS_HOME`,
and the step runs from a git worktree of a clone of it, as a dispatch does. The plugins
themselves are installed for real by `tests/phi_domain_real`, which loads their models.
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

#: The doubled `oneanonymizer`: records each call's argv, plugin directory and whether that
#: directory existed to `$DOUBLE_RECORD`. `plugins install` builds one environment
#: directory per plugin inside the plugin directory, without creating it, and `plugins
#: check` passes only where both exist. With `$DOUBLE_FAIL` set an install fails with the
#: refusal the real CLI prints for a directory it may not write — which names no plugin.
DOUBLE = """
import json, os, sys
directory = os.environ.get("ONEANONYMIZER_PLUGINS_DATA_DIR")
with open(os.environ["DOUBLE_RECORD"], "a", encoding="utf-8") as record:
    record.write(json.dumps({
        "argv": sys.argv[1:],
        "plugins_dir": directory,
        "existed": bool(directory) and os.path.isdir(directory),
    }) + "\\n")
match sys.argv[1:3]:
    case ["plugins", "install"]:
        if os.environ.get("DOUBLE_FAIL"):
            print("Permission denied (os error 13)", file=sys.stderr)
            sys.exit(2)
        for name in sys.argv[3:]:
            os.makedirs(os.path.join(directory, name), exist_ok=True)
            print(json.dumps({"name": name, "installed": True}))
    case ["plugins", "check"]:
        for name in ("presidio", "stanford"):
            if not os.path.isdir(os.path.join(directory, name)):
                print(f"plugin {name} environment missing; run "
                      f"oneanonymizer plugins install {name}")
                sys.exit(2)
            print(json.dumps({"name": name, "installed": True}))
"""

#: The files the recipe runs, copied from this checkout into the scratch canonical one.
STEP_FILES = ("justfile", "scripts/phi-plugins.sh", "scripts/phi-sealed-env.sh")
#: The installed onevcs, from the pinned wheel in this checkout's `.venv`.
ONEVCS = REPO_ROOT / ".venv" / "bin" / "onevcs"


class Host(NamedTuple):
    """A scratch onevcs registry, its canonical checkout, and a worktree of a clone of it."""

    onevcs_home: Path
    canonical: Path
    worktree: Path

    @property
    def plugins(self) -> Path:
        return self.canonical / ".oneanonymizer-plugins"


def _git(*arguments: str, cwd: Path) -> None:
    subprocess.run(
        ["git", "-c", "user.name=phi", "-c", "user.email=phi@example.invalid", *arguments],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def host(tmp_path: Path) -> Host:
    """The canonical checkout registered with onevcs, and a worktree of a clone of it."""
    onevcs_home = tmp_path / "onevcs"
    onevcs_home.mkdir()
    origin = tmp_path / "origin.git"
    _git("init", "-q", "--bare", str(origin), cwd=tmp_path)
    canonical = tmp_path / "canonical"
    _git("init", "-q", "-b", "main", str(canonical), cwd=tmp_path)
    for name in STEP_FILES:
        (canonical / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / name, canonical / name)
    _git("add", "-A", cwd=canonical)
    _git("commit", "-qm", "the step", cwd=canonical)
    _git("remote", "add", "origin", str(origin), cwd=canonical)
    _git("push", "-q", "origin", "main", cwd=canonical)
    # llmlint: ignore[shell_test_tiers_stay_split] This project's ordinary target already drives the installed onevcs in a scratch ONEVCS_HOME (phi_launch's real `just repos-apply`); `test-host` is the tier for this host's own installed plugins, which nothing here reads.  # noqa: E501 - a directive is one line
    registered = subprocess.run(
        [str(ONEVCS), "register", str(canonical)],
        env={**os.environ, "ONEVCS_HOME": str(onevcs_home)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert registered.returncode == 0, registered.stderr
    clone = tmp_path / "clone"
    _git("clone", "-q", str(canonical), str(clone), cwd=tmp_path)
    worktree = tmp_path / "worktree"
    _git("worktree", "add", "-q", "-b", "work", str(worktree), cwd=clone)
    return Host(onevcs_home, canonical.resolve(), worktree)


class Stepped(NamedTuple):
    """One run of the step, and every call the doubled `oneanonymizer` recorded."""

    ran: subprocess.CompletedProcess[str]
    # llmlint: ignore[modern_domain_modeling] Each call is the double's own JSON line, read back for its two keys; a typed copy would restate the double's shape beside it.  # noqa: E501 - a directive is one line
    calls: list[dict[str, object]]


def _environment(tmp_path: Path, onevcs_home: Path | None, **extra: str) -> dict[str, str]:
    """The step's environment: the doubled `oneanonymizer` first on `PATH`, then the real
    `onevcs`, `just`, git and jq, reading the registry under ``onevcs_home``."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "double.py").write_text(DOUBLE, encoding="utf-8")
    double = bin_dir / "oneanonymizer"
    double.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{bin_dir / "double.py"}" "$@"\n')
    double.chmod(0o755)
    if not (bin_dir / "onevcs").exists():
        (bin_dir / "onevcs").symlink_to(ONEVCS)
    just = shutil.which("just")
    assert just is not None, "just is installed: the step is a recipe"
    if not (bin_dir / "just").exists():
        (bin_dir / "just").symlink_to(just)
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("ONEANONYMIZER_", "DOUBLE_"))
    }
    env.update(
        PATH=f"{bin_dir}:/usr/bin:/bin",
        DOUBLE_RECORD=str(tmp_path / "calls.jsonl"),
        ONEVCS_HOME=str(onevcs_home if onevcs_home is not None else tmp_path / "no-registry"),
    )
    env.update(extra)
    return env


def _helper(cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """The path helper sourced from ``cwd``'s own checkout, printing the directory it names."""
    return subprocess.run(
        [
            "bash",
            "-c",
            ". scripts/phi-sealed-env.sh && export_phi_plugins_dir && "
            'printf %s "$ONEANONYMIZER_PLUGINS_DATA_DIR"',
        ],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _step(tmp_path: Path, cwd: Path, onevcs_home: Path | None, **extra: str) -> Stepped:
    """One run of the real recipe from ``cwd``, and the calls the double recorded."""
    env = _environment(tmp_path, onevcs_home, **extra)
    record = Path(env["DOUBLE_RECORD"])
    record.unlink(missing_ok=True)
    ran = subprocess.run(
        ["just", "--justfile", str(cwd / "justfile"), "phi-plugins"],
        cwd=cwd,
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


def test_the_helper_names_the_canonical_checkouts_directory_from_a_worktree_of_a_clone(
    tmp_path: Path, host: Host
) -> None:
    """Unset, the variable is resolved through onevcs to the canonical checkout, never to
    the worktree or the clone the helper runs in."""
    named = _helper(host.worktree, _environment(tmp_path, host.onevcs_home))
    assert named.returncode == 0, named.stderr
    assert named.stdout == str(host.plugins)
    assert not Path(named.stdout).is_relative_to(host.worktree)


def test_the_helper_keeps_an_exported_directory(tmp_path: Path, host: Host) -> None:
    chosen = str(tmp_path / "chosen")
    named = _helper(
        host.worktree,
        _environment(tmp_path, host.onevcs_home, ONEANONYMIZER_PLUGINS_DATA_DIR=chosen),
    )
    assert named.returncode == 0, named.stderr
    assert named.stdout == chosen


def test_the_helper_exits_2_naming_the_variable_where_onevcs_cannot_resolve_the_checkout(
    tmp_path: Path, host: Host
) -> None:
    """A registry that does not hold this repository names no canonical checkout."""
    empty = tmp_path / "empty-registry"
    empty.mkdir()
    named = _helper(host.worktree, _environment(tmp_path, empty))
    assert named.returncode == 2, named.stderr
    assert named.stdout == ""
    assert "onevcs could not resolve" in named.stderr, named.stderr
    assert "export ONEANONYMIZER_PLUGINS_DATA_DIR" in named.stderr, named.stderr


def test_the_step_installs_both_plugins_into_the_canonical_checkout_creating_the_directory(
    tmp_path: Path, host: Host
) -> None:
    assert not host.plugins.exists()
    ran, calls = _step(tmp_path, host.worktree, host.onevcs_home)
    assert ran.returncode == 0, ran.stderr
    directory = str(host.plugins)
    assert calls == [
        {"argv": ["plugins", "check"], "plugins_dir": directory, "existed": True},
        {
            "argv": ["plugins", "install", "presidio", "stanford"],
            "plugins_dir": directory,
            "existed": True,
        },
    ]
    assert sorted(path.name for path in host.plugins.iterdir()) == ["presidio", "stanford"]
    assert not (host.worktree / ".oneanonymizer-plugins").exists()


def test_a_second_run_installs_nothing_where_both_plugins_are_healthy(
    tmp_path: Path, host: Host
) -> None:
    first = _step(tmp_path, host.worktree, host.onevcs_home)
    assert first.ran.returncode == 0, first.ran.stderr
    ran, calls = _step(tmp_path, host.worktree, host.onevcs_home)
    assert ran.returncode == 0, ran.stderr
    assert [call["argv"] for call in calls] == [["plugins", "check"]]
    assert "nothing installed" in ran.stderr, ran.stderr


def test_the_step_reports_not_ready_where_the_canonical_checkout_is_unresolved(
    tmp_path: Path, host: Host
) -> None:
    ran, calls = _step(tmp_path, host.worktree, None)
    assert ran.returncode == 0, ran.stderr
    assert calls == []
    assert "ONEANONYMIZER_PLUGINS_DATA_DIR" in ran.stderr, ran.stderr

    assert "not ready for the phi domain" in ran.stderr, ran.stderr
    assert "presidio stanford" in ran.stderr, ran.stderr
    assert "plugin directory could not be resolved" in ran.stderr, ran.stderr


def test_a_relative_exported_directory_fails_the_step_before_installing(
    tmp_path: Path, host: Host
) -> None:
    ran, calls = _step(
        tmp_path, host.worktree, host.onevcs_home, ONEANONYMIZER_PLUGINS_DATA_DIR="plugins"
    )
    assert ran.returncode != 0
    assert calls == []
    assert "not an absolute path" in ran.stderr, ran.stderr


def test_the_step_installs_into_the_directory_an_exported_value_names(
    tmp_path: Path, host: Host
) -> None:
    chosen = str(tmp_path / "plugins")
    ran, calls = _step(
        tmp_path, host.worktree, host.onevcs_home, ONEANONYMIZER_PLUGINS_DATA_DIR=chosen
    )
    assert ran.returncode == 0, ran.stderr
    assert [(call["argv"], call["plugins_dir"]) for call in calls] == [
        (["plugins", "check"], chosen),
        (["plugins", "install", "presidio", "stanford"], chosen),
    ]
    assert not host.plugins.exists()


def test_a_failing_install_fails_the_step_naming_the_plugins(tmp_path: Path, host: Host) -> None:
    host.plugins.mkdir()
    ran, calls = _step(tmp_path, host.worktree, host.onevcs_home, DOUBLE_FAIL="1")
    assert ran.returncode != 0
    assert [call["argv"] for call in calls] == [
        ["plugins", "check"],
        ["plugins", "install", "presidio", "stanford"],
        ["plugins", "check"],
    ]
    assert "plugins presidio stanford" in ran.stderr, ran.stderr
    assert "plugin presidio environment missing" in ran.stderr, ran.stderr
    assert str(host.plugins) in ran.stderr and "just bootstrap" in ran.stderr, ran.stderr


def test_the_helper_exits_2_where_its_checkout_has_no_origin(tmp_path: Path, host: Host) -> None:
    _git("remote", "remove", "origin", cwd=host.worktree)
    named = _helper(host.worktree, _environment(tmp_path, host.onevcs_home))
    assert named.returncode == 2, named.stderr
    assert "no readable git origin" in named.stderr, named.stderr
    assert "export ONEANONYMIZER_PLUGINS_DATA_DIR" in named.stderr, named.stderr


def test_the_helper_exits_2_where_the_canonical_checkout_is_gone(
    tmp_path: Path, host: Host
) -> None:
    """A registry still naming a canonical checkout that is no longer there names no
    plugin directory inside it: onevcs refuses to resolve it."""
    # Named by the identity's own origin, as an execution clone's is, not by the path of
    # the checkout that is about to go.
    _git("remote", "set-url", "origin", str(tmp_path / "origin.git"), cwd=host.worktree)
    host.canonical.rename(tmp_path / "moved-away")
    named = _helper(host.worktree, _environment(tmp_path, host.onevcs_home))
    assert named.returncode == 2, named.stderr
    assert "onevcs could not resolve" in named.stderr, named.stderr
    assert str(host.canonical) in named.stderr, named.stderr
    assert "export ONEANONYMIZER_PLUGINS_DATA_DIR" in named.stderr, named.stderr


def test_the_helper_exits_2_where_onevcs_names_no_absolute_publication_checkout(
    tmp_path: Path, host: Host
) -> None:
    """An answer naming no absolute checkout is refused rather than read as a path."""
    env = _environment(tmp_path, host.onevcs_home)
    stand_in = tmp_path / "bin" / "onevcs"
    stand_in.unlink()
    stand_in.write_text('#!/bin/sh\necho \'{"publication_checkout": "relative"}\'\n')
    stand_in.chmod(0o755)
    named = _helper(host.worktree, env)
    assert named.returncode == 2, named.stderr
    assert "no absolute publication checkout" in named.stderr, named.stderr


def test_the_helper_falls_back_to_the_checkouts_own_onevcs_and_fails_without_one(
    tmp_path: Path, host: Host
) -> None:
    """With no onevcs on `PATH`, the checkout's own `.venv/bin` copy resolves it; with
    neither, the helper exits 2 naming session setup and the variable."""
    env = _environment(tmp_path, host.onevcs_home)
    (tmp_path / "bin" / "onevcs").unlink()
    # just may live beside onevcs on a provisioned host; the helper only needs git and jq.
    env["PATH"] = "/usr/bin:/bin"
    missing = _helper(host.worktree, env)
    assert missing.returncode == 2, missing.stderr
    assert "onevcs is not installed" in missing.stderr, missing.stderr
    assert "export ONEANONYMIZER_PLUGINS_DATA_DIR" in missing.stderr, missing.stderr
    venv_bin = host.worktree / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "onevcs").symlink_to(ONEVCS)
    named = _helper(host.worktree, env)
    assert named.returncode == 0, named.stderr
    assert named.stdout == str(host.plugins)


def test_the_step_fails_naming_the_directory_it_could_not_create(
    tmp_path: Path, host: Host
) -> None:
    blocker = tmp_path / "a-file"
    blocker.write_text("not a directory", encoding="utf-8")
    chosen = str(blocker / "plugins")
    ran, calls = _step(
        tmp_path, host.worktree, host.onevcs_home, ONEANONYMIZER_PLUGINS_DATA_DIR=chosen
    )
    assert ran.returncode != 0
    assert calls == []
    assert f"the plugin directory {chosen} could not be created" in ran.stderr, ran.stderr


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
    assert [call["argv"] for call in calls] == [
        ["plugins", "check"],
        ["plugins", "install", "presidio", "stanford"],
    ]


def test_the_step_fails_naming_session_setup_when_no_cli_is_installed(tmp_path: Path) -> None:
    ran, calls = _run_copied(_copied_checkout(tmp_path, with_venv=False), tmp_path)
    assert ran.returncode != 0
    assert calls == []
    assert "oneanonymizer is not installed" in ran.stderr, ran.stderr
    assert "scripts/session-setup.sh" in ran.stderr, ran.stderr


@pytest.mark.parametrize("exported", [False, True], ids=["unexported", "exported-as-the-host's"])
def test_a_host_without_its_plugin_directory_is_reported_not_ready_and_the_step_completes(
    tmp_path: Path, host: Host, exported: bool
) -> None:
    """The `phi` domain is optional: where the host's own directory does not exist and the
    installer is refused creating it, the step — and so `just bootstrap` — still completes,
    saying the host is not ready for `phi` and naming the missing directory. A dispatch
    exports the host's own directory, which is the same host directory."""
    directory = str(host.plugins)
    assert not host.plugins.exists()
    extra = {"ONEANONYMIZER_PLUGINS_DATA_DIR": directory} if exported else {}
    ran, calls = _step(tmp_path, host.worktree, host.onevcs_home, DOUBLE_FAIL="1", **extra)
    assert ran.returncode == 0, ran.stderr
    assert [call["argv"] for call in calls] == [
        ["plugins", "check"],
        ["plugins", "install", "presidio", "stanford"],
    ]
    assert all(call["plugins_dir"] == directory for call in calls)
    assert "this host is not ready for the phi domain" in ran.stderr, ran.stderr
    assert f"plugin directory {directory} was absent" in ran.stderr, ran.stderr
    assert "just phi-plugins" in ran.stderr, ran.stderr


def test_an_exported_directory_installs_without_a_canonical_registry(
    tmp_path: Path, host: Host
) -> None:
    """An explicit directory must work independently of the canonical registry."""
    chosen = str(tmp_path / "plugins")
    ran, calls = _step(tmp_path, host.worktree, None, ONEANONYMIZER_PLUGINS_DATA_DIR=chosen)
    assert ran.returncode == 0, ran.stderr
    assert [call["argv"] for call in calls] == [
        ["plugins", "check"],
        ["plugins", "install", "presidio", "stanford"],
    ]
    assert all(call["plugins_dir"] == chosen for call in calls)


def test_a_failed_install_into_an_absent_custom_directory_still_fails(
    tmp_path: Path, host: Host
) -> None:
    chosen = tmp_path / "custom-plugins"
    assert not chosen.exists()
    ran, calls = _step(
        tmp_path,
        host.worktree,
        host.onevcs_home,
        ONEANONYMIZER_PLUGINS_DATA_DIR=str(chosen),
        DOUBLE_FAIL="1",
    )
    assert ran.returncode != 0
    assert [call["argv"] for call in calls] == [
        ["plugins", "check"],
        ["plugins", "install", "presidio", "stanford"],
        ["plugins", "check"],
    ]
    assert all(call["plugins_dir"] == str(chosen) for call in calls)
    assert "not ready" not in ran.stderr, ran.stderr
    assert f"{chosen} failed (exit 2)" in ran.stderr, ran.stderr
    assert "plugins presidio stanford" in ran.stderr, ran.stderr


def test_an_uncreatable_canonical_directory_reports_the_host_not_ready(
    tmp_path: Path, host: Host
) -> None:
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("a file", encoding="utf-8")
    host.plugins.symlink_to(blocker / "plugins")
    ran, calls = _step(tmp_path, host.worktree, host.onevcs_home)
    assert ran.returncode == 0, ran.stderr
    assert calls == []
    assert "not ready for the phi domain" in ran.stderr, ran.stderr
    assert str(host.plugins) in ran.stderr, ran.stderr
    assert "presidio stanford" in ran.stderr, ran.stderr
    assert "could not be created" in ran.stderr, ran.stderr


def test_a_failing_install_into_the_hosts_existing_directory_still_fails_the_step(
    tmp_path: Path, host: Host
) -> None:
    """An exported canonical directory is still the host's, and repairs must fail loudly."""
    host.plugins.mkdir()
    ran, calls = _step(
        tmp_path,
        host.worktree,
        host.onevcs_home,
        ONEANONYMIZER_PLUGINS_DATA_DIR=str(host.plugins),
        DOUBLE_FAIL="1",
    )
    assert ran.returncode != 0
    assert [call["argv"] for call in calls] == [
        ["plugins", "check"],
        ["plugins", "install", "presidio", "stanford"],
        ["plugins", "check"],
    ]
    assert all(call["plugins_dir"] == str(host.plugins) for call in calls)
    assert "not ready" not in ran.stderr, ran.stderr
    assert f"{host.plugins} failed (exit 2)" in ran.stderr, ran.stderr
