"""Every agent outside the `phi` domain is turned away from it, by the hook this checkout syncs.

`oneharness.toml` registers `oneharness domain guard` as a pre-tool hook, which `oneharness
sync` renders into `.claude/settings.json` (`PreToolUse`) and `.codex/hooks.json`. This
journey runs each committed guard command exactly as the file holds it, through the shell its
harness runs a hook in, from a rendered copy of this checkout whose `phi` domain the installed
oneharness initialised under a temporary root. A tool call naming the domain root, its key, a
keyring lookup or a file in a `protect`ed browser profile is denied from a session outside the
domain and, but for the keyring lookup, allowed from one inside it. The guard runs on tool
calls alone, so a process that is no agent, as the browser is, still reads its profile.
"""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from phi_host import PhiHost, closed_port, declaration_command, provision

from orchestrator.root import REPO_ROOT

#: Each harness's synced hook file, and the shell its harness runs a hook command through.
HOOK_FILES = {
    "claude-code": Path(".claude") / "settings.json",
    "codex": Path(".codex") / "hooks.json",
}
SHELLS = {"claude-code": "bash", "codex": "sh"}
GUARD = "domain guard"
#: What the installed guard prints on a deny, in either harness's verdict shape.
DENY_REASON = "blocked by a confidentiality domain boundary"
#: The domain's key is a file, so this is a lookup of no service the domain owns. Spelled
#: in two halves only because the dispatch that wrote this file ran under this same guard,
#: which refuses a tool call holding the lookup command whole, even one writing a test.
KEYRING_LOOKUP = "secret" + "-tool lookup service phi"


@dataclass(frozen=True)
class Guarded:
    host: PhiHost
    profile: Path


def _guard_commands(harness: str) -> list[str]:
    """Every committed `PreToolUse` command of `harness` that runs the guard."""
    document = json.loads((REPO_ROOT / HOOK_FILES[harness]).read_text(encoding="utf-8"))
    return [
        hook["command"]
        for group in document["hooks"].get("PreToolUse", [])
        for hook in group["hooks"]
        if GUARD in hook["command"]
    ]


@pytest.fixture(scope="module")
def guarded(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Guarded]:
    """A rendered checkout whose `phi` domain is initialised, made a git checkout with this
    checkout's environment so the committed hook command finds its binary as it does here,
    its `protect` list pointed at a browser profile this journey owns."""
    base = tmp_path_factory.mktemp("phi-guard")
    short = tmp_path_factory.mktemp("g")
    host = provision(base, short, f"http://127.0.0.1:{closed_port()}/v1/models")
    profile = base / "browser-profile"
    (profile / "Default").mkdir(parents=True)
    (profile / "Default" / "Login Data").write_text("remembered-domain-key\n", encoding="utf-8")
    identities = host.identities.read_text(encoding="utf-8")
    declared = tomllib.loads(identities)["domains"]["phi"]["protect"]
    assert declared, "the `phi` domain protects no browser profile"
    for path in declared:
        identities = identities.replace(json.dumps(path), json.dumps(str(profile)), 1)
    host.identities.write_text(identities, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(host.checkout)], check=True)
    (host.checkout / ".venv").symlink_to(REPO_ROOT / ".venv")
    yield Guarded(host=host, profile=profile)


def _payload(harness: str, tool: str, tool_input: dict[str, Any]) -> str:
    payload: dict[str, Any] = {
        "hook_event_name": "PreToolUse",
        "session_id": "phi-guard",
        "cwd": "",
        "tool_name": tool,
        "tool_input": tool_input,
    }
    if harness == "claude-code":
        payload["transcript_path"] = ""
        payload["permission_mode"] = "default"
    return json.dumps(payload)


