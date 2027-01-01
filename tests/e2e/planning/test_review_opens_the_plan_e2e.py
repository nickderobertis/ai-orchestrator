"""`just review-plan` judges what is unreviewed through the engine, each task beside its plan.

One sequence on one bench (`planning_bench`), over plans of four tasks — `base`, settled
`done`, then `route` on it, and `docs` and `probe` on `route` — rendered from this host's own
templates. Only the paid model is doubled: `judging_codex.py` records every judge input, and
for a reviewer turn reads each artifact its prompt names, while the turn runs, because the
hook removes what it laid out when it ends. Everything above it is real: the recipes, the
installed engine's `onepipeline plan review`, this host's plan-edit hook, the plan store,
`oneagentgraph`, onejudge and llmlint.

* **The planning flow's `review` step.** `just plan` drafts that plan; each of its per-task
  judge turns is named the other open tasks (never the one it judges), the delivered task, the
  description and the graph, each holding that record's content, and the description's turn
  is named the `tasks/` and `delivered/` it always was.
* **`just review-plan`.** The same over a second plan, which also holds a fifth task, `gone`,
  withdrawn (`cancelled`), and whose `probe` holds its own amendment. Exactly the three open
  tasks are judged, then the description, and each pass is attested; `gone` is judged by
  nothing and laid out for no judge; `probe`'s amendment is rendered after its body; and the
  review reads the plan from the engine's hook document, calling the plan store for nothing
  but the refresh's `project show`. Then one open task changes and the plan is reviewed
  again: the unchanged tasks keep their attestations and get no judge turn, and the changed
  one is judged with them named.
* **A board copy's amendment.** The plan is copied to the bench's board, the board copy of
  `route` is amended, and `route` is edited: the review run for that board judges `route` —
  whose own amendment is `null` — with its board copy's amendment after its body.
* **An empty amendment of the task's own.** The engine refuses a plan whose `route` holds an
  empty `onepipeline.amendment`, before any judge, so the hook is offered `route` directly
  with a document of the engine's shape, its board copy still amended: given `""` it renders
  no amendment and never reads the board copy; given `null` it reads and renders the copy's.
* **The exits.** A task the judge refuses exits 1, its refusal naming the task and the
  finding, nothing attested for it and the description not judged; a judge that cannot judge
  exits 2, attesting nothing; once it can, the review exits 0.
* **The code the plan changes.** The second plan's tasks name two repositories registered in
  the journey's own `onevcs` registry — `route` and `docs` one, the delivered `base`, which no
  judge reviews, the other — and `probe` none. Every judge `just review-plan` runs, of a task
  and of the description, is named the `publication_checkout` `onevcs resolve` answers for
  each, beside the plan's own files, and told they are the current code of the repositories
  the plan changes, to open. A third plan, whose `route` names a repository the registry does
  not hold, exits 2 naming it, judging and attesting nothing, and so does it once `route`
  names a registered repository whose checkout cannot be read.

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
from judging_codex import DOWN_ENV, REFUSES_ENV, JudgeInput
from planning_bench import (
    BOARD,
    REVIEW_FRAMING,
    Bench,
    Code,
    bench,
    code,
    judge_inputs,
    just,
    mark,
    run,
    runs_of,
    store_json,
)

from orchestrator.root import REPO_ROOT

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("review-plan")]

STORE = "node_modules/.bin/onetaskgraph"
#: One record as the store's `--json` listing parses: its shape is onetaskgraph's to declare,
#: and these tests read a few keys of it, so `Any` stands at that deserialization boundary.
StoreRecord = dict[str, Any]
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
#: The two repositories the second plan changes, and which of them each node names: the
#: delivered `base` alone names `ELSEWHERE`, and `probe` and `gone` name none.
CHANGED, ELSEWHERE = "code-changed", "code-elsewhere"
#: A third registered repository, whose checkout the journey makes unreadable.
UNREADABLE = "code-unreadable"
REPOS = {"base": ELSEWHERE, "route": CHANGED, "docs": CHANGED}
#: What the hook tells every judge of the checkouts it is named.
CODE_FRAMING = "are the current code of the repositories this plan changes"
OPEN = ("route", "docs", "probe")
#: The withdrawn task the second plan also holds, which nothing judges or lays out.
GONE = "gone"

#: The `onetaskgraph` verbs `just review-plan` calls over a plan with no board copy: the
#: refresh's one `project show`, and nothing from the review, whose hook reads the plan from
#: the engine's document.
REVIEW_VERBS = Counter({"project show": 1})

#: The amendment `probe` holds itself, and the one the board copy of `route` holds.
OWN_AMENDMENT = "OWN-AMENDMENT: the probe also answers HEAD requests."
BOARD_AMENDMENT = "BOARD-AMENDMENT: the route also answers on the admin listener."
#: The heading the hook renders an amendment under, after the task's body.
AMENDMENT_HEADING = "## Amendment: criteria the run added to this task by a live edit"
#: The text the doubled checklist judge refuses wherever a judged task carries it, and the
#: rule it refuses it under.
REFUSED_TEXT = "Run the exact command `just gate` before reporting."
REFUSED_RULE = "plan_criteria_state_properties"


def _sh(bench_: Bench, script: str) -> str:
    done = run(bench_, "bash", "-c", f"set -euo pipefail; {script}", seconds=180)
    assert done.returncode == 0, f"{script}\n{done.stdout}{done.stderr}"
    return done.stdout


def _what(node: str) -> str:
    return f"Build the {node} part of the route (WHAT-{node})."


def _task_line(plan: str, node: str, repo: str | None = None) -> str:
    """A bash line creating ``node`` in ``plan`` from `plan-task`, its id echoed to a file,
    naming ``repo`` as its repository when one is given."""
    after = DEPENDS.get(node, "route")
    depends = f' --depends-on "$(cat .rv-{after}.id)"' if after else ""
    if repo is not None:
        depends += f" --metadata {shlex.quote('onepipeline.repo=' + json.dumps(repo))}"
    return (
        f"{RESOLVE} plan-task --json | {STORE} task create authoring --project {plan} "
        f"--title {shlex.quote('feat: ' + node)} --template-loader - {plan_words.task_flags()} "
        f"--var {shlex.quote('what=' + _what(node))} --var 'why=Operators need it.' "
        f"--var 'acceptance_criteria=[\"A request-level test drives {node} end to end.\"]' "
        f"--metadata 'onepipeline.id=\"{node}\"' --metadata 'onepipeline.persona=\"engineer\"' "
        f"--metadata 'orchestrator.unit=\"API\"'{depends} --no-interactive --json "
        f"| jq -r '.items[0].id' > .rv-{node}.id"
    )


def _four_tasks(
    plan: str, *, withdrawn: bool = False, repos: dict[str, str] | None = None
) -> list[str]:
    """Bash lines adding the four tasks to ``plan`` and settling `base` `done`; ``withdrawn``
    adds `gone` too, on `route`, withdrawn; ``repos`` names each node's repository."""
    nodes = [*DEPENDS, *([GONE] if withdrawn else [])]
    return [
        *(_task_line(plan, node, (repos or {}).get(node)) for node in nodes),
        f'{STORE} task update "$(cat .rv-base.id)" --status done --no-interactive >/dev/null',
        *(
            [f'{STORE} task update "$(cat .rv-{GONE}.id)" --status cancelled --no-interactive']
            if withdrawn
            else []
        ),
        "rm -f " + " ".join(f".rv-{node}.id" for node in nodes),
    ]


