#!/usr/bin/env bash
# This host's plan-edit hook (`plan_edit_hook` in config/onepipeline.launch.yaml), and a thin
# wrapper over one library verb: it judges the one record the engine hands it with
# `oneagentgraph run graphs/planner.yaml --judge-only --member worker`, whose judge panel —
# the planner's `reviewer` and the `plan-checklist` llmlint judge
# (`config/plan-checklist.llmlint.yml`) — decides every review. Nothing here decides one, and
# nothing here chooses what to review or records a pass: `onepipeline plan review` (`just
# review-plan`, the planning flows' `review` step) offers each record lacking a valid
# attestation and attests each pass, and a live edit offers its own composed task.
#
#   review-plan-item.sh < <hook document>
#       The document on stdin is the engine's, for `op: review` and every live op alike. Its
#       `context` is the plan as loaded, laid out under a scratch directory as the
#       checklist's globs read it — `tasks/<id>.md` for an open task, `delivered/<id>.md`,
#       which no glob reads, for a `status: done` one, `projects/<id>.md` for the
#       description, its front matter's `tasks` listing every task, and `graph.json` from
#       `context.edges` — each a front matter of the record's title, `depends_on` and
#       metadata as the document gives them, over its body. Registered outputs are laid out
#       at documents/<native id>.md, with id and title front matter over task.body, and each
#       image the store holds as a file for one whose body contains `./` beside it at
#       documents/<name>, where the body's `./<name>` resolves, named as an artifact too.
#       A withdrawn task is not in `context`, so it is not laid out.
#       The record judged is the one `record` names: a task's laid-out file, named as
#       artifacts each other open task's file, `delivered/`, the description and
#       `graph.json`; or the description, named `tasks/` and `delivered/`. A live edit's
#       composed `task` is judged in place of the stored record whose `node` is the edited
#       node, which is left out, and an `add`'s (`record: null`) is judged the same way.
#       A task's judge is told its subject by name: the stored task's id, or the live edit's
#       node id, which its judged file's front matter alone opens with, its title, and that
#       file's path under the scratch directory; every named artifact is context.
#       Every judge, a task's and the description's, is also named as artifacts the current
#       code of each repository the plan changes — the document's `node.repo` and every
#       task's `context.tasks[].repo`, each the `publication_checkout` `onevcs resolve`
#       answers — and told to open it; a plan naming none names none, and one naming a
#       repository this host has not registered, or whose checkout is not a readable
#       directory, is not judged.
#       Exit 0 passes, 1 refuses, 2 could not judge.
#
# Every judged record is judged under the planner persona's plan-review bar
# (`personas/planner.yaml`), never a task's own worker persona's, with a `--task` saying it is
# a plan document under review: its criteria state what its nodes will deliver, and its
# delivery state is not judged. The engine leaves the keys a run writes out of every
# `metadata` it hands here and out of every attestation's digest, so a run settling, landing
# or amending a task neither reaches the judge as metadata nor voids a pass.
#
# A reviewed task's amendment is the document's `amendment` for it — its own
# `onepipeline.amendment`, an empty text included — or, only when that is `null`, its board
# copy's, read through its `onetaskgraph.copies` link with `onetaskgraph task show`, because
# the refresh copies status alone. It is rendered after the task's body as the run's applied
# record: criteria the run added by a live edit, part of its bar, with no ruling reference
# expected and no restatement expected of the task's own text.
#
# That section's heading and opening, and in a live edit's composed task the engine's own
# `### Amendment` heading, attribution and precedence sentence (up to the blank line its
# clauses follow), are framing nobody authored, whose precedence sentence reads like a
# revision narrative ("the contradicted one no longer binds"). So each is laid out inside an
# llmlint ignore-block for `plan_describes_only_its_current_version` naming it applied-record
# context, every judge is told so, and that check judges only the authored clauses after it
# (ai-orchestrator#3145).
# `ORCHESTRATOR_REVIEW_DESTINATION`, which `just review-plan` sets, names the configured source the review is run for: a link naming one copy is read
# whatever destination is named; a link naming several is read at that destination's key
# exactly, refused at exit 2 when it holds no such key; with no destination named every copy
# is read, and the one amendment text they hold is the amendment, a copy holding none never
# disagreeing, while two distinct texts refuse at exit 2 naming the copies.
#
# The hook document carries no images, so a registered output whose body contains `./` is read
# with `onetaskgraph document show` for its `assets`: each one's `path` is copied unchanged,
# and one whose `path` is `null` is linked by URL, so it is not laid out. A document the store
# cannot show, or an image that cannot be copied, is not judged. These two reads are all this
# hook asks the store.
#
# The verdict is read from the judge run's `judge-verdict` envelope (`--output json`). A
# refusal's first stdout line names the judged record and the first finding, and its stderr
# holds each finding's text as a `  - ` bullet: the engine reads the first non-empty stdout
# line as the refusal's summary and stderr as its full reason. A judge that could not judge
# leaves its reason on stderr. Every other envelope — the event stream, which carries the
# judge's whole prompt — goes to a log under the scratch directory, which nothing a refusal
# reads opens.
set -euo pipefail

