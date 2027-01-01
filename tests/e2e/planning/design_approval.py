"""A plan's design approval as the planning road takes it, for the approval journeys.

The approval is the planning road's own tail, launched through the adopted engine: the `copy`
step running `just copy-plan` as the engine runs it, and the `approve-design` human node
whose item is exactly what the real `templates/planning/planning.md.j2` or `finishing.md.j2`
renders — a question quoting the copy step's `design_url`, `design_document` and
`design_approval_key` outputs, bound to the `design-approval` adapter `.onepipeline/config.yaml`
registers. The question is answered through the engine's own public item verbs, the store the
browser's **Action items** page acts on:

* **by the person** — `onepipeline human-items answer` with no manager session acting, so the
  engine records the person alone as its actor, as it records a person's own answer;
* **relayed by a manager** — `just human-items answer --as user`, which acts as the bench's
  manager session on the user's behalf, the user's words beside the choice.

Either runs the real adapter (`scripts/design-approval.sh`) over the real plan store before
the engine records the answer and attests the step. Nothing here writes an attestation itself.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from typing import Any, Literal, NamedTuple, NewType, TypedDict

import user_turns
from drafting import STORE
from planning_bench import Bench, run, runs_of, status, store_json
from project_fixtures import ApprovalBinding, approve_design

#: A record's qualified id, `<source>:<native id>`, as the plan store names it.
QualifiedId = NewType("QualifiedId", str)
#: The store's key for a document's content under one approval bar.
ApprovalKey = NewType("ApprovalKey", str)


class CopyOutputs(TypedDict):
    """What `just copy-plan` publishes as its step outputs."""

    design_url: str
    design_document: QualifiedId
    design_approval_key: ApprovalKey


class ApprovalAction(TypedDict):
    """The adapter an item's answer runs, and the choice that runs it."""

    adapter: str
    choice: str


class Question(TypedDict, total=False):
    """A human item as the engine lists it, in the fields these journeys read."""

    id: str
    state: str
    kind: str
    title: str
    body: str
    dedup_key: str
    created_at: str
    choices: list[dict[str, str]]
    approval: ApprovalBinding | None
    approval_action: ApprovalAction | None


class Attestation(TypedDict, total=False):
    """A `design-approval` attestation as the store holds it on a document."""

    note: str
    bar: str
    by: str
    at: str


#: The planning road's two plan graphs, each of which carries the approval node.
Template = Literal["planning", "finishing"]
#: The node the planning road waits on for the user's approval.
APPROVE = "approve-design"
#: The attestation kind the approval records and the launch gate reads.
KIND = "design-approval"
#: What a user typed in chat when they approved, which a manager relays with their choice.
APPROVED_IN_CHAT = "The design is right; approve it."
#: The engine's refusal of an approval whose key no longer names the document as it stands.
REREAD = "Re-read the current document"


def sh(bench: Bench, script: str) -> str:
    """One shell line in the bench's checkout, refused with its output when it fails."""
    done = run(bench, "bash", "-c", f"set -euo pipefail; {script}")
    assert done.returncode == 0, f"{script[:600]}\n{done.stdout[-2000:]}{done.stderr[-2000:]}"
    return done.stdout


def _members(bench: Bench, project: str) -> list[dict[str, Any]]:
    listed = store_json(bench, "task", "list", "--source", "authoring", "--project", project)
    items = listed.get("items")
    assert isinstance(items, list), listed
    return items


