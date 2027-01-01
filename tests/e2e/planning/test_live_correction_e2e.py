"""Every live correction carrying task prose is judged as authoring is; a note is not.

A reviewed, approved plan is launched through the orchestrate recipe on one bench
(`planning_bench`). Its first node's every worker turn is lost at the doubled provider, so it
fails and its dependents are skipped, and the run ends with nothing driving it — the state a
manager corrects. Then, through `just channel-reply` exactly as a manager sends them:

* an `amend` of one node's criteria,
* a `requeue` of a parked node carrying a new task,
* a `retry` of the failed node with a replacement task, and
* an `add` of a new node,

each sent first with a task the doubled judge refuses — the reply exits 2 and the run's
journal commits nothing — and then with one it passes, which the engine applies. The engine's
`plan_edit_hook`, `scripts/review-plan-item.sh`, is what judges each: the doubled judge
provider records receiving that op's own task text through the planner graph's judge-only
run. A `note` sent after them reaches no judge.

An amendment's framing nobody authored — the engine's `### Amendment` heading and precedence
sentence in a live amend, and the hook's own amendment section for a stored task it reviews —
reaches every judge enclosed as applied-record context, outside the current-version rule,
with the authored clauses after it (ai-orchestrator#3145).

Human items, plans and follow-up drafts stay in the bench's own local sources.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import design_approval
import engine_writeback_keys
import plan_words
import pytest
from drafting import design_commands, fixed_words_commands, plan_commands
from fake_backend import JUDGE_REFUSAL, JUDGE_REFUSES_ENV
from judging_codex import JudgeInput
from planning_bench import (
    Bench,
    assert_reviewed_on_codex,
    bench,
    judge_inputs,
    judge_only_turns,
    just,
    run,
    runs_of,
    store_json,
)

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("live-correction")]

#: The text the doubled judge refuses wherever a judged task carries it, and the rule it
#: refuses it under: a criterion naming a procedure.
REFUSED_TEXT = "Run the exact command `just gate` before reporting."
REFUSED_RULE = "plan_criteria_state_properties"
#: A criterion that does not prove its goal, which the doubled reviewer refuses only when it
#: reads it under the planner persona's plan-review bar and the review's task framing.
DEFECT = "DEFECT-CRITERION: the docs mention that a health route exists."
BAR = "You are a principal engineer reviewing a plan before anyone builds from it."
FRAMING = (
    "reviewed under the plan-review bar before or during its delivery",
    "Its acceptance criteria state what its nodes will deliver",
    "Its delivery state",
)
#: The node whose every turn is lost, and the two behind it.
FLAKY, ROUTE, DOCS = "flaky", "route", "docs"
#: What `just channel-reply` exits with for every refusal.
REFUSED = 2

STORE = "node_modules/.bin/onetaskgraph"
RESOLVE = "scripts/onepipeline.sh template resolve"

#: The lines the hook encloses an amendment's applied-record framing between, which hold it
#: outside the plan checklist's current-version rule, and what it tells every judge of them.
#: The directive marker is spelled in two halves, so this file never holds one itself.
CURRENT_VERSION_RULE = "plan_describes_only_its_current_version"
DIRECTIVE = "llmlint" + ":"
APPLIED_OPEN = f"<!-- {DIRECTIVE} ignore-block[{CURRENT_VERSION_RULE}] Applied-record context"
APPLIED_CLOSE = f"<!-- {DIRECTIVE} ignore-end[{CURRENT_VERSION_RULE}] -->"
APPLIED_FRAMING = "is applied-record context, written by the engine or this review"
#: The engine's sentences an amend's composed task opens its amendment with, and the hook's
#: own heading for a stored task's amendment.
ENGINE_HEADING = "### Amendment"
ENGINE_PRECEDENCE = "the clause here wins and the contradicted one no longer binds."
HOOK_HEADING = "## Amendment: criteria the run added to this task by a live edit"


class Op(NamedTuple):
    """One correction, refused and then passed: what was sent and what came back."""

    name: str
    passing_text: str
    committed_before: int
    refused: subprocess.CompletedProcess[str]
    committed_after_refusal: int
    passed: subprocess.CompletedProcess[str]
    committed_after_pass: int
    judged_after_refusal: list[str]
    judged_after_pass: list[str]
    reviewer_after_pass: list[str]
    #: Every input the Codex double was handed while the passing reply was judged.
    codex_after_pass: list[JudgeInput]


class Sequence(NamedTuple):
    """The launch, every correction, and the note."""

    bench: Bench
    run: str
    undesigned: subprocess.CompletedProcess[str]
    retemplated: subprocess.CompletedProcess[str]
    launched: subprocess.CompletedProcess[str]
    ops: dict[str, Op]
    #: An amend carrying a plan-quality defect, refused by the reviewer, then the same amend
    #: without it, applied; the commits around each, and the reviewer turns each reached.
    defect: Op
    note: subprocess.CompletedProcess[str]
    note_text: str
    judged_after_note: list[str]
    reviewed_after_note: list[str]
    #: An amend sent while the judge cannot answer, the commits after it, then the same sent
    #: again once it answers.
    unjudged: subprocess.CompletedProcess[str]
    committed_before_unjudged: int
    committed_after_unjudged: int
    rejudged: subprocess.CompletedProcess[str]
    committed_after_rejudged: int
    #: `just review-plan` over a second plan whose stored `docs` task holds an amendment, and
    #: the checklist batches and reviewer prompts it reached.
    stored_review: subprocess.CompletedProcess[str]
    stored_checklist: list[str]
    stored_reviewer: list[str]


def _task(what: str, criterion: str = "A request-level test drives the route.") -> str:
    return (
        f"## What\n\n{what}\n\n## Why\n\nOperators need it.\n\n"
        f"## Acceptance criteria\n\n- {criterion}\n"
    )


def _sh(bench: Bench, script: str) -> None:
    done = run(bench, "bash", "-c", f"set -euo pipefail; {script}")
    assert done.returncode == 0, f"{script}\n{done.stdout}{done.stderr}"


def _plan(bench: Bench, native: str) -> str:
    """A three-task plan, `flaky` <- `route` <- `docs`; its design document comes later."""
    plan = f"authoring:{native}"
    words = bench.tmp / f"words-{native}.json"
    claimed = fixed_words_commands(words, bench.environment["CLAUDE_CODE_SESSION_ID"])
    for line in [*claimed, *plan_commands(native, words)[:-1]]:
        _sh(bench, line)
    _sh(
        bench,
        f"{RESOLVE} plan-task --json | {STORE} task create authoring --project {plan} "
        f"--title 'feat: probe the route' --template-loader - {plan_words.task_flags()} "
        "--var 'what=Probe the route.' "
        "--var 'why=Operators need it.' "
        "--var 'acceptance_criteria=[\"A request-level test drives the probe.\"]' "
        f"--metadata 'onepipeline.id=\"{FLAKY}\"' --metadata 'onepipeline.persona=\"engineer\"' "
        "--metadata 'orchestrator.unit=\"API\"' --no-interactive --json "
        "| jq -r '.items[0].id' > .plan-flaky.id; "
        f'{STORE} task update "$(cat .plan-route.id)" --depends-on "$(cat .plan-flaky.id)" '
        "--no-interactive >/dev/null; rm -f .plan-route.id .plan-docs.id .plan-flaky.id",
    )
    return plan


#: The clause a second plan's stored `docs` task holds as its amendment.
STORED_CLAUSE = "STORED-AMENDMENT: a request-level test reads the route's JSON body."


def _stored_review(bench: Bench, native: str) -> subprocess.CompletedProcess[str]:
    """A second plan whose `docs` task holds an amendment, reviewed by `just review-plan`."""
    plan = _plan(bench, native)
    listed = store_json(bench, "task", "list", "--source", "authoring", "--project", plan)
    items = listed["items"]
    assert isinstance(items, list), listed
    (docs,) = [one for one in items if one["item"]["metadata"].get("onepipeline.id") == DOCS]
    amendment = shlex.quote("onepipeline.amendment=" + json.dumps(f"- {STORED_CLAUSE}"))
    _sh(
        bench,
        f"{STORE} task update {docs['id']} --metadata {amendment} --no-interactive >/dev/null",
    )
    return just(bench, "review-plan", plan)


def _committed(bench: Bench, run_id: str) -> int:
    """How many edits the run's own journal records as committed."""
    journal = bench.runs / run_id / "events.jsonl"
    return sum(
        1
        for line in journal.read_text(encoding="utf-8").splitlines()
        if line.strip() and json.loads(line).get("kind") == "edit-committed"
    )


