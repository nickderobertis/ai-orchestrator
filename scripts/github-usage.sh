#!/usr/bin/env bash
# `just github-usage-install` and `just github-usage-uninstall`: a thin wrapper over `onevcs
# usage shim install` and `shim remove` plus one marked PATH line in `~/.profile` and
# `~/.bashrc` (docs/host-setup.md, "GitHub usage"). `install --bootstrap` reports a host not
# ready and exits 0, so `just bootstrap` continues. The shim execs the absolute path of the
# onevcs that wrote it, so only the canonical checkout's, at the pin, is installed.
set -euo pipefail

bootstrap=0

fail() {
    if [ "$bootstrap" = 1 ]; then
        echo "github-usage: the gh usage shim is not installed: $*; bootstrap continues" >&2
        exit 0
    fi
    echo "github-usage: $*" >&2
    exit 1
}

# llmlint: ignore[changed_behavior_has_e2e] Reachable only when this script's own directory stops being enterable between its start and this line, which no journey can produce without racing the filesystem the test itself runs on.
here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) ||
    fail "this checkout's root could not be resolved; run it by its path in a readable checkout"

#: Where the shim lives: outside every checkout, so reaping a worktree never removes it. The
#: same directory `scripts/session-setup.sh` puts first on every agent session's PATH.
readonly SHIM_DIR="${ONEVCS_USAGE_SHIM_DIR:-$HOME/.local/share/onevcs/shim}"
#: What each line this script adds to a shell startup file ends with, so uninstall removes
#: exactly those lines.
readonly MARKER="# onevcs usage shim: just github-usage-uninstall removes this line"
readonly STARTUP_FILES=("$HOME/.profile" "$HOME/.bashrc")

# Whether $1 holds the marker: 0 it does, 1 it does not or is absent, and a refusal when it
# cannot be read, so an unreadable file is never taken for one without the line.
holds_marker() {
    local status=0
    [ -e "$1" ] || return 1
    grep -qF -- "$MARKER" "$1" || status=$?
    case $status in
        0 | 1) return "$status" ;;
        *) fail "$1 could not be read, so whether it holds the shim's PATH line is unknown; make it readable, then retry" ;;
    esac
}

# The onevcs the shim will name: `GITHUB_USAGE_ONEVCS`, else the canonical checkout's. Set in
# this shell rather than printed, so a refusal ends this script rather than a subshell.
resolve_canonical_onevcs() {
    local origin resolved canonical
    if [ -n "${GITHUB_USAGE_ONEVCS:-}" ]; then
        onevcs=$GITHUB_USAGE_ONEVCS
        return
    fi
    origin=$(git -C "$here" remote get-url origin 2>/dev/null) ||
        fail "$here has no readable git origin, so onevcs cannot name the canonical checkout whose onevcs the shim should run; run from a checkout of this repository, or export GITHUB_USAGE_ONEVCS naming the binary"
    resolved=$("$here/.venv/bin/onevcs" resolve "$origin" 2>&1) ||
        fail "onevcs could not resolve $origin to its canonical checkout ($resolved); register it with 'just repos-apply', or export GITHUB_USAGE_ONEVCS naming the binary"
    # llmlint: ignore[changed_behavior_has_e2e] onevcs answers a resolved identity with the absolute publication checkout it registered, so only a registry another tool corrupted reaches this refusal; no journey can make the pinned onevcs answer otherwise.
    canonical=$(jq -er '.publication_checkout | select(type == "string" and startswith("/"))' <<<"$resolved" 2>/dev/null) ||
        fail "onevcs named no absolute publication checkout for $origin ($resolved); register it with 'just repos-apply', or export GITHUB_USAGE_ONEVCS naming the binary"
    onevcs=$canonical/.venv/bin/onevcs
}

