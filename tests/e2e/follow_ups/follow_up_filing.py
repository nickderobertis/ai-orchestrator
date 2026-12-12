"""Tickets filed by a batch of this host, through onefollowup's own verbs, for a journey.

A journey that needs onefollowup to hold a ticket as one it filed files it the way a finished
run's follow-ups are filed: the engine records a finished run, named as the batch, so the
`batch_preparing` hook `onefollowup.yaml` configures reads a run it recorded; then `draft`,
`prepare`, the follow-up agent's choices (`scripted_agent.py file`), `publish` and
`settle`. The ticket lands wherever the store's placement sends it — the destination, or a board
its routes reach — and carries every record onefollowup writes, none of it written by hand.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from project_fixtures import project_from_plan
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

#: The follow-up agent's choices, which `file` stages and copies as tickets.
AGENT = Path(__file__).with_name("scripted_agent.py")
#: Each draft's body, in the shape onefollowup's draft verb takes.
DRAFT_BODY = (
    "## What happened\nA reader missed results.\n\n## Where\n`src/cursor.py`.\n\n"
    "## Why it is out of scope\nThe run was about something else.\n\n"
    "## Evidence\nSeen in the run's own log.\n"
)


def ok(environment: Mapping[str, str], argv: list[str], stdin: str = "") -> str:
    """Run ``argv`` in this checkout, answering its output, and fail naming it unless it
    exited 0."""
    ran = subprocess.run(  # noqa: S603 - this checkout's recipes and the installed verbs
        argv,
        cwd=REPO_ROOT,
        env=dict(environment),
        input=stdin,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(300),
        check=False,
    )
    assert ran.returncode == 0, f"{argv}: {ran.stdout}{ran.stderr}"
    return ran.stdout


def finished_run(environment: Mapping[str, str], root: Path, batch: str) -> None:
    """Launch a one-command plan named ``batch`` to completion, the run whose drafts the
    batch holds, so its `batch_preparing` hook reads a run the engine recorded."""
    plan = root / f"{batch}.plan.json"
    plan.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "goal": {"text": "Finish, landing nothing"},
                "name": batch,
                "tasks": [{"id": "finish", "kind": "command", "command": ["true"]}],
            }
        ),
        encoding="utf-8",
    )
    ok(
        environment,
        ["scripts/onepipeline.sh", "start", project_from_plan(plan, batch)]
        + ["--launch-config", "config/onepipeline.workflows.yaml", "--dag-graph", "off"],
    )
    status = json.loads(ok(environment, ["scripts/onepipeline.sh", "status", batch, "--json"]))
    assert status["public_id"] == batch, status


def file_tickets(
    environment: Mapping[str, str], root: Path, batch: str, causes: Mapping[str, str]
) -> None:
    """File one ticket per root cause of ``causes`` as batch ``batch``, each about the
    repository it maps to and titled `<repository name>: <root cause> fails`."""
    finished_run(environment, root, batch)
    for cause, repository in causes.items():
        ok(
            environment,
            ["onefollowup", "draft", "--batch", batch, "--title", f"The {cause} drafted"]
            + ["--repository", repository],
            DRAFT_BODY,
        )
    ok(environment, ["onefollowup", "prepare", "--batch", batch])
    ok(
        environment,
        [sys.executable, str(AGENT), "file", str(REPO_ROOT), batch]
        + [f"{cause}={repository}" for cause, repository in causes.items()],
    )
    ok(environment, ["onefollowup", "publish", "--batch", batch])
    ok(environment, ["onefollowup", "settle", "--batch", batch])


def title(cause: str, repository: str) -> str:
    """The title `file_tickets` gives the ticket it files for ``cause`` about ``repository``."""
    return f"{repository.rsplit('/', 1)[-1]}: {cause} fails"
