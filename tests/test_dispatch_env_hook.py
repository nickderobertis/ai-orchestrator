"""`scripts/dispatch-env-hook.sh` prints what the driver-start resolvers establish.

The engine spawns it immediately before every node-scope dispatch and overlays the one
JSON document it prints on the driver's environment for that child alone — the seam
ai-orchestrator#1109 asked for, because a live driver re-reads its harness routing at
dispatch time but kept the environment it started with, so an `env_from` indirection
added while a run was live failed the run's next dispatch at provider startup.

Two properties are held here, and both are held on the real script under a real bash
in an environment built from nothing. The document is exactly the shape onepipeline's
`docs/contract.md` (**Dispatch-env hook**) accepts, `{"version": 1, "env": {...}}` with
every value a string, and its members are the variables the resolvers establish at
driver start: the checkout's `.env` credentials, every Claude identity's config
directory, the alternate Codex home, the checkout's template root and the plan store's
non-interactive setting. And there is one definition of which resolvers
those are — `scripts/dispatch-env.sh` — that both the wrapper's driver-start arm and the
hook source, so a resolver added to one cannot be missing from the other.
`tests/e2e/launch_monitor_observer/test_orchestrate_launch_e2e.py` drives the hook through a
real launch.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from orchestrator import npm_installs
from orchestrator.root import REPO_ROOT

HOOK = REPO_ROOT / "scripts" / "dispatch-env-hook.sh"
DEFINITION = REPO_ROOT / "scripts" / "dispatch-env.sh"
LAUNCH_WRAPPER = REPO_ROOT / "scripts" / "onepipeline.sh"
#: The one review command, which runs its judges under the same identity configs a dispatch
#: does and so establishes their environment through the same definition (ai-orchestrator#2547).
REVIEW = REPO_ROOT / "scripts" / "review-plan-item.sh"
#: The drafting command, which reads the node a drafted follow-up's author label names.
DRAFT_COMMAND = REPO_ROOT / "scripts" / "follow-up-draft.sh"
#: The name the engine hands its dispatch-env hook the node under.
NODE_ID_ENV = "ONEPIPELINE_NODE_ID"

#: The resolvers `scripts/dispatch-env.sh` names, as `<helper>:<function>`, read off the
#: file rather than restated: the table there is the one definition and this module
#: holds both sourcing scripts to it.
RESOLVER_ENTRY = re.compile(r'^\s*"([a-z-]+\.sh):([a-z_]+)"\s*$', re.MULTILINE)

#: Every Claude identity's indirection, as `scripts/claude-alt-config-dir.sh` declares
#: them; each one is a member of the document whatever the host holds.
CLAUDE_INDIRECTIONS = (
    "ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR",
    "ORCHESTRATOR_CLAUDE_ALT2_CONFIG_DIR",
    "ORCHESTRATOR_CLAUDE_ALT3_CONFIG_DIR",
    "ORCHESTRATOR_CLAUDE_ALT4_CONFIG_DIR",
    "ORCHESTRATOR_CLAUDE_PRIMARY_BACKUP_CONFIG_DIR",
    "ORCHESTRATOR_CLAUDE_PRIMARY_CONFIG_DIR",
)
CODEX_INDIRECTION = "ORCHESTRATOR_CODEX_ALT_HOME"
#: The host root `onepipeline template` reads, and the plan store's prompt switch, as
#: `scripts/template-env.sh` establishes them.
TEMPLATE_ROOT = "ONEPIPELINE_TEMPLATE_ROOT"
INTERACTIVE = "ONETASKGRAPH_INTERACTIVE"
#: The decline seam `scripts/decline-ruling-env.sh` establishes: the path of the wrapper a
#: worker, its judge or a planner declines a manager's ruling through, in the hook's own
#: checkout.
DECLINE_RULING = "ORCHESTRATOR_DECLINE_RULING"
DECLINE_WRAPPER = "decline-ruling.sh"

#: What `scripts/phi-sealed-env.sh` establishes for the `phi` domain's sealed runs and
#: export checks: the absolute path of each command a sealed twin is granted, the plugin
#: directory, this checkout's two export checks, and the twins' key indirections, empty
#: where `.env` holds no key, as no checkout here does.
PHI_COMMANDS = (
    "GIT",
    "JUST",
    "UV",
    "ONEANONYMIZER",
    "RG",
    "GREP",
    "FIND",
    "LS",
    "CAT",
    "HEAD",
    "TAIL",
    "WC",
    "DIFF",
    "SED",
    "JQ",
)
PHI_NAMES = (
    *(f"ORCHESTRATOR_PHI_BIN_{name}" for name in PHI_COMMANDS),
    "ONEANONYMIZER_PLUGINS_DATA_DIR",
    "ORCHESTRATOR_PHI_DEIDENTIFY_CHECK",
    "ORCHESTRATOR_PHI_EXPORT_JUDGE",
    "PHI_QUICK_SCAN",
)
PHI_KEYS = ("ORCHESTRATOR_PHI_ANTHROPIC_API_KEY", "ORCHESTRATOR_PHI_OPENAI_API_KEY")

#: An environment variable name, which is what every member of `env` has to be.
VARIABLE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class Ran(NamedTuple):
    """One run of the hook: its exit, the bytes it printed, and its diagnostics."""

    returncode: int
    stdout: str
    stderr: str


def _checkout(root: Path) -> Path:
    """A checkout-shaped directory holding the hook and everything it sources.

    Copied rather than run in place so that the `.env` the credentials resolver reads —
    the file beside `scripts/` — is this test's own and never the tree's. The template
    root's registration is copied too, because the template resolver refuses a checkout
    without one.
    """
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    (root / "templates").mkdir()
    (root / "templates" / "templates.yaml").write_bytes(
        (REPO_ROOT / "templates" / "templates.yaml").read_bytes()
    )
    for name in ("dispatch-env-hook.sh", "dispatch-env.sh", DECLINE_WRAPPER, *_resolver_helpers()):
        copied = scripts / name
        copied.write_bytes((REPO_ROOT / "scripts" / name).read_bytes())
        copied.chmod(0o755)
    return root


def _resolver_helpers() -> tuple[str, ...]:
    """The helpers the definition names, in order."""
    return tuple(helper for helper, _ in RESOLVER_ENTRY.findall(DEFINITION.read_text("utf-8")))


def _run(checkout: Path, environment: dict[str, str], *arguments: str) -> Ran:
    """Run the hook as the engine does: the command itself, in a stated environment."""
    home = environment.get("HOME")
    if home is not None:
        Path(home).mkdir(exist_ok=True)
    completed = subprocess.run(
        [str(checkout / "scripts" / "dispatch-env-hook.sh"), *arguments],
        env={"PATH": "/usr/bin:/bin", **environment},
        cwd=checkout,
        text=True,
        capture_output=True,
        check=False,
    )
    return Ran(completed.returncode, completed.stdout, completed.stderr)


def _env(ran: Ran) -> dict[str, str]:
    """The `env` of the one document a successful run printed, held to the contract's shape.

    Parsed as pairs rather than with a bare `json.loads`, which keeps the last of two
    members of one name and says nothing, while a member named twice is malformed to
    the engine.
    """
    assert ran.returncode == 0, ran.stderr
    lines = ran.stdout.splitlines()
    assert len(lines) == 1, f"the hook printed {len(lines)} lines, not one document:\n{ran.stdout}"
    pairs: list[tuple[str, object]] = json.loads(lines[0], object_pairs_hook=lambda kv: kv)
    # llmlint: ignore[contracts_have_one_source_or_a_drift_gate] The shape is the engine's, and the installed engine does not carry the hook yet; the launch journeys drive the real reader once it does.  # noqa: E501
    assert [name for name, _ in pairs] == ["version", "env"], pairs
    version, members = (value for _, value in pairs)
    assert version == 1, pairs
    assert isinstance(members, list), pairs
    names = [name for name, _ in members]
    assert len(names) == len(set(names)), f"a member is named twice: {names}"
    for name, value in members:
        assert VARIABLE_NAME.match(name), f"{name!r} is not an environment variable name"
        assert isinstance(value, str), f"{name} carries {value!r}, which is not a string"
    return dict(members)


def test_the_document_carries_what_the_resolvers_establish(tmp_path: Path) -> None:
    """Every identity indirection, the Codex home, the template names and each `.env` name."""
    checkout = _checkout(tmp_path / "checkout")
    (checkout / ".env").write_text(
        'GH_PROJECTS_TOKEN="planted-by-the-hook-test"\nGH_PROJECTS_OWNER=nickderobertis\n',
        encoding="utf-8",
    )
    home = tmp_path / "home"

    env = _env(_run(checkout, {"HOME": str(home)}))
    phi = {name: env.pop(name) for name in PHI_NAMES}
    assert {name: env.pop(name) for name in PHI_KEYS} == dict.fromkeys(PHI_KEYS, "")

    # The copied checkout has no origin for onevcs to resolve to the canonical checkout,
    # so the plugin directory is exported empty rather than failing the launch.
    assert phi.pop("ONEANONYMIZER_PLUGINS_DATA_DIR") == ""
    assert all(Path(value).is_absolute() for value in phi.values()), phi
    assert phi["ORCHESTRATOR_PHI_DEIDENTIFY_CHECK"] == str(
        checkout / "scripts" / "phi-export-check.sh"
    )
    assert phi["ORCHESTRATOR_PHI_EXPORT_JUDGE"] == str(checkout / "scripts" / "phi-export-judge.sh")
    assert phi["PHI_QUICK_SCAN"] == str(checkout / "scripts" / "phi-quick-scan.sh")
    assert env == {
        "GH_PROJECTS_TOKEN": "planted-by-the-hook-test",
        "GH_PROJECTS_OWNER": "nickderobertis",
        "ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR": str(home / ".claude-alt"),
        "ORCHESTRATOR_CLAUDE_ALT2_CONFIG_DIR": str(home / ".claude-alt2"),
        "ORCHESTRATOR_CLAUDE_ALT3_CONFIG_DIR": str(home / ".claude-alt3"),
        "ORCHESTRATOR_CLAUDE_ALT4_CONFIG_DIR": str(home / ".claude-alt4"),
        "ORCHESTRATOR_CLAUDE_PRIMARY_BACKUP_CONFIG_DIR": str(home / ".claude-primary-backup"),
        "ORCHESTRATOR_CLAUDE_PRIMARY_CONFIG_DIR": str(home / ".claude"),
        CODEX_INDIRECTION: str(home / ".codex-alt"),
        TEMPLATE_ROOT: str(checkout / "templates"),
        INTERACTIVE: "false",
        DECLINE_RULING: str(checkout / "scripts" / DECLINE_WRAPPER),
    }
    # The Codex resolver's one side effect, which the hook has to keep: an absent home
    # falls through as `auth` and a missing one hard-fails.
    assert (home / ".codex-alt").is_dir()


def test_without_a_credentials_file_the_document_carries_the_indirections_alone(
    tmp_path: Path,
) -> None:
    checkout = _checkout(tmp_path / "checkout")

    env = _env(_run(checkout, {"HOME": str(tmp_path / "home")}))

    assert tuple(env) == (
        *CLAUDE_INDIRECTIONS,
        CODEX_INDIRECTION,
        TEMPLATE_ROOT,
        INTERACTIVE,
        DECLINE_RULING,
        *PHI_NAMES[:-4],
        *PHI_KEYS,
        *PHI_NAMES[-4:],
    )


def test_the_api_keys_reach_only_their_phi_indirections_and_an_exported_one_wins(
    tmp_path: Path,
) -> None:
    """The `.env` keys become the indirections the `phi` domain's API-key twins read.

    A key the launching environment already exports as the indirection wins over the
    file, as every credential the environment holds does; the other is the file's.
    """
    checkout = _checkout(tmp_path / "checkout")
    (checkout / ".env").write_text(
        "ANTHROPIC_API_KEY=planted-anthropic-from-the-file\n"
        "OPENAI_API_KEY=planted-openai-from-the-file\n",
        encoding="utf-8",
    )

    env = _env(
        _run(
            checkout,
            {
                "HOME": str(tmp_path / "home"),
                "ORCHESTRATOR_PHI_OPENAI_API_KEY": "planted-openai-from-the-environment",
            },
        )
    )

    assert {name: env[name] for name in PHI_KEYS} == {
        "ORCHESTRATOR_PHI_ANTHROPIC_API_KEY": "planted-anthropic-from-the-file",
        "ORCHESTRATOR_PHI_OPENAI_API_KEY": "planted-openai-from-the-environment",
    }


def test_a_command_found_only_through_a_relative_path_entry_is_never_granted(
    tmp_path: Path,
) -> None:
    """A sealed grant names an absolute executable, so a command `PATH` finds only through
    a relative entry is treated as not installed and named where `uv tool` would put it."""
    checkout = _checkout(tmp_path / "checkout")
    relative = checkout / "relative-bin"
    relative.mkdir()
    (relative / "rg").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (relative / "rg").chmod(0o755)
    home = tmp_path / "home"

    env = _env(_run(checkout, {"HOME": str(home), "PATH": "relative-bin:/usr/bin:/bin"}))

    assert env["ORCHESTRATOR_PHI_BIN_RG"] == str(home / ".local" / "bin" / "rg")
    assert env["ORCHESTRATOR_PHI_BIN_SED"].startswith("/"), env["ORCHESTRATOR_PHI_BIN_SED"]


def test_a_checkout_whose_decline_wrapper_is_not_runnable_is_refused_by_the_hook(
    tmp_path: Path,
) -> None:
    """No document at all, rather than a dispatch told to decline through a command that
    names nothing: the seam's helper refuses, naming the wrapper and the repair."""
    checkout = _checkout(tmp_path / "checkout")
    (checkout / "scripts" / DECLINE_WRAPPER).chmod(0o644)

    ran = _run(checkout, {"HOME": str(tmp_path / "home")})

    assert ran.returncode == 2, ran
    assert ran.stdout == ""
    assert "the decline-ruling wrapper is not an executable file at" in ran.stderr, ran.stderr
    assert str(checkout / "scripts" / DECLINE_WRAPPER) in ran.stderr


