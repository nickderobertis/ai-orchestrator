"""The committed recording hooks equal what `oneharness sync` writes, and they record.

`oneharness.toml`'s four `[[sync.hooks]]` entries are the statement; the recording
entries in `.claude/settings.json` and `.codex/hooks.json` are what the pinned `oneharness
sync` renders from them, committed so that a person's own Claude Code or Codex session in
this checkout records itself. `oneharness sync --check` cannot hold them alone: it unions
lists, so an entry added by hand passes it, and it also reports `.codex/rules`, which
another source owns. So the drift check strips every recording entry from a scratch copy
of both files, and the domain guard entry beside them, lets the real verb render them back
from `oneharness.toml`, and compares
the result with what is committed — a missing, an altered and a hand-added entry alike.

The journey runs each committed recording command exactly as the file holds it, from this
checkout through a shell as its harness runs hook commands, on the real payload shapes
oneharness's own fixtures captured (`tests/support/user_turns/hook_payloads/`), into an isolated
`ONEHARNESS_HISTORY_DIR`, and reads back what `oneharness history show` holds.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import pytest
import user_turns

#: This checkout, found from here rather than through `orchestrator`, which this project's
#: key leaves out.
REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE = REPO_ROOT / "oneharness.toml"
#: The pinned CLI, installed by the lock beside the interpreter running this suite.
ONEHARNESS = Path(sys.executable).parent / "oneharness"
#: The payload shapes oneharness's own fixtures captured, by name, as `tests/user_turns.py`
#: holds them.
PAYLOADS = user_turns.PAYLOADS
#: Each harness's synced hook file, and the shell its harness runs a hook command through.
HOOK_FILES = {
    "claude-code": Path(".claude") / "settings.json",
    "codex": Path(".codex") / "hooks.json",
}
SHELLS = {"claude-code": "bash", "codex": "sh"}
#: What marks an entry as one of the four recording hooks rather than another hook the
#: same file carries, such as the stop guard.
RECORDING = "history record"
#: What marks the confidentiality domain guard, the other hook `oneharness.toml` declares.
DOMAIN_GUARD = "domain guard"
#: Every hook `oneharness.toml` declares, which the drift check renders back from it.
SYNCED = (RECORDING, DOMAIN_GUARD)


def _environment(**extra: str) -> dict[str, str]:
    """This process's environment without any oneharness setting it could leak — among
    them the markers a dispatch's own `oneharness run` sets, inside which recording
    deliberately writes nothing."""
    environment = {
        name: value for name, value in os.environ.items() if not name.startswith("ONEHARNESS_")
    }
    environment.update(extra)
    return environment


def _strip_synced(document: dict[str, Any]) -> dict[str, Any]:
    """`document` without any hook group running a command `oneharness.toml` declares, and
    without an event that leaves empty."""
    hooks: dict[str, list[dict[str, Any]]] = document.get("hooks", {})
    for event in list(hooks):
        kept = [
            group
            for group in hooks[event]
            if not any(marker in hook["command"] for hook in group["hooks"] for marker in SYNCED)
        ]
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    return document


class Drift(NamedTuple):
    """One hook file's hooks as committed, and as `oneharness sync` renders them."""

    committed: Any
    synced: Any


