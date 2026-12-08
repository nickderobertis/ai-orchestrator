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

Every record rendered from `plan-description` or `plan-task` is held to every rule, whichever
version of the template it names. A plan whose description and open task are rendered under the
templates as they stood before `user_words`, their answers carrying none, is refused naming
each; so is a task of the version that first declared them whose words are altered, and a
description of the `plan-description` before the claim that carries no `onepipeline.user_words`
claim. Each older version is read from this repository's own history. A shipped example plan,
rendered under the current templates with its user's words and its claim, passes.

A `user_words` answer not of the brief template's shape — an entry carrying a key the
schema does not declare — is refused at every place the check runs, held to that schema by the
plan store's `template validate --partial`.

A record of a local source is asked for its own stored answers first, and held to them
whatever its `onetaskgraph.origin` names; only one keeping none is read through that origin,
or, where it names none, through the local record whose copy link names it. So a task and a
description rendered in place, each naming as its origin a source no configuration holds (the
`onepipeline-writeback:<hex>/<hex>` an engine write-back leaves on a task a live `add`
created), are accepted on their own words and refused on their own altered ones, at `just
check-plan`. A copy keeping no answers and naming its origin is refused when its original's
task differs from its description, and the same copy with one task's origin naming such a
source stops the check as one that could not run, naming the record it could not read and
giving no verdict. A record of a source that is not local is never asked for its own answers
while it names an origin, which `test_replan_github_points_e2e.py` holds on a board.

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
from example_records import said_in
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
#: A shipped example plan, rendered under the current templates with its user's words.
EXAMPLE = "examples:scheduler-research"
#: The local source a plan drafted in `board` is copied into with its origin withheld.
RELAY = "relay"
#: The user-words check, as a launch config's `checks` registers it.
CHECK_SCRIPT = "scripts/plan-user-words-check.sh"
#: The origin an engine write-back leaves on a task a live `add` created, and on its project:
#: a record of the write-back's shadow source, which no configuration holds.
WRITEBACK_PROJECT = "onepipeline-writeback:5f3a9c1e07b2"
WRITEBACK_TASK = f"{WRITEBACK_PROJECT}/7b2d4e60a91c"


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
    *,
    claimed: bool = True,
) -> str:
    """`<source>:<native>`, its description and two tasks answering ``words`` and
    ``guidance`` exactly as the doubled planner answers its draft task's block; drafted in
    ``source`` by the same commands, so its original record may live outside `authoring`.
    Unless ``claimed`` is false, the description carries the planning project's claim."""
    block = bench_.tmp / f"words-{native}.json"
    block.write_text(
        json.dumps({"user_words": words, "manager_guidance": guidance}), encoding="utf-8"
    )
    # The planning project's claim, which the draft copies onto the description unchanged.
    if claimed:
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
    #: Plans whose records are rendered under an older template version: answering no
    #: `user_words`, with one task's words altered, and with no claim on the description.
    older_stripped: Checked
    older_stripped_task: str
    older_altered: Checked
    older_altered_task: str
    older_unclaimed: Checked
    example_checked: subprocess.CompletedProcess[str]
    relayed: subprocess.CompletedProcess[str]
    relayed_differs: subprocess.CompletedProcess[str]
    relayed_differs_task: str
    #: Every plan-store argv the accepted relayed copy's check ran, and that copy's id.
    relayed_trace: list[str]
    relayed_copy: str
    #: Plans of `authoring` whose `route` task, or whose description, holds its own answers
    #: and names a write-back origin: by `(record, outcome)`, `task` or `project` and
    #: `matches` or `differs`, each through `just check-plan`, with the `route` task's id.
    own_answers: dict[tuple[str, str], Checked]
    own_answers_tasks: dict[tuple[str, str], str]
    #: A copy naming its origins whose original's `route` differs from its description, and
    #: the same copy once its `docs` task's origin names a write-back record.
    named_differs: subprocess.CompletedProcess[str]
    named_differs_task: str
    unreadable_origin: subprocess.CompletedProcess[str]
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


