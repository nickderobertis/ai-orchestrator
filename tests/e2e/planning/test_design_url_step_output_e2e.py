"""The planning road's `copy` step publishes what the design question needs, and answering the
question **Approve** records the approval the launch gate reads, only on the content it showed.

The `copy` step of `templates/planning/` runs `just copy-plan <plan> <destination>`. Told
`ONEPIPELINE_STEP_OUTPUTS` by the engine, the recipe writes three values there: `design_url`,
the location the plan store's copy recorded for the board copy of the design document;
`design_document`, that copy's qualified id as the store's `onetaskgraph.copies` records it;
and `design_approval_key`, the key `onetaskgraph document approval snapshot` answers for that
copy under the design-doc template's digest. Each journey runs twice: onto the loopback GitHub
Projects board `tests/github_board.py` serves as the `plans` source, so the location is an issue
URL and the copy's id a board item's, as on this host's real board; and onto the loopback Linear
wire `tests/linear_board.py` serves as the example user layer's Linear plans source. On both the
store keeps the approval as the copy's one approval comment, which these journeys count on the
double and read back only through the store's own `document attestation check`.

1. The recipe, run as the step runs it, publishes exactly those three; a plan holding no design
   document, two, or one whose copy the store recorded no link to, publishes nothing.
2. The real `finishing` template's approval node, launched through the adopted engine behind
   the `copy` step, raises the question with the URL in its body and the copy's id and key as
   its approval reference, bound to the `design-approval` adapter.
3. The design document changed and re-copied before the answer: **Approve** records nothing,
   and the engine raises a replacement for the current content. The design-doc template
   changed before the next answer: the same. Through both the launch gate refuses the copy.
4. A manager relaying the user's approval through `just human-items answer` records it on the
   copy — actor and on-whose-behalf both — as one comment, the gate accepts the copy, and the
   step is attested.
5. Reopening that answered question with `just human-items reopen`, its step already attested,
   runs the adapter's undo: the comment is deleted, the gate refuses again, and a fresh
   **Approve** — the person's own — records it again as one comment and settles the step.

Only the paid model is doubled, as on every planning bench; nothing here dispatches an agent.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import copied_clearance as road
import design_approval as approval
import onetaskgraph_user_layer
import plan_words
import pytest
from drafting import design_commands
from github_board import BOARD, _serving_board
from planning_bench import Bench, bench, just, run, store_json

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("design-url")]

PLANS = "plans"
LINEAR = road.LINEAR
STORE = "node_modules/.bin/onetaskgraph"
RESOLVE = "scripts/onepipeline.sh template resolve"
DESIGN_TEMPLATE = "onepipeline:design-doc"
TITLE = "Health route approval"
OUTPUTS = ("design_url", "design_document", "design_approval_key")


def _sh(bench_: Bench, script: str) -> str:
    return approval.sh(bench_, script)


def _items(answer: dict[str, object]) -> list[dict[str, Any]]:
    """The records a plan-store list answered, refused by name when it answered no list."""
    items = answer.get("items")
    assert isinstance(items, list), answer
    return items


def _plan(bench_: Bench, native: str) -> str:
    """A one-task authoring plan `authoring:<native>`, rendered from the engine's templates."""
    plan = f"authoring:{native}"
    _sh(
        bench_,
        f"{RESOLVE} plan-description --json | {STORE} project create authoring --id {native} "
        f"--title {shlex.quote(TITLE)} --template-loader - {plan_words.description_flags()} "
        "--var 'overview=Add a health route.' "
        "--metadata onepipeline.schema_version=3 --no-interactive > /dev/null; "
        f"{RESOLVE} plan-task --json | {STORE} task create authoring --project {plan} "
        f"--title 'feat: add the health route' --template-loader - {plan_words.task_flags()} "
        "--var 'what=Do route.' "
        "--var 'why=Operators need it.' "
        "--var 'acceptance_criteria=[\"A request-level test drives the route.\"]' "
        "--metadata 'onepipeline.id=\"route\"' --metadata 'onepipeline.persona=\"engineer\"' "
        "--metadata 'orchestrator.unit=\"API\"' --no-interactive > /dev/null",
    )
    return plan


def _design(bench_: Bench, plan: str) -> dict[str, Any]:
    """``plan``'s one design document in `authoring`, as the store lists it."""
    documents = store_json(bench_, "document", "list", "--source", "authoring", "--project", plan)
    (design,) = [
        one
        for one in _items(documents)
        if (one["item"]["metadata"].get("onetaskgraph.template") or {}).get("template")
        == DESIGN_TEMPLATE
    ]
    return design


