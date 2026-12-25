"""The `gh` usage shim's install, report and uninstall, as an operator runs them.

`just github-usage-install` is the step `just bootstrap` runs: it has the pinned `onevcs`
write its `gh` shim and puts the shim's directory first on PATH in `~/.profile` and
`~/.bashrc`. `just github-usage` is `onevcs usage report`, and `just github-usage-uninstall`
removes both again. The journey runs those recipes against the real `onevcs` this checkout
installs at its pin, with `HOME` — and so the shim directory under it — `ONEVCS_HOME` and
`ONEVCS_USAGE_DIR` in scratch directories, and reads what they did through a login shell
and an interactive one started under that `HOME`, as a person's next shell would start.

llmlint: ignore-file[e2e_not_mocked] Only `gh`, GitHub's own client, and `crontab` are
doubled, at their binaries: the `gh` stand-in prints what a real call prints with
`GH_DEBUG=api` — the request lines and the rate-limit headers — so no request leaves the
machine, and `crontab` only records that it was run. The recipes, the script, `onevcs`,
`just` and bash are all real.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

#: The pinned `onevcs` this checkout installs, which the shim is installed to run.
ONEVCS = REPO_ROOT / ".venv" / "bin" / "onevcs"
#: Where the install puts the shim when nothing overrides it, under `HOME`.
SHIM_DIRECTORY = Path(".local") / "share" / "onevcs" / "shim"
#: The `gh` call the journey makes through the shim.
CALL = ["api", "repos/octo/widgets/issues", "--paginate"]
#: What the stand-in prints on stdout and exits with, which the shim must hand back.
STAND_IN_OUTPUT = "stand-in output\n"
STAND_IN_STATUS = 3

#: GitHub's own client, as `onevcs gh` runs it: each argv is recorded, an `api` call prints
#: the `GH_DEBUG=api` request lines and rate-limit headers a real one prints, and `auth
#: token` answers as a host with no login does, so the report looks up no account.
STAND_IN_GH = """\
import datetime, json, os, sys
with open(os.environ["STAND_IN_CALLS"], "a", encoding="utf-8") as calls:
    calls.write(json.dumps(["gh", *sys.argv[1:]]) + "\\n")
if sys.argv[1:2] == ["auth"]:
    sys.stderr.write("no oauth token found for github.com\\n")
    sys.exit(1)
if os.environ.get("GH_DEBUG") == "api":
    now = datetime.datetime.now().astimezone()
    sys.stderr.write(
        f"* Request at {now:%Y-%m-%d %H:%M:%S.%f %z %Z} m=+0.035169417\\n"
        "* Request to https://api.github.com/repos/octo/widgets/issues\\n"
        "> GET /repos/octo/widgets/issues HTTP/1.1\\n"
        "> Host: api.github.com\\n"
        "> Authorization: token ████████████████████\\n"
        "\\n"
        "< HTTP/2.0 200 OK\\n"
        "< X-Ratelimit-Limit: 5000\\n"
        "< X-Ratelimit-Remaining: 4533\\n"
        f"< X-Ratelimit-Reset: {int(now.timestamp()) + 1800}\\n"
        "< X-Ratelimit-Resource: core\\n"
        "< X-Ratelimit-Used: 467\\n"
        "\\n"
    )
sys.stdout.write("stand-in output\\n")
sys.exit(3)
"""
#: `crontab`, which neither recipe may run: it only records that it was.
STAND_IN_CRONTAB = """\
import json, os, sys
with open(os.environ["STAND_IN_CALLS"], "a", encoding="utf-8") as calls:
    calls.write(json.dumps(["crontab", *sys.argv[1:]]) + "\\n")
