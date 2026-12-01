"""Every per-task judge is named the rest of its plan to open, on all three review paths.

One sequence on one bench (`planning_bench`), over plans of four tasks — `base`, settled
`done`, then `route` on it, and `docs` and `probe` on `route` — rendered from this host's own
templates. Only the paid model is doubled: `judging_codex.py` records every judge input, and
for a reviewer turn reads each artifact its prompt names, while the turn runs, because the
review removes what it laid out when it ends.

* **The planning flow's `review` step.** `just plan` drafts that plan; each of its per-task
  judge turns is named the other open tasks (never the one it judges), the delivered task, the
  description and the graph, each holding that record's content, and the description's turn
  is named the `tasks/` and `delivered/` it always was.
* **`just review-plan`.** The same over a second plan, whose review calls the published
  `onetaskgraph` CLI — traced at its `.venv/bin` binary, the boundary this suite doubles —
  with exactly the verbs, each as often, that the review made before its judges were named
  the plan. Then one open task changes and the plan is reviewed again: the unchanged tasks
  keep their attestations and get no judge turn, and the changed one is judged with them named.
* **The plan-edit hook.** `scripts/review-plan-item.sh` fed the engine's documented hook
  document for an amend of `docs` reads the plan the document names from the store, names its
  judge the other open tasks, the delivered task, the description and the graph, and judges
  the document's composed task in place of `docs`'s stored record. A document naming a plan
  the store cannot read exits 2 with no judge turn.

Every per-task judge's `--task` tells it to open the tasks that could affect, or be affected
by, the one it judges, to refuse that task when another provides, duplicates or contradicts
what it builds, to read the user's words and the manager's guidance from the description, and
that a defect wholly inside another task is not the judged task's.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import engine_writeback_keys
import plan_words
import pytest
from drafting import (
    DRAFT_MARKER,
    brief,
    draft_words_commands,
    drafting,
    fixed_words_commands,
    plan_commands,
    words_record,
)
from judging_codex import JudgeInput
from planning_bench import (
    BOARD,
    REVIEW_FRAMING,
    Bench,
    bench,
    judge_inputs,
    just,
    mark,
    run,
    runs_of,
    store_json,
)

from orchestrator.root import REPO_ROOT

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("review-plan")]

STORE = ".venv/bin/onetaskgraph"
RESOLVE = "scripts/onepipeline.sh template resolve"
#: The variable the traced store appends each argv it is run with to, one line apiece.
STORE_TRACE_ENV = "REVIEW_STORE_TRACE"

#: What every per-task judge's `--task` says, one phrase of each of its four directions.
TASK_FRAMING = (
    "Open the tasks that could affect, or be affected by, this one: its dependencies, its "
    "dependents, and any task touching the same files, surface or goal.",
    "Refuse this task when another task already provides what it builds, duplicates it, or "
    "contradicts it",
    "Read the user's words and the manager's guidance from the description",
    "A defect wholly inside another task is that task's, not this one's",
)

#: Each plan's nodes, by what it depends on; `base` is settled `done`.
DEPENDS = {"base": None, "route": "base", "docs": "route", "probe": "route"}
OPEN = ("route", "docs", "probe")

#: The `onetaskgraph` verbs `just review-plan` called, each as often, over a four-task plan with
#: one task `done` and no board copy, as it was first reviewed — measured on the review as it
#: stood before its judges were named the plan, and unchanged by naming them.
REVIEW_VERBS = Counter(
    {
        "project show": 2,
        "task list": 2,
        "project graph": 1,
        "project attestation check": 2,
        "task attest": 3,
        "project attest": 1,
    }
)

#: The text only the hook document's composed task carries.
HOOK_MARKER = "HOOK-EDIT: the docs page also lists the probe."


def _sh(bench_: Bench, script: str) -> str:
    done = run(bench_, "bash", "-c", f"set -euo pipefail; {script}", seconds=180)
    assert done.returncode == 0, f"{script}\n{done.stdout}{done.stderr}"
    return done.stdout


def _what(node: str) -> str:
    return f"Build the {node} part of the route (WHAT-{node})."


def _task_line(plan: str, node: str) -> str:
    """A bash line creating ``node`` in ``plan`` from `plan-task`, its id echoed to a file."""
    after = DEPENDS[node]
    depends = f' --depends-on "$(cat .rv-{after}.id)"' if after else ""
    return (
        f"{RESOLVE} plan-task --json | {STORE} task create authoring --project {plan} "
        f"--title {shlex.quote('feat: ' + node)} --template-loader - {plan_words.task_flags()} "
        f"--var {shlex.quote('what=' + _what(node))} --var 'why=Operators need it.' "
        f"--var 'acceptance_criteria=[\"A request-level test drives {node} end to end.\"]' "
        f"--metadata 'onepipeline.id=\"{node}\"' --metadata 'onepipeline.persona=\"engineer\"' "
        f"--metadata 'orchestrator.unit=\"API\"'{depends} --no-interactive --json "
        f"| jq -r '.items[0].id' > .rv-{node}.id"
    )


def _four_tasks(plan: str) -> list[str]:
    """Bash lines adding the four tasks to ``plan`` and settling `base` `done`."""
    return [
        *(_task_line(plan, node) for node in DEPENDS),
        f'{STORE} task update "$(cat .rv-base.id)" --status done --no-interactive >/dev/null',
        "rm -f " + " ".join(f".rv-{node}.id" for node in DEPENDS),
    ]


def _listed(bench_: Bench, plan: str) -> list[dict[str, Any]]:
    answered = store_json(
        bench_, "task", "list", "--source", plan.split(":", 1)[0], "--project", plan, "--all"
    )
    items = answered["items"]
    assert isinstance(items, list), answered
    return items


def _by_node(bench_: Bench, plan: str) -> dict[str, dict[str, Any]]:
    return {str(one["item"]["metadata"]["onepipeline.id"]): one for one in _listed(bench_, plan)}


def _edge_set(edges: object) -> set[tuple[str, str]]:
    assert isinstance(edges, list), edges
    return {(str(edge["from"]), str(edge["to"])) for edge in edges}


def _edges(bench_: Bench, plan: str) -> set[tuple[str, str]]:
    graph = store_json(bench_, "project", "graph", plan, "--format", "json", "--complete")
    return _edge_set(graph["edges"])


def _front(text: str) -> tuple[dict[str, Any], str]:
    """A laid-out record's front matter and body."""
    assert text.startswith("---\n"), text[:200]
    head, body = text[4:].split("\n---\n", 1)
    front = json.loads(head)
    assert isinstance(front, dict), head
    return front, body


