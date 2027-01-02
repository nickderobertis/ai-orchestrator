#!/usr/bin/env python3
"""The follow-up agent's choices, for a journey whose paid model is doubled.

`tests/e2e/fake_codex.py` stands in for the provider and runs, on a turn whose prompt carries
a scripted marker, the argument vectors a journey keys to that marker. This is the one those
journeys key: it decides what a model would — which draft becomes a ticket, which goes as
evidence onto a ticket already on the board, what the budget input is disposed as, what each
person's comment is answered with, what each groomed ticket's verdict is — and does it with
the real programs a model would run: `onefollowup ticket validate|copy|comment`, `onefollowup
check` and `onefollowup groom check`, the plan store's own `task comment add`, and the files
onefollowup's task says the agent writes. Every record any of it leaves is those programs'.

    scripted_agent.py verify <checkout> <batch> <new-draft-title> <evidence-draft-title> \
        <existing-item> <existing-root-cause>
    scripted_agent.py feedback <checkout> <batch>
    scripted_agent.py file <checkout> <batch> <root-cause>[=<repository>]...
    scripted_agent.py leave-unanswered <checkout> <batch> <root-cause>[=<repository>]...
    scripted_agent.py groom <checkout> <verdicts-by-title.json>

`leave-unanswered` files as `file` does and ends its turn with every other input of the batch
unanswered, over a failing `onefollowup check`; `verify` and `file` end on a passing one.

It reads onefollowup's store from `ONEFOLLOWUP_STORE`, which the journey's launch exported
and the dispatch inherited.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

#: The ticket the verifying agent files for the first draft.
NEW_ROOT_CAUSE = "listing-cursor-skips-last-page"

#: A basis commit, as the agent would record from the repository's base branch.
BASIS = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def _run(checkout: Path, argv: list[str], stdin: str = "", expected: int = 0) -> dict[str, object]:
    ran = subprocess.run(  # noqa: S603 - the real onefollowup, as the task tells the agent
        argv, cwd=checkout, input=stdin, text=True, capture_output=True, check=False
    )
    if ran.returncode != expected or not ran.stdout.strip():
        raise SystemExit(f"{argv} exited {ran.returncode}: {ran.stdout}{ran.stderr}")
    answer: dict[str, object] = json.loads(ran.stdout)
    return answer


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


#: When the agent verified its ticket, as its record states it.
VERIFIED_AT = "2026-11-13T12:00:00Z"

#: The verdict record schema `onefollowup groom check` reads, as the shard task states it.
GROOM_VERDICT_SCHEMA = 2

#: What the agent judged of the root cause, in the record's `impact` alone, as the shipped
#: task teaches: never as lines in the body.
IMPACT = {
    "Severity": "high",
    "Workaround": "request the last page by number",
    "Severity with the workaround": "medium",
}


def witness(repository: str) -> str:
    """The `path:line` the agent's claim rests on, at the basis commit."""
    return f"{repository} src/cursor.py:12 at {BASIS}"


def _ticket(
    batch: str, repository: str, host: str, draft: str, title: str, cause: str = NEW_ROOT_CAUSE
) -> str:
    """A ticket in onefollowup's shipped default shape: every part plain, a one-unit fix,
    prose-only evidence, and every value the priority and the board read in its record."""
    record = {
        "schema": 14,
        "root_cause": cause,
        "repository": repository,
        "created_by_run": batch,
        "owning_runs": [batch],
        "drafts": [draft],
        "basis": {repository: BASIS},
        "witnesses": [witness(repository)],
        "verified_at": VERIFIED_AT,
        "host": host,
        "frequency": "intermittent",
        "impact": IMPACT,
    }
    name = repository.rsplit("/", 1)[-1]
    sections = {
        "Root cause": (
            "A listing stops one page early, so a reader of a long listing never sees its last "
            "page of results."
        ),
        "Impact": (
            "**Who is affected.** Readers of long listings.\n"
            "**What it costs them.** The last page of results, on every long listing.\n"
            "**What it costs the product owner.** Some readers miss results each week.\n"
            "**Cost of the workaround.**\n"
            "- Applying it: one more request per listing, by the reader\n"
            "- Side effects on the outcome: none\n"
            "- Discovery: the failure names it"
        ),
        "Examples": f"{title}.",
        "Suggested fix": (
            "**Contributing locations.**\n"
            f"- {name} `src/cursor.py`: stops the cursor before the last page\n\n"
            f"### Stop the cursor after the last page — `{name}`\n\n"
            "Stop the cursor after the last page rather than before it, so every page of a "
            "listing is read. This changes behaviour without changing an interface."
        ),
        "Evidence": "A reader paged a long listing at the basis and page 9 of 9 never rendered.",
    }
    body = "".join(f"## {heading}\n\n{text}\n\n" for heading, text in sections.items())
    return (
        f'---\ntitle: "{name}: {title}"\nmetadata:\n  orchestrator.follow-up: '
        f"{json.dumps(record)}\n---\n{body.rstrip()}\n"
    )


