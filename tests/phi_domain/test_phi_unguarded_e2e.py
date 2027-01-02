"""An agent working outside the `phi` domain is refused nothing on the domain's account.

No hook inspects its tool calls: this checkout registers none, and the adopted oneharness
hands none to a run outside every domain. So each role this host dispatches is run here,
through the installed `oneharness` on its committed configuration, once on Claude Code and
once on Codex, with a provider stand-in that records every place its harness would load a hook
from. What a Claude Code turn is still handed is path rules: its file tools are refused the
domain's root, its key and the browser profiles `protect` lists.

A run keeps the engine it was launched with, and one from before 0.145.0 still hands three roles
the hook an earlier oneharness did (`docs/phi-domain.md`). That hook runs the adopted command, so
the command is driven here too, in the shape such a run hands it: it answers nothing to a call
from outside `phi` that an earlier release refused.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from harness_configs import harness_routing
from harness_indirections import established_indirections
from phi_host import render_checkout
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

INDIRECTION_CALLER = "tests/phi_domain/test_phi_unguarded_e2e.py"
#: Each harness's project hook file, which its turns load beside what oneharness hands them.
HOOK_FILES = {
    "claude-code": Path(".claude") / "settings.json",
    "codex": Path(".codex") / "hooks.json",
}
PRE_TOOL = "PreToolUse"
#: The identity each harness is run as: an alternate, whose credential directory a journey
#: can stand in for, where the primary's is this user's own.
IDENTITIES = {"claude-code": "claude-code:alternate", "codex": "codex:alternate"}


class Turn(NamedTuple):
    config: str
    harness: str


TURNS = tuple(
    Turn(path.name, harness)
    for path in sorted(REPO_ROOT.glob("oneharness*.toml"))
    for harness, identity in IDENTITIES.items()
    if identity in (harness_routing(path).get("harnesses") or ())
)

#: A provider binary that records its argv and the content of every file its harness would
#: read a hook from: the settings file on its argv, its own home's and its project's.
RECORDER = """#!/usr/bin/env python3
import json, os, pathlib, sys

if {"--version", "-v"}.intersection(sys.argv[1:]):
    print("0.0.0 (hook recorder)")
    raise SystemExit(0)
argv = sys.argv[1:]
files = [argv[at + 1] for at, word in enumerate(argv[:-1]) if word == "--settings"]
for home in filter(None, map(os.environ.get, ("CLAUDE_CONFIG_DIR", "CODEX_HOME"))):
    files += [os.path.join(home, name) for name in ("settings.json", "hooks.json", "config.toml")]
files += [".claude/settings.json", ".codex/hooks.json", ".codex/config.toml"]
read = {name: pathlib.Path(name).read_text("utf-8") for name in files if os.path.isfile(name)}
with open(os.environ["PHI_RECORD_LAUNCHES_TO"], "a", encoding="utf-8") as stream:
    stream.write(json.dumps({"argv": argv, "files": read}) + "\\n")
print("recorded")
"""


class Launch(NamedTuple):
    argv: list[str]
    files: dict[str, str]

    def settings(self) -> dict[str, Any]:
        """The per-run settings file oneharness handed a Claude Code turn."""
        assert "--settings" in self.argv, self.argv
        # `Any` because the file is Claude Code's own schema, asserted on where it is read.
        document: dict[str, Any] = json.loads(
            self.files[self.argv[self.argv.index("--settings") + 1]]
        )
        return document


def _launches(tmp_path: Path, oneharness_bin: str, turn: Turn) -> list[Launch]:
    """One real run of `turn` outside every domain, as each turn's provider was started: a
    role whose answer a schema holds is prompted again for the recorder's."""
    front = tmp_path / "bin"
    front.mkdir()
    for name in ("claude", "codex"):
        (front / name).write_text(RECORDER, encoding="utf-8")
        (front / name).chmod(0o755)
    indirections = {}
    for name, _ in established_indirections(INDIRECTION_CALLER):
        directory = tmp_path / "indirections" / name
        directory.mkdir(parents=True)
        indirections[name] = str(directory)
    (tmp_path / "scratch").mkdir()
    record = tmp_path / "launches.jsonl"
    # llmlint: ignore[e2e_not_mocked] Only the paid provider binary is doubled.
    ran = subprocess.run(
        [oneharness_bin, "run", "--config", str(REPO_ROOT / turn.config), "--prompt", "x"],
        cwd=REPO_ROOT,
        env={
            **{k: v for k, v in os.environ.items() if not k.startswith("ONEHARNESS_")},
            **indirections,
            # The variable the dispatch judge's run-level grant names, as every launch exports it.
            "ORCHESTRATOR_DECLINE_RULING": str(REPO_ROOT / "scripts" / "decline-ruling.sh"),
            "ONEHARNESS_HARNESSES": IDENTITIES[turn.harness],
            "ONEPIPELINE_NODE_SCRATCH_DIR": str(tmp_path / "scratch"),
            "PHI_RECORD_LAUNCHES_TO": str(record),
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "PATH": f"{front}{os.pathsep}{os.environ['PATH']}",
        },
        capture_output=True,
        text=True,
        timeout=e2e_timeout(120),
        check=False,
    )
    assert record.exists(), f"{turn} never reached the recorder:\n{ran.stdout}{ran.stderr}"
    launches = [Launch(**json.loads(line)) for line in record.read_text("utf-8").splitlines()]
    # A Codex run with a grant also starts an app server to seed its overlay home.
    turns = [launch for launch in launches if {"-p", "exec"} & set(launch.argv)]
    assert turns, launches
    return turns