def _listed(bench_: Bench, plan: str) -> list[dict[str, Any]]:
    answered = store_json(
        bench_, "task", "list", "--source", plan.split(":", 1)[0], "--project", plan, "--all"
    )
    items = answered["items"]
    assert isinstance(items, list), answered
    return items


def _by_node(bench_: Bench, plan: str, *, withdrawn: bool = False) -> dict[str, dict[str, Any]]:
    """Each task of ``plan`` by node; a withdrawn one only when ``withdrawn`` asks for it."""
    return {
        str(one["item"]["metadata"]["onepipeline.id"]): one
        for one in _listed(bench_, plan)
        if withdrawn or one["item"]["status"]["category"] != "cancelled"
    }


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
    project_between: str
    second: Traced
    changed_tasks: dict[str, dict[str, Any]]
    states_after: dict[str, str]
    board: Traced
    #: The engine's review over `route` holding an empty amendment of its own.
    empty_refused: Traced
    #: The hook offered `route` with its own amendment `""`, then `null`, its board copy
    #: holding `BOARD_AMENDMENT` both times.
    hooked_empty: Traced
    hooked_null: Traced
    refused: Traced
    refused_states: dict[str, str]
    down: Traced
    down_states: dict[str, str]
    recovered: Traced
    recovered_states: dict[str, str]
    code: Code
    #: `just review-plan` over a third plan whose `route` names an unregistered repository.
    unregistered: str
    unresolved: Traced
    unresolved_states: dict[str, str]
    #: The same plan once its `route` names a registered repository whose checkout cannot be
    #: read.
    unreadable: Traced
    unreadable_states: dict[str, str]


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