def _drift(committed_root: Path, scratch: Path) -> dict[str, Drift]:
    """Each hook file under `committed_root` that differs from what `oneharness sync`
    renders from `oneharness.toml` over the content it does not declare, as (committed, synced)."""
    for relative in HOOK_FILES.values():
        committed = json.loads((committed_root / relative).read_text(encoding="utf-8"))
        (scratch / relative).parent.mkdir(parents=True, exist_ok=True)
        (scratch / relative).write_text(
            json.dumps(_strip_synced(committed), indent=2) + "\n", encoding="utf-8"
        )
    synced = subprocess.run(
        [
            str(ONEHARNESS),
            "sync",
            "--config",
            str(SOURCE),
            "--harness",
            ",".join(HOOK_FILES),
            "--cwd",
            str(scratch),
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        check=False,
        env=_environment(),
    )
    assert synced.returncode == 0, f"oneharness sync failed:\n{synced.stdout}{synced.stderr}"
    for result in json.loads(synced.stdout)["results"]:
        assert result["unsupported_hooks"] == [], (
            f"{result['harness']} leaves recording hooks unsynced: {result['unsupported_hooks']}"
        )
    differences: dict[str, Drift] = {}
    for relative in HOOK_FILES.values():
        committed = json.loads((committed_root / relative).read_text(encoding="utf-8"))
        rendered = json.loads((scratch / relative).read_text(encoding="utf-8"))
        if committed != rendered:
            differences[str(relative)] = Drift(committed.get("hooks"), rendered.get("hooks"))
    return differences


def test_the_committed_recording_and_guard_hooks_are_what_oneharness_sync_writes(
    tmp_path: Path,
) -> None:
    differences = _drift(REPO_ROOT, tmp_path)
    assert not differences, (
        "the committed recording and guard hooks differ from what `oneharness sync` writes from "
        f"oneharness.toml; edit oneharness.toml and re-run `oneharness sync`, never a "
        f"rendered file: {json.dumps(differences, indent=2)}"
    )


def _drop_codex_answer_matcher(document: dict[str, Any]) -> None:
    del document["hooks"]["PostToolUse"][0]["matcher"]


def _add_hand_entry(document: dict[str, Any]) -> None:
    document["hooks"]["UserPromptSubmit"].append(
        {"hooks": [{"command": "oneharness history record claude-code", "type": "command"}]}
    )


def _alter_command(document: dict[str, Any]) -> None:
    document["hooks"]["Stop"][-1]["hooks"][0]["command"] += " --hand-edited"


def _alter_guard(document: dict[str, Any]) -> None:
    document["hooks"]["PreToolUse"][0]["hooks"][0]["command"] += " --hand-edited"


@pytest.mark.parametrize(
    ("harness", "edit"),
    [
        ("claude-code", _add_hand_entry),
        ("claude-code", _alter_command),
        ("codex", _drop_codex_answer_matcher),
        ("codex", _alter_command),
        ("claude-code", _alter_guard),
        ("codex", _alter_guard),
    ],
)
def test_drift_in_either_hook_file_is_reported(
    tmp_path: Path, harness: str, edit: Callable[[dict[str, Any]], None]
) -> None:
    """A hand-added entry, an altered command and a lost matcher are each caught, in
    whichever of the two files they land in."""
    committed = tmp_path / "committed"
    for relative in HOOK_FILES.values():
        (committed / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / relative, committed / relative)
    target = committed / HOOK_FILES[harness]
    document = json.loads(target.read_text(encoding="utf-8"))
    edit(document)
    target.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    assert set(_drift(committed, tmp_path / "scratch")) == {str(HOOK_FILES[harness])}


def _recording_commands(harness: str, payload: dict[str, Any]) -> list[str]:
    """Every committed recording command whose native event and matcher match `payload`,
    in the order the file holds them, as its harness would run them."""
    document = json.loads((REPO_ROOT / HOOK_FILES[harness]).read_text(encoding="utf-8"))
    commands: list[str] = []
    for group in document["hooks"].get(payload["hook_event_name"], []):
        matcher = group.get("matcher")
        if matcher is not None and not re.fullmatch(matcher, payload.get("tool_name", "")):
            continue
        commands.extend(hook["command"] for hook in group["hooks"] if RECORDING in hook["command"])
    return commands


def _feed(harness: str, name: str, session: str, history: Path) -> int:
    """Feed one fixture payload, its session id replaced, through every committed command
    it matches; return how many commands ran."""
    payload = json.loads(PAYLOADS[name].read_text(encoding="utf-8"))
    payload["session_id"] = session
    commands = _recording_commands(harness, payload)
    for command in commands:
        ran = subprocess.run(
            [SHELLS[harness], "-c", command],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=False,
            cwd=REPO_ROOT,
            env=_environment(ONEHARNESS_HISTORY_DIR=str(history)),
        )
        assert (ran.returncode, ran.stdout) == (0, ""), (
            f"{harness} {name} through {command!r}: exit {ran.returncode}\n"
            f"stdout: {ran.stdout}\nstderr: {ran.stderr}"
        )
    return len(commands)


def _turns(session: str, history: Path) -> list[dict[str, Any]]:
    shown = subprocess.run(
        [str(ONEHARNESS), "history", "show", session, "--all-projects", "--format", "json"],
        capture_output=True,
        text=True,
        check=True,
        env=_environment(ONEHARNESS_HISTORY_DIR=str(history)),
    )
    turns: list[dict[str, Any]] = json.loads(shown.stdout)
    return sorted(turns, key=lambda turn: str(turn["history_id"]))


#: Each harness's capture, in the order its harness fires the hooks: the prompt, a tool
#: call, the question-tool answer, and the turn's end; with each answer the person gave.
class Capture(NamedTuple):
    """One harness's captured fixtures in firing order, each answer the person gave, and the
    question tool those answers came through."""

    fixtures: list[str]
    answers: list[str]
    question_tool: str


JOURNEYS = {
    "claude-code": Capture(
        [
            "claude-code-user-prompt-submit",
            "claude-code-post-tool-use-bash",
            "claude-code-post-tool-use-ask-user-question",
            "claude-code-stop",
        ],
        ["Large", "Roughly oval, with one flat edge"],
        "AskUserQuestion",
    ),
    "codex": Capture(
        [
            "codex-user-prompt-submit",
            "codex-post-tool-use-bash",
            "codex-post-tool-use-request-user-input",
            "codex-stop",
        ],
        ["Red (Recommended)", "A ripe mango, please"],
        "request_user_input",
    ),
}


@pytest.mark.parametrize("harness", sorted(JOURNEYS))
def test_the_committed_hooks_record_a_users_own_session(tmp_path: Path, harness: str) -> None:
    """The prompt and each answer become a user turn, exactly once although the answer
    payload runs through both the answer and the tool hook; the tool calls sit inside the
    prompt's turn and become no turn of their own."""
    capture = JOURNEYS[harness]
    names, answers, question_tool = capture.fixtures, capture.answers, capture.question_tool
    session = str(uuid.uuid4())
    ran = {name: _feed(harness, name, session, tmp_path) for name in names}
    assert ran[names[2]] == 2, f"the {question_tool} answer reached {ran[names[2]]} commands"
    assert all(count == 1 for name, count in ran.items() if name != names[2]), ran

    prompt = json.loads(PAYLOADS[names[0]].read_text(encoding="utf-8"))["prompt"]
    turns = _turns(session, tmp_path)
    assert [turn["prompt"] for turn in turns] == [prompt, *answers]
    tools = [(event["kind"], event["name"]) for event in turns[0]["events"]]
    assert tools == [
        ("tool_call", "Bash"),
        ("tool_result", "Bash"),
        ("tool_call", question_tool),
        ("tool_result", question_tool),
    ]
    assert all(turn["labels"] == {"oneharness.recorded": "hooks"} for turn in turns)


#: A `claude` stand-in a real `oneharness run` launches as a dispatch's provider: it fires the
#: committed prompt and turn-end hook commands on their payloads, as Claude Code inside a
#: dispatched turn would, then answers with the one `result` line claude-code's output carries.
DISPATCHED_CLAUDE = """#!/usr/bin/env python3
import json, os, subprocess, sys

sys.stdin.read()
for payload, commands in json.loads(os.environ["STAND_IN_STEPS"]):
    for command in commands:
        ran = subprocess.run(["bash", "-c", command], input=json.dumps(payload), text=True,
                             capture_output=True, cwd=os.environ["STAND_IN_CHECKOUT"])
        if ran.returncode != 0 or ran.stdout:
            sys.stderr.write(f"hook {command!r}: exit {ran.returncode}: {ran.stdout}{ran.stderr}")
            sys.exit(1)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                  "result": "stand-in answered", "session_id": "stand-in-session"}))
"""


def _user_turns(session: str, history: Path) -> list[str]:
    """The prompts of ``session``'s turns in ``history``, or none where it recorded none."""
    shown = subprocess.run(
        [str(ONEHARNESS), "history", "show", session, "--all-projects", "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
        env=_environment(ONEHARNESS_HISTORY_DIR=str(history)),
    )
    if shown.returncode != 0:
        return []
    return [str(turn["prompt"]) for turn in json.loads(shown.stdout)]


def test_a_hook_fired_inside_a_turn_oneharness_launched_records_nothing(tmp_path: Path) -> None:
    """Every dispatched turn runs through `oneharness run`, so a task's text never becomes the
    user's words: the committed prompt hook, fired from the provider that run launched,
    records no user turn. Fired by the same stand-in outside any run, it records one."""
    session = str(uuid.uuid4())
    history = tmp_path / "history"
    prompt = "Words a dispatched task carries, never the user's."
    payload = json.loads(PAYLOADS["claude-code-user-prompt-submit"].read_text("utf-8"))
    payload.update(session_id=session, prompt=prompt)
    stop = json.loads(PAYLOADS["claude-code-stop"].read_text("utf-8"))
    stop.update(session_id=session)
    steps = [[one, _recording_commands("claude-code", one)] for one in (payload, stop)]
    assert all(commands for _, commands in steps), steps
    stand_in = tmp_path / "claude"
    stand_in.write_text(DISPATCHED_CLAUDE.replace("python3", sys.executable, 1), "utf-8")
    stand_in.chmod(0o755)
    scratch, alternate = tmp_path / "scratch", tmp_path / "claude-alt"
    scratch.mkdir()
    alternate.mkdir()
    environment = _environment(
        ONEHARNESS_HISTORY_DIR=str(history),
        ONEHARNESS_HARNESSES="claude-code:alternate",
        ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR=str(alternate),
        ONEPIPELINE_NODE_SCRATCH_DIR=str(scratch),
        STAND_IN_STEPS=json.dumps(steps),
        STAND_IN_CHECKOUT=str(REPO_ROOT),
    )
    # llmlint: ignore[e2e_not_mocked] Only the paid provider binary is doubled; the run,
    # the committed hook command and the recording verb are real.
    dispatched = subprocess.run(
        [str(ONEHARNESS), "run", "--config", str(SOURCE), "--bin", f"claude-code={stand_in}"]
        + ["--prompt", prompt, "--format", "json", "--compact"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert dispatched.returncode == 0, dispatched.stdout + dispatched.stderr
    assert json.loads(dispatched.stdout)["results"][0]["status"] == "ok", dispatched.stdout
    assert _user_turns(session, history) == []

    outside = subprocess.run(
        [str(stand_in)], input="", capture_output=True, text=True, check=False, env=environment
    )
    assert outside.returncode == 0, outside.stderr
    assert _user_turns(session, history) == [prompt]
