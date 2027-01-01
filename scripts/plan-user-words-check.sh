#!/usr/bin/env bash
# The one user-words check of a plan where it is authored: the registered check `just
# check-plan` runs, the planning and finishing flows' `check` steps, before the plan's review
# seals it, and a thin wrapper over the plan store's own reads, holding the plan to the user's
# words its brief gave. It is never a launch's check: a board launch reads neither authoring
# answers nor session history, because the review already sealed what this check held. It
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
#     recent `templates/planning/planning.md.j2` project whose `plan` answer names the plan —
#     a description whose `user_words` or `manager_guidance` differ from that planning
#     project's;
#   * a description whose `onepipeline.user_words` metadata is missing, whose `quotes` differ
#     from the quotes of its `user_words` answer, or whose `session` differs from that planning
#     project's. Whether those words are the user's is the engine's to say, against
#     oneharness's history, at the `plan check --verify-user-words` `just check-plan` runs, so
#     this check calls no verifier.
#
# A `user_words` answer is held to its shape by the plan store itself, against the one schema
# `templates/brief.md.j2` declares for it (the drift test in
# `tests/manager_guidance/test_brief_variables_guidance.py` holds `plan-task` and
# `plan-description` to the same one), with `onetaskgraph template validate --partial`: no copy
# of that schema is kept here.
#
# Every record is held to its own stored answers, whatever `onetaskgraph.origin` it names, so a
# record rendered in place is its own original; a record keeping none answers no words. The plan
# must be of a local source, where reading a record's answers is a file: a board record is never
# asked for them, which would spend a GitHub request per record to learn a copy keeps none.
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
store="$root/node_modules/.bin/onetaskgraph"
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

# A plan of a local source alone is checked; a board copy is the review's, never this check's.
if ! sources=$("$store" sources list --json --no-interactive) ||
    ! kind=$(jq -er --arg source "${plan%%:*}" 'if type == "array" then
            [.[] | select(.source == $source) | .kind | strings] | first // ""
        else error("not a list of sources") end' <<<"$sources"); then
    read_failed "list this configuration's sources" "${sources:-}"
fi
if [ "$kind" != local-md ]; then
    echo "plan-user-words-check: $plan is a record of ${plan%%:*}, which is not a local source, and this check reads a plan only where it is authored; run 'just check-plan' over the authoring plan, before its review, then copy it" >&2
    exit 2
fi
described=$(answers_of project answers "$plan") || exit 2
described=$(shaped "$described") || exit 2
claim=$(jq -c '.["onepipeline.user_words"] // null' <<<"$description") || read_failed "read $plan's onepipeline.user_words"

if ! tasks=$("$store" task list --source "${plan%%:*}" --project "$plan" --not-status "done" --not-status cancelled \
    --all --json --no-interactive) || ! jq -e '(.errors // []) == [] and .next == null and (.items | type) == "array"
        and all(.items[]; (.id | type == "string") and (.item.metadata | type == "object"))' >/dev/null <<<"$tasks"; then
    read_failed "list $plan's open tasks whole" "${tasks:-}"
fi
if ! held_tasks=$(jq -r '.items[]
    | select(.item.metadata["onetaskgraph.template"].template == "onepipeline:plan-task")
    | .id | if test("^[^:\\s]+:\\S+$") then . else error("\(.) names no qualified id") end' <<<"$tasks"); then
    read_failed "read, as qualified ids, which of $plan's open tasks are rendered from plan-task"
fi
# Every record's answers reach jq through a file or stdin, never an argument, so a plan whose
# answers pass Linux's 128 KiB per-argument limit is checked rather than refused by `exec`.
task_answers="$scratch/task-answers.jsonl"
: >"$task_answers" || read_failed "write under $scratch"
while IFS= read -r id; do
    [ -n "$id" ] || continue
    answer=$(answers_of task answers "$id") || exit 2
    answer=$(shaped "$answer") || exit 2
    jq -c --arg id "$id" '{id: $id, answers: .}' <<<"$answer" >>"$task_answers" ||
        read_failed "gather the stored answers of $id"
done <<<"$held_tasks"

# The planning project recording the plan's brief answers: the most recent one whose `plan`
# answer names the plan and which records `user_words`, or none. `just plan` ids
# each `<native>-planning-<YYYYmmddHHMMSS>`, so the latest id is the latest project; a
# local-md source records no creation time to order by.
# The `authoring` projects are listed whole, every page of them, one JSON item per line, as
# no metadata of a planning project names the plan it plans: that is its `plan` answer.
brief='null'
authoring="$scratch/authoring.jsonl"
: >"$authoring" || read_failed "write the authoring source's projects to $authoring"
if jq -e 'any(.[]; .source == "authoring" and .kind == "local-md")' >/dev/null <<<"$sources"; then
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
native=${plan#*:}
if ! candidates=$(jq -rs --arg prefix "authoring:$native-planning-" '[.[]
    | select(.id | startswith($prefix))
    | select((.item.metadata["onetaskgraph.template"].template // "") | endswith("templates/planning/planning.md.j2"))]
    | sort_by(.id) | reverse | .[].id' "$authoring"); then
    read_failed "find the planning projects of $plan"
fi
while IFS= read -r candidate; do
    [ -n "$candidate" ] || continue
    answer=$(answers_of project answers "$candidate") || exit 2
    if jq -e --arg plan "$plan" '.plan == $plan and has("user_words")' >/dev/null <<<"$answer"; then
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