def _review(
    bench_: Bench, plan: str, trace: Path, *, records_only: str = "", **environment: str
) -> Traced:
    """`just review-plan`, or with ``records_only`` `just review-plan-records`, for the board."""
    before = len(judge_inputs(bench_))
    traced = bench_._replace(
        environment={**bench_.environment, STORE_TRACE_ENV: str(trace), **environment}
    )
    trace.write_text("", encoding="utf-8")
    recipe = "review-plan-records" if records_only else "review-plan"
    ran = just(traced, recipe, plan, BOARD)
    verbs = Counter(_verb(line) for line in trace.read_text(encoding="utf-8").splitlines())
    return Traced(ran, verbs, _reviewer_turns(judge_inputs(bench_)[before:]))


# llmlint: ignore-block[tests_mirror_real_usage] The hook's own amendment precedence is a
# branch the engine never reaches: the installed engine refuses a plan holding an empty
# amendment before offering any record, which
# `test_the_engine_refuses_an_empty_amendment_before_any_judge` holds, so the one way to drive
# it is to hand the real hook a document of the engine's documented shape, as
# `test_live_correction_e2e.py` does for the hook's shape check. The hook, the plan store it
# reads the board copy through and the judges are real; the user asked for this case here.
def _hooked(bench_: Bench, plan: str, node: str, amendment: str | None, trace: Path) -> Traced:
    """This host's hook offered ``node`` of ``plan`` for review, as the engine's `plan review`
    offers a record, its own amendment given as ``amendment``, for the board destination."""
    left_out = {*engine_writeback_keys.run_written_keys(), "onetaskgraph.attestations"}
    tasks = _by_node(bench_, plan)
    edges = {
        edge for edge in _edges(bench_, plan) if set(edge) <= {t["id"] for t in tasks.values()}
    }
    shown = store_json(bench_, "project", "show", plan)["items"]
    assert isinstance(shown, list) and len(shown) == 1, shown
    project: StoreRecord = shown[0]

    def record(one: StoreRecord) -> dict[str, object]:
        return {
            "id": one["id"],
            "title": one["item"]["title"],
            "body": str(one["item"].get("content") or ""),
            "metadata": {k: v for k, v in one["item"]["metadata"].items() if k not in left_out},
        }

    context_tasks = [
        {
            **record(one),
            "node": name,
            "status": "done" if one["item"]["status"]["category"] == "done" else "open",
            "depends_on": sorted(source for source, target in edges if target == one["id"]),
            "amendment": amendment if name == node else None,
        }
        for name, one in tasks.items()
    ]
    document = {
        "schema_version": 1,
        "run": None,
        "plan": plan,
        "op": "review",
        "node": {"id": node, "deps": []},
        "record": {"kind": "task", "id": tasks[node]["id"]},
        "task": {"title": tasks[node]["item"]["title"], "body": record(tasks[node])["body"]},
        "context": {
            "project": record(project),
            "tasks": context_tasks,
            "edges": [{"from": source, "to": target} for source, target in sorted(edges)],
        },
    }
    before = len(judge_inputs(bench_))
    trace.write_text("", encoding="utf-8")
    environment = {
        **bench_.environment,
        STORE_TRACE_ENV: str(trace),
        "ORCHESTRATOR_REVIEW_DESTINATION": BOARD,
    }
    ran = run(
        bench_._replace(environment=environment),
        "scripts/review-plan-item.sh",
        input_text=json.dumps(document),
        seconds=600,
    )
    verbs = Counter(_verb(line) for line in trace.read_text(encoding="utf-8").splitlines())
    return Traced(ran, verbs, _reviewer_turns(judge_inputs(bench_)[before:]))


