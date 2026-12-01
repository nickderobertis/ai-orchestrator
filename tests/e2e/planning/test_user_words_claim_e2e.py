"""A plan's description carries its planning project's claim of whose words its quotes are.

`just plan` records `{session, quotes}` as the planning project's `onepipeline.user_words`, and
the planner copies it, unchanged, onto the description. `scripts/plan-user-words-check.sh`
refuses a description rendered under the current `plan-description` that holds no claim, whose
claimed quotes differ from its `user_words` answer's, or whose session differs from the
planning project's; the engine's `plan check` and launch refuse a claim any of whose quotes is
not among the named session's user turns in oneharness's history, whichever session launches.

Each plan is drafted as the doubled planner drafts one (`drafting.plan_commands`) beside the
planning project `just plan` records, and is checked by `just check-plan` and by the launch
gate, `just orchestrate` of its reviewed, design-approved board copy. The same plan is accepted
by both once its words are recorded and its records agree — launched by the manager's session
and by another session alike — and a plan whose description was rendered under the
`plan-description` this host had before it asked for the claim
(`tests/fixtures/pre-claim-templates/`) is accepted with none. Only the paid model is doubled,
as `planning_bench` doubles it; every words record is written by the committed recording hook.
"""

from __future__ import annotations

import json
import shlex
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import plan_words
import pytest
import user_turns
from drafting import BRIEF_GUIDANCE, RESOLVE, STORE, claim, claim_record, plan_commands
from planning_bench import Bench, bench, just, run, shown_metadata, store_json
from test_user_words_check_e2e import EARLIER, _launchable_copy, _record_brief

from orchestrator.root import REPO_ROOT

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("words-claim")]

#: The manager session the briefs were written in, and another session.
SESSION = "e2e-user-words-check"
ANOTHER = "e2e-user-words-claim-another"
#: The check's refusal lines, as the engine prints them.
CHECK = "scripts/plan-user-words-check.sh: "
#: The words of every plan here; the first is recorded only once the journey records it.
WORDS = [
    {"quote": "Claim the words the user typed, and nothing else."},
    {"quote": "An excerpt recorded only once the journey types it."},
]
#: The `plan-description` this host had before it asked for the claim, and its digest.
PRE_CLAIM = REPO_ROOT / "tests/fixtures/pre-claim-templates"
PRE_CLAIM_DIGEST = "sha256:a6e316526e7b58de3719707482743ec0af1391730388aa564a300969eeb1765a"


def _sh(host: Bench, script: str) -> str:
    done = run(host, "bash", "-c", f"set -euo pipefail; {script}", seconds=300)
    assert done.returncode == 0, f"{script}\n{done.stdout}{done.stderr}"
    return done.stdout


def _say(host: Bench, session: str, *texts: str) -> None:
    # llmlint: ignore[tests_mirror_real_usage] A paid model alone types; this runs the real hook.
    user_turns.say(
        session,
        Path(host.environment[user_turns.HISTORY_DIR]),
        *texts,
        checkout=host.checkout,
        base=host.environment,
    )


def _plan(host: Bench, native: str, claimed: plan_words.UserWordsClaim | None) -> str:
    """`authoring:<native>` drafted as the doubled planner drafts it, its description claiming
    ``claimed`` (none when absent), beside the planning project `just plan` records."""
    _record_brief(host, native, EARLIER, WORDS, BRIEF_GUIDANCE)
    block = host.tmp / f"words-{native}.json"
    block.write_text(
        json.dumps({"user_words": WORDS, "manager_guidance": BRIEF_GUIDANCE}), encoding="utf-8"
    )
    task = shlex.quote(str(block.with_name(block.stem + ".task.json")))
    _sh(host, f"jq -e '{{user_words}}' {shlex.quote(str(block))} > {task}")
    if claimed is not None:
        claim_record(block).write_text(json.dumps(claimed), encoding="utf-8")
    for line in plan_commands(native, block):
        _sh(host, line)
    return f"authoring:{native}"


