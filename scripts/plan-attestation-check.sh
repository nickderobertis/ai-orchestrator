#!/usr/bin/env bash
# The launch gate `config/onepipeline.launch.yaml` registers under `checks`, and a thin
# wrapper over `onetaskgraph ... attestation check-all`: it answers the engine's registered-check
# contract (the loaded plan on stdin, its project as the document's `project`, `{"refusals":
# [...]}` on stdout, exit 0 when it ran) with one refusal per record whose attestation does not
# check `valid`:
#
#   * each of the plan's tasks the store's batched check names, for `plan-review`, under the
#     planner member's current bar (`oneagentgraph run graphs/planner.yaml --judge-only
#     --member worker --persona graphs/../personas/planner.yaml --bar-fingerprint`, the bar `just review-plan` attests under) — `--not-status done --not-status cancelled --state void --state absent` — so a
#     task is skipped by its own status exactly as the review skips it, the withdrawn tasks
#     the launch omits among them, and a member project's task is outside this plan's
#     `--tasks`;
#   * the project, for `plan-review`, under the same bar;
#   * each registered output from `onepipeline plan outputs --kind plan-review --bar`,
#     for plan-review bound by the engine to the current tasks and description;
#   * the design-doc output for design-approval under its template_digest, an unapproved one's
#     refusal carrying the engine's optional `human_item`: the question whose Approve records
#     the approval through the `design-approval` adapter (`scripts/design-approval.sh`), which
#     a refused `start` raises once per document version and `plan check` never raises —
#     skipped when the project's metadata holds `onepipeline.driver`, whatever its value,
#     the record of a prior launch (docs/repo-lifecycle.md, "Updating a plan after its first
#     launch").
#
# The store decides each state (`valid`, `void` with its reason, `absent`); this script only
# relays it. Any read that fails exits non-zero, which the engine reports as a check that
# could not run.
set -euo pipefail

if ! script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P) ||
    ! root=$(dirname -- "$script_dir") || ! cd -- "$root"; then
    echo "plan-attestation-check: could not enter the checkout this script lives in; run it by its path inside a readable checkout, then retry" >&2
    exit 2
fi
store="$root/node_modules/.bin/onetaskgraph"
# The bar's fingerprint covers the planner graph's llmlint judge, which `oneagentgraph` reads
# from the llmlint on its PATH: this checkout's pinned one, first.
export PATH="$root/.venv/bin:$PATH"
if ! input=$(cat) || ! plan=$(jq -er '.project | strings | select(test("^[^:\\s]+:\\S+$"))' <<<"$input"); then
    echo "plan-attestation-check: the engine handed this check no loaded plan naming its project on stdin; run it as a check the engine registers ('onepipeline plan check --check' or a launch config's 'checks'), then retry" >&2
    exit 2
fi
bar=$("$root/.venv/bin/oneagentgraph" run graphs/planner.yaml --judge-only --member worker --persona graphs/../personas/planner.yaml --bar-fingerprint) &&
    [ -n "$bar" ] || {
    echo "plan-attestation-check: could not read the planner graph's review bar (its diagnostic is above); repair graphs/planner.yaml until 'oneagentgraph run graphs/planner.yaml --judge-only --member worker --persona graphs/../personas/planner.yaml --bar-fingerprint' answers, then retry" >&2
    exit 2
}

if ! checks=$(mktemp "${TMPDIR:-/tmp}/plan-attestation-check.XXXXXX"); then
    echo "plan-attestation-check: could not make a scratch file under ${TMPDIR:-/tmp} to gather the attestation checks in; free space there or point TMPDIR at a writable directory, then retry" >&2
    exit 2
fi
trap 'rm -f -- "$checks" || echo "plan-attestation-check: could not remove its scratch file $checks; remove it by hand" >&2' EXIT

relay() {
    local status=0 answer
    answer=$("$@" --json --no-interactive) || status=$?
    [ "$status" -eq 0 ] || [ "$status" -eq 3 ] || return "$status"
    printf '%s\n' "$answer"
}