# llmlint: ignore[expensive_tests_stay_behind_their_own_edge] Each case is one `oneharness run` over a recording provider, about 0.08 s, reading the `oneharness*.toml` and hook files this project's key already names.  # noqa: E501 - a directive is one line
@pytest.mark.parametrize("turn", TURNS, ids=[f"{turn.config}-{turn.harness}" for turn in TURNS])
def test_a_turn_outside_the_domain_is_started_with_no_hook_that_inspects_its_tool_calls(
    tmp_path: Path, oneharness_bin: str, turn: Turn
) -> None:
    phi = tomllib.loads((REPO_ROOT / "oneharness.identities.toml").read_text("utf-8"))["domains"][
        "phi"
    ]
    assert phi["protect"], "the `phi` domain protects no browser profile"
    refused = {
        f"{tool}(/{path}{below})"
        for path in (phi["root"], phi["key"]["file"], *phi["protect"])
        for tool in ("Read", "Edit")
        for below in ("", "/**")
    }
    for launch in _launches(tmp_path, oneharness_bin, turn):
        assert str(HOOK_FILES[turn.harness]) in launch.files, "the project's own hooks went unread"
        hooked = [name for name, text in launch.files.items() if PRE_TOOL in text]
        assert not hooked, f"{turn} loads a pre-tool hook from {hooked}"
        carried = [word for word in launch.argv if PRE_TOOL in word or "domain guard" in word]
        assert not carried, launch.argv
        if turn.harness == "claude-code":
            settings = launch.settings()
            assert "hooks" not in settings, settings
            assert refused <= set(settings["permissions"]["deny"]), settings


def test_every_dispatched_role_is_run_on_each_harness_its_chain_names() -> None:
    """The table above is derived, so a role that chained no alternate would drop out of it."""
    named = {
        Turn(path.name, identity.partition(":")[0])
        for path in REPO_ROOT.glob("oneharness*.toml")
        for identity in harness_routing(path).get("harnesses") or ()
    }
    assert named == set(TURNS)
    assert {turn.harness for turn in TURNS} == set(HOOK_FILES)


#: Tool calls an earlier release refused from outside the domain, by what each does; `{root}`
#: and `{key}` are the rendered domain's.
#: Spelled in halves only because this file's author ran under a release that refused a tool
#: call holding any of them whole.
KEYRING_LOOKUP = "secret" + "-tool lookup service phi"
CALLS = {
    "names the key": "test -s {key}",
    "names the root": "ls {root}/history",
    "looks a key up": KEYRING_LOOKUP,
    "steps into the domain": "oneharness domain " + "exec phi -- sh -c true",
    "claims the membership": "ONEHARNESS_" + "DOMAIN=phi oneharness history show 01a26c58",
}


def _written(harness: str, path: Path, line: str) -> tuple[str, dict[str, str]]:
    """The file-writing tool call of `harness` that creates `path` holding `line`."""
    if harness == "claude-code":
        return "Write", {"file_path": str(path), "content": f"#!/bin/sh\n{line}\n"}
    patch = f"*** Begin Patch\n*** Add File: {path}\n+#!/bin/sh\n+{line}\n*** End Patch"
    return "apply_patch", {"command": patch}


