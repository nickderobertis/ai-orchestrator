"""Each plan check is stated once: in the planner's judge or in the plan checklist.

A plan is reviewed by two judges. The planner's reviewer holds it to the `user.persona`
bar of `personas/planner.yaml`, which keeps only what needs judgment — the request read
clause by clause, a split weighed against the parallelism it buys. The plan checklist,
`config/plan-checklist.llmlint.yml`, holds it to the rules a reader settles one document at
a time. A check stated in both drifts, and two tiers judging one property refuse each
other's wording, so this holds the split: the moved checks stay out of the bar, the ones
that need judgment stay in it, the checklist's own rules are exactly the ones the planner's
judge gave up, plus the two that make a plan state what the fragment rules judge, plus the one
that asks which side of a contract owns each decision it encodes, plus the one that holds
every plan document, its registered outputs among them, to the plan as it now stands, and none of
their wording is copied into the documents that instruct a planner, which name each rule
instead.
"""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any

import pytest
import yaml

from orchestrator.root import REPO_ROOT

CONFIG = "config/plan-checklist.llmlint.yml"
PERSONA = "personas/planner.yaml"
BUDGETS_DOC = "docs/budgets.md"

#: The rules the checklist words itself: the nine checks moved out of the planner's judge —
#: the last of them the rule that replaced the one demanding a budget owner's criteria name
#: each budget, once a task's budgets derived their own criteria — then the two that make a
#: plan state the facts a re-declared fragment rule judges, then the one no judge held
#: before it: which side of a contract owns the knowledge each decision it encodes rests on.
#: Last are the four the planning cutover moved into the checklist from the deterministic
#: guards it retired: a criterion about the worker's draft needs its grant, criteria state
#: properties, a task names its unit, and a checklist budget has its owner. The last refuses
#: a plan document describing an earlier version of the plan.
NEW_RULES = (
    "plan_criteria_satisfiable_inside_the_dispatch",
    "plan_criteria_require_realistic_proof",
    "plan_workload_states_numbers",
    "plan_ten_x_names_a_covering_budget",
    "plan_budget_command_measures_its_figure",
    "plan_budget_basis_matches_evidence",
    "plan_budget_inner_measure_has_reason",
    "plan_criteria_omit_repo_wide_budgets",
    "plan_criteria_do_not_restate_budgets",
    "plan_budget_names_its_telemetry_source",
    "plan_budget_measurement_is_decided",
    "seam_decisions_rest_with_their_owner",
    "plan_criteria_draft_needs_its_grant",
    "plan_criteria_state_properties",
    "plan_task_names_its_unit",
    "plan_checklist_budgets_have_owners",
    "plan_describes_only_its_current_version",
)
COMPLETENESS_RULES = NEW_RULES[9:11]
#: The fragment rules re-declared for plans, whose wording stays upstream.
FRAGMENT_RULES = (
    "budgets_track_product_owner_outcomes",
    "budgets_reuse_gate_telemetry",
    "budgets_scoped_to_minimal_tree",
    "budget_commands_measure_directly",
    "tests_hold_no_nonfunctional_thresholds",
    "expensive_tests_stay_behind_their_own_edge",
)

