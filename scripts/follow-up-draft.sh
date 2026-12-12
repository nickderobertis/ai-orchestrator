#!/usr/bin/env bash
# The command every dispatch and the monitor draft a non-blocking follow-up with, reached
# through `$ORCHESTRATOR_FOLLOW_UP_DRAFT`, and the one `just follow-up` runs for the manager:
#
#     "$ORCHESTRATOR_FOLLOW_UP_DRAFT" --title TITLE --repository HOST/OWNER/NAME \
#         [--path PATH]... [--as node|monitor|manager] [--member NAME] \
#         [--run RUN-ID] < body.md
#
# A wrapper over `onefollowup draft`, which records the draft and owns its format. This
# passes it what the dispatch environment says and nothing else: the batch key, which is the
# run's public id as the engine reads it (`--run`, else `ONEPIPELINE_RUN_ID`); the author
# label (`node:<ONEPIPELINE_NODE_ID>`, `monitor:<member>` or `manager`, from `--as`); and the
# transcript pointer stamp — the engine command that reads the turns a draft came from. It
# runs onefollowup with this checkout's configuration and store — or the ones
# `ONEFOLLOWUP_CONFIG` and `ONEFOLLOWUP_STORE` name — whichever directory the caller drafts
# from, so a worker in another repository's worktree drafts into this host's drafts source.
# Every other argument goes to `onefollowup draft` as it was given.
#
# Two more modes serve a worker sealed in a confidentiality domain, and each refuses `--as`,
# `--member` and `--run`, since the dispatch record, never the caller, says who drafted:
#
#   * Inside the sealed sandbox (`ONEPIPELINE_RELAY_SPOOL` set) it reads neither the engine
#     nor the launcher session and hands its arguments to `onefollowup draft` alone, which
#     spools them to the engine's relay.
#   * Run by that relay outside the sandbox (`ONEPIPELINE_RELAYED=1`, the command a launch
#     names as `ONEPIPELINE_RELAY_FOLLOW_UP_DRAFT`) it accepts only a draft's own content —
#     `--title`, `--repository`, `--path` and a `branch`, `head` or `cwd` stamp — because a
#     sandbox can write a relay request directly and this list is the check that holds. It
#     drafts as `node:$ONEPIPELINE_NODE_ID` into the engine's batch for
#     `$ONEPIPELINE_RUN_ID`, both set by the relay from the dispatch record, with no
#     transcript stamp; onefollowup then screens every field through the domain's
#     `follow-up` export before anything is filed.
set -euo pipefail

usage="\"\$ORCHESTRATOR_FOLLOW_UP_DRAFT\" --title TITLE --repository HOST/OWNER/NAME [--path PATH]... [--as node|monitor|manager] [--member NAME] [--run RUN-ID] < body.md"

# llmlint: ignore[changed_behavior_has_e2e] Reachable only when this script's own directory stops being enterable between its launch and this line; no journey can produce that without racing the filesystem the test itself runs on.
checkout=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd) || {
    echo "follow-up-draft: refused: the checkout this command belongs to could not be resolved; run it by its path in a readable checkout, then retry" >&2
    exit 2
}
onefollowup="$checkout/.venv/bin/onefollowup"
engine="$checkout/node_modules/.bin/onepipeline"

# A sealed worker's draft is attributed by the dispatch record alone.
if [ -n "${ONEPIPELINE_RELAY_SPOOL:-}" ] || [ "${ONEPIPELINE_RELAYED:-}" = 1 ]; then
    for word in "$@"; do
        case "$word" in
            --as | --as=* | --member | --member=* | --run | --run=*)
                echo "follow-up-draft: refused: ${word%%=*} is not taken from a sealed worker, whose draft the engine attributes to its own node and run; nothing was drafted" >&2
                exit 2
                ;;
        esac
    done
fi

# Inside the sandbox: onefollowup spools the arguments to the relay, which runs this script
# again outside it.
if [ -n "${ONEPIPELINE_RELAY_SPOOL:-}" ]; then
    exec "$onefollowup" draft "$@"
fi

# llmlint: ignore-block[changed_behavior_has_e2e] The refusals in this block are driven by tests/phi_domain/test_phi_follow_up_relay_e2e.py. The content it forwards, and the batch and node it drafts under, reach a filed draft only. Manager ruling r6 moves every assertion on a relayed draft that is filed to host-phi-loop: the installed onefollowup hands the domain export an input the installed oneharness refuses, so no relayed draft is filed today and none can carry this value to a test.
if [ "${ONEPIPELINE_RELAYED:-}" = 1 ]; then
    content=()
    while [ $# -gt 0 ]; do
        flag=${1%%=*}
        if [ "$flag" != "$1" ]; then
            value=${1#*=}
            shift
        else
            [ $# -ge 2 ] || { echo "follow-up-draft: refused: $1 was given no value; nothing was drafted" >&2; exit 2; }
            value=$2
            shift 2
        fi
        case "$flag" in
            --title | --repository | --path) ;;
            --stamp)
                case "${value%%=*}" in
                    branch | head | cwd) ;;
                    *)
                        echo "follow-up-draft: refused: a relayed draft takes a branch, head or cwd stamp, not '${value%%=*}'; nothing was drafted" >&2
                        exit 2
                        ;;
                esac
                ;;
            *)
                echo "follow-up-draft: refused: a relayed draft takes only --title, --repository, --path and --stamp, not '$flag'; nothing was drafted" >&2
                exit 2
                ;;
        esac
        content+=("$flag" "$value")
    done
    for name in ONEPIPELINE_RUN_ID ONEPIPELINE_NODE_ID; do
        [ -n "${!name:-}" ] || { echo "follow-up-draft: refused: the relay set no $name, so the draft has no node to attribute it to; nothing was drafted" >&2; exit 2; }
    done
    set -- --run "$ONEPIPELINE_RUN_ID" ${content[@]+"${content[@]}"}
    relayed=true
