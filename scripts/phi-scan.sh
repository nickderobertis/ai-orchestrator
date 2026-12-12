#!/usr/bin/env bash
# The `phi-scan` command judge `graphs/phi-node-scope.yaml` puts beside a PHI worker's
# API-key reviewer, speaking onejudge's command-judge protocol (one JSON request on stdin,
# one JSON answer on stdout). Every worker turn is judged by `oneanonymizer scan` with
# `config/phi/export.yaml` over the worktree's diff against its comparison base
# (`phi_scan_diff` in `scripts/phi-sealed-env.sh`): a clean scan completes, a scan with
# findings continues with those findings as the worker's next message, and anything that
# keeps the scan from running — `oneanonymizer` absent, the domain's list absent, the scan
# erroring, a request it cannot read — exits 2, which onejudge fails the turn on as a judge
# error, so no turn passes unscanned. onejudge starts it inside the sealed node's live area,
# so what it prints stays in the domain.
set -euo pipefail

refuse() {
    echo "phi-scan: $*" >&2
    exit 2
}

here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) ||
    refuse "this checkout's root could not be resolved; name the script by its path in a readable checkout"
# shellcheck source=scripts/phi-sealed-env.sh
. "$here/scripts/phi-sealed-env.sh" || refuse "could not load scripts/phi-sealed-env.sh from $here; restore it there"

request=$(cat) || refuse "could not read the judge request from stdin; onejudge's command judge writes one JSON request there, so run this only as that judge"
op=$(jq -er 'select(type == "object") | .op | select(type == "string")' <<<"$request" 2>/dev/null) ||
    refuse "stdin is not one onejudge judge request with an \`op\`; only onejudge's command judge calls this"
# The worktree the request names, else the directory onejudge started this judge in.
worktree=$(jq -r '(.worktree // .evidence.worktree) as $w | if $w == null then "" elif ($w | type) == "string" then $w else error("not a string") end' <<<"$request" 2>/dev/null) ||
    refuse "the request's worktree is not a string; name the dispatch's worktree as a path string, or omit it"
[ -n "$worktree" ] || worktree=$PWD
[ -d "$worktree" ] || refuse "the request's worktree $worktree is not a directory; name the dispatch's existing worktree"

status=0
findings=$(phi_scan_diff phi-scan export.yaml "$worktree") || status=$?
[ "$status" -le 1 ] || exit 2

if [ "$status" -eq 0 ]; then
    reason="oneanonymizer found no protected value in the diff"
    case $op in
        supervisor) jq -nc --arg reason "$reason" '{completion: true, reason: $reason}' ;;
        judge) jq -nc --arg reason "$reason" '{value: true, reason: $reason}' ;;
        assess) jq -nc --arg text "$reason" '{text: $text}' ;;
        *) refuse "op \`$op\` is not one this judge answers; it answers supervisor, judge and assess" ;;
    esac
    exit 0
fi

reason="oneanonymizer flagged values in the diff"
message="The PHI scan of your diff against its base flagged these values:

${findings:-(the scan reported findings but printed none)}

Resolve each one as the phi-cleaning-loop skill says: replace a real value with a fake and add the pair to your replacement map; add a reasoned ignore for a harmless or synthetic one. Then run \$PHI_QUICK_SCAN until it is clean."
case $op in
    supervisor) jq -nc --arg message "$message" --arg reason "$reason" '{completion: false, message: $message, reason: $reason}' ;;
    judge) jq -nc --arg reason "$reason" '{value: false, reason: $reason}' ;;
    assess) jq -nc --arg text "$message" '{text: $text}' ;;
    *) refuse "op \`$op\` is not one this judge answers; it answers supervisor, judge and assess" ;;
esac
