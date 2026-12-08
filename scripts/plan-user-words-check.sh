#!/usr/bin/env bash
# The one user-words check: a registered check (`config/onepipeline.launch.yaml`'s `checks`,
# `just check-plan`, and the planning and finishing flows' `check` steps) and a thin wrapper
# over the plan store's own reads, holding every plan to the user's words its brief gave. It
# answers the engine's registered-check contract as `scripts/plan-attestation-check.sh` does:
# the loaded plan on stdin, its project as the document's `project`, `{"refusals": [...]}` on
# stdout, exit 0 when it ran. Each refusal names the record and the defect:
#
#   * the description — the project rendered from `onepipeline:plan-description` — whose
#     `user_words` answer is missing or empty, or whose `manager_guidance` is missing;
#   * an open task (not `done`, not `cancelled`) rendered from `onepipeline:plan-task` whose
#     `user_words` answer is missing or empty, or differs from the description's in any
#     byte, entry or order;
#   * when a planning project of `authoring` records the plan's brief answers — the most
#     recent `templates/planning/planning.md.j2` project whose `plan` answer names
#     the plan, or names the authoring plan a copy was copied from — a description whose
#     `user_words` or `manager_guidance` differ from that planning project's;
#   * a description whose `onepipeline.user_words` metadata is missing, whose `quotes` differ
#     from the quotes of its `user_words` answer, or whose `session` differs from that planning
#     project's. Whether those words are the user's is the engine's to say,
#     against oneharness's history at `plan check` and launch, so this check calls no
#     verifier.
#
# A `user_words` answer is held to its shape by the plan store itself, against the one schema
# `templates/brief.md.j2` declares for it (the drift test in
# `tests/manager_guidance/test_brief_variables_guidance.py` holds `plan-task` and
# `plan-description` to the same one), with `onetaskgraph template validate --partial`: no copy
# of that schema is kept here.
#
# Where a record's answers are read from, for the description and for each open task alike:
#
#   1. A record of a local source (`authoring`, or another `local-md` one such as
#      `test-fixtures`) is asked for its own stored answers first. When it holds any, those
#      are what it is checked against and its `onetaskgraph.origin` is not read, so a record
#      rendered in place is its own original whatever origin it still names.
#   2. A record keeping none, as a copy keeps none, is read through the record it was copied
#      from: the one its `onetaskgraph.origin` names, or, where it names none, the record of a
#      local source whose `onetaskgraph.copies` link names it, found by the store's own
#      metadata match on that link (`project list --metadata onetaskgraph.copies/<copy's
#      source>=<copy>`, and `task list --metadata` the same way for each task).
#   3. A record of any other source is never asked for its own answers while it names an
#      origin, and is read through that origin alone. The scope of 1 is local because asking
#      a board record for its answers is a GitHub request per record, spent against the
#      allowance every manager on this host shares, to learn that a board copy keeps none.
#      So a board record naming an origin that cannot be read stops the check, even one
#      holding answers of its own.
#
# A project rendered from neither plan template, such as a spikes project, is outside the check;
# every record rendered from one, under whichever version of it, is held to every rule. Any
# read that fails exits non-zero, which the engine reports as a check that could not run.
set -euo pipefail

if ! script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P) ||
    ! root=$(dirname -- "$script_dir") || ! cd -- "$root"; then
    echo "plan-user-words-check: could not enter the checkout this script lives in; run it by its path inside a readable checkout, then retry" >&2
    exit 2
fi
store="$root/.venv/bin/onetaskgraph"
if ! input=$(cat) || ! plan=$(jq -er '.project | strings | select(test("^[^:\\s]+:\\S+$"))' <<<"$input"); then
    echo "plan-user-words-check: the engine handed this check no loaded plan naming its project on stdin; run it as a check the engine registers ('onepipeline plan check --check' or a launch config's 'checks'), then retry" >&2
    exit 2
fi

# A read that failed stops the check, naming it and the store's own answer, when it gave one.
read_failed() {
    local answered=""
    [ -z "${2:-}" ] || answered=": $(jq -c '.failure // {errors, next}' <<<"$2" 2>/dev/null || printf '%s' "$2")"
    echo "plan-user-words-check: could not $1${answered:- (its diagnostic is above)}, so $plan was not checked; repair what it names, then retry" >&2
    exit 2
}

if ! scratch=$(mktemp -d "${TMPDIR:-/tmp}/plan-user-words-check.XXXXXX"); then
    echo "plan-user-words-check: could not make a scratch directory under ${TMPDIR:-/tmp} for the plan store's answers; free space there or point TMPDIR at a writable directory, then retry" >&2
    exit 2
fi
trap 'rm -rf -- "$scratch" || echo "plan-user-words-check: could not remove its scratch directory $scratch; remove it by hand" >&2' EXIT
said="$scratch/said"

