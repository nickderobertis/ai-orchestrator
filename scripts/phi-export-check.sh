#!/usr/bin/env bash
# The `phi` domain's `deidentify` export check: one of the two blocking checks
# `oneharness.identities.toml` declares on every export kind, a thin wrapper over
# `oneharness history show --domain` and `oneanonymizer scan`.
#
# oneharness runs it in the domain root with `ONEHARNESS_DOMAIN`, `ONEHARNESS_DOMAIN_ROOT`,
# `ONEHARNESS_EXPORT_KIND` and `ONEHARNESS_DOMAIN_FILES` set and the request
# `{"schema_version": 1, "kind", "content", "history_ids"}` on stdin; exit 0 passes the
# export and any other exit holds it. It fails closed: any finding, any error, an absent
# `oneanonymizer`, an absent domain declaration, or a request it cannot read holds the export.
#
#   1. Each session `history_ids` names is read back with `oneharness history show
#      --domain`; every string of its records is collected as the session's tool output,
#      and every `PHI-REPLACEMENT-MAP <JSON object>` line in them is a real-to-fake map
#      that session's anonymizer printed.
#   2. The values those sessions touched are extracted with `config/phi/touched.yaml`
#      (`--emit values`, Presidio alone), once per export, less every fake a map names.
#      Its plugin timeout is `touched_timeout` seconds rather than the CLI's own.
#   3. The export's content is scanned with `config/phi/export.yaml`, every real value of
#      every map and every touched value as `--known-values` (which no ignore or policy
#      silences), and for `branch` the ignore file as it stands at the branch tip: the base
#      commit's `.oneanonymizer-ignore.yaml` with the diff's change to it applied. Every
#      string of a non-branch export is scanned (`--json`). A branch export is scanned as
#      what its node wrote: every added line of every changed file,
#      written out per file so the model reads each file whole, and every other field but
#      `diff` and `base` — the base being the engine's metadata, and a diff's headers and
#      removed lines no content the branch adds. Its file names are scanned apart, with
#      `config/phi/paths.yaml` (the domain's list) and the known values, each name also with
#      its separators read as spaces, because the model reads nearly any short file name as
#      an identifier. A change it cannot read as text —
#      a binary file, a rename or mode change carrying content, a path git had to quote —
#      holds the export rather than going unscanned.
#
# The request, its sessions, their maps and the tip's ignore file are read by
# `scripts/phi-export-request.sh`, shared with the export judge. Every scan gets the domain's live `privateterms.yaml` as `privateterms.levels` and the
# plugin directory `scripts/phi-sealed-env.sh` names, reading the provisioned plugins and
# writing nothing there. Its working files live only under the live area's `tmp`, inside
# the domain root, and are removed when it exits; it prints nothing a person reads, since
# its output reaches only the domain's encrypted export record.
set -euo pipefail

fail() {
    echo "deidentify: $*" >&2
    exit 1
}

here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) ||
    fail "this checkout's root could not be resolved; run the check from the domain declaration's own checkout"
# shellcheck source=scripts/phi-sealed-env.sh
. "$here/scripts/phi-sealed-env.sh" || fail "could not load scripts/phi-sealed-env.sh from $here; restore it there"
# shellcheck source=scripts/phi-export-request.sh
. "$here/scripts/phi-export-request.sh" || fail "could not load scripts/phi-export-request.sh from $here; restore it there"
export_phi_sealed_environment deidentify || fail "could not establish the sealed environment; correct what it reported above"

: "${ONEHARNESS_DOMAIN:?deidentify: ONEHARNESS_DOMAIN is unset; this runs only as a domain export check, so run it through \`oneharness domain export\`}"
: "${ONEHARNESS_DOMAIN_ROOT:?deidentify: ONEHARNESS_DOMAIN_ROOT is unset; this runs only as a domain export check, so run it through \`oneharness domain export\`}"
: "${ONEHARNESS_EXPORT_KIND:?deidentify: ONEHARNESS_EXPORT_KIND is unset; this runs only as a domain export check, so run it through \`oneharness domain export\`}"
: "${ONEHARNESS_DOMAIN_FILES:?deidentify: ONEHARNESS_DOMAIN_FILES is unset; this runs only as a domain export check, so run it through \`oneharness domain export\`}"