def _pre_claim_description(host: Bench, plan: str) -> str:
    """Re-render ``plan``'s description under the pre-claim `plan-description`, with no claim;
    answers the digest it records."""
    native = plan.split(":", 1)[1]
    templates = shlex.quote(str(PRE_CLAIM))
    relocate = (
        f"jq --arg d {templates} "
        '\'.search_path = [$d] | .path = ($d + "/" + .entry) '
        '| .chain |= map(if .path then .path = ($d + "/" + .name) else . end) | del(.digest)\''
    )
    block = shlex.quote(str(host.tmp / f"words-{native}.json"))
    _sh(
        host,
        f"{RESOLVE} plan-description --json | {relocate} | {STORE} project create authoring "
        f"--id {native} --title {shlex.quote('Health route ' + native)} --template-loader - "
        f"--answers {block} --var 'overview=Add a health route and document it.' "
        "--no-interactive >/dev/null",
    )
    shown = store_json(host, "project", "show", plan)
    template = shown_metadata(shown)["onetaskgraph.template"]
    assert isinstance(template, dict), shown
    return str(template["digest"])


class Gated(NamedTuple):
    """One plan at `just check-plan` and at the launch gate of its board copy."""

    plan: str
    copy: str
    checked: subprocess.CompletedProcess[str]
    launched: subprocess.CompletedProcess[str]


def _gate(host: Bench, plan: str, **environment: str) -> Gated:
    copied = _launchable_copy(host, plan)
    launching = host._replace(environment={**host.environment, **environment})
    return Gated(
        plan,
        copied,
        just(host, "check-plan", plan, seconds=300),
        just(launching, "orchestrate", copied, "--dag-graph", "off", seconds=900),
    )


def _regate(host: Bench, gated: Gated) -> Gated:
    """``gated``'s plan again: `just check-plan`, and its board copy launched again, which
    the refused launch started no run of."""
    return Gated(
        gated.plan,
        gated.copy,
        just(host, "check-plan", gated.plan, seconds=300),
        just(host, "orchestrate", gated.copy, "--dag-graph", "off", seconds=900),
    )


def _in_a_dispatched_step(host: Bench, plan: str) -> subprocess.CompletedProcess[str]:
    """`just check-plan` as a run's command step, as a planner dispatch's own `check` step
    runs it: in the environment the launch builds for what it dispatches, not the manager's."""
    native = f"{plan.split(':', 1)[1]}-checking"
    body = host.tmp / f"{native}.md"
    body.write_text("Checks the plan.\n", encoding="utf-8")
    for created in (
        ("project", "create", "authoring", "--id", native, "--title", native)
        + ("--metadata", "onepipeline.schema_version=3"),
        ("task", "create", "authoring", "--project", f"authoring:{native}", "--title", "Check")
        + ("--body-file", str(body), "--metadata", 'onepipeline.id="check"')
        + ("--metadata", 'onepipeline.kind="command"')
        + ("--metadata", f'onepipeline.command=["just", "check-plan", "{plan}"]'),
    ):
        _sh(host, f"{STORE} {shlex.join(created)} --no-interactive >/dev/null")
    return run(
        host,
        *("scripts/onepipeline.sh", "start", f"authoring:{native}"),
        *("--launch-config", "config/onepipeline.workflows.yaml", "--dag-graph", "off"),
        seconds=600,
    )


class Journey(NamedTuple):
    refused: dict[str, Gated]
    accepted: Gated
    in_dispatch: subprocess.CompletedProcess[str]
    accepted_elsewhere: Gated
    pre_claim: Gated
    pre_claim_digest: str