def _judged(bench: Bench) -> list[str]:
    """Every llmlint batch the doubled judge provider received, in order: its prompt, then
    the target text it read."""
    return [
        str(entry.get("prompt"))
        + "\n"
        + "\n".join(str(text) for text in dict(entry.get("read") or {}).values())
        for entry in judge_inputs(bench)
        if entry.get("llmlint")
    ]


def _reviewer(bench: Bench) -> list[str]:
    return [str(turn.get("prompt")) for turn in judge_only_turns(bench)]


def _reply(
    bench: Bench, run_id: str, *commands: dict[str, object]
) -> subprocess.CompletedProcess[str]:
    envelope = {"version": 4, "author": "planner", "commands": list(commands)}
    return run(bench, "just", "channel-reply", run_id, input_text=json.dumps(envelope), seconds=600)


def _correct(bench: Bench, run_id: str, name: str, build: object) -> Op:
    """Send ``name``'s command refused, then passing; read what each reached."""
    assert callable(build)
    refused_text = f"{name.upper()}-REFUSED: {REFUSED_TEXT}"
    passing_text = f"{name.upper()}-PASSING: the route answers its health JSON."
    judged, reviewer = len(_judged(bench)), len(_reviewer(bench))
    before = _committed(bench, run_id)
    refused = _reply(bench, run_id, *build(refused_text, "a"))
    after_refusal = _committed(bench, run_id)
    judged_refused = _judged(bench)[judged:]
    judged = len(_judged(bench))
    codex = len(judge_inputs(bench))
    passed = _reply(bench, run_id, *build(passing_text, "b"))
    return Op(
        name,
        passing_text,
        before,
        refused,
        after_refusal,
        passed,
        _committed(bench, run_id),
        judged_refused,
        _judged(bench)[judged:],
        _reviewer(bench)[reviewer:],
        judge_inputs(bench)[codex:],
    )


