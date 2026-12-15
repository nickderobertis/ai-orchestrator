"""The command-ceiling names the worker roles carry are the ones the installed providers read.

`tests/e2e/command_ceiling.py` states the setting each harness raises, and
`tests/e2e/fake_codex.py` the options codex reads an override from. Both names are the
providers' own, and every other journey only checks that oneharness forwards them, which
it would do for a misspelling too. This gate asks the installed providers, with no paid
turn: codex's own configuration parser, which refuses a wrongly typed value under a key it
knows and ignores one it does not, and the Claude Code bundle, which names each variable
it reads from the environment. Its subject is the host's installed providers, outside
this workspace and every cache key, hence `reads_checkouts`.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from command_ceiling import (
    CEILING_MS,
    CLAUDE_CODE_CEILING,
    CLAUDE_CODE_DEFAULT,
    CODEX_CEILING_ARGS,
    CODEX_CEILING_KEY,
)
from fake_codex import CONFIG_OPTIONS

# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] `reads_checkouts` is
# this repository's tier mechanism rather than a shortcut around one: it routes a test
# to the uncached target `orchestrator:test-checkouts`, the tier that exists because no
# key over this workspace can describe state outside it, and the installed `codex` and
# `claude` are such state. `tests/tree_scans/test_nx_cache_scope.py` holds the selectors to a
# partition of the suite.
# llmlint: ignore-block[shell_test_tiers_stay_split] Same site, same reason; and this is
# a pytest gate over installed providers, not a shell test suite.
pytestmark = pytest.mark.reads_checkouts


def _installed(binary: str) -> str:
    found = shutil.which(binary)
    assert found is not None, (
        f"no {binary} on this host's PATH, which is the one oneharness spawns a dispatched "
        "turn's provider from"
    )
    return found


def _executable(binary: str) -> Path:
    """The file `binary` runs on this host's PATH, through every launcher in front of it."""
    return _resolved(binary, Path(_installed(binary)))