def rendered_item(
    bench: Bench, plan: str, native: str, template: Template, destination: str
) -> Question:
    """The `approve-design` node's `onepipeline.human_item`, as ``template`` renders it."""
    project = f"{native}-{template}-template"
    answers = ""
    if template == "planning":
        # The brief the planning run was launched with is the plan's own, which the planning
        # flow's user-words check holds the description to, so it is rendered with those answers.
        brief = store_json(bench, "project", "answers", plan)
        answers = (
            "--var brief=brief.yaml --var checklist=C "
            f"--var {shlex.quote('user_words=' + json.dumps(brief['user_words']))} "
            f"--var {shlex.quote('manager_guidance=' + str(brief['manager_guidance']))}"
        )
    sh(
        bench,
        f"{STORE} project create authoring --id {project} --title {shlex.quote(template)} "
        f"--template templates/planning/{template}.md.j2 --metadata onepipeline.schema_version=3 "
        f"--var plan={plan} --var native={native} --var plan_title={shlex.quote(native)} "
        f"--var brief_text=B --var destination={destination} {answers} "
        "--no-interactive > /dev/null",
    )
    (metadata,) = [
        one["item"]["metadata"]
        for one in _members(bench, f"authoring:{project}")
        if one["item"]["metadata"].get("onepipeline.id") == APPROVE
    ]
    item: Question = metadata["onepipeline.human_item"]
    return item


class Waiting(NamedTuple):
    """An approval run waiting on its question."""

    run_id: str
    #: The engine's answer to the launch.
    launched: subprocess.CompletedProcess[str]
    #: The open question standing for the approval node, the copy step's outputs substituted.
    item: Question


def launched(bench: Bench, plan: str, native: str, template: Template, destination: str) -> Waiting:
    """Launch ``plan``'s copy and approval, as ``template`` renders the approval node, through
    the adopted engine, which settles the copy and waits with the question raised."""
    item = json.dumps(rendered_item(bench, plan, native, template, destination))
    copy = json.dumps(["just", "copy-plan", plan, destination])
    project = f"authoring:{native}-{template}-approval"
    before = set(runs_of(bench))
    sh(
        bench,
        "printf 'The planning road tail.\\n' > .step.md; "
        f"{STORE} project create authoring --id {native}-{template}-approval "
        f"--title {shlex.quote(native + ' approval')} --body-file .step.md "
        "--metadata onepipeline.schema_version=3 --no-interactive > /dev/null; "
        f"copy=$({STORE} task create authoring --project {project} --title 'Copy the plan' "
        "--body-file .step.md --metadata 'onepipeline.id=\"copy\"' "
        "--metadata 'onepipeline.kind=\"command\"' "
        f"--metadata {shlex.quote('onepipeline.command=' + copy)} --no-interactive --json "
        "| jq -r '.items[0].id'); "
        f"{STORE} task create authoring --project {project} --title 'Approve the design' "
        f"--body-file .step.md --metadata 'onepipeline.id=\"{APPROVE}\"' "
        "--metadata 'onepipeline.kind=\"human\"' "
        f"--metadata {shlex.quote('onepipeline.human_item=' + item)} "
        '--depends-on "$copy" --no-interactive > /dev/null; rm -f .step.md',
    )
    started = run(
        bench,
        *("scripts/onepipeline.sh", "start", project),
        *("--launch-config", "config/onepipeline.workflows.yaml", "--dag-graph", "off"),
        seconds=900,
    )
    found = [one for one in runs_of(bench) if one not in before and "approval" in one.lower()]
    assert len(found) == 1, (runs_of(bench), started.stdout[-2000:], started.stderr[-3000:])
    (run_id,) = found
    states = nodes(bench, run_id)
    assert states == {"copy": "done", APPROVE: "waiting"}, (states, started.stderr[-3000:])
    return Waiting(run_id, started, standing(bench, run_id))


def nodes(bench: Bench, run_id: str) -> dict[str, str]:
    """Each node's status in ``run_id``."""
    listed = status(bench, run_id)["nodes"]
    assert isinstance(listed, list), listed
    return {str(node["id"]): str(node["status"]) for node in listed}