def _defect(bench: Bench, run_id: str) -> Op:
    """An amend whose criterion does not prove its goal, then the same amend without it."""
    judged, reviewer = len(_judged(bench)), len(_reviewer(bench))
    before = _committed(bench, run_id)
    refused = _reply(bench, run_id, {"op": "amend", "id": DOCS, "text": f"- {DEFECT}"})
    after_refusal = _committed(bench, run_id)
    refused_turns = _reviewer(bench)[reviewer:]
    judged, reviewer = len(_judged(bench)), len(_reviewer(bench))
    codex = len(judge_inputs(bench))
    passing = "DEFECT-FIXED: a request-level test reads the route's JSON body."
    passed = _reply(bench, run_id, {"op": "amend", "id": DOCS, "text": f"- {passing}"})
    return Op(
        "defect",
        passing,
        before,
        refused,
        after_refusal,
        passed,
        _committed(bench, run_id),
        refused_turns,
        _judged(bench)[judged:],
        _reviewer(bench)[reviewer:],
        judge_inputs(bench)[codex:],
    )


@pytest.fixture(scope="module")
def sequence(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Sequence]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("live-correction")
    bench_ = bench(
        tmp,
        oneharness_bin,
        "e2e-live-correction",
        FAKE_PLANNING_JUDGE_REFUSES=json.dumps({REFUSED_RULE: REFUSED_TEXT}),
        FAKE_PLANNING_JUDGE_DOWN=str(tmp / "judge-down"),
        **{JUDGE_REFUSES_ENV: json.dumps([DEFECT, BAR, *FRAMING])},
    )
    judged, reviewer = len(_judged(bench_)), len(_reviewer(bench_))
    stored_review = _stored_review(bench_, f"plan-lc-stored-{os.getpid()}")
    stored_checklist, stored_reviewer = _judged(bench_)[judged:], _reviewer(bench_)[reviewer:]
    native = f"plan-lc-{os.getpid()}"
    plan = _plan(bench_, native)
    reviewed = just(bench_, "review-plan", plan)
    assert_reviewed_on_codex(judge_inputs(bench_), reviewed)
    assert reviewed.returncode == 0, reviewed.stdout + reviewed.stderr
    # Reviewed, but with no design document yet: the launch check refuses it as absent.
    undesigned = just(bench_, "orchestrate", plan, "--dag-graph", "off")
    for line in design_commands(native):
        _sh(bench_, line)
    design_approval.approved_without_a_run(bench_, plan)
    assert just(bench_, "review-plan", plan).returncode == 0
    # The design-doc template the approval was recorded under changes: the approval is void
    # until it is recorded again, under the template as it now resolves.
    template = bench_.checkout / "templates" / "design-doc.md.j2"
    template.write_text(
        template.read_text(encoding="utf-8") + "{# an edit to the design-doc template #}\n",
        encoding="utf-8",
    )
    retemplated = just(bench_, "orchestrate", plan, "--dag-graph", "off")
    design_approval.approved_without_a_run(bench_, plan)
    assert just(bench_, "review-plan", plan).returncode == 0

    before = set(runs_of(bench_))
    losing = {
        **bench_.environment,
        "FAKE_BACKEND_OBSERVER_MEMBER": "worker",
        "FAKE_BACKEND_OBSERVER_LOSES": "1",
    }
    launched = just(
        bench_._replace(environment=losing), "orchestrate", plan, "--dag-graph", "off", seconds=1500
    )
    started = [
        one
        for one in runs_of(bench_)
        if one not in before and one != "human-items" and not one.endswith("-follow-ups")
    ]
    assert len(started) == 1, (started, launched.stdout, launched.stderr)
    run_id = started[0]

    def amend(text: str, _: str) -> list[dict[str, object]]:
        return [{"op": "amend", "id": DOCS, "text": f"- {text}"}]

    def requeue(text: str, _: str) -> list[dict[str, object]]:
        return [{"op": "requeue", "id": ROUTE, "amend": {"task": _task(text)}}]

    def retry(text: str, suffix: str) -> list[dict[str, object]]:
        replacement = {"id": f"{FLAKY}-{suffix}", "persona": "engineer", "task": _task(text)}
        return [{"op": "retry", "id": FLAKY, "node": replacement}]

    def add(text: str, suffix: str) -> list[dict[str, object]]:
        node = {
            "id": f"probe-{suffix}",
            "persona": "engineer",
            "task": _task(text),
            "deps": [ROUTE],
        }
        return [{"op": "add", "node": node}]

    ops = {"amend": _correct(bench_, run_id, "amend", amend)}
    parked = _reply(bench_, run_id, {"op": "cancel", "id": ROUTE, "reason": "re-scoped below"})
    assert parked.returncode == 0, parked.stdout + parked.stderr
    ops["requeue"] = _correct(bench_, run_id, "requeue", requeue)
    ops["retry"] = _correct(bench_, run_id, "retry", retry)
    ops["add"] = _correct(bench_, run_id, "add", add)
    defect = _defect(bench_, run_id)

    note_text = f"NOTE-{os.getpid()}: {REFUSED_TEXT}"
    judged = len(_judged(bench_))
    # To the node the add created, so no later edit judged here composes the carried note
    # into a task it judges.
    noted = {
        "op": "note",
        "id": "probe-b",
        "addressee": "both",
        "text": note_text,
        "deliver": "next",
    }
    reviewer = len(_reviewer(bench_))
    note = _reply(bench_, run_id, noted)
    judged_after_note = _judged(bench_)[judged:]
    reviewed_after_note = _reviewer(bench_)[reviewer:]

    down = tmp / "judge-down"
    down.write_text("", encoding="utf-8")
    amended = {"op": "amend", "id": DOCS, "text": "- UNJUDGED: the route answers its JSON."}
    committed_before_unjudged = _committed(bench_, run_id)
    try:
        unjudged = _reply(bench_, run_id, amended)
        committed_after_unjudged = _committed(bench_, run_id)
    finally:
        down.unlink()
    rejudged = _reply(bench_, run_id, amended)
    committed_after_rejudged = _committed(bench_, run_id)

    yield Sequence(
        bench_,
        run_id,
        undesigned,
        retemplated,
        launched,
        ops,
        defect,
        note,
        note_text,
        judged_after_note,
        reviewed_after_note,
        unjudged,
        committed_before_unjudged,
        committed_after_unjudged,
        rejudged,
        committed_after_rejudged,
        stored_review,
        stored_checklist,
        stored_reviewer,
    )
    for one in runs_of(bench_):
        if not one.startswith("."):
            just(bench_, "stop", one, seconds=120)


