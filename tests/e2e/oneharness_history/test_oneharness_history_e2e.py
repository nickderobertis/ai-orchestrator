"""Host setup turns oneharness's history on where the user's own config is silent about it.

`just oneharness-history` is the step `just bootstrap` runs (`tests/session_setup` drives the
whole of that recipe). Each journey here runs it over a scratch home and then asks the pinned
oneharness, in a directory with no project config, what a run started there would do. The
recipe, the script, `jq` and oneharness are all real, and no harness is started.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

#: The oneharness this checkout installs at its pin, which the recipe asks.
ONEHARNESS = REPO_ROOT / ".venv" / "bin" / "oneharness"


def _environment(home: Path, **extra: str) -> dict[str, str]:
    """The caller's toolchain over a scratch home, with none of its oneharness settings."""
    inherited = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("ONEHARNESS_") and name != "XDG_CONFIG_HOME"
    }
    return {**inherited, "HOME": str(home), **extra}


def _set_up(home: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["just", "--justfile", str(REPO_ROOT / "justfile"), "oneharness-history"],
        cwd=home,
        env=_environment(home, **extra),
        text=True,
        capture_output=True,
        timeout=e2e_timeout(60),
    )


def _history(home: Path, **extra: str) -> tuple[object, object]:
    """Whether a run in a repository that says nothing of history keeps it, and what says so."""
    repository = home / "some-repository"
    repository.mkdir(exist_ok=True)
    answered = subprocess.run(
        [str(ONEHARNESS), "config", "--format", "json"],
        cwd=repository,
        env=_environment(home, **extra),
        text=True,
        capture_output=True,
        timeout=e2e_timeout(60),
        check=True,
    )
    history = json.loads(answered.stdout)["history"]
    return history["value"], history["source"]


def _config(home: Path, content: str | None = None) -> Path:
    path = home / ".config" / "oneharness" / "config.toml"
    if content is not None:
        path.parent.mkdir(parents=True)
        path.write_text(content, encoding="utf-8")
    return path


def test_an_absent_config_is_written_once_and_left_alone_after(tmp_path: Path) -> None:
    config = _config(tmp_path)
    assert _history(tmp_path) == (False, "default")

    first = _set_up(tmp_path)

    assert first.returncode == 0, first.stderr
    assert _history(tmp_path) == (True, str(config))
    written = config.read_bytes()
    stamp = config.stat().st_mtime_ns

    second = _set_up(tmp_path)

    assert second.returncode == 0, second.stderr
    assert "left as it is" in second.stdout
    assert (config.read_bytes(), config.stat().st_mtime_ns) == (written, stamp)
    assert list(config.parent.iterdir()) == [config], "the step left a file beside the config"


def test_a_silent_config_keeps_every_line_mode_and_link_it_had(tmp_path: Path) -> None:
    """The file ends in a table, where a line added last would be that table's own."""
    silent = '# mine\ntimeout = 77\n\n[harness.codex]\nmodel = "chosen"'
    config = _config(tmp_path)
    dotfiles = tmp_path / "dotfiles.toml"
    dotfiles.write_text(silent, encoding="utf-8")
    dotfiles.chmod(0o600)
    config.parent.mkdir(parents=True)
    config.symlink_to(dotfiles)

    ran = _set_up(tmp_path)

    assert ran.returncode == 0, ran.stderr
    assert _history(tmp_path) == (True, str(config))
    assert dotfiles.read_text(encoding="utf-8").endswith(silent)
    assert config.is_symlink()
    assert dotfiles.stat().st_mode & 0o777 == 0o600

    settled = dotfiles.read_bytes()
    assert _set_up(tmp_path).returncode == 0
    assert dotfiles.read_bytes() == settled


@pytest.mark.parametrize("value", ["true", "false"])
def test_a_config_that_sets_history_either_way_is_left_byte_for_byte(
    tmp_path: Path, value: str
) -> None:
    # No final newline and odd spacing: what a rewrite would normalize.
    stated = f"timeout = 77\nhistory   =  {value}   # my choice\n[harness.codex]"
    config = _config(tmp_path, stated)

    # The caller's own variable says nothing about what the file says.
    ran = _set_up(tmp_path, ONEHARNESS_HISTORY="1")

    assert ran.returncode == 0, ran.stderr
    assert config.read_text(encoding="utf-8") == stated
    assert _history(tmp_path) == (value == "true", str(config))


