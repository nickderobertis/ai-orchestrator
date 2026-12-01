"""The user's own session records itself through the committed hooks, and `just plan` holds a
brief's quotes to it.

A person's Claude Code or Codex session in this checkout runs the recording commands
`oneharness sync` committed into `.claude/settings.json` and `.codex/hooks.json`. This journey
runs exactly those commands, as each harness runs a hook command — Claude Code through `bash
-c`, Codex through `sh -c`, the native payload on stdin, from the checkout — through the real
`oneharness`, into the bench's own `ONEHARNESS_HISTORY_DIR`, on the payload shapes
oneharness's own fixtures captured, every payload's session id the journey's
`ONEPIPELINE_LAUNCHER_SESSION`. A oneharness session belongs to one harness, so the journey
runs once per harness, each in a manager session of that harness: Claude Code's prompt, a
tool call, an `AskUserQuestion` answer and its turn end, and Codex's prompt, a tool call, a
`request_user_input` answer and its turn end. Each payload goes through every committed
command whose native event and matcher match it, so a question-tool answer runs through both
the `post-tool` and the `user-answer` command, as its harness would run them.

Then the real `just plan`, with only the paid model doubled (`planning_bench`), accepts a brief
quoting every prompt and answer fed — none of a tool call's text — and its planning project
records that session and those quotes as `onepipeline.user_words`, which the installed
`onepipeline transcript --launching-session` shows as the session's turns. A brief quoting words
never recorded, words recorded only in another session, or words only a tool call carried, is
refused by the engine's `start` naming the quote, before a planner is dispatched; and `just plan`
with no launcher session is refused naming it, creating nothing.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import pytest
import user_turns
import yaml
from drafting import DRAFT_MARKER, drafting, plan_title
from planning_bench import BOARD, Bench, bench, just, run, runs_of, shown_metadata, store_json

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("user-words-hooks")]

#: The manager session each harness's payloads are fired in: that journey's launcher session.
SESSIONS = {"claude-code": "e2e-user-words-hooks-claude", "codex": "e2e-user-words-hooks-codex"}
#: Each harness's synced hook file, and the shell its harness runs a hook command through.
HOOK_FILES = {"claude-code": Path(".claude/settings.json"), "codex": Path(".codex/hooks.json")}
SHELLS = {"claude-code": "bash", "codex": "sh"}

#: What the user typed into each harness: two lines each, as a person types a prompt.
CLAUDE_PROMPT = "Plan the health route, first line.\nKeep it cheap to poll, second line."
CODEX_PROMPT = "Codex, add the readiness route too.\nReport which part is down."
#: The words only a tool call carried: its command and its output.
TOOL_ONLY = {"claude-code": "tool-only-words-claude-7f3a", "codex": "tool-only-words-codex-9b1c"}


class Fed(NamedTuple):
    """One payload fed: its fixture, and the payload as fed."""

    fixture: str
    payload: dict[str, Any]


def _feeds(harness: str) -> list[Fed]:
    """Every payload ``harness``'s journey feeds, in the order that harness fires them."""
    session = SESSIONS[harness]

    def payload(fixture: str, **fields: object) -> Fed:
        return Fed(fixture, user_turns.payload(fixture, session, **fields))

    if harness == "claude-code":
        return [
            payload("claude-code-user-prompt-submit", prompt=CLAUDE_PROMPT),
            payload(
                "claude-code-post-tool-use-bash",
                tool_input={"command": f"echo {TOOL_ONLY[harness]}", "description": "Print it"},
                tool_response={
                    "stdout": TOOL_ONLY[harness],
                    "stderr": "",
                    "interrupted": False,
                    "isImage": False,
                    "noOutputExpected": False,
                },
            ),
            payload("claude-code-post-tool-use-ask-user-question"),
            payload("claude-code-stop"),
        ]
    return [
        payload("codex-user-prompt-submit", prompt=CODEX_PROMPT),
        payload(
            "codex-post-tool-use-bash",
            tool_input={"command": f"echo {TOOL_ONLY[harness]}"},
            tool_response=f"{TOOL_ONLY[harness]}\n",
        ),
        payload("codex-post-tool-use-request-user-input"),
        payload("codex-stop"),
    ]