def test_a_plan_with_no_design_document_is_refused_as_absent(sequence: Sequence) -> None:
    refused = sequence.undesigned
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert "design-approval is absent" in refused.stderr, refused.stderr
    assert "plan-review" not in refused.stderr, refused.stderr


def test_a_changed_design_template_voids_the_approval_until_it_is_recorded_again(
    sequence: Sequence,
) -> None:
    refused = sequence.retemplated
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert "design-approval is void" in refused.stderr, refused.stderr
    assert "plan-review" not in refused.stderr, refused.stderr


def test_the_reviewed_plan_launched_and_left_a_node_to_correct(sequence: Sequence) -> None:
    assert "plan-attestation-check" not in sequence.launched.stderr, sequence.launched.stderr
    settled = json.loads(sequence.launched.stdout.strip().splitlines()[-1])
    assert settled["settlement"] != "complete", settled


@pytest.mark.parametrize("name", ["amend", "requeue", "retry", "add"])
def test_a_judged_rejection_refuses_the_reply_and_applies_nothing(
    sequence: Sequence, name: str
) -> None:
    op = sequence.ops[name]
    assert op.refused.returncode == REFUSED, op.refused.stdout + op.refused.stderr
    assert "the plan-edit hook `scripts/review-plan-item.sh` refused node" in op.refused.stderr
    # The engine shortens the hook's findings, so which rule refused is read off the judge's
    # own record: the batch that received this op's task carried the rule that refuses it.
    assert any(
        f"{name.upper()}-REFUSED" in text and f"### {REFUSED_RULE}" in text
        for text in op.judged_after_refusal
    ), [text[-400:] for text in op.judged_after_refusal]


