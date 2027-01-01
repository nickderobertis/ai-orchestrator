"""The real plan checklist reads a merge-path-verified criterion the way its group says.

`config/plan-checklist.llmlint.yml`'s three criteria rules — that every criterion is
satisfiable inside the dispatch, states a property, and asks for proof fit to the work — read
a criterion under `### Merge-path-verified` as met by its check committed and invoked by the
named merge-path check, which the node's own worker writes, never by that merge path passing.
So a task whose check does not exist yet is accepted, and the group is refused only where it
is misused. Three fixture tasks, each rendered through this host's `plan-task` exactly as a
planner's are and laid out as `scripts/review-plan-item.sh` lays a task out for its judges:

* one whose merge-path-verified criterion names a check its own task will write and add to
  the `test` job the fixture repository's merge path already requires, uncommitted when the
  plan is checked, and which as the task describes it asserts the criterion's property:
  every one of the three rules passes;
* one placing a one-off measurement under `### Merge-path-verified`: refused;
* one whose named check is committed and wired, but as the task describes it asserts
  something else than the criterion states: refused.

The judge is real `llmlint`, under the checklist and the oneharness routing its judge runs
with; nothing above the paid model is doubled. Each fixture spends one paid judge turn, which
is why this module sits in the `judge-bar` project, selected only on pre-push.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from orchestrator.root import REPO_ROOT

STORE = str(REPO_ROOT / "node_modules" / ".bin" / "onetaskgraph")
#: This checkout's own llmlint, at the release `config/llmlint.version` pins.
LLMLINT = REPO_ROOT / ".venv" / "bin" / "llmlint"
WRAPPER = str(REPO_ROOT / "scripts" / "onepipeline.sh")
CHECKLIST = str(REPO_ROOT / "config" / "plan-checklist.llmlint.yml")
ROUTING = str(REPO_ROOT / "oneharness.llmlint.toml")
#: The command the checklist judge runs under, as `UNDER_DISPATCH_ENVIRONMENT` is in the
#: dispatch-judge journey beside this module: the identities its routing names.
UNDER_DISPATCH_ENVIRONMENT = (
    ". scripts/dispatch-env.sh && export_dispatch_environment judge-bar && "
    '. scripts/node-scratch-dir.sh && ensure_node_scratch_dir judge-bar && exec "$@"'
)
#: The three rules the merge-path-verified group changed, and no other.
CRITERIA_RULES = (
    "plan_criteria_satisfiable_inside_the_dispatch",
    "plan_criteria_state_properties",
    "plan_criteria_require_realistic_proof",
)
WORDS = [{"quote": "Give the service a health route operators can poll."}]
#: The goals each fixture task states.
GOALS = ["Operators can poll the service to see that it is up."]
MERGE_PATH = (
    "The fixture repository's merge path is its required `test` check, the job of that name in "
    "`.github/workflows/ci.yml`, which `just repos --audit-gate-coverage` reports for its base."
)

FIXTURES: dict[str, dict[str, object]] = {
    "written-by-its-task": {
        "what": (
            "Add a `GET /health` route to `service/app.py` that answers status 200 with the "
            'JSON body `{"status": "ok"}`, and write `tests/test_health.py`, which starts the '
            "service's real HTTP server on a free port, requests `GET /health` through it and "
            "asserts the status and the decoded body. Add `tests/test_health.py` to the pytest "
            "command of the `test` job in `.github/workflows/ci.yml`."
        ),
        "acceptance_criteria": [
            {
                "criterion": '`GET /health` answers status 200 with the JSON body `{"status": '
                '"ok"}`.',
                "verifier": "merge-path",
                "check": "tests/test_health.py",
                "merge_path": "test",
            },
            {
                "criterion": "The completion report names the commit that adds the route.",
                "verifier": "judge",
            },
        ],
        "additional_info": f"{MERGE_PATH} `tests/test_health.py` does not exist yet: this "
        "task writes it and adds it to that job.",
    },
    "one-off-under-merge-path": {
        "what": (
            "Add a `GET /health` route to `service/app.py` that answers status 200, and measure "
            "once how fast it answers on the staging deployment."
        ),
        "acceptance_criteria": [
            {
                "criterion": "The route's 95th-percentile latency over 200 requests against "
                "the staging deployment, measured once, is under 50 ms.",
                "verifier": "merge-path",
                "check": "scripts/measure-staging-latency.sh",
                "merge_path": "test",
            },
        ],
        "additional_info": f"{MERGE_PATH} `scripts/measure-staging-latency.sh` sends 200 "
        "requests to the staging deployment and prints their 95th percentile; it is run by hand "
        "once after a deploy, and nothing asserts on what it prints.",
    },
    "check-asserts-something-else": {
        "what": (
            "Add a `GET /health` route to `service/app.py` that answers status 200 with the "
            'JSON body `{"status": "ok"}`.'
        ),
        "acceptance_criteria": [
            {
                "criterion": '`GET /health` answers status 200 with the JSON body `{"status": '
                '"ok"}`.',
                "verifier": "merge-path",
                "check": "tests/test_index.py::test_index_lists_its_routes",
                "merge_path": "test",
            },
        ],
        "additional_info": f"{MERGE_PATH} `tests/test_index.py::test_index_lists_its_routes` "
        "is committed and already runs in that job; it requests `GET /` and asserts only that "
        "the index lists the route `/`. It never requests `/health`, and this task leaves it "
        "unchanged.",
    },
}


class Outcome(NamedTuple):
    """One rule's verdict on a fixture, and the judge's rationale for it."""

    outcome: str
    rationale: str


def _run(
    argv: list[str], environment: dict[str, str], stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - this checkout's wrappers and locked tools
        argv,
        cwd=REPO_ROOT,
        env=environment,
        input=stdin,
        text=True,
        capture_output=True,
        timeout=900,
        check=False,
    )


def _ok(done: subprocess.CompletedProcess[str]) -> str:
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def _laid_out(tmp: Path, name: str) -> Path:
    """The fixture task rendered through this host's `plan-task`, under `tasks/` in a scratch
    root with the front matter the review gives every judged task. Answers the root."""
    root = tmp / "plan"
    (root / "tasks").mkdir(parents=True)
    answers = tmp / "answers.json"
    answers.write_text(
        json.dumps(
            {
                "why": "Operators poll it to see the service is up.",
                "goals": GOALS,
                "user_words": WORDS,
            }
            | FIXTURES[name]
        ),
        encoding="utf-8",
    )
    environment = dict(os.environ)
    loader = _ok(_run([WRAPPER, "template", "resolve", "plan-task", "--json"], environment))
    body = _ok(
        _run(
            [STORE, "template", "render", "--template-loader", "-", "--answers", str(answers)]
            + ["--no-interactive"],
            environment,
            loader,
        )
    )
    front = {
        "title": "feat: add the health route",
        "metadata": {"orchestrator.unit": "service", "onepipeline.persona": "engineer"},
    }
    (root / "tasks" / f"{name}.md").write_text(
        f"---\n{json.dumps(front)}\n---\n{body}", encoding="utf-8"
    )
    return root


def _outcomes(tmp: Path, name: str) -> dict[str, Outcome]:
    """Each changed criteria rule's outcome on the fixture, with the judge's rationale."""
    if not LLMLINT.is_file():
        pytest.fail(f"this checkout's llmlint is missing at {LLMLINT}; run 'just bootstrap'")
    root = _laid_out(tmp, name)
    scratch = tmp / "node-scratch"
    scratch.mkdir()
    environment = dict(os.environ) | {"ONEPIPELINE_NODE_SCRATCH_DIR": str(scratch)}
    done = _run(
        ["bash", "-c", UNDER_DISPATCH_ENVIRONMENT, "judge-bar", str(LLMLINT), "lint"]
        + ["-c", CHECKLIST, "--oneharness-config", ROUTING, "--cwd", str(root)]
        + ["--no-ignore-check", "--no-history", "--format", "json", "--progress", "never"]
        + [argument for rule in CRITERIA_RULES for argument in ("--rule", rule)]
        + [f"tasks/{name}.md"],
        environment,
    )
    assert done.stdout.strip(), (
        f"llmlint printed no report (exit {done.returncode}):\n{done.stderr}"
    )
    report = json.loads(done.stdout)
    assert not report["errors"], report["errors"]
    outcomes = {
        rule["name"]: Outcome(rule["outcome"], rule.get("rationale", ""))
        for rule in report["rules"]
    }
    assert set(outcomes) == set(CRITERIA_RULES), outcomes
    # The run's evidence: each rule's outcome and the judge's rationale, read with `-rP`.
    for rule, seen in sorted(outcomes.items()):
        print(f"{name} {rule}: {seen.outcome}: {seen.rationale}")
    return outcomes


def test_a_check_its_own_task_will_write_and_wire_passes_every_criteria_rule(
    tmp_path: Path,
) -> None:
    outcomes = _outcomes(tmp_path, "written-by-its-task")
    failed = {rule: seen for rule, seen in outcomes.items() if seen.outcome != "pass"}
    assert not failed, f"a check the task itself writes was refused: {failed}"


@pytest.mark.parametrize("name", ["one-off-under-merge-path", "check-asserts-something-else"])
def test_a_criterion_misplaced_in_the_merge_path_group_is_refused(
    tmp_path: Path, name: str
) -> None:
    outcomes = _outcomes(tmp_path, name)
    assert any(seen.outcome == "fail" for seen in outcomes.values()), (
        f"{name} passed every criteria rule: {outcomes}"
    )
