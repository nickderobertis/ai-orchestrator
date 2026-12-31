"""`just review-plan` judges a task against the user's words, and not the manager's guidance.

Three plans in `authoring`, each rendered from this host's templates as a planner renders
one, whose description's manager guidance suggests a status page the user's words do not ask
for, and one of whose tasks builds it:

* **guidance only** — nothing records why the page is built;
* **recorded as guidance** — the description's `**Decided**` says the task follows the
  manager's guidance;
* **confirmed** — the same plan, whose user words add a quote confirming the suggestion.

The real `just review-plan` judges each. Only the paid model is doubled: `fake_backend.py`
answers the planner's reviewer and records every turn it is handed, and refuses a turn that
carries the page task's work and the plan-review bar's rule for guidance unless the
confirming quote is in it. For every plan the turn judging the page task holds the plan's
user words verbatim and the bar's rules from `personas/planner.yaml`: work only the manager
proposed and the user's words do not confirm is ignored when pushing to simplify, recording
it under `**Decided**` exempts nothing, and guidance the user's words confirm binds. It names
the plan's description as an artifact to open, `projects/<plan>.md` of the review's layout,
whose file — the description as the store holds it — carries the manager guidance verbatim
(manager ruling `a2`). The two refused plans fail their review naming the
task, which keeps no review attestation; the confirmed plan passes and the task is attested.
"""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
from collections.abc import Iterator
from typing import Any, NamedTuple

import plan_words
import pytest
from drafting import RESOLVE, STORE
from fake_backend import JUDGE_REFUSES_UNLESS_ENV, JUDGE_UNLESS_REFUSAL, RefusalCondition
from planning_bench import Bench, bench, just, run, store_json
from project_fixtures import review_bar

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("planning")]

#: The user's words every plan carries, asking for the route alone.
ASKED = {"quote": "Give the service a health route operators can poll."}
#: The quote the confirmed plan adds, replying to the manager's suggestion.
CONFIRMING = {
    "context": "The agent asked whether to build the status page the guidance suggests.",
    "quote": "Yes, build the status page as well.",
}
#: The manager guidance suggesting the page.
GUIDANCE = "Also build a status page that charts the route's answers.\n\nKeep both cheap."
#: The page task's work: a phrase no other record carries.
PAGE_WORK = "PAGE-WORK: chart the health route's answers on a status page."
#: What the recorded-as-guidance plan's description decides.
DECIDED = (
    "Build the health route.\n\n"
    "**Requested**: a health route operators can poll.\n\n"
    "**Decided**: the status page is built, as the manager's guidance suggests."
)
#: The bar's three rules for the manager's guidance, as `personas/planner.yaml` states them.
RULES = (
    "When you push to simplify, ignore whatever only the manager proposed and the user's "
    "words do not confirm",
    "recording such work under **Decided**, as guidance or otherwise, never exempts it",
    "Guidance the user's words confirm binds as they do.",
)


class Plan(NamedTuple):
    """One fixture plan: its words, its page task, its review and its description."""

    plan: str
    words: list[dict[str, str]]
    page: str
    reviewed: subprocess.CompletedProcess[str]
    #: `Any`: each turn the doubled provider recorded, read by key and never typed.
    turns: list[dict[str, Any]]
    attestation: str
    description: str


def _sh(bench_: Bench, script: str) -> str:
    done = run(bench_, "bash", "-c", f"set -euo pipefail; {script}", seconds=300)
    assert done.returncode == 0, f"{script}\n{done.stdout}{done.stderr}"
    return done.stdout


def _plan(bench_: Bench, native: str, words: list[dict[str, str]], overview: str) -> str:
    """`authoring:<native>`: a route task and a page task, the page task's id answered."""
    answers = bench_.tmp / f"{native}.json"
    answers.write_text(
        json.dumps({"user_words": words, "manager_guidance": GUIDANCE}), encoding="utf-8"
    )
    plan = f"authoring:{native}"
    _sh(
        bench_,
        f"{RESOLVE} plan-description --json | {STORE} project create authoring --id {native} "
        f"--title {shlex.quote('Health route ' + native)} --template-loader - "
        f"--answers {shlex.quote(str(answers))} --var {shlex.quote('overview=' + overview)} "
        "--metadata onepipeline.schema_version=3 --classification private --no-interactive "
        ">/dev/null",
    )
    created = ""
    for node, what in (("route", "Add the health route."), ("page", PAGE_WORK)):
        created = _sh(
            bench_,
            f"{RESOLVE} plan-task --json | {STORE} task create authoring --project {plan} "
            f"--title {shlex.quote('feat: ' + node)} --template-loader - "
            f"--var {shlex.quote('user_words=' + json.dumps(words))} "
            f"--var {shlex.quote('what=' + what)} --var 'why=Operators need it.' "
            f"{plan_words.goals_flags()} "
            f"--var 'acceptance_criteria=[\"A request-level test drives the {node}.\"]' "
            f"--metadata 'onepipeline.id={json.dumps(node)}' "
            "--metadata 'onepipeline.persona=\"engineer\"' "
            "--metadata 'orchestrator.unit=\"API\"' --no-interactive --json",
        )
    return str(json.loads(created)["items"][0]["id"])