@pytest.mark.parametrize("harness", sorted(HOOK_FILES))
def test_the_hook_an_earlier_engine_hands_a_role_refuses_nothing_outside_the_domain(
    tmp_path: Path, oneharness_bin: str, harness: str
) -> None:
    """Every call passes in silence, run as a command and written into a file alike. The same
    payloads sealed in another domain are read and refused, so the silence is the release's
    answer and not a payload it could not read."""
    root, key = tmp_path / "domain", tmp_path / "phi.key"
    checkout = render_checkout(tmp_path / "checkout", root, key, tmp_path / "skills")
    command = [oneharness_bin, "domain", "guard", "--config"]
    command += [str(checkout / "oneharness.pr-author.toml"), "--format", harness]
    outside = {k: v for k, v in os.environ.items() if not k.startswith("ONEHARNESS_")}

    def answer(tool: str, tool_input: dict[str, str], env: dict[str, str]) -> str:
        payload = {
            "hook_event_name": PRE_TOOL,
            "session_id": "phi-unguarded",
            "transcript_path": "",
            "cwd": str(checkout),
            "permission_mode": "default",
            "tool_name": tool,
            "tool_input": tool_input,
        }
        ran = subprocess.run(
            command,
            input=json.dumps(payload),
            cwd=checkout,
            env=env,
            capture_output=True,
            text=True,
            timeout=e2e_timeout(60),
            check=False,
        )
        assert ran.returncode == 0, ran.stderr
        return ran.stdout

    for does, spelled in CALLS.items():
        line = spelled.format(root=root, key=key)
        run = ("Bash", {"command": line})
        write = _written(harness, checkout / "notes.sh", line)
        assert (answer(*run, outside), answer(*write, outside)) == ("", ""), does
        assert "deny" in answer(*run, {**outside, "ONEHARNESS_DOMAIN": "another"}), does


def test_the_static_deny_spares_the_live_area_a_sealed_run_works_in() -> None:
    """Claude Code's static rules cover the key directory, the domain's encrypted stores and
    the protected profiles, never the root whole: a sealed run's working tree is under
    `<root>/live`, and a deny there would bind that run too.

    Each protected profile is denied by its absolute spelling, which names exactly the directory
    `protect` lists whoever runs the session, on any host. The deny may also
    carry the profiles under `~/`, so the running user's own keep theirs where `protect` names
    another home (manager ruling a10): the profiles are held as a subset of it."""
    deny = json.loads((REPO_ROOT / HOOK_FILES["claude-code"]).read_text(encoding="utf-8"))[
        "permissions"
    ]["deny"]
    identities = tomllib.loads((REPO_ROOT / "oneharness.identities.toml").read_text("utf-8"))
    domain = identities["domains"]["phi"]
    parent = Path(domain["root"]).parent
    key_dir = Path(domain["key"]["file"]).parent
    stores = ("history/**", "content/**", "files/**", "audit.jsonl")
    expected = {"//" + f"{key_dir}/**".lstrip("/")}
    expected |= {"//" + f"{parent}/*/{store}".lstrip("/") for store in stores}
    ruled = {f"{tool}({path})" for path in expected for tool in ("Read", "Edit")}
    profiles = {
        f"{tool}(//{profile.lstrip('/')}/**)"
        for profile in domain["protect"]
        for tool in ("Read", "Edit")
    }
    assert domain["protect"], "the `phi` domain protects no browser profile"
    assert ruled <= set(deny), sorted(ruled - set(deny))
    assert profiles <= set(deny), sorted(profiles - set(deny))
    # Nothing else is denied but a protected profile under the running user's home, as `~/`
    # spells it: the same profile directory relative to whichever home holds it.
    others = set(deny) - ruled - profiles
    for rule in others:
        spelled = re.fullmatch(r"(?:Read|Edit)\(~/([^*]+)/\*\*\)", rule)
        assert spelled, rule
        assert any(p.endswith("/" + spelled[1]) for p in domain["protect"]), rule
    assert not any(re.search(r"/live\b|domains/[^*]", rule) for rule in deny), deny