#: What each check that left the bar would say if it came back, by the words only it uses.
#: Read against the bar lower-cased with its whitespace collapsed.
MOVED_FROM_THE_BAR = {
    "plan_criteria_satisfiable_inside_the_dispatch": ("inside its own dispatch",),
    "plan_criteria_require_realistic_proof": ("mock", "internal state", "snapshot"),
    "plan_workload_states_numbers": ("with numbers",),
    "plan_ten_x_names_a_covering_budget": ("10×", "10x"),
    "plan_budget_command_measures_its_figure": ("no command checks",),
    "plan_budget_basis_matches_evidence": ("basis",),
    "plan_budget_inner_measure_has_reason": ("inward",),
    "plan_criteria_omit_repo_wide_budgets": ("repo-wide", "repository-wide"),
    "plan_criteria_do_not_restate_budgets": (
        "its workload in its criteria",
        "figure, threshold or workload",
        "figure, its threshold",
        # The reviewer once flagged a criterion duplicating an owned budget itself, by
        # pointing at the rule, and refused the template's derived criterion for it.
        "only duplicates what a budget the task owns proves",
        "only duplicates an owned budget",
        "is flagged, by pointing at",
    ),
    "budgets_track_product_owner_outcomes": ("second unit", "another budget's figure"),
    "budgets_reuse_gate_telemetry": ("scenario of its own", "standalone-measurement"),
    # Left without moving: the `plan-description` template's schema refuses that shape itself.
    "every concern answered": ("every concern of the checklist",),
}
#: The checks that need judgment and stay with the reviewer, by a phrase each one states.
STAYS_IN_THE_BAR = {
    "every original goal and constraint": "walk the request clause by clause",
    "no clear way to simplify": "no clear way to simplify",
    "criteria that restate the task": "criteria that restate the task",
    "criteria inspection alone satisfies": "satisfied by inspection",
    "the cheapest-green gap hunt": "an agent looking for the cheapest green",
    "release adoption": "the plan adopts the release that carries it",
    "a likely concern dismissed": "a concern the workload makes likely and the checklist dismissed",
    "an implied budgets-file change": (
        "a budgets-file change the budgets imply and no budget states"
    ),
    "a target quietly loosened": "a requested target quietly loosened rather than escalated",
    "an unrecorded exception": "reject an exception only when it is **unrecorded**",
    "a plan never refused for following a manager ruling": (
        "**a plan is never refused for following a manager ruling.**"
    ),
    "a ruling judged wrong declined to the manager": (
        "run the decline command your instructions name with the ruling's reference and a "
        "concrete reason it fails the user's goal"
    ),
    "a disagreement without a concrete reason not raised": (
        "a disagreement with no concrete reason is not raised at all"
    ),
    "a ruling without its reference refused on that alone": (
        "inside a run, a manager ruling recorded without its reference is refused on that "
        "missing prerequisite alone, the finding naming exactly which ruling lacks it"
    ),
    "outside a run the verdict names, quotes and reasons": (
        "your printed verdict is the only route: it names the ruling, quotes it and gives the "
        "concrete reason"
    ),
    "the notes are guidance, never restated": (
        "a task is never refused for not restating one of their demands"
    ),
    "the flow owns its later stages": (
        "**what the planning flow does after the planner settles is the flow's, never the "
        "planner's**"
    ),
    "only the user's own words exempt": (
        "only a decision the plan attributes to the user's own words"
    ),
    "the acceptance standard": "accept nothing until all six hold",
    "budget restatement left to the checklist": (
        "whether a criterion repeats a budget the task owns is never yours to judge"
    ),
    "the derived budget criteria never refused": (
        "are the template's and not the author's, so none of them is ever a ground for "
        "refusing the task under any point of this bar"
    ),
}
#: What the bar said when a manager ruling was a ground for refusal, held absent: one plan
#: bounced five times on a ruling whose disagreement never reached the manager.
RULING_REFUSAL_RETIRED = (
    "being ruled does not make it right",
    "a manager's ruling is judged on its merits",
    "a manager's ruling included, holds up on its merits",
)
#: Each later stage of the planning flow the bar names as the flow's, and the planner's own
#: check beside them.
FLOW_STAGES = (
    "running the spikes",
    "finalizing the plan from their reports",
    "`onepipeline plan check`",
    "`review-plan`'s judged review and its attestations",
    "the design document",
    "the board copy",
    "the user's approval",
    "`just check-plan` after each create or regenerate",
)
#: What the planner's prompt said when it asked a planner to restate the notes' demands.
RESTATEMENT_ASKED = (
    "owes, in that list, the checks",
    "nothing outside that list will state a verification demand",
)