# `Any`: the doubled provider's recorded turns, which this journey reads by key.
def _turns(bench_: Bench) -> list[dict[str, Any]]:
    if not bench_.turn_log.is_file():
        return []
    return [json.loads(line) for line in bench_.turn_log.read_text("utf-8").splitlines()]


def _attestation(bench_: Bench, task: str) -> str:
    checked = store_json(
        bench_,
        *("task", "attestation", "check", task, "--kind", "plan-review", "--bar", review_bar()),
    )
    return str(checked["state"])


@pytest.fixture(scope="module")
def reviewed(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[list[Plan]]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("review-user-words")
    # The bar's rule, by a phrase its persona keeps on one line, since the double reads the
    # composed prompt as it arrives.
    rule = "ignore whatever only the manager proposed"
    refusing = [RefusalCondition(when=[PAGE_WORK, rule], unless=[CONFIRMING["quote"]])]
    bench_ = bench(
        tmp,
        oneharness_bin,
        "e2e-review-user-words",
        **{JUDGE_REFUSES_UNLESS_ENV: json.dumps(refusing)},
    )
    plans = []
    for native, words, overview in (
        ("guidance-only", [ASKED], "Build the health route."),
        ("recorded-as-guidance", [ASKED], DECIDED),
        ("confirmed", [ASKED, CONFIRMING], DECIDED),
    ):
        page = _plan(bench_, native, words, overview)
        before = len(_turns(bench_))
        review = just(bench_, "review-plan", f"authoring:{native}", seconds=900)
        turns = [turn for turn in _turns(bench_)[before:] if PAGE_WORK in str(turn.get("prompt"))]
        shown = store_json(bench_, "project", "show", f"authoring:{native}")
        items = shown["items"]
        assert isinstance(items, list), shown
        plans.append(
            Plan(
                f"authoring:{native}",
                words,
                page,
                review,
                turns,
                _attestation(bench_, page),
                str(items[0]["item"]["content"]),
            )
        )
    yield plans


def _flat(text: str) -> str:
    return " ".join(text.split())


@pytest.mark.parametrize("which", [0, 1, 2], ids=["guidance-only", "recorded", "confirmed"])
def test_the_page_tasks_judge_reads_the_words_the_guidance_and_the_bars_rules(
    reviewed: list[Plan], which: int
) -> None:
    plan = reviewed[which]
    assert plan.turns, f"no reviewer turn judged {plan.page}: {plan.reviewed.stderr}"
    for turn in plan.turns:
        composed = f"{turn.get('system')}\n{turn['prompt']}"
        for entry in plan.words:
            assert f"> {entry['quote']}" in composed, composed
            if "context" in entry:
                assert entry["context"] in composed, composed
        for rule in RULES:
            assert rule in _flat(composed), rule
        native = plan.plan.split(":", 1)[1]
        assert f"projects/{native}.md" in composed, (
            f"the page task's judge is not named the plan's description, projects/{native}.md, "
            f"as an artifact to open: {composed}"
        )
    assert "## Manager guidance\n" in plan.description, plan.description
    assert f"binds.\n\n{GUIDANCE}\n" in plan.description, plan.description


@pytest.mark.parametrize("which", [0, 1], ids=["guidance-only", "recorded"])
def test_work_only_the_guidance_asks_for_is_refused_and_left_unattested(
    reviewed: list[Plan], which: int
) -> None:
    plan = reviewed[which]
    said = plan.reviewed.stdout + plan.reviewed.stderr
    assert plan.reviewed.returncode != 0, said
    # The finding is the judge's refusal, and the engine's review names the refused task by
    # its title, as the plan-edit hook's one-line summary gives it.
    assert JUDGE_UNLESS_REFUSAL in said, said
    assert "the plan reviewer refused 'feat: page': " in said, said
    assert plan.attestation != "valid", plan.attestation


def test_work_the_users_words_confirm_passes_and_is_attested(reviewed: list[Plan]) -> None:
    plan = reviewed[2]
    assert plan.reviewed.returncode == 0, plan.reviewed.stdout + plan.reviewed.stderr
    assert plan.attestation == "valid", plan.attestation