@pytest.mark.parametrize("name", ["amend", "requeue", "retry", "add"])
def test_a_passing_correction_is_judged_on_its_own_task_and_applied(
    sequence: Sequence, name: str
) -> None:
    op = sequence.ops[name]
    assert op.passed.returncode == 0, op.passed.stdout + op.passed.stderr
    assert op.committed_after_pass > op.committed_after_refusal
    assert any(op.passing_text in text for text in op.judged_after_pass), op.judged_after_pass
    assert any(op.passing_text in prompt for prompt in op.reviewer_after_pass), [
        prompt[-300:] for prompt in op.reviewer_after_pass
    ]


def test_the_hook_judges_a_live_edit_as_a_plan_and_reads_no_run_written_key(
    sequence: Sequence,
) -> None:
    """Each passing edit's reviewer turn carries the plan-review bar and the task framing, and
    no file a judge of an edit received holds a run-written key."""
    for op in sequence.ops.values():
        framed = [
            prompt
            for prompt in op.reviewer_after_pass
            if op.passing_text in prompt and BAR in prompt and all(one in prompt for one in FRAMING)
        ]
        assert framed, [prompt[:400] for prompt in op.reviewer_after_pass]
        read = [*op.judged_after_refusal, *op.judged_after_pass, *op.reviewer_after_pass]
        carried = [
            key for text in read for key in engine_writeback_keys.run_written_keys() if key in text
        ]
        assert not carried, carried


def test_a_live_edit_carrying_a_plan_quality_defect_is_refused_and_applied_without_it(
    sequence: Sequence,
) -> None:
    defect = sequence.defect
    assert defect.refused.returncode == REFUSED, defect.refused.stdout + defect.refused.stderr
    assert "the plan-edit hook `scripts/review-plan-item.sh` refused node" in defect.refused.stderr
    assert defect.committed_after_refusal == defect.committed_before
    # Refused by the reviewer, which read the defect under the bar and the framing.
    refusing = [prompt for prompt in defect.judged_after_refusal if DEFECT in prompt]
    assert refusing and all(BAR in prompt for prompt in refusing), refusing
    assert defect.passed.returncode == 0, defect.passed.stdout + defect.passed.stderr
    assert defect.committed_after_pass > defect.committed_after_refusal
    assert JUDGE_REFUSAL not in defect.passed.stderr


@pytest.mark.parametrize("name", ["amend", "requeue", "retry", "add"])
def test_the_plan_edit_hook_runs_its_reviewer_on_codex_in_its_non_repository_scratch(
    sequence: Sequence, name: str
) -> None:
    """Hook mode: the reviewer judging a live correction runs its Codex turn where the hook
    laid the task out, which is no repository, and the Codex double answers it."""
    op = sequence.ops[name]
    assert_reviewed_on_codex(op.codex_after_pass, op.passed)


