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
#      (`--emit values`, Presidio alone), once per export.
#   3. The export's content is scanned, every string of it (`--json`), with
#      `config/phi/export.yaml`, every real value of every map and every touched value as
#      `--known-values` (which no ignore or policy silences), and for `branch` the ignore
#      file as it stands at the branch tip: the base commit's `.oneanonymizer-ignore.yaml`
#      with the diff's change to it applied.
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

phi_export_session_strings "$harness_config" "$work/tool-outputs.txt" || fail "the export was held"
: >"$work/known.txt" || fail "could not write $work/known.txt; $phi_export_write_fix"
phi_export_replacement_maps "$work/tool-outputs.txt" keys "$work/known.txt" || fail "the export was held"

if [ -s "$work/tool-outputs.txt" ]; then
    status=0
    (cd "$work" && "$anonymizer" --privateterms-levels "$declaration" scan \
        --workflow "$here/config/phi/touched.yaml" --emit values tool-outputs.txt) \
        >"$work/touched.txt" || status=$?
    [ "$status" -le 1 ] ||
        fail "extracting the touched values failed (oneanonymizer exit $status); check its plugins under $ONEANONYMIZER_PLUGINS_DATA_DIR and export again"
    cat "$work/touched.txt" >>"$work/known.txt" || fail "could not add the touched values to $work/known.txt; $phi_export_write_fix"
fi

# The ignore file a branch carries, as it stands at the branch tip; none is an empty one.
ignores=$work/ignores.yaml
phi_export_tip_ignores "$ignores" || fail "the export was held"
# llmlint: ignore[contracts_have_one_source_or_a_drift_gate] anonymizer-core's empty ignore document, restated until host-anonymizer-adoption installs a oneanonymizer release to reconcile against.
[ -f "$ignores" ] || printf 'schema_version: 1\nignores: []\n' >"$ignores" || fail "could not write $ignores; $phi_export_write_fix"

jq '.content' "$work/request.json" >"$work/content.json" || fail "could not extract the export's content to $work/content.json; $phi_export_write_fix"
status=0
(cd "$work" && "$anonymizer" --ignores-path "$ignores" --privateterms-levels "$declaration" scan \
    --workflow "$here/config/phi/export.yaml" --json content.json --known-values known.txt \
    --format json) || status=$?
case $status in
    0) ;;
    1) fail "the scan found protected values; resolve the held export as docs/phi-domain.md says" ;;
    *) fail "the scan failed (oneanonymizer exit $status); check its plugins under $ONEANONYMIZER_PLUGINS_DATA_DIR and export again" ;;
esac
