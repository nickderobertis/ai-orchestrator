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
#
# The phi domain is optional: a failed initial installation reports the host not ready
# and lets bootstrap continue. Repairs of an existing installation and explicitly chosen
# directories still fail on errors. Scans and exports continue to fail closed.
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
if ! export_phi_plugins_dir; then
    if [ -z "${ONEANONYMIZER_PLUGINS_DATA_DIR:-}" ]; then
        echo "phi-plugins: this host is not ready for the phi domain: the plugin directory could not be resolved (the reason is above), so the plugins ${PLUGINS[*]} cannot be installed; register the canonical checkout with just repos-apply, then run just phi-plugins; bootstrap continues" >&2
        exit 0
    fi
    fail "the host's plugin directory could not be named (the reason is above)"
fi

# The host's own directory, as the helper names it with nothing exported; an exported value
# naming that same directory — as every dispatch's environment does — is still the host's.
host_directory=$(unset ONEANONYMIZER_PLUGINS_DATA_DIR && export_phi_plugins_dir 2>/dev/null &&
    printf %s "$ONEANONYMIZER_PLUGINS_DATA_DIR") || host_directory=

anonymizer=$(PATH="$PATH:$here/.venv/bin" type -P oneanonymizer) ||
    fail "oneanonymizer is not installed, so the plugins ${PLUGINS[*]} cannot be installed; run scripts/session-setup.sh to sync the pinned oneanonymizer-cli into $here/.venv, then retry"

initial_host_setup=false
if [ "$ONEANONYMIZER_PLUGINS_DATA_DIR" = "$host_directory" ] && [ ! -d "$ONEANONYMIZER_PLUGINS_DATA_DIR" ]; then
    initial_host_setup=true
fi

if ! mkdir -p -- "$ONEANONYMIZER_PLUGINS_DATA_DIR"; then
    if [ "$initial_host_setup" = true ]; then
        echo "phi-plugins: this host is not ready for the phi domain: plugin directory $ONEANONYMIZER_PLUGINS_DATA_DIR could not be created, so the plugins ${PLUGINS[*]} are missing; make its parent writable and run just phi-plugins; bootstrap continues" >&2
        exit 0
    fi
    fail "the plugin directory $ONEANONYMIZER_PLUGINS_DATA_DIR could not be created; make its parent writable by you, or export ONEANONYMIZER_PLUGINS_DATA_DIR naming another, then run \`just bootstrap\` again"
fi

if "$anonymizer" plugins check >/dev/null 2>&1; then
    echo "phi-plugins: the oneanonymizer plugins ${PLUGINS[*]} are already healthy in $ONEANONYMIZER_PLUGINS_DATA_DIR; nothing installed" >&2
    exit 0
fi

status=0
"$anonymizer" plugins install "${PLUGINS[@]}" || status=$?
if [ "$status" -ne 0 ] && [ "$initial_host_setup" = true ]; then
    echo "phi-plugins: this host is not ready for the phi domain: its oneanonymizer plugin directory $ONEANONYMIZER_PLUGINS_DATA_DIR was absent and its initial installation failed (the installer exited $status), so the plugins ${PLUGINS[*]} are not installed and every phi scan and export check will refuse until they are; nothing else needs them, so bootstrap continues. To set up phi, create that directory owned by you as docs/phi-domain.md's host setup says, or export ONEANONYMIZER_PLUGINS_DATA_DIR naming another, then run \`just phi-plugins\`" >&2
    exit 0
fi
if [ "$status" -ne 0 ]; then
    # The installer's own message may name no plugin (a refused directory reads only
    # "Permission denied"), so its check names the ones left without an environment.
    "$anonymizer" plugins check >&2 || true
    fail "installing the oneanonymizer plugins ${PLUGINS[*]} into $ONEANONYMIZER_PLUGINS_DATA_DIR failed (exit $status); repair what is reported above, then run \`just bootstrap\` again"
fi
