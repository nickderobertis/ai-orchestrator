"""What one replan of a typical board-copied plan spends of GitHub's shared GraphQL points.

Budget `replan-github-points` (`tests/e2e/planning/budgets.yaml`). One replan of a plan shaped
like this host's print-stack plan, generated here and never copied from the real board: 27
authoring tasks (17 done, 9 todo, 1 cancelled) reviewed with whole-list records and copied
onto the `plans` board, whose copy then gains what a run writes — 4 newer statuses and 5
amendments — while 3 authoring tasks hold stale run-written keys. The board is the loopback
GitHub Projects board `tests/github_board.py` serves as the `plans` source, with no real
credential, under a onetaskgraph user layer of the journey's own so no host source is built;
the store driving it is the real installed one, the `plans` source's cache enabled as this
host's `onetaskgraph.yaml` enables it. Only the paid model is doubled, as on every
planning bench.

The workload has no task a live `add` created; importing one is
`test_replan_board_statuses_e2e.py`'s subject.

The replan's steps run through the real recipes and the launch gate, in order: `just
refresh-plan`, `just review-plan` (which refreshes first) after the replan edits 3 todo tasks,
`just review-plan` again (a retried review step), `just copy-plan`, and the launch gate's two
registered checks, `scripts/plan-attestation-check.sh` and `scripts/plan-user-words-check.sh`,
over the board copy, each handed the plan the engine's loader loads as a launch hands it.
Each step's requests and points are what the board recorded while it ran, every document
priced by `REQUEST_PRICES`, an unpriced one failing the journey; the setup's requests are
cleared before each step and never counted. One `budget_telemetry` part
per step is recorded, its requests beside its points, for the planning project's `budgets`
target to read.

The user-words gate asks a record for its own stored answers before its origin only in a
local source, as asking a board record is a GitHub request: its step runs behind a trace of
every plan-store argv, which names `task answers` for no record of the `plans` source.

Budget `replan-review-judge-calls` reads the same replan: the judge-only reviewer calls the
doubled provider received during each of the two review steps, recorded as parts `review`
and `review again`.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import urllib.request
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

import budget_telemetry
import design_approval
import engine_writeback_keys
import onetaskgraph_user_layer
import plan_words
import pytest
from drafting import design_commands
from github_board import RequestCost, _GitHubFixture, _request_points, _serving_board
from planning_bench import Bench, bench, judge_only_turns, just, run, store, store_json

from orchestrator.root import REPO_ROOT

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("replan-points")]

BUDGET = "replan-github-points"
#: The budget the review steps' judge-only reviewer calls are recorded under.
JUDGE_CALLS_BUDGET = "replan-review-judge-calls"
PLANS = "plans"
STORE = ".venv/bin/onetaskgraph"
RESOLVE = "scripts/onepipeline.sh template resolve"
#: The workload: the authoring tasks by status, and what the run wrote on the board since.
DONE, TODO, CANCELLED = 17, 9, 1
NEWER_STATUSES, AMENDMENTS, STALE, EDITED = 4, 5, 3, 3
#: Each measured step, in the order a replan takes them, as its telemetry part is labelled.
STEPS = ("refresh", "review", "review again", "copy", "launch gate", "user-words gate")


def _sh(bench_: Bench, script: str, seconds: float = 600) -> str:
    done = run(bench_, "bash", "-c", f"set -euo pipefail; {script}", seconds=seconds)
    assert done.returncode == 0, f"{script[:400]}\n{done.stdout[-2000:]}{done.stderr[-2000:]}"
    return done.stdout


def _generated(bench_: Bench, native: str) -> tuple[str, list[str]]:
    """The workload's authoring plan, rendered from this host's templates; answers its tasks."""
    plan = f"authoring:{native}"
    goal = json.dumps({"text": "Print every run's improvements on one stack"})
    _sh(
        bench_,
        f"{RESOLVE} plan-description --json > .description.json; {RESOLVE} plan-task --json "
        f"> .task.json; {STORE} project create authoring --id {native} --title "
        f"{shlex.quote('Print-stack improvements ' + native)} --template-loader - "
        f"{plan_words.description_flags()} "
        "--var 'overview=Print every run improvement on one stack.' "
        "--metadata onepipeline.schema_version=3 "
        f"--metadata {shlex.quote('onepipeline.goal=' + goal)} "
        "--no-interactive < .description.json > /dev/null; "
        f"for n in $(seq 1 {DONE + TODO + CANCELLED}); do {STORE} task create authoring "
        f'--project {plan} --title "feat: print improvement $n" --template-loader - '
        f"{plan_words.task_flags()} "
        '--var "what=Print improvement $n on the stack." --var "why=Operators read the stack." '
        '--var "acceptance_criteria=[\\"A test reads improvement $n off the printed stack.\\"]" '
        '--metadata "onepipeline.id=\\"step-$n\\"" --metadata \'onepipeline.persona="engineer"\' '
        "--metadata 'orchestrator.unit=\"Print\"' --no-interactive < .task.json > /dev/null; done; "
        "rm -f .description.json .task.json",
        seconds=900,
    )
    tasks = sorted(
        (str(one["id"]) for one in _listed(bench_, "authoring", plan)),
        key=lambda task: int(task.rsplit("-", 1)[1]),
    )
    assert len(tasks) == DONE + TODO + CANCELLED, tasks
    return plan, tasks


def _listed(bench_: Bench, source: str, project: str) -> list[dict[str, Any]]:
    items = store_json(bench_, "task", "list", "--source", source, "--project", project, "--all")[
        "items"
    ]
    assert isinstance(items, list), items
    return items


def _update_many(bench_: Bench, source: str, updates: list[dict[str, Any]]) -> None:
    batch = bench_.tmp / "batch.json"
    batch.write_text(json.dumps({"schema_version": 1, "updates": updates}), encoding="utf-8")
    applied = store(bench_, "task", "update-many", source, "--input", str(batch))
    assert applied.returncode == 0, applied.stdout + applied.stderr


def _attested(bench_: Bench, items: list[tuple[str, str]], bar: str) -> None:
    """The review's whole-list `plan-review` record on each item, as a passing review leaves."""
    for kind, item in items:
        attested = store(
            bench_,
            *(kind, "attest", item, "--kind", "plan-review", "--by", "review-plan", "--bar", bar),
            *engine_writeback_keys.excludes(),
        )
        assert attested.returncode == 0, attested.stdout + attested.stderr