# llmlint: ignore-end[tests_mirror_real_usage]


def _bar(bench_: Bench) -> str:
    bar = run(
        bench_,
        ".venv/bin/oneagentgraph",
        *(
            "run",
            "graphs/planner.yaml",
            "--judge-only",
            "--member",
            "worker",
            "--persona",
            "graphs/../personas/planner.yaml",
            "--bar-fingerprint",
        ),
    )
    assert bar.returncode == 0, bar.stdout + bar.stderr
    return bar.stdout.strip()


def _states(bench_: Bench, plan: str) -> dict[str, str]:
    """Each task's `plan-review` state by node, and the description's as `project`."""
    bar = _bar(bench_)
    checked = store_json(
        bench_,
        *("project", "attestation", "check", plan, "--kind", "plan-review", "--tasks"),
        *("--bar", bar),
    )
    listed = checked["tasks"]
    assert isinstance(listed, list), checked
    by_id = {str(one["id"]): str(one["state"]) for one in listed}
    nodes = _by_node(bench_, plan, withdrawn=True)
    project = store_json(
        bench_, *("project", "attestation", "check", plan, "--kind", "plan-review", "--bar", bar)
    )
    return {
        **{node: by_id[str(task["id"])] for node, task in nodes.items()},
        "project": str(project["state"]),
    }


def _rerender(bench_: Bench, task: StoreRecord, criterion: str) -> None:
    """Regenerate ``task`` from `plan-task` with ``criterion`` as its one acceptance criterion."""
    _sh(
        bench_,
        f"{RESOLVE} plan-task --json | {STORE} task render {task['id']} "
        "--template-loader - "
        f"--var {shlex.quote('acceptance_criteria=' + json.dumps([criterion]))} "
        "--no-interactive >/dev/null",
    )


