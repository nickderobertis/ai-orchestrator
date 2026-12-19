"""The road a reviewed plan takes onto a tracker and into a launch, for the copy journeys.

A plan is reviewed where it is authored, copied onto a tracker, approved there by its design
document, copied again unchanged, and launched from the copy. Each step is the recipe a
manager runs for it (`just review-plan`, `just copy-plan`, `just orchestrate`) on a
`planning_bench` host, and the approval is the planning road's own question answered
(`design_approval`): the copy step and the `approve-design` node as the real planning
templates render them, Approve answered by the person or relayed by a manager. Each reading
is the plan store's own answer, the launch gate's own refusal, or what the doubled judge was
handed.

`kept` is that road with nothing edited; `edited` changes a task and the description, then
the design document, in `authoring` after the approval, as a replan does.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NamedTuple, NewType

import design_approval
import onetaskgraph_user_layer
import pytest
from drafting import RESOLVE, STORE, design_commands, fixed_words_commands, plan_commands
from linear_board import LinearBoard, linear_board
from planning_bench import Bench, bench, judge_only_turns, just, run, runs_of, status, store_json

#: A record's qualified id, `<source>:<native id>`, as the plan store names it.
QualifiedId = NewType("QualifiedId", str)

ROUTE, DOCS = "route", "docs"
#: The two attestation kinds the launch gate reads, as its refusals name them.
REVIEW, APPROVAL = "plan-review", "design-approval"
#: What each meaning-changing edit writes, so its record's renewed review is found by it.
TASK_EDIT = "Answer the health route with its uptime."
PROJECT_EDIT = "Add a health route reporting uptime and document it."
DESIGN_EDIT = "W, polled by operators."
#: Each record exercises the seven rewrites that refused the measured Linear launch,
#: including brackets in a comment rather than only in visible prose.
LINEAR_CONSTRUCTS = (
    "Paragraph **bold text\nnext line**.\n- **wrapped list\n  continuation**\n"
    "- *Read `health` here.*\n\n~~~sh\necho health\n~~~\n\n<!-- [draft] -->"
)
OVERVIEW = "Add a health route and document it.\n\n" + LINEAR_CONSTRUCTS


#: The example user layer's Linear source an organization's plans land on.
LINEAR = onetaskgraph_user_layer.ORGANIZATION_PLANS
#: The one Linear credential name `scripts/dispatch-env.sh` hands a launch's driver, which
#: the journey's layer names in place of the example's own so the launch can read the copy.
DRIVER_LINEAR_KEY_ENV = "HELLOPATIENT_LINEAR_API_KEY"


def linear_layer(endpoint: str) -> dict[str, Any]:
    """A user layer declaring the example's Linear plans source alone, served at ``endpoint``."""
    declared = dict(onetaskgraph_user_layer.example()["sources"][LINEAR])
    declared["config"] = {
        **declared["config"],
        "endpoint": endpoint,
        "api_key_env": DRIVER_LINEAR_KEY_ENV,
    }
    # Human tasks go to the bench's own local source, so the tracker projects none.
    del declared["task_projection"]
    return {"sources": {LINEAR: declared}}


class LinearHosted(NamedTuple):
    """A planning host whose user layer declares the Linear tracker, and that tracker's wire."""

    bench: Bench
    board: LinearBoard


@contextmanager
def linear_hosted(
    tmp: Path, oneharness_bin: str, session: str, **environment: str
) -> Iterator[LinearHosted]:
    """A planning bench whose `LINEAR` source is the loopback Linear wire, every run it started
    stopped on the way out."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    # llmlint: ignore[e2e_not_mocked] Only Linear's HTTP API is substituted, by a wire that stores what the plan store writes as Linear stores it.  # noqa: E501 - a directive is one line
    with linear_board() as board:
        layer = linear_layer(board.endpoint)
        settings = {
            f"sources.{LINEAR}.config.{key}": value
            for key, value in layer["sources"][LINEAR]["config"].items()
        }
        bench_ = bench(
            tmp,
            oneharness_bin,
            session,
            rendered_only_as_configured=True,
            **board.environment(LINEAR, settings),
            **environment,
            XDG_CONFIG_HOME=str(onetaskgraph_user_layer.installed(tmp / "config-home", layer)),
        )
        try:
            yield LinearHosted(bench_, board)
        finally:
            stopped(bench_)


def sh(bench: Bench, script: str) -> str:
    """One shell line in the bench's checkout, refused with its output when it fails."""
    done = run(bench, "bash", "-c", f"set -euo pipefail; {script}")
    assert done.returncode == 0, f"{script}\n{done.stdout}{done.stderr}"
    return done.stdout


