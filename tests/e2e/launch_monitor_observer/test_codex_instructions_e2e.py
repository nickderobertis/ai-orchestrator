"""Every Codex command this host launches loads the whole of `AGENTS.md`.

Codex reads project instructions only up to `project_doc_max_bytes` and cuts the rest with
no message, so a role launched without a limit above the file's size works from half of
its rules and nothing says so. `oneharness.identities.toml` states the limit, but a child's
`args` replace its parent's whole, so a role can lose the limit by stating its own
arguments, or lose its own to a variant stating the limit. What is read here is therefore
the argv a stand-in `codex` is started with by the real `oneharness`, for every role file
in the tree and each of its Codex identities, on both roads a turn takes: the one-shot
`codex exec` and the controlled `codex app-server`.

An identity cleared for a confidentiality domain is launched only inside that domain, so
its command is the one `oneharness` prints for it rather than one started here;
`tests/phi_domain/test_phi_export_e2e.py` starts the judge's sealed.
"""

# llmlint: ignore-file[expensive_tests_stay_behind_their_own_edge] Not expensive: Codex is
# doubled, no model turn is spent, and each journey is one local `oneharness` run of under a
# second, the same tier and CLI as `test_codex_plugins_off_e2e.py` beside it.

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest
import short_state
from command_ceiling import CODEX_CEILING_ARGS, FOLLOW_UP_CODEX_ARGS
from harness_configs import extends_chain, harness_routing
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

LIMIT_KEY = "project_doc_max_bytes"
INSTRUCTIONS = REPO_ROOT / "AGENTS.md"

#: Every role config in the tree, so a new one is covered: the files declaring a chain.
ROLE_CONFIGS = tuple(
    path
    for path in sorted(REPO_ROOT.glob("oneharness*.toml"))
    if "harnesses" in harness_routing(path)
)

CONNECTORS_OFF = ("-c", "features.apps=false")

#: What each role passes Codex beside the limit. A role absent here passes the limit alone,
#: so a new role stating arguments of its own fails until they are stated here too.
ROLE_ARGS = {
    "oneharness.toml": CODEX_CEILING_ARGS,
    "oneharness.board-live.toml": CODEX_CEILING_ARGS,
    "oneharness.follow-up.toml": FOLLOW_UP_CODEX_ARGS,
    "oneharness.judge.toml": CONNECTORS_OFF,
    "oneharness.design-doc-judge.toml": CONNECTORS_OFF,
    "oneharness.llmlint.toml": CONNECTORS_OFF,
    "oneharness.orchestrator.toml": CONNECTORS_OFF,
    "oneharness.pr-author.toml": CONNECTORS_OFF,
    "oneharness.review-reply.toml": CONNECTORS_OFF,
}

#: The identities whose own `args` replace their role's: a sealed run refuses every Codex
#: feature switch, so the judge's twin drops the connector one.
IDENTITY_ARGS: dict[tuple[str, str], tuple[str, ...]] = {
    ("oneharness.judge.toml", "codex:api-key"): (),
}

#: Codex, recording its argv beside itself rather than where a variable says, because the
#: shared app server is started with an environment of oneharness's own.
# llmlint: ignore-block[e2e_not_mocked] Codex is the paid provider, the one boundary doubled: a real one cannot report its own argv, and `oneharness` runs for real.  # noqa: E501 - a directive is one line
RECORDING_CODEX = f"""#!{sys.executable}
import json, pathlib, sys

if "--version" in sys.argv:
    print("codex-cli 0.0.0")
    raise SystemExit(0)
with pathlib.Path(__file__).with_name("launches.ndjson").open("a", encoding="utf-8") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
"""
# llmlint: ignore-end[e2e_not_mocked]


class Identity(NamedTuple):
    """One Codex identity one role config can run as."""

    config: Path
    name: str
    #: Whether it runs only inside a confidentiality domain, and so is never started here.
    sealed: bool

    @property
    def role_args(self) -> tuple[str, ...]:
        """What this identity passes Codex beside the limit."""
        role = self.config.name
        return IDENTITY_ARGS.get((role, self.name), ROLE_ARGS.get(role, ()))


def _identities(config: Path) -> tuple[Identity, ...]:
    """Every Codex identity `config` can run as: its chain's, and each variant it inherits."""
    chain = {
        name
        for name in harness_routing(config).get("harnesses", [])
        if name.partition(":")[0] == "codex"
    }
    variants = {
        f"codex:{variant}": declared.get("billing")
        for parent in reversed(extends_chain(config))
        for variant, declared in harness_routing(parent)
        .get("harness", {})
        .get("codex", {})
        .get("variant", {})
        .items()
        if "billing" in declared
    }
    return tuple(
        Identity(config, name, variants.get(name) == "api-key")
        for name in sorted(chain | {*variants})
    )


IDENTITIES = tuple(identity for config in ROLE_CONFIGS for identity in _identities(config))
STARTED = tuple(identity for identity in IDENTITIES if not identity.sealed)
#: Those a controlled turn can run as: oneharness refuses one for a role with a schema.
CONTROLLED = tuple(
    identity
    for identity in STARTED
    if not any("schema_file" in harness_routing(path) for path in extends_chain(identity.config))
)
SEALED = tuple(identity for identity in IDENTITIES if identity.sealed)


def _ids(identities: tuple[Identity, ...]) -> list[str]:
    return [f"{identity.config.name}-{identity.name}" for identity in identities]