#: Each harness's prompt, then each question-tool answer its fixture carries, in the order
#: the user gave them: that harness's user turns, and its brief's quotes.
SAID = {
    "claude-code": [CLAUDE_PROMPT, "Large", "Roughly oval, with one flat edge"],
    "codex": [CODEX_PROMPT, "Red (Recommended)", "A ripe mango, please"],
}
#: The fixture of each harness's question-tool answer, which runs through two commands.
ANSWER_FIXTURES = {
    "claude-code": "claude-code-post-tool-use-ask-user-question",
    "codex": "codex-post-tool-use-request-user-input",
}
#: The variable each harness's own session id reaches `scripts/launcher-session.sh` through.
SESSION_VARIABLES = {"claude-code": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID"}


def _commands(checkout: Path, harness: str, payload: dict[str, Any]) -> list[str]:
    """Every committed recording command whose native event and matcher match ``payload``."""
    document = json.loads((checkout / HOOK_FILES[harness]).read_text(encoding="utf-8"))
    commands: list[str] = []
    for group in document["hooks"].get(payload["hook_event_name"], []):
        matcher = group.get("matcher")
        if matcher is not None and not re.fullmatch(matcher, payload.get("tool_name", "")):
            continue
        commands.extend(
            hook["command"] for hook in group["hooks"] if user_turns.RECORDING in hook["command"]
        )
    return commands


class Ran(NamedTuple):
    """What one committed hook command did: its exit status and what it printed."""

    exit: int
    stdout: str


class Refusal(NamedTuple):
    """A `just plan` the engine refused, and the quote its brief carried."""

    answered: subprocess.CompletedProcess[str]
    quote: str


class Turn(NamedTuple):
    """One turn of `transcript --launching-session`: its instruction and its tool events."""

    instruction: str
    events: list[str]


# llmlint: ignore-block[tests_mirror_real_usage] The task names this journey's subject as the
# committed hook commands run exactly as each harness runs them, on payloads in the harness's
# own shape: a real Claude Code or Codex session cannot be driven here without a paid model,
# and the hook command, the shell it runs in and the recording verb are all real.
def _fire(host: Bench, harness: str, fed: Fed) -> list[Ran]:
    """Run every committed command ``fed`` matches as its harness would; each one's exit and
    stdout."""
    environment = user_turns.recording_environment(_history(host), host.environment)
    ran = []
    for command in _commands(host.checkout, harness, fed.payload):
        done = subprocess.run(  # noqa: S603 - the committed hook command, as its harness runs it
            [SHELLS[harness], "-c", command],
            input=json.dumps(fed.payload),
            capture_output=True,
            text=True,
            check=False,
            cwd=host.checkout,
            env=environment,
        )
        assert done.returncode == 0, f"{command!r}: {done.stderr}"
        ran.append(Ran(done.returncode, done.stdout))
    return ran


# llmlint: ignore-end[tests_mirror_real_usage]


def _history(host: Bench) -> Path:
    return Path(host.environment[user_turns.HISTORY_DIR])


class Journey(NamedTuple):
    harness: str
    host: Bench
    fired: dict[str, list[Ran]]
    accepted: subprocess.CompletedProcess[str]
    planning_run: str
    claim: object
    transcript: subprocess.CompletedProcess[str]
    refused: dict[str, Refusal]
    unidentified: subprocess.CompletedProcess[str]
    unidentified_projects: list[str]


def _brief(host: Bench, native: str, quotes: list[str]) -> str:
    path = host.tmp / f"{native}.brief.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "title": plan_title(native),
                "plan_project": f"authoring:{native}",
                "user_words": [{"quote": quote} for quote in quotes],
                "manager_guidance": "Suggested approach: a GET route beside the others.",
            },
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    return str(path)