#: What the planner graph's judge-only run renders as events, which a refusal never carries:
#: the run's own event kinds, and the reviewer's bar its prompt opens with.
EVENT_RENDERING = ("graph-started", "member-started", "turn-started", BAR)


class Refused(NamedTuple):
    """Which nodes one refused correction is about."""

    #: The node the correction names, which its refusal is recorded against.
    named: str
    #: The node the refused task is for, which the summary names: a retry's replacement.
    judged: str


REFUSED_NODE = {
    "amend": Refused(named=DOCS, judged=DOCS),
    "requeue": Refused(named=ROUTE, judged=ROUTE),
    "retry": Refused(named=FLAKY, judged=f"{FLAKY}-a"),
    "add": Refused(named="probe-a", judged="probe-a"),
}


# `Any`: a journal record's payload, read by key and never typed.
def _rejected(sequence: Sequence) -> list[dict[str, Any]]:
    """Every `edit-rejected` record the run's journal holds, in order."""
    journal = sequence.bench.runs / sequence.run / "events.jsonl"
    records = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
    return [one for one in records if one.get("kind") == "edit-rejected"]


def _full_reason(record: dict[str, Any]) -> str:
    """The complete refusal the record's `full_reason` artifact holds, as a JSON string."""
    artifact = str(record["payload"]["full_reason"])
    assert artifact in [one["id"] for one in record["artifacts"]], record
    full = json.loads(Path(artifact).read_text(encoding="utf-8"))
    assert isinstance(full, str), full
    return full


@pytest.mark.parametrize("name", ["amend", "requeue", "retry", "add"])
def test_a_refusal_is_recorded_with_its_reviewers_first_finding_on_one_line(
    sequence: Sequence, name: str
) -> None:
    """The hook's one stdout line becomes the record's `summary`, and its findings the
    `reason` and full reason, with nothing of the judge run's event rendering in any."""
    refused = REFUSED_NODE[name]
    rejected = [
        one
        for one in _rejected(sequence)
        if one["payload"].get("node") == refused.named
        and "the plan reviewer refused" in str(one["payload"].get("summary"))
    ]
    assert rejected, [one["payload"] for one in _rejected(sequence)]
    for one in rejected:
        summary, reason = str(one["payload"]["summary"]), str(one["payload"]["reason"])
        full = _full_reason(one)
        assert "\n" not in summary and len(summary) <= 200, summary
        opening = f"{name} of node '{refused.judged}': the plan reviewer refused '"
        assert summary.startswith(opening), one
        # The finding the summary names, as far as its bound kept it, opens the reviewer's
        # findings, which the full reason holds every line of.
        finding = summary.split("refused '", 1)[1].split("': ", 1)[1].removesuffix("…")
        assert finding and finding in " ".join(full.split()), (summary, full)
        for rendered in EVENT_RENDERING:
            for text in (summary, reason, full):
                assert rendered not in text, (rendered, text)


def test_an_edit_the_judge_cannot_judge_is_recorded_as_unjudged(sequence: Sequence) -> None:
    summaries = [str(one["payload"].get("summary")) for one in _rejected(sequence)]
    assert f"amend of node '{DOCS}': the plan-edit hook could not judge it" in summaries, summaries


def test_nothing_of_a_refused_reply_is_committed(sequence: Sequence) -> None:
    for op in sequence.ops.values():
        assert op.committed_after_refusal == op.committed_before, op


def test_a_note_reaches_no_judge(sequence: Sequence) -> None:
    assert sequence.note.returncode == 0, sequence.note.stdout + sequence.note.stderr
    assert not [text for text in sequence.judged_after_note if sequence.note_text in text]
    assert not [prompt for prompt in sequence.reviewed_after_note if sequence.note_text in prompt]


def test_an_edit_the_judge_cannot_judge_applies_nothing_and_applies_once_it_can(
    sequence: Sequence,
) -> None:
    unjudged = sequence.unjudged
    assert unjudged.returncode == REFUSED, unjudged.stdout + unjudged.stderr
    assert "scripts/review-plan-item.sh" in unjudged.stderr, unjudged.stderr
    assert sequence.committed_after_unjudged == sequence.committed_before_unjudged
    rejudged = sequence.rejudged
    assert rejudged.returncode == 0, rejudged.stdout + rejudged.stderr
    assert sequence.committed_after_rejudged > sequence.committed_after_unjudged