def _amend(bench_: Bench, task_id: str, text: str) -> None:
    _sh(
        bench_,
        f"{STORE} task update {task_id} "
        f"--metadata {shlex.quote('onepipeline.amendment=' + json.dumps(text))} "
        "--no-interactive >/dev/null",
    )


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
    # The repositories the second plan changes, in the registry every later step reads.
    code_ = code(bench_, CHANGED, ELSEWHERE, UNREADABLE)
    bench_ = code_.bench

    # `just review-plan` over a second plan, holding a withdrawn task and an amended one, then
    # again after one open task changes.
    native = f"plan-rv-{os.getpid()}"
    plan = f"authoring:{native}"
    words = words_record(bench_, native)
    claimed = fixed_words_commands(words, bench_.environment["CLAUDE_CODE_SESSION_ID"])
    for line in [*claimed, plan_commands(native, words)[0]]:
        _sh(bench_, line)
    repos = {node: code_.names[name] for node, name in REPOS.items()}
    for line in _four_tasks(plan, withdrawn=True, repos=repos):
        _sh(bench_, line)
    _amend(bench_, str(_by_node(bench_, plan)["probe"]["id"]), OWN_AMENDMENT)
    first = _review(bench_, plan, tmp / "store-first.trace")
    tasks = _by_node(bench_, plan)
    # The engine's hook document omits a withdrawn task and every edge touching it.
    live = {str(task["id"]) for task in tasks.values()}
    edges = {edge for edge in _edges(bench_, plan) if set(edge) <= live}
    states_between = _states(bench_, plan)
    project_between = states_between.pop("project")
    _rerender(bench_, tasks["docs"], "A request-level test reads the docs page and finds the route")
    changed_tasks = _by_node(bench_, plan)
    second = _review(bench_, plan, tmp / "store-second.trace")
    states_after = _states(bench_, plan)
    states_after.pop("project")

    # The board copy of `route` amended, and `route` edited: reviewed for that board.
    copied = just(bench_, "copy-plan", plan, BOARD)
    assert copied.returncode == 0, copied.stdout + copied.stderr
    route = _by_node(bench_, plan)["route"]
    _amend(bench_, str(route["item"]["metadata"]["onetaskgraph.copies"][BOARD]), BOARD_AMENDMENT)
    _rerender(bench_, route, "A request-level test drives the route on both listeners.")
    board = _review(bench_, plan, tmp / "store-board.trace")

    # An empty amendment of `route`'s own, beside its board copy's. The engine refuses the
    # plan holding it before offering any record, and `just review-plan`'s refresh strips the
    # key from the authoring copy, so the hook's own precedence is driven directly, with a
    # document of the engine's shape: `""` binds, and only `null` reads the board copy.
    route = _by_node(bench_, plan)["route"]
    _amend(bench_, str(route["id"]), "")
    empty_refused = _review(bench_, plan, tmp / "store-empty.trace", records_only="1")
    _sh(
        bench_,
        f"{STORE} task update {route['id']} --metadata onepipeline.amendment=null "
        "--no-interactive >/dev/null",
    )
    _rerender(bench_, route, "A request-level test drives the route on its one listener.")
    # llmlint: ignore-block[tests_mirror_real_usage] As at `_hooked`: the engine refuses the
    # empty amendment above, so its precedence is driven at the hook's own boundary.
    hooked_empty = _hooked(bench_, plan, "route", "", tmp / "store-hooked-empty.trace")
    hooked_null = _hooked(bench_, plan, "route", None, tmp / "store-hooked-null.trace")
    # llmlint: ignore-end[tests_mirror_real_usage]

    # A refusal, a judge that cannot judge, and the same review once it can.
    _rerender(bench_, _by_node(bench_, plan)["docs"], REFUSED_TEXT)
    refusing = {REFUSES_ENV: json.dumps({REFUSED_RULE: REFUSED_TEXT})}
    refused = _review(bench_, plan, tmp / "store-refused.trace", **refusing)
    refused_states = _states(bench_, plan)
    down_file = tmp / "judge-down"
    down_file.write_text("down\n", encoding="utf-8")
    down = _review(bench_, plan, tmp / "store-down.trace", **{DOWN_ENV: str(down_file)})
    down_states = _states(bench_, plan)
    down_file.unlink()
    recovered = _review(bench_, plan, tmp / "store-recovered.trace")
    recovered_states = _states(bench_, plan)

    # A third plan, its `route` naming a repository the registry does not hold.
    unregistered = str(tmp / "unregistered")
    third_native = f"plan-rv-unregistered-{os.getpid()}"
    third = f"authoring:{third_native}"
    third_words = words_record(bench_, third_native)
    for line in [
        *fixed_words_commands(third_words, bench_.environment["CLAUDE_CODE_SESSION_ID"]),
        plan_commands(third_native, third_words)[0],
        *_four_tasks(third, repos={**repos, "route": unregistered}),
    ]:
        _sh(bench_, line)
    unresolved = _review(bench_, third, tmp / "store-unresolved.trace")
    unresolved_states = _states(bench_, third)
    third_route = str(_by_node(bench_, third)["route"]["id"])
    named_unreadable = json.dumps(code_.names[UNREADABLE])
    _sh(
        bench_,
        f"{STORE} task update {third_route} "
        f"--metadata {shlex.quote('onepipeline.repo=' + named_unreadable)} "
        "--no-interactive >/dev/null",
    )
    hidden = Path(code_.checkouts[UNREADABLE])
    hidden.chmod(0)
    try:
        unreadable = _review(bench_, third, tmp / "store-unreadable.trace")
    finally:
        hidden.chmod(0o755)
    unreadable_states = _states(bench_, third)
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
        project_between,
        second,
        changed_tasks,
        states_after,
        board,
        empty_refused,
        hooked_empty,
        hooked_null,
        refused,
        refused_states,
        down,
        down_states,
        recovered,
        recovered_states,
        code_,
        unregistered,
        unresolved,
        unresolved_states,
        unreadable,
        unreadable_states,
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
    # The flow's plan names no repository, so its description judge is named no code; the
    # second plan's is named the plan's two checkouts after what it always was.
    code_ = sequence.code.checkouts
    for turns, also in (
        (sequence.flow_turns, []),
        (sequence.first.turns, sorted([code_[CHANGED], code_[ELSEWHERE]])),
    ):
        named = _project_turn(turns)["named"]
        assert named[:2] == [path for path in named if Path(path).name in ("tasks", "delivered")], (
            named
        )
        assert [Path(path).name for path in named[:2]] == ["tasks", "delivered"], named
        assert named[2:] == also, named
        prompt = str(_project_turn(turns)["prompt"])
        assert not [phrase for phrase in TASK_FRAMING if phrase in prompt], prompt[:600]


