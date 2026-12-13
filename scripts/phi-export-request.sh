# shellcheck shell=bash
# What the `phi` domain's two export checks read alike, sourced by
# `scripts/phi-export-check.sh` and `scripts/phi-export-judge.sh`: the request on stdin, the
# sessions it names, the replacement maps those sessions printed, and for a `branch` the
# ignore file as it stands at the branch tip.
#
# Every function reports what failed and what to do on stderr and returns non-zero, which
# its caller turns into a held export. Each step is checked explicitly rather than left to
# `errexit`, because a function called where its status is tested runs with `errexit` off.
# Everything is written under one working directory inside the domain root, removed when
# the check exits.
#
# Strict mode is established here rather than inherited, as the resolvers do.
set -euo pipefail

# What a reader does about a write or removal that failed under the working directory.
phi_export_write_fix="free space or fix permissions under the domain root, then export again"
phi_export_remove_fix="remove it by hand, since it holds plaintext from the domain"

phi_export_label=phi-export
phi_export_work=

phi_export_error() {
    echo "$phi_export_label: $*" >&2
    return 1
}

phi_export_close() {
    [ -z "$phi_export_work" ] || rm -rf -- "$phi_export_work" ||
        echo "$phi_export_label: could not remove $phi_export_work, which holds plaintext export content; remove it by hand" >&2
}

