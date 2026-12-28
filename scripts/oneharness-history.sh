#!/usr/bin/env bash
# `just oneharness-history`, a step of `just bootstrap`: turn oneharness's history on in this
# user's own oneharness config where that file says nothing about it (docs/host-setup.md,
# "Conversations"). Whether it does is `oneharness config`'s answer, never read here, so a
# parent the file `extends` counts; a file that sets it either way is left as it is.
set -euo pipefail

fail() {
    echo "oneharness-history: $*" >&2
    exit 1
}

# llmlint: ignore[changed_behavior_has_e2e] Reachable only when this script's own directory stops being enterable between its start and this line, which no journey can produce without racing the filesystem the test itself runs on.
here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) ||
    fail "this checkout's root could not be resolved; run it by its path in a readable checkout"
readonly ONEHARNESS="$here/.venv/bin/oneharness"
[ -x "$ONEHARNESS" ] ||
    fail "this checkout has no oneharness at $ONEHARNESS; run 'just bootstrap', then retry"

# The user-level file oneharness itself reads.
if [ -n "${ONEHARNESS_CONFIG:-}" ]; then
    config=$ONEHARNESS_CONFIG
elif [ -n "${XDG_CONFIG_HOME:-${HOME:-}}" ]; then
    config=${XDG_CONFIG_HOME:-$HOME/.config}/oneharness/config.toml
else
    fail "HOME is not set, so this user has no config to write; set it, then retry"
fi

# Where `history` comes from in the config file $1, and its value: `default false` where the
# file is silent. The environment is emptied because an `ONEHARNESS_*` variable outranks it.
history_of() {
    env -i HOME="${HOME:-/}" PATH="$PATH" "$ONEHARNESS" config --config "$1" --format json |
        jq -er '.history | "\(.source) \(.value)"'
}

if [ -e "$config" ]; then
    stated=$(history_of "$config") ||
        fail "oneharness could not read $config (the reason is above), so it was left as it is; repair it, then retry"
    if [ "$stated" != "default false" ]; then
        echo "oneharness-history: $config already sets history (${stated##* }); left as it is"
        exit 0
    fi
fi

mkdir -p "$(dirname -- "$config")" ||
    fail "the directory of $config could not be created; make its parent writable, then retry"
# Built beside the file, so a relative `extends` still resolves, and read back before the
# file is touched. The setting goes first: a line after a `[table]` would belong to it.
candidate=$(mktemp "$config.XXXXXX") ||
    fail "nothing could be written beside $config; make its directory writable, then retry"
trap 'rm -f -- "$candidate"' EXIT
{
    echo "# Keep the conversation behind every oneharness run (ai-orchestrator, just bootstrap)."
    echo "history = true"
    [ ! -e "$config" ] || cat -- "$config"
} >"$candidate"
stated=$(history_of "$candidate") && [ "${stated##* }" = true ] ||
    fail "$config would not turn history on with the setting added, so it was left as it is; add 'history = true' to it by hand"
# Written through rather than moved over, so a symlinked file and its mode are kept.
cat -- "$candidate" >"$config" ||
    fail "$config could not be written; make it writable, then retry"
echo "oneharness-history: history turned on in $config"