def _bar(bench_: Bench) -> str:
    answered = run(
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
    assert answered.returncode == 0, answered.stdout + answered.stderr
    return answered.stdout.strip()


def _shown(bench_: Bench, kind: str, item: str) -> dict[str, Any]:
    items = store_json(bench_, kind, "show", item)["items"]
    assert isinstance(items, list) and len(items) == 1, items
    found = items[0]["item"]
    assert isinstance(found, dict), items
    return found


def _metadata(bench_: Bench, kind: str, item: str) -> dict[str, Any]:
    found = _shown(bench_, kind, item)["metadata"]
    assert isinstance(found, dict), found
    return found


def _set(bench_: Bench, kind: str, item: str, key: str, value: object) -> None:
    answered = store(bench_, kind, "metadata", "set", item, key, json.dumps(value))
    assert answered.returncode == 0, answered.stdout + answered.stderr


class Step(NamedTuple):
    """One measured step: what ran and what the board recorded while it ran."""

    label: str
    ran: subprocess.CompletedProcess[str]
    cost: RequestCost


def _measured(label: str, step: Callable[[], subprocess.CompletedProcess[str]]) -> Step:
    """Run ``step`` with the board's record cleared first, and price what it recorded."""
    _GitHubFixture.requests.clear()
    ran = step()
    requests = list(_GitHubFixture.requests)
    cost = RequestCost(len(requests), sum(_request_points(request) for request in requests))
    _GitHubFixture.requests.clear()
    return Step(label, ran, cost)


#: A check the engine's loader hands the plan it loaded, kept for the measured gate to read:
#: what a launch hands `scripts/plan-attestation-check.sh` on stdin.
LOADED_PLAN_DUMP = """#!/usr/bin/env bash
cat > "$1"
printf '{"refusals": []}\\n'
"""


def _loaded_plan(bench_: Bench, board: str) -> str:
    """The plan the engine's loader loads from ``board``, as a launch hands its checks."""
    dump = bench_.tmp / "loaded-plan-dump.sh"
    loaded = bench_.tmp / "loaded-plan.json"
    dump.write_text(LOADED_PLAN_DUMP.replace('"$1"', shlex.quote(str(loaded))), encoding="utf-8")
    dump.chmod(0o755)
    checked = run(
        bench_, "scripts/onepipeline.sh", "plan", "check", board, "--json", "--check", str(dump)
    )
    assert loaded.is_file(), checked.stdout + checked.stderr
    return loaded.read_text(encoding="utf-8")


#: The variable the bench's traced plan store appends each argv it is run with to.
STORE_TRACE_ENV = "REPLAN_STORE_TRACE"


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


class Replan(NamedTuple):
    steps: list[Step]
    #: Every plan-store argv the user-words gate step ran.
    user_words_store: list[str]
    judged: list[str]
    #: The judge-only reviewer calls each review step spent, by its label.
    judge_calls: dict[str, int]
    board_items_before: int
    board_items_after: int
    refusals: list[str]
    host: Bench
    board: str
    loaded: str


@pytest.fixture(scope="module")
def replan(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Replan]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("replan-points")
    home = onetaskgraph_user_layer.installed(tmp / "config-home", {"sources": {}})
    with _serving_board() as remote:
        bench_ = bench(
            tmp,
            oneharness_bin,
            "e2e-replan-points",
            **remote,
            XDG_CONFIG_HOME=str(home),
            # How fast a copy writes is the pacing journey's subject, not this one's.
            ONETASKGRAPH_SOURCES__PLANS__CONFIG__PACING__MIN_MUTATION_INTERVAL_MS="0",
        )
        native = f"print-run-{os.getpid()}"
        plan, tasks = _generated(bench_, native)
        done, todo, cancelled = tasks[:DONE], tasks[DONE : DONE + TODO], tasks[DONE + TODO :]
        _update_many(
            bench_,
            "authoring",
            [{"item": task, "status": "done"} for task in done]
            + [{"item": task, "status": "cancelled"} for task in cancelled],
        )
        for line in design_commands(native):
            _sh(bench_, line)
        bar = _bar(bench_)
        _attested(bench_, [("task", task) for task in tasks] + [("project", plan)], bar)
        copied = just(bench_, "copy-plan", plan)
        assert copied.returncode == 0, copied.stdout + copied.stderr
        board = str(_metadata(bench_, "project", plan)["onetaskgraph.copies"][PLANS])
        on_board = [
            str(_metadata(bench_, "task", task)["onetaskgraph.copies"][PLANS]) for task in tasks
        ]
        boarded_todo = on_board[DONE : DONE + TODO]
        for task in boarded_todo[:NEWER_STATUSES]:
            moved = store(bench_, "task", "update", task, "--status", "in-progress")
            assert moved.returncode == 0, moved.stdout + moved.stderr
        for task in boarded_todo[NEWER_STATUSES : NEWER_STATUSES + AMENDMENTS]:
            _set(bench_, "task", task, "onepipeline.amendment", "- The stack prints its run id.")
        for task in todo[-STALE:]:
            _set(bench_, "task", task, "onepipeline.settlement", {"status": "done"})
        board_items_before = len(_listed(bench_, PLANS, board))

        steps = [_measured("refresh", lambda: just(bench_, "refresh-plan", plan))]
        for task in todo[:EDITED]:
            _sh(
                bench_,
                f"{RESOLVE} plan-task --json | {STORE} task render {task} --template-loader - "
                "--var 'what=Print the improvement, replanned.' "
                "--var 'why=Operators read the stack.' "
                "--var 'acceptance_criteria=[\"A test reads the replanned improvement.\"]' "
                "--no-interactive > /dev/null",
            )
        judged_before = len(judge_only_turns(bench_))
        steps.append(_measured("review", lambda: just(bench_, "review-plan", plan)))
        judged = [str(turn.get("prompt")) for turn in judge_only_turns(bench_)[judged_before:]]
        steps.append(_measured("review again", lambda: just(bench_, "review-plan", plan)))
        judge_calls = {
            "review": len(judged),
            "review again": len(judge_only_turns(bench_)) - judged_before - len(judged),
        }
        steps.append(_measured("copy", lambda: just(bench_, "copy-plan", plan)))
        loaded = _loaded_plan(bench_, board)
        steps.append(
            _measured(
                "launch gate",
                lambda: run(bench_, "scripts/plan-attestation-check.sh", input_text=loaded),
            )
        )
        # The launch gate's other registered check, over the same loaded plan, behind a
        # trace of the plan-store invocations it makes.
        _traced_store(bench_)
        trace = tmp / "user-words-store.trace"
        traced = bench_._replace(environment={**bench_.environment, STORE_TRACE_ENV: str(trace)})
        steps.append(
            _measured(
                "user-words gate",
                lambda: run(traced, "scripts/plan-user-words-check.sh", input_text=loaded),
            )
        )
        user_words_store = trace.read_text(encoding="utf-8").splitlines()
        board_items_after = len(_listed(bench_, PLANS, board))
        gate = next(step.ran for step in steps if step.label == "launch gate")
        refusals = (
            [str(one["reason"]) for one in json.loads(gate.stdout)["refusals"]]
            if gate.returncode == 0
            else []
        )
        yield Replan(
            steps,
            user_words_store,
            judged,
            judge_calls,
            board_items_before,
            board_items_after,
            refusals,
            bench_,
            board,
            loaded,
        )


def test_every_step_of_the_replan_runs_through_the_real_recipes(replan: Replan) -> None:
    for step in replan.steps:
        assert step.ran.returncode == 0, (
            step.label,
            step.ran.stdout[-1500:],
            step.ran.stderr[-3000:],
        )
    assert [step.label for step in replan.steps] == list(STEPS)
    assert replan.board_items_after == replan.board_items_before
    # Only the design approval, which this journey never records, is refused at the gate.
    assert [reason for reason in replan.refusals if "plan-review" in reason] == [], replan.refusals


def test_the_user_words_gate_asks_no_board_task_for_its_stored_answers(replan: Replan) -> None:
    """Each open task of the board copy is read through its local original, found by its copy
    link: `task answers` is run for each of those and for no record of `plans`."""
    answered = [
        line.split()[2] for line in replan.user_words_store if line.startswith("task answers ")
    ]
    assert len(answered) == TODO, replan.user_words_store
    assert all(task.startswith("authoring:") for task in answered), answered
    assert not [task for task in answered if task.startswith(f"{PLANS}:")], answered


def test_the_review_judges_the_edited_tasks(replan: Replan) -> None:
    replanned = [
        prompt for prompt in replan.judged if "Print the improvement, replanned." in prompt
    ]
    assert len(replanned) == EDITED, len(replanned)


def test_each_review_step_records_its_judge_calls_for_the_budget(replan: Replan) -> None:
    """The judge-only reviewer calls each review step spent, one counted part per step."""
    for label, calls in replan.judge_calls.items():
        print(f"{label}: judge calls={calls}")
        budget_telemetry.record(JUDGE_CALLS_BUDGET, label, calls, unit="calls")
    assert list(replan.judge_calls) == ["review", "review again"], replan.judge_calls


def test_each_step_records_its_points_and_requests_for_the_budget(replan: Replan) -> None:
    """One counted part per step, its requests beside its points, for the budgets target."""
    for step in replan.steps:
        print(f"{step.label}: requests={step.cost.requests}, points={step.cost.points}")
        budget_telemetry.record(
            BUDGET, step.label, step.cost.points, unit="points", requests=step.cost.requests
        )
    assert all(step.cost.requests for step in replan.steps), replan.steps


def test_batched_gate_selects_only_required_verdicts_and_preserves_recovery(replan: Replan) -> None:
    host, plan = replan.host, replan.board

    def checked() -> subprocess.CompletedProcess[str]:
        return run(host, "scripts/plan-attestation-check.sh", input_text=replan.loaded)

    def reasons() -> list[str]:
        result = checked()
        assert result.returncode == 0, result.stderr
        return [one["reason"] for one in json.loads(result.stdout)["refusals"]]

    bar = _bar(host)
    tasks = _listed(host, PLANS, plan)
    task = next(one["id"] for one in tasks if one["item"]["status"]["category"] == "todo")
    for kind, item in [("project", plan), ("task", task)]:
        result = store(
            host,
            kind,
            "attest",
            item,
            "--kind",
            "design-approval",
            "--by",
            "test",
            "--bar",
            "wrong-bar",
        )
        assert result.returncode == 0, result.stderr
    assert all("design-approval is absent" in reason for reason in reasons())
    _attested(host, [("project", plan), ("task", task)], "wrong-review-bar")
    stale = reasons()
    for item in [plan, task]:
        assert any(
            item in reason and "plan-review is void (bar-moved)" in reason for reason in stale
        )
    _attested(host, [("project", plan), ("task", task)], bar)
    design_approval.approved_without_a_run(host, plan)
    assert reasons() == []

    def graphql(query: str, variables: dict[str, object]) -> str:
        request = urllib.request.Request(
            host.environment["ONETASKGRAPH_SOURCES__PLANS__CONFIG__ENDPOINT"],
            data=json.dumps({"query": query, "variables": variables}).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer fixture-token"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            answer = response.read().decode()
        assert "errors" not in json.loads(answer), answer
        return answer

    outputs = json.loads(
        run(host, "scripts/onepipeline.sh", "plan", "outputs", plan, "--json").stdout
    )
    document = next(one["id"] for one in outputs["outputs"] if one["template"] == "design-doc")
    native = document.split(":", 1)[1]
    comments = json.loads(
        graphql(
            "query($id:ID!){node(id:$id){... on Issue{comments(first:100){nodes{id body}}}}}",
            {"id": native},
        )
    )["data"]["node"]["comments"]["nodes"]
    (comment,) = comments
    original = comment["body"]

    def edit(body: str) -> None:
        graphql(
            "mutation($input:UpdateIssueCommentInput!){updateIssueComment(input:$input)"
            "{issueComment{id}}}",
            {"input": {"id": comment["id"], "body": body}},
        )

    digest = json.loads(
        run(host, "scripts/onepipeline.sh", "template", "resolve", "design-doc", "--json").stdout
    )["digest"]
    edit(original.replace(digest, "wrong-design-bar"))
    assert any("design-approval is void (bar-moved)" in reason for reason in reasons())
    edit(original)
    duplicate = json.loads(
        graphql(
            "mutation($input:AddCommentInput!){addComment(input:$input){commentEdge{node{id}}}}",
            {"input": {"subjectId": native, "body": original}},
        )
    )["data"]["addComment"]["commentEdge"]["node"]["id"]
    refused = checked()
    assert (
        refused.returncode != 0 and "holds 2 design-approval approval comments" in refused.stderr
    ), refused.stderr
    graphql(
        "mutation($input:DeleteIssueCommentInput!){deleteIssueComment(input:$input)"
        "{clientMutationId}}",
        {"input": {"id": duplicate}},
    )
    assert reasons() == []
    missing, _ = _generated(host, "no-design-output")
    absent = run(
        host, "scripts/plan-attestation-check.sh", input_text=json.dumps({"project": missing})
    )
    assert absent.returncode == 0, absent.stderr
    assert any(
        "holds no design document rendered from onepipeline:design-doc" in one["reason"]
        for one in json.loads(absent.stdout)["refusals"]
    )