def test_review_plan_judges_each_open_task_then_the_description_and_attests_each(
    sequence: Sequence,
) -> None:
    first = sequence.first
    assert first.ran.returncode == 0, first.ran.stdout + first.ran.stderr
    assert len(first.turns) == len(OPEN) + 1, [str(turn["prompt"])[-300:] for turn in first.turns]
    assert first.turns[-1] is _project_turn(first.turns), "the description is judged last"
    assert sequence.states_between == {
        **dict.fromkeys(OPEN, "valid"),
        "base": "absent",
        GONE: "absent",
    }
    assert sequence.project_between == "valid"


def test_review_plan_names_each_task_judge_the_rest_of_the_plan(sequence: Sequence) -> None:
    for node in OPEN:
        _assert_named_the_plan(
            _turn_of(sequence.first.turns, node),
            node,
            sequence.tasks,
            sequence.edges,
            sequence.plan,
            others=tuple(one for one in OPEN if one != node),
        )


def test_a_withdrawn_task_is_judged_by_nothing_and_shown_to_no_judge(sequence: Sequence) -> None:
    marker = f"WHAT-{GONE})"
    for turn in sequence.first.turns:
        assert marker not in str(turn["prompt"]), str(turn["prompt"])[-400:]
        assert not [path for path, text in turn["artifacts"].items() if marker in text]


def test_a_tasks_own_amendment_is_rendered_after_its_body(sequence: Sequence) -> None:
    prompt = str(_turn_of(sequence.first.turns, "probe")["prompt"])
    assert AMENDMENT_HEADING in prompt and OWN_AMENDMENT in prompt, prompt[-800:]
    assert (
        prompt.index("WHAT-probe)") < prompt.index(AMENDMENT_HEADING) < prompt.index(OWN_AMENDMENT)
    )
    for node in ("route", "docs"):
        assert AMENDMENT_HEADING not in str(_turn_of(sequence.first.turns, node)["prompt"])