anonymizer=$ORCHESTRATOR_PHI_BIN_ONEANONYMIZER
[ -x "$anonymizer" ] ||
    fail "oneanonymizer is not installed at $anonymizer, so no export can be screened; install it and its plugins as docs/phi-domain.md says, then complete the held export's item"
declaration=$ONEHARNESS_DOMAIN_FILES/privateterms.yaml
[ -f "$declaration" ] ||
    fail "the domain's privateterms.yaml is absent; store it as docs/phi-domain.md says, then complete the held export's item"
# The role file whose domain declaration `history show --domain` reads.
harness_config=${ORCHESTRATOR_PHI_ONEHARNESS_CONFIG:-$here/oneharness.toml}

phi_export_open deidentify || fail "the export was held"
work=$phi_export_work
export TMPDIR=$work
# The plugins' Python would otherwise cache bytecode beside its modules, writing into the
# plugin directory every scan only reads.
export PYTHONDONTWRITEBYTECODE=1

phi_export_session_strings "$harness_config" "$work/tool-outputs.txt" || fail "the export was held"
: >"$work/known.txt" || fail "could not write $work/known.txt; $phi_export_write_fix"
phi_export_replacement_maps "$work/tool-outputs.txt" keys "$work/known.txt" || fail "the export was held"

# Seconds the extraction may take. A node of several turns records megabytes of session
# text, which Presidio reads at about a minute per MB of processor time, so the CLI's own
# plugin timeout holds a clean export on a busy host. It stays under the `timeout_secs` of
# this check in `oneharness.identities.toml`, leaving the export's own scan the rest.
touched_timeout=600
if [ -s "$work/tool-outputs.txt" ]; then
    status=0
    (cd "$work" && "$anonymizer" --privateterms-levels "$declaration" \
        --plugins-timeout-secs "$touched_timeout" scan \
        --workflow "$here/config/phi/touched.yaml" --emit values tool-outputs.txt) \
        >"$work/touched.txt" || status=$?
    [ "$status" -le 1 ] ||
        fail "extracting the touched values failed (oneanonymizer exit $status); check its plugins under $ONEANONYMIZER_PLUGINS_DATA_DIR and export again"
    # A fake a map declares is no value the session read, though the map line itself, and
    # every fixture the worker wrote with it, carries it through the same extraction.
    : >"$work/fakes.txt" || fail "could not write $work/fakes.txt; $phi_export_write_fix"
    phi_export_replacement_maps "$work/tool-outputs.txt" values "$work/fakes.txt" || fail "the export was held"
    status=0
    grep -vxF -f "$work/fakes.txt" "$work/touched.txt" >>"$work/known.txt" || status=$?
    [ "$status" -le 1 ] || fail "could not add the touched values to $work/known.txt; $phi_export_write_fix"
fi

# The ignore file a branch carries, as it stands at the branch tip; none is an empty one.
ignores=$work/ignores.yaml
phi_export_tip_ignores "$ignores" || fail "the export was held"
[ -f "$ignores" ] || printf 'schema_version: 1\nignores: []\n' >"$ignores" || fail "could not write $ignores; $phi_export_write_fix"