def _bar(bench_: Bench) -> str:
    """The design-doc template's digest as the engine resolves it now."""
    return _sh(bench_, f"{RESOLVE} design-doc --json | jq -er .digest").strip()


def _snapshot(bench_: Bench, document: str) -> approval.ApprovalKey:
    """The key the plan store answers for ``document`` as it stands, under the current bar."""
    answered = store_json(
        bench_,
        *("document", "approval", "snapshot", document),
        *("--kind", approval.KIND, "--bar", _bar(bench_)),
    )
    assert answered["board_copy"] == document, answered
    return approval.ApprovalKey(str(answered["key"]))


def _as_step(
    bench_: Bench, plan: str, outputs: Path, destination: str
) -> subprocess.CompletedProcess[str]:
    """`just copy-plan` as the engine runs the `copy` step: told where to publish."""
    told = bench_._replace(
        environment={**bench_.environment, "ONEPIPELINE_STEP_OUTPUTS": str(outputs)}
    )
    return just(told, "copy-plan", plan, destination)


def _published(outputs: Path) -> approval.CopyOutputs | None:
    return json.loads(outputs.read_text(encoding="utf-8")) if outputs.is_file() else None


def _notes(bench_: Bench, plan: str, native: str) -> None:
    """A document of ``plan`` rendered from no template: never the plan's design document."""
    _sh(
        bench_,
        "printf 'Working notes.\\n' > .notes.md; "
        f"{STORE} document create authoring --project {plan} --id {native}-notes "
        "--title Notes --body-file .notes.md --no-interactive > /dev/null; rm -f .notes.md",
    )


def _second_design(bench_: Bench, plan: str, native: str) -> None:
    """A second document of ``plan`` rendered from the design-doc template."""
    _sh(
        bench_,
        f"{RESOLVE} design-doc --json | {STORE} document create authoring --project {plan} "
        f"--id {native}-design-again --title 'Design again' --template-loader - "
        f"--var what=W --var why=Y {plan_words.goals_flags()} --var architecture=A "
        "--var 'units=[]' "
        "--var 'acceptance_criteria=[\"Operators can poll the route.\"]' "
        '--var \'graph={"nodes":[],"edges":[]}\' --no-interactive > /dev/null',
    )


def _unlinkable(bench_: Bench, native: str) -> None:
    """Hold the design document's metadata on one front-matter line, which the local Markdown
    source can hold no copy link on: the copy lands, and records no copy of it to find."""
    record = bench_.checkout / ".plans" / "documents" / f"{native}-design.md"
    shown = store_json(bench_, "document", "show", f"authoring:{native}-design")
    metadata = _items(shown)[0]["item"]["metadata"]
    head, _, body = record.read_text(encoding="utf-8").partition("\n---\n")
    kept = [line for line in head.splitlines() if not line.startswith(("metadata:", "  "))]
    one_line = f"metadata: {json.dumps(metadata, sort_keys=True)}"
    record.write_text("\n".join([*kept, one_line]) + "\n---\n" + body, encoding="utf-8")


def _gate(bench_: Bench, plan: str) -> list[str]:
    """The launch gate's design-approval refusals for ``plan``, as a launch runs the check."""
    checked = run(
        bench_,
        *("scripts/onepipeline.sh", "plan", "check", plan, "--json"),
        *("--check", "scripts/plan-attestation-check.sh"),
        seconds=300,
    )
    answer = json.loads(checked.stdout)
    assert answer["unrunnable"] == [], checked.stdout + checked.stderr
    return [str(one["reason"]) for one in answer["refusals"] if approval.KIND in one["reason"]]


def _design_edited(bench_: Bench, native: str) -> None:
    """Regenerate the design document in `authoring` with a changed summary."""
    _sh(
        bench_,
        f"{RESOLVE} design-doc --json | {STORE} document render authoring:{native}-design "
        "--template-loader - --var 'what=W, polled by operators.' --no-interactive > /dev/null",
    )


def _template_edited(bench_: Bench) -> None:
    """Change the checkout's design-doc template, which moves the bar an approval is under."""
    template = bench_.checkout / "templates" / "design-doc.md.j2"
    with template.open("a", encoding="utf-8") as appended:
        appended.write("{# A template edit after the copy: the approval bar moves. #}\n")


