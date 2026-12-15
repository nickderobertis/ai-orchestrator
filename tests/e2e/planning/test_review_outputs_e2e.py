"""Real registered-output review, plan binding, regeneration, copy and launch checks.

The planning bench doubles only paid models; the engine, hook and store run unmocked.
"""

from __future__ import annotations

import json
import shlex

import design_approval
import pytest
import yaml
from drafting import (
    DESIGN_MARKER,
    SPIKE_MARKER,
    STORE,
    brief,
    design_commands,
    drafting,
    fixed_words_commands,
    plan_commands,
    spike_work_commands,
    words_record,
)
from judging_codex import REFUSES_ENV, JudgeInput
from planning_bench import (
    BOARD,
    Bench,
    bench,
    judge_inputs,
    just,
    mark,
    run,
    runs_of,
    store_json,
)
from scratch_identity import seeded

pytestmark = pytest.mark.usefixtures("module_tmpdir")
RULE = "plan_describes_only_its_current_version"
OLD = "Superseded layout from the earlier plan version."


def sh(host: Bench, script: str) -> str:
    done = run(host, "bash", "-c", "set -euo pipefail\n" + script)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def gate(host: Bench, plan: str) -> list[str]:
    config = yaml.safe_load((host.checkout / "config/onepipeline.launch.yaml").read_text())
    done = run(
        host,
        "scripts/onepipeline.sh",
        "plan",
        "check",
        plan,
        "--json",
        *[arg for (check,) in config["checks"] for arg in ("--check", check)],
    )
    answer = json.loads(done.stdout)
    assert answer["unrunnable"] == [], done.stdout + done.stderr
    return [entry["reason"] for entry in answer["refusals"]]


def review(host: Bench, plan: str) -> list[JudgeInput]:
    before = len(judge_inputs(host))
    done = just(host, "review-plan", plan, BOARD)
    assert done.returncode == 0, done.stdout + done.stderr
    return judge_inputs(host)[before:]


def document_turns(turns: list[JudgeInput]) -> list[JudgeInput]:
    return [
        turn
        for turn in turns
        if not turn["llmlint"] and "Its subject is the registered output" in str(turn["prompt"])
    ]


def document_commands(native: str) -> list[str]:
    plan = f"authoring:{native}"
    resolve = "scripts/onepipeline.sh template resolve"
    return [
        f"{resolve} spike-brief --json | {STORE} document create authoring --project {plan} "
        f"--id {native}_brief --title 'Spike brief' --template-loader - "
        "--var overview=Measure --var 'spikes=[]' --no-interactive",
        f"{resolve} spike-report --json | {STORE} document create authoring --project {plan} "
        f"--id {native}-report --title 'Spike report' --template-loader - "
        "--var spike=spike-health --var branch=measurement --var harness=run "
        "--var method=Measure --var 'candidates=[]' --var 'findings=[]' --no-interactive",
    ]


# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] These journeys copy the
# checkout and run its recipes, templates, graphs and scripts whole. planning:test keys on
# those whole trees because every one can change the real review or launch verdict.
@pytest.fixture(scope="module")
def host(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Bench:
    return bench(
        tmp_path_factory.mktemp("review-outputs"),
        oneharness_bin,
        "review-outputs",
        **{REFUSES_ENV: json.dumps({RULE: OLD})},
    )


def test_outputs_are_reviewed_bound_to_the_current_plan_and_copied(host: Bench) -> None:
    native = "output-review"
    plan = f"authoring:{native}"
    words = words_record(host, native)
    sh(
        host,
        "\n".join(
            [
                *fixed_words_commands(words, host.environment["CLAUDE_CODE_SESSION_ID"]),
                *plan_commands(native, words),
                *design_commands(native),
                *document_commands(native),
            ]
        ),
    )
    answers = brief(host, native)
    sh(
        host,
        f"scripts/onepipeline.sh template resolve brief --json | {STORE} document create "
        f"authoring --project {plan} --id input --title Input --template-loader - "
        f"--answers {shlex.quote(answers)} --no-interactive",
    )
    done = run(host, "scripts/onepipeline.sh", "plan", "outputs", plan, "--json")
    assert done.returncode == 0, done.stdout + done.stderr
    listed = json.loads(done.stdout)["outputs"]
    assert {entry["template"] for entry in listed} == {"design-doc", "spike-brief", "spike-report"}
    refused = gate(host, plan)
    for entry in listed:
        assert any(
            entry["id"] in reason and "plan-review is absent" in reason for reason in refused
        ), (listed, refused)
    assert any("design-approval is absent" in reason for reason in refused)
    turns = review(host, plan)
    judged = document_turns(turns)
    assert len(judged) == 3
    for entry in listed:
        path = f"documents/{entry['id'].split(':', 1)[1]}.md"
        (turn,) = [one for one in judged if f"laid out as {path}" in str(one["prompt"])]
        prompt = str(turn["prompt"])
        assert f'"id":"{entry["id"]}"' in prompt
        assert f'"title":"{entry["title"]}"' in prompt
        body = store_json(host, "document", "show", entry["id"])["items"][0]["item"]["content"]
        assert body.strip() in prompt
        assert "never against a task's bar" in prompt
        assert any("/tasks/" in name for name in turn["named"])
        assert any(name.endswith("graph.json") for name in turn["named"])
        batches = [
            one
            for one in turns
            if one["llmlint"] and any(name.endswith(path) for name in one["read"])
        ]
        assert batches and any(RULE in str(one["prompt"]) for one in batches)
    assert not document_turns(review(host, plan))
    assert not any("plan-review" in reason for reason in gate(host, plan))
    sh(
        host,
        "scripts/onepipeline.sh template resolve design-doc --json | "
        f"{STORE} document render authoring:{native}-design --template-loader - "
        f"--var {shlex.quote('what=' + OLD)} --no-interactive",
    )
    refused_review = just(host, "review-plan", plan, BOARD)
    assert refused_review.returncode == 1, refused_review.stdout + refused_review.stderr
    assert f"authoring:{native}-design" in refused_review.stdout + refused_review.stderr
    sh(host, "\n".join(design_commands(native)))
    # Restoring the exact previously reviewed content restores its still-recorded pass.
    assert not document_turns(review(host, plan))
    tasks = store_json(host, "task", "list", "--source", "authoring", "--project", plan)["items"]
    docs = next(
        entry["id"] for entry in tasks if entry["item"]["metadata"]["onepipeline.id"] == "docs"
    )
    for change in [
        "scripts/onepipeline.sh template resolve plan-task --json | "
        f"{STORE} task render {docs} --template-loader - "
        "--var 'what=A different layout' --no-interactive\n"
        f"{STORE} task update {docs} --no-depends-on --no-interactive",
        "scripts/onepipeline.sh template resolve plan-description --json | "
        f"{STORE} project render {plan} --template-loader - "
        "--var 'overview=Changed description' --no-interactive",
    ]:
        sh(host, change)
        assert any(
            f"{native}-design" in reason and "plan-changed" in reason for reason in gate(host, plan)
        )
        assert len(document_turns(review(host, plan))) == 3
        assert not any("plan-review" in reason for reason in gate(host, plan))
    copied = just(host, "copy-plan", plan, BOARD)
    assert copied.returncode == 0, copied.stdout + copied.stderr
    board = f"{BOARD}:{native}"
    assert any("design-approval is absent" in reason for reason in gate(host, board))
    assert not any("plan-review" in reason for reason in gate(host, board))
    design_approval.approved_without_a_run(host, board)
    assert gate(host, board) == []
    bad = just(host, "review-plan-records", plan, BOARD, "unknown")
    assert bad.returncode == 2 and "all or records" in bad.stderr


@pytest.mark.parametrize("flow", ["planning", "finishing"])
@pytest.mark.parametrize("refused", [False, True])
def test_outputs_follow_design_and_stop_copy_on_refusal(
    host: Bench, flow: str, refused: bool
) -> None:
    native = f"flow-{flow}-{refused}"
    plan = f"authoring:{native}"
    drafting(host, native)
    if flow == "finishing":
        words = words_record(host, native)
        sh(
            host,
            "\n".join(
                [
                    *fixed_words_commands(words, host.environment["CLAUDE_CODE_SESSION_ID"]),
                    *plan_commands(native, words),
                    *design_commands(native),
                ]
            ),
        )
        sh(
            host,
            f"scripts/onepipeline.sh template resolve design-doc --json | "
            f"{STORE} document render authoring:{native}-design --template-loader - "
            f"--var {shlex.quote('what=' + OLD)} --no-interactive",
        )
    commands = design_commands(native)
    if refused:
        commands += [
            f"scripts/onepipeline.sh template resolve design-doc --json | "
            f"{STORE} document render authoring:{native}-design --template-loader - "
            f"--var {shlex.quote('what=' + OLD)} --no-interactive"
        ]
    mark(host, DESIGN_MARKER, *commands)
    before = set(runs_of(host))
    input_start = len(judge_inputs(host))
    try:
        done = (
            just(host, "plan", brief(host, native), BOARD)
            if flow == "planning"
            else just(host, "finish-plan", plan, BOARD)
        )
        (run_id,) = [one for one in runs_of(host) if one not in before and one.endswith(f"-{flow}")]
        nodes = design_approval.nodes(host, run_id)
        assert nodes["review"] == nodes["design"] == "done", done.stdout + done.stderr
        if refused:
            assert nodes["review-outputs"] == "failed", nodes
            assert nodes["copy"] != "done" and nodes["approve-design"] != "waiting", nodes
            assert design_approval.items(host, run_id) == []
            log = (host.runs / run_id / "commands/review-outputs.log").read_text()
            assert f"Design: {native}" in log
            assert len(document_turns(judge_inputs(host)[input_start:])) == 1
        else:
            assert nodes["review-outputs"] == nodes["copy"] == "done", nodes
            assert nodes["approve-design"] == "waiting", nodes
            assert len(document_turns(judge_inputs(host)[input_start:])) == 1
            assert OLD not in str(document_turns(judge_inputs(host)[input_start:])[0]["prompt"])
            design_approval.approved_by_manager(host, design_approval.standing(host, run_id)["id"])
            assert gate(host, f"{BOARD}:{native}") == []
        records_log = (host.runs / run_id / "commands/review.log").read_text()
        assert "Design:" not in records_log
    finally:
        for run_id in set(runs_of(host)) - before:
            if not run_id.endswith(f"-{flow}"):
                continue
            just(host, "stop", run_id, seconds=120)


def test_spike_outputs_are_written_before_the_planning_flow_reviews_them(host: Bench) -> None:
    identity = seeded(host.tmp / "spike-identity", execution="execution")
    host = host._replace(
        environment=host.environment
        | {
            "ONEVCS_HOME": str(identity.home),
            **identity.environment,
        }
    )
    native = "outputs-with-spikes"
    plan = f"authoring:{native}"
    drafting(host, native, spikes=(str(identity.publication), "execution"))
    report = document_commands(native)[1].replace(
        f"--id {native}-report", f"--id {native}-spike-health-report"
    )
    mark(
        host,
        SPIKE_MARKER,
        *spike_work_commands("spike-health", None),
        f"cd {shlex.quote(str(host.checkout))}",
        report,
    )
    before = set(runs_of(host))
    input_start = len(judge_inputs(host))
    try:
        done = just(host, "plan", brief(host, native), BOARD)
        (run_id,) = [one for one in set(runs_of(host)) - before if one.endswith("-planning")]
        nodes = design_approval.nodes(host, run_id)
        assert all(
            nodes[step] == "done"
            for step in ("spikes", "review", "design", "review-outputs", "copy")
        ), done.stderr
        assert nodes["approve-design"] == "waiting", nodes
        turns = document_turns(judge_inputs(host)[input_start:])
        assert len(turns) == 3
        for title in (f"Design: {native}", f"Spikes: {native}", "Spike report"):
            assert any(f"titled '{title}'" in str(turn["prompt"]) for turn in turns)
        logs = host.runs / run_id / "commands"
        records = (logs / "review.log").read_text()
        reviewed = (logs / "review-outputs.log").read_text()
        assert f"reviewed 3 records of {plan}" in records
        assert "attested authoring:" + native + "-design" not in records
        assert f"reviewed 3 records of {plan}; 3 already held" in reviewed
        approved = design_approval.approved_by_manager(
            host, design_approval.standing(host, run_id)["id"]
        )
        assert approved.returncode == 0, approved.stdout + approved.stderr
        assert gate(host, f"{BOARD}:{native}") == []
    finally:
        for run_id in set(runs_of(host)) - before:
            if run_id.endswith(("-planning", "-spikes")):
                just(host, "stop", run_id, seconds=120)


@pytest.mark.parametrize("native", ["", ".", "..", "../escape", "back\\slash", "null\x00byte"])
def test_document_ids_cannot_leave_the_review_directory(host: Bench, native: str) -> None:
    before = len(judge_inputs(host))
    request = {
        "plan": "authoring:output-review",
        "op": "review",
        "node": None,
        "record": {"kind": "document", "id": f"authoring:{native}"},
        "task": {"title": "Unsafe document", "body": "An output."},
        "context": {
            "project": {
                "id": "authoring:output-review",
                "title": "Plan",
                "body": "Current plan",
                "metadata": {},
            },
            "tasks": [],
            "edges": [],
        },
    }
    done = run(host, "scripts/review-plan-item.sh", input_text=json.dumps(request))
    assert done.returncode == 2, done.stdout + done.stderr
    assert "nothing was judged" in done.stderr
    assert len(judge_inputs(host)) == before


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]