# One record's stored template answers as JSON — `answers_of project answers <id>` or
# `answers_of task answers <id>` — and `{}` when its source keeps none. Any other answer stops
# the check with the store's own diagnostic.
answers_of() {
    local status=0 answer
    answer=$("$store" "$@" --json --no-interactive 2>"$said") || status=$?
    if [ "$status" -eq 0 ] && jq -e 'type == "object"' >/dev/null 2>&1 <<<"$answer"; then
        printf '%s\n' "$answer"
    elif [ "$status" -ne 0 ] && jq -e '.failure.kind == "no-stored-answers"' >/dev/null 2>&1 <<<"$answer"; then
        printf '{}\n'
    else
        echo "plan-user-words-check: the plan store could not read the stored answers of ${*: -1} (exit $status): $(jq -c '.failure // .' <<<"$answer" 2>/dev/null || printf '%s' "${answer:-nothing on stdout}") $(cat -- "$said" 2>/dev/null); repair what it names, then retry" >&2
        exit 2
    fi
}

# ``$1``'s stored answers with `shaped` added: whether its `user_words`, when it holds a
# non-empty list, is one the brief template's schema accepts, as the plan store validates it.
shaped() {
    local words status=0
    words=$(jq -c 'if (.user_words | type) == "array" and (.user_words | length) > 0 then .user_words else empty end' <<<"$1") ||
        read_failed "read a stored user_words answer" "$1"
    if [ -n "$words" ]; then
        jq -c '{user_words: .}' <<<"$words" >"$scratch/words.json" ||
            read_failed "write a stored user_words answer to $scratch/words.json"
        "$store" template validate "$root/templates/brief.md.j2" --answers "$scratch/words.json" --partial \
            --no-interactive >/dev/null 2>"$said" || status=$?
        [ "$status" -eq 0 ] || [ "$status" -eq 2 ] || read_failed "hold a user_words answer to the brief template's schema ($(cat -- "$said" 2>/dev/null))"
    fi
    jq -c --argjson shaped "$([ "$status" -eq 0 ] && echo true || echo false)" '. + {shaped: $shaped}' <<<"$1" ||
        read_failed "record whether a user_words answer is of the brief's shape" "$1"
}

if ! shown=$("$store" project show "$plan" --json --no-interactive) ||
    ! jq -e '(.errors // []) == [] and (.items | type) == "array" and (.items | length) == 1
        and (.items[0].item.metadata | type == "object")' >/dev/null <<<"$shown"; then
    read_failed "show $plan as one project with its metadata" "${shown:-}"
fi
description=$(jq -c '.items[0].item.metadata' <<<"$shown") || read_failed "read $plan's metadata"
if ! jq -e '.["onetaskgraph.template"].template == "onepipeline:plan-description"' >/dev/null <<<"$description"; then
    printf '{"refusals": []}\n'
    exit 0
fi