class Answer(NamedTuple):
    """One answer to the approval question, and what it left."""

    answered: subprocess.CompletedProcess[str]
    #: The item answered, as it stood before the answer.
    item: approval.Question
    #: The design-approval attestation on the copy after it.
    recorded: approval.Attestation | None
    #: The launch gate's design-approval refusals for the copy after it.
    gate: list[str]
    nodes: dict[str, str]
    #: Every item the run had raised by then.
    raised: list[approval.Question]
    #: The body of every comment the tracker keeps for the copy after it.
    comments: list[str]


class Journey(NamedTuple):
    destination: str
    native: str
    design: str
    url: str
    published: subprocess.CompletedProcess[str]
    outputs: approval.CopyOutputs | None
    snapshot: approval.ApprovalKey
    refused: dict[str, subprocess.CompletedProcess[str]]
    refused_outputs: dict[str, approval.CopyOutputs | None]
    waiting: approval.Waiting
    gate_unapproved: list[str]
    stale_document: Answer
    stale_bar: Answer
    relayed: Answer
    reopened: subprocess.CompletedProcess[str]
    after_reopen: Answer
    reapproved: Answer


#: The body of every comment the tracker keeps for one copy, by its qualified id: on its issue
#: on GitHub, on its project on Linear.
Comments = Callable[[str], list[str]]


def _answer(
    bench_: Bench,
    waiting: approval.Waiting,
    copy: str,
    document: str,
    comments: Comments,
    *,
    by_manager: bool,
) -> Answer:
    item = approval.standing(bench_, waiting.run_id)
    answer = approval.approved_by_manager if by_manager else approval.approved_by_person
    answered = answer(bench_, str(item["id"]))
    return _left(bench_, answered, item, waiting, copy, document, comments)


def _left(
    bench_: Bench,
    answered: subprocess.CompletedProcess[str],
    item: approval.Question,
    waiting: approval.Waiting,
    copy: str,
    document: str,
    comments: Comments,
) -> Answer:
    return Answer(
        answered,
        item,
        approval.approval_of(bench_, document),
        _gate(bench_, copy),
        approval.nodes(bench_, waiting.run_id),
        approval.items(bench_, waiting.run_id),
        comments(document),
    )


def _state(
    bench_: Bench,
    waiting: approval.Waiting,
    copy: str,
    document: str,
    comments: Comments,
    item_id: str,
) -> Answer:
    """What stands with no answer given: the item ``item_id``, the record, the gate and the run."""
    raised = approval.items(bench_, waiting.run_id)
    found = [one for one in raised if one["id"] == item_id]
    assert len(found) == 1, (item_id, [(one["id"], one["state"]) for one in raised])
    (latest,) = found
    none = subprocess.CompletedProcess[str]([], 0, "", "")
    return _left(bench_, none, latest, waiting, copy, document, comments)


def _journey(bench_: Bench, tmp: Path, destination: str, comments: Comments) -> Journey:
    native = f"design-url-{destination}-{os.getpid()}"
    plan = _plan(bench_, native)
    for line in design_commands(native):
        _sh(bench_, line)
    _notes(bench_, plan, native)

    outputs = tmp / f"{destination}-copy-outputs.json"
    published = _as_step(bench_, plan, outputs, destination)
    design = _design(bench_, plan)["item"]["metadata"]
    location = design["onetaskgraph.copy_locations"][destination]["location"]
    url = str(location.get("url") or location["path"])
    document = str(design["onetaskgraph.copies"][destination])
    shown = _items(store_json(bench_, "project", "show", plan))[0]["item"]["metadata"]
    copy = str(shown["onetaskgraph.copies"][destination])
    snapshot = _snapshot(bench_, document)

    refused: dict[str, subprocess.CompletedProcess[str]] = {}
    refused_outputs: dict[str, approval.CopyOutputs | None] = {}
    bare = _plan(bench_, f"{native}-bare")
    _notes(bench_, bare, f"{native}-bare")
    several = _plan(bench_, f"{native}-several")
    for line in design_commands(f"{native}-several"):
        _sh(bench_, line)
    _second_design(bench_, several, f"{native}-several")
    unlinked = _plan(bench_, f"{native}-unlinked")
    for line in design_commands(f"{native}-unlinked"):
        _sh(bench_, line)
    _unlinkable(bench_, f"{native}-unlinked")
    for name, refused_plan in (("none", bare), ("several", several), ("uncopied", unlinked)):
        written = tmp / f"{destination}-{name}-outputs.json"
        refused[name] = _as_step(bench_, refused_plan, written, destination)
        refused_outputs[name] = _published(written)

    waiting = approval.launched(bench_, plan, native, "finishing", destination)
    gate_unapproved = _gate(bench_, copy)

    _design_edited(bench_, native)
    recopied = just(bench_, "copy-plan", plan, destination)
    assert recopied.returncode == 0, recopied.stdout + recopied.stderr
    stale_document = _answer(bench_, waiting, copy, document, comments, by_manager=False)
    _template_edited(bench_)
    stale_bar = _answer(bench_, waiting, copy, document, comments, by_manager=False)
    relayed = _answer(bench_, waiting, copy, document, comments, by_manager=True)

    reopened = approval.reopened(bench_, str(relayed.item["id"]))
    after_reopen = _state(bench_, waiting, copy, document, comments, str(relayed.item["id"]))
    reapproved = _answer(bench_, waiting, copy, document, comments, by_manager=False)
    just(bench_, "stop", waiting.run_id, seconds=120)
    return Journey(
        destination,
        native,
        document,
        url,
        published,
        _published(outputs),
        snapshot,
        refused,
        refused_outputs,
        waiting,
        gate_unapproved,
        stale_document,
        stale_bar,
        relayed,
        reopened,
        after_reopen,
        reapproved,
    )


