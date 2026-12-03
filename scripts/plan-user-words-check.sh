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
#   * a description rendered under a `plan-description` naming none of the `legacy` or
#     `unclaimed` digests below whose `onepipeline.user_words` metadata is missing, whose
#     `quotes` differ from the quotes of its `user_words` answer, or whose `session` differs
#     from that planning project's. Whether those words are the user's is the engine's to say,
#     against oneharness's history at `plan check` and launch, so this check calls no
#     verifier.
#
# A `user_words` answer is held to its shape by the plan store itself, against the one schema
# `templates/brief.md.j2` declares for it (the drift test in
# `tests/manager_guidance/test_brief_variables_guidance.py` holds `plan-task` and
# `plan-description` to the same one), with `onetaskgraph template validate --partial`: no copy
# of that schema is kept here.
#
# A copy keeps no stored answers, so it is read through the record it was copied from: the one
# its `onetaskgraph.origin` names, or, on a board withholding that, the record of a local
# source (`authoring`, or another private one such as `test-fixtures`) whose
# `onetaskgraph.copies` link names it, found by the store's own metadata match on that link
# (`project list --metadata onetaskgraph.copies/<copy's source>=<copy>`, and `task list
# --metadata` the same way for each task). A project rendered from neither plan template, such as a
# spikes project, is outside the check. A record whose provenance digest is one of the
# `legacy` digests below, rendered under a `plan-task` or `plan-description` from before those
# templates declared `user_words`, is exempt, so legacy and in-flight plans are not refused
# here; every other record, a regenerated one or one naming a digest nobody listed, is held to
# every rule. Any read that fails exits non-zero, which the engine reports as a check that
# could not run.
set -euo pipefail

# Every digest `plan-task` and `plan-description` resolved to before they declared `user_words`:
# each version of either template this checkout's history holds, resolved by the pinned
# engine. Every plan record on this host names one of them (or a current one), which
# `tests/e2e/planning/test_user_words_check_e2e.py` holds for the committed records. The list
# is closed: a template change adds nothing here.
#
# `unclaimed` is every digest `plan-description` resolved to after it declared `user_words` and
# before it asked for the planning project's `onepipeline.user_words` claim, held to the words
# and exempt from the claim alone. It is closed the same way.
unclaimed='["sha256:a6e316526e7b58de3719707482743ec0af1391730388aa564a300969eeb1765a"]'
legacy='["sha256:166fa0864a2296b149f185d5d30cda189bf4bc73808e201e3bc17bf532297df2",
"sha256:20634261d034e324c57eb40f6f07e9f4346638500fa74e1e07f84a7ae6b61b6f",
"sha256:2ca618926e4574104170f9d04b18c8f837a2d7ec0fe683538a6cd599cfa33822",
"sha256:399a9cd3cc0b524a23666593f7f1c446dc1b25928587dc08f384bfc31c3c60cc",
"sha256:78047ed4c04a33e3775b7a0573631864896e20d52a069b00e76ece50065d0464",
"sha256:9cb68d3bd24e2adf219a55245c91d457a6ed8760e9d754a36c0428ae3e1da007",
"sha256:f06000650b079fef3e2586ce346781db0d2a73aa0cda518fc827d41a8404fd3e",
"sha256:00c53acf60517fac913d233714f2c0241c535a3502e3391bbf38d908a16cdf30",
"sha256:017d2847cd9e9c40a717d7718bbb5215459c9a8cbb818e5d7a154dcfc732de35",
"sha256:02c4dffa2f5b549c69f5f1d78d6f19a934c864bcffc64548ba4051bc31086e94",
"sha256:094afa20a55d0b9740923d270cdb02667b834b6b43c1b2c59f9e38b68c8e7325",
"sha256:29fe35439d201fb417c9ca362dd7764d107bfb0c6e063301ad2d38b9387da46d",
"sha256:2b9a5855d9a64466bf9c0bd5843e0b8d79f1055e8187d7526c045a2253f22ff3",
"sha256:2ce72cf011b457a75dd854fd458976930f28f25dd1c3720e5992d1f2058d4db0",
"sha256:3549cbc3b9e8c87a1a2abb5afb069ff465627437da387318146d37d20392e1b9",
"sha256:3aa0b10cef465f7f3aec19d71a71bd1510f11ec0e4abb6c2c33db3e690095715",
"sha256:3ad3814d294c7e78a9895d70d4007a528b97fe3a7949ff08ec1a5daf1d56b0fd",
"sha256:46185997cd0d41c74164ff8bc53d2554d279b25293d681b4d31d0a762be351cb",
"sha256:5839c2551180e40b54ce7bf8c98b2406452ee3f43ccf9e99a7b9e76ce0899d1d",
"sha256:5e7430331b1c0f097b329ab7a8866f92ad8f0248ed461ac9683df4fd58ec710c",
"sha256:83400bf2c4f337646840286b9087e7fb8cfc59960802cd9a40f51ee367442817",
"sha256:842cac48fe22081bfd9a2bd1d985ca89e57d99eb56ea85d48b113ab7c1d6e186",
"sha256:8ed7345f5707ac64de6e7d53bafa3a77ef8f5be8e7592d159e33a4d15e682453",
"sha256:97a570e9b14a360440261d52d3f55f098ef8c8c706c80547ae49b13071f54ef7",
"sha256:982143dceb20652173c283d4c6a23d533069366fe76b2c5e0ce065809f503993",
"sha256:a2700ca249859f4340489892643243847ab60e00f9846dbe60af8a336ee3e158",
"sha256:a38f379f547dbf3a903caeb1e60b17c5ab8a4ce293bfab4bf6c861e067086df1",
"sha256:ffdea433a9a5ef8e32c5c0d93ff980b893c7e9d12a0bfd949900264a82ad2b9d"]'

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