# Writes each changed file's added lines, from the branch's diff `$1`, under the directory
# `$2` at the file's own path, and prints each path once; fails naming a change that cannot
# be read as text. Header lines are read only before a block's first hunk, so an added
# line that itself begins `++` is content.
branch_added_files() {
    local diff=$1 tree=$2 staging=$2.split index path
    # llmlint: ignore[changed_behavior_has_e2e] Both directories are new names inside the working directory `phi_export_open` has just created, private to this check, so creating them fails only on a full or read-only domain filesystem, which no journey can stage without breaking the export runner before this line; the branch holds the export with the shared recovery text.
    mkdir -p -- "$staging" "$tree" || {
        echo "could not create $staging and $tree; $phi_export_write_fix" >&2
        return 1
    }
    awk -v split_dir="$staging" '
        function hold(why) { printf "%s; export the branch again once it is fixed\n", why > "/dev/stderr"; held = 1; exit 1 }
        function close_block() {
            if (left_old > 0 || left_new > 0) hold("the diff ends a hunk of " path " before the lines its header counts")
            if (hunks && path == "" && !deleted) hold("the diff changes lines under a block that names no file")
            if (path != "" && !hunks) hold("the diff names " path " as changed but carries no hunk for it")
            if (path != "" && hunks && (renamed || moded)) hold("the diff renames or changes the mode of " path " and changes its content, which is not scanned as added lines; split the rename or mode change from the edit")
            if (binary) hold("the diff changes " (path == "" ? "a file" : path) " as binary, which cannot be scanned as text; keep binary files out of a PHI branch")
            if (file != "") close(file)
        }
        /^diff --git / {
            close_block(); started = 1; path = ""; file = ""; header = 1; hunks = 0
            renamed = 0; moded = 0; binary = 0; deleted = 0; left_old = 0; left_new = 0; next
        }
        !started { if ($0 != "") hold("the diff does not open with a diff --git header"); next }
        $0 == "" && left_old == 0 && left_new == 0 { next }
        header && /^(rename|copy) from / { renamed = 1; next }
        header && /^(rename|copy) to / {
            # A moved file keeps its content, but the node chose its new name, which is scanned.
            renamed = 1; moved = substr($0, index($0, " to ") + 4)
            if (substr(moved, 1, 1) == "\"") hold("the diff names a file git had to quote (" moved "), which cannot be scanned by its name; rename it to plain characters")
            printf "-\t%s\n", moved
            next
        }
        header && /^(old|new) mode / { moded = 1; next }
        header && (/^Binary files / || /^GIT binary patch/) { binary = 1; next }
        header && /^\+\+\+ / {
            name = substr($0, 5)
            sub(/\t$/, "", name)
            if (name == "/dev/null") { deleted = 1; next }
            if (substr(name, 1, 1) == "\"") hold("the diff names a file git had to quote (" name "), which cannot be scanned by its name; rename it to plain characters")
            if (substr(name, 1, 2) != "b/") hold("the diff names a file without its b/ prefix (" name ")")
            path = substr(name, 3)
            if (path in seen) hold("the diff changes " path " in two blocks")
            seen[path] = 1; count++; file = split_dir "/" count
            printf "%s\t%s\n", count, path
            printf "" > file
            next
        }
        /^@@ / && left_old == 0 && left_new == 0 {
            if (!match($0, /^@@ -[0-9]+(,[0-9]+)? \+[0-9]+(,[0-9]+)? @@/)) hold("the diff carries a malformed hunk header in " path)
            split(substr($0, 4, RLENGTH - 6), sides, " ")
            left_old = (index(sides[1], ",") ? substr(sides[1], index(sides[1], ",") + 1) : 1) + 0
            left_new = (index(sides[2], ",") ? substr(sides[2], index(sides[2], ",") + 1) : 1) + 0
            if (deleted && left_new > 0) hold("the diff deletes a file yet adds lines to it")
            header = 0; hunks = 1; next
        }
        header && /^(index |--- |(new|deleted) file mode |(dis)?similarity index )/ { next }
        header && binary { next }
        header { hold("the diff carries a header line git does not write, in " (path == "" ? "a file" : path)) }
        /^\\/ { next }
        left_new > 0 && /^\+/ { left_new--; if (file != "") print substr($0, 2) > file; next }
        left_old > 0 && /^-/ { left_old--; next }
        left_old > 0 && left_new > 0 && /^ / { left_old--; left_new--; next }
        { hold("the diff carries a line outside any hunk its headers count, in " (path == "" ? "a file" : path)) }
        END { if (!held) close_block(); exit held }
    ' "$diff" >"$staging/manifest" || return 1
    while IFS=$'\t' read -r index path; do
        case /$path/ in
            *//* | */../* | */./*) echo "the diff names the file '$path', which is not a plain relative path; export the branch again" >&2; return 1 ;;
        esac
        # A moved file's new name, which carries no added line of its own.
        if [ "$index" = - ]; then
            printf '%s\n' "$path" || return 1
            continue
        fi
        if ! mkdir -p -- "$(dirname -- "$tree/$path")" || ! mv -- "$staging/$index" "$tree/$path"; then
            echo "could not place the added lines of $path under $tree; $phi_export_write_fix" >&2
            return 1
        fi
        printf '%s\n' "$path" || return 1
    done <"$staging/manifest" || return 1
    # llmlint: ignore[changed_behavior_has_e2e] The staging directory is this check's own, emptied by the moves above, so removing it fails only on a filesystem fault no journey can stage; the branch holds the export and names the plaintext left to remove.
    rm -rf -- "$staging" || {
        echo "could not remove $staging; $phi_export_remove_fix" >&2
        return 1
    }
}