def _on_github(native: str) -> list[str]:
    return BOARD.comments_on(native.split(":", 1)[1])


@pytest.fixture(scope="module", params=[PLANS, LINEAR])
def journey(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    oneharness_bin: str,
) -> Iterator[Journey]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    destination = str(request.param)
    tmp = tmp_path_factory.mktemp(f"design-url-{destination}")
    if destination == LINEAR:
        with road.linear_hosted(tmp, oneharness_bin, "e2e-design-url-linear") as hosted:
            board = hosted.board
            yield _journey(
                hosted.bench,
                tmp,
                destination,
                lambda copy: board.document_project_comments(copy.split(":", 1)[1]),
            )
        return
    home = onetaskgraph_user_layer.installed(tmp / "config-home", {"sources": {}})
    # llmlint: ignore[e2e_not_mocked] Only GitHub's Projects API is substituted, by a board that stores what the plan store writes.  # noqa: E501 - a directive is one line
    with _serving_board() as remote:
        bench_ = bench(
            tmp,
            oneharness_bin,
            f"e2e-design-url-{destination}",
            **remote,
            XDG_CONFIG_HOME=str(home),
            ONETASKGRAPH_SOURCES__PLANS__CONFIG__PACING__MIN_MUTATION_INTERVAL_MS="0",
        )
        yield _journey(bench_, tmp, destination, _on_github)


def test_the_copy_step_publishes_the_copys_url_id_and_approval_key(journey: Journey) -> None:
    """The URL is the location the copy recorded, unchanged; the document is the copy's own
    qualified id — never the authoring id or the URL; the key is the store's snapshot of it."""
    published = journey.published
    assert published.returncode == 0, published.stdout + published.stderr
    assert journey.outputs is not None and sorted(journey.outputs) == sorted(OUTPUTS)
    assert journey.outputs["design_url"] == journey.url
    assert journey.url.startswith("https://"), journey.url
    document = journey.outputs["design_document"]
    assert document == journey.design, document
    assert document.startswith(f"{journey.destination}:"), document
    assert document not in (f"authoring:{journey.native}-design", journey.url), document
    assert journey.outputs["design_approval_key"] == journey.snapshot


@pytest.mark.parametrize(
    ("case", "said"),
    [
        ("none", "holds no design document rendered from onepipeline:design-doc"),
        ("several", "holds 2 design documents rendered from onepipeline:design-doc"),
        ("uncopied", "holds no onetaskgraph.copies entry for"),
    ],
)
def test_a_plan_without_one_copied_design_document_publishes_nothing(
    journey: Journey, case: str, said: str
) -> None:
    refused = journey.refused[case]
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert said in refused.stderr, refused.stderr
    assert journey.refused_outputs[case] is None, journey.refused_outputs[case]