# A copy's recorded origin, or else, for a record keeping no answers of its own as a copy
# keeps none, the local record whose own copy link names it: a public board withholds the
# origin, and the side it was copied from keeps the link either way.
source_plan=$(jq -r '.["onetaskgraph.origin"] // empty' <<<"$description") ||
    read_failed "read the origin $plan's metadata records"
described='{}'
[ -n "$source_plan" ] || described=$(answers_of project answers "$plan") || exit 2
if [ -z "$source_plan" ] && [ "$described" = '{}' ]; then
    source_plan=$(original_of project "$plan") || exit 2
fi
if [ -z "$source_plan" ]; then
    source_plan=$plan
elif ! [[ "$source_plan" =~ ^[^:[:space:]]+:[^[:space:]]+$ ]]; then
    read_failed "find, as a qualified id, the plan $plan was copied from"
else
    described=$(answers_of project answers "$source_plan") || exit 2
fi
described=$(shaped "$described") || exit 2
held=$(jq --argjson legacy "$legacy" \
    '.["onetaskgraph.template"].digest as $digest | $legacy | index($digest) | not' <<<"$description") ||
    read_failed "read whether $plan's description is a legacy rendering"
# The claim the description carries, read from the record it was copied from when the copy
# keeps none, and whether its rendering is held to carrying one.
claimed=$(jq --argjson unclaimed "$unclaimed" \
    '.["onetaskgraph.template"].digest as $digest | $unclaimed | index($digest) | not' <<<"$description") ||
    read_failed "read whether $plan's description is rendered before the user-words claim"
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
if ! held_tasks=$(jq -r --argjson legacy "$legacy" '.items[]
    | select(.item.metadata["onetaskgraph.template"].template == "onepipeline:plan-task")
    | select(.item.metadata["onetaskgraph.template"].digest as $digest | $legacy | index($digest) | not)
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
    # A copied task's original, by its copy link, from the project the plan was copied from,
    # which keeps the answers a copy does not.
    if [ -z "$origin" ] && [ "$source_plan" != "$plan" ]; then
        origin=$(sources_asked=${source_plan%%:*} original_of task "$id" --project "$source_plan" --all) || exit 2
    fi
    origin=${origin:-$id}
    [[ "$origin" =~ ^[^:[:space:]]+:[^[:space:]]+$ ]] || read_failed "find, as a qualified id, the task $id was copied from"
    answer=$(answers_of task answers "$origin") || exit 2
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
if [ "$held" = true ] && grep -qx authoring <<<"$local_sources"; then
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
if [ "$held" = true ]; then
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
fi

# shellcheck disable=SC2016 # A jq program, whose `$` names are jq's own.
program='
    def refuse($item; $defect): {node: null, field: null, reason: "\($item): \($defect)"};
    def empty_words: (.user_words | type) != "array" or (.user_words | length) == 0 or (.shaped | not);
    [
      if $held then
        ($described | if empty_words then refuse($plan; "the description answers no user_words, an empty list, or entries not of the brief`s shape; answer it with every entry of the brief`s user_words, verbatim and in order") else empty end),
        ($described | if (.manager_guidance | type) != "string" then refuse($plan; "the description answers no manager_guidance; answer it with the brief`s manager_guidance, verbatim") else empty end),
        (if $brief != null and ($described | has("user_words")) and $described.user_words != $brief.user_words then refuse($plan; "the description`s user_words differ from the brief answers \($brief.id) records; answer it with that list exactly, every entry in order") else empty end),
        (if $brief != null and ($described | has("manager_guidance")) and $described.manager_guidance != $brief.manager_guidance then refuse($plan; "the description`s manager_guidance differs from the brief answers \($brief.id) records; answer it with that text exactly") else empty end),
        if $claimed then
          if ($claim | type) != "object" then refuse($plan; "the description holds no onepipeline.user_words claim of whose session its user_words are; copy the planning project`s onepipeline.user_words object, unchanged, as the description`s metadata")
          else
            (if $claim.quotes != [($described.user_words // [])[] | .quote?] then refuse($plan; "the description`s onepipeline.user_words quotes differ from the quotes of its user_words answer; copy the planning project`s onepipeline.user_words object, unchanged, beside that answer") else empty end),
            (if $brief != null and $brief.session != null and $claim.session != $brief.session then refuse($plan; "the description`s onepipeline.user_words session \($claim.session | tojson) differs from the session \($brief.session | tojson) planning project \($brief.id) records; copy that project`s onepipeline.user_words object, unchanged") else empty end)
          end
        else empty end
      else empty end,
      ($tasks[] | .id as $id | .answers |
        if empty_words then refuse($id; "the task answers no user_words, an empty list, or entries not of the brief`s shape; answer it with the description`s user_words, verbatim and in order")
        elif .user_words != $described.user_words then refuse($id; "the task`s user_words differ from the description`s; answer it with the description`s list exactly, every entry in order")
        else empty end)
    ] | {refusals: .}'
if ! printf '%s\n' "$described" >"$scratch/described.json" || ! printf '%s\n' "$brief" >"$scratch/brief.json"; then
    read_failed "write the plan's answers under $scratch"
fi
jq -cn --arg plan "$plan" --argjson held "$held" --argjson claimed "$claimed" --argjson claim "$claim" \
    --slurpfile described "$scratch/described.json" \
    --slurpfile tasks "$task_answers" --slurpfile brief "$scratch/brief.json" \
    "\$described[0] as \$described | \$brief[0] as \$brief | ${program//\`/\'}" ||
    read_failed "compare $plan's answers with its brief's from the files under $scratch"