# Only local sources are read, never a remote board, which would spend its quota; `authoring`
# first. A local source whose root does not exist yet holds no record and is not asked.
if ! sources=$("$store" sources list --json --no-interactive) ||
    ! local_sources=$(jq -er 'if type == "array" then
            [.[] | select(.kind == "local-md" and ((.state == "available") or ([.error.message | strings
                | select(test("cannot canonicalize root .*No such file or directory"))] | length == 0)))
            | .source | strings] | (map(select(. == "authoring")) + map(select(. != "authoring"))) | .[]
        else error("not a list of sources") end' <<<"$sources"); then
    read_failed "list this configuration's local sources" "${sources:-}"
fi

# Whether the qualified id `$1` is a record of a local source, the only kind asked for its own
# stored answers before its origin: that read is a file here and a GitHub request on a board.
in_local_source() {
    grep -qxF -- "${1%%:*}" <<<"$local_sources"
}

# The local record whose copy link names the copy `$2` under the copy's own source, as the
# store's metadata match answers `$1 list` — `project` over each local source, `authoring`
# first, or `task` over the project the plan was copied from — or nothing, answered empty and
# successfully, since a record no local one was copied to is its own original and each caller
# falls back to it. Further words are that listing's own flags.
original_of() {
    local verb=$1 copy=$2 one_source listed
    shift 2
    while IFS= read -r one_source; do
        [ -n "$one_source" ] || continue
        if ! listed=$("$store" "$verb" list --source "$one_source" "$@" \
            --metadata "onetaskgraph.copies/${copy%%:*}=$copy" --json --no-interactive) ||
            ! jq -e '(.errors // []) == [] and (.next // null) == null and (.items | type) == "array"
                and all(.items[]; .id | type == "string")' >/dev/null <<<"$listed"; then
            read_failed "find the local $verb $copy was copied from" "${listed:-}"
        fi
        jq -er '.items[0].id // empty' <<<"$listed" 2>/dev/null && return 0
    done <<<"${sources_asked:-$local_sources}"
    return 0
}

# The description's own answers when it is local or names no origin. Only one keeping none is
# read through its recorded origin, or else through the local record whose copy link names
# it: a public board withholds the origin, and the side it was copied from keeps the link.
recorded_origin=$(jq -r '.["onetaskgraph.origin"] // empty' <<<"$description") ||
    read_failed "read the origin $plan's metadata records"
described='{}'
if in_local_source "$plan" || [ -z "$recorded_origin" ]; then
    described=$(answers_of project answers "$plan") || exit 2
fi
source_plan=""
if [ "$described" = '{}' ]; then
    source_plan=$recorded_origin
    [ -n "$source_plan" ] || source_plan=$(original_of project "$plan") || exit 2
fi
if [ -z "$source_plan" ]; then
    source_plan=$plan
elif ! [[ "$source_plan" =~ ^[^:[:space:]]+:[^[:space:]]+$ ]]; then
    read_failed "find, as a qualified id, the plan $plan was copied from"
else
    described=$(answers_of project answers "$source_plan") || exit 2
fi
described=$(shaped "$described") || exit 2
# The claim the description carries, read from the record its answers were read through when
# it keeps none.
claim=$(jq -c '.["onepipeline.user_words"] // null' <<<"$description") || read_failed "read $plan's onepipeline.user_words"
if [ "$claim" = null ] && [ "$source_plan" != "$plan" ]; then
    if ! origin=$("$store" project show "$source_plan" --json --no-interactive) ||
        ! jq -e '(.errors // []) == [] and (.items | length) == 1' >/dev/null <<<"$origin" ||
        ! claim=$(jq -c '.items[0].item.metadata["onepipeline.user_words"] // null' <<<"$origin"); then
        read_failed "show $source_plan, which $plan was copied from, for its onepipeline.user_words" "${origin:-}"
    fi
fi

if ! tasks=$("$store" task list --source "${plan%%:*}" --project "$plan" --not-status "done" --not-status cancelled \
    --all --json --no-interactive) || ! jq -e '(.errors // []) == [] and .next == null and (.items | type) == "array"
        and all(.items[]; (.id | type == "string") and (.item.metadata | type == "object"))' >/dev/null <<<"$tasks"; then
    read_failed "list $plan's open tasks whole" "${tasks:-}"
fi
if ! held_tasks=$(jq -r '.items[]
    | select(.item.metadata["onetaskgraph.template"].template == "onepipeline:plan-task")
    | [.id, (.item.metadata["onetaskgraph.origin"] // "")]
    | if (.[0] | test("^[^:\\s]+:\\S+$")) and (.[1] | type == "string") then @tsv else error("\(.[0]) names no qualified id") end' <<<"$tasks"); then
    read_failed "read, as qualified ids, which of $plan's open tasks are rendered from plan-task and where each was copied from"
fi
# Every record's answers reach jq through a file or stdin, never an argument, so a plan whose
# answers pass Linux's 128 KiB per-argument limit is checked rather than refused by `exec`.
task_answers="$scratch/task-answers.jsonl"
: >"$task_answers" || read_failed "write under $scratch"
while IFS=$'\t' read -r id origin; do
    [ -n "$id" ] || continue
    answer='{}' asked=""
    if in_local_source "$id"; then
        answer=$(answers_of task answers "$id") || exit 2
        asked=$id
    fi
    if [ "$answer" = '{}' ]; then
        # A task keeping no answers is read through its recorded origin, or else, by its copy
        # link, through its original in the project the plan was copied from.
        if [ -z "$origin" ] && [ "$source_plan" != "$plan" ]; then
            origin=$(sources_asked=${source_plan%%:*} original_of task "$id" --project "$source_plan" --all) || exit 2
        fi
        origin=${origin:-$id}
        [[ "$origin" =~ ^[^:[:space:]]+:[^[:space:]]+$ ]] || read_failed "find, as a qualified id, the task $id was copied from"
        [ "$origin" = "$asked" ] || answer=$(answers_of task answers "$origin") || exit 2
    fi
    answer=$(shaped "$answer") || exit 2
    jq -c --arg id "$id" '{id: $id, answers: .}' <<<"$answer" >>"$task_answers" ||
        read_failed "gather the stored answers of $id"
done <<<"$held_tasks"

# The planning project recording the plan's brief answers: the most recent one whose `plan`
# answer names the authoring plan and which records `user_words`, or none. `just plan` ids
# each `<native>-planning-<YYYYmmddHHMMSS>`, so the latest id is the latest project; a
# local-md source records no creation time to order by.
# The `authoring` projects are listed whole, every page of them, one JSON item per line, as
# no metadata of a planning project names the plan it plans: that is its `plan` answer.
brief='null'
authoring="$scratch/authoring.jsonl"
: >"$authoring" || read_failed "write the authoring source's projects to $authoring"
if grep -qx authoring <<<"$local_sources"; then
    page=()
    while :; do
        if ! listed=$("$store" project list --source authoring ${page[@]+"${page[@]}"} --json --no-interactive) ||
            ! jq -e '(.errors // []) == [] and (.items | type) == "array"
                and all(.items[]; .id | type == "string") and ((.next // null) | . == null or type == "string")' >/dev/null <<<"$listed"; then
            read_failed "list the authoring source's projects as pages of projects" "${listed:-}"
        fi
        if ! jq -c '.items[]' <<<"$listed" >>"$authoring" || ! next=$(jq -r '.next // ""' <<<"$listed"); then
            read_failed "gather the authoring source's projects"
        fi
        [ -n "$next" ] || break
        page=(--page "$next")
    done
fi
native=${source_plan#*:}
if ! candidates=$(jq -rs --arg prefix "authoring:$native-planning-" '[.[]
    | select(.id | startswith($prefix))
    | select((.item.metadata["onetaskgraph.template"].template // "") | endswith("templates/planning/planning.md.j2"))]
    | sort_by(.id) | reverse | .[].id' "$authoring"); then
    read_failed "find the planning projects of $source_plan"
fi
while IFS= read -r candidate; do
    [ -n "$candidate" ] || continue
    answer=$(answers_of project answers "$candidate") || exit 2
    if jq -e --arg plan "$source_plan" '.plan == $plan and has("user_words")' >/dev/null <<<"$answer"; then
        brief=$(jq -c --arg id "$candidate" --slurpfile listed "$authoring" '{id: $id, user_words, manager_guidance,
            session: ([$listed[] | select(.id == $id) | .item.metadata["onepipeline.user_words"].session] | first)}' <<<"$answer") ||
            read_failed "read the brief answers $candidate records"
        break
    fi
done <<<"$candidates"

# shellcheck disable=SC2016 # A jq program, whose `$` names are jq's own.
program='
    def refuse($item; $defect): {node: null, field: null, reason: "\($item): \($defect)"};
    def empty_words: (.user_words | type) != "array" or (.user_words | length) == 0 or (.shaped | not);
    [
      ($described | if empty_words then refuse($plan; "the description answers no user_words, an empty list, or entries not of the brief`s shape; answer it with every entry of the brief`s user_words, verbatim and in order") else empty end),
      ($described | if (.manager_guidance | type) != "string" then refuse($plan; "the description answers no manager_guidance; answer it with the brief`s manager_guidance, verbatim") else empty end),
      (if $brief != null and ($described | has("user_words")) and $described.user_words != $brief.user_words then refuse($plan; "the description`s user_words differ from the brief answers \($brief.id) records; answer it with that list exactly, every entry in order") else empty end),
      (if $brief != null and ($described | has("manager_guidance")) and $described.manager_guidance != $brief.manager_guidance then refuse($plan; "the description`s manager_guidance differs from the brief answers \($brief.id) records; answer it with that text exactly") else empty end),
      if ($claim | type) != "object" then refuse($plan; "the description holds no onepipeline.user_words claim of whose session its user_words are; copy the planning project`s onepipeline.user_words object, unchanged, as the description`s metadata")
      else
        (if $claim.quotes != [($described.user_words // [])[] | .quote?] then refuse($plan; "the description`s onepipeline.user_words quotes differ from the quotes of its user_words answer; copy the planning project`s onepipeline.user_words object, unchanged, beside that answer") else empty end),
        (if $brief != null and $brief.session != null and $claim.session != $brief.session then refuse($plan; "the description`s onepipeline.user_words session \($claim.session | tojson) differs from the session \($brief.session | tojson) planning project \($brief.id) records; copy that project`s onepipeline.user_words object, unchanged") else empty end)
      end,
      ($tasks[] | .id as $id | .answers |
        if empty_words then refuse($id; "the task answers no user_words, an empty list, or entries not of the brief`s shape; answer it with the description`s user_words, verbatim and in order")
        elif .user_words != $described.user_words then refuse($id; "the task`s user_words differ from the description`s; answer it with the description`s list exactly, every entry in order")
        else empty end)
    ] | {refusals: .}'
if ! printf '%s\n' "$described" >"$scratch/described.json" || ! printf '%s\n' "$brief" >"$scratch/brief.json"; then
    read_failed "write the plan's answers under $scratch"
fi
jq -cn --arg plan "$plan" --argjson claim "$claim" \
    --slurpfile described "$scratch/described.json" \
    --slurpfile tasks "$task_answers" --slurpfile brief "$scratch/brief.json" \
    "\$described[0] as \$described | \$brief[0] as \$brief | ${program//\`/\'}" ||
    read_failed "compare $plan's answers with its brief's from the files under $scratch"
