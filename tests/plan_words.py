"""The `user_words` and `manager_guidance` answers a test's plan records carry.

`templates/plan-task.md.j2` requires a `user_words` answer, and `templates/plan-description.md.j2`
a `user_words` and a `manager_guidance` one, with no default: a plan's records are a verbatim
copy of its brief's words, and the plan store refuses a rendering that answers neither. A
journey about something else still renders its records through those templates, so it answers
them from here, the same words on every task and the description, as a planner copies them
from one brief.
"""

from __future__ import annotations

import json
import shlex

#: The user's words every such plan carries, one `{quote, context}` entry.
USER_WORDS: list[dict[str, str]] = [
    {"quote": "Give the service a health route operators can poll."}
]
#: The manager's guidance its description carries.
MANAGER_GUIDANCE = "Document the route beside it."


def task_arguments() -> list[str]:
    """A plan task's answers to the user's words, as `--var` arguments."""
    return ["--var", f"user_words={json.dumps(USER_WORDS)}"]


def description_arguments() -> list[str]:
    """A plan description's answers to the user's words and the manager's guidance."""
    return [*task_arguments(), "--var", f"manager_guidance={MANAGER_GUIDANCE}"]


def task_flags() -> str:
    """`task_arguments`, quoted for a bash command line."""
    return shlex.join(task_arguments())


def description_flags() -> str:
    """`description_arguments`, quoted for a bash command line."""
    return shlex.join(description_arguments())
