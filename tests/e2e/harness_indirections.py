"""The alternate-identity indirections a journey has to establish before it runs.

`oneharness` refuses to start a variant whose `env_from` indirection is unset, so a
journey that reaches a **real** oneharness — every one whose member is single-sided
`kind: oneharness`, which runs its turn through the library rather than through a
substituted CLI — has to carry `ORCHESTRATOR_CODEX_ALT_HOME` and every
`ORCHESTRATOR_CLAUDE_*_CONFIG_DIR` value.

A provisioned planner session and a dispatched worker both carry them already, from
`scripts/session-setup.sh`; nothing on the `just gate` path does. Inheriting them
made those journeys pass on hosts that had run the session hook and fail everywhere
else — a bare shell, a fresh terminal, a CI job — with an assertion about something
else entirely as the only symptom.

The same holds for the variable the dispatch judge's run-level grant names,
`ORCHESTRATOR_DECLINE_RULING`: `oneharness` refuses a run whose `$NAME` grant is unset, and
every launcher exports it through `scripts/decline-ruling-env.sh`, so a journey that runs a
dispatch graph's judge directly establishes it from that helper too.

They are derived here through the helpers that own them rather than assembled from
paths, and which variables to derive is read out of the configs that name them, so a
config naming a new one reaches every journey at once instead of failing one of them
with the environment out of sight again.
"""

from __future__ import annotations

import functools
import os
import re
import shlex
import subprocess
from typing import NamedTuple

import pytest
from harness_configs import extends_chain, harness_routing
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT


class IndirectionSource(NamedTuple):
    """One helper and the function it defines, which are not interchangeable.

    Sourcing a helper sets nothing — a caller must invoke its function — so the two
    travel together, named rather than positional.
    """

    #: The helper's repository-relative path, sourced for its definitions.
    helper: str
    #: The function that derives, validates, and exports what the helper is for.
    function: str


class Indirection(NamedTuple):
    """One established indirection, as the helper that owns it resolved it."""

    name: str
    value: str


#: Each alternate-identity indirection's ONE source: the helpers every wrapper that
#: reaches `oneharness` sources. Deriving the paths here instead would be the second
#: copy those files exist to prevent.
INDIRECTION_SOURCES = (
    IndirectionSource("scripts/codex-alt-home.sh", "ensure_codex_alt_home"),
    IndirectionSource("scripts/claude-alt-config-dir.sh", "resolve_claude_alt_config_dir"),
    IndirectionSource("scripts/decline-ruling-env.sh", "export_decline_ruling"),
)

#: The configs whose run-level `allowed_tools` names a command as `$NAME`.
GRANTED_CONFIGS = (REPO_ROOT / "oneharness.judge.toml",)

#: A run-level rule naming its executable through a variable.
GRANTED_VARIABLE = re.compile(r"Bash\(\$(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?::\*)?\)")

#: The configs whose members run oneharness in-library, so their variants resolve from
#: this process's environment rather than a spawned CLI's. Each is a ROLE config; the
#: variants themselves are stated in the shared parents these extend, which is why the
#: read below walks the chain rather than the named file alone.
SINGLE_SIDED_CONFIGS = (
    REPO_ROOT / "oneharness.pr-author.toml",
    REPO_ROOT / "oneharness.review-reply.toml",
)


def _configured_indirections() -> tuple[str, ...]:
    """Every variable a variant's `env_from` reads out of the parent process.

    Derived rather than listed: `oneharness` refuses to start a variant whose
    indirection is unset, so a config that names a new one has to reach the journeys
    below or they would fail on it with the environment out of sight again.

    Read as a union over each config's whole `extends` chain. That is exactly right
    rather than an approximation of the merge: `env_from` merges KEY-WISE and no layer
    can remove a key, so every indirection any document in the chain names is one the
    resolved variant carries — which is the question this function asks.

    An API-key twin (`billing = "api-key"`) is left out: it is cleared only for a sealed
    domain run, which no journey here starts and no unsealed chain selects, so an unsealed
    journey's resolved chain never carries its key indirection. `tests/test_dispatch_env_hook.py`
    holds what scripts/phi-sealed-env.sh establishes for it instead: both key indirections
    always, empty where `.env` holds no key.
    """
    named = {
        variable
        for config in SINGLE_SIDED_CONFIGS
        for document in map(harness_routing, extends_chain(config))
        for harness in document.get("harness", {}).values()
        for variant in harness.get("variant", {}).values()
        if variant.get("billing") != "api-key"
        for variable in variant.get("env_from", {}).values()
    }
    return tuple(sorted(named))


#: A shell variable name, which is what an indirection has to be to be read back out
#: of one. A config declaring anything else is refused below rather than interpolated
#: into the program that reads them.
def _granted_variables() -> tuple[str, ...]:
    """Every variable a run-level grant resolves its executable from, across each granted
    config's `extends` chain, read the way `_configured_indirections` reads `env_from`."""
    named = {
        found["name"]
        for config in GRANTED_CONFIGS
        for document in map(harness_routing, extends_chain(config))
        for rule in document.get("allowed_tools", [])
        if (found := GRANTED_VARIABLE.fullmatch(rule)) is not None
    }
    return tuple(sorted(named))


SHELL_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: How the caller's own name reaches the helpers: an environment variable rather than
#: text spliced into the program, so no value a caller passes is ever shell syntax.
CALLER_ENV = "ORCHESTRATOR_INDIRECTION_CALLER"

INDIRECTIONS = tuple(sorted({*_configured_indirections(), *_granted_variables()}))


@functools.cache
def established_indirections(caller: str) -> tuple[Indirection, ...]:
    """Establish the alternate-identity indirections through their own one source.

    `caller` is the module that will fail without them, and is what the helpers
    attribute their own diagnostics to — the whole point being that a missing
    indirection stops reading as somebody else's broken assertion.

    Cached because the answer is the host's and every journey that needs them asks
    for the same one.
    """
    malformed = [name for name in INDIRECTIONS if SHELL_NAME.fullmatch(name) is None]
    assert not malformed, (
        f"{', '.join(malformed)} is named as an `env_from` indirection but is not a shell "
        f"variable name, so it could not be read back out of one: fix the declaration in "
        f"{', '.join(config.name for config in SINGLE_SIDED_CONFIGS)}"
    )
    script = "\n".join(
        [
            *(
                f". {shlex.quote(str(REPO_ROOT / source.helper))}\n"
                f'{source.function} "${CALLER_ENV}"'
                for source in INDIRECTION_SOURCES
            ),
            *(f'printf "%s=%s\\n" {name} "${{{name}-}}"' for name in INDIRECTIONS),
        ]
    )
    resolved = subprocess.run(
        ["bash", "-c", script],
        cwd=REPO_ROOT,
        env={**os.environ, CALLER_ENV: caller},
        text=True,
        capture_output=True,
        timeout=e2e_timeout(30),
        check=False,
    )
    established = {
        name: value
        for name, _, value in (line.partition("=") for line in resolved.stdout.splitlines())
        if value
    }
    unestablished = [name for name in INDIRECTIONS if name not in established]
    if unestablished:
        pytest.fail(
            f"{caller} could not establish {', '.join(unestablished)} from "
            f"{', '.join(source.helper for source in INDIRECTION_SOURCES)}; `oneharness` "
            f"refuses to start a variant whose indirection is unset:\n{resolved.stderr}"
        )
    return tuple(Indirection(name, established[name]) for name in INDIRECTIONS)