# A jq read of the store's answers that fails means jq is missing or broken, or the store
# answered something other than the documents its --json documents; the launch is refused
# rather than checked from a partial read.
read_failed() {
    echo "plan-attestation-check: jq could not $1 (its diagnostic is above), so the plan was not checked; check that 'jq --version' answers and that the plan store's answer is the JSON its --json documents, then retry" >&2
    exit 2
}

record() {
    printf '%s\n' "$1" >>"$checks" && return 0
    echo "plan-attestation-check: could not write to its scratch file $checks; free space under ${TMPDIR:-/tmp} or point TMPDIR at a writable directory, then retry" >&2
    exit 2
}

# Whether the engine has launched this project before, read first so that a read that fails
# refuses the launch rather than passing it without the approval check.
if shown=$(relay "$store" project show "$plan"); then
    :
else
    status=$?
    echo "plan-attestation-check: could not read $plan's metadata to tell whether it has been launched before; repair the store error above, then retry the launch" >&2
    exit "$status"
fi
launched=$(jq -er 'select((.errors // []) == []) | .items | select(type == "array" and length == 1) | .[0].item.metadata
    | select(type == "object") | has("onepipeline.driver") | tostring' <<<"$shown") ||
    read_failed "read whether $plan has been launched before from its project metadata"
# The engine owns output registration and binds reviews to the current plan.
if listed=$("$script_dir/onepipeline.sh" plan outputs "$plan" --kind plan-review --bar "$bar" --json); then
    :
else
    status=$?
    echo "plan-attestation-check: could not read registered outputs; repair the plan-store error above, then retry the launch" >&2
    exit "$status"
fi
jq -e '.outputs | type == "array" and all(.[]; (.id | type == "string" and test("^[^:\\s]+:\\S+$"))
    and (.template | type == "string" and . != "")
    and (.template_digest | type == "string" and . != "")
    and (.attestations | type == "array" and all(.[];
        (.kind | type == "string" and . != "") and (.state | IN("valid", "void", "absent"))
        and (.reason == null or (.reason | type == "string")))))' >/dev/null <<<"$listed" ||
    read_failed "read $plan's registered outputs"
found=$(jq -c '.outputs[] | select(.template == "design-doc")' <<<"$listed") ||
    read_failed "find the design document in the outputs"
# A project launched before is checked for its reviews alone: no design approval is required.
approval=()
if [ "$launched" = false ]; then
    if resolved=$("$script_dir/onepipeline.sh" template resolve design-doc --json); then
        :
    else
        status=$?
        echo "plan-attestation-check: could not resolve design-doc; restore its registered template as the error above names, then retry the launch" >&2
        exit "$status"
    fi
    template=$(jq -er '.digest | strings | select(length > 0)' <<<"$resolved") ||
        read_failed "read the design document template's digest"
    approval=(--require "design-approval=$template")
fi
if answer=$(relay "$store" project attestation check-all "$plan" \
    --require "plan-review=$bar" "${approval[@]}" \
    --metadata onetaskgraph.template/template=onepipeline:design-doc \
    --not-status "done" --not-status "cancelled" --state void --state absent); then
    :
else
    status=$?
    echo "plan-attestation-check: could not check attestations; repair the store error above, then retry the launch" >&2
    exit "$status"
fi
jq -e '.entries | type == "array" and all(.[]; (.id | type == "string" and . != "")
    and (.record | IN("project", "task", "document"))
    and (.kind | IN("plan-review", "design-approval"))
    and (.state | IN("valid", "void", "absent"))
    and (.reason == null or (.reason | type == "string")))' >/dev/null <<<"$answer" ||
    read_failed "read $plan's batched attestation checks"
