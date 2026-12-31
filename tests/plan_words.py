"""The `user_words`, `goals` and `manager_guidance` answers a test's plan records carry.

`templates/plan-task.md.j2` requires a `user_words` and a `goals` answer, and
`templates/plan-description.md.j2` a `user_words` and a `manager_guidance` one, with no
default: a plan's records are a verbatim copy of its brief's words, every task and design
document states its goals, and the plan store refuses a rendering that leaves a required
answer out. A journey about something else still renders its records through those templates,
so it answers them from here, the same words on every task and the description, as a planner
copies them from one brief.
"""

from __future__ import annotations

import functools
import json
import os
import shlex
from pathlib import Path
from typing import TypedDict

import user_turns

#: The user's words every such plan carries, one `{quote, context}` entry.
USER_WORDS: list[dict[str, str]] = [
    {"quote": "Give the service a health route operators can poll."}
]
#: The goals every such task, and its plan's design document, states.
GOALS: list[str] = ["Operators can poll the service's health."]
#: The manager's guidance its description carries.
MANAGER_GUIDANCE = "Document the route beside it."
#: The harness session the user said `USER_WORDS` in, which the description's claim names.
SESSION = "plan-words-user-session"


class UserWordsClaim(TypedDict):
    """A record's `onepipeline.user_words`: the harness session that said each quote, in order."""

    session: str
    quotes: list[str]


def claim_of(session: str, user_words: list[dict[str, str]]) -> UserWordsClaim:
    """The claim that ``session`` said each quote of ``user_words``, in order."""
    return {"session": session, "quotes": [entry["quote"] for entry in user_words]}


def claim() -> UserWordsClaim:
    """The description's `onepipeline.user_words`: `SESSION` said each quote, in order.

    A claim the history does not bear out is one the engine refuses, so the words are first
    said into the store this process names (`ONEHARNESS_HISTORY_DIR`), once per store.
    """
    history = os.environ.get(user_turns.HISTORY_DIR)
    if history:
        _said_into(history)
    return stated_claim()


def stated_claim() -> UserWordsClaim:
    """`claim`'s value alone, saying nothing into any store: for a record a test stands in
    at the store's boundary, which no engine checks."""
    return claim_of(SESSION, USER_WORDS)


@functools.cache
def _said_into(history: str) -> None:
    record(Path(history))


def record(history: Path, base: dict[str, str] | None = None) -> None:
    """Have the user of `SESSION` say `USER_WORDS` into the history store ``history``."""
    user_turns.say(SESSION, history, *(entry["quote"] for entry in USER_WORDS), base=base)


def _words_arguments() -> list[str]:
    return ["--var", f"user_words={json.dumps(USER_WORDS)}"]


def goals_arguments() -> list[str]:
    """The `goals` answer a plan task and a design document each require, as `--var` arguments."""
    return ["--var", f"goals={json.dumps(GOALS)}"]


def goals_flags() -> str:
    """`goals_arguments`, quoted for a bash command line."""
    return shlex.join(goals_arguments())


def task_arguments() -> list[str]:
    """A plan task's answers to the user's words and its goals, as `--var` arguments."""
    return [*_words_arguments(), *goals_arguments()]


def description_arguments() -> list[str]:
    """A plan description's answers to the user's words and the manager's guidance."""
    return [*_words_arguments(), "--var", f"manager_guidance={MANAGER_GUIDANCE}"]


def claim_arguments() -> list[str]:
    """The description's `onepipeline.user_words` claim, as `--metadata` arguments of the
    `project create` that renders it."""
    return ["--metadata", f"onepipeline.user_words={json.dumps(claim())}"]


def task_flags() -> str:
    """`task_arguments`, quoted for a bash command line."""
    return shlex.join(task_arguments())


def description_flags() -> str:
    """`description_arguments` and `claim_arguments`, quoted for a `project create` line."""
    return shlex.join([*description_arguments(), *claim_arguments()])