def test_the_node_the_engine_names_is_passed_on_to_the_dispatch(tmp_path: Path) -> None:
    """`ONEPIPELINE_NODE_ID` reaches the dispatch by the name a drafted follow-up reads.

    The engine names the node to this hook and to nothing it dispatches, so the hook is the
    one place it can be passed on; a hook something else ran names no node at all.
    """
    checkout = _checkout(tmp_path / "checkout")
    home = str(tmp_path / "home")

    env = _env(_run(checkout, {"HOME": home, NODE_ID_ENV: "lane/one"}))

    assert env[NODE_ID_ENV] == "lane/one"
    assert NODE_ID_ENV not in _env(_run(checkout, {"HOME": home}))
    assert f"${{{NODE_ID_ENV}:-}}" in DRAFT_COMMAND.read_text(encoding="utf-8")


def test_the_template_root_is_the_hooks_own_checkout_whatever_the_environment_held(
    tmp_path: Path,
) -> None:
    """A dispatch reads the launching checkout's templates, and is never left prompting.

    Both are set over what the driver inherited: a root some shell had exported, or a
    person's interactive setting, would otherwise reach every dispatch.
    """
    checkout = _checkout(tmp_path / "checkout")
    environment = {
        "HOME": str(tmp_path / "home"),
        TEMPLATE_ROOT: str(tmp_path / "somebody-elses-templates"),
        INTERACTIVE: "true",
    }

    env = _env(_run(checkout, environment))

    assert env[TEMPLATE_ROOT] == str(checkout / "templates")
    assert env[INTERACTIVE] == "false"


