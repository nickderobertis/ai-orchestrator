"""Tickets filed by a batch of this host, through onefollowup's own verbs, for a journey.

A journey that needs onefollowup to hold a ticket as one it filed files it the way a finished
run's follow-ups are filed: the engine records a finished run, named as the batch, so the
`batch_preparing` hook `onefollowup.yaml` configures reads a run it recorded; then `draft`,
`prepare`, the follow-up agent's choices (`scripted_agent.py file`), `publish` and
`settle`. The ticket lands wherever the store's placement sends it — the destination, or a board
its routes reach — and carries every record onefollowup writes, none of it written by hand.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Literal, NamedTuple, TypedDict

import yaml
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


def local_remotes(root: Path) -> Path:
    """A git configuration under which `https://github.com/<owner>/<name>.git`, where grooming
    fetches a ticket's repository from, is read from `<root>/repos/github.com/<owner>/<name>.git`
    instead: the value a journey gives `GIT_CONFIG_GLOBAL`."""
    gitconfig = root / "gitconfig"
    gitconfig.write_text(
        "[user]\n\tname = Groom Journey\n\temail = groom@example.invalid\n"
        f'[url "file://{root / "repos" / "github.com"}/"]\n\tinsteadOf = https://github.com/\n'
        '[uploadpack]\n\tallowFilter = true\n[protocol "file"]\n\tallow = always\n',
        encoding="utf-8",
    )
    return gitconfig


def title(cause: str, repository: str) -> str:
    """The title `file_tickets` gives the ticket it files for ``cause`` about ``repository``."""
    return f"{repository.rsplit('/', 1)[-1]}: {cause} fails"


#: When a ticket a journey ages was last groomed and last had evidence: over a month before any
#: run of the journey, so this host's `groom.expire_after_days` has passed for it.
LONG_AGO = "2026-10-01T09:00:00Z"

#: The metadata keys of the two records, under this host's `orchestrator` namespace.
GROOM_KEY = "orchestrator.groom"
EVIDENCE_KEY = "orchestrator.evidence"


class GroomRecord(TypedDict):
    """A groomed ticket's `groom` record, schema 1, as onefollowup's README declares it."""

    schema_version: Literal[1]
    batch: str
    verified_at: str
    verdict: Literal["keep"]
    repository: str
    commit: str
    evidence_paths: list[str]
    content_digest: str
    overlap_comments: list[dict[str, str]]


class EvidenceRecord(TypedDict):
    """A groomed ticket's evidence record (C3), schema 1, as onefollowup's README declares it."""

    schema_version: Literal[1]
    latest_evidence_at: str


class Groomed(NamedTuple):
    """The two records a ticket grooming kept holds beside each other."""

    groom: GroomRecord
    evidence: EvidenceRecord

    def metadata(self) -> dict[str, GroomRecord | EvidenceRecord]:
        """Both records, by the metadata key each is stored at."""
        return {GROOM_KEY: self.groom, EVIDENCE_KEY: self.evidence}


# llmlint: ignore-block[tests_mirror_real_usage] A month passing has no interface a journey can
# drive short of waiting it out, and the task this seed was written for names it the one place
# this host writes the evidence record (C3): grooming expires only a ticket carrying one, so the
# records are dated a month back by hand, and everything that then reads them — prepare, check,
# publish and the follow-up run's reopen — is the real pinned onefollowup's.
def groomed_records(
    title: str, content: str, repository: str, commit: str, at: str = LONG_AGO
) -> Groomed:
    """The `groom` record and the evidence record (C3) a ticket grooming kept at ``at`` holds:
    grooming expires only a ticket carrying C3, so this is the one place this host writes that
    shape, and a journey seeding it turns red if it drifts, because the pinned onefollowup then
    refuses the record and expires nothing."""
    digest = hashlib.sha256(
        json.dumps(
            [title.strip(), content.strip()], separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()
    stamp = at.replace("-", "").replace(":", "")
    return Groomed(
        GroomRecord(
            schema_version=1,
            batch=f"groom-{stamp}",
            verified_at=at,
            verdict="keep",
            repository=repository,
            commit=commit,
            evidence_paths=[],
            content_digest=f"sha256:{digest}",
            overlap_comments=[],
        ),
        EvidenceRecord(schema_version=1, latest_evidence_at=at),
    )


def age(path: Path, repository: str, commit: str, at: str = LONG_AGO) -> None:
    """Make the open ticket at ``path``, filed by ``file_tickets``, one whose latest evidence is
    ``at``: its follow-up record verified then, and groomed then with nothing since."""
    _, front, body = path.read_text(encoding="utf-8").split("---\n", 2)
    held = yaml.safe_load(front)
    metadata = held["metadata"]
    metadata["orchestrator.follow-up"]["verified_at"] = at
    metadata.update(groomed_records(held["title"], body, repository, commit, at).metadata())
    path.write_text(
        f"---\n{yaml.safe_dump(held, sort_keys=False, allow_unicode=True)}---\n{body}",
        encoding="utf-8",
    )


# llmlint: ignore-end[tests_mirror_real_usage]