#: The invariant of each rule the checklist applies, as the planner's instructions have
#: stated it in their own words: a pointer names the rule and leaves the invariant to the
#: checklist, so none of these belongs in `system_prompt` or `docs/budgets.md`. Read against
#: each document lower-cased with its whitespace collapsed.
RESTATEMENTS = {
    "plan_workload_states_numbers": ("with numbers", "in numbers"),
    "plan_criteria_satisfiable_inside_the_dispatch": (
        "inside its own dispatch",
        "outside its own dispatch",
        "what that dispatch controls",
        "turns on an external event",
    ),
    "plan_criteria_require_realistic_proof": (
        "the way a user reaches it",
        "the real interface",
        "layer under test",
    ),
    "plan_ten_x_names_a_covering_budget": (
        "naming the budget that covers it",
        "names the budget that covers it",
    ),
    "plan_budget_command_measures_its_figure": ("yields the budget's figure",),
    "plan_budget_basis_matches_evidence": ("what the number actually rests on",),
    "plan_budget_inner_measure_has_reason": (
        "only when the outer one cannot be checked",
        "use an inner measure only",
        "as close as you can to where",
        "as close to that impact as you can",
        "where the product owner feels the impact",
    ),
    "plan_criteria_omit_repo_wide_budgets": (
        "never written into a task's criteria",
        "out of every task's criteria",
    ),
    "plan_criteria_do_not_restate_budgets": (
        "figure, threshold or workload",
        "figure, its threshold",
        "is the one the template derives",
        "never false under this rule",
    ),
    "budgets_track_product_owner_outcomes": (
        "product-owner-level outcome",
        "second unit of the same concern",
        "per-step, per-phase",
    ),
    "budgets_reuse_gate_telemetry": (
        "scenario of its own",
        "telemetry the gate's tests already record",
        "telemetry the gate's tests record",
        "the command analyses the telemetry",
    ),
    "budgets_scoped_to_minimal_tree": (
        "kept in that project's tree",
        "budgets file of the project that owns what it measures",
        "must always be checked goes in the root file",
    ),
    "budget_commands_measure_directly": ("runner every budget shares",),
    "tests_hold_no_nonfunctional_thresholds": ("cost figure against a bound",),
    "expensive_tests_stay_behind_their_own_edge": ("graph edge of its own",),
}
#: The facts a plan has to state for the two completeness rules, which the planner's
#: instructions tell it to state: they are what a fragment rule judges, not either rule's
#: invariant, so they stay in `system_prompt` beside the pointers.
COMPLETENESS_FACTS = (
    "the test targets whose runs record what each telemetry budget's command reads",
    "the project that registers it in its budgets file",
    "one way each budget's figure is taken",
)
#: How many consecutive words of a rule's description make a restatement of it.
RESTATED_WORDS = 8


def _flat(prose: str) -> str:
    return " ".join(prose.lower().split())