def test_a_checkout_without_its_template_registration_is_refused_by_the_hook(
    tmp_path: Path,
) -> None:
    """No document at all, rather than a dispatch whose templates silently resolve to none."""
    checkout = _checkout(tmp_path / "checkout")
    (checkout / "templates" / "templates.yaml").unlink()

    ran = _run(checkout, {"HOME": str(tmp_path / "home")})

    assert ran.returncode == 2, ran.stdout
    assert ran.stdout == "", "a refused run printed a document the engine would overlay"
    assert ran.stderr.startswith("dispatch-env-hook: "), ran.stderr
    assert "templates.yaml" in ran.stderr


def test_the_environment_wins_over_the_credentials_file_as_it_does_at_driver_start(
    tmp_path: Path,
) -> None:
    """The document says what the driver-start arm exported, and that arm keeps an export."""
    checkout = _checkout(tmp_path / "checkout")
    (checkout / ".env").write_text("GH_PROJECTS_OWNER=from-the-file\n", encoding="utf-8")
    environment = {
        "HOME": str(tmp_path / "home"),
        "GH_PROJECTS_OWNER": "from-the-environment",
        "ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR": str(tmp_path / "an-override"),
    }

    env = _env(_run(checkout, environment))

    assert env["GH_PROJECTS_OWNER"] == "from-the-environment"
    assert env["ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR"] == str(tmp_path / "an-override")


