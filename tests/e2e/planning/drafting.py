"""What the doubled planner and design writer do: the store and engine commands a real one runs.

A planner's deliverable is plan-store records, and a design writer's a document; no program
turns a model's prose into either, so each doubled worker runs, in its own dispatch's
directory, exactly the commands the planning templates tell it to — `onepipeline template
resolve` piped into `onetaskgraph project create` / `task create` / `document create`. The
records the journeys read back are the store's own.

The doubled planner answers the user's words as its draft task tells it to: it reads that
task from the store, saves the task's one JSON block, and gives it whole as the description's
answers file and its `user_words` as every task's, never words of its own.
"""

from __future__ import annotations

import json
import shlex
import struct
import zlib
from pathlib import Path
from typing import NamedTuple

import plan_words
import user_turns
import yaml
from planning_bench import Bench, mark

#: Phrases only one planning task carries, so each doubled worker acts on its own task alone.
DRAFT_MARKER = "## Where the plan goes"
DESIGN_MARKER = "Write the design document a person reviews the plan"
SPIKE_BRIEF_MARKER = "spike brief the manager relays while the spikes run beside you"
SPIKE_MARKER = "SPIKE-WORK: measure the health route"
FINALIZE_MARKER = "**Which tasks to rework**"

STORE = "node_modules/.bin/onetaskgraph"
RESOLVE = "scripts/onepipeline.sh template resolve"


def plan_title(native: str) -> str:
    """The title of `authoring:<native>`: its brief's `title`, which the draft titles it with."""
    return f"Health route {native}"