def _planning_projects(host: Bench, native: str) -> list[str]:
    listed = store_json(host, "project", "list", "--source", "authoring")
    items = listed["items"]
    assert isinstance(items, list), listed
    prefix = f"authoring:{native}-planning-"
    return [str(item["id"]) for item in items if str(item["id"]).startswith(prefix)]


def _draft_turns(host: Bench) -> int:
    """How many dispatched turns carried the planner's draft task."""
    if not host.turn_log.is_file():
        return 0
    return sum(
        DRAFT_MARKER in str(json.loads(line).get("prompt"))
        for line in host.turn_log.read_text(encoding="utf-8").splitlines()
    )


@pytest.fixture(scope="module", params=sorted(SESSIONS))
def journey(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    oneharness_bin: str,
) -> Iterator[Journey]:
    harness: str = request.param
    session = SESSIONS[harness]
    tmp = tmp_path_factory.mktemp(f"user-words-hooks-{harness}")
    host = bench(
        tmp,
        oneharness_bin,
        session,
        manager_said_plan_words=False,
        ONEPIPELINE_LAUNCHER_SESSION=session,
    )
    if harness == "codex":
        host.environment.pop("CLAUDE_CODE_SESSION_ID", None)
        host.environment[SESSION_VARIABLES[harness]] = session
    fired = {fed.fixture: _fire(host, harness, fed) for fed in _feeds(harness)}

    native = f"words-hooks-{harness}-{os.getpid()}"
    drafting(host, native)
    before = set(runs_of(host))
    accepted = just(host, "plan", _brief(host, native, SAID[harness]), BOARD)
    (planning_run,) = [
        one for one in runs_of(host) if one not in before and one.endswith("-planning")
    ]
    (planning,) = _planning_projects(host, native)
    shown = store_json(host, "project", "show", planning)
    claim = shown_metadata(shown).get("onepipeline.user_words")
    transcript = run(
        host, "scripts/onepipeline.sh", "transcript", planning_run, "--launching-session"
    )

    # Words the user typed in another session only.
    # llmlint: ignore[tests_mirror_real_usage] A paid model alone types; this runs the real hook.
    user_turns.say(
        f"e2e-user-words-another-{harness}",
        _history(host),
        "Words from another session only.",
        checkout=host.checkout,
        base=host.environment,
    )
    refusing = {
        "never-recorded": "Words the user never typed.",
        "another-session": "Words from another session only.",
        "tool-call-only": TOOL_ONLY[harness],
    }
    refused = {}
    for case, quote in refusing.items():
        drafts_before = _draft_turns(host)
        refused_native = f"words-{case}-{harness}-{os.getpid()}"
        quotes = [SAID[harness][0], quote]
        answered = just(host, "plan", _brief(host, refused_native, quotes), BOARD)
        assert _draft_turns(host) == drafts_before, f"{case}: a planner was dispatched"
        refused[case] = Refusal(answered, quote)

    unidentified_environment = {
        key: value
        for key, value in host.environment.items()
        if key not in ("ONEPIPELINE_LAUNCHER_SESSION", *SESSION_VARIABLES.values())
    }
    unidentified_host = Bench(host.checkout, unidentified_environment, *host[2:])
    unidentified_native = f"words-unidentified-{harness}-{os.getpid()}"
    drafts_before = _draft_turns(host)
    unidentified = just(
        unidentified_host, "plan", _brief(host, unidentified_native, SAID[harness]), BOARD
    )
    assert _draft_turns(host) == drafts_before, "a planner was dispatched with no session"
    journey = Journey(
        harness,
        host,
        fired,
        accepted,
        planning_run,
        claim,
        transcript,
        refused,
        unidentified,
        _planning_projects(host, unidentified_native),
    )
    try:
        yield journey
    finally:
        # The accepted planning run waits on its design approval; nothing else is left driven.
        for one in runs_of(host):
            if not one.startswith("."):
                just(host, "stop", one, seconds=120)


