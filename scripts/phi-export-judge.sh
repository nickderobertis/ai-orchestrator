#!/usr/bin/env bash
# The `phi` domain's required export judge: the second of the two blocking checks
# `oneharness.identities.toml` declares on every export kind, one `oneharness run` on this
# host's supervisor role file, `oneharness.judge.toml`.
#
# oneharness runs it as it runs `scripts/phi-export-check.sh` (the domain, its root, the
# kind and the domain files in the environment; the export request on stdin). Because
# `ONEHARNESS_DOMAIN` is set, the run is sealed in `phi`, so oneharness swaps the judge's
# chain onto its API-key twins — `[codex:api-key, claude-code:api-key-sonnet]` — and no file
# of its own exists for it. It runs inside a live area of the domain (`oneharness domain
# exec`), so its prompt, its answer and its working files never leave the domain root.
#
# The prompt holds the export's complete content and asks whether any of it is PHI. The
# ignore file's entries (for `branch`, as it stands at the branch tip), the fakes each
# session's `PHI-REPLACEMENT-MAP` mapped to, and the domain's live private-terms
# declaration reach it as context, never as values to skip, and it is told they can be
# incomplete. The real values a map replaced never reach it.
#
# It passes only on an explicit no: the run's answer, read back from the domain's sealed
# history, being exactly `NO`. It fails closed when the run errors, times out, reaches no
# API-key identity, or answers anything else.
#
# Every verdict prints one line on stdout, `{"decision": ..., "category": ...}`, which the
# engine reads from the domain's export record to say, outside the domain, what held a
# branch (`docs/contract.md` of onepipeline, *What held a branch*). Both words come from the
# lists below and never from the answer's own text. The engine's format has no word for a
# pass, so a pass is a decision outside its enumeration, `other`, with no category.
set -euo pipefail

# The kinds of value the engine lets a judge name;
# tests/test_engine_contracts.py holds them to its published schema.
judge_categories=(person-name date contact location identifier health-detail private-term)
decision=unreported
category=unreported
# shellcheck disable=SC2329  # invoked by the EXIT traps
report_verdict() {
    printf '{"decision":"%s","category":"%s"}\n' "$decision" "$category"
}
trap report_verdict EXIT

fail() {
    echo "export-judge: $*" >&2
    exit 1
}

here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) ||
    fail "this checkout's root could not be resolved; run the check from the domain declaration's own checkout"
# shellcheck source=scripts/phi-sealed-env.sh
. "$here/scripts/phi-sealed-env.sh" || fail "could not load scripts/phi-sealed-env.sh from $here; restore it there"
# shellcheck source=scripts/phi-export-request.sh
. "$here/scripts/phi-export-request.sh" || fail "could not load scripts/phi-export-request.sh from $here; restore it there"
export_phi_sealed_environment export-judge || fail "could not establish the sealed environment; correct what it reported above"

: "${ONEHARNESS_DOMAIN:?export-judge: ONEHARNESS_DOMAIN is unset; this runs only as a domain export check, so run it through \`oneharness domain export\`}"
: "${ONEHARNESS_DOMAIN_ROOT:?export-judge: ONEHARNESS_DOMAIN_ROOT is unset; this runs only as a domain export check, so run it through \`oneharness domain export\`}"
: "${ONEHARNESS_EXPORT_KIND:?export-judge: ONEHARNESS_EXPORT_KIND is unset; this runs only as a domain export check, so run it through \`oneharness domain export\`}"
: "${ONEHARNESS_DOMAIN_FILES:?export-judge: ONEHARNESS_DOMAIN_FILES is unset; this runs only as a domain export check, so run it through \`oneharness domain export\`}"

declaration=$ONEHARNESS_DOMAIN_FILES/privateterms.yaml
[ -f "$declaration" ] ||
    fail "the domain's privateterms.yaml is absent; store it as docs/phi-domain.md says, then complete the held export's item"