if ! script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P) ||
    ! root=$(dirname -- "$script_dir") || ! cd -- "$root"; then
    echo "review-plan-item: could not enter the checkout this script lives in; run it by its path inside a readable checkout, then retry" >&2
    exit 2
fi
# Every judge here runs under `oneharness.judge.toml` and its chain, whose `env_from` names the
# identity indirections — the alternate Codex home and every Claude identity's config
# directory — and whose run-level grant names `$ORCHESTRATOR_DECLINE_RULING`; oneharness
# refuses a run with any of them unset. So this establishes them itself, before any judge
# starts, through the host's one definition of a dispatch's environment, whatever shell ran
# it: a manager's `just review-plan`, a `just channel-reply` to a run no driver holds, whose
# replying process runs this hook, or a driver whose own environment lacks one
# (ai-orchestrator#2547). A review is no launch, so it keeps the rest of the environment it
# was given rather than constructing one. Outside a run the decline wrapper has no
# `ONEPIPELINE_RUN_ID` and refuses.
# shellcheck source=scripts/dispatch-env.sh
if ! source "$script_dir/dispatch-env.sh"; then
    echo "review-plan-item: could not load $script_dir/dispatch-env.sh, which establishes the identity environment the reviewer's judge config names; restore it from the repository, then retry" >&2
    exit 2