def _composed(task: dict[str, Any], edges: set[tuple[str, str]]) -> str:
    """The record a review lays ``task`` out as: its title, `depends_on` from the store's own
    graph and metadata less what a run writes, over its body."""
    left_out = {*engine_writeback_keys.run_written_keys(), "onetaskgraph.attestations"}
    item = task["item"]
    front = {
        "title": item["title"],
        "depends_on": sorted(source for source, target in edges if target == task["id"]),
        "metadata": {key: value for key, value in item["metadata"].items() if key not in left_out},
    }
    head = json.dumps(front, separators=(",", ":"), ensure_ascii=False)
    # The review writes each record through a command substitution, which drops every
    # trailing newline of its body, and then ends the file with one.
    body = str(item.get("content") or "").rstrip("\n")
    return f"---\n{head}\n---\n{body}\n"


def _reviewer_turns(inputs: list[JudgeInput]) -> list[JudgeInput]:
    return [
        entry
        for entry in inputs
        if not entry["llmlint"]
        and not entry["refused"]
        and entry["argv"][:1] == ["exec"]
        and REVIEW_FRAMING in str(entry["prompt"])
    ]


def _turn_of(turns: list[JudgeInput], node: str) -> JudgeInput:
    found = [turn for turn in turns if f"WHAT-{node})" in str(turn["prompt"])]
    assert len(found) == 1, [str(turn["prompt"])[-400:] for turn in turns]
    return found[0]


def _project_turn(turns: list[JudgeInput]) -> JudgeInput:
    found = [turn for turn in turns if "WHAT-" not in str(turn["prompt"])]
    assert len(found) == 1, [str(turn["prompt"])[-400:] for turn in turns]
    return found[0]


class Named(NamedTuple):
    """What one per-task judge turn was named, sorted into the plan's parts."""

    #: Each named task file under `tasks/`, by the node its content is.
    tasks: dict[str, str]
    #: Each file of the named `delivered/`, by node.
    delivered: dict[str, str]
    description: str
    graph: str
    named: list[str]


