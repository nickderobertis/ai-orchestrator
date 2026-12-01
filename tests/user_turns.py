"""Record a user's words into a session the way a person's own harness session records them.

The engine refuses a brief, a plan, a reply or an answer that attributes words to the user
unless each quote is among the user turns oneharness's history holds for the acting session.
Those turns are written by the recording hooks `oneharness.toml` registers and `oneharness
sync` commits into `.claude/settings.json`, so a journey that has the user say something
runs **that committed command**, exactly as the file holds it and as Claude Code runs a hook
— through `bash -c`, the native payload on stdin, from the checkout — rather than writing a
history file of its own. The payloads are the real shapes oneharness's own fixtures captured
(`tests/support/user_turns/hook_payloads/`), with the session id and the prompt replaced.

Every oneharness setting the calling process carries is dropped first but the history
directory named here: a suite run from inside a dispatch carries the markers of the
`oneharness run` around it, inside which the recording verb deliberately records nothing.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

#: This checkout, found from here so the helper needs no package import.
REPO_ROOT = Path(__file__).resolve().parents[1]
#: The real payload shapes oneharness's fixtures captured, by fixture name, each named whole.
PAYLOADS = {
    path.stem: path
    for path in (
        REPO_ROOT / "tests/support/user_turns/hook_payloads/claude-code-user-prompt-submit.json",
        REPO_ROOT / "tests/support/user_turns/hook_payloads/claude-code-post-tool-use-bash.json",
        REPO_ROOT
        / "tests/support/user_turns/hook_payloads/claude-code-post-tool-use-ask-user-question.json",
        REPO_ROOT / "tests/support/user_turns/hook_payloads/claude-code-stop.json",
        REPO_ROOT / "tests/support/user_turns/hook_payloads/codex-user-prompt-submit.json",
        REPO_ROOT / "tests/support/user_turns/hook_payloads/codex-post-tool-use-bash.json",
        REPO_ROOT
        / "tests/support/user_turns/hook_payloads/codex-post-tool-use-request-user-input.json",
        REPO_ROOT / "tests/support/user_turns/hook_payloads/codex-stop.json",
    )
}
#: What marks a committed hook as one of the recording hooks.
RECORDING = "history record"
#: The variable naming the history store every recording and every check reads.
HISTORY_DIR = "ONEHARNESS_HISTORY_DIR"


def payload(name: str, session: str, **fields: object) -> dict[str, Any]:
    """The fixture payload ``name`` with its session id, and any ``fields``, replaced."""
    document: dict[str, Any] = json.loads(PAYLOADS[name].read_text("utf-8"))
    document["session_id"] = session
    document.update(fields)
    return document


def recording_environment(history: Path, base: dict[str, str] | None = None) -> dict[str, str]:
    """``base`` (this process's environment by default) with every oneharness setting
    dropped and the history store set to ``history``."""
    environment = {
        name: value
        for name, value in (os.environ if base is None else base).items()
        if not name.startswith("ONEHARNESS_")
    }
    environment[HISTORY_DIR] = str(history)
    return environment


def committed_commands(checkout: Path, event: str, tool: str = "") -> list[str]:
    """Every recording command ``checkout``'s committed `.claude/settings.json` runs for the
    native ``event`` (and, for a tool event, ``tool``), in the order the file holds them."""
    settings = json.loads((checkout / ".claude" / "settings.json").read_text("utf-8"))
    commands: list[str] = []
    for group in settings["hooks"].get(event, []):
        matcher = group.get("matcher")
        if matcher is not None and not re.fullmatch(matcher, tool):
            continue
        commands.extend(hook["command"] for hook in group["hooks"] if RECORDING in hook["command"])
    return commands


def fire(checkout: Path, document: dict[str, Any], environment: dict[str, str]) -> None:
    """Run every committed recording command ``document`` matches, as Claude Code runs them."""
    commands = committed_commands(
        checkout, str(document["hook_event_name"]), str(document.get("tool_name", ""))
    )
    assert commands, f"no committed recording hook answers {document['hook_event_name']}"
    for command in commands:
        ran = subprocess.run(  # noqa: S603 - the committed hook command, as its harness runs it
            ["bash", "-c", command],  # noqa: S607 - the shell Claude Code runs a hook through
            input=json.dumps(document),
            capture_output=True,
            text=True,
            check=False,
            cwd=checkout,
            env=environment,
        )
        assert (ran.returncode, ran.stdout) == (0, ""), (
            f"{command!r}: exit {ran.returncode}\nstdout: {ran.stdout}\nstderr: {ran.stderr}"
        )


def say(
    session: str,
    history: Path,
    *texts: str,
    checkout: Path = REPO_ROOT,
    base: dict[str, str] | None = None,
) -> None:
    """Have the user of ``session`` type each of ``texts`` as one prompt, each turn closed,
    into the history store ``history``, through ``checkout``'s committed hooks."""
    environment = recording_environment(history, base)
    for text in texts:
        fire(checkout, payload("claude-code-user-prompt-submit", session, prompt=text), environment)
        fire(checkout, payload("claude-code-stop", session), environment)