fi
export_dispatch_environment review-plan-item || exit "$?"
# The panel's `plan-checklist` judge is llmlint, which `oneagentgraph` spawns from the PATH it
# inherits, and the engine's driver starts this hook with the PATH its launcher left: this
# checkout's `.venv/bin` goes first, so the judge is the llmlint `config/llmlint.version` pins
# rather than whatever another repository installed host-wide, then its `node_modules/.bin`,
# so a bare `onetaskgraph` the reviewer runs is the pinned plan store.
export PATH="$root/.venv/bin:$root/node_modules/.bin:$PATH"
store="$root/node_modules/.bin/onetaskgraph"
judge=("$root/.venv/bin/oneagentgraph" run graphs/planner.yaml --judge-only --member worker)
# Every record is judged under the planner persona's plan-review bar ("a principal engineer
# reviewing a plan before anyone builds from it"), never under the task's own worker persona:
# a worker persona's bar is a completion check, and a task description is never finished
# work, so judging under it refuses tasks as "no commits, no tests" regardless of content. A
# persona path is written relative to the graphs directory, as every plan names one.
plan_reviewer=graphs/../personas/planner.yaml
# What every judge is told it reads: the things the plan-review bar needs said of a plan
# partway through its delivery, so a node not yet landed is never read as work missing and a
# task its run amended is never refused for not restating the amendment, and a merge-path-verified
# criterion is read as the engine's `plan-task` declares it, held to its committed, wired check
# rather than to the merge path passing (`tests/plan_guidance/test_criteria_group_names.py`
# holds the names it uses to that declaration). `framing` is the
# description judge's whole framing, which also says one task is never refused for a sibling's
# defect, which the sibling's own judgment refuses.
plan_document="The submitted response is the plan document itself and the whole of what its author produced. Judge that document under the existing plan-review bar; never ask its author to review it or supply a review or verdict. This is a plan document — a project's description or one of its tasks, or a live edit to one — reviewed under the plan-review bar before or during its delivery. It is not finished work. Its acceptance criteria state what its nodes will deliver, not work this review requires to be done. Its delivery state — task statuses, settlements, landings, change requests, open issues — is not judged. What this review encloses between an llmlint \`ignore-block\` comment for \`plan_describes_only_its_current_version\` and its \`ignore-end\` — an amendment's heading, the attribution and precedence sentences the engine opens it with, and this review's own opening of an amendment section — is applied-record context, written by the engine or this review rather than by the plan's author: it is never a revision narrative of the plan, and the current-version rule judges only the authored clauses after it and the task's own text. A task's own text is not expected to restate its amendment, the criteria its run added by a live edit, or to be rewritten to match it; where the two differ, the amendment binds. A criterion under \`### Merge-path-verified\` is satisfiable inside its dispatch: its bar is the check its \`Check:\` line names being committed and wired into the merge-path check named there, never that merge path passing, and the task's own worker usually writes that check, so it is never refused because its check does not exist yet or is not yet wired. Refuse one placed in the wrong group: a one-off proof, such as a measurement, a backfill or a check of current state, under \`### Merge-path-verified\`, or one whose named check, as the task describes it, would not assert the property it states."
framing="$plan_document When the material under review is one task, judge that task alone: the plan's other files are context, and a defect in one of them is not this task's."
# What a task's judge is told instead: to open the rest of the plan, named beside the task as
# artifacts, so a task building what another provides, or conflicting with one, or serving no
# words of the user's, is refused before anything is dispatched to build it.
task_framing="$plan_document The material under review is one task of this plan, and the artifacts named beside it are the rest of the plan, there to be opened: its other open tasks under tasks/, its delivered tasks under delivered/, settled done by their run, its description under projects/ and its dependency graph, graph.json, whose edges run from a dependency to its dependent. Open the tasks that could affect, or be affected by, this one: its dependencies, its dependents, and any task touching the same files, surface or goal. Refuse this task when another task already provides what it builds, duplicates it, or contradicts it, naming that task. Read the user's words and the manager's guidance from the description, and judge this task against them under the plan-review bar. A defect wholly inside another task is that task's, not this one's: its own review refuses it."
code_framing="These directories, also named beside it as artifacts, are the current code of the repositories this plan changes, each at its publication checkout; open them under the plan-review bar, to find what that code already provides, or could provide more simply or by reuse, for anything the plan builds or adds:"
# What the description's judge is told besides: which tasks beside it are delivered work.
delivered_framing="The tasks under delivered/ beside this description were settled done by their run: they are delivered work, shown as context only. Never refuse the description for the content of one of them."
destination=${ORCHESTRATOR_REVIEW_DESTINATION:-}

if ! scratch=$(mktemp -d "${TMPDIR:-/tmp}/review-plan-item.XXXXXX") ||
    ! mkdir -p "$scratch/tasks" "$scratch/delivered" "$scratch/projects" "$scratch/documents"; then
    echo "review-plan-item: could not make a scratch directory under ${TMPDIR:-/tmp} to lay the judged records out in; free space there or point TMPDIR at a writable directory, then retry" >&2
    exit 2
fi
trap 'rm -rf -- "$scratch" || echo "review-plan-item: could not remove its scratch directory $scratch; remove it by hand" >&2' EXIT
# The judges' harness configs repoint their runtime directory under a dispatch's scratch
# (`oneharness.dispatch.toml`'s `env_from`); outside a dispatch — a manager's `just
# review-plan`, a planning run's command step — that is this run's own scratch.
export ONEPIPELINE_NODE_SCRATCH_DIR="${ONEPIPELINE_NODE_SCRATCH_DIR:-$scratch}"

scratch_failed() {
    echo "review-plan-item: could not write $1 under its scratch directory; free space under ${TMPDIR:-/tmp} or point TMPDIR at a writable directory, then retry" >&2
    exit 2
}