def _applied_context(text: str) -> tuple[str, str, str] | None:
    """``text`` around the one block it encloses as applied-record context: what precedes the
    block, the block, and what follows it; None where it encloses none."""
    if APPLIED_OPEN not in text:
        return None
    before, rest = text.split(APPLIED_OPEN, 1)
    assert APPLIED_CLOSE in rest, f"an applied-record block is never closed: {rest[:600]}"
    inside, after = rest.split(APPLIED_CLOSE, 1)
    assert APPLIED_OPEN not in after, f"a second applied-record block: {after[:600]}"
    return before, inside, after


def _framed_apart(texts: list[str], heading: str, framing: str, clause: str) -> list[str]:
    """Each of ``texts`` enclosing ``heading`` and ``framing`` as applied-record context, and
    nothing of them outside it, with ``clause`` after the block and not inside it."""
    found = []
    for text in texts:
        parts = _applied_context(text)
        if parts is None:
            continue
        before, inside, after = parts
        if (
            heading in inside
            and framing in inside
            and clause not in inside
            and clause in after
            and framing not in before + after
        ):
            found.append(text)
    return found


def test_an_amends_engine_framing_reaches_every_judge_as_applied_record_context(
    sequence: Sequence,
) -> None:
    """The engine's amendment heading and precedence sentence reach the plan checklist's
    judge, and the reviewer, enclosed outside the current-version rule, the amend's authored
    clause after them as the text that rule judges; the reviewer is told what the block is."""
    op = sequence.ops["amend"]
    assert op.passed.returncode == 0, op.passed.stdout + op.passed.stderr
    checklist = [text for text in op.judged_after_pass if op.passing_text in text]
    assert checklist, [text[-400:] for text in op.judged_after_pass]
    assert _framed_apart(checklist, ENGINE_HEADING, ENGINE_PRECEDENCE, op.passing_text), [
        text[-1200:] for text in checklist
    ]
    assert any(f"### {CURRENT_VERSION_RULE}" in text for text in checklist), [
        text[:400] for text in checklist
    ]
    reviewer = [prompt for prompt in op.reviewer_after_pass if op.passing_text in prompt]
    framed = _framed_apart(reviewer, ENGINE_HEADING, ENGINE_PRECEDENCE, op.passing_text)
    assert framed and all(APPLIED_FRAMING in prompt for prompt in framed), [
        prompt[-1200:] for prompt in reviewer
    ]


def test_a_stored_tasks_amendment_reaches_its_judges_beneath_the_hooks_framing(
    sequence: Sequence,
) -> None:
    """`just review-plan` renders a stored task's amendment after it under the hook's own
    section, which reaches its judges enclosed as applied-record context, the amendment's
    clause after it."""
    reviewed = sequence.stored_review
    assert reviewed.returncode == 0, reviewed.stdout + reviewed.stderr
    hook_framing = "This is the run's applied record"
    for texts in (sequence.stored_checklist, sequence.stored_reviewer):
        found = [text for text in texts if STORED_CLAUSE in text]
        assert _framed_apart(found, HOOK_HEADING, hook_framing, STORED_CLAUSE), [
            text[-1200:] for text in found
        ]