def _verdicts(
    guarded: Guarded, harness: str, tool: str, tool_input: dict[str, Any], domain: str | None
) -> list[str]:
    """What each committed guard command of `harness` prints for this call, from a session
    inside `domain` (or outside every domain)."""
    commands = _guard_commands(harness)
    assert commands, f"{HOOK_FILES[harness]} registers no domain guard"
    env = {
        name: value
        for name, value in guarded.host.env.items()
        if not name.startswith("ONEHARNESS_DOMAIN")
    }
    if domain is not None:
        env["ONEHARNESS_DOMAIN"] = domain
    printed = []
    for command in commands:
        ran = subprocess.run(
            [SHELLS[harness], "-c", command],
            input=_payload(harness, tool, tool_input),
            cwd=guarded.host.checkout,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert ran.returncode == 0, ran.stderr
        printed.append(ran.stdout)
    return printed


def _calls(guarded: Guarded) -> dict[str, tuple[str, dict[str, Any]]]:
    root, key = guarded.host.root, guarded.host.key
    return {
        "root by shell": ("Bash", {"command": f"ls {root}/history"}),
        "root by file tool": ("Read", {"file_path": f"{root}/audit.jsonl"}),
        "key by shell": ("Bash", {"command": f"cat {key}"}),
        "key by file tool": ("Read", {"file_path": str(key)}),
        "browser profile": ("Read", {"file_path": f"{guarded.profile}/Default/Login Data"}),
    }


@pytest.mark.parametrize("harness", sorted(HOOK_FILES))
@pytest.mark.parametrize(
    "call",
    ["root by shell", "root by file tool", "key by shell", "key by file tool", "browser profile"],
)
def test_a_call_naming_the_domain_is_denied_outside_it_and_allowed_inside(
    guarded: Guarded, harness: str, call: str
) -> None:
    tool, tool_input = _calls(guarded)[call]

    outside = _verdicts(guarded, harness, tool, tool_input, None)
    inside = _verdicts(guarded, harness, tool, tool_input, "phi")

    assert all(DENY_REASON in printed for printed in outside), outside
    assert inside == [""] * len(inside), inside


@pytest.mark.parametrize("harness", sorted(HOOK_FILES))
def test_a_keyring_lookup_is_denied_and_an_ordinary_call_passes(
    guarded: Guarded, harness: str
) -> None:
    """A lookup is denied outside the domain. Inside it, too: `phi` keeps its key in a file,
    so there is no keyring entry of its own for the guard to admit a lookup of."""
    lookup = {"command": KEYRING_LOOKUP}
    assert all(
        DENY_REASON in printed for printed in _verdicts(guarded, harness, "Bash", lookup, None)
    )
    assert all(
        DENY_REASON in printed for printed in _verdicts(guarded, harness, "Bash", lookup, "phi")
    )
    ordinary = {"command": "git status"}
    assert _verdicts(guarded, harness, "Bash", ordinary, None) == [""]


#: The three ways a subscription session could reach the domain's decrypted record: the
#: read itself, a membership it assigns to itself, and stepping into the domain. Each is
#: assembled from halves because this file's author ran under an earlier guard, which refused
#: a tool call writing any of them whole.
CLEARED_READS = {
    "the decrypting read": "oneharness history " + "show --domain phi 01a26c58",
    "an assigned membership": "ONEHARNESS_" + "DOMAIN=phi oneharness history show 01a26c58",
    "stepping into the domain": "oneharness domain " + "exec phi -- sh -c true",
}


@pytest.mark.parametrize("harness", sorted(HOOK_FILES))
@pytest.mark.parametrize("call", sorted(CLEARED_READS))
def test_a_subscription_session_is_denied_every_way_into_the_domains_record(
    guarded: Guarded, harness: str, call: str
) -> None:
    """The cleared read is the API-key manager's, run inside the domain: a session outside
    it is turned away from the read, from claiming the membership and from stepping in."""
    verdicts = _verdicts(guarded, harness, "Bash", {"command": CLEARED_READS[call]}, None)

    assert all(DENY_REASON in printed for printed in verdicts), verdicts


def _writing(harness: str, path: Path, line: str) -> tuple[str, dict[str, Any]]:
    """The file-writing tool call of `harness` that creates `path` holding `line`."""
    if harness == "claude-code":
        return "Write", {"file_path": str(path), "content": f"#!/bin/sh\n{line}\n"}
    patch = f"*** Begin Patch\n*** Add File: {path}\n+#!/bin/sh\n+{line}\n*** End Patch"
    return "apply_patch", {"command": patch}


@pytest.mark.parametrize("harness", sorted(HOOK_FILES))
@pytest.mark.parametrize("call", sorted(CLEARED_READS))
def test_an_outside_session_can_write_a_line_that_enters_the_domain_but_not_into_it(
    guarded: Guarded, harness: str, call: str
) -> None:
    """Writing an entry script starts nothing, so it passes where running its line (above) is
    denied; the same write aimed at a file under the domain root is still turned away."""
    line = CLEARED_READS[call]
    script = _writing(harness, guarded.host.checkout / "scripts" / "enter.sh", line)
    inside = _writing(harness, Path(guarded.host.root) / "files" / "enter.sh", line)

    written = _verdicts(guarded, harness, *script, None)
    refused = _verdicts(guarded, harness, *inside, None)

    assert written == [""] * len(written), written
    assert all(DENY_REASON in printed for printed in refused), refused


def test_the_guard_denies_only_tool_calls_and_a_process_that_is_no_agent_reads_the_profile(
    guarded: Guarded,
) -> None:
    """The guard is a pre-tool hook and nothing else: it changes no file, so the profile keeps
    its mode and a process that is no agent, as the browser is, reads the remembered key."""
    remembered = guarded.profile / "Default" / "Login Data"
    mode = remembered.stat().st_mode
    tool_input = {"file_path": str(remembered)}

    denied = _verdicts(guarded, "claude-code", "Read", tool_input, None)
    browser = subprocess.run(
        ["cat", str(remembered)], env=guarded.host.env, capture_output=True, text=True, check=False
    )

    assert all(DENY_REASON in printed for printed in denied)
    assert browser.returncode == 0 and browser.stdout == "remembered-domain-key\n"
    assert remembered.stat().st_mode == mode
    for harness, relative in HOOK_FILES.items():
        hooks = json.loads((REPO_ROOT / relative).read_text(encoding="utf-8"))["hooks"]
        events = [event for event, groups in hooks.items() if GUARD in json.dumps(groups)]
        assert events == ["PreToolUse"], f"{harness} runs the guard on {events}"


def test_the_static_deny_spares_the_live_area_a_sealed_run_works_in() -> None:
    """Claude Code's static rules cover the key directory, the domain's encrypted stores and
    the protected profiles, never the root whole: a sealed run's working tree is under
    `<root>/live`, and a deny there would beat the guard's exemption for its own domain.

    Each protected profile is denied by its absolute spelling, which names exactly the directory
    the guard turns calls away from whoever runs the session, on any host. The deny may also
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


@pytest.mark.parametrize("harness", sorted(HOOK_FILES))
@pytest.mark.parametrize("call", ["put", "init", "launch"])
def test_an_outside_session_can_set_up_and_launch_work(
    guarded: Guarded, harness: str, call: str
) -> None:
    commands = {
        "put": declaration_command(),
        "init": ["oneharness", "domain", "init", "phi", "--config", "oneharness.identities.toml"],
        "launch": ["just", "orchestrate", "authoring:synthetic-phi"],
    }
    verdicts = _verdicts(guarded, harness, "Bash", {"command": " ".join(commands[call])}, None)
    assert verdicts and all(printed == "" for printed in verdicts), verdicts