# The document is the engine's (onepipeline docs/contract.md, "The plan-edit hook judges a
# stored record beside its plan"); one missing a field this reads is refused whole rather
# than judged in part.
document="$scratch/document.json"
cat >"$document" || scratch_failed "$document"
# shellcheck disable=SC2016 # jq's own variables, expanded by jq rather than the shell.
shape='def text: type == "string";
    def qualified: text and test("^[^:\\s]+:\\S+$");
    def record: type == "object" and (.title | text) and (.body | text) and (.metadata | type == "object");
    (.plan | qualified) and (.op | text) and (.task.title | text) and (.task.body | text)
    and (.record == null or ((.record.kind | IN("task", "project", "document")) and (.record.id | qualified)))
    and (if .record.kind == "document" then
        (.record.id | sub("^[^:]+:"; "") | length > 0 and . != "." and . != ".."
            and ((contains("/") or contains("\\") or contains("\u0000")) | not))
        else true end)
    and (.node == null or ((.node.id | text) and .node.id != ""
        and (.node.repo == null or (.node.repo | text and . != ""))
        and (.node.deps == null or (.node.deps | type == "array" and all(text and . != "")))))
    and (.context.project | record and (.id | qualified))
    and (.context.tasks | type == "array" and all(record and (.id | qualified)
        and (.status | IN("open", "done")) and (.node == null or (.node | text))
        and (.repo == null or (.repo | text and . != ""))
        and (.depends_on | type == "array" and all(qualified))
        and (.amendment == null or (.amendment | text))))
    and (.context.edges | type == "array" and all((.from | qualified) and (.to | qualified)))
    and (if .op == "review" then .record != null and (.record.kind != "task" or .node != null)
         else .node != null end)'
jq -e "$shape" "$document" >/dev/null 2>&1 || {
    echo "review-plan-item: the plan-edit hook's document is not the engine's documented shape — a qualified plan, an op, a task's title and body, a record, a node, and a context of the project, its tasks and its edges — so nothing was judged; report it to the engine" >&2
    exit 2
}
read_doc() { jq -r "$1" "$document"; }

# The current code of every repository the plan changes, each named once by the checkout
# `onevcs resolve` answers for it, and resolved before anything is judged, so a plan naming a
# repository this host cannot open is judged by no judge at all. `onevcs` itself refuses a
# repository it has not registered and one whose publication checkout it cannot read.
code=()
read_code=""
repositories=$(jq -r '[.node.repo // empty, (.context.tasks[].repo // empty)] | unique | .[]' "$document") || {
    echo "review-plan-item: could not read the repositories the plan changes from the hook document, so nothing was judged; report it to the engine" >&2
    exit 2
}
while IFS= read -r repository; do
    [ -n "$repository" ] || continue
    if ! resolved=$("$root/.venv/bin/onevcs" resolve "$repository") ||
        ! checkout=$(jq -er '.publication_checkout | select(type == "string" and . != "")' <<<"$resolved" 2>/dev/null); then
        echo "review-plan-item: the plan changes $repository, which this host could not resolve to a readable publication checkout (onevcs's answer is above), so no judge could read its code and nothing was judged; register it on this host — add its checkout to the host checkout list and run 'just repos-apply' (docs/host-setup.md, section 7) — or, for a registered checkout that is gone or unreadable, restore it with 'just bootstrap', then retry" >&2
        exit 2
    fi
    code+=(--artifact "$checkout")
    read_code+=" $checkout"
done <<<"$repositories"
[ -z "$read_code" ] || read_code=" $code_framing$read_code."
plan=$(read_doc .plan)
op=$(read_doc .op)
kind=$(read_doc '.record.kind // "task"')
record=$(read_doc '.record.id // ""')
# A live edit's own node: its stored record is left out, its composed task judged in its place.
edited=""
[ "$op" = review ] || edited=$(read_doc .node.id)

