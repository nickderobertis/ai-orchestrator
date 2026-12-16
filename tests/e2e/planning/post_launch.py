"""Reading what a launch left on a plan, for the post-launch journeys.

A plan the engine has launched carries `onepipeline.driver` in its project metadata, the claim
its driver writes, kept whatever its value once nothing drives the plan. The launch gate,
`scripts/plan-attestation-check.sh`, reads that key's presence as the plan having been
launched before, so these journeys read it as the store answers it, and read every approval
question the bench's item store holds, through the engine's own item verb.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any, NamedTuple

from copied_clearance import QualifiedId
from planning_bench import Bench, run, store_json

#: The key the engine writes on a project it launches.
DRIVER = "onepipeline.driver"
#: The start of every approval question's dedup key.
ADAPTER = "design-approval"
#: The registered check a launch runs, given to `plan check` as the launch gives it.
GATE = "scripts/plan-attestation-check.sh"


class Questions(NamedTuple):
    """How many approval questions the item store held before the updates, and after."""

    before: int
    after: int


class Design(NamedTuple):
    """A design document as the store holds it: its content, and the template answers that
    rendered it, serialized."""

    content: str
    template: str


class DesignPair(NamedTuple):
    """A plan's design document in `authoring` and on its board copy."""

    authoring: Design
    board: Design


def project_metadata(bench: Bench, project: QualifiedId) -> dict[str, Any]:
    """``project``'s metadata as the store's `project show` answers it."""
    items = store_json(bench, "project", "show", project)["items"]
    assert isinstance(items, list) and len(items) == 1, items
    metadata = items[0]["item"]["metadata"]
    assert isinstance(metadata, dict), items
    return metadata


def launched_before(bench: Bench, project: QualifiedId) -> bool:
    """Whether ``project`` holds the key its first launch writes, whatever its value."""
    return DRIVER in project_metadata(bench, project)


def approval_questions(bench: Bench) -> list[dict[str, Any]]:
    """Every design-approval question the bench's item store holds, in any state."""
    listed = run(bench, "scripts/onepipeline.sh", "human-items", "list", "--json")
    assert listed.returncode == 0, listed.stdout + listed.stderr
    return [
        entry["item"]
        for entry in json.loads(listed.stdout)
        if str(entry["item"]["dedup_key"]).startswith(f"{ADAPTER}:")
    ]


def said(done: subprocess.CompletedProcess[str]) -> str:
    """Everything a finished command printed."""
    return f"{done.stdout}{done.stderr}"
