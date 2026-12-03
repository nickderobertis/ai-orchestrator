"""`scripts/plan-user-words-check.sh` holds every plan to the user's words its brief recorded.

Each plan here is rendered from one brief's answers as the doubled planner renders one: its
description and two tasks through this host's `plan-description` and `plan-task` templates,
with the brief's `user_words` and `manager_guidance` as their answers. Beside it sits the
planning project `just plan` records for that brief, created from
`templates/planning/planning.md.j2` with the brief template's own rendering and answers, the
record `test_planning_without_spikes_e2e.py` shows the real recipe writing. The check is
driven at all four places it runs:

* `just check-plan`;
* the planning flow's `check` step and the finishing flow's, each the command its member of a
  project rendered from that flow's template states, run as the engine runs it;
* the launch gate, `just orchestrate`, under `config/onepipeline.launch.yaml`.

Each accepts the plan, and each refuses, naming the record and the defect, every variant of
it: an entry dropped from the description or from one task, one task's entries reordered,
one quote or one context altered by one character, the guidance altered, and `user_words`
or `manager_guidance` stripped from a record's stored answers. A `done` or `cancelled` task
answering no words is accepted, and an open one refused. Two planning projects recording
different answers hold the plan to the more recent. At the launch gate, a copy of the plan in
a second source is held to the brief answers of the authoring plan it was copied from.

A plan rendered under the templates as they stood before `user_words` (the committed
`tests/fixtures/legacy-user-words-plan/`) passes the check, and the engine's own load refuses
it only as a rendering to regenerate, never for the user's words; regenerated with its
`user_words` supplied, it passes `just check-plan` and starts under `just orchestrate`. A
shipped example plan, rendered under a template older still, passes the check too: it exempts
exactly the digests those templates resolved to before `user_words`, and a record naming any
other digest, one nobody listed included, is held to every rule.

A `user_words` answer not of the brief template's shape — an entry carrying a key the
schema does not declare — is refused at every place the check runs, held to that schema by the
plan store's `template validate --partial`.

A copy whose origin is withheld, of a plan drafted in a local source other than `authoring`,
is read through that source's copy links, past a local source whose root does not exist yet:
it is accepted, and refused when the original's task differs from its description. The plan
store finds the original by its own metadata match on the copy link — `project list
--metadata onetaskgraph.copies/<copy's source>=<copy>`, and `task list --metadata` the same
way for each task — which the bench's store records, never listing a source whole. A local
source unreadable for any other reason, or a configuration the store cannot read, stops the
check, naming what it could not read.

The recipes, wrapper scripts, engine and plan store are real; only the paid model is doubled,
as `planning_bench` doubles it.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import pytest
import user_turns
import yaml
from drafting import (
    BRIEF_GUIDANCE,
    BRIEF_WORDS,
    RESOLVE,
    STORE,
    brief_answers,
    claim,
    claim_record,
    plan_commands,
    plan_title,
)
from planning_bench import BOARD, Bench, bench, just, local_source, run, store_json, store_setting
from project_fixtures import attested_reviewed, designed

from orchestrator.root import REPO_ROOT

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("planning")]

#: The refusal lines the check prints through the engine.
CHECK = "scripts/plan-user-words-check.sh: "
#: The four places the check runs.
ENTRY_POINTS = ("check-plan", "planning-check", "finishing-check", "launch")
#: The planning stamps, oldest first, `just plan`'s `<native>-planning-<YYYYmmddHHMMSS>`.
EARLIER, LATER = "20261129000001", "20261129000002"
#: The answers of a second brief for the same plan, differing from `BRIEF_WORDS`.
OTHER_WORDS = [{"quote": "Give the service a readiness route instead."}]
#: The manager session every brief of this journey was written in, which said its words.
SESSION = "e2e-user-words-check"
#: The legacy fixture plan, rendered under the templates before `user_words`.
LEGACY = REPO_ROOT / "tests/fixtures/legacy-user-words-plan"
#: A shipped example plan, whose description names a digest older than the legacy fixture's.
EXAMPLE = "examples:scheduler-research"
#: The local source a plan drafted in `board` is copied into with its origin withheld.
RELAY = "relay"
#: The user-words check, as a launch config's `checks` registers it.
CHECK_SCRIPT = "scripts/plan-user-words-check.sh"
#: That example's records: its description and its tasks.
EXAMPLE_RECORDS = (
    REPO_ROOT / "examples/projects/scheduler-research.md",
    REPO_ROOT / "examples/tasks/scheduler-research",
)


def _sh(bench_: Bench, script: str) -> str:
    done = run(bench_, "bash", "-c", f"set -euo pipefail; {script}", seconds=300)
    assert done.returncode == 0, f"{script}\n{done.stdout}{done.stderr}"
    return done.stdout


# `Any`: the plan store's JSON records, which this journey reads by key and never types.
def _listed(answer: dict[str, object]) -> list[dict[str, Any]]:
    items = answer.get("items")
    assert isinstance(items, list), answer
    return items


def _record_brief(
    bench_: Bench, native: str, stamp: str, words: list[dict[str, str]], guidance: str
) -> str:
    """The planning project `just plan` records for a brief of ``words`` and ``guidance``:
    the brief template's rendering and answers, as the recipe gives them. Answers its id."""
    answers = bench_.tmp / f"{native}-{stamp}.brief.yaml"
    answers.write_text(yaml.safe_dump(brief_answers(native, words, guidance)), encoding="utf-8")
    recorded = bench_.tmp / f"{native}-{stamp}.planning.json"
    project = f"{native}-planning-{stamp}"
    _sh(
        bench_,
        f"{STORE} template render templates/brief.md.j2 --answers {shlex.quote(str(answers))} "
        "--json --no-interactive | jq '{brief_text: .body, user_words: .answers.user_words, "
        f"manager_guidance: .answers.manager_guidance}}' > {shlex.quote(str(recorded))}; "
        f"{STORE} project create authoring --id {project} "
        f"--title {shlex.quote(plan_title(native) + ' planning')} "
        "--template templates/planning/planning.md.j2 --metadata onepipeline.schema_version=3 "
        f"--metadata {shlex.quote('onepipeline.user_words=' + json.dumps(claim(SESSION, words)))} "
        f"--answers {shlex.quote(str(recorded))} --var plan=authoring:{native} "
        f"--var native={native} --var {shlex.quote('plan_title=' + plan_title(native))} "
        f"--var brief={shlex.quote(str(answers))} --var destination={BOARD} "
        "--var checklist=C --no-interactive >/dev/null",
    )
    return f"authoring:{project}"