def test_every_committed_hook_prints_nothing_and_exits_zero(journey: Journey) -> None:
    for fixture, ran in journey.fired.items():
        assert ran, f"no committed hook answered {fixture}"
        assert all(result == Ran(0, "") for result in ran), (fixture, ran)


def test_each_question_tool_answer_runs_through_both_matching_commands(journey: Journey) -> None:
    """The adopted oneharness syncs a `user-answer` entry for both harnesses, so a
    question-tool answer runs through it and the `post-tool` entry, and nothing else does."""
    answer = ANSWER_FIXTURES[journey.harness]
    assert len(journey.fired[answer]) == 2, journey.fired
    others = {fixture: len(ran) for fixture, ran in journey.fired.items() if fixture != answer}
    assert set(others.values()) == {1}, others


def test_plan_accepts_a_brief_quoting_every_prompt_and_answer_and_records_the_claim(
    journey: Journey,
) -> None:
    said = journey.accepted.stdout + journey.accepted.stderr
    assert journey.accepted.returncode == 0, said
    launched = journey.host.runs / journey.planning_run / "launch.json"
    assert launched.is_file(), said
    assert journey.claim == {
        "session": SESSIONS[journey.harness],
        "quotes": SAID[journey.harness],
    }, journey.claim
    labels = json.loads(launched.read_text(encoding="utf-8")).get("labels", {})
    assert "parent" not in labels, labels


def test_the_launching_session_shows_each_turn_once_with_its_tool_calls_in_order(
    journey: Journey,
) -> None:
    shown = journey.transcript
    assert shown.returncode == 0, shown.stdout + shown.stderr
    turns = _turns(shown.stdout)
    # Each prompt and each answer is one turn of its own, in the order fed, each answer once.
    assert [turn.instruction for turn in turns] == SAID[journey.harness], shown.stdout
    # Both tool calls sit within the prompt's turn, the tool call before the question tool.
    events = turns[0].events
    calls = [event.split()[1] for event in events if event.startswith("tool_call ")]
    assert calls == ["Bash", QUESTION_TOOLS[journey.harness]], shown.stdout
    assert TOOL_ONLY[journey.harness] in events[0], shown.stdout
    assert all(not turn.events for turn in turns[1:]), shown.stdout


#: Each harness's question tool, as its tool events name it.
QUESTION_TOOLS = {"claude-code": "AskUserQuestion", "codex": "request_user_input"}


def _turns(rendered: str) -> list[Turn]:
    """`transcript --launching-session`'s turns: each one's instruction, and its tool events."""
    turns: list[Turn] = []
    for block in re.split(r"^  turn \d+\n", rendered, flags=re.MULTILINE)[1:]:
        lines = block.splitlines()
        assert lines[0].strip() == "instruction", block
        instruction = [line[6:] for line in lines[1:] if line.startswith("      ")]
        events = [
            line.strip()
            for line in lines[1:]
            if line.startswith("    ") and not line.startswith("      ")
        ]
        turns.append(Turn("\n".join(instruction), events))
    return turns


@pytest.mark.parametrize("case", ["never-recorded", "another-session", "tool-call-only"])
def test_a_quote_not_among_the_sessions_user_turns_is_refused_naming_it(
    journey: Journey, case: str
) -> None:
    answered, quote = journey.refused[case].answered, journey.refused[case].quote
    said = answered.stdout + answered.stderr
    assert answered.returncode != 0, said
    assert quote in said, said


def test_plan_with_no_launcher_session_is_refused_and_creates_nothing(journey: Journey) -> None:
    said = journey.unidentified.stdout + journey.unidentified.stderr
    assert journey.unidentified.returncode != 0, said
    assert "no launcher session identifies this process" in said, said
    assert journey.unidentified_projects == [], journey.unidentified_projects
