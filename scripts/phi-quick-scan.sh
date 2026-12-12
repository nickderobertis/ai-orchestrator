#!/usr/bin/env bash
# A sealed PHI worker's own fast check, reached as `$PHI_QUICK_SCAN` (`scripts/phi-sealed-env.sh`
# exports it and every API-key twin grants it): `oneanonymizer scan` with
# `config/phi/quick.yaml` — the pattern-only Presidio step and the domain's shared list —
# over the diff of the current directory against its comparison base, the worker's
# replacement map passed as known values when it exists. It prints the findings and exits
# with the scan's status: 0 clean, 1 findings, 2 when it could not scan. The per-turn
# `phi-scan` judge (`scripts/phi-scan.sh`) still runs the full export workflow and is the
# gate; this only lets a worker find and fix its findings before ending a turn.
set -euo pipefail

if [ $# -gt 0 ]; then
    echo "phi-quick-scan: takes no arguments; run it from the worktree whose diff it scans" >&2
    exit 2
fi
here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || {
    echo "phi-quick-scan: this checkout's root could not be resolved; run it by its path in a readable checkout" >&2
    exit 2
}
# shellcheck source=scripts/phi-sealed-env.sh
. "$here/scripts/phi-sealed-env.sh" || {
    echo "phi-quick-scan: could not load scripts/phi-sealed-env.sh from $here; restore it there" >&2
    exit 2
}
status=0
phi_scan_diff phi-quick-scan quick.yaml "$PWD" || status=$?
exit "$status"