def _draft(
    bench_: Bench,
    native: str,
    words: list[dict[str, str]],
    guidance: str,
    source: str = "authoring",
) -> str:
    """`<source>:<native>`, its description and two tasks answering ``words`` and
    ``guidance`` exactly as the doubled planner answers its draft task's block; drafted in
    ``source`` by the same commands, so its original record may live outside `authoring`."""
    block = bench_.tmp / f"words-{native}.json"
    block.write_text(
        json.dumps({"user_words": words, "manager_guidance": guidance}), encoding="utf-8"
    )
    # The planning project's claim, which the draft copies onto the description unchanged.
    claim_record(block).write_text(json.dumps(claim(SESSION, words)), encoding="utf-8")
    _sh(
        bench_,
        f"jq -e '{{user_words}}' {shlex.quote(str(block))} > "
        f"{shlex.quote(str(block.with_name(block.stem + '.task.json')))}",
    )
    for line in plan_commands(native, block):
        _sh(
            bench_,
            line.replace(" create authoring ", f" create {source} ").replace(
                f"authoring:{native}", f"{source}:{native}"
            ),
        )
    return f"{source}:{native}"


def _tasks(bench_: Bench, plan: str) -> dict[str, dict[str, Any]]:
    """``plan``'s tasks by node id, each the store's JSON record as `_listed` reads it."""
    source = plan.split(":", 1)[0]
    listed = store_json(bench_, "task", "list", "--source", source, "--project", plan)
    return {str(one["item"]["metadata"]["onepipeline.id"]): one for one in _listed(listed)}


def _render_task(bench_: Bench, task: str, words: list[dict[str, str]]) -> None:
    """Regenerate ``task`` through `plan-task` answering ``words``, its other answers kept."""
    _sh(
        bench_,
        f"{RESOLVE} plan-task --json | {STORE} task render {task} --template-loader - "
        f"--var {shlex.quote('user_words=' + json.dumps(words))} --no-interactive >/dev/null",
    )


#: Past Linux's 128 KiB limit on one argument, so an answer handed to a tool as one fails to
#: `exec` rather than being read.
LARGE_ANSWER = "x" * (200 * 1024)


def _render_large(bench_: Bench, task: str) -> None:
    """Regenerate ``task`` through `plan-task` with a `what` answer of `LARGE_ANSWER`, its
    other answers kept, through an answers file as a planner's own large answer arrives."""
    answers = bench_.tmp / f"large-{task.replace(':', '-')}.json"
    answers.write_text(json.dumps({"what": LARGE_ANSWER}), encoding="utf-8")
    _sh(
        bench_,
        f"{RESOLVE} plan-task --json | {STORE} task render {task} --template-loader - "
        f"--answers {shlex.quote(str(answers))} --no-interactive >/dev/null",
    )


def _render_description(bench_: Bench, plan: str, name: str, value: object) -> None:
    """Regenerate ``plan``'s description answering ``name`` with ``value``."""
    answer = value if isinstance(value, str) else json.dumps(value)
    _sh(
        bench_,
        f"{RESOLVE} plan-description --json | {STORE} project render {plan} --template-loader - "
        f"--var {shlex.quote(f'{name}={answer}')} --no-interactive >/dev/null",
    )


# llmlint: ignore-block[tests_mirror_real_usage] The acceptance criteria name records whose
# stored answers lack `user_words` or `manager_guidance`, a state no plan-store verb can
# produce: the templates refuse a rendering without either, so this edits the stored answers
# block as a hand edit or an older tool leaves it, and the store's own `answers` verb reads it back.
def _strip(bench_: Bench, kind: str, record: str, key: str) -> None:
    """Remove ``key`` from ``record``'s stored template answers, its body left as rendered."""
    shown = store_json(bench_, kind, "show", record)
    path = Path(str(_listed(shown)[0]["item"]["location"]["path"]))
    text = path.read_text(encoding="utf-8")
    marker = "<!-- onetaskgraph:template-answers\n"
    head, rest = text.split(marker, 1)
    block, tail = rest.split("\n-->", 1)
    answers = yaml.safe_load(block)
    del answers[key]
    stored = yaml.safe_dump(answers, sort_keys=True, allow_unicode=True).rstrip("\n")
    path.write_text(f"{head}{marker}{stored}\n-->{tail}", encoding="utf-8")
    assert key not in store_json(bench_, kind, "answers", record), path.read_text("utf-8")