def _node_of(text: str) -> str:
    title = str(_front(text)[0]["title"])
    return title.removeprefix("feat: ")


def _named(turn: JudgeInput) -> Named:
    named = turn["named"]
    files = turn["artifacts"]
    tasks = {
        _node_of(files[path]): files[path]
        for path in named
        if Path(path).parent.name == "tasks" and path in files
    }
    directories = [path for path in named if Path(path).name == "delivered"]
    assert len(directories) == 1, named
    delivered = {
        _node_of(text): text
        for path, text in files.items()
        if Path(path).parent == Path(directories[0])
    }
    descriptions = [path for path in named if Path(path).parent.name == "projects"]
    graphs = [path for path in named if Path(path).name == "graph.json"]
    assert len(descriptions) == 1 and len(graphs) == 1, named
    return Named(tasks, delivered, files[descriptions[0]], files[graphs[0]], named)


def _assert_named_the_plan(
    turn: JudgeInput,
    judged: str,
    tasks: dict[str, dict[str, Any]],
    edges: set[tuple[str, str]],
    plan: str,
    *,
    others: tuple[str, ...],
    exact: bool = True,
) -> None:
    """``turn``, judging ``judged``, was named every other open task, the delivered task, the
    description and the graph, each holding its record's content as the turn ran."""
    named = _named(turn)
    assert sorted(named.tasks) == sorted(others), named.named
    assert judged not in named.tasks, named.named
    assert sorted(named.delivered) == ["base"], named.named
    for node, text in {**named.tasks, **named.delivered}.items():
        if exact:
            assert text == _composed(tasks[node], edges), text
        else:
            front, body = _front(text)
            expected, expected_body = _front(_composed(tasks[node], edges))
            assert (front["title"], front["depends_on"]) == (
                expected["title"],
                expected["depends_on"],
            ), front
            assert body == expected_body, body
    front, _ = _front(named.description)
    assert front["id"] == plan, front
    assert sorted(str(one["id"]) for one in front["tasks"]) == sorted(
        str(one["id"]) for one in tasks.values()
    ), front
    graph = json.loads(named.graph)
    assert graph["project"] == plan, graph
    assert _edge_set(graph["edges"]) == edges, graph
    framing = str(turn["prompt"])
    missing = [phrase for phrase in TASK_FRAMING if phrase not in framing]
    assert not missing, missing


class Traced(NamedTuple):
    ran: subprocess.CompletedProcess[str]
    verbs: Counter[str]
    turns: list[JudgeInput]


class Sequence(NamedTuple):
    bench: Bench
    flow_plan: str
    planned: subprocess.CompletedProcess[str]
    flow_turns: list[JudgeInput]
    flow_tasks: dict[str, dict[str, Any]]
    flow_edges: set[tuple[str, str]]
    plan: str
    first: Traced
    tasks: dict[str, dict[str, Any]]
    edges: set[tuple[str, str]]
    states_between: dict[str, str]
    second: Traced
    changed_tasks: dict[str, dict[str, Any]]
    states_after: dict[str, str]
    hooked: subprocess.CompletedProcess[str]
    hook_turns: list[JudgeInput]
    hook_tasks: dict[str, dict[str, Any]]
    unreadable: subprocess.CompletedProcess[str]
    unreadable_inputs: int


def _traced_store(bench_: Bench) -> None:
    """Replace the bench copy's `onetaskgraph` link with the real binary behind a trace."""
    link = bench_.checkout / STORE
    link.unlink()
    link.write_text(
        "#!/bin/sh\n"
        f'[ -z "${{{STORE_TRACE_ENV}:-}}" ] || printf \'%s\\n\' "$*" >>"${STORE_TRACE_ENV}"\n'
        f'exec {shlex.quote(str(REPO_ROOT / STORE))} "$@"\n',
        encoding="utf-8",
    )
    link.chmod(0o755)


def _verb(line: str) -> str:
    words = []
    for word in line.split():
        if word.startswith("-") or ":" in word:
            break
        words.append(word)
    return " ".join(words)


def _review(bench_: Bench, plan: str, trace: Path) -> Traced:
    before = len(judge_inputs(bench_))
    traced = bench_._replace(environment={**bench_.environment, STORE_TRACE_ENV: str(trace)})
    trace.write_text("", encoding="utf-8")
    ran = just(traced, "review-plan", plan, BOARD)
    verbs = Counter(_verb(line) for line in trace.read_text(encoding="utf-8").splitlines())
    return Traced(ran, verbs, _reviewer_turns(judge_inputs(bench_)[before:]))