def png(seed: int, *, height: int = 16) -> bytes:
    """A valid 16-pixel-wide PNG whose pixels ``seed`` decides."""
    rows = b"".join(
        b"\x00" + bytes((seed * 37 + x * 13 + y * 7) % 256 for x in range(16))
        for y in range(height)
    )

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = struct.pack(">I", zlib.crc32(kind + data))
        return struct.pack(">I", len(data)) + kind + data + crc

    header = struct.pack(">IIBBBBB", 16, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def draft_member(native: str) -> str:
    """The planning project's draft task, `templates/planning/planning.md.j2`'s `draft` member."""
    return f"authoring:{native}-planning-draft"


def words_record(bench: Bench, native: str) -> Path:
    """Where the doubled planner saves the JSON block of its draft task: the brief's
    `user_words` and `manager_guidance`, an answers file as it stands."""
    return bench.tmp / f"words-{native}.json"


def _task_words(words: Path) -> Path:
    """The answers file carrying ``words``' `user_words` alone, every task's answers."""
    return words.with_name(f"{words.stem}.task.json")


def claim_record(words: Path) -> Path:
    """Where the doubled planner saves the planning project's `onepipeline.user_words` claim
    it copies onto the description, beside ``words``; absent for a plan drafted without one."""
    return words.with_name(f"{words.stem}.claim.json")


#: The jq call reading every task's `user_words` and `goals` answers out of a words file.
TASK_ANSWERS = f"jq -e {shlex.quote('{user_words, goals: ' + json.dumps(plan_words.GOALS) + '}')}"


def draft_words_commands(native: str, words: Path) -> list[str]:
    """The doubled planner reading the user's words from its own draft task, as that task
    says: its one JSON block saved at ``words``, its `user_words` at the task answers file."""
    task = shlex.quote(str(_task_words(words)))
    return [
        f"{STORE} task show {draft_member(native)} --json --no-interactive "
        "| jq -r '.items[0].item.content' | sed -n '/^```json$/,/^```$/p' | sed '1d;$d' "
        f"> {shlex.quote(str(words))}",
        f"{TASK_ANSWERS} {shlex.quote(str(words))} > {task}",
        # The planning project's claim of whose words they are, which the task says to copy.
        f'{STORE} project show "authoring:$({STORE} task show {draft_member(native)} --json '
        "--no-interactive | jq -r '.items[0].item.project')\" --json --no-interactive "
        """| jq -ce '.items[0].item.metadata["onepipeline.user_words"]' """
        f"> {shlex.quote(str(claim_record(words)))}",
    ]


def fixed_words_commands(words: Path, session: str | None = None) -> list[str]:
    """For a plan drafted outside a planning run: `plan_words`' answers saved at ``words``,
    with a claim that ``session`` said them, where one is named."""
    block = {"user_words": plan_words.USER_WORDS, "manager_guidance": plan_words.MANAGER_GUIDANCE}
    task = shlex.quote(str(_task_words(words)))
    claimed = (
        []
        if session is None
        else [
            f"printf %s {shlex.quote(json.dumps(claim(session, plan_words.USER_WORDS)))} "
            f"> {shlex.quote(str(claim_record(words)))}"
        ]
    )
    return [
        f"printf %s {shlex.quote(json.dumps(block))} > {shlex.quote(str(words))}",
        f"{TASK_ANSWERS} {shlex.quote(str(words))} > {task}",
        *claimed,
    ]


def claim(session: str, user_words: list[dict[str, str]]) -> plan_words.UserWordsClaim:
    """The `onepipeline.user_words` claim that ``session`` said each quote of ``user_words``."""
    return plan_words.claim_of(session, user_words)


def spikes_answer(native: str, *spikes: str) -> str:
    """A plan task's `spikes` answer naming ``spikes``: each one's report, and the branch the
    spikes step's branch template gives it."""
    return json.dumps(
        [
            {"spike": spike, "report": f"{native}-{spike}-report", "branch": f"{native}/{spike}"}
            for spike in spikes
        ]
    )


def _task(
    plan: str,
    node: str,
    title: str,
    unit: str,
    words: Path,
    *,
    after: str | None = None,
    spikes: str | None = None,
) -> str:
    """A bash line creating one plan-task rendering in ``plan``, echoing its id to a file,
    with ``spikes`` as its `spikes` answer where given and the `user_words` saved beside
    ``words`` as its answers file."""
    depends = f' --depends-on "$(cat .plan-{after}.id)"' if after else ""
    built_on = f" --var {shlex.quote('spikes=' + spikes)}" if spikes else ""
    return (
        f"{RESOLVE} plan-task --json | {STORE} task create authoring --project {plan} "
        f"--title {shlex.quote(title)} --template-loader - "
        f"--answers {shlex.quote(str(_task_words(words)))} --var 'what=Do {node}.' "
        f"--var 'why=Operators need it.' "
        f"--var 'acceptance_criteria=[\"A request-level test drives {node} end to end.\"]'"
        f"{built_on} "
        f"--metadata 'onepipeline.id=\"{node}\"' --metadata 'onepipeline.persona=\"engineer\"' "
        f"--metadata 'orchestrator.unit=\"{unit}\"'{depends} --no-interactive --json "
        f"| jq -r '.items[0].id' > .plan-{node}.id"
    )


def _drafted(node: str, record: Path) -> str:
    """A bash line writing the content the draft gave ``node`` to ``record``."""
    return (
        f'{STORE} task show "$(cat .plan-{node}.id)" --json --no-interactive '
        f"| jq -r '.items[0].item.content' > {shlex.quote(str(record))}"
    )


def drafted_record(bench: Bench, node: str) -> Path:
    """Where the draft records the content it gave the plan task ``node``."""
    return bench.tmp / f"drafted-{node}"


def plan_commands(
    native: str,
    words: Path,
    task_spikes: dict[str, tuple[str, ...]] | None = None,
    *,
    recorded: Bench | None = None,
) -> list[str]:
    """The draft's commands for a two-task plan `authoring:<native>`, as `just plan` asks.

    ``words`` is the answers file of the user's words an earlier command saved
    (`draft_words_commands` or `fixed_words_commands`), which the description answers whole
    and every task by its `user_words`. ``task_spikes`` names, by node, the spikes a task
    builds on, which the draft answers as its `spikes`; ``recorded`` is a bench the draft
    records each task's content in.
    """
    plan = f"authoring:{native}"
    goal = json.dumps({"text": "Give the service a health route operators can poll"})
    built_on = {
        node: spikes_answer(native, *spikes) for node, spikes in (task_spikes or {}).items()
    }
    records = (
        [_drafted(node, drafted_record(recorded, node)) for node in ("route", "docs")]
        if recorded is not None
        else []
    )
    claimed = shlex.quote(str(claim_record(words)))
    return [
        # The claim rides on the description where the draft saved one.
        f"claim=(); if [ -s {claimed} ]; then "
        f'claim=(--metadata "onepipeline.user_words=$(cat {claimed})"); fi; '
        f"{RESOLVE} plan-description --json | {STORE} project create authoring --id {native} "
        f"--title {shlex.quote(plan_title(native))} --template-loader - "
        f"--answers {shlex.quote(str(words))} "
        f"--var 'overview=Add a health route and document it.' "
        f"--metadata onepipeline.schema_version=3 "
        f"--metadata {shlex.quote('onepipeline.goal=' + goal)} "
        '"${claim[@]}" --no-interactive',
        _task(
            plan, "route", "feat: add the health route", "API", words, spikes=built_on.get("route")
        ),
        _task(
            plan,
            "docs",
            "docs: document the health route",
            "Docs",
            words,
            after="route",
            spikes=built_on.get("docs"),
        ),
        *records,
        "rm -f .plan-route.id .plan-docs.id",
    ]


def design_commands(native: str) -> list[str]:
    """The design writer's commands: render the design document of `authoring:<native>`.

    When the plan holds a `spike-visual` report, the document restates its visual changes,
    answer for answer, with the report's own images, as the design-doc template asks.
    """
    plan = f"authoring:{native}"
    report = f"authoring:{native}-spike-visual-report"
    return [
        f"{STORE} project graph {plan} --format json --group-by orchestrator.unit "
        f"--no-interactive > .design-graph.json",
        f"answers=(--var what=W --var why=Y {plan_words.goals_flags()} --var architecture=A "
        f"--var 'units=[]' "
        f"--var 'acceptance_criteria=[\"Operators can poll the route.\"]' "
        f'--var "graph=$(cat .design-graph.json)"); '
        f"if {STORE} document show {report} --no-interactive >/dev/null 2>&1; then "
        f'answers+=(--var "visual_changes=$({STORE} document answers {report} --json '
        f'--no-interactive | jq -c .visual_changes)"); '
        f'while IFS= read -r image; do answers+=(--asset "$image"); done < <({STORE} document '
        f"show {report} --json --no-interactive | jq -r '.assets[].path'); fi; "
        f"if {STORE} document show authoring:{native}-design --no-interactive >/dev/null 2>&1; "
        f"then {RESOLVE} design-doc --json | {STORE} document render authoring:{native}-design "
        f'--template-loader - "${{answers[@]}}" --no-interactive; '
        f"else {RESOLVE} design-doc --json | {STORE} document create authoring --project {plan} "
        f"--id {native}-design --title 'Design: {native}' --template-loader - "
        f'"${{answers[@]}}" --no-interactive; fi',
        "rm -f .design-graph.json",
    ]


class Spike(NamedTuple):
    """One spike a drafted plan may carry."""

    #: The phrase only its task carries, so its doubled worker acts on it alone.
    marker: str
    #: What it measures, in the few words the brief's check-in gives it.
    measures: str


#: Each spike a drafted plan may carry, by node id.
SPIKES = {
    "spike-health": Spike(SPIKE_MARKER, "how fast the health route answers"),
    "spike-load": Spike(
        "SPIKE-WORK: measure the route under load", "how the route holds under load"
    ),
    "spike-visual": Spike(
        "SPIKE-WORK: capture the route's status page", "what the route's status page shows"
    ),
}


def spike_what(spike: str, definition: str = "") -> str:
    """A spike task's `what` answer: its marker, then what else its definition asks."""
    return f"{SPIKES[spike].marker}.{f' {definition}' if definition else ''}"


#: A spike task's `why` and `acceptance_criteria` answers, which say nothing about reports.
SPIKE_WHY = "The plan needs the figure."
SPIKE_CRITERIA = '["The measurement is committed."]'


def _spike_task(
    spikes: str, spike: str, repo: str, execution: str, words: Path, definition: str = ""
) -> str:
    """A bash line creating one lifecycle spike task in ``spikes``, answering the user's
    words saved beside ``words`` as every task of the plan does."""
    publish = json.dumps("preserve")
    what = shlex.quote(f"what={spike_what(spike, definition)}")
    return (
        f"{RESOLVE} plan-task --json | {STORE} task create authoring --project {spikes} "
        f"--title 'spike: {spike}' --template-loader - "
        f"--answers {shlex.quote(str(_task_words(words)))} "
        f"--var {what} --var 'why={SPIKE_WHY}' "
        f"--var 'acceptance_criteria={SPIKE_CRITERIA}' "
        f"--metadata 'onepipeline.id=\"{spike}\"' "
        f"--metadata 'onepipeline.persona=\"engineer\"' "
        f"--metadata 'onepipeline.repo={json.dumps(repo)}' "
        f"--metadata 'onepipeline.execution_checkout={json.dumps(execution)}' "
        f"--metadata 'onepipeline.publish={publish}' --no-interactive --json "
        f"| jq -r '.items[0].id' >> .spike-ids"
    )


def _finalize_edges(spikes: str) -> list[str]:
    """Bash lines giving the spikes project's `finalize` a `depends_on` edge onto each spike
    the draft added, as the draft task says, and none onto the spike-brief member."""
    native = spikes.split(":", 1)[1]
    return [
        f"{STORE} task update {spikes.split(':', 1)[0]}:{native}-finalize "
        "$(sed 's/^/--depends-on /' .spike-ids) --no-interactive >/dev/null",
        "rm -f .spike-ids",
    ]


def spikes_check_record(bench: Bench) -> Path:
    """Where the draft records its `just check-plan` of the spikes project it drafted:
    the recipe's output, then an `exit <status>` line."""
    return bench.tmp / "spikes-check.txt"


def spikes_commands(
    native: str,
    repo: str,
    execution: str,
    spikes: tuple[str, ...],
    definitions: dict[str, str] | None = None,
    *,
    checked: Path,
    words: Path,
) -> list[str]:
    """The draft's extra commands: `authoring:<native>-spikes` from its template, its spikes,
    the edge from its `finalize` onto each, and the planner's `just check-plan` of that
    project, recorded at ``checked``.

    ``definitions`` adds to a spike's `what` what else its definition asks, by spike id. The
    check's refusal is recorded rather than failing the draft, so a journey reads it from
    ``checked`` beside everything else the run did.
    """
    plan = f"authoring:{native}"
    more = definitions or {}
    record = shlex.quote(str(checked))
    return [
        f"{STORE} project create authoring --id {native}-spikes "
        f"--title {shlex.quote(plan_title(native) + ' spikes')} "
        f"--template templates/planning/spikes.md.j2 --var plan={plan} --var native={native} "
        f"--metadata onepipeline.schema_version=3 --no-interactive",
        "rm -f .spike-ids",
        *(
            _spike_task(f"{plan}-spikes", spike, repo, execution, words, more.get(spike, ""))
            for spike in spikes
        ),
        *_finalize_edges(f"{plan}-spikes"),
        f"just check-plan {plan}-spikes > {record} 2>&1 && echo 'exit 0' >> {record} "
        f'|| echo "exit $?" >> {record}',
    ]


def changed_record(bench: Bench) -> Path:
    """Where the doubled finalize records, as `<run> <json>`, the `changed_dependencies` its
    own entry of `status --json` listed."""
    return bench.tmp / "changed"


def rework_record(bench: Bench) -> Path:
    """Where the doubled finalize records, as `<run> <node>`, each task it reworked."""
    return bench.tmp / "rework"


def finalize_commands(bench: Bench, native: str, hold: Path | None = None) -> list[str]:
    """The doubled finalize, choosing what to rework exactly as its task tells a planner to.

    It reads its own `changed_dependencies` from `status --json`, recorded at
    `changed_record`, and reworks exactly the tasks whose stored `spikes` answer names a
    listed spike, regenerating each with a `why` naming the run and recording it at
    `rework_record`; every other task, all of them when none names a spike, is left as it is.
    Given ``hold``, it first waits for that file, so a journey can end its run while it is
    under way.
    """
    plan = f"authoring:{native}"
    rework = shlex.quote(str(rework_record(bench)))
    changed = shlex.quote(str(changed_record(bench)))
    held = [] if hold is None else [f"until [ -e {shlex.quote(str(hold))} ]; do sleep 1; done"]
    named = (
        f'named=$({STORE} task answers "$id" --json --no-interactive 2>/dev/null </dev/null '
        "| jq -c '[(.spikes // [])[] | .spike]' || echo '[]')"
    )
    listing = (
        f"{STORE} task list --source authoring --project {plan} --json --no-interactive "
        '| jq -r \'.items[] | "\\(.id) \\(.item.metadata["onepipeline.id"])"\''
    )
    reworked = (
        f'{RESOLVE} plan-task --json </dev/null | {STORE} task render "$id" '
        '--template-loader - --var "why=Operators need it, as run $ONEPIPELINE_RUN_ID measured." '
        "--no-interactive"
    )
    return [
        f'echo "$ONEPIPELINE_RUN_ID" >> {shlex.quote(str(bench.tmp / "dispatched-finalize"))}',
        *held,
        'changed=$(scripts/onepipeline.sh status "$ONEPIPELINE_RUN_ID" --json '
        '| jq -c --arg id "$ONEPIPELINE_NODE_ID" '
        "'[.nodes[] | select(.id == $id) | (.changed_dependencies // [])[]]')",
        f'echo "$ONEPIPELINE_RUN_ID $changed" >> {changed}',
        f"while read -r id node; do {named}; "
        "if jq -e --argjson c \"$changed\" 'any(.[]; . as $s | $c | index($s))' "
        '<<<"$named" >/dev/null; then '
        f'echo "$ONEPIPELINE_RUN_ID $node" >> {rework}; {reworked}; fi; '
        f"done < <({listing})",
    ]


def spike_brief_check_in(native: str, spikes: tuple[str, ...]) -> str:
    """The `check-in` text the spike-brief writer raises, in the shape its task states."""
    lines = [f"Spike brief {native}-spike-brief of authoring:{native}:"]
    lines += [f"- {spike}: {SPIKES[spike].measures}" for spike in spikes]
    return "\n".join(lines) + "\n"


def _released(hold: Path | None, name: str) -> list[str]:
    """A command waiting for ``hold``/``name`` to exist, or none when nothing holds."""
    if hold is None:
        return []
    return [f"until [ -e {shlex.quote(str(hold / name))} ]; do sleep 1; done"]


def spike_brief_commands(native: str, spikes: tuple[str, ...], hold: Path | None) -> list[str]:
    """The spike-brief writer's commands: the brief document, then its one check-in.

    Given ``hold``, the writer does not finish until `<hold>/spike-brief` exists.
    """
    entries = [{"spike": spike, "question": "How fast?", "use": "Sizing."} for spike in spikes]
    return [
        *_released(hold, "spike-brief"),
        f"{RESOLVE} spike-brief --json | {STORE} document create authoring "
        f"--project authoring:{native} --id {native}-spike-brief --title 'Spikes: {native}' "
        f"--template-loader - --var 'overview=One measurement before planning.' "
        f"--var {shlex.quote('spikes=' + json.dumps(entries))} --no-interactive",
        f"printf %s {shlex.quote(spike_brief_check_in(native, spikes))} | "
        'scripts/onepipeline.sh surface --kind check-in "$ONEPIPELINE_RUN_ID"',
    ]


def spike_work_commands(spike: str, hold: Path | None) -> list[str]:
    """A spike worker's commands: commit one measurement in its own worktree.

    Given ``hold``, every spike but the first does not finish until `<hold>/<spike>` exists.
    """
    return [
        *([] if spike == next(iter(SPIKES)) else _released(hold, spike)),
        f"mkdir -p spikes && echo 'p50 2ms' > spikes/{spike}.txt && git add spikes "
        "&& git -c user.email=t@example.com -c user.name=t commit -qm 'feat: measure the route'",
    ]


def drafting(
    bench: Bench,
    native: str,
    *,
    spikes: tuple[str, str] | None = None,
    spike_ids: tuple[str, ...] = ("spike-health",),
    hold: Path | None = None,
    definitions: dict[str, str] | None = None,
    task_spikes: dict[str, tuple[str, ...]] | None = None,
) -> None:
    """Script every planning worker of a run planning `authoring:<native>`.

    ``spikes`` names the repository and execution checkout of the spikes ``spike_ids`` the
    draft adds, ``definitions`` what else each one's definition asks; ``hold`` is a directory
    whose files release the held workers (see `spike_brief_commands` and
    `spike_work_commands`). ``task_spikes`` names, by plan task, the spikes the draft answers
    it as building on. A plan with spikes records each task's drafted content
    (`drafted_record`) and gets the doubled finalize (`finalize_commands`).
    """
    words = words_record(bench, native)
    draft = [
        *draft_words_commands(native, words),
        *plan_commands(native, words, task_spikes, recorded=bench if spikes is not None else None),
    ]
    if spikes is not None:
        mark(bench, FINALIZE_MARKER, *finalize_commands(bench, native))
        draft += spikes_commands(
            native,
            *spikes,
            spike_ids,
            definitions,
            checked=spikes_check_record(bench),
            words=words,
        )
        mark(bench, SPIKE_BRIEF_MARKER, *spike_brief_commands(native, spike_ids, hold))
        for spike in spike_ids:
            mark(bench, SPIKES[spike].marker, *spike_work_commands(spike, hold))
    mark(bench, DRAFT_MARKER, *draft)
    mark(bench, DESIGN_MARKER, *design_commands(native))


#: A brief's user words with every shape an entry takes: one with a context, one whose quote
#: spans three lines, one plain.
BRIEF_WORDS: list[dict[str, str]] = [
    {"quote": "Give the service a health route operators can poll."},
    {
        "context": "The agent asked whether the route should report the database too.",
        "quote": "Yes, and say which part is down.",
    },
    {
        "quote": "Keep it cheap to call:\nno authentication,\nno body beyond the status.",
    },
]
#: A brief's manager guidance, several paragraphs with a `###` subsection.
BRIEF_GUIDANCE = (
    "Suggested approach: a `GET /health` route beside the existing routes.\n\n"
    "### Constraints\n\n"
    "Answer within 50 ms on the test host.\n\n"
    "Document the route in the operator guide."
)


def brief_answers(
    native: str,
    user_words: list[dict[str, str]] | None = None,
    manager_guidance: str | None = None,
) -> dict[str, object]:
    """The brief template's answers for a brief planning `authoring:<native>`: the user's
    words and manager's guidance given, or `plan_words`' own."""
    return {
        "title": plan_title(native),
        "plan_project": f"authoring:{native}",
        "user_words": plan_words.USER_WORDS if user_words is None else user_words,
        "manager_guidance": (
            plan_words.MANAGER_GUIDANCE if manager_guidance is None else manager_guidance
        ),
    }


def brief(
    bench: Bench,
    native: str,
    user_words: list[dict[str, str]] | None = None,
    manager_guidance: str | None = None,
) -> str:
    """A manager's brief answers file naming the plan project, written into the bench, as
    `just plan` takes it; answers its path. Each quote it carries is first typed by the user
    of the bench's session, through the committed recording hook, as a manager's brief
    quotes what its user said."""
    answers = brief_answers(native, user_words, manager_guidance)
    quotes = [
        entry["quote"] for entry in (plan_words.USER_WORDS if user_words is None else user_words)
    ]
    # llmlint: ignore[tests_mirror_real_usage] A paid model alone types; this runs the real hook.
    user_turns.say(
        bench.environment["CLAUDE_CODE_SESSION_ID"],
        Path(bench.environment[user_turns.HISTORY_DIR]),
        *quotes,
        checkout=bench.checkout,
        base=bench.environment,
    )
    path = bench.tmp / f"{native}.brief.yaml"
    path.write_text(
        yaml.safe_dump(
            answers,
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    return str(path)