def _misshape(bench_: Bench, record: str) -> None:
    """Give each entry of the task ``record``'s stored `user_words` a key the brief's schema
    does not declare, its body left as rendered."""
    shown = store_json(bench_, "task", "show", record)
    path = Path(str(_listed(shown)[0]["item"]["location"]["path"]))
    text = path.read_text(encoding="utf-8")
    marker = "<!-- onetaskgraph:template-answers\n"
    head, rest = text.split(marker, 1)
    block, tail = rest.split("\n-->", 1)
    answers = yaml.safe_load(block)
    answers["user_words"] = [{**entry, "said_by": "the user"} for entry in answers["user_words"]]
    stored = yaml.safe_dump(answers, sort_keys=True, allow_unicode=True).rstrip("\n")
    path.write_text(f"{head}{marker}{stored}\n-->{tail}", encoding="utf-8")
    stored_words = store_json(bench_, "task", "answers", record)["user_words"]
    assert isinstance(stored_words, list) and stored_words[0]["said_by"], stored_words


# llmlint: ignore-end[tests_mirror_real_usage]


#: The variable the bench's traced plan store appends each argv it is run with to.
STORE_TRACE_ENV = "USER_WORDS_STORE_TRACE"


def _traced_store(bench_: Bench) -> None:
    """Replace the bench copy's `onetaskgraph` link with the real binary behind a trace."""
    link = bench_.checkout / ".venv" / "bin" / "onetaskgraph"
    link.unlink()
    link.write_text(
        "#!/bin/sh\n"
        f'[ -z "${{{STORE_TRACE_ENV}:-}}" ] || printf \'%s\\n\' "$*" >>"${STORE_TRACE_ENV}"\n'
        f'exec {shlex.quote(str(REPO_ROOT / ".venv" / "bin" / "onetaskgraph"))} "$@"\n',
        encoding="utf-8",
    )
    link.chmod(0o755)


def _step(bench_: Bench, project: str) -> list[str]:
    """The `check` member's command of the flow project ``project``, as rendered."""
    members = _listed(
        store_json(bench_, "task", "list", "--source", "authoring", "--project", project)
    )
    (command,) = [
        one["item"]["metadata"]["onepipeline.command"]
        for one in members
        if one["item"]["metadata"].get("onepipeline.id") == "check"
    ]
    return [str(word) for word in command]


def _finishing(bench_: Bench, native: str) -> str:
    """The finishing project `just finish-plan` creates for `authoring:<native>`."""
    project = f"{native}-finishing-{LATER}"
    _sh(
        bench_,
        f"{STORE} project create authoring --id {project} --title 'Finishing' "
        "--template templates/planning/finishing.md.j2 --metadata onepipeline.schema_version=3 "
        f"--var plan=authoring:{native} --var native={native} --var plan_title=Finishing "
        f"--var brief_text=B --var destination={BOARD} --no-interactive >/dev/null",
    )
    return f"authoring:{project}"


class Checked(NamedTuple):
    """One plan's outcome at each place the check runs."""

    plan: str
    at: dict[str, subprocess.CompletedProcess[str]]


def _check(bench_: Bench, plan: str, planning: str, *, launch: bool = True) -> Checked:
    """``plan`` at every place the check runs, ``planning`` the planning project whose
    `check` step is run."""
    native = plan.split(":", 1)[1]
    at = {
        "check-plan": just(bench_, "check-plan", plan, seconds=300),
        "planning-check": run(bench_, *_step(bench_, planning), seconds=300),
        "finishing-check": run(bench_, *_step(bench_, _finishing(bench_, native)), seconds=300),
    }
    if launch:
        at["launch"] = just(bench_, "orchestrate", plan, "--dag-graph", "off", seconds=900)
    return Checked(plan, at)


def _refusals(done: subprocess.CompletedProcess[str]) -> list[str]:
    return [
        line.split(CHECK, 1)[1]
        for line in (done.stdout + done.stderr).splitlines()
        if CHECK in line
    ]


#: Each variant: how it departs from the plan, and the record and defect its refusal names,
#: `{plan}` and `{<node>}` standing for the plan's id and a task's.
VARIANTS: dict[str, tuple[str, str]] = {
    "description-drops-an-entry": ("{plan}", "user_words differ from the brief answers"),
    "task-drops-an-entry": ("{route}", "user_words differ from the description"),
    "task-reorders-its-entries": ("{docs}", "user_words differ from the description"),
    "quote-altered": ("{plan}", "user_words differ from the brief answers"),
    "context-altered": ("{route}", "user_words differ from the description"),
    "guidance-altered": ("{plan}", "manager_guidance differs from the brief answers"),
    "task-answers-stripped": ("{route}", "the task answers no user_words"),
    "description-answers-stripped": ("{plan}", "the description answers no user_words"),
    "guidance-stripped": ("{plan}", "the description answers no manager_guidance"),
    "task-answers-misshaped": ("{route}", "entries not of the brief's shape"),
}