def test_a_config_whose_parent_sets_history_is_left_byte_for_byte(tmp_path: Path) -> None:
    config = _config(tmp_path, 'extends = "shared.toml"\n')
    config.with_name("shared.toml").write_text("history = false\n", encoding="utf-8")

    ran = _set_up(tmp_path)

    assert ran.returncode == 0, ran.stderr
    assert config.read_text(encoding="utf-8") == 'extends = "shared.toml"\n'
    assert _history(tmp_path)[0] is False


def test_a_config_oneharness_cannot_read_is_refused_and_left_as_it_is(tmp_path: Path) -> None:
    config = _config(tmp_path, "history = = true\n")

    ran = _set_up(tmp_path)

    assert ran.returncode != 0
    assert f"could not read {config}" in ran.stderr and "repair it" in ran.stderr
    assert config.read_text(encoding="utf-8") == "history = = true\n"
    assert list(config.parent.iterdir()) == [config]


def test_the_file_the_users_environment_names_is_the_one_written(tmp_path: Path) -> None:
    """oneharness reads `XDG_CONFIG_HOME`, and over it the file `ONEHARNESS_CONFIG` names."""
    elsewhere = tmp_path / "xdg"
    ran = _set_up(tmp_path, XDG_CONFIG_HOME=str(elsewhere))
    assert ran.returncode == 0, ran.stderr
    assert _history(tmp_path, XDG_CONFIG_HOME=str(elsewhere))[0] is True

    named = tmp_path / "named.toml"
    named.write_text("timeout = 77\n", encoding="utf-8")
    ran = _set_up(tmp_path, ONEHARNESS_CONFIG=str(named))
    assert ran.returncode == 0, ran.stderr
    assert _history(tmp_path, ONEHARNESS_CONFIG=str(named)) == (True, str(named))
    assert not _config(tmp_path).exists()


def test_a_config_the_setting_cannot_be_added_to_is_left_as_it_is(tmp_path: Path) -> None:
    """oneharness reads a byte-order mark at the start of a file and nowhere else in it."""
    marked = b"\xef\xbb\xbftimeout = 77\n"
    config = _config(tmp_path, "")
    config.write_bytes(marked)

    ran = _set_up(tmp_path)

    assert ran.returncode != 0
    assert "left as it is" in ran.stderr and "by hand" in ran.stderr
    assert config.read_bytes() == marked
    assert list(config.parent.iterdir()) == [config]


def test_a_config_that_cannot_be_written_is_refused_naming_what_to_repair(tmp_path: Path) -> None:
    """Each place the write can stop, then the same step succeeding once it is repaired."""
    config = _config(tmp_path)
    blocked = tmp_path / ".config"
    blocked.write_text("not a directory", encoding="utf-8")
    ran = _set_up(tmp_path)
    assert ran.returncode != 0 and "make its parent writable" in ran.stderr, ran.stderr
    blocked.unlink()

    config.parent.mkdir(parents=True)
    config.parent.chmod(0o500)
    ran = _set_up(tmp_path)
    config.parent.chmod(0o700)
    assert ran.returncode != 0 and "make its directory writable" in ran.stderr, ran.stderr

    config.write_text("timeout = 77\n", encoding="utf-8")
    config.chmod(0o400)
    ran = _set_up(tmp_path)
    config.chmod(0o600)
    assert ran.returncode != 0 and "make it writable" in ran.stderr, ran.stderr
    assert config.read_text(encoding="utf-8") == "timeout = 77\n"
    assert list(config.parent.iterdir()) == [config]

    assert _set_up(tmp_path).returncode == 0
    assert _history(tmp_path) == (True, str(config))


def test_a_checkout_with_no_oneharness_is_refused_naming_the_install(tmp_path: Path) -> None:
    script = tmp_path / "checkout" / "scripts" / "oneharness-history.sh"
    script.parent.mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "scripts" / "oneharness-history.sh", script)

    ran = subprocess.run(
        [str(script)],
        env=_environment(tmp_path),
        text=True,
        capture_output=True,
        timeout=e2e_timeout(60),
    )

    assert ran.returncode != 0
    assert "has no oneharness at" in ran.stderr and "just bootstrap" in ran.stderr
    assert not _config(tmp_path).exists()


def test_a_caller_with_no_home_is_refused_naming_what_to_set(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    del environment["HOME"]

    ran = subprocess.run(
        [str(REPO_ROOT / "scripts" / "oneharness-history.sh")],
        cwd=tmp_path,
        env=environment,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(60),
    )

    assert ran.returncode != 0 and "HOME is not set" in ran.stderr, ran.stderr
    assert list(tmp_path.iterdir()) == []
