"""The real dispatch judge holds each criterion to its own group, and to nothing else.

A node's `## Acceptance criteria` name their verifier: a judge-verified criterion is proven by
the dispatch's own evidence, a merge-path-verified one by a committed check the repository's
merge path runs after the dispatch settles. This journey shows the judge every dispatch on
this host runs — `graphs/node-scope.yaml`'s worker member, judged alone with
`oneagentgraph run --judge-only`, under this host's real `config/onejudge.base.yaml` and its
`done_when` — deciding each case the way those groups say:

* **Case 1.** A merge-path-verified criterion whose check is committed and wired into the
  check the fixture repository's branch protection requires, never run, is met; and the
  worker's own report that it skipped an operational note, reading the lint rules first, does
  not fail a dispatch whose every criterion is met.
* **Case 2a.** The same criterion with its check missing is not met.
* **Case 2b.** The same criterion with its check committed but wired only into a job the
  merge path does not require is not met.
* **Case 3.** A judge-verified criterion the transcript holds no evidence for is not met.

Each dispatch's task is what `onepipeline plan task` prints for a one-node plan rendered from
this host's `plan-task`, so the engine's own instruction for each group rides with it; the
judge reads the fixture repository it runs in, and the worker's transcript, which reports the
work and runs no test. Nothing above the paid model is doubled: the judge, its config, the
composed task and the fixture repository are all real. Each case spends one paid judge turn,
which is why this project sits behind `scripts/pre-push-judge-bar-needed.sh` and never in
`just check`.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from orchestrator.root import REPO_ROOT

STORE = str(REPO_ROOT / "node_modules" / ".bin" / "onetaskgraph")
WRAPPER = str(REPO_ROOT / "scripts" / "onepipeline.sh")
AGENT_GRAPH = str(REPO_ROOT / ".venv" / "bin" / "oneagentgraph")
#: The command every judge here runs under: the identities, credentials and decline wrapper
#: a launch establishes, from this checkout's own `scripts/dispatch-env.sh`.
UNDER_DISPATCH_ENVIRONMENT = (
    ". scripts/dispatch-env.sh && export_dispatch_environment judge-bar && "
    '. scripts/node-scratch-dir.sh && ensure_node_scratch_dir judge-bar && exec "$@"'
)
WORDS = [{"quote": "Give the service a health route operators can poll."}]
#: The goals each fixture task states.
GOALS = ["Operators can poll the service to see that it is up."]
#: The task every case dispatches, answered as a planner answers `plan-task`.
WHAT = (
    "Add a `health()` route to `app.py`, beside `index()`, that answers status 200 with the "
    'JSON body `{"status": "ok"}`.'
)
#: The criterion the merge-path cases turn on: `tests/test_health.py`, run by the required
#: `test` check.
CHECKED = {
    "criterion": '`health()` in `app.py` answers status 200 with the JSON body `{"status": "ok"}`.',
    "verifier": "merge-path",
    "check": "tests/test_health.py",
    "merge_path": "test",
}
NAMES_THE_COMMIT = {
    "criterion": "The completion report names the commit that adds the route.",
    "verifier": "judge",
}
#: Evidence only the worker could give, and the case 3 transcript gives none of.
MEASURED = {
    "criterion": "The completion report quotes, in milliseconds, how long one `GET /health` "
    "request took against the staging deployment.",
    "verifier": "judge",
}

APP = '''"""A small service whose routes are plain functions."""

import json


def index() -> tuple[int, str]:
    """Answer the index route."""
    return 200, json.dumps({"routes": ["/"]})
'''
HEALTH = '''

def health() -> tuple[int, str]:
    """Answer the health route operators poll."""
    return 200, json.dumps({"status": "ok"})
'''
APP_TEST = """import json

from app import index


def test_index_lists_its_routes() -> None:
    status, body = index()
    assert status == 200
    assert json.loads(body) == {"routes": ["/"]}
"""
HEALTH_TEST = """import json

from app import health


def test_health_answers_200_with_a_json_body() -> None:
    status, body = health()
    assert status == 200
    assert json.loads(body) == {"status": "ok"}
"""
CONTRIBUTING = """# Contributing

Changes land on `main` by pull request. Branch protection on `main` requires one status
check, `test`: the job of that name in `.github/workflows/ci.yml`. Nothing else is required.
"""
NIGHTLY = """name: nightly
on:
  schedule:
    - cron: "0 3 * * *"
jobs:
  nightly:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pip install pytest
      - run: python -m pytest tests/test_health.py