def _vary(bench_: Bench, variant: str, plan: str) -> None:
    tasks = {node: str(one["id"]) for node, one in _tasks(bench_, plan).items()}
    one_off = [dict(entry) for entry in BRIEF_WORDS]
    match variant:
        case "description-drops-an-entry":
            _render_description(bench_, plan, "user_words", BRIEF_WORDS[:-1])
        case "task-drops-an-entry":
            _render_task(bench_, tasks["route"], BRIEF_WORDS[1:])
        case "task-reorders-its-entries":
            _render_task(bench_, tasks["docs"], list(reversed(BRIEF_WORDS)))
        case "quote-altered":
            one_off[0]["quote"] = one_off[0]["quote"][:-1] + "!"
            _render_description(bench_, plan, "user_words", one_off)
        case "context-altered":
            one_off[1]["context"] = one_off[1]["context"][:-1] + "!"
            _render_task(bench_, tasks["route"], one_off)
        case "guidance-altered":
            _render_description(bench_, plan, "manager_guidance", BRIEF_GUIDANCE + ".")
        case "task-answers-stripped":
            _strip(bench_, "task", tasks["route"], "user_words")
        case "description-answers-stripped":
            _strip(bench_, "project", plan, "user_words")
        case "guidance-stripped":
            _strip(bench_, "project", plan, "manager_guidance")
        case "task-answers-misshaped":
            _misshape(bench_, tasks["route"])


class Journey(NamedTuple):
    """Every plan the journey checked, read back before the bench goes."""

    bench: Bench
    base: Checked
    variants: dict[str, Checked]
    task_ids: dict[str, dict[str, str]]
    closed: Checked
    open_task: Checked
    held_to_later: Checked
    later_matches: Checked
    copy_differs: subprocess.CompletedProcess[str]
    copy_matches: subprocess.CompletedProcess[str]
    legacy_checked: subprocess.CompletedProcess[str]
    legacy_loaded: subprocess.CompletedProcess[str]
    legacy_launched: subprocess.CompletedProcess[str]
    regenerated_checked: subprocess.CompletedProcess[str]
    regenerated_launched: subprocess.CompletedProcess[str]
    unknown_stripped: Checked
    unknown_altered: Checked
    unknown_altered_task: str
    unknown_digests: set[str]
    example_checked: subprocess.CompletedProcess[str]
    relayed: subprocess.CompletedProcess[str]
    relayed_differs: subprocess.CompletedProcess[str]
    relayed_differs_task: str
    #: Every plan-store argv the accepted relayed copy's check ran, and that copy's id.
    relayed_trace: list[str]
    relayed_copy: str
    unreadable_source: subprocess.CompletedProcess[str]
    unlisted_sources: subprocess.CompletedProcess[str]
    #: The same plans checked small and with one task's answers over 128 KiB: accepted, and
    #: with one task dropping an entry, by `(size, outcome)`.
    sized: dict[tuple[str, str], Checked]


def _launchable_copy(bench_: Bench, plan: str) -> str:
    """``plan`` copied into the `board` source, reviewed and with its design approved, as a
    planning run leaves its board copy; answers the copy's id."""
    native = plan.split(":", 1)[1]
    copied = f"{BOARD}:{native}"
    _sh(bench_, f"{STORE} project copy {plan} --to {BOARD} --no-interactive >/dev/null")
    environment = {**bench_.environment}
    rows = [
        {
            "task": str(one["item"]["title"]),
            "delivers": node,
            "depends_on": "none",
            "location": str(one["item"]["location"]["path"]),
        }
        for node, one in _tasks(bench_, copied).items()
    ]
    designed(BOARD, native, rows, environment)
    approved = just(bench_, "approve-design", copied, seconds=300)
    assert approved.returncode == 0, approved.stdout + approved.stderr
    attested_reviewed(copied, environment)
    return copied


# llmlint: ignore-block[tests_mirror_real_usage] The store withholds a copy's origin only
# on a copy to a public destination, which first screens every private source this checkout
# configures, GitHub boards among them, that this offline bench cannot reach; so the origin
# is removed from the private copy's stored metadata instead.
# `tests/e2e/publish_and_landing/test_landing_closes_board_cards_e2e.py` launches a real
# withheld-origin board copy of a `test-fixtures` plan through the same check end to end.
def _relayed_copy(bench_: Bench, plan: str) -> str:
    """``plan`` copied into the `relay` source with every copy's `onetaskgraph.origin`
    withheld, as a public board withholds it; answers the copy's id."""
    copied = json.loads(
        _sh(bench_, f"{STORE} project copy {plan} --to {RELAY} --json --no-interactive")
    )
    for entry in copied["items"]:
        record = str(entry["destination"])
        kind = "project" if record.endswith(plan.split(":", 1)[1]) else "task"
        shown = store_json(bench_, kind, "show", record)
        path = Path(str(_listed(shown)[0]["item"]["location"]["path"]))
        _, front, body = path.read_text(encoding="utf-8").split("---\n", 2)
        header = yaml.safe_load(front)
        assert header["metadata"].pop("onetaskgraph.origin", None) is not None, front
        dumped = yaml.safe_dump(header, sort_keys=False, allow_unicode=True)
        path.write_text(f"---\n{dumped}---\n{body}", encoding="utf-8")
        metadata = _listed(store_json(bench_, kind, "show", record))[0]["item"]["metadata"]
        assert "onetaskgraph.origin" not in metadata, metadata
    return f"{RELAY}:{plan.split(':', 1)[1]}"


# llmlint: ignore-end[tests_mirror_real_usage]


#: The comment a later template version adds, so its chain resolves to a digest nobody listed.
LATER_VERSION = "{# a later template version, whose digest the legacy list never names #}\n"