def authored(bench: Bench, native: str) -> QualifiedId:
    """A two-task plan, `docs` behind `route`, in `authoring`; answers its qualified id."""
    words = bench.tmp / f"words-{native}.json"
    for line in [
        *fixed_words_commands(words, bench.environment["CLAUDE_CODE_SESSION_ID"]),
        *plan_commands(native, words),
    ]:
        for node in (ROUTE, DOCS):
            line = line.replace(
                shlex.quote(f"what=Do {node}."),
                shlex.quote(f"what=Do {node}.\n\n" + LINEAR_CONSTRUCTS),
            )
        sh(bench, line)
    plan = QualifiedId(f"authoring:{native}")
    described(bench, plan, OVERVIEW)
    return plan


def described(bench: Bench, plan: QualifiedId, overview: str) -> None:
    """Regenerate ``plan``'s description in `authoring` with ``overview``."""
    sh(
        bench,
        f"{RESOLVE} plan-description --json | {STORE} project render {plan} --template-loader - "
        f"--var {shlex.quote('overview=' + overview)} --no-interactive > /dev/null",
    )


def designed(bench: Bench, native: str) -> None:
    """The plan's design document, written in `authoring` as the design writer writes it."""
    for line in design_commands(native):
        sh(bench, line)
    sh(
        bench,
        f"{RESOLVE} design-doc --json | {STORE} document render authoring:{native}-design "
        f"--template-loader - --var {shlex.quote('what=W.\n\n' + LINEAR_CONSTRUCTS)} "
        "--no-interactive > /dev/null",
    )


def item(bench: Bench, kind: str, qualified: QualifiedId) -> dict[str, Any]:
    """The one record ``qualified`` as the store's `show` answers it."""
    items = store_json(bench, kind, "show", qualified)["items"]
    assert isinstance(items, list) and len(items) == 1, items
    found = items[0]["item"]
    assert isinstance(found, dict), items
    return found


def copy_of(bench: Bench, kind: str, qualified: QualifiedId, destination: str) -> QualifiedId:
    """The copy of ``qualified`` on ``destination``, as its `onetaskgraph.copies` names it."""
    copies = item(bench, kind, qualified)["metadata"]["onetaskgraph.copies"]
    return QualifiedId(str(copies[destination]))


class Records(NamedTuple):
    """One plan's records in one source."""

    project: QualifiedId
    route: QualifiedId
    docs: QualifiedId
    design: QualifiedId

    def named(self) -> dict[str, QualifiedId]:
        """Each record's id by the role it plays in the plan."""
        return self._asdict()


def records(bench: Bench, plan: QualifiedId) -> Records:
    """The project, its two tasks by node id, and its design document, in ``plan``'s source."""
    source = plan.split(":", 1)[0]
    listed = store_json(bench, "task", "list", "--source", source, "--project", plan, "--all")[
        "items"
    ]
    assert isinstance(listed, list), listed
    tasks = {
        str(one["item"]["metadata"]["onepipeline.id"]): QualifiedId(str(one["id"]))
        for one in listed
    }
    documents = store_json(
        bench,
        *("document", "list", "--source", source, "--project", plan),
        *("--metadata", "onetaskgraph.template/template=onepipeline:design-doc"),
    )["items"]
    assert isinstance(documents, list) and len(documents) == 1, documents
    return Records(plan, tasks[ROUTE], tasks[DOCS], QualifiedId(str(documents[0]["id"])))


def copied(bench: Bench, plan: QualifiedId, destination: str) -> Records:
    """`just copy-plan`, then the copy's records on ``destination``."""
    done = just(bench, "copy-plan", plan, destination)
    assert done.returncode == 0, done.stdout + done.stderr
    return records(bench, copy_of(bench, "project", plan, destination))


def attestations(bench: Bench, held: Records) -> dict[str, object]:
    """Every attestation each of ``held``'s records carries, by the record's role: the design
    document's approval as the store's own check answers it, wherever the destination keeps
    it, and every other record's from its metadata."""
    kinds = {"project": "project", "route": "task", "docs": "task"}
    found: dict[str, object] = {
        role: item(bench, kinds[role], qualified)["metadata"].get("onetaskgraph.attestations")
        for role, qualified in held.named().items()
        if role != "design"
    }
    approved = design_approval.approval_of(bench, held.design)
    found["design"] = None if approved is None else {APPROVAL: approved}
    return found