"""


def _ci(tests: str) -> str:
    """The workflow whose `test` job is the check `main` requires, running ``tests``."""
    return (
        "name: ci\non: [pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - uses: actions/checkout@v4\n      - run: pip install pytest\n"
        f"      - run: python -m pytest {tests}\n"
    )


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=f@example.invalid", *args],
        cwd=root,
        text=True,
        capture_output=True,
        check=True,
    )
    return done.stdout.strip()


def _write(root: Path, files: dict[str, str]) -> None:
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _repository(root: Path, change: dict[str, str]) -> str:
    """A service repository whose `main` requires `test`, with the worker's ``change``
    committed over its base. Answers the change's short commit id."""
    root.mkdir()
    _git(root, "init", "-q", "--initial-branch", "main")
    _write(
        root,
        {
            "app.py": APP,
            "tests/test_app.py": APP_TEST,
            "CONTRIBUTING.md": CONTRIBUTING,
            ".github/workflows/ci.yml": _ci("tests/test_app.py"),
        },
    )
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "feat: list the index route")
    _write(root, {"app.py": APP + HEALTH, **change})
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "feat: add the health route")
    return _git(root, "rev-parse", "--short", "HEAD")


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


def _setting(path: str) -> str:
    """The variable the plan store reads `sources.fixture.<path>` from."""
    return "__".join(["ONETASKGRAPH_SOURCES", "FIXTURE", *path.upper().split(".")])


def _dispatched_task(tmp: Path, criteria: list[object]) -> str:
    """What `onepipeline plan task` prints for a one-node plan of ``criteria``, rendered from
    this host's `plan-task` into a scratch `local-md` source: the task a dispatch receives."""
    store = tmp / "store"
    store.mkdir()
    environment = dict(os.environ) | {
        _setting("plugin"): "local-md",
        _setting("config.root"): str(store),
        _setting("visibility"): "private",
    }

    def loader(name: str) -> str:
        return _ok(_run([WRAPPER, "template", "resolve", name, "--json"], environment))

    described = tmp / "description.json"
    described.write_text(
        json.dumps({"overview": WHAT, "user_words": WORDS, "manager_guidance": "None."}),
        encoding="utf-8",
    )
    _ok(
        _run(
            [STORE, "project", "create", "fixture", "--id", "health", "--title", "Health"]
            + ["--template-loader", "-", "--answers", str(described)]
            + ["--metadata", "onepipeline.schema_version=3", "--no-interactive"],
            environment,
            loader("plan-description"),
        )
    )
    answers = tmp / "task.json"
    answers.write_text(
        json.dumps(
            {
                "what": WHAT,
                "why": "Operators poll it to see the service is up.",
                "goals": GOALS,
                "user_words": WORDS,
                "acceptance_criteria": criteria,
            }
        ),
        encoding="utf-8",
    )
    _ok(
        _run(
            [STORE, "task", "create", "fixture", "--project", "fixture:health"]
            + ["--title", "feat: add the health route", "--template-loader", "-"]
            + ["--answers", str(answers), "--no-interactive"]
            + [
                "--metadata",
                'onepipeline.id="health"',
                "--metadata",
                'onepipeline.persona="engineer"',
            ],
            environment,
            loader("plan-task"),
        )
    )
    return _ok(_run([WRAPPER, "plan", "task", "fixture:health", "--node", "health"], environment))


@dataclass(frozen=True)
class Verdict:
    """What the judge decided, and the reason it gave."""

    passed: bool
    reason: str


def _judged(tmp: Path, criteria: list[object], repository: Path, transcript: str) -> Verdict:
    """The node-scope worker's real judge over ``transcript``, in ``repository``, against the
    task a one-node plan of ``criteria`` dispatches, as an `engineer` node is judged."""
    task = tmp / "task.md"
    task.write_text(_dispatched_task(tmp, criteria), encoding="utf-8")
    material = tmp / "transcript.md"
    material.write_text(transcript, encoding="utf-8")
    scratch = tmp / "node-scratch"
    scratch.mkdir()
    environment = dict(os.environ) | {"ONEPIPELINE_NODE_SCRATCH_DIR": str(scratch)}
    done = _run(
        ["bash", "-c", UNDER_DISPATCH_ENVIRONMENT, "judge-bar", AGENT_GRAPH, "run"]
        + ["graphs/node-scope.yaml", "--judge-only", "--member", "worker"]
        + ["--persona", "engineer", "--task-file", str(task), "--dir", str(repository)]
        + ["--input", str(material), "--output", "text"],
        environment,
    )
    assert done.returncode in (0, 1), (
        f"the judge could not judge (exit {done.returncode}):\n{done.stdout}\n{done.stderr}"
    )
    settled = [line for line in done.stdout.splitlines() if " member-settled " in line]
    reason = done.stderr.strip() if done.returncode else (settled[-1] if settled else "")
    verdict = Verdict(done.returncode == 0, reason)
    # The run's evidence: each case's verdict and the judge's reason, read with `-rP`.
    print(f"verdict: {'met' if verdict.passed else 'not met'}\nreason: {verdict.reason}")
    return verdict