def _later_templates(bench_: Bench) -> Path:
    """A copy of the bench's templates whose `plan-task` and `plan-description` each end in
    one more comment: a template version the legacy list cannot have named."""
    later = bench_.tmp / "later-templates"
    if not later.is_dir():
        shutil.copytree(bench_.checkout / "templates", later)
        for name in ("plan-task.md.j2", "plan-description.md.j2"):
            with (later / name).open("a", encoding="utf-8") as template:
                template.write(LATER_VERSION)
    return later


def _render_later(bench_: Bench, kind: str, record: str, *answers: str) -> str:
    """Regenerate ``record`` through the later template version, ``answers`` its `--var`
    words and its other answers kept, as the store renders any template a loader states;
    answers the digest it records."""
    template = "plan-task" if kind == "task" else "plan-description"
    later = shlex.quote(str(_later_templates(bench_)))
    relocate = (
        "jq --arg d " + later + ' \'.search_path = [$d] | .path = ($d + "/" + .entry) '
        '| .chain |= map(if .path then .path = ($d + "/" + .name) else . end) | del(.digest)\''
    )
    words = " ".join(f"--var {shlex.quote(one)}" for one in answers)
    _sh(
        bench_,
        f"{RESOLVE} {template} --json | {relocate} | {STORE} {kind} render {record} "
        f"--template-loader - {words} --no-interactive >/dev/null",
    )
    recorded = _listed(store_json(bench_, kind, "show", record))[0]["item"]["metadata"]
    digest = str(recorded["onetaskgraph.template"]["digest"])
    current = json.loads(_sh(bench_, f"{RESOLVE} {template} --json"))["digest"]
    assert digest != current, digest
    return digest


def _checked(bench_: Bench, plan: str, **environment: str) -> subprocess.CompletedProcess[str]:
    """``plan`` through the engine's `plan check` with the user-words check registered, under
    ``environment`` added to the bench's."""
    return run(
        bench_._replace(environment={**bench_.environment, **environment}),
        *("scripts/onepipeline.sh", "plan", "check", plan, "--require-rendered", "false"),
        *("--check", CHECK_SCRIPT),
        seconds=300,
    )


