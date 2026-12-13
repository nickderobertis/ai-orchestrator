#!/usr/bin/env bash
# `just bootstrap`'s plugin step: install oneanonymizer's `presidio` and `stanford` plugins
# into the host's one plugin directory, which every `phi` scan and export check only reads
# (docs/phi-domain.md). A thin wrapper over `oneanonymizer plugins check` and `plugins
# install`: where the check reports every plugin healthy nothing is installed, so a second
# bootstrap rebuilds nothing.
#
# The directory is the one `export_phi_plugins_dir` in `scripts/phi-sealed-env.sh` names —
# `ONEANONYMIZER_PLUGINS_DATA_DIR` when exported, else `.oneanonymizer-plugins` in the
# canonical checkout onevcs resolves, from whichever worktree or clone this runs in — so
# provisioning and the sealed scans can never disagree about it. It is created, owned by
# the caller, when missing: nothing here needs sudo. `oneanonymizer` is the first on `PATH`, which is
# what those scans run, with this checkout's pinned `.venv/bin` copy as the fallback for a
# shell that has not put it there.
set -euo pipefail

readonly PLUGINS=(presidio stanford)

fail() {
    echo "phi-plugins: $*" >&2
    exit 1
}

here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) ||
    fail "this checkout's root could not be resolved; run it by its path in a readable checkout"
# shellcheck source=scripts/phi-sealed-env.sh
. "$here/scripts/phi-sealed-env.sh" || fail "could not load scripts/phi-sealed-env.sh from $here; restore it there"
export_phi_plugins_dir || fail "the host's plugin directory could not be named (the reason is above)"

anonymizer=$(PATH="$PATH:$here/.venv/bin" type -P oneanonymizer) ||
    fail "oneanonymizer is not installed, so the plugins ${PLUGINS[*]} cannot be installed; run scripts/session-setup.sh to sync the pinned oneanonymizer-cli into $here/.venv, then retry"

mkdir -p -- "$ONEANONYMIZER_PLUGINS_DATA_DIR" ||
    fail "the plugin directory $ONEANONYMIZER_PLUGINS_DATA_DIR could not be created; make its parent writable by you, or export ONEANONYMIZER_PLUGINS_DATA_DIR naming another, then run \`just bootstrap\` again"

if "$anonymizer" plugins check >/dev/null 2>&1; then
    echo "phi-plugins: the oneanonymizer plugins ${PLUGINS[*]} are already healthy in $ONEANONYMIZER_PLUGINS_DATA_DIR; nothing installed" >&2
    exit 0
fi

status=0
"$anonymizer" plugins install "${PLUGINS[@]}" || status=$?
if [ "$status" -ne 0 ]; then
    # The installer's own message may name no plugin (a refused directory reads only
    # "Permission denied"), so its check names the ones left without an environment.
    "$anonymizer" plugins check >&2 || true
    fail "installing the oneanonymizer plugins ${PLUGINS[*]} into $ONEANONYMIZER_PLUGINS_DATA_DIR failed (exit $status); repair what is reported above, then run \`just bootstrap\` again"
fi