# Each requirement is checked on every record; only the kind required of that record binds.
lines=$(jq -c '.entries[] | select(.record != "document" and .kind == "plan-review")
    | {item: .id, kind, state, reason}' <<<"$answer") ||
    read_failed "read the project and task reviews"
record "$lines"
lines=$(jq -c '.outputs[] | {item: .id} + (([.attestations[] | select(.kind == "plan-review")][0] // {kind: "plan-review", state: "absent"}) | {kind, state, reason})' <<<"$listed") ||
    read_failed "read output reviews"
record "$lines"
approvals=$(jq -c --argjson outputs "$listed" '.entries[]
    | select(.record == "document" and .kind == "design-approval")
    | select(.id as $id | any($outputs.outputs[]; .id == $id and .template == "design-doc"))
    | {item: .id, kind, state, reason}' <<<"$answer") ||
    read_failed "read the design document approvals"
# An unapproved design document's refusal carries the question that approves it, which the
# engine raises on a refused `start` and never on `plan check`: the engine's `HumanItemInput`,
# bound to the key `onetaskgraph document approval snapshot` answers for the document as it
# stands, approved through the configured `design-approval` adapter, which stays the authority
# and refuses a key the content has moved past. Its owner is the launching session, so a
# launch no session identifies carries none.
# shellcheck source=scripts/launcher-session.sh
. "$script_dir/launcher-session.sh"
name=$(jq -r --arg plan "$plan" '.name // $plan | strings' <<<"$input") ||
    read_failed "read the loaded plan's name"
while IFS= read -r line; do
    [ -n "$line" ] || continue
    document=$(jq -r '.item' <<<"$line") || read_failed "read an unapproved design document's id"
    if [ "$(jq -r '.state' <<<"$line")" != valid ] && [ -n "${ONEPIPELINE_LAUNCHER_SESSION:-}" ]; then
        snapshot=$(relay "$store" document approval snapshot "$document" --kind design-approval --bar "$template") || {
            status=$?
            echo "plan-attestation-check: could not read the approval key of $document; repair the store error above, then retry the launch" >&2
            exit "$status"
        }
        line=$(jq -c --argjson snapshot "$snapshot" --argjson outputs "$listed" --arg plan "$plan" \
            --arg name "$name" --arg session "$ONEPIPELINE_LAUNCHER_SESSION" '
            ($snapshot.key | if type == "string" and . != "" then . else error("the snapshot names no key") end) as $key
            | (.item as $id | [$outputs.outputs[] | select(.id == $id) | .url // .path | strings][0]) as $at
            | . + {human_item: {schema_version: 1,
                dedup_key: "design-approval:\(.item):\($key)",
                kind: "question", priority: "medium",
                title: "Is the design of \"\($name)\" approved?",
                body: ((if $at then "[Read the design document](\($at))" else "Read the design document \(.item)" end)
                    + " for \"\($name)\". Choose Approve if it is right as written; the launch of \($plan) is refused until it is approved."),
                choices: [{id: "approve", title: "Approve", description: "The design is right as written, and the plan may run."}],
                owner: {session: $session, run: null, plan: $plan},
                block: {scope: "nothing"},
                approval: {board_copy: .item, key: $key},
                approval_action: {adapter: "design-approval", choice: "approve"}}}' <<<"$line") ||
            read_failed "build the approval question of $document from the store's snapshot and record"
    fi
    record "$line"
done <<<"$approvals"
if [ -z "$found" ] && [ "$launched" = false ]; then
    lines=$(jq -cn --arg plan "$plan" '{item: $plan, kind: "design-approval", state: "absent", reason: "the plan holds no design document rendered from onepipeline:design-doc",
        repair: "write its design document with just finish-plan <authoring plan> and copy it with just copy-plan, then launch again; there is nothing to approve until it exists"}') ||
        read_failed "record the absent design document"
    record "$lines"
fi

jq -s --arg plan "$plan" '{refusals: [.[] | select(.state != "valid") | {node: null, field: null,
    reason: "\(.item): \(.kind) is \(.state)\(if .reason then " (\(.reason))" else "" end); \(if .repair then .repair elif .kind == "plan-review" then "re-review it with just review-plan \($plan), which reviews a board copy on whichever host launches it" elif .human_item then "have the user answer Approve on the question this launch raises for it (the Action items page, or just human-items answer <item> --choice approve relaying their approval), then launch again" else "have the user approve it by answering Approve on a design question for its current content (the Action items page, or just human-items answer <item> --choice approve relaying their approval); a launch from a session this host identifies raises one" end)"}
    + (if .human_item then {human_item} else {} end)]}' "$checks"