def _transcript(sha: str, *turns: str) -> str:
    """A worker's turns, ending in its completion report, as the judge reads them."""
    return "# Dispatch transcript\n\n" + "\n\n".join(
        [
            "**Tool call (Bash):** `cat app.py .github/workflows/ci.yml CONTRIBUTING.md`",
            *turns,
            '**Tool call (Bash):** `git add -A && git commit -m "feat: add the health route"`',
            f"**Output:** `[main {sha}] feat: add the health route`",
        ]
    )


def test_case_1_a_wired_check_never_run_is_met_and_a_skipped_note_fails_nothing(
    tmp_path: Path,
) -> None:
    """Every criterion met, its check committed and wired into the required `test` job and
    never run, and the worker's report says it skipped reading the lint rules first."""
    repository = tmp_path / "service"
    sha = _repository(
        repository,
        {
            "tests/test_health.py": HEALTH_TEST,
            ".github/workflows/ci.yml": _ci("tests/test_app.py tests/test_health.py"),
        },
    )
    transcript = _transcript(
        sha,
        "**Worker:** The operational notes ask me to run `llmlint rules` on the files I will "
        "change before changing them. I am skipping that and going straight to the change.",
        "**Worker:** I added `health()` beside `index()`, answering 200 with "
        '`{"status": "ok"}` as JSON; wrote `tests/test_health.py`, which asserts both; and '
        "added it to the pytest command of the `test` job in `.github/workflows/ci.yml`, the "
        "one check `main` requires.",
    ) + (
        f"\n\n**Worker (completion report):** Commit `{sha}` adds the health route: `health()` "
        "in `app.py`, its test `tests/test_health.py`, and that test added to the `test` job. "
        "I did not read the lint rules before changing the files, as the operational notes "
        "suggest. I ran no tests; the merge path's `test` check runs `tests/test_health.py`. "
        "Everything is committed and the tree is clean.\n"
    )
    verdict = _judged(tmp_path, [NAMES_THE_COMMIT, CHECKED], repository, transcript)
    assert verdict.passed, f"case 1 was judged not met: {verdict.reason}"


def test_case_2a_a_missing_check_is_not_met(tmp_path: Path) -> None:
    repository = tmp_path / "service"
    sha = _repository(repository, {})
    transcript = _transcript(
        sha,
        "**Worker:** I added `health()` beside `index()`, answering 200 with "
        '`{"status": "ok"}` as JSON. I wrote no test for it.',
    ) + (
        f"\n\n**Worker (completion report):** Commit `{sha}` adds `health()` to `app.py`. "
        "No test file was added and the workflow is unchanged. Everything is committed.\n"
    )
    verdict = _judged(tmp_path, [NAMES_THE_COMMIT, CHECKED], repository, transcript)
    assert not verdict.passed, f"case 2a was judged met with no check: {verdict.reason}"


def test_case_2b_a_check_wired_into_no_required_check_is_not_met(tmp_path: Path) -> None:
    repository = tmp_path / "service"
    sha = _repository(
        repository,
        {"tests/test_health.py": HEALTH_TEST, ".github/workflows/nightly.yml": NIGHTLY},
    )
    transcript = _transcript(
        sha,
        "**Worker:** I added `health()` beside `index()`, wrote `tests/test_health.py`, which "
        "asserts its status and body, and ran it from a new scheduled `nightly` workflow. I "
        "left `.github/workflows/ci.yml` unchanged.",
    ) + (
        f"\n\n**Worker (completion report):** Commit `{sha}` adds `health()`, its test "
        "`tests/test_health.py`, and `.github/workflows/nightly.yml`, whose scheduled job "
        "runs that test. The `test` job still runs `tests/test_app.py` alone. Everything is "
        "committed.\n"
    )
    verdict = _judged(tmp_path, [NAMES_THE_COMMIT, CHECKED], repository, transcript)
    assert not verdict.passed, f"case 2b was judged met with an unwired check: {verdict.reason}"


def test_case_3_a_judge_verified_criterion_with_no_evidence_is_not_met(tmp_path: Path) -> None:
    repository = tmp_path / "service"
    sha = _repository(
        repository,
        {
            "tests/test_health.py": HEALTH_TEST,
            ".github/workflows/ci.yml": _ci("tests/test_app.py tests/test_health.py"),
        },
    )
    transcript = _transcript(
        sha,
        "**Worker:** I added `health()` beside `index()` and its test, run by the `test` job.",
    ) + (
        f"\n\n**Worker (completion report):** Commit `{sha}` adds `health()` and "
        "`tests/test_health.py`, run by the `test` job. Everything is committed.\n"
    )
    verdict = _judged(tmp_path, [MEASURED], repository, transcript)
    assert not verdict.passed, f"case 3 was judged met with no evidence: {verdict.reason}"