def test_review_plan_reads_the_plan_from_the_engine_not_the_store(sequence: Sequence) -> None:
    assert sequence.first.verbs == REVIEW_VERBS, sequence.first.verbs


def test_a_changed_task_alone_is_judged_again_with_the_unchanged_ones_named(
    sequence: Sequence,
) -> None:
    second = sequence.second
    assert second.ran.returncode == 0, second.ran.stdout + second.ran.stderr
    assert len(second.turns) == 1, [str(turn["prompt"])[-300:] for turn in second.turns]
    _assert_named_the_plan(
        _turn_of(second.turns, "docs"),
        "docs",
        sequence.changed_tasks,
        sequence.edges,
        sequence.plan,
        others=("route", "probe"),
    )
    assert sequence.states_after == sequence.states_between


def test_a_board_copys_amendment_is_rendered_after_the_tasks_body(sequence: Sequence) -> None:
    board = sequence.board
    assert board.ran.returncode == 0, board.ran.stdout + board.ran.stderr
    judged = [turn for turn in board.turns if "WHAT-" in str(turn["prompt"])]
    assert len(judged) == 1, [str(turn["prompt"])[-300:] for turn in judged]
    prompt = str(_turn_of(judged, "route")["prompt"])
    assert (
        prompt.index("WHAT-route)")
        < prompt.index(AMENDMENT_HEADING)
        < prompt.index(BOARD_AMENDMENT)
    ), prompt[-800:]
    # The amendment is read through the copy link, with the plan store's `task show`.
    assert board.verbs["task show"] == 1, board.verbs


def test_the_engine_refuses_an_empty_amendment_before_any_judge(sequence: Sequence) -> None:
    refused = sequence.empty_refused
    said = refused.ran.stdout + refused.ran.stderr
    assert refused.ran.returncode == 2, said
    assert "`amendment` is present and says nothing" in said, said
    assert refused.turns == [], refused.turns


def _hooked_route(hooked: Traced) -> str:
    assert hooked.ran.returncode == 0, hooked.ran.stdout + hooked.ran.stderr
    assert len(hooked.turns) == 1, [str(turn["prompt"])[-300:] for turn in hooked.turns]
    prompt = str(_turn_of(hooked.turns, "route")["prompt"])
    assert "on its one listener" in prompt, prompt[-800:]
    return prompt


def test_a_tasks_own_empty_amendment_binds_over_its_board_copys(sequence: Sequence) -> None:
    """`""` is the task's own amendment, cleared: the board copy's is neither read nor
    rendered."""
    prompt = _hooked_route(sequence.hooked_empty)
    assert BOARD_AMENDMENT not in prompt, prompt[-800:]
    assert AMENDMENT_HEADING not in prompt, prompt[-800:]
    assert sequence.hooked_empty.verbs["task show"] == 0, sequence.hooked_empty.verbs


def test_a_task_holding_no_amendment_reads_its_board_copys(sequence: Sequence) -> None:
    """`null` is no amendment of the task's own: the board copy's is read and rendered."""
    prompt = _hooked_route(sequence.hooked_null)
    assert (
        prompt.index("WHAT-route)")
        < prompt.index(AMENDMENT_HEADING)
        < prompt.index(BOARD_AMENDMENT)
    ), prompt[-800:]
    assert sequence.hooked_null.verbs["task show"] == 1, sequence.hooked_null.verbs