install() {
    local onevcs='' pin version line file quoted
    resolve_canonical_onevcs
    pin=$(tr -d '[:space:]' <"$here/config/onevcs.version" 2>/dev/null) ||
        fail "config/onevcs.version could not be read in $here, so the pin the shim's onevcs must be at is unknown; restore it there"
    [ -x "$onevcs" ] ||
        fail "$onevcs is not an executable onevcs, so the shim would run nothing; run 'just bootstrap' in the canonical checkout first, then retry"
    version=$("$onevcs" --version 2>&1) ||
        fail "$onevcs could not report its version ($version); repair that checkout with 'just bootstrap' there, then retry"
    [ "$version" = "onevcs $pin" ] ||
        fail "$onevcs is '$version', not the 'onevcs $pin' config/onevcs.version pins; sync that checkout to this pin with 'just bootstrap' there, then retry"
    # The directory is written into shell startup files and joined into PATH, so only an
    # absolute path of plain characters is taken: no separator, quote, expansion or newline.
    [[ $SHIM_DIR =~ ^/[A-Za-z0-9._/@+-]+$ ]] ||
        fail "the shim directory '$SHIM_DIR' is not an absolute path of letters, digits and ._/@+- alone, so no PATH entry can name it safely; export ONEVCS_USAGE_SHIM_DIR as one, then retry"
    mkdir -p "$SHIM_DIR" ||
        fail "the shim directory $SHIM_DIR could not be created; make its parent writable, then retry"
    "$onevcs" usage shim install --dir "$SHIM_DIR" >/dev/null ||
        fail "onevcs could not write the shim into $SHIM_DIR (the reason is above); repair that, then retry"
    printf -v quoted '%q' "$SHIM_DIR"
    line="case \":\$PATH:\" in :$quoted:*) ;; *) PATH=$quoted:\$PATH; export PATH ;; esac $MARKER"
    for file in "${STARTUP_FILES[@]}"; do
        holds_marker "$file" && continue
        printf '%s\n' "$line" >>"$file" ||
            fail "the shim is written but $file could not be appended to, so a new shell would not find it; make $file writable, then run 'just github-usage-install' again"
    done
    echo "github-usage: gh shim installed in $SHIM_DIR, running $onevcs; a new shell or agent session puts it first on PATH"
}

uninstall() {
    local onevcs file kept status
    onevcs=${GITHUB_USAGE_ONEVCS:-$here/.venv/bin/onevcs}
    if [ -e "$SHIM_DIR/gh" ]; then
        "$onevcs" usage shim remove --dir "$SHIM_DIR" >/dev/null ||
            fail "onevcs could not remove the shim from $SHIM_DIR (the reason is above); repair that, then retry"
    fi
    for file in "${STARTUP_FILES[@]}"; do
        holds_marker "$file" || continue
        # Every other line kept byte for byte — the `x` keeps trailing newlines through the
        # substitution — and written back in place, so the file keeps its owner, mode and
        # links. `grep -v` exits 1 when no line is left, and only above that on an error.
        status=0
        kept=$(
            grep -vF -- "$MARKER" "$file"
            status=$?
            printf x
            exit "$status"
        ) || status=$?
        # llmlint: ignore[changed_behavior_has_e2e] `holds_marker` has just read this file, so only a file made unreadable between the two reads reaches this, which no journey can produce without racing the filesystem it runs on.
        [ "$status" -le 1 ] || fail "$file could not be read back, so it was left as it was; make it readable, then retry"
        printf '%s' "${kept%x}" >"$file" ||
            fail "$file could not be rewritten, so it was left as it was; make it writable, then retry"
    done
    echo "github-usage: gh shim removed from $SHIM_DIR; gh is the real one again in every new shell"
}

if [ "$#" -eq 1 ] && [ "$1" = install ]; then
    install
elif [ "$#" -eq 2 ] && [ "$1" = install ] && [ "$2" = --bootstrap ]; then
    bootstrap=1
    install
elif [ "$#" -eq 1 ] && [ "$1" = uninstall ]; then
    uninstall
else
    fail "unknown arguments ($# given: $*); run it as '$0 install [--bootstrap]' or '$0 uninstall'"
fi