def _states(bench_: Bench, plan: str) -> dict[str, str]:
    bar = run(
        bench_,
        ".venv/bin/oneagentgraph",
        *("run", "graphs/planner.yaml", "--judge-only", "--member", "worker", "--bar-fingerprint"),
    )
    assert bar.returncode == 0, bar.stdout + bar.stderr
    checked = store_json(
        bench_,
        *("project", "attestation", "check", plan, "--kind", "plan-review", "--tasks"),
        *("--bar", bar.stdout.strip()),
    )
    listed = checked["tasks"]
    assert isinstance(listed, list), checked
    by_id = {str(one["id"]): str(one["state"]) for one in listed}
    nodes = _by_node(bench_, plan)
    return {node: by_id[str(task["id"])] for node, task in nodes.items()}


def _hook(bench_: Bench, plan: str, body: str) -> subprocess.CompletedProcess[str]:
    """The script as the engine runs it as `plan_edit_hook`: the documented document on stdin."""
    document = {
        "schema_version": 1,
        "run": "review-opens-the-plan",
        "plan": plan,
        "op": "amend",
        "node": {
            "id": "docs",
            "kind": "agent",
            "persona": "engineer",
            "agent_graph": None,
            "repo": None,
            "deps": ["route"],
        },
        "task": {"title": "feat: docs", "body": body},
    }
    return run(bench_, "scripts/review-plan-item.sh", input_text=json.dumps(document), seconds=600)


@pytest.fixture(scope="module")
def sequence(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Sequence]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("review-opens-the-plan")
    bench_ = bench(tmp, oneharness_bin, "e2e-review-opens-the-plan")
    _traced_store(bench_)

    # The planning flow, its draft writing the four-task plan.
    flow_native = f"plan-rv-flow-{os.getpid()}"
    flow_plan = f"authoring:{flow_native}"
    drafting(bench_, flow_native)
    flow_words = words_record(bench_, flow_native)
    mark(
        bench_,
        DRAFT_MARKER,
        *draft_words_commands(flow_native, flow_words),
        plan_commands(flow_native, flow_words)[0],
        *_four_tasks(flow_plan),
    )
    before = len(judge_inputs(bench_))
    planned = just(bench_, "plan", brief(bench_, flow_native), BOARD)
    flow_turns = _reviewer_turns(judge_inputs(bench_)[before:])
    flow_tasks = _by_node(bench_, flow_plan)
    flow_edges = _edges(bench_, flow_plan)

    # `just review-plan` over a second plan, then again after one open task changes.
    native = f"plan-rv-{os.getpid()}"
    plan = f"authoring:{native}"
    words = words_record(bench_, native)
    claimed = fixed_words_commands(words, bench_.environment["CLAUDE_CODE_SESSION_ID"])
    for line in [*claimed, plan_commands(native, words)[0]]:
        _sh(bench_, line)
    for line in _four_tasks(plan):
        _sh(bench_, line)
    first = _review(bench_, plan, tmp / "store-first.trace")
    tasks = _by_node(bench_, plan)
    edges = _edges(bench_, plan)
    states_between = _states(bench_, plan)
    _sh(
        bench_,
        f"{RESOLVE} plan-task --json | {STORE} task render {tasks['docs']['id']} "
        "--template-loader - --var 'acceptance_criteria=[\"A request-level test reads the "
        "docs page and finds the route.\"]' --no-interactive >/dev/null",
    )
    changed_tasks = _by_node(bench_, plan)
    second = _review(bench_, plan, tmp / "store-second.trace")
    states_after = _states(bench_, plan)

    # The plan-edit hook over the same plan, then over one the store cannot read.
    before = len(judge_inputs(bench_))
    hooked = _hook(bench_, plan, f"## What\n\n{HOOK_MARKER}\n")
    hook_turns = _reviewer_turns(judge_inputs(bench_)[before:])
    hook_tasks = _by_node(bench_, plan)
    before = len(judge_inputs(bench_))
    unreadable = _hook(bench_, f"authoring:{native}-no-such-plan", f"## What\n\n{HOOK_MARKER}\n")
    unreadable_inputs = len(judge_inputs(bench_)) - before
    yield Sequence(
        bench_,
        flow_plan,
        planned,
        flow_turns,
        flow_tasks,
        flow_edges,
        plan,
        first,
        tasks,
        edges,
        states_between,
        second,
        changed_tasks,
        states_after,
        hooked,
        hook_turns,
        hook_tasks,
        unreadable,
        unreadable_inputs,
    )
    for one in runs_of(bench_):
        if not one.startswith("."):
            just(bench_, "stop", one, seconds=120)