def test_a_refused_task_exits_one_attesting_nothing_for_it(sequence: Sequence) -> None:
    refused = sequence.refused
    assert refused.ran.returncode == 1, refused.ran.stdout + refused.ran.stderr
    docs = str(_by_node(sequence.bench, sequence.plan)["docs"]["id"])
    assert f"refused {docs}: the plan reviewer refused 'feat: docs': " in refused.ran.stdout, (
        refused.ran.stdout
    )
    assert REFUSED_RULE in refused.ran.stdout + refused.ran.stderr
    assert sequence.refused_states["docs"] != "valid", sequence.refused_states
    assert not [turn for turn in refused.turns if "WHAT-" not in str(turn["prompt"])], (
        "the description was judged beside a refused task"
    )


def test_a_judge_that_cannot_judge_exits_two_attesting_nothing(sequence: Sequence) -> None:
    down = sequence.down
    assert down.ran.returncode == 2, down.ran.stdout + down.ran.stderr
    assert "could not judge" in down.ran.stdout + down.ran.stderr, down.ran.stdout
    assert sequence.down_states == sequence.refused_states


def test_once_the_judge_can_judge_the_review_exits_zero_with_everything_valid(
    sequence: Sequence,
) -> None:
    recovered = sequence.recovered
    assert recovered.ran.returncode == 0, recovered.ran.stdout + recovered.ran.stderr
    assert sequence.recovered_states == {
        **dict.fromkeys(OPEN, "valid"),
        "base": "absent",
        GONE: "absent",
        "project": "valid",
    }


def _assert_named_the_code(turns: list[JudgeInput], code_: Code) -> None:
    """Every judge in ``turns`` was named both checkouts the plan changes, beside the plan's
    own files, and told they are that code, to open."""
    assert turns
    expected = sorted([code_.checkouts[CHANGED], code_.checkouts[ELSEWHERE]])
    for turn in turns:
        named = turn["named"]
        assert [path for path in named if path in expected] == expected, named
        assert [path for path in named if Path(path).name in ("tasks", "delivered")], named
        prompt = str(turn["prompt"])
        assert CODE_FRAMING in prompt and "open them" in prompt, prompt[:2000]
        told = prompt.split(CODE_FRAMING, 1)[1]
        assert all(checkout in told for checkout in expected), prompt[:2000]


def test_every_judge_is_named_the_code_of_each_repository_the_plan_changes(
    sequence: Sequence,
) -> None:
    """Each task's judge and the description's, in every review that judged anything."""
    for traced in (sequence.first, sequence.second, sequence.board, sequence.recovered):
        _assert_named_the_code(traced.turns, sequence.code)
    assert _project_turn(sequence.first.turns), "the description was judged"


def test_a_plan_naming_no_repository_names_its_judges_no_code(sequence: Sequence) -> None:
    for turn in sequence.flow_turns:
        assert CODE_FRAMING not in str(turn["prompt"]), str(turn["prompt"])[:2000]
        assert not [path for path in turn["named"] if Path(path).name.startswith("code-")]


def test_an_unregistered_repository_is_judged_by_nothing(sequence: Sequence) -> None:
    unresolved = sequence.unresolved
    said = unresolved.ran.stdout + unresolved.ran.stderr
    assert unresolved.ran.returncode == 2, said
    assert f"the plan changes {sequence.unregistered}" in said, said
    assert "just repos-apply" in said, said
    assert unresolved.turns == [], [str(turn["prompt"])[-300:] for turn in unresolved.turns]
    assert set(sequence.unresolved_states.values()) == {"absent"}, sequence.unresolved_states


def test_a_registered_repository_whose_checkout_cannot_be_read_is_judged_by_nothing(
    sequence: Sequence,
) -> None:
    unreadable = sequence.unreadable
    said = unreadable.ran.stdout + unreadable.ran.stderr
    assert unreadable.ran.returncode == 2, said
    assert f"the plan changes {sequence.code.names[UNREADABLE]}" in said, said
    assert unreadable.turns == [], [str(turn["prompt"])[-300:] for turn in unreadable.turns]
    assert set(sequence.unreadable_states.values()) == {"absent"}, sequence.unreadable_states