def _resolved(binary: str, launched: Path) -> Path:
    """The file `launched` finally runs, seen through `/bin/sh` launchers and an asdf shim.

    A launcher or a shim is a shell script, so reading it reads nothing of the tool. A
    `/bin/sh` launcher, such as a host's wrapper that waits out a reinstall, runs the tool
    by the absolute path its last `exec` names, which is followed; one naming none cannot
    be followed and fails naming the launcher. An asdf shim `exec`s asdf in the tool's
    place, and the asdf it names answers which installed executable the shim would run.
    """
    found = launched.resolve()
    head = found.read_bytes()[:4096]
    if head.startswith(b"#!/bin/sh"):
        targets = re.findall(rb"^\s*exec (/\S+)", head, re.MULTILINE)
        assert targets, (
            f"the /bin/sh launcher at {found} execs no absolute path, so the {binary} it "
            "runs cannot be read"
        )
        return _resolved(binary, Path(targets[-1].decode()))
    shim = re.search(rb"^exec (\S+) exec ", head, re.MULTILINE)
    if shim is None:
        return found
    which = subprocess.run(
        [shim.group(1).decode(), "which", binary],
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert which.returncode == 0, f"the asdf shim at {found} names no {binary}: {which.stderr}"
    return Path(which.stdout.strip()).resolve()


def _codex_prompt_input(codex_home: Path, *config: str) -> subprocess.CompletedProcess[str]:
    """Load codex's configuration as a turn would and render a prompt, spending no turn.

    The overrides follow the positional prompt, where `[harness.codex] args` puts them.
    """
    return subprocess.run(
        [_installed("codex"), "debug", "prompt-input", "probe", *config],
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
        env={**os.environ, "CODEX_HOME": str(codex_home)},
    )


def test_codex_accepts_the_worker_roles_ceiling_arguments(tmp_path: Path) -> None:
    loaded = _codex_prompt_input(tmp_path, *CODEX_CEILING_ARGS)

    assert loaded.returncode == 0, (
        f"codex refused {list(CODEX_CEILING_ARGS)}, the arguments every worker turn "
        f"carries: {loaded.stderr}"
    )


@pytest.mark.parametrize("option", CONFIG_OPTIONS)
def test_codex_reads_the_ceiling_key_through_each_option_the_stand_in_skips(
    tmp_path: Path, option: str
) -> None:
    """A wrongly typed value under the key is refused, naming it, which an unknown key is not.

    So a renamed or removed key fails here rather than leaving every worker on codex's
    five-minute default wait, and an option codex stopped reading fails here rather than
    leaving the stand-in skipping words codex now treats as the prompt.
    """
    loaded = _codex_prompt_input(tmp_path, option, f'{CODEX_CEILING_KEY}="not-a-number"')

    assert loaded.returncode != 0, (
        f"codex ignored `{option} {CODEX_CEILING_KEY}=...`, so it no longer reads that key "
        f"through that option, and the worker roles' {CEILING_MS} ms wait is not applied"
    )
    assert CODEX_CEILING_KEY in loaded.stderr, (
        f"codex refused `{option} {CODEX_CEILING_KEY}=...` without naming the key, so it "
        f"no longer reads `{option}` as a configuration override: {loaded.stderr}"
    )


@pytest.mark.parametrize("variable", [CLAUDE_CODE_CEILING, CLAUDE_CODE_DEFAULT])
def test_claude_code_reads_each_named_timeout_from_its_environment(variable: str) -> None:
    """The installed bundle reads the variable as an environment property.

    Claude Code answers nothing about its own limits without a turn, so the bundle
    `claude` resolves to is what is read; a variable it stopped reading is one the
    worker roles' `[harness.claude-code] env` sets for nothing.
    """
    executable = _executable("claude")

    assert _bundle_names(executable.read_bytes(), variable), (
        f"the Claude Code bundle at {executable} reads no `{variable}` from its environment"
    )


def _bundle_names(bundle: bytes, variable: str) -> bool:
    """Whether ``bundle`` carries ``variable`` in a form Claude Code reads it through.

    Either a property read, `.VARIABLE`, as a JavaScript bundle spells it, or an entry of the
    packed table of property names the native bundle carries instead, whose entries mostly
    abut with no separator: `...SESSION_IDBASH_DEFAULT_TIMEOUT_MSCLAUDE_CODE_MEMORY_API_TOKEN...`.
    The table is not only environment names: from 2.1.348 a NUL byte may stand between two
    entries, `...DIRECTORIES\\x00BASH_MAX_TIMEOUT_MSCLAUDE_CODE...`, and the entry after a
    name may be a mixed-case identifier, `...BASH_DEFAULT_TIMEOUT_MSArgument_of_type_0...`.
    A table entry is the whole name between two others, so it abuts a name's last character
    before it, or a NUL after one, and an identifier's first capital after it, never an
    underscore continuing a longer name; the name in prose, space-delimited, is neither form.
    """
    name = re.escape(variable.encode())
    property_read = rb"\." + name + rb"\b"
    table_entry = rb"[A-Z0-9_]{15}[A-Z0-9]\x00?" + name + rb"[A-Z][A-Za-z0-9_]{15}"
    return re.search(property_read + rb"|" + table_entry, bundle) is not None


@pytest.mark.parametrize(
    ("bundle", "variable"),
    [
        (b"const t = process.env.BASH_MAX_TIMEOUT_MS;", CLAUDE_CODE_CEILING),
        (
            b"GIT_ALTERNATE_OBJECT_DIRECTORIESBASH_MAX_TIMEOUT_MSCLAUDE_CODE_MEMORY_API_BASE_URL",
            CLAUDE_CODE_CEILING,
        ),
        (
            b"NATE_OBJECT_DIRECTORIES\x00BASH_MAX_TIMEOUT_MSCLAUDE_CODE_MEMORY_API_B",
            CLAUDE_CODE_CEILING,
        ),
        (
            b"TRICS_INCLUDE_SESSION_IDBASH_DEFAULT_TIMEOUT_MSArgument_of_type_0_is_no",
            CLAUDE_CODE_DEFAULT,
        ),
    ],
    ids=[
        "property-read",
        "packed-name-table",
        "packed-name-table-after-a-nul",
        "packed-name-table-before-a-mixed-case-entry",
    ],
)
def test_a_bundle_carrying_the_name_in_either_form_reads_it(bundle: bytes, variable: str) -> None:
    assert _bundle_names(bundle, variable)


@pytest.mark.parametrize(
    "bundle",
    [
        b"GIT_ALTERNATE_OBJECT_DIRECTORIESCLAUDE_CODE_MEMORY_API_BASE_URL",
        b"allowed with BASH_MAX_TIMEOUT_MS in Claude Code's environment or settings",
        b"GIT_ALTERNATE_OBJECT_DIRECTORIESBASH_MAX_TIMEOUT_MS_LEGACYCLAUDE_CODE_MEMORY_API",
        b"GIT_ALTERNATE_OBJECT_DIRECTORIES_BASH_MAX_TIMEOUT_MSCLAUDE_CODE_MEMORY_API_BASE",
    ],
    ids=["absent", "prose-only", "longer-name-after", "longer-name-before"],
)
def test_a_bundle_not_reading_the_name_fails(bundle: bytes) -> None:
    assert not _bundle_names(bundle, CLAUDE_CODE_CEILING)


def _stand_in(path: Path, content: str) -> Path:
    path.write_text(content)
    path.chmod(0o755)
    return path


def test_a_direct_binary_is_read_where_it_stands(tmp_path: Path) -> None:
    bundle = _stand_in(tmp_path / "claude.exe", f"\x7fELF ... env.{CLAUDE_CODE_CEILING} ...")

    assert _resolved("claude", bundle) == bundle.resolve()


def test_a_sh_launcher_is_followed_to_the_binary_its_last_exec_names(tmp_path: Path) -> None:
    """The shape of this host's launcher: a guarded `exec "$t"`, then a fallback `exec`."""
    bundle = _stand_in(tmp_path / "claude.exe", f"\x7fELF ... env.{CLAUDE_CODE_CEILING} ...")
    launcher = _stand_in(
        tmp_path / "claude",
        f'#!/bin/sh\nt={tmp_path}/elsewhere\n[ -x "$t" ] && exec "$t" "$@"\nexec {bundle} "$@"\n',
    )

    assert _resolved("claude", launcher) == bundle.resolve()


def test_a_sh_launcher_naming_no_absolute_exec_fails_naming_the_launcher(
    tmp_path: Path,
) -> None:
    launcher = _stand_in(tmp_path / "claude", '#!/bin/sh\nexec claude.exe "$@"\n')

    with pytest.raises(AssertionError, match=re.escape(str(launcher.resolve()))):
        _resolved("claude", launcher)


# llmlint: ignore-end[shell_test_tiers_stay_split]
# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]