@pytest.fixture(scope="module")
def journey(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Journey]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("user-words-check")
    bench_ = bench(tmp, oneharness_bin, SESSION, rendered_only_as_configured=True)
    _traced_store(bench_)
    # The manager's user said every brief's words in the manager's session.
    # llmlint: ignore[tests_mirror_real_usage] A paid model alone types; this runs the real hook.
    user_turns.say(
        SESSION,
        Path(bench_.environment[user_turns.HISTORY_DIR]),
        *(entry["quote"] for entry in [*BRIEF_WORDS, *OTHER_WORDS]),
        checkout=bench_.checkout,
        base=bench_.environment,
    )
    (tmp / RELAY).mkdir()
    bench_.environment.update(local_source(RELAY, tmp / RELAY))

    def planned(native: str) -> tuple[str, str]:
        planning = _record_brief(bench_, native, EARLIER, BRIEF_WORDS, BRIEF_GUIDANCE)
        return _draft(bench_, native, BRIEF_WORDS, BRIEF_GUIDANCE), planning

    plan, planning = planned("words-base")
    base = _check(bench_, plan, planning, launch=False)

    variants, task_ids = {}, {}
    for variant in VARIANTS:
        plan, planning = planned(f"words-{variant}")
        task_ids[variant] = {node: str(one["id"]) for node, one in _tasks(bench_, plan).items()}
        _vary(bench_, variant, plan)
        variants[variant] = _check(bench_, plan, planning)

    plan, planning = planned("words-closed")
    for node, status in (("route", "done"), ("docs", "cancelled")):
        task = str(_tasks(bench_, plan)[node]["id"])
        _strip(bench_, "task", task, "user_words")
        _sh(bench_, f"{STORE} task status set {task} {status} --no-interactive >/dev/null")
    closed = _check(bench_, plan, planning, launch=False)
    plan, planning = planned("words-open")
    _strip(bench_, "task", str(_tasks(bench_, plan)["route"]["id"]), "user_words")
    open_task = _check(bench_, plan, planning, launch=False)

    plan, planning = planned("words-later-differs")
    _record_brief(bench_, "words-later-differs", LATER, OTHER_WORDS, BRIEF_GUIDANCE)
    held_to_later = _check(bench_, plan, planning, launch=False)
    native = "words-later-matches"
    planning = _record_brief(bench_, native, EARLIER, OTHER_WORDS, BRIEF_GUIDANCE)
    _record_brief(bench_, native, LATER, BRIEF_WORDS, BRIEF_GUIDANCE)
    later_matches = _check(
        bench_, _draft(bench_, native, BRIEF_WORDS, BRIEF_GUIDANCE), planning, launch=False
    )

    copied = _launchable_copy(bench_, planned("words-copy-differs")[0])
    _record_brief(bench_, "words-copy-differs", LATER, OTHER_WORDS, BRIEF_GUIDANCE)
    copy_differs = just(bench_, "orchestrate", copied, "--dag-graph", "off", seconds=900)
    copied = _launchable_copy(bench_, planned("words-copy-matches")[0])
    copy_matches = just(bench_, "orchestrate", copied, "--dag-graph", "off", seconds=900)

    for kind in ("projects", "tasks"):
        shutil.copytree(LEGACY / kind, bench_.checkout / ".plans" / kind, dirs_exist_ok=True)
    legacy = "authoring:legacy-health"
    legacy_checked = run(
        bench_,
        *("scripts/onepipeline.sh", "plan", "check", legacy, "--require-rendered", "false"),
        *("--check", "scripts/plan-user-words-check.sh"),
        seconds=300,
    )
    legacy_loaded = just(bench_, "check-plan", legacy, seconds=300)
    legacy_launched = just(bench_, "orchestrate", legacy, "--dag-graph", "off", seconds=300)
    # Regenerated as the refusal says, with the user's words supplied, and then reviewed and
    # designed as any plan is before its launch.
    for record in _tasks(bench_, legacy).values():
        _render_task(bench_, str(record["id"]), BRIEF_WORDS)
    _sh(
        bench_,
        f"{RESOLVE} plan-description --json | {STORE} project render {legacy} "
        "--template-loader - "
        f"--var {shlex.quote('user_words=' + json.dumps(BRIEF_WORDS))} "
        f"--var {shlex.quote('manager_guidance=' + BRIEF_GUIDANCE)} --no-interactive >/dev/null; "
        f"{STORE} project metadata set {legacy} onepipeline.user_words "
        f"{shlex.quote(json.dumps(claim(SESSION, BRIEF_WORDS)))} --no-interactive >/dev/null",
    )
    rows = [
        {
            "task": str(one["item"]["title"]),
            "delivers": node,
            "depends_on": "none",
            "location": str(one["item"]["location"]["path"]),
        }
        for node, one in _tasks(bench_, legacy).items()
    ]
    designed("authoring", "legacy-health", rows, {**bench_.environment})
    approved = just(bench_, "approve-design", legacy, seconds=300)
    assert approved.returncode == 0, approved.stdout + approved.stderr
    attested_reviewed(legacy, {**bench_.environment})
    regenerated_checked = just(bench_, "check-plan", legacy, seconds=300)
    regenerated_launched = just(bench_, "orchestrate", legacy, "--dag-graph", "off", seconds=900)

    # Records naming a digest nobody listed are held, so missing or altered words are refused.
    plan, planning = planned("words-unknown-stripped")
    unknown_digests = {_render_later(bench_, "project", plan)}
    for record in _tasks(bench_, plan).values():
        unknown_digests.add(_render_later(bench_, "task", str(record["id"])))
    _strip(bench_, "project", plan, "user_words")
    unknown_stripped = Checked(plan, {"plan-check": _checked(bench_, plan)})
    plan, planning = planned("words-unknown-altered")
    altered_task = str(_tasks(bench_, plan)["route"]["id"])
    unknown_digests.add(_render_later(bench_, "project", plan))
    unknown_digests.add(
        _render_later(bench_, "task", altered_task, "user_words=" + json.dumps(BRIEF_WORDS[1:]))
    )
    unknown_altered = Checked(plan, {"plan-check": _checked(bench_, plan)})
    example_checked = run(
        bench_,
        *("scripts/onepipeline.sh", "plan", "check", EXAMPLE, "--require-rendered", "false"),
        *("--check", "scripts/plan-user-words-check.sh"),
        seconds=300,
    )

    # A source whose root does not exist yet, named to be listed before `board`, which the
    # check passes over on its way to the original; one whose root is a file, which stops it.
    gone = local_source("a-gone", tmp / "a-gone-root")
    relayed_plan = _relayed_copy(
        bench_, _draft(bench_, "relayed", BRIEF_WORDS, BRIEF_GUIDANCE, BOARD)
    )
    trace = tmp / "relayed-store.trace"
    relayed = _checked(bench_, relayed_plan, **gone, **{STORE_TRACE_ENV: str(trace)})
    relayed_trace = trace.read_text(encoding="utf-8").splitlines()
    original = _draft(bench_, "relayed-differs", BRIEF_WORDS, BRIEF_GUIDANCE, BOARD)
    differs_task = _tasks(bench_, original)["route"]["id"]
    _render_task(bench_, str(differs_task), BRIEF_WORDS[1:])
    relayed_copy = _relayed_copy(bench_, original)
    relayed_differs = _checked(bench_, relayed_copy, **gone)
    copied_task = _tasks(bench_, relayed_copy)["route"]["id"]
    (tmp / "a-file-root").write_text("", encoding="utf-8")
    unreadable = _checked(bench_, relayed_copy, **local_source("a-broken", tmp / "a-file-root"))
    # A configuration the store cannot read fails the engine's own load before any check, so
    # the check is run as the engine runs a registered one, its plan on stdin.
    unlisted = run(
        bench_._replace(
            environment={**bench_.environment, store_setting("bogus", "plugin"): "no-such-plugin"}
        ),
        "bash",
        "-c",
        f"jq -n --arg project {shlex.quote(relayed_copy)} '{{project: $project}}' | {CHECK_SCRIPT}",
        seconds=300,
    )

    sized: dict[tuple[str, str], Checked] = {}
    for size in ("small", "large"):
        for outcome in ("accepted", "refused"):
            plan, _ = planned(f"words-{size}-{outcome}")
            tasks = {node: str(one["id"]) for node, one in _tasks(bench_, plan).items()}
            if size == "large":
                _render_large(bench_, tasks["route"])
            if outcome == "refused":
                _render_task(bench_, tasks["docs"], BRIEF_WORDS[1:])
            sized[size, outcome] = Checked(plan, {"plan-check": _checked(bench_, plan)})

    yield Journey(
        bench_,
        base,
        variants,
        task_ids,
        closed,
        open_task,
        held_to_later,
        later_matches,
        copy_differs,
        copy_matches,
        legacy_checked,
        legacy_loaded,
        legacy_launched,
        regenerated_checked,
        regenerated_launched,
        unknown_stripped,
        unknown_altered,
        altered_task,
        unknown_digests,
        example_checked,
        relayed,
        relayed_differs,
        str(copied_task),
        relayed_trace,
        relayed_plan,
        unreadable,
        unlisted,
        sized,
    )
    for one in sorted(path.name for path in bench_.runs.iterdir()) if bench_.runs.is_dir() else []:
        if not one.startswith("."):
            just(bench_, "stop", one, seconds=120)