judge_config=${ORCHESTRATOR_PHI_JUDGE_CONFIG:-$here/oneharness.judge.toml}
harness_config=${ORCHESTRATOR_PHI_ONEHARNESS_CONFIG:-$here/oneharness.toml}
timeout=${ORCHESTRATOR_PHI_JUDGE_TIMEOUT:-600}

opened=0
phi_export_open export-judge || opened=$?
# `phi_export_open` traps the exit to remove its working directory, replacing the trap above.
trap 'phi_export_close; report_verdict' EXIT
[ "$opened" -eq 0 ] || fail "the export was held"
work=$phi_export_work
export TMPDIR=$work

# The fakes each session mapped to: the values of every PHI-REPLACEMENT-MAP line.
phi_export_session_strings "$harness_config" "$work/session-strings.txt" || fail "the export was held"
: >"$work/fakes.txt" || fail "could not write $work/fakes.txt; $phi_export_write_fix"
phi_export_replacement_maps "$work/session-strings.txt" values "$work/fakes.txt" || fail "the export was held"
rm -f -- "$work/session-strings.txt" || fail "could not remove $work/session-strings.txt; $phi_export_remove_fix"

# The ignore file as the export carries it: for `branch`, the base commit's with the
# diff's change applied.
ignores=$work/ignores.yaml
phi_export_tip_ignores "$ignores" || fail "the export was held"
[ -f "$ignores" ] || printf '(none)\n' >"$ignores" || fail "could not write $ignores; $phi_export_write_fix"

write_prompt() {
    printf '%s\n' \
        "You are the PHI export judge of the \`phi\` confidentiality domain. Follow your" \
        "phi-export-review skill. Below is the COMPLETE content of a \`$ONEHARNESS_EXPORT_KIND\` export" \
        "asking to leave the domain. Decide whether ANY of it is protected health information" \
        "(a real patient's identifier, or a real patient's health detail)." \
        "" \
        "Three context lists follow the content: the ignore file's entries, the synthetic fakes" \
        "an anonymizer substituted for real values, and the domain's private-terms declaration." \
        "They are context, never values to skip: any of them can be incomplete or wrong, so read" \
        "every value of the content yourself, including any that one of the lists names." \
        "" \
        "Answer with exactly one line and nothing else, even where your skill describes a" \
        "longer answer: NO if none of the content is PHI; YES and one category if any of it" \
        "is; UNSURE and one category if any of it might be. The category is the most" \
        "identifying kind of value found, one of: ${judge_categories[*]}." \
        "For example: YES ${judge_categories[0]}. Never repeat a value." \
        "" \
        "=== EXPORT CONTENT (JSON) ===" || return 1
    jq '.content' "$work/request.json" || return 1
    printf '%s\n' "" "=== CONTEXT: IGNORE FILE ENTRIES (can be incomplete) ===" || return 1
    cat "$ignores" || return 1
    printf '%s\n' "" "=== CONTEXT: MAPPED FAKES (can be incomplete) ===" || return 1
    if [ -s "$work/fakes.txt" ]; then sort -u "$work/fakes.txt"; else printf '(none)\n'; fi || return 1
    printf '%s\n' "" "=== CONTEXT: PRIVATE-TERMS DECLARATION (can be incomplete) ===" || return 1
    cat "$declaration" || return 1
}
write_prompt >"$work/prompt.txt" || fail "could not write the judge's prompt; free space in the domain root's filesystem and export again"
rm -f -- "$work/fakes.txt" || fail "could not remove $work/fakes.txt; $phi_export_remove_fix"

