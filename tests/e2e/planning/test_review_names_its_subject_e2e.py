"""Every plan-task review names its subject: the record judged, never a sibling beside it.

One bench (`planning_bench`). Only the paid model is doubled: `judging_codex.py` records each
reviewer turn's prompt and every artifact that turn is named. Everything above it is real —
the recipes, the installed engine, this host's plan-edit hook
(`scripts/review-plan-item.sh`), the plan store, `oneagentgraph`, onejudge and llmlint.

* **A stored task.** `just review-plan` over a two-task plan, `route` and `docs` on it: each
  task's judge is told its subject by the stored task's id, its title and its judged file's
  path under the review directory, that the file alone is the verdict's subject and that every
  artifact named beside it is context; the judged document's front matter opens with the same
  id, and no named sibling's front matter carries one.
* **A live edit.** A plan launched through the installed engine with this host's hook as
  configured, its `sibling` waiting behind a human approval: an `amend` of `sibling` and an
  `add` of `probe`, each sent through `just channel-reply` as a manager sends it, is judged
  with its subject named the same way, by the edited node's id.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from collections.abc import Iterator
from typing import Literal, NamedTuple, TypedDict

import pytest
import yaml
from drafting import fixed_words_commands, plan_commands, words_record
from judging_codex import JudgeInput
from planning_bench import (
    BOARD,
    REVIEW_FRAMING,
    Bench,
    bench,
    judge_inputs,
    just,
    run,
    runs_of,
    store_json,
)

#: A stored task's qualified record id in the plan store, as `task list` gives it.
type RecordId = str
#: A plan node's id, as `onepipeline.id` and a channel command name it.
type NodeId = str
#: The identity a review names as its subject: a stored task's record id, or a live edit's
#: node id.
type SubjectId = RecordId | NodeId

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("review-subject")]

STORE = "node_modules/.bin/onetaskgraph"
#: What the hook says of every task's subject, beside naming it.
ALONE = "that file alone is the subject of this verdict"
CONTEXT = "every artifact named beside it is context"
#: The live plan's waiting approval, the task waiting behind it, and the node an `add` adds.
APPROVAL: NodeId = "approve"
SIBLING: NodeId = "sibling"
ADDED: NodeId = "probe"


class Front(NamedTuple):
    """The identity a judged document's front matter carries."""

    id: SubjectId
    title: str


class Subject(NamedTuple):
    """What one reviewer turn was told it judges, and the judged document it was handed."""

    #: The framing's sentence naming the subject, from `Its subject is` to its end.
    framing: str
    #: The judged document's front matter.
    front: Front


class StoredTask(NamedTuple):
    """A stored task's record id and title, as the plan store lists it."""

    record_id: RecordId
    title: str


class NodeSpec(TypedDict):
    """The node an `add` command carries."""

    id: NodeId
    persona: str
    task: str
    deps: list[NodeId]


class AmendCommand(TypedDict):
    """A channel `amend` of an existing node's criteria."""

    op: Literal["amend"]
    id: NodeId
    text: str


class AddCommand(TypedDict):
    """A channel `add` of a new node."""

    op: Literal["add"]
    node: NodeSpec


class Journey(NamedTuple):
    bench: Bench
    reviewed: subprocess.CompletedProcess[str]
    #: Each stored task's reviewer turn, by node, and its store record.
    stored: dict[NodeId, JudgeInput]
    tasks: dict[NodeId, StoredTask]
    amended: subprocess.CompletedProcess[str]
    amend_turns: list[JudgeInput]
    added: subprocess.CompletedProcess[str]
    add_turns: list[JudgeInput]


def _sh(bench_: Bench, script: str) -> None:
    done = run(bench_, "bash", "-c", f"set -euo pipefail; {script}", seconds=180)
    assert done.returncode == 0, f"{script}\n{done.stdout}{done.stderr}"


def _reviewer_turns(inputs: list[JudgeInput]) -> list[JudgeInput]:
    return [
        entry
        for entry in inputs
        if not entry["llmlint"]
        and not entry["refused"]
        and entry["argv"][:1] == ["exec"]
        and REVIEW_FRAMING in str(entry["prompt"])
    ]