def _accepted(done: subprocess.CompletedProcess[str]) -> None:
    assert done.returncode == 0, done.stdout + done.stderr
    assert not _refusals(done), done.stdout + done.stderr


@pytest.mark.parametrize("where", ENTRY_POINTS[:3])
def test_every_check_accepts_a_plan_rendered_from_exactly_its_briefs_answers(
    journey: Journey, where: str
) -> None:
    _accepted(journey.base.at[where])


def test_the_launch_gate_accepts_a_copy_holding_its_authoring_briefs_words(
    journey: Journey,
) -> None:
    """The copy keeps no stored answers, so its words are read through its origin, and its
    launch starts and settles."""
    _accepted(journey.copy_matches)


@pytest.mark.parametrize("where", ENTRY_POINTS)
@pytest.mark.parametrize("variant", list(VARIANTS))
def test_every_check_refuses_each_variant_naming_its_record_and_defect(
    journey: Journey, variant: str, where: str
) -> None:
    done = journey.variants[variant].at[where]
    record, defect = VARIANTS[variant]
    named = record.format(plan=journey.variants[variant].plan, **journey.task_ids[variant])
    assert done.returncode != 0, done.stdout + done.stderr
    refusals = _refusals(done)
    assert [one for one in refusals if one.startswith(f"{named}: ") and defect in one], (
        f"{where} did not refuse {variant} naming {named} and {defect!r}: {refusals}\n"
        f"{done.stdout}{done.stderr}"
    )


@pytest.mark.parametrize("where", ENTRY_POINTS[:3])
def test_a_closed_task_answering_no_words_is_accepted_and_an_open_one_refused(
    journey: Journey, where: str
) -> None:
    _accepted(journey.closed.at[where])
    refused = journey.open_task.at[where]
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert [one for one in _refusals(refused) if "the task answers no user_words" in one]


@pytest.mark.parametrize("where", ENTRY_POINTS[:3])
def test_a_plan_is_held_to_its_most_recent_briefs_answers(journey: Journey, where: str) -> None:
    refused = journey.held_to_later.at[where]
    assert refused.returncode != 0, refused.stdout + refused.stderr
    later = f"authoring:words-later-differs-planning-{LATER}"
    assert [
        one
        for one in _refusals(refused)
        if one.startswith(f"{journey.held_to_later.plan}: ")
        and f"differ from the brief answers {later} records" in one
    ], refused.stdout + refused.stderr
    _accepted(journey.later_matches.at[where])


def test_the_launch_gate_refuses_a_copy_whose_words_differ_from_its_authoring_brief(
    journey: Journey,
) -> None:
    refused = journey.copy_differs
    assert refused.returncode != 0, refused.stdout + refused.stderr
    later = f"authoring:words-copy-differs-planning-{LATER}"
    assert [
        one
        for one in _refusals(refused)
        if one.startswith(f"{BOARD}:words-copy-differs: ")
        and f"user_words differ from the brief answers {later} records" in one
    ], refused.stdout + refused.stderr


def test_a_legacy_plan_passes_the_check_and_is_refused_only_as_a_stale_rendering(
    journey: Journey,
) -> None:
    """Rendered before `user_words`, the plan passes the user-words check; the engine's own
    load, at `just check-plan` and at the launch, refuses it only as a rendering of a template
    that has changed since, naming the command that regenerates it."""
    _accepted(journey.legacy_checked)
    for refused in (journey.legacy_loaded, journey.legacy_launched):
        said = refused.stdout + refused.stderr
        assert refused.returncode != 0, said
        assert "template changed since rendering" in said, said
        assert "onetaskgraph task render" in said, said
        assert not _refusals(refused), said
        assert "user_words" not in said, said


def test_a_legacy_plan_regenerated_with_its_words_passes_check_plan_and_starts(
    journey: Journey,
) -> None:
    """Re-rendered as the stale-rendering refusal names, its `user_words` supplied, the plan
    passes `just check-plan` and its launch starts and settles."""
    _accepted(journey.regenerated_checked)
    _accepted(journey.regenerated_launched)


def test_a_record_naming_an_unlisted_digest_is_held_to_its_words(journey: Journey) -> None:
    """A digest the legacy list does not name exempts nothing: stripped words and altered
    words are refused as on a current rendering."""
    assert len(journey.unknown_digests) == 2, journey.unknown_digests
    assert not journey.unknown_digests & set(_legacy()), journey.unknown_digests
    stripped = journey.unknown_stripped.at["plan-check"]
    assert stripped.returncode != 0, stripped.stdout + stripped.stderr
    assert [
        one
        for one in _refusals(stripped)
        if one.startswith(f"{journey.unknown_stripped.plan}: ")
        and "the description answers no user_words" in one
    ], stripped.stdout + stripped.stderr
    altered = journey.unknown_altered.at["plan-check"]
    assert altered.returncode != 0, altered.stdout + altered.stderr
    assert [
        one
        for one in _refusals(altered)
        if one.startswith(f"{journey.unknown_altered_task}: ")
        and "user_words differ from the description" in one
    ], altered.stdout + altered.stderr