else
    relayed=false
fi
# llmlint: ignore-end[changed_behavior_has_e2e]

author=node
member=""
run=${ONEPIPELINE_RUN_ID:-}
passed=()
while [ $# -gt 0 ]; do
    case "$1" in
        -h | --help)
            cat <<EOF
usage: $usage

Records one unverified follow-up for the run's follow-up batch; a follow-up agent verifies it
after the run. The body, read from standard input, carries four headings, each with content:
## What happened, ## Where, ## Why it is out of scope, ## Evidence.
EOF
            exit 0
            ;;
        --as | --member | --run)
            [ $# -ge 2 ] || { echo "follow-up-draft: $1 was given no value; usage: $usage" >&2; exit 2; }
            case "$1" in
                --as) author=$2 ;;
                --member) member=$2 ;;
                --run) run=$2 ;;
            esac
            shift 2
            ;;
        *)
            passed+=("$1")
            shift
            ;;
    esac
done

[ -n "$run" ] || { echo "follow-up-draft: no run is named: pass --run RUN-ID, or draft from inside a dispatch, whose ONEPIPELINE_RUN_ID names it; usage: $usage" >&2; exit 2; }
# The run, the node and the member are passed through as the engine and the bus name them:
# each is shell-quoted into the transcript stamp's command, so any value reads back as itself.
run_word=$(printf %q "$run")

stamps=()
case "$author" in
    node)
        node=${ONEPIPELINE_NODE_ID:-}
        label="node${node:+:$node}"
        node_word=""
        [ -z "$node" ] || node_word=" $(printf %q "$node")"
        # A sealed node's transcript is the domain's, and no stamp outside it points there.
        # llmlint: ignore[changed_behavior_has_e2e] The omitted stamp shows only on a filed relayed draft. Manager ruling r6 moves every assertion on a relayed draft that is filed to host-phi-loop: the installed onefollowup hands the domain export an input the installed oneharness refuses, so no relayed draft is filed today and none can carry this value to a test.
        [ "$relayed" = true ] || stamps=(--stamp "transcript=onepipeline transcript $run_word$node_word")
        ;;
    monitor)
        [ -n "$member" ] || { echo "follow-up-draft: --as monitor names its member with --member; usage: $usage" >&2; exit 2; }
        label="monitor:$member"
        # The filter is JSON jq builds from the member, so any member name stays valid JSON.
        # llmlint: ignore[changed_behavior_has_e2e] Reachable only in a checkout whose provisioning removed a pinned tool; a journey that deleted one would break every other test sharing this checkout's install.
        filter=$(jq -nc --arg member "$member" '{include: [{member: $member}]}') || {
            echo "follow-up-draft: jq could not build the monitor's transcript filter; install jq (provision this checkout with 'just bootstrap'), then retry" >&2
            exit 2
        }
        stamps=(--stamp "transcript=onepipeline monitor $run_word --filter $(printf %q "$filter")")
        ;;
    manager) label=manager ;;
    *) echo "follow-up-draft: --as is node, monitor or manager, not '$author'; usage: $usage" >&2; exit 2 ;;
esac

# The owner `onefollowup.yaml`'s review sink names, without which onefollowup refuses every
# verb: what a launch exported, else the manager session this process runs in, as
# `scripts/launcher-session.sh` answers it for every launch.
if [ -z "${ONEFOLLOWUP_HOOKS__OWNER__SESSION:-}" ]; then
    # shellcheck source=scripts/launcher-session.sh
    # llmlint: ignore[boundary_inputs_validated, robust_shell, tool_output_is_signal] A tracked sibling is a checkout invariant, not an input at a trust boundary: one that is missing or will not load is a broken checkout, and the shell says so on the line it fails the source at.
    . "$checkout/scripts/launcher-session.sh"
    [ -n "${ONEPIPELINE_LAUNCHER_SESSION:-}" ] || {
        echo "follow-up-draft: no manager session is named: draft from a dispatch of a run a manager session launched, or from that session itself, whose session id names the owner of the batch's review item; usage: $usage" >&2
        exit 2
    }
    export ONEFOLLOWUP_HOOKS__OWNER__SESSION="$ONEPIPELINE_LAUNCHER_SESSION"
fi

# llmlint: ignore[changed_behavior_has_e2e] Reachable only in a checkout whose provisioning removed a pinned tool; a journey that deleted one would break every other test sharing this checkout's install.
for tool in "$engine" "$onefollowup"; do
    [ -x "$tool" ] || { echo "follow-up-draft: $tool is not installed; provision this checkout with 'just bootstrap', then retry" >&2; exit 2; }
done

# The batch is the run's public id as the engine reads it, any non-empty string.
# llmlint: ignore[changed_behavior_has_e2e] The engine names a public id other than the run id only for a run whose id carries a private repository's term, which no journey's run id does: each is named for its own case, so the journeys hold this read where the two ids agree.
batch=$("$engine" status "$run" --json | jq -er '.public_id | select(type == "string" and length > 0)') || {
    echo "follow-up-draft: the engine named no public id for run '$run', so there is no batch to draft into; check the run with 'just status $run', then retry" >&2
    exit 2
}

exec "$onefollowup" --config "${ONEFOLLOWUP_CONFIG:-$checkout/onefollowup.yaml}" \
    --store "${ONEFOLLOWUP_STORE:-$checkout}" draft \
    --batch "$batch" --author "$label" ${stamps[@]+"${stamps[@]}"} ${passed[@]+"${passed[@]}"}