def test_the_planning_flows_review_names_each_task_judge_the_rest_of_the_plan(
    sequence: Sequence,
) -> None:
    assert sequence.flow_turns, sequence.planned.stdout + sequence.planned.stderr
    for node in OPEN:
        _assert_named_the_plan(
            _turn_of(sequence.flow_turns, node),
            node,
            sequence.flow_tasks,
            sequence.flow_edges,
            sequence.flow_plan,
            others=tuple(one for one in OPEN if one != node),
            # The flow's `copy` step links each record to its board copy after the review.
            exact=False,
        )
    assert not [turn for turn in sequence.flow_turns if "WHAT-base)" in str(turn["prompt"])]


def test_the_description_judge_is_named_what_it_always_was(sequence: Sequence) -> None:
    for turns in (sequence.flow_turns, sequence.first.turns):
        named = _project_turn(turns)["named"]
        assert [Path(path).name for path in named] == ["tasks", "delivered"], named
        prompt = str(_project_turn(turns)["prompt"])
        assert not [phrase for phrase in TASK_FRAMING if phrase in prompt], prompt[:600]


def test_review_plan_names_each_task_judge_the_rest_of_the_plan(sequence: Sequence) -> None:
    first = sequence.first
    assert first.ran.returncode == 0, first.ran.stdout + first.ran.stderr
    assert len(first.turns) == len(OPEN) + 1, [str(turn["prompt"])[-300:] for turn in first.turns]
    for node in OPEN:
        _assert_named_the_plan(
            _turn_of(first.turns, node),
            node,
            sequence.tasks,
            sequence.edges,
            sequence.plan,
            others=tuple(one for one in OPEN if one != node),
        )


def test_review_plan_calls_the_plan_store_no_more_than_it_did(sequence: Sequence) -> None:
    assert sequence.first.verbs == REVIEW_VERBS, sequence.first.verbs


def test_a_changed_task_alone_is_judged_again_with_the_unchanged_ones_named(
    sequence: Sequence,
) -> None:
    assert sequence.states_between == {**dict.fromkeys(OPEN, "valid"), "base": "absent"}
    second = sequence.second
    assert second.ran.returncode == 0, second.ran.stdout + second.ran.stderr
    judged = [turn for turn in second.turns if "WHAT-" in str(turn["prompt"])]
    assert len(judged) == 1, [str(turn["prompt"])[-300:] for turn in judged]
    _assert_named_the_plan(
        _turn_of(judged, "docs"),
        "docs",
        sequence.changed_tasks,
        sequence.edges,
        sequence.plan,
        others=("route", "probe"),
    )
    assert sequence.states_after == sequence.states_between


def test_the_hook_names_its_judge_the_stored_plan_and_judges_the_edit_in_its_place(
    sequence: Sequence,
) -> None:
    hooked = sequence.hooked
    assert hooked.returncode == 0, hooked.stdout + hooked.stderr
    assert len(sequence.hook_turns) == 1, sequence.hook_turns
    turn = sequence.hook_turns[0]
    prompt = str(turn["prompt"])
    assert HOOK_MARKER in prompt, prompt[-600:]
    assert "WHAT-docs)" not in prompt, prompt[-600:]
    _assert_named_the_plan(
        turn,
        "docs",
        sequence.hook_tasks,
        sequence.edges,
        sequence.plan,
        others=("route", "probe"),
    )
    assert not [text for text in turn["artifacts"].values() if "WHAT-docs)" in text]


def test_a_hook_naming_a_plan_the_store_cannot_read_judges_nothing(sequence: Sequence) -> None:
    unreadable = sequence.unreadable
    assert unreadable.returncode == 2, unreadable.stdout + unreadable.stderr
    assert "nothing was judged" in unreadable.stderr, unreadable.stderr
    assert sequence.unreadable_inputs == 0