# llmlint: ignore-block[shell_test_tiers_stay_split] A pytest journey, not a shell suite: it runs the `oneharness` this workspace's own lockfile installs into `.venv` against a local stand-in, the same tier and CLI as `test_codex_plugins_off_e2e.py` beside it.  # noqa: E501 - a directive is one line
def _run(
    tmp_path: Path, oneharness_bin: str, identity: Identity, *arguments: str
) -> subprocess.CompletedProcess[str]:
    """One `oneharness run` as `identity`, on a host holding no Codex but the recording one."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    codex = bin_dir / "codex"
    codex.write_text(RECORDING_CODEX, encoding="utf-8")
    codex.chmod(0o755)
    # Each variable a Codex variant maps in has to exist, or the identity is never tried.
    mapped = {
        source: tmp_path / source.lower()
        for parent in extends_chain(identity.config)
        for variant in harness_routing(parent)
        .get("harness", {})
        .get("codex", {})
        .get("variant", {})
        .values()
        for source in variant.get("env_from", {}).values()
    }
    # A grant naming an unset command is refused before anything is started; these run none.
    granted = {
        name: "/bin/true"
        for parent in extends_chain(identity.config)
        for name in re.findall(r"Bash\(\$(\w+)", parent.read_text(encoding="utf-8"))
    }
    for directory in (tmp_path / "home", *mapped.values()):
        directory.mkdir()
    return subprocess.run(
        [
            oneharness_bin,
            "run",
            "--config",
            str(identity.config),
            "--harness",
            identity.name,
            "--prompt",
            "record",
            "--format",
            "json",
            *arguments,
        ],
        cwd=REPO_ROOT,
        env={
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": str(tmp_path / "home"),
            "XDG_STATE_HOME": str(short_state.state_home(tmp_path)),
            **granted,
            **{name: str(directory) for name, directory in mapped.items()},
        },
        text=True,
        capture_output=True,
        timeout=e2e_timeout(60),
        check=False,
    )


# llmlint: ignore-end[shell_test_tiers_stay_split]


def _launched(tmp_path: Path) -> list[list[str]]:
    """Every argv Codex was started with for a turn. A usage probe, the `--stdio` server
    oneharness asks for quota alone, loads no instructions and takes no role's arguments."""
    log = tmp_path / "bin" / "launches.ndjson"
    if not log.exists():
        return []
    argvs = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    return [argv for argv in argvs if "--stdio" not in argv]


def _assert_whole_instructions(argv: list[str], identity: Identity) -> None:
    """`argv` carries one limit that `AGENTS.md` fits, then everything else the role passes,
    and after those nothing but the socket oneharness has a shared app server listen on."""
    limits = [word.partition("=")[2] for word in argv if word.startswith(f"{LIMIT_KEY}=")]
    assert len(limits) == 1, (
        f"{identity.config.name} launches {identity.name} with {len(limits)} {LIMIT_KEY} "
        f"settings, where one is what keeps Codex from cutting {INSTRUCTIONS.name}: {argv}"
    )
    size = INSTRUCTIONS.stat().st_size
    assert int(limits[0]) >= size, (
        f"{INSTRUCTIONS.name} is {size} bytes and {identity.config.name} launches "
        f"{identity.name} with {LIMIT_KEY}={limits[0]}, so Codex cuts its end with no "
        f"message: raise the limit in oneharness.identities.toml and every file restating it"
    )
    expected = ["-c", f"{LIMIT_KEY}={limits[0]}", *identity.role_args]
    passed = argv[argv.index(expected[1]) - 1 :]
    if "--listen" in passed:
        passed = passed[: passed.index("--listen")]
    assert passed == expected, (
        f"{identity.config.name} launches {identity.name} without exactly the arguments "
        f"that role passes, {expected}: {argv}"
    )


def _assert_every_launch(
    tmp_path: Path, ran: subprocess.CompletedProcess[str], identity: Identity, road: str
) -> None:
    launched = _launched(tmp_path)
    assert launched, f"{identity.name} never started Codex:\n{ran.stdout}\n{ran.stderr}"
    for argv in launched:
        assert argv[0] == road, argv
        _assert_whole_instructions(argv, identity)


@pytest.mark.parametrize("identity", STARTED, ids=_ids(STARTED))
def test_every_one_shot_codex_command_loads_all_of_the_instructions(
    tmp_path: Path, oneharness_bin: str, identity: Identity
) -> None:
    ran = _run(tmp_path, oneharness_bin, identity)

    _assert_every_launch(tmp_path, ran, identity, "exec")


@pytest.mark.parametrize("identity", CONTROLLED, ids=_ids(CONTROLLED))
def test_every_controlled_codex_command_loads_all_of_the_instructions(
    tmp_path: Path, oneharness_bin: str, identity: Identity
) -> None:
    ran = _run(tmp_path, oneharness_bin, identity, "--control", "--session", "instructions")

    _assert_every_launch(tmp_path, ran, identity, "app-server")


@pytest.mark.parametrize("identity", SEALED, ids=_ids(SEALED))
def test_every_sealed_codex_command_loads_all_of_the_instructions(
    tmp_path: Path, oneharness_bin: str, identity: Identity
) -> None:
    # Stated, because a read-only role refuses the file tools the worker's twin is granted;
    # the mode decides the sandbox and none of the arguments read here.
    ran = _run(tmp_path, oneharness_bin, identity, "--mode", "default", "--print-command")

    assert ran.returncode == 0, ran.stderr
    (planned,) = json.loads(ran.stdout)["results"]
    _assert_whole_instructions(planned["command"], identity)


def test_every_role_with_arguments_of_its_own_is_a_role_in_the_tree() -> None:
    """A renamed role would leave its row behind and be held to the limit alone."""
    assert set(ROLE_ARGS) <= {config.name for config in ROLE_CONFIGS}