# A record's id names its laid-out file, kept to one path component and one file per id: the
# source prefix is dropped, `_` is encoded `_5f` and a store's `<project>/<task>` separator
# `_2f`, so no two ids share a name, and anything else that could leave the directory — a
# dot-only id, a character outside a record id's — is refused before anything is written.
native_file() {
    local native=${1#*:}
    native=${native//_/_5f}
    native=${native//\//_2f}
    if [[ ! "$native" =~ ^[A-Za-z0-9_@+.-]+$ || "$native" =~ ^\.+$ ]]; then
        echo "review-plan-item: the document names the id '$1', which is not one path component, so it cannot be judged; report it to the engine" >&2
        exit 2
    fi
    printf '%s/%s.md\n' "$2" "$native"
}

# The two lines an amendment's applied-record framing is laid out between (the header says why),
# handed to jq as `$open` and `$close`. The marker is spelled in two halves so this file, which
# this repository's own llmlint reads, holds no directive naming a rule only the checklist has.
directive="llmlint"
applied_open="<!-- $directive: ignore-block[plan_describes_only_its_current_version] Applied-record context: the run's framing of the amendment below, written by the engine or this review rather than by the plan's author, which describes no earlier version of the plan; the clauses after it are judged. -->"
applied_close="<!-- $directive: ignore-end[plan_describes_only_its_current_version] -->"
# The engine's `### Amendment` block in a composed task: its heading and the sentences it
# opens with, up to the blank line its clauses follow, enclosed in those lines. Only the
# engine's own opening is enclosed — the precedence sentence its amendments end their opening
# with, after at most its attribution line — so a body whose heading opens any other way, or
# has no blank line with text after it, is left as written and judged whole.
# shellcheck disable=SC2016 # jq's own variables, expanded by jq rather than the shell.
frame_amendment='def engine_opening: (length == 1 or (length == 2 and (.[0] | startswith("Ruling from the "))))
        and (last | test("^(This node.s manager|The user) amended (its|this node.s) bar\\. .* the clause here wins and the contradicted one no longer binds\\.$"));
    def framed: split("\n") as $lines
    | ([$lines | to_entries[] | select(.value == "### Amendment") | .key] | first) as $heading
    | if $heading == null then . else
        $lines[$heading + 1:] as $rest
        | ([range($rest | length) | select($rest[.] == "" and any($rest[. + 1:][]; . != ""))] | first) as $gap
        | if $gap == null or ($rest[:$gap] | engine_opening | not) then . else
            ($heading + 1 + $gap) as $end
            | $lines[:$heading] + [$open] + $lines[$heading:$end] + [$close] + $lines[$end:] | join("\n")
          end
      end;'
# A record's front matter, then its body, then any amendment passed; written through a
# command substitution, which drops a body's trailing newlines, and ended with one. Only the
# judged task's front matter opens with its `id`, the identity its framing names; every
# other laid-out task's is its title, `depends_on` and metadata alone.
# shellcheck disable=SC2016 # jq's own variable, expanded by jq rather than the shell.
compose='"---\n" + ({title, depends_on: (.depends_on | sort), metadata} | if $id != "" then {id: $id} + . else . end | tojson) + "\n---\n" + .body
    + (if $amendment != ""
       then "\n\n" + $open + "\n## Amendment: criteria the run added to this task by a live edit\n\nThis is the run'"'"'s applied record, not a ruling this plan records: the run added these criteria to the task above by a live edit, and they are part of its bar as written. No ruling reference is expected of them, and their having none is no ground to refuse the task. The task'"'"'s own text is not expected to restate them:\n" + $close + "\n\n" + $amendment + "\n"
       else "" end)'
write_task() {
    local task=$1 file=$2 amendment=${3:-} id=${4:-} composed
    composed=$(jq -r --arg amendment "$amendment" --arg id "$id" --arg open "$applied_open" --arg close "$applied_close" \
        "$compose" <<<"$task") || scratch_failed "$file"
    printf '%s\n' "$composed" >"$file" || scratch_failed "$file"
}
tasks=$(jq -c --arg edited "$edited" '.context.tasks[] | select($edited == "" or .node != $edited)' "$document") ||
    scratch_failed "the plan's tasks"
while IFS= read -r task; do
    [ -n "$task" ] || continue
    if [ "$(jq -r .status <<<"$task")" = "done" ]; then layout=delivered; else layout=tasks; fi
    file=$(native_file "$(jq -r .id <<<"$task")" "$scratch/$layout") || exit 2
    write_task "$task" "$file"
done <<<"$tasks"

# The description, every task of the plan named beside it: what the description's judge
# reads, and an artifact of every task's.
described=$(native_file "$(read_doc .context.project.id)" "$scratch/projects") || exit 2
composed=$(jq -r '.context | "---\n" + ({id: .project.id, title: .project.title, metadata: .project.metadata,
    tasks: [.tasks[] | {id, title, depends_on: (.depends_on | sort), metadata}]} | tojson) + "\n---\n" + .project.body' "$document") ||
    scratch_failed "$described"
printf '%s\n' "$composed" >"$described" || scratch_failed "$described"
jq '{project: .context.project.id, edges: .context.edges}' "$document" >"$scratch/graph.json" ||
    scratch_failed "$scratch/graph.json"

# A task's copy link is an object naming each destination's copy by a qualified id, keyed by
# the destination's source name; a link of any other shape is refused.
copy_of='.metadata["onetaskgraph.copies"] | if . == null then {} else . end | if type == "object" and all(.[]; type == "string" and test("^[^:\\s]+:\\S+$")) then . else error("malformed") end'
# The copies whose amendment is read: the one a link names, whatever destination is named; of
# several, the named destination's exactly, or every one when no destination is named.
# shellcheck disable=SC2016 # jq's own variable, expanded by jq rather than the shell.
copies_read='if length > 1 and $destination != "" then [.[$destination] // empty] else [.[]] end | .[]'
# A copy is trusted only when the store answers it as exactly the one record asked for, so a
# copy deleted or re-homed on its board refuses rather than reading as holding no amendment.
# A copy holding one that is not text is refused too.
copy_amendment() {
    local copy=$1 copied
    if ! copied=$("$store" task show "$copy" --json --no-interactive) ||
        ! jq -e --arg copy "$copy" '(.errors // []) == [] and (.items | length) == 1 and .items[0].id == $copy' >/dev/null <<<"$copied" 2>/dev/null; then
        echo "review-plan-item: the plan store could not show $record's board copy $copy as one record to read its amendment (its diagnostic is above), so nothing was judged; repair what it names, then retry" >&2
        exit 2
    fi
    jq -r '.items[0].item.metadata | if has("onepipeline.amendment") then .["onepipeline.amendment"] | if type == "string" then . else error("not text") end else "" end' <<<"$copied" || {
        echo "review-plan-item: $copy holds an amendment that is not text, so nothing was judged; set its onepipeline.amendment to the criteria's text, then retry" >&2
        exit 2
    }
}
# The amendment of the reviewed task: its own, or else its board copy's.
board_amendment() {
    local task=$1 links listed held text amendment="" differ=0
    local -a copies=() holders=()
    links=$(jq -c "$copy_of" <<<"$task") || {
        echo "review-plan-item: $record holds an onetaskgraph.copies that is not an object naming each destination's copy by a qualified id, so no one board copy holds its amendment and nothing was judged; repair its copy link with the plan store, then retry" >&2
        exit 2
    }
    listed=$(jq -r --arg destination "$destination" "$copies_read" <<<"$links") || exit 2
    [ -z "$listed" ] || mapfile -t copies <<<"$listed"
    held=$(jq -c 'keys' <<<"$links") || exit 2
    if [ "${#copies[@]}" -eq 0 ] && [ "$held" != "[]" ]; then
        echo "review-plan-item: $record is copied to the destinations $held, and its copy link holds no copy under '$destination', the destination this review was run for, so nothing was judged; run the review for one of those destinations ('just review-plan $plan <destination>'), then retry" >&2
        exit 2
    fi
    # A copy holding no amendment never disagrees; two distinct texts do.
    for copy in ${copies[@]+"${copies[@]}"}; do
        text=$(copy_amendment "$copy") || exit 2
        [ -n "$text" ] || continue
        [ -n "$amendment" ] || amendment=$text
        [ "$text" = "$amendment" ] || differ=1
        holders+=("$copy")
    done
    if [ "$differ" -ne 0 ]; then
        echo "review-plan-item: $record's board copies ${holders[*]} hold different amendments, so no one amendment binds a review run for no destination and nothing was judged; run the review for the destination whose run binds ('just review-plan $plan <destination>'), then retry" >&2
        exit 2
    fi
    printf '%s' "$amendment"
}

# The images of the document under review that the store holds as files, a name line then a path
# line each. A name is one path component, refused before anything is written under it.
document_images() {
    local shown unsafe
    shown=$("$store" document show "$record" --json --no-interactive) || {
        echo "review-plan-item: the plan store could not show the document $record to read its images (its diagnostic is above), so nothing was judged; repair what it names, then retry" >&2
        exit 2
    }
    if ! jq -e --arg record "$record" '(.errors // []) == [] and (.items | length) == 1 and .items[0].id == $record
            and ((.assets // []) | type == "array" and all(type == "object" and (.name | type == "string") and has("path")
                and (.path | . == null or (type == "string" and test("^[^\n]+$")))))' >/dev/null <<<"$shown" 2>/dev/null; then
        echo "review-plan-item: the plan store answered 'document show $record --json' with something other than that one record, no errors, and assets each holding a text name and a path that is text or null, so nothing was judged; check that the onetaskgraph config/onetaskgraph.version pins is installed, then retry" >&2
        exit 2
    fi
    unsafe=$(jq -c '[.assets // [] | .[].name | select(. == "" or . == "." or . == ".." or test("[/\\\\[:cntrl:]]"))]' <<<"$shown") || exit 2
    if [ "$unsafe" != "[]" ]; then
        echo "review-plan-item: the plan store names images of $record $unsafe, which are not one path component each, so nothing was judged; store each under a bare file name, then retry" >&2
        exit 2
    fi
    jq -r '.assets // [] | .[] | select(.path != null) | .name, .path' <<<"$shown"
}

# What every task's judge is named to open beside the task it judges: each other open task, the
# delivered tasks, the description and the graph.
plan_artifacts() {
    local file
    for file in "$scratch"/tasks/*.md; do
        [ "$file" = "$1" ] || [ ! -e "$file" ] || printf '%s\n' --artifact "$file"
    done
    printf '%s\n' --artifact "$scratch/delivered" --artifact "$described" --artifact "$scratch/graph.json"
}

# The judged file, its framing and artifacts, the subject a task's framing names, and the
# title a refusal names.
artifacts=()
images=()
subject=""
if [ -n "$edited" ]; then
    judged=$(native_file "$edited" "$scratch/tasks") || exit 2
    composed=$(jq -r --arg open "$applied_open" --arg close "$applied_close" "$frame_amendment"' "---\n" + ({id: .node.id, title: .task.title, depends_on: (.node.deps // [])} | tojson) + "\n---\n" + (.task.body | framed)' "$document") ||
        scratch_failed "$judged"
    printf '%s\n' "$composed" >"$judged" || scratch_failed "$judged"
    title=$(read_doc 'if .task.title == "" then .node.id else .task.title end')
    if [ "$op" = add ]; then subject="node $edited, which this live edit adds"; else subject="node $edited, as this live edit ($op) changes it"; fi
    task="$task_framing"
    mapfile -t artifacts < <(plan_artifacts "$judged")
elif [ "$kind" = document ]; then
    judged="$scratch/documents/${record#*:}.md"
    listed=""
    if jq -e '.task.body | contains("./")' "$document" >/dev/null; then
        listed=$(document_images) || exit 2
    fi
    composed=$(jq -r '"---\n" + ({id: .record.id, title: .task.title} | tojson) + "\n---\n" + .task.body' "$document") ||
        scratch_failed "$judged"
    printf '%s\n' "$composed" >"$judged" || scratch_failed "$judged"
    while IFS= read -r name && IFS= read -r path; do
        cp -- "$path" "$scratch/documents/$name" || {
            echo "review-plan-item: could not copy the image $name of $record from $path into the review directory (the reason is above), so nothing was judged; make that file readable and leave free space under ${TMPDIR:-/tmp}, then retry" >&2
            exit 2
        }
        images+=(--artifact "$scratch/documents/$name")
    done <<<"$listed"
    title=$(read_doc .task.title)
    subject="the registered output $record"
    task="This is one registered output of the plan: its design document, spike brief or a spike report. Judge it for describing the plan as it now stands under the plan-review bar, never against a task's bar. The other artifacts are the open tasks under tasks/, delivered tasks under delivered/, the description under projects/ and graph.json, whose edges run from dependency to dependent."
    mapfile -t artifacts < <(plan_artifacts "$judged")
elif [ "$kind" = project ]; then
    judged=$described
    title=$(read_doc .context.project.title)
    task="$framing $delivered_framing"
    artifacts=(--artifact "$scratch/tasks" --artifact "$scratch/delivered")
else
    stored=$(jq -c --arg id "$record" '.context.tasks[] | select(.id == $id and .status == "open")' "$document")
    [ -n "$stored" ] || {
        echo "review-plan-item: the document's context holds no open task $record to review, so nothing was judged; report it to the engine" >&2
        exit 2
    }
    judged=$(native_file "$record" "$scratch/tasks") || exit 2
    # Only an absent amendment (`null`) falls back to the board copy's: the task's own empty
    # text is its amendment, cleared, and binds over whatever a copy still holds.
    if jq -e '.amendment == null' >/dev/null <<<"$stored"; then
        amendment=$(board_amendment "$stored") || exit 2
    else
        amendment=$(jq -r '.amendment' <<<"$stored") || scratch_failed "$judged"
    fi
    write_task "$stored" "$judged" "$amendment" "$record"
    title=$(jq -r .title <<<"$stored")
    subject="the stored task $record"
    task="$task_framing"
    mapfile -t artifacts < <(plan_artifacts "$judged")
fi
title=$(tr -s '[:space:]' ' ' <<<"$title" | sed 's/^ //; s/ $//')
# A task's judge is told, per call, which record is its subject — the identity its judged
# file's front matter opens with, its title, and that file's path under the review directory,
# which the judge is never otherwise given — so no sibling's defect or merit is attributed to it.
[ -z "$subject" ] ||
    task="$task Its subject is $subject, titled '$title', laid out as ${judged#"$scratch"/} under the review directory, its front matter's id naming it: that file alone is the subject of this verdict, and every artifact named beside it is context, whose defects and merits are not this subject's."

# The judge's envelopes go to a log no refusal reads, its stderr kept to be shown when it
# reached no verdict; the verdict is the one `judge-verdict` envelope among them.
events="$scratch/judge-events.jsonl"
status=0
"${judge[@]}" --persona "$plan_reviewer" --task "$task$read_code" --dir "$scratch" --input "$judged" \
    "${artifacts[@]}" ${code[@]+"${code[@]}"} ${images[@]+"${images[@]}"} --output json >"$events" 2>"$scratch/judge.err" || status=$?
verdict=$(jq -c 'select(.kind == "judge-verdict") | .payload' "$events" 2>/dev/null) || verdict=""
if [ "$(jq -s length <<<"$verdict" 2>/dev/null)" != 1 ]; then
    cat -- "$scratch/judge.err" >&2 || :
    echo "review-plan-item: the plan reviewer exited $status without one judge-verdict envelope, so '$title' was not judged; repair what its diagnostic above names, then retry" >&2
    exit 2
fi
# The envelope's documented payload (oneagentgraph's `judge-verdict`): a fail names at least one
# finding with text, so a refusal always carries what refused it; any other shape is no verdict.
# shellcheck disable=SC2016 # jq's own syntax, read by jq rather than the shell.
jq -e '(.verdict | IN("pass", "fail", "could-not-judge"))
    and (.findings | type == "array" and all(type == "object" and (.text | type == "string")))
    and (.verdict != "fail" or (.findings | length > 0 and all(.text != "")))
    and (.reason == null or (.reason | type == "string"))' >/dev/null <<<"$verdict" || {
    cat -- "$scratch/judge.err" >&2 || :
    echo "review-plan-item: the plan reviewer's judge-verdict envelope is not oneagentgraph's documented shape — a verdict of pass, fail or could-not-judge, its findings each with text, a fail naming at least one — so '$title' was not judged; check that the oneagentgraph config/oneagentgraph.version pins is installed, then retry: $verdict" >&2
    exit 2
}
case $(jq -r .verdict <<<"$verdict") in
    pass) exit 0 ;;
    fail)
        # llmlint: ignore-block[tool_output_is_signal] The plan-edit hook contract (onepipeline docs/contract.md, "The plan-edit hook's two streams") makes stdout's first line the refusal's one-line summary and stderr its findings alone, so a resubmission instruction has no place on either; the engine's own refusal tells the manager that none of the reply's edits were applied.
        first=$(jq -r '.findings[0].text' <<<"$verdict" | tr -s '[:space:]' ' ' | sed 's/^ //; s/ $//')
        printf "the plan reviewer refused '%s': %s\n" "$title" "$first"
        jq -r '.findings[] | "  - " + .text' <<<"$verdict" >&2
        # llmlint: ignore-end[tool_output_is_signal]
        exit 1
        ;;
    *)
        echo "review-plan-item: the plan reviewer could not judge '$title': $(jq -r '.reason // "it gave no reason"' <<<"$verdict"); repair what it names, then retry" >&2
        exit 2
        ;;
esac