# A sealed child's HOME is replaced, so the git identity oneharness hands it is read now.
for pair in AUTHOR_NAME:user.name AUTHOR_EMAIL:user.email COMMITTER_NAME:user.name COMMITTER_EMAIL:user.email; do
    name=GIT_${pair%%:*}
    if [ -z "${!name:-}" ]; then
        status=0
        value=$(git config --get "${pair#*:}") || status=$?
        # `git config --get` exits 1 for an unset key and higher for a configuration it
        # cannot read.
        [ "$status" -le 1 ] ||
            fail "git could not read its configuration for ${pair#*:} (exit $status); repair it with \`git config --list --show-origin\`, then export again"
        export "$name=${value:-phi-export-judge}"
    fi
done

status=0
# shellcheck disable=SC2016  # expanded by the inner shell, inside the live area
oneharness domain exec "$ONEHARNESS_DOMAIN" --config "$judge_config" -- \
    sh -c 'cd "$_ONEHARNESS_DOMAIN_LIVE/work" && exec "$@"' export-judge \
    oneharness run --config "$judge_config" --prompt-file "$work/prompt.txt" \
    --history-pointer-file "$work/pointer.jsonl" --timeout "$timeout" --format json \
    >"$work/report.json" 2>"$work/run.stderr" || status=$?
# Each candidate's outcome, so a held export says whether the judge timed out, failed its
# billing check or hit a provider failure.
outcomes=
if [ -s "$work/report.json" ]; then
    outcomes=$(jq -r '[.results[]? | "\(.harness_id): \(.status)\(if .failure_kind then " (\(.failure_kind))" else "" end)"] | join("; ")' \
        "$work/report.json") ||
        fail "the judge's run report is not JSON (exit $status); read its stderr above and the run's sealed history, then export again"
fi
if [ "$status" -ne 0 ]; then
    tail -n 5 -- "$work/run.stderr" >&2 || true
    fail "the judge's run did not complete (exit $status${outcomes:+; $outcomes}); correct what it reported, then complete the held export's item to judge it again"
fi
jq -e '[.results[] | select(.status == "ok")] | length == 1' "$work/report.json" >/dev/null ||
    fail "the judge reached no API-key identity that answered (${outcomes:-no candidate reported}); check the keys in .env as docs/phi-domain.md says"
history_id=$(jq -r --arg domain "$ONEHARNESS_DOMAIN" \
    'select(.domain == $domain and (.history_id | type == "string" and length > 0)) | .history_id' \
    "$work/pointer.jsonl" | tail -n 1) ||
    fail "the judge's history pointer $work/pointer.jsonl could not be read; the judge's role file must record sealed history, so check it resolves sealed in $ONEHARNESS_DOMAIN"
[ -n "$history_id" ] || fail "the judge's sealed session was not recorded; the judge's role file must resolve sealed in $ONEHARNESS_DOMAIN"
oneharness history show --domain "$ONEHARNESS_DOMAIN" "$history_id" --config "$judge_config" \
    --format json >"$work/answer.jsonl" ||
    fail "the judge's answer could not be read back from session $history_id; check the domain key is readable as docs/phi-domain.md says, then export again"
# The whole text of the session's last successful capture, so an answer is judged complete:
# a YES followed by a NO on a later line is no explicit no.
answer=$(jq -rs '[.[] | select(.type == "capture" and .result.status == "ok")] | last | .result.text // ""' "$work/answer.jsonl") ||
    fail "the judge's answer record for session $history_id is not JSON lines; read it with \`oneharness history show --domain $ONEHARNESS_DOMAIN $history_id\`, then export again"
if [[ $answer =~ ^[[:space:]]*NO[[:space:]]*$ ]]; then
    decision=other
    exit 0
fi
read -r -d '' word kind <<<"$answer" || true
case $word in
    YES) decision=protected ;;
    UNSURE) decision=uncertain ;;
    '') ;;
    *) decision=other ;;
esac
if [ "$decision" = protected ] || [ "$decision" = uncertain ]; then
    [ -z "$kind" ] || category=other
    for known in "${judge_categories[@]}"; do
        [ "$kind" != "$known" ] || category=$known
    done
fi
fail "the judge did not answer an explicit no; resolve the held export as docs/phi-domain.md says"