def test_the_engine_raises_the_question_bound_to_the_copy_and_its_key(journey: Journey) -> None:
    """The visible question is unchanged — its title, its link and its one Approve choice —
    and the reference it approves is the copy's id and key, under the `design-approval` adapter."""
    question = journey.waiting.item
    assert question["kind"] == "question", question
    assert question["title"] == f'Approve the design "{journey.native}" or suggest changes'
    assert f"[Read the design document]({journey.url})" in question["body"], question
    assert "${steps." not in json.dumps(question), question
    assert [choice["id"] for choice in question["choices"]] == ["approve"], question
    assert [choice["title"] for choice in question["choices"]] == ["Approve"], question
    assert question["approval"] == {"board_copy": journey.design, "key": journey.snapshot}
    assert question["approval_action"] == {"adapter": "design-approval", "choice": "approve"}
    assert any("design-approval is absent" in one for one in journey.gate_unapproved), (
        journey.gate_unapproved
    )


@pytest.mark.parametrize("case", ["stale_document", "stale_bar"])
def test_an_approval_of_content_that_moved_records_nothing_and_asks_again(
    journey: Journey, case: str
) -> None:
    """The document re-copied, then the template's bar moved: each Approve is refused naming the
    re-read, nothing is recorded, the step still waits, and one replacement asks again."""
    stale: Answer = getattr(journey, case)
    assert stale.answered.returncode != 0, stale.answered.stdout + stale.answered.stderr
    assert approval.REREAD in stale.answered.stdout + stale.answered.stderr
    assert stale.recorded is None, stale.recorded
    assert stale.comments == [], stale.comments
    assert stale.nodes[approval.APPROVE] == "waiting", stale.nodes
    assert any("design-approval is" in one for one in stale.gate), stale.gate
    obsolete = [one for one in stale.raised if one["id"] == stale.item["id"]]
    assert [one["state"] for one in obsolete] == ["dismissed"], obsolete
    (replacement,) = [one for one in stale.raised if one["state"] == "open"]
    assert replacement["approval"]["board_copy"] == journey.design, replacement
    assert replacement["approval"]["key"] != stale.item["approval"]["key"], replacement


def _one_approval_comment(journey: Journey, answer: Answer) -> str:
    """The copy's one comment after ``answer``: the approval, its one visible line naming the
    approver."""
    (comment,) = answer.comments
    if journey.destination == LINEAR:
        line = road.linear_approval_line(comment, journey.url)
    else:
        (line,) = road.visible_lines(comment)
    record = answer.recorded
    assert isinstance(record, dict), record
    approver = road.approver(dict(record))
    assert "Design" in line and approver in line, (line, approver, comment)
    return comment


def test_a_manager_relayed_approval_records_both_parties_and_clears_the_gate(
    journey: Journey,
) -> None:
    """The relayed Approve records the approval as the copy's one comment, the gate accepts the
    copy, and the engine attests the step with no further action."""
    relayed = journey.relayed
    assert relayed.answered.returncode == 0, relayed.answered.stdout + relayed.answered.stderr
    record = relayed.recorded
    assert isinstance(record, dict), record
    said = json.loads(record["note"])
    assert said["actor"].startswith("session:"), said
    assert said["on_behalf_of"] and said["on_behalf_of"].startswith("user:"), said
    _one_approval_comment(journey, relayed)
    assert relayed.gate == [], relayed.gate
    assert relayed.nodes[approval.APPROVE] == "done", relayed.nodes


def test_a_reopened_approval_is_undone_and_blocks_until_approved_again(journey: Journey) -> None:
    """Reopening the answered item after its step was attested deletes the approval comment and
    the gate refuses; the person's next Approve records it again, still as one comment."""
    reopened = journey.reopened
    assert reopened.returncode == 0, reopened.stdout + reopened.stderr
    assert journey.after_reopen.item["state"] == "open", journey.after_reopen.item
    assert journey.after_reopen.recorded is None, journey.after_reopen.recorded
    assert journey.after_reopen.comments == [], journey.after_reopen.comments
    assert any("design-approval is" in one for one in journey.after_reopen.gate), (
        journey.after_reopen.gate
    )
    again = journey.reapproved
    assert again.answered.returncode == 0, again.answered.stdout + again.answered.stderr
    record = again.recorded
    assert isinstance(record, dict), record
    said = json.loads(record["note"])
    assert said["actor"].startswith("user:") and said["on_behalf_of"] is None, said
    _one_approval_comment(journey, again)
    assert again.gate == [], again.gate
    assert again.nodes[approval.APPROVE] == "done", again.nodes