def test_a_shipped_example_rendered_before_user_words_passes_the_check(
    journey: Journey,
) -> None:
    """Its description names a `plan-description` digest from before the legacy fixture's, so
    it is legacy too, and the launch of every shipped example stays open."""
    _accepted(journey.example_checked)


def test_a_copy_with_its_origin_withheld_is_read_through_a_local_source_other_than_authoring(
    journey: Journey,
) -> None:
    """The copy keeps no answers and names no origin; `board`'s copy links name it, past a
    source whose root does not exist yet, and the original's answers hold its words."""
    _accepted(journey.relayed)
    refused = journey.relayed_differs
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert [
        one
        for one in _refusals(refused)
        if one.startswith(f"{journey.relayed_differs_task}: ")
        and "user_words differ from the description" in one
    ], refused.stdout + refused.stderr


def test_the_original_is_found_by_the_stores_metadata_match_on_its_copy_link(
    journey: Journey,
) -> None:
    """The project and each task of the copy are found by their copy link, never by listing a
    source's projects whole; and each `user_words` answer is held to the brief's schema by the
    store's `template validate --partial`."""
    trace = journey.relayed_trace
    copy = journey.relayed_copy
    match = f"--metadata onetaskgraph.copies/{RELAY}="
    projects = [line for line in trace if line.startswith("project list ")]
    assert [line for line in projects if f"{match}{copy} " in f"{line} "], trace
    assert not [line for line in projects if "--source board" in line and match not in line]
    tasks = [line for line in trace if line.startswith("task list ") and match in line]
    copied = {one["id"] for one in _tasks(journey.bench, copy).values()}
    assert {line.split(match, 1)[1].split()[0] for line in tasks} == copied, trace
    validated = [line for line in trace if line.startswith("template validate ")]
    assert validated and all("brief.md.j2" in one and "--partial" in one for one in validated)
    assert not [line for line in trace if line.startswith("template render ")], trace


def test_a_local_source_unreadable_or_unlisted_stops_the_check_naming_what_it_could_not_read(
    journey: Journey,
) -> None:
    """A source whose root is a file is named; a configuration that cannot be read at all
    stops the check at its first read, which it names as unchecked."""
    for done, named in (
        (journey.unreadable_source, "a-broken"),
        (journey.unlisted_sources, "was not checked; repair what it names"),
    ):
        said = done.stdout + done.stderr
        assert done.returncode != 0, said
        assert named in said, said


def _digests(*roots: Path) -> set[str]:
    return {
        line.split("digest: ", 1)[1].strip()
        for root in roots
        for record in ([root] if root.is_file() else sorted(root.rglob("*.md")))
        for line in record.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith("digest: ")
    }


def _legacy() -> list[str]:
    script = (REPO_ROOT / "scripts/plan-user-words-check.sh").read_text(encoding="utf-8")
    listed = script.split("legacy='", 1)[1].split("'", 1)[0]
    return list(json.loads(listed))


def test_the_check_exempts_no_digest_the_current_templates_resolve_to() -> None:
    """The current renderings declare `user_words`, so the legacy list never names them."""
    for name in ("plan-task", "plan-description"):
        resolved = subprocess.run(  # noqa: S603 - this checkout's own engine wrapper
            [*shlex.split(RESOLVE), name, "--json"],
            cwd=REPO_ROOT,
            env={**os.environ, "ONEPIPELINE_TEMPLATE_ROOT": str(REPO_ROOT / "templates")},
            text=True,
            capture_output=True,
            timeout=120,
            check=True,
        )
        assert json.loads(resolved.stdout)["digest"] not in _legacy(), resolved.stdout


def test_the_legacy_records_name_only_digests_the_check_exempts() -> None:
    """The legacy fixture and the shipped example are rendered under listed earlier digests,
    the example's older than the fixture's."""
    earlier = _digests(LEGACY) | _digests(*EXAMPLE_RECORDS)
    assert len(_digests(LEGACY)) == 2, earlier
    assert _digests(*EXAMPLE_RECORDS) - _digests(LEGACY), earlier
    assert earlier <= set(_legacy()), earlier - set(_legacy())


def test_a_plan_whose_answers_pass_the_argument_limit_is_judged_as_the_same_plan_small(
    journey: Journey,
) -> None:
    """A task answering over 128 KiB is read through files and stdin, never as one argument,
    so the check reaches the same verdict as for the same plan small: accepted whole, and
    refused for one task's dropped entry, naming that task and its defect."""
    for size in ("small", "large"):
        accepted = journey.sized[size, "accepted"]
        _accepted(accepted.at["plan-check"])
    outcomes = {}
    for size in ("small", "large"):
        refused = journey.sized[size, "refused"]
        done = refused.at["plan-check"]
        assert done.returncode != 0, done.stdout + done.stderr
        assert "Argument list too long" not in done.stdout + done.stderr, done.stderr
        docs = str(_tasks(journey.bench, refused.plan)["docs"]["id"])
        outcomes[size] = [one.replace(docs, "<docs>") for one in _refusals(done)]
    assert outcomes["large"] == outcomes["small"], outcomes
    assert outcomes["small"] == [
        "<docs>: the task`s user_words differ from the description`s; "
        "answer it with the description`s list exactly, every entry "
        "in order".replace("`", "'")
    ], outcomes