def _states(bench: Bench) -> list[str]:
    """Every state `human-items list --state` filters by, as the adopted engine's own help
    lists its possible values, so a state a later release adds is listed here with it."""
    told = run(bench, "scripts/onepipeline.sh", "human-items", "list", "--help")
    assert told.returncode == 0, told.stdout + told.stderr
    _, _, after = told.stdout.partition("--state <STATE>")
    values, _, _ = after.partition("\n\n      --")
    states = re.findall(r"^\s+- ([a-z-]+):", values, flags=re.MULTILINE)
    assert "open" in states, told.stdout
    return states


def items(bench: Bench, run_id: str) -> list[Question]:
    """Every item ``run_id`` raised, whatever its state, oldest first."""
    found: list[Question] = []
    for state in _states(bench):
        listed = run(
            bench,
            *("scripts/onepipeline.sh", "human-items", "list"),
            *("--run", run_id, "--state", state, "--json"),
        )
        assert listed.returncode == 0, listed.stdout + listed.stderr
        found.extend(entry["item"] for entry in json.loads(listed.stdout))
    return sorted(found, key=lambda one: str(one["created_at"]))


def standing(bench: Bench, run_id: str) -> Question:
    """The one open item of ``run_id``'s approval node."""
    (open_,) = [one for one in items(bench, run_id) if one["state"] == "open"]
    return open_


def approved_by_person(bench: Bench, item_id: str) -> subprocess.CompletedProcess[str]:
    """The person's own **Approve**: the engine's answer verb, with no manager session acting."""
    engine = str(bench.checkout / "node_modules" / ".bin" / "onepipeline")
    alone = {
        key: value
        for key, value in bench.environment.items()
        if key not in ("CLAUDE_CODE_SESSION_ID", "ONEPIPELINE_LAUNCHER_SESSION")
    }
    return run(
        bench._replace(environment=alone),
        *(engine, "human-items", "answer", item_id, "--choice", "approve"),
    )


def approved_by_manager(bench: Bench, item_id: str) -> subprocess.CompletedProcess[str]:
    """A manager relaying the user's chat approval with `just human-items answer --as user`."""
    session = bench.environment["CLAUDE_CODE_SESSION_ID"]
    # llmlint: ignore[tests_mirror_real_usage] A paid model alone types; this runs the real hook.
    user_turns.say(session, bench.tmp / "history", APPROVED_IN_CHAT, base=bench.environment)
    return run(
        bench,
        *("just", "human-items", "answer", item_id, "--choice", "approve"),
        *("--text", APPROVED_IN_CHAT, "--as", "user"),
    )


def reopened(bench: Bench, item_id: str) -> subprocess.CompletedProcess[str]:
    """`just human-items reopen` of an answered approval, its step attested or not, which runs
    the adapter's undo before the item reopens."""
    return run(bench, "just", "human-items", "reopen", item_id)


def approval_of(bench: Bench, document: str) -> Attestation | None:
    """The `design-approval` attestation the store holds for ``document``, or None.

    Read through the store's own check, which answers the record wherever the destination
    keeps it — in a local document, or as a board or Linear copy's one approval comment.
    """
    checked = run(
        bench,
        *("node_modules/.bin/onetaskgraph", "document", "attestation", "check", document),
        *("--kind", KIND, "--output", "json", "--no-interactive"),
    )
    assert checked.returncode in (0, 3), checked.stdout + checked.stderr
    answer = json.loads(checked.stdout)
    if answer["state"] == "absent":
        return None
    found: Attestation = answer["record"]
    return found


def approved_without_a_run(bench: Bench, project: str) -> ApprovalBinding:
    """Approve ``project``'s design document where no planning run asks for it.

    A plan a journey writes directly has no planning run to raise its design question. A
    journey about the launch gate
    rather than that flow hands the adapter the request the engine hands it on Approve,
    through :func:`project_fixtures.approve_design`, in the bench's checkout. Answers the
    adapter's answer, ``{board_copy, key}``.
    """
    return approve_design(project, bench.environment, bench.checkout, actor="user:journey")