# Create the working directory inside the domain root, read the request from stdin into
# `$phi_export_work/request.json` and validate it. `TMPDIR` is used when it resolves inside
# the domain root, else the `tmp` beside the files the export runner materialized.
phi_export_open() {
    phi_export_label=$1
    local root tmp_root resolved candidate
    root=$(realpath -e -- "$ONEHARNESS_DOMAIN_ROOT") ||
        phi_export_error "the domain root $ONEHARNESS_DOMAIN_ROOT does not resolve; run \`oneharness domain init phi\` as docs/phi-domain.md says" ||
        return 1
    tmp_root=
    for candidate in "${TMPDIR:-}" "$(dirname -- "$ONEHARNESS_DOMAIN_FILES")/tmp"; do
        [ -n "$candidate" ] || continue
        # Contained before anything is created, and again once created, through any link.
        resolved=$(realpath -m -- "$candidate") || continue
        case $resolved in "$root"/*) ;; *) continue ;; esac
        mkdir -p -- "$resolved" 2>/dev/null || continue
        resolved=$(realpath -e -- "$resolved") || continue
        case $resolved in
            "$root"/*)
                tmp_root=$resolved
                break
                ;;
        esac
    done
    [ -n "$tmp_root" ] ||
        phi_export_error "no temporary directory resolves inside the domain root $root; run the check through \`oneharness domain export\`, which provides one" ||
        return 1
    phi_export_work=$(mktemp -d "$tmp_root/$phi_export_label.XXXXXX") ||
        phi_export_error "cannot create a working directory under $tmp_root; free space in the domain root's filesystem and export again" ||
        return 1
    trap phi_export_close EXIT
    cat >"$phi_export_work/request.json" ||
        phi_export_error "could not store the request; free space in the domain root's filesystem and export again" ||
        return 1
    # Slurped, so a stream of several documents is refused rather than judged by its last.
    jq -se 'length == 1 and (.[0] | type == "object" and .schema_version == 1 and has("content")
        and ((has("history_ids") | not) or (.history_ids | type == "array"
            and all(type == "string" and length > 0 and (test("[\\n\\r]") | not)))))' \
        "$phi_export_work/request.json" >/dev/null 2>&1 ||
        phi_export_error "the request is not an export request with a list of single-line history ids; only \`oneharness domain export\` calls this check" ||
        return 1
    jq -r '(.history_ids // [])[]' "$phi_export_work/request.json" >"$phi_export_work/history-ids.txt" ||
        phi_export_error "could not list the request's history ids; $phi_export_write_fix" ||
        return 1
}

# Write each distinct whole string once, in first-occurrence order, to `$2`, reading
# every session with `oneharness history show --domain` under the role file `$1`.
phi_export_session_strings() {
    local config=$1 out=$2 id ids
    : >"$phi_export_work/strings.jsonl" ||
        phi_export_error "could not write the session strings; $phi_export_write_fix" || return 1
    mapfile -t ids <"$phi_export_work/history-ids.txt" ||
        phi_export_error "could not read the request's history ids back; $phi_export_write_fix" ||
        return 1
    for id in ${ids[@]+"${ids[@]}"}; do
        oneharness history show --domain "$ONEHARNESS_DOMAIN" "$id" --config "$config" \
            --format json >"$phi_export_work/session.jsonl" ||
            phi_export_error "session $id could not be read from the domain's history; export only sessions recorded in this domain" ||
            return 1
        jq -c '.. | strings' "$phi_export_work/session.jsonl" >>"$phi_export_work/strings.jsonl" ||
            phi_export_error "session $id's history is not JSON lines; read it with \`oneharness history show --domain $ONEHARNESS_DOMAIN $id\`" ||
            return 1
    done
    # Keep strings JSON-encoded until after de-duplication: line-based uniqueness would
    # remove repeated lines within otherwise different multiline tool outputs.
    jq -sr 'reduce .[] as $s ({seen: {}, strings: []};
        if .seen[$s] then . else .seen[$s] = true | .strings += [$s] end)
        | .strings[]' "$phi_export_work/strings.jsonl" >"$out" ||
        phi_export_error "could not collect distinct session strings; $phi_export_write_fix" ||
        return 1
    rm -f -- "$phi_export_work/session.jsonl" "$phi_export_work/strings.jsonl" ||
        phi_export_error "could not remove $phi_export_work/session.jsonl; $phi_export_remove_fix" ||
        return 1
}

# Append the real values (`keys`) or the fakes (`values`) of every `PHI-REPLACEMENT-MAP`
# line of the strings file `$1` to `$3`. Every line the marker opens must carry one JSON
# object mapping real strings to fake strings; any other is refused, never skipped. The
# marker is the one skills/phi-cleaning-loop/SKILL.md tells a session to print, and
# tests/phi_domain/test_phi_export_e2e.py answers with the skill's own marker to hold the two.
phi_export_replacement_maps() {
    local strings=$1 which=$2 out=$3 status=0
    grep -E '^PHI-REPLACEMENT-MAP( |$)' "$strings" >"$phi_export_work/maps.txt" || status=$?
    [ "$status" -le 1 ] ||
        phi_export_error "could not read the sessions' replacement maps from $strings; $phi_export_write_fix" ||
        return 1
    # Each line on its own, so an empty one or two objects on one line is refused, and every
    # real value and fake on one line, since each is written as a line of its own.
    sed 's/^PHI-REPLACEMENT-MAP//' "$phi_export_work/maps.txt" |
        jq -Rr --arg which "$which" \
            '(try fromjson catch error("not one JSON value"))
             | if type == "object" and all(.[]; type == "string")
                  and all(to_entries[]; (.key + .value) | test("[\\n\\r]") | not)
               then (if $which == "keys" then keys[] else .[] end)
               else error("not a map of strings") end' >>"$out" ||
        phi_export_error "a PHI-REPLACEMENT-MAP line is not one JSON object mapping single-line real strings to single-line fake strings; the session that printed it must print its map again in that shape" ||
        return 1
}

# Write the ignore file as the export carries it to `$1`: for a `branch`, the base commit's
# `.oneanonymizer-ignore.yaml` with the diff's change to it applied; a branch whose base and
# diff hold none, and any other kind, leave no file.
phi_export_tip_ignores() {
    local out=$1 checkout commit present tip=$phi_export_work/tip
    mkdir -p -- "$tip" || phi_export_error "could not create $tip; $phi_export_write_fix" || return 1
    [ "$ONEHARNESS_EXPORT_KIND" = branch ] || return 0
    checkout=$(jq -er '.content.base.checkout | strings' "$phi_export_work/request.json") &&
        commit=$(jq -er '.content.base.commit | strings' "$phi_export_work/request.json") ||
        phi_export_error "a branch export names no base checkout and commit; the engine's branch export always does, so export it again" ||
        return 1
    git -C "$checkout" cat-file -e "$commit^{commit}" 2>/dev/null ||
        phi_export_error "base commit $commit is not readable in $checkout; fetch it there and export again" ||
        return 1
    # Listing the base tree tells a commit holding no ignore file from one git cannot read.
    present=$(git -C "$checkout" ls-tree --name-only "$commit" -- .oneanonymizer-ignore.yaml) ||
        phi_export_error "could not list the tree of $commit in $checkout; check that checkout's object store with \`git -C $checkout fsck\`, then export again" ||
        return 1
    if [ -n "$present" ]; then
        git -C "$checkout" show "$commit:.oneanonymizer-ignore.yaml" >"$tip/.oneanonymizer-ignore.yaml" ||
            phi_export_error "could not read .oneanonymizer-ignore.yaml at $commit in $checkout; check that checkout's object store with \`git -C $checkout fsck\`, then export again" ||
            return 1
    fi
    jq -er '.content.diff | strings' "$phi_export_work/request.json" >"$phi_export_work/branch.diff" ||
        phi_export_error "a branch export carries no diff text; the engine's branch export always does, so export it again" ||
        return 1
    awk '/^diff --git /{keep = ($0 == "diff --git a/.oneanonymizer-ignore.yaml b/.oneanonymizer-ignore.yaml")} keep' \
        "$phi_export_work/branch.diff" >"$phi_export_work/ignores.diff" ||
        phi_export_error "could not extract the diff's change to .oneanonymizer-ignore.yaml; $phi_export_write_fix" ||
        return 1
    if [ -s "$phi_export_work/ignores.diff" ]; then
        (cd "$tip" && git apply --whitespace=nowarn "$phi_export_work/ignores.diff") ||
            phi_export_error "the diff's change to .oneanonymizer-ignore.yaml does not apply to $commit; rebase the branch on its base and export again" ||
            return 1
    fi
    if [ -f "$tip/.oneanonymizer-ignore.yaml" ]; then
        cp -- "$tip/.oneanonymizer-ignore.yaml" "$out" ||
            phi_export_error "could not copy the tip's ignore file to $out; $phi_export_write_fix" ||
            return 1
    fi
}