def _native_file(record_id: SubjectId) -> str:
    """The judged file the hook lays ``record_id`` out as, under its review directory."""
    native = record_id.split(":", 1)[-1].replace("_", "_5f").replace("/", "_2f")
    return f"tasks/{native}.md"


def _subject(turn: JudgeInput) -> Subject:
    """The subject ``turn``'s framing names, and the front matter of the judged document."""
    prompt = str(turn["prompt"])
    # onejudge restates the task wherever its prompt quotes it: every copy names one subject.
    framings = {
        one.split(" whose defects and merits", 1)[0] for one in prompt.split("Its subject is ")[1:]
    }
    assert len(framings) == 1, framings or f"the framing names no subject: {prompt[:3000]}"
    (framing,) = framings
    # The judged document is the one front matter in the prompt opening with an id: every
    # named sibling is an artifact, read from its own file, never pasted into the prompt.
    heads = {
        line for line in prompt.splitlines() if line.startswith('{"id":') and '"title":' in line
    }
    assert len(heads) == 1, heads
    front = json.loads(heads.pop())
    assert isinstance(front, dict), front
    return Subject(framing, Front(str(front["id"]), str(front["title"])))


def _assert_names(turn: JudgeInput, record_id: SubjectId, title: str) -> None:
    """``turn`` judges ``record_id``, titled ``title``: its framing and judged document agree,
    and nothing it is named as context carries an id."""
    subject = _subject(turn)
    assert subject.front.id == record_id, subject.front
    # A live edit carrying no title is named by its node, as a refusal names it.
    assert subject.front.title in (title, ""), subject.front
    assert f" {record_id}, " in subject.framing, subject.framing
    assert f", titled '{title}', " in subject.framing, subject.framing
    judged = _native_file(record_id)
    assert f"laid out as {judged} under the review directory" in subject.framing, subject.framing
    assert ALONE in subject.framing and CONTEXT in subject.framing, subject.framing
    assert not [path for path in turn["named"] if path.endswith("/" + judged)], turn["named"]
    for path, text in turn["artifacts"].items():
        if path.endswith(".md") and text.startswith("---\n"):
            assert not text[4:].startswith('{"id":') or "/projects/" in path, (path, text[:200])


def _send(
    bench_: Bench, run_id: str, command: AmendCommand | AddCommand
) -> tuple[subprocess.CompletedProcess[str], list[JudgeInput]]:
    before = len(judge_inputs(bench_))
    envelope = {"version": 4, "author": "planner", "commands": [command]}
    done = run(
        bench_, "just", "channel-reply", run_id, input_text=json.dumps(envelope), seconds=600
    )
    return done, _reviewer_turns(judge_inputs(bench_)[before:])


def _task_body(criterion: str) -> str:
    return (
        "## What\n\nProbe the health route.\n\n## Why\n\nOperators need it.\n\n"
        f"## Acceptance criteria\n\n- {criterion}\n"
    )