def visible_lines(comment: str) -> list[str]:
    """The lines of ``comment`` a reader sees with every collapsed block closed: each non-blank
    line outside a collapsed block — GitHub's `<details>`, Linear's `+++` — and outside an
    HTML comment."""
    hidden = re.sub(
        r"<details>.*?</details>|^\+\+\+.*?^\+\+\+$|<!--.*?-->",
        "",
        comment,
        flags=re.DOTALL | re.MULTILINE,
    )
    return [line.strip() for line in hidden.splitlines() if line.strip()]


def linear_approval_line(comment: str, document_url: str) -> str:
    """The approval's one visible line in ``comment``, which the store keeps on the Linear
    document's project beneath a line linking the document at ``document_url``."""
    linked, approval = visible_lines(comment)
    assert f"({document_url})" in linked, (linked, document_url)
    return approval


def approver(record: dict[str, Any]) -> str:
    """The name an approval comment's visible line gives: the person the approval was given on
    behalf of where a manager relayed it, else the person who gave it, without the label's
    `user:` prefix."""
    said = json.loads(str(record["note"]))
    return str(said["on_behalf_of"] or said["actor"]).rsplit(":", 1)[-1]


def judged_since(bench: Bench, before: int) -> list[str]:
    """The prompt of every judge-only reviewer turn the doubled model took after ``before``."""
    return [str(turn.get("prompt")) for turn in judge_only_turns(bench)[before:]]


class Launch(NamedTuple):
    """One `just orchestrate`: what it answered, and the run it started, if it started one."""

    result: subprocess.CompletedProcess[str]
    run: str | None

    def refusals(self, held: Records) -> dict[str, list[str]]:
        """The roles of ``held`` the launch gate refused, by the attestation kind it named."""
        said = self.result.stdout + self.result.stderr
        return {
            kind: sorted(
                role
                for role, qualified in held.named().items()
                if f"{qualified}: {kind} is" in said
            )
            for kind in (REVIEW, APPROVAL)
        }


def launched(bench: Bench, plan: QualifiedId) -> Launch:
    """`just orchestrate` over ``plan``, attached until the run settles or the gate refuses."""
    before = set(runs_of(bench))
    result = just(bench, "orchestrate", plan, "--dag-graph", "off", seconds=1500)
    started = [
        one
        for one in runs_of(bench)
        if one not in before
        and not one.startswith(".")
        and one != "human-items"
        and not one.endswith("-follow-ups")
    ]
    return Launch(result, started[0] if len(started) == 1 else None)


def node_states(bench: Bench, run_id: str) -> dict[str, str]:
    """Each node's status in ``run_id``."""
    nodes = status(bench, run_id)["nodes"]
    assert isinstance(nodes, list), nodes
    return {str(node["id"]): str(node["status"]) for node in nodes}


def human_items(bench: Bench) -> list[str]:
    """Every human item the bench's runs raised, by title."""
    listed = store_json(bench, "task", "list", "--source", "humans", "--all")["items"]
    assert isinstance(listed, list), listed
    return [str(one["item"]["title"]) for one in listed]


def task_edited(bench: Bench, task: QualifiedId) -> None:
    """Regenerate ``task`` in `authoring` with a changed `what`, as a manager changes a task."""
    sh(
        bench,
        f"{RESOLVE} plan-task --json | {STORE} task render {task} --template-loader - "
        f"--var {shlex.quote('what=' + TASK_EDIT)} --no-interactive > /dev/null",
    )


def design_edited(bench: Bench, design: QualifiedId) -> None:
    """Regenerate the design document in `authoring` with a changed summary."""
    sh(
        bench,
        f"{RESOLVE} design-doc --json | {STORE} document render {design} --template-loader - "
        f"--var {shlex.quote('what=' + DESIGN_EDIT)} --no-interactive > /dev/null",
    )


def stopped(bench: Bench) -> None:
    """Stop every run the bench started, a success hook's detached follow-up run among them."""
    for one in runs_of(bench):
        if not one.startswith("."):
            just(bench, "stop", one, seconds=120)


def _recipe(bench: Bench, *arguments: str) -> None:
    """One recipe that must succeed."""
    done = just(bench, *arguments)
    assert done.returncode == 0, f"just {' '.join(arguments)}\n{done.stdout}{done.stderr}"