def sources(host: str, repository: str, drafts: list[str]) -> str:
    """The `--sources-file` an evidence comment is staged with: its provenance, held as a
    ticket record's is, which the shipped comment collapses under its opening summary."""
    return json.dumps(
        {
            "host": host,
            "basis": {repository: BASIS},
            "drafts": drafts,
            "witnesses": [witness(repository)],
        }
    )


#: How `prepare`'s task opens the duplicate candidates its search found for one draft or input,
#: and how it lists each, as onefollowup's shipped task template renders them.
CANDIDATES_OPENING = re.compile(r"^Candidates on the destination for `(?P<input>[^`]+)`:$")
CANDIDATE_LINE = re.compile(r"^- `(?P<item>[^`]+)` — ")


def candidates(task: str) -> dict[str, list[str]]:
    """Each draft or input's duplicate candidates, as the rendered task lists them."""
    found: dict[str, list[str]] = {}
    listing: list[str] | None = None
    for line in task.splitlines():
        opening = CANDIDATES_OPENING.match(line)
        if opening is not None:
            listing = found.setdefault(opening["input"], [])
            continue
        if listing is None or not line.strip():
            continue
        candidate = CANDIDATE_LINE.match(line)
        if candidate is None:
            listing = None
        else:
            listing.append(candidate["item"])
    return found


def dismissed(found: dict[str, list[str]], draft: str, related: str | None) -> list[object]:
    """The answer's `dismissed`: every candidate of ``draft`` but ``related``, the one this
    batch's evidence comment is staged on, each with why its root cause differs."""
    return [
        {"item": candidate, "reason": "Its root cause is a different rule from this draft's."}
        for candidate in found.get(draft, [])
        if candidate != related
    ]


def verify(checkout: Path, batch: str, new: str, evidence: str, item: str, cause: str) -> None:
    """File the first draft as a ticket, the second as evidence on ``item``, dispose the rest."""
    store = Path(os.environ["ONEFOLLOWUP_STORE"])
    work = store / ".onefollowup"
    answers = work / "dispositions" / f"{batch}.json"
    held = json.loads(answers.read_text(encoding="utf-8"))
    shown = _run(checkout, ["onefollowup", "config", "show"])
    config = shown["config"]
    assert isinstance(config, dict), shown
    host = str(config["host_label"])
    drafts = {draft for draft in held["drafts"]}
    new_draft = next(draft for draft in drafts if draft.endswith(_slug(new)))
    evidence_draft = next(draft for draft in drafts if draft.endswith(_slug(evidence)))
    repository = "github.com/nickderobertis/some-service"

    tickets = work / "tasks" / batch / "tickets"
    tickets.mkdir(parents=True, exist_ok=True)
    (tickets / f"{NEW_ROOT_CAUSE}.md").write_text(
        _ticket(batch, repository, host, new_draft, new), encoding="utf-8"
    )
    _run(checkout, ["onefollowup", "ticket", "validate", "--batch", batch, NEW_ROOT_CAUSE])
    _run(checkout, ["onefollowup", "ticket", "copy", "--batch", batch, NEW_ROOT_CAUSE])
    provenance = work / "tasks" / batch / "evidence-sources.json"
    provenance.write_text(sources(host, repository, [evidence_draft]), encoding="utf-8")
    _run(
        checkout,
        ["onefollowup", "ticket", "comment", "--batch", batch, "--item", item]
        + ["--root-cause", cause, "--sources-file", str(provenance)],
        "The scroll-back journey failed again on a detached button while the first screen "
        "was handed off.\n",
    )
    # The shipped task's step 10: after every evidence comment, a re-estimate of that item.
    _run(checkout, ["onefollowup", "ticket", "re-estimate", "--batch", batch, item])

    # The task's rule for a ticket-filing answer: every candidate `prepare` listed under its
    # draft is related, by this batch's evidence comment staged on it, or dismissed.
    found = candidates((work / "tasks" / batch / "task.md").read_text(encoding="utf-8"))
    dispositions = [
        {
            "draft": new_draft,
            "disposition": "filed",
            "root_causes": [NEW_ROOT_CAUSE],
            "detail": "Verified at the basis.",
            "kind": "root-cause",
            "dismissed": dismissed(found, new_draft, None),
        },
        {
            "draft": evidence_draft,
            "disposition": "filed",
            "root_causes": [cause],
            "detail": "Evidence on the existing item for the same root cause.",
            "kind": "root-cause",
            "dismissed": dismissed(found, evidence_draft, item),
        },
    ]
    # Every other input the batch was prepared with, the budget overrun among them.
    for entry in sorted(drafts - {new_draft, evidence_draft}):
        dispositions.append(
            {
                "draft": entry,
                "disposition": "not-reproducible",
                "root_causes": [],
                "detail": "The change landed within its budget when re-measured at the basis.",
                "kind": "root-cause",
            }
        )
    held["dispositions"] = dispositions
    answers.write_text(json.dumps(held, indent=2) + "\n", encoding="utf-8")
    _run(checkout, ["onefollowup", "check", "--batch", batch])