@pytest.fixture(scope="module")
def journey(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Journey]:
    host = bench(tmp_path_factory.mktemp("user-words-claim"), oneharness_bin, SESSION)
    first = str(WORDS[0]["quote"])
    second = str(WORDS[1]["quote"])
    _say(host, SESSION, first)
    # Another session said every word too, so only the check can refuse its claim.
    _say(host, ANOTHER, first, second)
    quotes = [first, second]
    refused = {
        "unrecorded": _gate(host, _plan(host, "claim-unrecorded", claim(SESSION, WORDS))),
        "quotes-differ": _gate(
            host,
            _plan(host, "claim-quotes-differ", {"session": SESSION, "quotes": [first]}),
        ),
        "session-differs": _gate(
            host, _plan(host, "claim-session-differs", {"session": ANOTHER, "quotes": quotes})
        ),
        "missing": _gate(host, _plan(host, "claim-missing", None)),
    }
    # The user types the second excerpt; the same plan, its records agreeing, is accepted.
    _say(host, SESSION, second)
    accepted = _regate(host, refused["unrecorded"])
    in_dispatch = _in_a_dispatched_step(host, accepted.plan)
    elsewhere = _gate(
        host,
        _plan(host, "claim-elsewhere", claim(SESSION, WORDS)),
        CLAUDE_CODE_SESSION_ID=ANOTHER,
    )
    pre_plan = _plan(host, "claim-pre", None)
    digest = _pre_claim_description(host, pre_plan)
    pre_claim = _gate(host, pre_plan)
    try:
        yield Journey(refused, accepted, in_dispatch, elsewhere, pre_claim, digest)
    finally:
        for one in sorted(path.name for path in host.runs.iterdir()) if host.runs.is_dir() else []:
            if not one.startswith("."):
                just(host, "stop", one, seconds=120)


def _said(done: subprocess.CompletedProcess[str]) -> str:
    return done.stdout + done.stderr


def _refused_by_check(done: subprocess.CompletedProcess[str], plan: str, defect: str) -> None:
    assert done.returncode != 0, _said(done)
    lines = [line for line in _said(done).splitlines() if CHECK in line]
    assert [line for line in lines if f"{plan}: " in line and defect in line], _said(done)


@pytest.mark.parametrize("where", ["checked", "launched"])
def test_a_claimed_quote_the_session_never_said_is_refused_naming_it(
    journey: Journey, where: str
) -> None:
    done = getattr(journey.refused["unrecorded"], where)
    assert done.returncode != 0, _said(done)
    assert str(WORDS[1]["quote"]) in _said(done), _said(done)
    assert SESSION in _said(done), _said(done)


@pytest.mark.parametrize("where", ["checked", "launched"])
@pytest.mark.parametrize(
    ("case", "defect"),
    [
        ("quotes-differ", "onepipeline.user_words quotes differ from the quotes of its user_words"),
        ("session-differs", f"onepipeline.user_words session {json.dumps(ANOTHER)} differs"),
        ("missing", "holds no onepipeline.user_words claim"),
    ],
)
def test_a_description_whose_claim_disagrees_is_refused_naming_the_record(
    journey: Journey, where: str, case: str, defect: str
) -> None:
    gated = journey.refused[case]
    # Each gate names the record it read: the plan at `check-plan`, its board copy at launch.
    named = gated.plan if where == "checked" else gated.copy
    _refused_by_check(getattr(gated, where), named, defect)


@pytest.mark.parametrize("where", ["checked", "launched"])
def test_the_plan_is_accepted_once_its_words_are_recorded_and_its_records_agree(
    journey: Journey, where: str
) -> None:
    for gated in (journey.accepted, journey.accepted_elsewhere):
        done = getattr(gated, where)
        assert done.returncode == 0, _said(done)
        assert CHECK not in _said(done), _said(done)


@pytest.mark.parametrize("where", ["checked", "launched"])
def test_a_description_rendered_before_the_claim_is_accepted_without_one(
    journey: Journey, where: str
) -> None:
    assert journey.pre_claim_digest == PRE_CLAIM_DIGEST
    done = getattr(journey.pre_claim, where)
    assert done.returncode == 0, _said(done)
    assert CHECK not in _said(done), _said(done)


def test_a_dispatchs_own_check_reads_the_history_the_managers_session_wrote(
    journey: Journey,
) -> None:
    """The words recorded in the manager's environment verify in a dispatch's environment."""
    done = journey.in_dispatch
    assert done.returncode == 0, _said(done)
    assert "1/1 done" in _said(done), _said(done)