#: The plan a document handed to the hook directly names, and its `docs` task.
HOOKED_PLAN = "authoring:probe-amendment-framing"
HOOKED_TASK = f"{HOOKED_PLAN}/docs"
#: Composed bodies whose amendment heading does not open as the engine's does: no blank line
#: before its clauses, and an opening paragraph the engine never writes.
UNFRAMED = {
    "no-blank-line": f"\n{ENGINE_HEADING}\n- UNFRAMED-CLAUSE: the route answers its JSON.\n",
    "authored-opening": (
        f"\n{ENGINE_HEADING}\nUNFRAMED-OPENING: the manager widened the bar.\n\n"
        "- UNFRAMED-CLAUSE: the route answers its JSON.\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(UNFRAMED))
def test_an_amendment_heading_not_opened_as_the_engine_opens_it_is_judged_as_written(
    sequence: Sequence, shape: str
) -> None:
    """The hook encloses only the engine's own opening: a composed amendment whose heading
    opens any other way is judged whole, with nothing enclosed as applied-record context."""
    stored = {
        "id": HOOKED_TASK,
        "title": "docs: document the route",
        "body": _task("Document the health route."),
        "metadata": {"onepipeline.id": DOCS, "onepipeline.persona": "engineer"},
        "status": "open",
        "node": DOCS,
        "repo": None,
        "depends_on": [],
        "amendment": None,
    }
    composed = _task("Document the health route.") + UNFRAMED[shape]
    # llmlint: ignore[tests_mirror_real_usage] The engine never composes these shapes, so its hook document is the only interface that reaches them; this is the hook's own trust boundary, as the shape refusal below drives it.  # noqa: E501 - a directive is one line
    document = {
        "schema_version": 1,
        "plan": HOOKED_PLAN,
        "op": "amend",
        "node": {"id": DOCS, "deps": []},
        "record": {"kind": "task", "id": HOOKED_TASK},
        "task": {"title": stored["title"], "body": composed},
        "context": {
            "project": {
                "id": HOOKED_PLAN,
                "title": "Health route",
                "body": "A route.",
                "metadata": {},
            },
            "tasks": [stored],
            "edges": [],
        },
    }
    judged, reviewer = len(_judged(sequence.bench)), len(_reviewer(sequence.bench))
    hooked = run(
        sequence.bench, "scripts/review-plan-item.sh", input_text=json.dumps(document), seconds=600
    )
    assert hooked.returncode == 0, hooked.stdout + hooked.stderr
    for texts in (_judged(sequence.bench)[judged:], _reviewer(sequence.bench)[reviewer:]):
        found = [text for text in texts if "UNFRAMED-CLAUSE" in text]
        assert found, [text[-600:] for text in texts]
        assert all(_applied_context(text) is None for text in found), [
            text[-1200:] for text in found
        ]
        assert any(UNFRAMED[shape].strip() in text for text in found), found


def _front_matter_ending(depends_on: list[str]) -> str:
    """How the hook's judged task file ends its front matter: `depends_on` last."""
    return '"depends_on":' + json.dumps(depends_on, separators=(",", ":")) + "}\n---\n"


def test_the_hook_shows_the_judge_the_dependencies_an_edited_node_names(
    sequence: Sequence,
) -> None:
    """An added node naming `route` is judged with it as `depends_on`; a retry's replacement
    naming none is judged with `depends_on: []`."""
    for name, deps in (("add", [ROUTE]), ("retry", [])):
        op = sequence.ops[name]
        assert op.passed.returncode == 0, op.passed.stdout + op.passed.stderr
        ending = _front_matter_ending(deps)
        assert any(op.passing_text in text and ending in text for text in op.judged_after_pass), (
            name,
            ending,
            [text[-600:] for text in op.judged_after_pass],
        )


@pytest.mark.parametrize("deps", ["route", [3], [""], False])
def test_a_hook_document_naming_dependencies_that_are_not_ids_is_not_judged(
    sequence: Sequence, deps: object
) -> None:
    """The hook's own trust boundary: a live edit's document, of the engine's shape but for
    dependencies that are not a list of ids, stops it before any judge."""
    plan = "authoring:probe-plan"
    document = {
        "schema_version": 1,
        "run": sequence.run,
        "plan": plan,
        "op": "add",
        "node": {"id": "probe-x", "deps": deps},
        "record": None,
        "task": {"title": "t", "body": "b"},
        "context": {
            "project": {"id": plan, "title": "t", "body": "b", "metadata": {}},
            "tasks": [],
            "edges": [],
        },
    }
    before = len(judge_inputs(sequence.bench)) + len(judge_only_turns(sequence.bench))
    hooked = run(
        sequence.bench,
        "scripts/review-plan-item.sh",
        input_text=json.dumps(document),
        seconds=120,
    )
    assert hooked.returncode == REFUSED, hooked.stdout + hooked.stderr
    assert "is not the engine's documented shape" in hooked.stderr, hooked.stderr
    assert "so nothing was judged" in hooked.stderr, hooked.stderr
    after = len(judge_inputs(sequence.bench)) + len(judge_only_turns(sequence.bench))
    assert after == before