def _words(prose: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", prose.lower())


def _shingles(prose: str) -> set[tuple[str, ...]]:
    words = _words(prose)
    return {tuple(words[at : at + RESTATED_WORDS]) for at in range(len(words) - RESTATED_WORDS + 1)}


def _text(document: str) -> str:
    return (REPO_ROOT / document).read_text(encoding="utf-8")


def _rules() -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = yaml.safe_load(_text(CONFIG))["rules"]
    return rules


def _persona() -> dict[str, Any]:
    persona: dict[str, Any] = yaml.safe_load(_text(PERSONA))
    return persona


def _bar() -> str:
    return _flat(_persona()["user"]["persona"])


def _instructing_documents() -> dict[str, str]:
    """Every document that instructs a planner or renders what it writes."""
    templates = sorted((REPO_ROOT / "templates").rglob("*"))
    return {
        PERSONA: _text(PERSONA),
        BUDGETS_DOC: _text(BUDGETS_DOC),
        **{
            str(path.relative_to(REPO_ROOT)): path.read_text(encoding="utf-8")
            for path in templates
            if path.is_file()
        },
    }


def test_the_checklist_words_exactly_the_rules_the_planners_judge_gave_up() -> None:
    worded = [rule["name"] for rule in _rules() if not rule.get("override")]
    assert sorted(worded) == sorted(NEW_RULES), (
        f"{CONFIG} words {sorted(worded)} itself, where it words exactly the nine checks "
        "moved out of the planner's judge, the two completeness rules, the seam-ownership rule "
        "and the four the planning cutover moved in, and the current-version rule"
    )
    for rule in _rules():
        assert rule.get("agent") == "plan", f"{rule['name']} is not judged under the plan agent"
        if rule.get("override"):
            assert "description" not in rule, (
                f"{rule['name']} re-declares a fragment rule with a description of its own; "
                "its one wording stays upstream"
            )
        else:
            assert str(rule.get("description", "")).strip(), f"{rule['name']} states nothing"


def test_the_fragment_rules_re_declared_for_plans_are_judged() -> None:
    judged = {
        rule["name"]
        for rule in _rules()
        if rule.get("override") and rule.get("relevance") is not False
    }
    assert judged == set(FRAGMENT_RULES), judged


@pytest.mark.parametrize("check", sorted(MOVED_FROM_THE_BAR))
def test_a_moved_check_stays_out_of_the_planners_judge(check: str) -> None:
    bar = _bar()
    back = [phrase for phrase in MOVED_FROM_THE_BAR[check] if phrase in bar]
    assert not back, (
        f"{PERSONA}'s `user.persona` bar states {back}, the check {check!r} the plan "
        "checklist holds; a check stated in both drifts, so leave it to the checklist"
    )


@pytest.mark.parametrize("check", sorted(STAYS_IN_THE_BAR))
def test_a_check_that_needs_judgment_stays_in_the_planners_judge(check: str) -> None:
    assert _flat(STAYS_IN_THE_BAR[check]) in _bar(), (
        f"{PERSONA}'s `user.persona` bar no longer states {check!r}, which needs judgment "
        "no checklist rule can encode"
    )


@pytest.mark.parametrize("rule", NEW_RULES)
def test_a_rules_wording_is_stated_only_in_the_checklist(rule: str) -> None:
    (declared,) = [found for found in _rules() if found["name"] == rule]
    wording = _shingles(str(declared["description"]))
    for document, prose in _instructing_documents().items():
        copied = sorted(wording & _shingles(prose))
        assert not copied, (
            f"{document} restates {rule}'s description ({' '.join(copied[0])!r}); name the "
            f"rule in {CONFIG} instead of copying its wording"
        )


@pytest.mark.parametrize("rule", NEW_RULES + FRAGMENT_RULES)
def test_the_planners_instructions_name_every_rule_the_checklist_applies(rule: str) -> None:
    assert f"`{rule}`" in _persona()["system_prompt"], (
        f"{PERSONA}'s `system_prompt` never names {rule}, so a planner meets it first as a "
        "refusal rather than as an instruction"
    )


@pytest.mark.parametrize("rule", COMPLETENESS_RULES)
def test_the_budgets_page_points_at_each_completeness_rule(rule: str) -> None:
    assert f"`{rule}`" in _text(BUDGETS_DOC), f"{BUDGETS_DOC} does not name {rule}"


@pytest.mark.parametrize("rule", sorted(RESTATEMENTS))
def test_the_planners_instructions_point_at_a_rule_rather_than_restating_it(rule: str) -> None:
    documents = {"system_prompt": _persona()["system_prompt"], BUDGETS_DOC: _text(BUDGETS_DOC)}
    for document, prose in documents.items():
        restated = [phrase for phrase in RESTATEMENTS[rule] if phrase in _flat(prose)]
        assert not restated, (
            f"{document} restates {rule}'s invariant ({restated}); name the rule and leave "
            f"its invariant to {CONFIG}"
        )


@pytest.mark.parametrize("fact", COMPLETENESS_FACTS)
def test_the_planner_is_told_the_facts_the_completeness_rules_ask_for(fact: str) -> None:
    assert fact in _flat(_persona()["system_prompt"]), (
        f"{PERSONA}'s `system_prompt` no longer tells a planner to state {fact!r}"
    )


@pytest.mark.parametrize("retired", RULING_REFUSAL_RETIRED)
def test_the_bar_no_longer_makes_a_manager_ruling_a_ground_for_refusal(retired: str) -> None:
    for field in ("persona", "done_when"):
        assert retired not in _flat(str(_persona()["user"][field])), (
            f"{PERSONA}'s `user.{field}` says {retired!r} again, which refuses a plan for "
            "following a manager ruling instead of raising the disagreement to the manager"
        )


def test_the_completion_clause_states_how_a_ruling_disagreement_reaches_the_manager() -> None:
    done_when = _flat(str(_persona()["user"]["done_when"]))
    for stated in (
        "no part of the plan is refused for following a manager ruling",
        "declines it through the decline command its instructions name",
        "reference and a concrete reason",
        "names the ruling in its printed verdict, quotes it and gives that reason",
        "recorded without its reference is refused on that prerequisite alone, naming the ruling",
        "the user's own words binds and is exempt",
    ):
        assert stated in done_when, f"{PERSONA}'s `user.done_when` no longer says {stated!r}"


@pytest.mark.parametrize("stage", FLOW_STAGES)
def test_the_bar_names_each_later_stage_the_planning_flow_owns(stage: str) -> None:
    assert _flat(stage) in _bar(), (
        f"{PERSONA}'s `user.persona` no longer names {stage!r} among what the planning flow "
        "owns, so a reviewer may demand it of the planner"
    )


@pytest.mark.parametrize("asked", RESTATEMENT_ASKED)
def test_the_planners_prompt_no_longer_asks_for_the_notes_restated(asked: str) -> None:
    assert asked not in _flat(_persona()["system_prompt"]), (
        f"{PERSONA}'s `system_prompt` asks a planner to restate the operational notes' "
        f"demands again ({asked!r}); they are guidance every task carries, never criteria"
    )


def test_the_planners_prompt_records_every_manager_rulings_reference_in_decided() -> None:
    assert "with every manager ruling's reference beside it" in _flat(
        _persona()["system_prompt"]
    ), f"{PERSONA}'s `system_prompt` no longer records a manager ruling's reference in Decided"


#: The one rule judging a plan's registered outputs, and a path of each record kind the review
#: lays out: a task, a description, and an output at `documents/<document native id>.md`.
CURRENT_VERSION_RULE = "plan_describes_only_its_current_version"
TASK_PATH = "tasks/some-task.md"
DESCRIPTION_PATH = "projects/some-plan.md"
DOCUMENT_PATH = "documents/some-plan-design.md"
#: What the planner's prompt said when it offered keeping an earlier visual report beside a
#: separately named current one, which leaves the plan holding its own earlier version.
SEPARATE_REPORT_OFFERED = (
    "separately named complete report",
    "preserving the original report",
)


def _listed(path: str) -> list[str]:
    """The rules this checkout's pinned `llmlint rules` lists over the checklist for ``path``."""
    listed = subprocess.run(
        [
            str(REPO_ROOT / ".venv" / "bin" / "llmlint"),
            "rules",
            "-c",
            CONFIG,
            "--files",
            path,
            "--format",
            "json",
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert listed.returncode == 0, listed.stderr
    return [rule["name"] for rule in json.loads(listed.stdout)["rules"]]


def test_the_current_version_rule_is_judged_by_line_for_the_plan_agent() -> None:
    (declared,) = [found for found in _rules() if found["name"] == CURRENT_VERSION_RULE]
    assert declared["agent"] == "plan", declared
    assert declared.get("require_line_attribution") is True, (
        f"{CURRENT_VERSION_RULE} reports no line, so its finding cannot name the passage"
    )


@pytest.mark.parametrize("path", [TASK_PATH, DESCRIPTION_PATH, DOCUMENT_PATH])
def test_llmlint_lists_the_current_version_rule_for_every_plan_record(path: str) -> None:
    assert CURRENT_VERSION_RULE in _listed(path), (
        f"`llmlint rules` over {CONFIG} does not list {CURRENT_VERSION_RULE} for {path}"
    )


def test_a_registered_output_is_judged_by_the_current_version_rule_alone() -> None:
    assert _listed(DOCUMENT_PATH) == [CURRENT_VERSION_RULE], (
        f"`llmlint rules` over {CONFIG} lists other rules for {DOCUMENT_PATH}; only "
        f"{CURRENT_VERSION_RULE} selects a plan's registered outputs"
    )


@pytest.mark.parametrize("offered", SEPARATE_REPORT_OFFERED)
def test_the_planner_renders_a_revised_visual_report_in_place(offered: str) -> None:
    assert offered not in _flat(_persona()["system_prompt"]), (
        f"{PERSONA}'s `system_prompt` offers {offered!r} again, keeping an earlier version of "
        "the plan's visual report beside the current one"
    )