def _flow_program_environment(checkout: Path, environment: dict[str, str]) -> dict[str, str]:
    """What a program `scripts/onepipeline.sh flow run` starts is handed, as `env` prints it.

    The wrapper and every script it sources are the checkout's real ones; only the engine is
    doubled, at its installed binary, by one that runs the flow's program as `flow run` does.
    """
    for name in ("onepipeline.sh", "launcher-session.sh"):
        copied = checkout / "scripts" / name
        copied.write_bytes((REPO_ROOT / "scripts" / name).read_bytes())
        copied.chmod(0o755)
    engine = checkout / "node_modules" / npm_installs.ENGINE.relative_to(npm_installs.NODE_MODULES)
    engine.parent.mkdir(parents=True, exist_ok=True)
    engine.write_text(
        '#!/usr/bin/env bash\nwhile [ "$1" != -- ]; do shift; done\nshift\nexec "$@"\n',
        encoding="utf-8",
    )
    engine.chmod(0o755)
    Path(environment["HOME"]).mkdir(exist_ok=True)
    printed = checkout / "flow-program.env"
    completed = subprocess.run(
        [str(checkout / "scripts" / "onepipeline.sh"), "flow", "run", "--name", "f", "--"]
        + ["bash", "-c", 'env -0 >"$0"', str(printed)],
        env={"PATH": "/usr/bin:/bin", "CLAUDE_CODE_SESSION_ID": "hook-test", **environment},
        cwd=checkout,
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    pairs = printed.read_text("utf-8").split("\0")
    return dict(pair.split("=", 1) for pair in pairs if pair)


def test_a_flow_hands_its_program_what_a_launch_establishes(tmp_path: Path) -> None:
    """A `flow run` runs the definition a `start` does, so its program carries the `.env`
    credentials — an exported name winning — beside everything else the hook documents.

    Without it a flow's own launcher, `onefollowup comments answer` among them, refuses on a
    board credential the operator did not load by hand.
    """
    checkout = _checkout(tmp_path / "checkout")
    (checkout / ".env").write_text(
        "GH_PROJECTS_TOKEN=only-in-the-file\nGH_PROJECTS_OWNER=from-the-file\n", encoding="utf-8"
    )
    environment = {"HOME": str(tmp_path / "home"), "GH_PROJECTS_OWNER": "from-the-environment"}

    documented = _env(_run(checkout, dict(environment)))
    program = _flow_program_environment(checkout, dict(environment))

    assert program["GH_PROJECTS_TOKEN"] == "only-in-the-file"
    assert program["GH_PROJECTS_OWNER"] == "from-the-environment"
    assert {name: program.get(name) for name in documented} == documented


def test_a_value_json_reserves_round_trips_and_a_name_is_printed_once(tmp_path: Path) -> None:
    """Quotes, backslashes and control characters are escaped; a repeated name is one member.

    A `.env` may spell a name twice, and a name it defines may be one the identity helpers
    also export; a JSON object naming a member twice is a malformed document to the engine.
    """
    checkout = _checkout(tmp_path / "checkout")
    awkward = 'a "quoted" \\ back\\slash\ttab — naïve ✓'
    (checkout / ".env").write_text(
        f"AWKWARD='{awkward}'\nAWKWARD=again\nORCHESTRATOR_CODEX_ALT_HOME={tmp_path}/codex\n",
        encoding="utf-8",
    )

    env = _env(_run(checkout, {"HOME": str(tmp_path / "home")}))

    assert env["AWKWARD"] == awkward
    assert list(env).count(CODEX_INDIRECTION) == 1
    assert env[CODEX_INDIRECTION] == f"{tmp_path}/codex"


def test_a_value_that_is_not_utf8_is_refused_by_name_without_its_bytes(tmp_path: Path) -> None:
    """Bytes JSON cannot carry refuse the document, naming the variable and nothing else."""
    checkout = _checkout(tmp_path / "checkout")
    (checkout / ".env").write_bytes(b"MOJIBAKE=abc\xff\xfedef\n")

    ran = _run(checkout, {"HOME": str(tmp_path / "home")})

    assert ran.returncode == 2, ran.stdout
    assert ran.stdout == "", "a refused run printed a document the engine would overlay"
    assert "MOJIBAKE" in ran.stderr
    assert "not well-formed UTF-8" in ran.stderr
    assert "abc" not in ran.stderr and "def" not in ran.stderr, ran.stderr


def test_a_resolvers_refusal_prints_no_document_and_names_the_hook(tmp_path: Path) -> None:
    """A relative override is the identity resolver's to refuse, attributed to the hook."""
    checkout = _checkout(tmp_path / "checkout")

    ran = _run(
        checkout,
        {"HOME": str(tmp_path / "home"), "ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR": "relative/dir"},
    )

    assert ran.returncode == 2, ran.stdout
    assert ran.stdout == "", "a refused run printed a document the engine would overlay"
    assert ran.stderr.startswith("dispatch-env-hook: "), ran.stderr
    assert "ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR" in ran.stderr
    assert "relative/dir" not in ran.stderr


def test_a_malformed_credentials_line_is_refused_without_its_value(tmp_path: Path) -> None:
    checkout = _checkout(tmp_path / "checkout")
    (checkout / ".env").write_text("GOOD=fine\n=no-name-planted-secret\n", encoding="utf-8")

    ran = _run(checkout, {"HOME": str(tmp_path / "home")})

    assert ran.returncode == 2, ran.stdout
    assert ran.stdout == ""
    assert "line 2" in ran.stderr
    assert "no-name-planted-secret" not in ran.stderr


def test_an_argument_is_refused_before_anything_is_resolved(tmp_path: Path) -> None:
    checkout = _checkout(tmp_path / "checkout")
    home = tmp_path / "home"

    ran = _run(checkout, {"HOME": str(home)}, "--help")

    assert ran.returncode == 2
    assert ran.stdout == ""
    assert "takes no arguments" in ran.stderr
    assert "dispatch_env_hook" in ran.stderr
    assert not (home / ".codex-alt").exists(), "a refused run still ran a resolver"


def test_every_resolver_in_the_table_has_an_arm_recording_what_it_established() -> None:
    """The table and the `case` that reads each resolver's names cannot drift apart.

    A resolver added to the table without an arm would run and hand nothing on, which
    the hook could not tell from a resolver that establishes nothing.
    """
    definition = DEFINITION.read_text("utf-8")
    arms = re.findall(r"^\s+([a-z_]+)\)\s*$", definition, re.MULTILINE)

    assert sorted(arms) == sorted(function for _, function in RESOLVER_ENTRY.findall(definition))


def test_the_definition_names_the_resolvers_the_driver_start_arm_ran() -> None:
    """The table is the whole list, and each entry is a helper beside it with that function."""
    entries = RESOLVER_ENTRY.findall(DEFINITION.read_text("utf-8"))

    assert entries == [
        ("credentials-env.sh", "export_host_credentials"),
        ("claude-alt-config-dir.sh", "resolve_claude_alt_config_dir"),
        ("codex-alt-home.sh", "ensure_codex_alt_home"),
        ("template-env.sh", "export_template_root"),
        ("template-env.sh", "export_noninteractive_plan_store"),
        ("decline-ruling-env.sh", "export_decline_ruling"),
        ("phi-sealed-env.sh", "export_phi_sealed_environment"),
    ]
    for helper, function in entries:
        source = (REPO_ROOT / "scripts" / helper).read_text("utf-8")
        assert re.search(rf"^{function}\(\) \{{", source, re.MULTILINE), (
            f"scripts/{helper} does not define {function}, which the definition names"
        )


@pytest.mark.parametrize("script", [LAUNCH_WRAPPER, HOOK, REVIEW], ids=lambda path: path.name)
def test_every_sourcing_script_runs_the_resolvers_through_the_one_definition(script: Path) -> None:
    """Neither the driver-start arm, the hook nor the review names a resolver of its own.

    The failure this closes is the one the definition exists for: a resolver added to
    the wrapper and not to the hook — or the reverse — is exactly the drift that makes a
    dispatch's environment differ from its driver's again.
    """
    source = script.read_text("utf-8")
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
    # The one resolver the wrapper also runs outside a launch: every verb it makes names
    # the template root, a read-only `template resolve` included, which the definition's
    # launch-only arm never reaches. It is still in the definition, so the hook carries it.
    if script == LAUNCH_WRAPPER:
        assert '. "$script_dir/template-env.sh"\nexport_template_root onepipeline' in code
        code = code.replace('. "$script_dir/template-env.sh"', "").replace(
            "export_template_root onepipeline", ""
        )

    assert "export_dispatch_environment" in code, f"{script.name} never runs the definition"
    for helper, function in RESOLVER_ENTRY.findall(DEFINITION.read_text("utf-8")):
        assert helper not in code, f"{script.name} sources {helper} beside the definition"
        assert function not in code, f"{script.name} calls {function} beside the definition"


def test_the_hook_is_executable_and_named_by_the_wrapper() -> None:
    """The launch config every `start` names declares it, so it has to be runnable as a command."""
    assert os.access(HOOK, os.X_OK), f"{HOOK.name} is not executable"
    launch_config = REPO_ROOT / "config" / "onepipeline.launch.yaml"
    assert "\ndispatch_env_hook: scripts/dispatch-env-hook.sh\n" in launch_config.read_text("utf-8")
    assert "--launch-config" in LAUNCH_WRAPPER.read_text("utf-8")