"""


class Host(NamedTuple):
    """A scratch host: its `HOME`, its usage store and the directory holding the stand-ins."""

    home: Path
    onevcs_home: Path
    stand_ins: Path
    calls: Path

    @property
    def shim(self) -> Path:
        return self.home / SHIM_DIRECTORY / "gh"

    @property
    def store(self) -> Path:
        return self.onevcs_home / "usage"

    @property
    def startup_files(self) -> tuple[Path, Path]:
        return (self.home / ".profile", self.home / ".bashrc")

    def environment(self, **extra: str) -> dict[str, str]:
        """What every process of the journey runs under: nothing of the caller's own host
        but its toolchain, and the stand-ins first on PATH, where the real `gh` would be."""
        inherited = {
            name: value
            for name, value in os.environ.items()
            if not name.startswith(("ONEVCS_", "GH_", "GITHUB_"))
            and name not in ("CLAUDE_CODE_SESSION_ID", "BASH_ENV", "ENV")
        }
        return {
            **inherited,
            "PATH": f"{self.stand_ins}:{os.environ['PATH']}",
            "HOME": str(self.home),
            "ONEVCS_HOME": str(self.onevcs_home),
            "ONEVCS_USAGE_DIR": str(self.store),
            "GITHUB_USAGE_ONEVCS": str(ONEVCS),
            "STAND_IN_CALLS": str(self.calls),
            **extra,
        }

    def recipe(self, *arguments: str, **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "just",
                "--justfile",
                str(REPO_ROOT / "justfile"),
                "--working-directory",
                str(REPO_ROOT),
                *arguments,
            ],
            cwd=self.home,
            text=True,
            capture_output=True,
            timeout=e2e_timeout(120),
            env=self.environment(**extra),
        )

    def shell(self, flag: str, command: str) -> subprocess.CompletedProcess[str]:
        """A new bash under this `HOME`: `--login` reads `~/.profile`, `-i` `~/.bashrc`."""
        return subprocess.run(
            ["bash", flag, "-c", command],
            cwd=self.home,
            text=True,
            capture_output=True,
            timeout=e2e_timeout(120),
            env=self.environment(GH_TOKEN="ghp_standinstandinstandinstandin0000"),
        )

    def records(self) -> list[dict[str, Any]]:
        return [
            json.loads(line)
            for path in sorted(self.store.glob("records/**/*.jsonl"))
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def stand_in_calls(self) -> list[list[str]]:
        if not self.calls.exists():
            return []
        return [json.loads(line) for line in self.calls.read_text(encoding="utf-8").splitlines()]

    def snapshot(self) -> dict[str, bytes]:
        """The shim, the startup files and every file of the store, byte for byte."""
        held = [self.shim, *self.startup_files, *self.store.rglob("*")]
        return {str(path): path.read_bytes() for path in held if path.is_file()}


def _asked_at_aside(report: str, asked: float, answered: float) -> dict[str, Any]:
    """A `--window current` report with the window's bounds set aside, after holding them to
    the trailing hour ending when it was asked: the only part of two identical invocations
    that differs with the second each ran in."""
    parsed: dict[str, Any] = json.loads(report)
    for window in parsed["windows"]:
        start = datetime.fromisoformat(window.pop("from")).timestamp()
        end = datetime.fromisoformat(window.pop("to")).timestamp()
        assert end - start == 3600
        assert int(asked) <= end <= answered + 1, (asked, end, answered)
    return parsed


def _host(tmp_path: Path) -> Host:
    stand_ins = tmp_path / "stand-ins"
    stand_ins.mkdir()
    for name, body in (("gh", STAND_IN_GH), ("crontab", STAND_IN_CRONTAB)):
        program = stand_ins / name
        program.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
        program.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    return Host(home, tmp_path / "onevcs-home", stand_ins, tmp_path / "calls.jsonl")


def test_install_records_each_gh_call_once_and_uninstall_restores_the_real_gh(
    tmp_path: Path,
) -> None:
    host = _host(tmp_path)
    stand_in = host.stand_ins / "gh"
    stand_in_bytes = stand_in.read_bytes()

    installed = host.recipe("github-usage-install")
    assert installed.returncode == 0, installed.stderr
    shim = host.shim.read_text(encoding="utf-8")
    assert "onevcs usage shim" in shim
    assert f"onevcs='{ONEVCS}'" in shim.splitlines()
    for flag in ("--login", "-i"):
        resolved = host.shell(flag, "command -v gh")
        assert resolved.stdout.strip().splitlines()[-1] == str(host.shim), (flag, resolved)
    # A login shell that reads `~/.bashrc` too, as a person's does, runs both lines: the
    # second finds the directory already first and leaves PATH as it is.
    both = host.shell("--login", '. "$HOME/.bashrc"; printf %s "$PATH"')
    entries = both.stdout.strip().splitlines()[-1].split(":")
    assert entries[0] == str(host.shim.parent)
    assert entries.count(str(host.shim.parent)) == 1, entries

    called = host.shell("--login", "gh " + " ".join(CALL))
    assert called.returncode == STAND_IN_STATUS, called.stderr
    assert called.stdout == STAND_IN_OUTPUT
    assert host.stand_in_calls() == [["gh", *CALL]]
    (record,) = host.records()
    # The fields docs/host-setup.md says each record holds are the ones the pinned onevcs wrote.
    for field in ("tool", "caller", "route", "repository", "outcome", "credential"):
        assert record[field] is not None, field
    assert "manager_session" in record
    assert set(record["credential"]) == {"fingerprint", "type"}
    # `ONEVCS_USAGE_DISABLE=1`, the bypass the same page names, reaches `gh` unrecorded.
    bypassed = host.shell("--login", "ONEVCS_USAGE_DISABLE=1 gh " + " ".join(CALL))
    assert bypassed.returncode == STAND_IN_STATUS, bypassed.stderr
    assert bypassed.stdout == STAND_IN_OUTPUT
    assert len(host.records()) == 1
    assert record["route"] == "/repos/{owner}/{repo}/issues"
    assert record["repository"] == "octo/widgets"
    assert record["rate_limit"] == {
        "resource": "core",
        "limit": 5000,
        "remaining": 4533,
        "used": 467,
        "reset": record["rate_limit"]["reset"],
        "source": "charged",
    }

    before = host.snapshot()
    again = host.recipe("github-usage-install")
    assert again.returncode == 0, again.stderr
    assert host.snapshot() == before
    for startup in host.startup_files:
        marked = [line for line in startup.read_text().splitlines() if "github-usage" in line]
        assert len(marked) == 1, (startup, marked)

    asked = time.time()
    reported = host.recipe("github-usage", "--window", "current", "--json")
    assert reported.returncode == 0, reported.stderr
    direct = subprocess.run(
        [str(ONEVCS), "usage", "report", "--window", "current", "--json"],
        cwd=host.home,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(120),
        env=host.environment(),
    )
    answered = time.time()
    assert direct.returncode == 0, direct.stderr
    assert _asked_at_aside(reported.stdout, asked, answered) == _asked_at_aside(
        direct.stdout, asked, answered
    )
    (window,) = json.loads(reported.stdout)["windows"]
    (section,) = window["sections"]
    (group,) = section["answered"]["groups"]
    assert group["calls"] == 1
    assert group["by"]["tool"] == record["tool"]
    assert group["by"]["caller"] == record["caller"]

    removed = host.recipe("github-usage-uninstall")
    assert removed.returncode == 0, removed.stderr
    assert not host.shim.exists()
    for startup in host.startup_files:
        assert "github-usage" not in startup.read_text(encoding="utf-8")
    for flag in ("--login", "-i"):
        resolved = host.shell(flag, "command -v gh")
        assert resolved.stdout.strip().splitlines()[-1] == str(stand_in), (flag, resolved)
    assert stand_in.read_bytes() == stand_in_bytes
    records = host.records()
    after = host.shell("--login", "gh " + " ".join(CALL))
    assert after.returncode == STAND_IN_STATUS
    assert host.records() == records

    # Neither install nor uninstall ran `crontab` or reached `gh`: every stand-in call is a
    # `gh` call the journey made itself, or the report's own attempt to read a login.
    assert [call for call in host.stand_in_calls() if call[:2] != ["gh", "auth"]] == [
        ["gh", *CALL],
        ["gh", *CALL],
        ["gh", *CALL],
    ]


def test_a_startup_file_keeps_its_own_lines_mode_and_link_through_install_and_uninstall(
    tmp_path: Path,
) -> None:
    host = _host(tmp_path)
    profile, bashrc = host.startup_files
    profile.write_text('PATH="$HOME/.local/bin:$PATH"\n\n# a person\'s own line\n')
    profile.chmod(0o600)
    dotfiles = tmp_path / "dotfiles"
    dotfiles.mkdir()
    linked = dotfiles / "bashrc"
    linked.write_text("alias ll='ls -l'\n")
    bashrc.symlink_to(linked)
    originals = {path: path.read_bytes() for path in (profile, linked)}

    assert host.recipe("github-usage-install").returncode == 0
    for path, original in originals.items():
        assert path.read_bytes().startswith(original)
        assert path.read_bytes() != original
    removed = host.recipe("github-usage-uninstall")
    assert removed.returncode == 0, removed.stderr
    assert {path: path.read_bytes() for path in (profile, linked)} == originals
    assert profile.stat().st_mode & 0o777 == 0o600
    assert bashrc.is_symlink() and bashrc.resolve() == linked

    # With nothing installed, an uninstall changes nothing and says what it did.
    again = host.recipe("github-usage-uninstall")
    assert again.returncode == 0, again.stderr
    assert "gh shim removed" in again.stdout
    assert {path: path.read_bytes() for path in (profile, linked)} == originals


def test_the_canonical_checkouts_onevcs_is_what_the_shim_runs(tmp_path: Path) -> None:
    """With nothing naming a binary, the install resolves this repository's origin to its
    registered canonical checkout and has the shim run that checkout's `onevcs`; with no such
    registration it refuses, naming the registration to make."""
    host = _host(tmp_path)
    unregistered = host.recipe("github-usage-install", GITHUB_USAGE_ONEVCS="")
    assert unregistered.returncode == 1
    assert "could not resolve" in unregistered.stderr
    assert "just repos-apply" in unregistered.stderr
    assert not host.shim.exists()

    canonical = tmp_path / "canonical"
    (canonical / ".venv" / "bin").mkdir(parents=True)
    # A copy rather than a link: the shim names the path the binary runs from as it resolves it.
    shutil.copy2(ONEVCS.resolve(), canonical / ".venv" / "bin" / "onevcs")
    subprocess.run(["git", "init", "-q", str(canonical)], check=True)
    origin = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "remote", "get-url", "origin"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    registered = subprocess.run(
        [str(ONEVCS), "register", str(canonical), "--origin", origin],
        capture_output=True,
        text=True,
        timeout=e2e_timeout(120),
        env=host.environment(),
    )
    assert registered.returncode == 0, registered.stderr

    installed = host.recipe("github-usage-install", GITHUB_USAGE_ONEVCS="")
    assert installed.returncode == 0, installed.stderr
    shim = host.shim.read_text(encoding="utf-8")
    assert f"onevcs='{canonical}/.venv/bin/onevcs'" in shim.splitlines()


def test_a_checkout_with_no_origin_is_refused_and_bootstrap_continues(tmp_path: Path) -> None:
    """With nothing naming a binary, a checkout whose git has no origin cannot name its
    canonical checkout: the install refuses with its repair and writes nothing, and as
    `just bootstrap` runs it, reports that and lets bootstrap continue."""
    host = _host(tmp_path)
    checkout = tmp_path / "checkout"
    (checkout / "scripts").mkdir(parents=True)
    script = checkout / "scripts" / "github-usage.sh"
    shutil.copy2(REPO_ROOT / "scripts" / "github-usage.sh", script)
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)

    for arguments, status, named in (
        (["install"], 1, "has no readable git origin"),
        (["install", "--bootstrap"], 0, "bootstrap continues"),
    ):
        refused = subprocess.run(
            [str(script), *arguments],
            cwd=host.home,
            text=True,
            capture_output=True,
            timeout=e2e_timeout(120),
            env=host.environment(GITHUB_USAGE_ONEVCS=""),
        )
        assert refused.returncode == status, (arguments, refused.stderr)
        assert named in refused.stderr, (arguments, refused.stderr)
        assert "GITHUB_USAGE_ONEVCS" in refused.stderr, refused.stderr
    assert not host.shim.exists()
    assert not any(path.exists() for path in host.startup_files)
    assert host.stand_in_calls() == []


def test_an_onevcs_off_the_pin_is_refused_and_bootstrap_continues(tmp_path: Path) -> None:
    host = _host(tmp_path)
    older = _program(tmp_path / "older-onevcs", "echo 'onevcs 0.0.1'")

    refused = host.recipe("github-usage-install", GITHUB_USAGE_ONEVCS=str(older))

    assert refused.returncode == 1
    assert "onevcs 0.0.1" in refused.stderr
    assert "config/onevcs.version" in refused.stderr
    # As `just bootstrap` runs it, the same refusal is reported and bootstrap continues.
    reported = host.recipe("github-usage-install", "--bootstrap", GITHUB_USAGE_ONEVCS=str(older))
    assert reported.returncode == 0, reported.stderr
    assert "not installed" in reported.stderr
    assert "bootstrap continues" in reported.stderr
    assert not host.shim.exists()
    assert not any(path.exists() for path in host.startup_files)
    assert host.stand_in_calls() == []


@pytest.mark.parametrize(
    ("case", "named"),
    [
        ("missing", "is not an executable onevcs"),
        ("version-fails", "could not report its version"),
        ("relative-directory", "is not an absolute path"),
        ("directory-with-a-separator", "is not an absolute path"),
    ],
)
def test_an_install_it_cannot_make_safely_is_refused_with_its_repair(
    tmp_path: Path, case: str, named: str
) -> None:
    host = _host(tmp_path)
    extra = {
        "missing": {"GITHUB_USAGE_ONEVCS": str(tmp_path / "no-such-onevcs")},
        "version-fails": {
            "GITHUB_USAGE_ONEVCS": str(_program(tmp_path / "broken", "echo broken >&2; exit 2"))
        },
        "relative-directory": {"ONEVCS_USAGE_SHIM_DIR": "relative/shim"},
        "directory-with-a-separator": {"ONEVCS_USAGE_SHIM_DIR": f"{tmp_path}/a:b"},
    }[case]

    refused = host.recipe("github-usage-install", **extra)

    assert refused.returncode == 1
    assert named in refused.stderr
    assert "retry" in refused.stderr
    assert not host.shim.exists()
    assert not any(path.exists() for path in host.startup_files)


def test_a_custom_shim_directory_is_what_the_startup_files_put_first(tmp_path: Path) -> None:
    host = _host(tmp_path)
    custom = tmp_path / "custom-shim"

    installed = host.recipe("github-usage-install", ONEVCS_USAGE_SHIM_DIR=str(custom))

    assert installed.returncode == 0, installed.stderr
    assert (custom / "gh").is_file()
    assert not host.shim.exists()
    resolved = host.shell("--login", "command -v gh")
    assert resolved.stdout.strip().splitlines()[-1] == str(custom / "gh")
    removed = host.recipe("github-usage-uninstall", ONEVCS_USAGE_SHIM_DIR=str(custom))
    assert removed.returncode == 0, removed.stderr
    assert not (custom / "gh").exists()


def test_a_pin_it_cannot_read_and_arguments_it_does_not_know_are_refused(tmp_path: Path) -> None:
    """The script run from a checkout with no `config/onevcs.version`, and with an argument
    no recipe passes: each refuses with what to do, and writes nothing."""
    host = _host(tmp_path)
    checkout = tmp_path / "checkout"
    (checkout / "scripts").mkdir(parents=True)
    script = checkout / "scripts" / "github-usage.sh"
    shutil.copy2(REPO_ROOT / "scripts" / "github-usage.sh", script)

    for arguments, named in (
        (["install"], "config/onevcs.version could not be read"),
        (["install", "--force"], "unknown arguments"),
        (["frobnicate"], "unknown arguments"),
        (["install --bootstrap"], "unknown arguments"),
        (["install", ""], "unknown arguments"),
        ([], "unknown arguments"),
    ):
        refused = subprocess.run(
            [str(script), *arguments],
            cwd=host.home,
            text=True,
            capture_output=True,
            timeout=e2e_timeout(120),
            env=host.environment(),
        )
        assert refused.returncode == 1, arguments
        assert named in refused.stderr, (arguments, refused.stderr)
    assert not host.shim.exists()
    assert not any(path.exists() for path in host.startup_files)


def _program(path: Path, body: str) -> Path:
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def test_a_foreign_gh_in_the_shim_directory_is_neither_replaced_nor_removed(
    tmp_path: Path,
) -> None:
    """A `gh` onevcs did not write stands where the shim would go: install refuses before any
    startup file names the directory, and uninstall refuses rather than delete it."""
    host = _host(tmp_path)
    host.shim.parent.mkdir(parents=True)
    foreign = _program(host.shim, "echo somebody else's gh")
    held = foreign.read_bytes()

    refused = host.recipe("github-usage-install")

    assert refused.returncode == 1
    assert "could not write the shim" in refused.stderr
    assert not any(path.exists() for path in host.startup_files)
    kept = host.recipe("github-usage-uninstall")
    assert kept.returncode == 1
    assert "could not remove the shim" in kept.stderr
    assert foreign.read_bytes() == held


def test_a_shim_directory_that_cannot_be_made_is_refused(tmp_path: Path) -> None:
    host = _host(tmp_path)
    blocker = tmp_path / "a-file"
    blocker.write_text("not a directory\n", encoding="utf-8")

    refused = host.recipe("github-usage-install", ONEVCS_USAGE_SHIM_DIR=f"{blocker}/shim")

    assert refused.returncode == 1
    assert "could not be created" in refused.stderr
    assert not any(path.exists() for path in host.startup_files)


def test_startup_files_it_cannot_read_or_write_are_refused_and_left_as_they_were(
    tmp_path: Path,
) -> None:
    """An unreadable startup file is never taken for one without the line; one that cannot
    be appended to or rewritten is named with its repair, and a retry once it is writable
    completes the install or the removal."""
    host = _host(tmp_path)
    profile, bashrc = host.startup_files
    profile.write_text("# mine\n", encoding="utf-8")
    profile.chmod(0o000)
    unreadable = host.recipe("github-usage-install")
    assert unreadable.returncode == 1
    assert "could not be read" in unreadable.stderr
    profile.chmod(0o644)
    assert profile.read_text(encoding="utf-8") == "# mine\n"

    bashrc.write_text("# mine too\n", encoding="utf-8")
    bashrc.chmod(0o444)
    unwritable = host.recipe("github-usage-install")
    assert unwritable.returncode == 1
    assert f"{bashrc} could not be appended to" in unwritable.stderr
    assert bashrc.read_text(encoding="utf-8") == "# mine too\n"
    bashrc.chmod(0o644)
    assert host.recipe("github-usage-install").returncode == 0
    assert all("github-usage-uninstall" in path.read_text() for path in host.startup_files)

    profile.chmod(0o444)
    with_line = profile.read_bytes()
    stuck = host.recipe("github-usage-uninstall")
    assert stuck.returncode == 1
    assert f"{profile} could not be rewritten" in stuck.stderr
    assert profile.read_bytes() == with_line
    profile.chmod(0o644)
    assert host.recipe("github-usage-uninstall").returncode == 0
    assert profile.read_text(encoding="utf-8") == "# mine\n"
    assert bashrc.read_text(encoding="utf-8") == "# mine too\n"


def test_the_report_costs_host_setup_states_are_the_ones_the_pinned_onevcs_states() -> None:
    """docs/host-setup.md restates the bounds `onevcs usage report --help` gives at the pin:
    at most three account lookups ever per token, and 60 requests at most for `--ci`."""
    stated = subprocess.run(
        [str(ONEVCS), "usage", "report", "--help"],
        capture_output=True,
        text=True,
        check=True,
        timeout=e2e_timeout(60),
    ).stdout
    assert "at most three times ever per token" in stated
    assert "60 requests at most" in stated
    # And the ways of asking it names: each window form, the session grouping and the CI one.
    for option in ("last-exhausted", "<from>..<to>", "manager-session", "--ci", "registered"):
        assert option in stated, option
    documented = " ".join((REPO_ROOT / "docs" / "host-setup.md").read_text().split())
    assert "at most 3 times ever for one token" in documented
    assert "at most 60" in documented