# llmlint: ignore-block[tests_mirror_real_usage] The store refuses every write to
# `onetaskgraph.origin`, and the one real producer of an origin naming the write-back's shadow
# source is an engine write-back during a live run with a live `add`, which would launch agents
# here; so the origin is written into the local record's stored metadata, as `_relayed_copy`
# removes one, and the store's own `show` reads it back.
def _writeback_origin(bench_: Bench, kind: str, record: str) -> str:
    """Give ``record`` the origin an engine write-back leaves, its answers and body left as
    they are; answers that origin."""
    origin = WRITEBACK_PROJECT if kind == "project" else WRITEBACK_TASK
    shown = store_json(bench_, kind, "show", record)
    path = Path(str(_listed(shown)[0]["item"]["location"]["path"]))
    _, front, body = path.read_text(encoding="utf-8").split("---\n", 2)
    header = yaml.safe_load(front)
    header["metadata"]["onetaskgraph.origin"] = origin
    dumped = yaml.safe_dump(header, sort_keys=False, allow_unicode=True)
    path.write_text(f"---\n{dumped}---\n{body}", encoding="utf-8")
    metadata = _listed(store_json(bench_, kind, "show", record))[0]["item"]["metadata"]
    assert metadata["onetaskgraph.origin"] == origin, metadata
    return origin


# llmlint: ignore-end[tests_mirror_real_usage]


def _named_copy(bench_: Bench, plan: str) -> str:
    """``plan`` copied into the `relay` source, every copy naming its origin and keeping no
    stored answers, as the store copies to a private destination; answers the copy's id."""
    _sh(bench_, f"{STORE} project copy {plan} --to {RELAY} --no-interactive >/dev/null")
    copied = f"{RELAY}:{plan.split(':', 1)[1]}"
    for one in _tasks(bench_, copied).values():
        assert one["item"]["metadata"]["onetaskgraph.origin"], one
    return copied


#: The commit before `plan-task` and `plan-description` declared `user_words`, the commit that
#: first declared them, and the commit before `plan-description` asked for the planning
#: project's `onepipeline.user_words` claim: each a tree of this repository's own history,
#: whose templates a record of its time names.
BEFORE_USER_WORDS = "0f4b42ba54ed383892f47629360ea293a750c171"
FIRST_USER_WORDS = "a4bdd1feae0995f05aa52f1f81fc1d2efa9b3fd7"
BEFORE_CLAIM = "3ffc5e08a0d52a4da61df4664d0dd92720e847cc"


def _historical_templates(bench_: Bench, revision: str) -> Path:
    """This repository's `templates/` as it stood at ``revision``, read from its history."""
    root = bench_.tmp / f"templates-{revision[:12]}"
    if not root.is_dir():
        root.mkdir()
        archive = subprocess.run(  # noqa: S603 - this checkout's own history
            ["git", "-C", str(REPO_ROOT), "archive", revision, "templates"],  # noqa: S607
            capture_output=True,
            check=True,
            timeout=120,
        )
        subprocess.run(  # noqa: S603 - the archive just read
            ["tar", "-x", "-C", str(root)],  # noqa: S607
            input=archive.stdout,
            check=True,
            timeout=120,
        )
    return root / "templates"