@pytest.fixture(scope="module")
def journey(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Journey]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("review-subject")
    # llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split] It copies the whole checkout, as below.  # noqa: E501 - a directive is one line
    # This journey copies the checkout and runs the review hook, the recipes and the launch in
    # the copy, which read config/, graphs/, personas/, templates/ and scripts/ whole, so no
    # narrower key would invalidate it on every file that changes its verdict; planning:test
    # keys on those trees for that reason, as its project.json states, and the task that added
    # this journey places it in tests/e2e/planning/.
    bench_ = bench(tmp, oneharness_bin, "e2e-review-subject")
    # llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split]

    # A stored two-task plan, reviewed by the recipe a manager runs.
    native = f"plan-subject-{os.getpid()}"
    plan = f"authoring:{native}"
    words = words_record(bench_, native)
    claimed = fixed_words_commands(words, bench_.environment["CLAUDE_CODE_SESSION_ID"])
    for line in [*claimed, *plan_commands(native, words)]:
        _sh(bench_, line)
    listed = store_json(bench_, "task", "list", "--source", "authoring", "--project", plan)
    items = listed["items"]
    assert isinstance(items, list), listed
    tasks = {
        str(one["item"]["metadata"]["onepipeline.id"]): StoredTask(
            str(one["id"]), str(one["item"]["title"])
        )
        for one in items
    }
    assert sorted(tasks) == ["docs", "route"], tasks
    before = len(judge_inputs(bench_))
    reviewed = just(bench_, "review-plan", plan, BOARD)
    turns = _reviewer_turns(judge_inputs(bench_)[before:])
    stored = {node: one for node in tasks for one in turns if f"Do {node}." in str(one["prompt"])}

    # A live plan whose `sibling` waits behind a human approval, launched with this host's
    # launch config less the checks a reviewed, approved plan passes: the live edit is judged.
    launch = yaml.safe_load((bench_.checkout / "config/onepipeline.launch.yaml").read_text())
    launch.pop("checks")
    (bench_.checkout / "config/hooked.launch.yaml").write_text(yaml.safe_dump(launch))
    live = f"authoring:subject-live-{os.getpid()}"
    _sh(
        bench_,
        "printf 'Approve, then probe.\\n' > .step.md; "
        f"{STORE} project create authoring --id {live.split(':', 1)[1]} --title 'Live' "
        "--body-file .step.md --metadata onepipeline.schema_version=3 --no-interactive "
        f">/dev/null; {STORE} task create authoring --project {live} "
        "--title 'Approve the probe' --body-file .step.md "
        f"--metadata 'onepipeline.id=\"{APPROVAL}\"' --metadata 'onepipeline.kind=\"human\"' "
        "--no-interactive --json | jq -r '.items[0].id' > .approve.id; "
        f"printf %s {shlex.quote(_task_body('It works.'))} > .step.md; "
        f"{STORE} task create authoring --project {live} "
        "--title 'feat: the sibling work' --body-file .step.md "
        f"--metadata 'onepipeline.id=\"{SIBLING}\"' --metadata 'onepipeline.persona=\"engineer\"' "
        '--depends-on "$(cat .approve.id)" --no-interactive >/dev/null; '
        "rm -f .step.md .approve.id",
    )
    known = set(runs_of(bench_))
    launched = run(
        bench_,
        *("scripts/onepipeline.sh", "start", live),
        *("--launch-config", "config/hooked.launch.yaml", "--dag-graph", "off"),
    )
    started = [one for one in runs_of(bench_) if one not in known and one != "human-items"]
    assert len(started) == 1, (started, launched.stdout[-2000:], launched.stderr[-3000:])
    (run_id,) = started
    try:
        amended, amend_turns = _send(
            bench_,
            run_id,
            {"op": "amend", "id": SIBLING, "text": "- A request-level test reads its JSON."},
        )
        added, add_turns = _send(
            bench_,
            run_id,
            {
                "op": "add",
                "node": {
                    "id": ADDED,
                    "persona": "engineer",
                    "task": _task_body("The route answers its JSON."),
                    "deps": [APPROVAL],
                },
            },
        )
        yield Journey(bench_, reviewed, stored, tasks, amended, amend_turns, added, add_turns)
    finally:
        run(bench_, "just", "stop", run_id, seconds=120)


def test_a_stored_tasks_review_names_it_as_the_verdicts_subject(journey: Journey) -> None:
    said = journey.reviewed.stdout + journey.reviewed.stderr
    assert journey.reviewed.returncode == 0, said
    assert sorted(journey.stored) == ["docs", "route"], said
    for node, turn in journey.stored.items():
        task = journey.tasks[node]
        _assert_names(turn, task.record_id, task.title)


def _assert_live_subject(turns: list[JudgeInput], node: NodeId, what: str) -> None:
    assert len(turns) == 1, [str(turn["prompt"])[-400:] for turn in turns]
    (turn,) = turns
    subject = _subject(turn)
    _assert_names(turn, node, subject.front.title or node)
    assert what in subject.framing, subject.framing


def test_a_live_change_to_an_existing_task_names_its_node_as_the_subject(
    journey: Journey,
) -> None:
    assert journey.amended.returncode == 0, journey.amended.stdout + journey.amended.stderr
    _assert_live_subject(
        journey.amend_turns, SIBLING, f"node {SIBLING}, as this live edit (amend) changes it"
    )


def test_a_live_add_names_its_node_as_the_subject(journey: Journey) -> None:
    assert journey.added.returncode == 0, journey.added.stdout + journey.added.stderr
    _assert_live_subject(journey.add_turns, ADDED, f"node {ADDED}, which this live edit adds")