#: The repository a ticket is about when `file` names none for its root cause.
FILED_REPOSITORY = "github.com/nickderobertis/some-service"


#: What `onefollowup check` exits with while the batch is not sound.
UNSOUND = 1


def file(checkout: Path, batch: str, causes: dict[str, str], check_exits: int = 0) -> None:
    """File one ticket per root cause of ``causes``, each about the repository it maps to,
    from the batch's draft titled for it (`The <root-cause> drafted`), dismissing every
    candidate `prepare` found for each draft, beside the answers an earlier pass gave, which
    the task says to leave as they stand, and end on a check exiting ``check_exits``."""
    store = Path(os.environ["ONEFOLLOWUP_STORE"])
    work = store / ".onefollowup"
    answers = work / "dispositions" / f"{batch}.json"
    held = json.loads(answers.read_text(encoding="utf-8"))
    config = _run(checkout, ["onefollowup", "config", "show"])["config"]
    assert isinstance(config, dict), config
    tickets = work / "tasks" / batch / "tickets"
    tickets.mkdir(parents=True, exist_ok=True)
    drafted = {}
    for cause, repository in causes.items():
        (draft,) = (draft for draft in held["drafts"] if draft.endswith(_slug(f"{cause} drafted")))
        drafted[cause] = draft
        (tickets / f"{cause}.md").write_text(
            _ticket(batch, repository, str(config["host_label"]), draft, f"{cause} fails", cause),
            encoding="utf-8",
        )
        _run(checkout, ["onefollowup", "ticket", "validate", "--batch", batch, cause])
        _run(checkout, ["onefollowup", "ticket", "copy", "--batch", batch, cause])
    found = candidates((work / "tasks" / batch / "task.md").read_text(encoding="utf-8"))
    held["dispositions"] += [
        {
            "draft": draft,
            "disposition": "filed",
            "root_causes": [cause],
            "detail": "Verified at the basis.",
            "kind": "root-cause",
            "dismissed": dismissed(found, draft, None),
        }
        for cause, draft in drafted.items()
    ]
    answers.write_text(json.dumps(held, indent=2) + "\n", encoding="utf-8")
    _run(checkout, ["onefollowup", "check", "--batch", batch], expected=check_exits)


def _ticked(line: str, label: str) -> str | None:
    prefix = f"- {label}: `"
    return line[len(prefix) : -1] if line.startswith(prefix) and line.endswith("`") else None