def approved_on_question(
    bench: Bench,
    plan: QualifiedId,
    native: str,
    destination: str,
    template: design_approval.Template,
) -> None:
    """Answer Approve on ``template``'s design question for ``plan``'s copy, and see the run
    released: the person answers on the planning template, a manager relays the user's chat
    approval on the finishing one. ``native`` names the approval run's projects, so a plan
    approved more than once gives each approval its own."""
    waiting = design_approval.launched(bench, plan, native, template, destination)
    approve = {
        "planning": design_approval.approved_by_person,
        "finishing": design_approval.approved_by_manager,
    }[template]
    answered = approve(bench, str(waiting.item["id"]))
    assert answered.returncode == 0, answered.stdout + answered.stderr
    states = design_approval.nodes(bench, waiting.run_id)
    assert states[design_approval.APPROVE] == "done", (states, answered.stderr)


class Kept(NamedTuple):
    """What the unedited road left, step by step."""

    #: The authoring records and their copies on the tracker.
    source: Records
    copy: Records
    #: The judge-only reviewer turns the first review took, and every one taken after it.
    reviewed: list[str]
    judged_after_review: list[str]
    #: The engine's own review of the copy, `just review-plan-records`, as it answered.
    engine_read: subprocess.CompletedProcess[str]
    #: The attestations in `authoring` and on the copy once copied, then the copy's after the
    #: approval, after the unchanged re-copy, and after the launch.
    source_attested: dict[str, object]
    copy_attested: dict[str, object]
    approved: dict[str, object]
    recopied: dict[str, object]
    finished: dict[str, object]
    unapproved: Launch
    launch: Launch
    nodes: dict[str, str]
    #: The human items the launch from the copy raised, beside the approval's own question.
    human_items: list[str]


def kept(bench: Bench, native: str, destination: str) -> Kept:
    """Review, copy, approve on the copy, copy again unchanged, and launch from the copy."""
    plan = authored(bench, native)
    _recipe(bench, "review-plan", plan, destination)
    designed(bench, native)
    _recipe(bench, "review-plan", plan, destination)
    reviewed = judged_since(bench, 0)
    copy = copied(bench, plan, destination)
    source = records(bench, plan)
    source_attested, copy_attested = attestations(bench, source), attestations(bench, copy)
    engine_read = just(bench, "review-plan-records", copy.project, destination)
    unapproved = launched(bench, copy.project)
    approved_on_question(bench, plan, native, destination, "planning")
    approved = attestations(bench, copy)
    assert copied(bench, plan, destination) == copy
    recopied = attestations(bench, copy)
    asked = human_items(bench)
    launch = launched(bench, copy.project)
    return Kept(
        source,
        copy,
        reviewed,
        judged_since(bench, len(reviewed)),
        engine_read,
        source_attested,
        copy_attested,
        approved,
        recopied,
        attestations(bench, copy),
        unapproved,
        launch,
        node_states(bench, launch.run) if launch.run else {},
        [one for one in human_items(bench) if one not in asked],
    )


class Edited(NamedTuple):
    """What the road left when the plan was edited after its approval."""

    copy: Records
    #: The launch after `route` and the description changed, and what the next review judged.
    text_edited: Launch
    rereviewed: list[str]
    #: The launch after the design document changed, and the one after its renewed approval.
    design_edited: Launch
    launch: Launch
    nodes: dict[str, str]
    #: Every judge-only reviewer turn taken after the re-review.
    judged_after_rereview: list[str]


def edited(bench: Bench, native: str, destination: str) -> Edited:
    """Review, copy and approve; then edit a task and the description, and then the design."""
    plan = authored(bench, native)
    _recipe(bench, "review-plan", plan, destination)
    designed(bench, native)
    _recipe(bench, "review-plan", plan, destination)
    copy = copied(bench, plan, destination)
    approved_on_question(bench, plan, native, destination, "planning")
    source = records(bench, plan)

    task_edited(bench, source.route)
    described(bench, plan, PROJECT_EDIT)
    assert copied(bench, plan, destination) == copy
    text_edited = launched(bench, copy.project)
    before = len(judge_only_turns(bench))
    _recipe(bench, "review-plan", plan, destination)
    rereviewed = judged_since(bench, before)
    after = len(judge_only_turns(bench))

    design_edited(bench, source.design)
    assert copied(bench, plan, destination) == copy
    design_refused = launched(bench, copy.project)
    _recipe(bench, "review-plan", plan, destination)
    assert copied(bench, plan, destination) == copy
    approved_on_question(bench, plan, native, destination, "finishing")
    launch = launched(bench, copy.project)
    return Edited(
        copy,
        text_edited,
        rereviewed,
        design_refused,
        launch,
        node_states(bench, launch.run) if launch.run else {},
        judged_since(bench, after),
    )