def _render_historical(
    bench_: Bench,
    kind: str,
    record: str,
    revision: str,
    *answers: str,
    without: tuple[str, ...] = (),
) -> str:
    """Regenerate ``record`` through its template as it stood at ``revision``, ``answers`` its
    `--var` words and its other answers kept, as the store renders any template a loader
    states; answers the digest it records, which is not the current template's.

    ``without`` names answers that version never declared: they are dropped from the record,
    which is then answered whole with the rest of what it stored, and every unset one left
    unanswered, as a record of that version carries them."""
    template = "plan-task" if kind == "task" else "plan-description"
    older = shlex.quote(str(_historical_templates(bench_, revision)))
    words = " ".join(f"--var {shlex.quote(one)}" for one in answers)
    if without:
        stored = store_json(bench_, kind, "answers", record)
        kept = {name: value for name, value in stored.items() if name not in without}
        whole = bench_.tmp / f"older-{record.replace(':', '-').replace('/', '-')}.json"
        whole.write_text(
            json.dumps({name: value for name, value in kept.items() if value is not None}),
            encoding="utf-8",
        )
        for name in without:
            _strip(bench_, kind, record, name)
        words = f"{words} --answers {shlex.quote(str(whole))}"
    _sh(
        bench_,
        f"{RESOLVE} {template} --template-root {older} --json | {STORE} {kind} render {record} "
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

    # Records rendered under an older template version are held to every rule. A description
    # and an open task of the templates before `user_words`, answering none, are refused; so
    # are a task of the version that first declared them answering altered words, and a
    # description of the version before the claim that carries none.
    plan, _ = planned("words-older-stripped")
    stripped_task = str(_tasks(bench_, plan)["route"]["id"])
    _render_historical(
        bench_, "project", plan, BEFORE_USER_WORDS, without=("user_words", "manager_guidance")
    )
    _render_historical(bench_, "task", stripped_task, BEFORE_USER_WORDS, without=("user_words",))
    older_stripped = Checked(plan, {"plan-check": _checked(bench_, plan)})
    plan, _ = planned("words-older-altered")
    altered_task = str(_tasks(bench_, plan)["route"]["id"])
    _render_historical(
        bench_, "task", altered_task, FIRST_USER_WORDS, "user_words=" + json.dumps(BRIEF_WORDS[1:])
    )
    older_altered = Checked(plan, {"plan-check": _checked(bench_, plan)})
    native = "words-older-unclaimed"
    _record_brief(bench_, native, EARLIER, BRIEF_WORDS, BRIEF_GUIDANCE)
    plan = _draft(bench_, native, BRIEF_WORDS, BRIEF_GUIDANCE, claimed=False)
    _render_historical(bench_, "project", plan, BEFORE_CLAIM)
    older_unclaimed = Checked(plan, {"plan-check": _checked(bench_, plan)})
    # The shipped example's user said its words, into the history its check reads.
    said_in(EXAMPLE, bench_.environment)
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

    # A record rendered in place keeps its own answers under an origin nothing can read.
    own_answers: dict[tuple[str, str], Checked] = {}
    own_answers_tasks: dict[tuple[str, str], str] = {}
    for kind in ("task", "project"):
        for outcome in ("matches", "differs"):
            plan, _ = planned(f"words-own-{kind}-{outcome}")
            route = str(_tasks(bench_, plan)["route"]["id"])
            if outcome == "differs" and kind == "task":
                _render_task(bench_, route, BRIEF_WORDS[1:])
            elif outcome == "differs":
                _render_description(bench_, plan, "user_words", BRIEF_WORDS[:-1])
            _writeback_origin(bench_, kind, route if kind == "task" else plan)
            own_answers[kind, outcome] = Checked(
                plan, {"check-plan": just(bench_, "check-plan", plan, seconds=300)}
            )
            own_answers_tasks[kind, outcome] = route
    original = _draft(bench_, "named-differs", BRIEF_WORDS, BRIEF_GUIDANCE, BOARD)
    _render_task(bench_, str(_tasks(bench_, original)["route"]["id"]), BRIEF_WORDS[1:])
    named_copy = _named_copy(bench_, original)
    named_differs = _checked(bench_, named_copy)
    named_differs_task = str(_tasks(bench_, named_copy)["route"]["id"])
    _writeback_origin(bench_, "task", str(_tasks(bench_, named_copy)["docs"]["id"]))
    unreadable_origin = _checked(bench_, named_copy)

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
        older_stripped,
        stripped_task,
        older_altered,
        altered_task,
        older_unclaimed,
        example_checked,
        relayed,
        relayed_differs,
        str(copied_task),
        relayed_trace,
        relayed_plan,
        own_answers,
        own_answers_tasks,
        named_differs,
        named_differs_task,
        unreadable_origin,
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


def test_a_plan_rendered_under_an_older_template_version_without_its_words_is_refused(
    journey: Journey,
) -> None:
    """A description and an open task rendered under the templates before `user_words`, their
    answers carrying none, are each refused, as on a current rendering."""
    stripped = journey.older_stripped
    done = stripped.at["plan-check"]
    assert done.returncode != 0, done.stdout + done.stderr
    for record, defect in (
        (stripped.plan, "the description answers no user_words"),
        (journey.older_stripped_task, "the task answers no user_words"),
    ):
        assert [
            one for one in _refusals(done) if one.startswith(f"{record}: ") and defect in one
        ], f"{record} not refused for {defect!r}: {done.stdout}{done.stderr}"


def test_a_task_rendered_under_an_older_template_version_is_held_to_its_words(
    journey: Journey,
) -> None:
    """Altered words on a task rendered under an older version are refused naming the task."""
    altered = journey.older_altered.at["plan-check"]
    assert altered.returncode != 0, altered.stdout + altered.stderr
    assert [
        one
        for one in _refusals(altered)
        if one.startswith(f"{journey.older_altered_task}: ")
        and "user_words differ from the description" in one
    ], altered.stdout + altered.stderr


def test_a_description_without_its_claim_is_refused_whatever_version_it_names(
    journey: Journey,
) -> None:
    """A description rendered under the `plan-description` before the claim, carrying no
    `onepipeline.user_words` claim, is refused for the missing claim."""
    unclaimed = journey.older_unclaimed
    done = unclaimed.at["plan-check"]
    assert done.returncode != 0, done.stdout + done.stderr
    assert [
        one
        for one in _refusals(done)
        if one.startswith(f"{unclaimed.plan}: ") and "holds no onepipeline.user_words claim" in one
    ], done.stdout + done.stderr


def test_a_shipped_example_rendered_with_its_words_passes_the_check(journey: Journey) -> None:
    """The shipped example is held to every rule like any plan, and meets them."""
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


#: How the engine reports a registered check that exited as one that could not run, and what
#: this check says of the read that stopped it.
NOT_RUN = "could not be run (exit 2): plan-user-words-check: "


@pytest.mark.parametrize("kind", ["task", "project"])
def test_a_local_record_holding_its_own_answers_is_held_to_them_whatever_its_origin_names(
    journey: Journey, kind: str
) -> None:
    """A `route` task, and a description, rendered in place and naming a write-back origin
    no configuration holds: accepted on its own words, and refused on its own altered ones
    by the refusal any such record gets, never stopped as a check that could not run."""
    matches = journey.own_answers[kind, "matches"].at["check-plan"]
    _accepted(matches)
    differs = journey.own_answers[kind, "differs"]
    refused = differs.at["check-plan"]
    named, defect = (
        (journey.own_answers_tasks[kind, "differs"], "the task's user_words differ from the")
        if kind == "task"
        else (differs.plan, "user_words differ from the brief answers")
    )
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert [one for one in _refusals(refused) if one.startswith(f"{named}: ") and defect in one], (
        refused.stdout + refused.stderr
    )
    for done in (matches, refused):
        assert NOT_RUN not in done.stdout + done.stderr, done.stdout + done.stderr
        assert "onepipeline-writeback" not in done.stdout + done.stderr, done.stderr


def test_a_copy_naming_its_origin_is_refused_when_its_originals_words_differ(
    journey: Journey,
) -> None:
    """The copy keeps no answers, so its `route` is held to the words its origin answers."""
    refused = journey.named_differs
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert [
        one
        for one in _refusals(refused)
        if one.startswith(f"{journey.named_differs_task}: ")
        and "user_words differ from the description" in one
    ], refused.stdout + refused.stderr


def test_a_record_keeping_no_answers_whose_origin_cannot_be_read_stops_the_check(
    journey: Journey,
) -> None:
    """The same copy, refused a moment before, once its `docs` task names a write-back origin:
    the check exits as one that could not run, naming that origin, with no verdict."""
    done = journey.unreadable_origin
    said = done.stdout + done.stderr
    assert done.returncode != 0, said
    (reported,) = _refusals(done)
    assert reported.startswith(
        f"{NOT_RUN}the plan store could not read the stored answers of {WRITEBACK_TASK} "
    ), said
    assert "user_words differ" not in said, said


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