def feedback(checkout: Path, batch: str) -> None:
    """Answer every comment this dispatch's feedback file of ``batch`` quotes, once.

    The file is the one `just follow-ups-answer-batch` created this dispatch's run for, the run
    named `<batch>-answers-<file stem>`, each `.` of the stem a `-`, so a batch launched once
    per board group has each group's file answered by its own turn, reading none of another
    group's.
    """
    store = Path(os.environ["ONEFOLLOWUP_STORE"])
    stem = _dispatched_run().removeprefix(f"{batch}-answers-")
    folder = store / ".onefollowup" / "feedback" / batch
    (quoted,) = (one for one in folder.glob("*.md") if one.stem.replace(".", "-") == stem)
    for quoted_file in [quoted]:
        account = quoted_file.with_name(f"{quoted_file.stem}.responses.json")
        if account.exists():
            continue
        responses = []
        issue = comment = opening = marker = None
        for line in quoted_file.read_text(encoding="utf-8").splitlines():
            found = re.match(
                r'<!-- orchestrator:follow-up-quoted issue="([^"]+)" comment="([^"]+)"', line
            )
            if found:
                issue, comment = found.group(1), found.group(2)
                opening = marker = None
                continue
            opening = _ticked(line, "Reply opening") or opening
            marker = _ticked(line, "Marker if it confirms") or marker
            if issue and comment and opening and marker:
                posted = subprocess.run(  # noqa: S603 - the store's own comment verb
                    ["onetaskgraph", "task", "comment", "add", issue, "--author", "follow-up"]
                    + ["--json"],
                    cwd=store,
                    input=f"{opening}\n\nThank you: the ticket stands as written.\n\n{marker}\n",
                    text=True,
                    capture_output=True,
                    check=False,
                )
                if posted.returncode != 0:
                    raise SystemExit(f"the reply was refused: {posted.stdout}{posted.stderr}")
                reply = _reply_id(json.loads(posted.stdout))
                responses.append(
                    {
                        "comment": comment,
                        "issue": issue,
                        "action": "Read the ticket against the comment.",
                        "reply": reply,
                        "reply_url": None,
                        "reply_fallback": None,
                        "verdict": "confirms",
                    }
                )
                issue = comment = opening = marker = None
        account.write_text(
            json.dumps(
                {
                    "schema": 3,
                    "run": batch,
                    "feedback": quoted_file.name,
                    "responses": responses,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        _run(checkout, ["onefollowup", "comments", "check", "--feedback", str(quoted_file)])


def _dispatched_run() -> str:
    """The run this turn was dispatched in, as the engine exported it to the dispatch: the
    shard or feedback plan the recipe created and named for the file the task names."""
    run = os.environ.get("ONEPIPELINE_RUN_ID", "")
    if not run:
        raise SystemExit("scripted_agent.py: no ONEPIPELINE_RUN_ID; run it inside a dispatch")
    return run


def groom(checkout: Path, verdicts: Path) -> None:
    """Answer each ticket of this dispatch's grooming shard with the verdict its title keys.

    ``verdicts`` maps a ticket's title to its verdict record less `schema_version` and
    `ticket`, its `duplicate_of` naming the other ticket by title; the shard's task names each
    ticket's id beside its title, and the agent writes the ids it read there. The shard is the
    one `just groom --verify` created this dispatch's run for, named as the shard is, so a
    batch of several shards — one per board — has each answered by its own turn, reading
    only its own task and snapshot.
    """
    store = Path(os.environ["ONEFOLLOWUP_STORE"])
    by_title = json.loads(verdicts.read_text(encoding="utf-8"))
    shard = _dispatched_run()
    (task,) = sorted((store / ".onefollowup" / "groom").glob(f"*/{shard}/task.md"))
    text = task.read_text(encoding="utf-8")
    listed = dict((title, ticket) for ticket, title in re.findall(r"^### (\S+): (.+)$", text, re.M))
    # `snapshot.json`, or with more than one board group the shard's group's
    # `snapshot-<group>.json`.
    snapshot = re.search(r"^ {4}(\S*snapshot[^/\s]*\.json)$", text, re.M)
    assert snapshot is not None, text
    ids = {
        str(ticket["title"]): str(ticket["ticket"])
        for ticket in json.loads(Path(snapshot.group(1)).read_text(encoding="utf-8"))["tickets"]
    }
    lines = []
    for title, ticket in listed.items():
        verdict = dict(by_title[title])
        if verdict["duplicate_of"] is not None:
            verdict["duplicate_of"] = ids[verdict["duplicate_of"]]
        lines.append(
            json.dumps({"schema_version": GROOM_VERDICT_SCHEMA, "ticket": ticket} | verdict)
        )
    task.with_name("verdicts.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    _groom_check(checkout, task.parent.parent.name, set(listed.values()))


def _groom_check(checkout: Path, batch: str, ours: set[str]) -> None:
    """Run `groom check`, as the shard's task says, and hold it to naming no problem of
    ``ours``: the task asks the agent to correct only the problems that are its own, and while
    another shard's turn has not answered yet, check names that shard's tickets."""
    argv = ["onefollowup", "groom", "check", "--batch", batch]
    ran = subprocess.run(  # noqa: S603 - the real onefollowup, as the task tells the agent
        argv, cwd=checkout, text=True, capture_output=True, check=False
    )
    if ran.returncode == 0:
        return
    problems = json.loads(ran.stdout)["problems"] if ran.returncode == 2 else None
    if problems is None or any(problem.get("ticket") in ours | {None} for problem in problems):
        raise SystemExit(f"{argv} exited {ran.returncode}: {ran.stdout}{ran.stderr}")


def _reply_id(answer: object) -> str:
    """The id the store gave the comment it added."""
    if isinstance(answer, dict) and isinstance(answer.get("id"), str):
        return str(answer["id"])
    raise SystemExit(f"the store named no comment id: {answer}")


def main(argv: list[str]) -> None:
    match argv:
        case ["verify", checkout, *rest]:
            verify(Path(checkout), *rest[:5])
        case ["file" | "leave-unanswered" as choice, checkout, batch, *causes] if causes:
            file(
                Path(checkout),
                batch,
                dict(
                    (cause, repository or FILED_REPOSITORY)
                    for cause, _, repository in (one.partition("=") for one in causes)
                ),
                check_exits=UNSOUND if choice == "leave-unanswered" else 0,
            )
        case ["groom", checkout, verdicts]:
            groom(Path(checkout), Path(verdicts))
        case [_, checkout, batch, *_]:
            feedback(Path(checkout), batch)
        case _:
            raise SystemExit(f"scripted_agent.py: unrecognized arguments {argv}")


if __name__ == "__main__":
    main(sys.argv[1:])