paths_status=0
if [ "$ONEHARNESS_EXPORT_KIND" = branch ]; then
    tree=$work/branch
    branch_added_files "$work/branch.diff" "$tree" >"$work/added-paths.txt" ||
        fail "the branch's diff could not be scanned as added lines (its reason is above), so the export was held"
    added=()
    # Only the names that carry added lines: a moved file's new name has none.
    while IFS= read -r path; do
        if [ -f "$tree/$path" ]; then
            added+=("$path")
        fi
    done <"$work/added-paths.txt" ||
        fail "could not read back the branch's file list from $work/added-paths.txt; $phi_export_write_fix"
    jq '.content | del(.diff, .base, .paths)' "$work/request.json" >"$work/content.json" ||
        fail "could not extract the branch's fields to $work/content.json; $phi_export_write_fix"
    # Each name also with its separators read as spaces, since a known value matches only
    # across spaces and a file is named `orlaith-quenby.yaml` rather than `Orlaith Quenby`.
    jq --rawfile added "$work/added-paths.txt" \
        '(((.content.paths // []) + ($added | split("\n") | map(select(. != "")))) | unique) as $names
         | {paths: $names, words: ($names | map(gsub("[-_./]+"; " ")))}' \
        "$work/request.json" >"$work/paths.json" ||
        fail "could not collect the branch's file names to $work/paths.json; $phi_export_write_fix"
    (cd "$tree" && "$anonymizer" --ignores-path "$ignores" --privateterms-levels "$declaration" scan \
        --workflow "$here/config/phi/paths.yaml" --json "$work/paths.json" \
        --known-values "$work/known.txt" --format json) || paths_status=$?
    scanned=("${added[@]}")
else
    tree=$work
    jq '.content' "$work/request.json" >"$work/content.json" || fail "could not extract the export's content to $work/content.json; $phi_export_write_fix"
    scanned=()
fi
status=0
(cd "$tree" && "$anonymizer" --ignores-path "$ignores" --privateterms-levels "$declaration" scan \
    --workflow "$here/config/phi/export.yaml" --json "$work/content.json" \
    --known-values "$work/known.txt" --format json -- ${scanned[@]+"${scanned[@]}"}) || status=$?
for status in "$status" "$paths_status"; do
    case $status in
        0) ;;
        1) fail "the scan found protected values; resolve the held export as docs/phi-domain.md says" ;;
        *) fail "the scan failed (oneanonymizer exit $status); check its plugins under $ONEANONYMIZER_PLUGINS_DATA_DIR and export again" ;;
    esac
done
