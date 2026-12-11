#!/usr/bin/env bash
# Idempotent setup for the `llmlint` LLM-judge tier (llmlint + oneharness).
#
# Installs the `llmlint` binary from PyPI via `uv tool`. `llmlint-cli` wraps the
# prebuilt binary and depends on `oneharness-cli`, so one dependency resolution
# fetches both wheels (no Rust toolchain, no github.com reachability). llmlint
# finds `oneharness` beside its own binary in the tool venv, so this one install
# is a complete llmlint setup. Called by `scripts/session-setup.sh` and exposed as
# `just setup-llmlint`; safe to run by hand. Always exits 0 so a flaky install
# never aborts session startup.
#
# `--check` installs nothing: it holds the `llmlint` PATH resolves to `LLMLINT_MIN` and
# exits non-zero, naming the repair, when it is absent or older. `.githooks/pre-push`
# runs it first, so a host whose linter predates the floor is refused before the
# provisioning and gate that would otherwise fail on it an hour later; installing stays
# this script's default mode, a deliberate host step.
#
# Harness selection: `llmlint.yml` names `oneharness.llmlint.toml` under `oneharness.config`,
# which owns the judged tier's routing and models — no ONEHARNESS_* override needed.
#
# Ceiling: the highest `llmlint-cli` at or above the floor whose declared
# `oneharness-cli` requirement admits the release `config/oneharness.version` names.
# That pin is the `oneharness` every judged run reaches (the recipes that run llmlint
# put `.venv/bin` first), and a llmlint requiring a newer one refuses every run with
# `oneharness <pin> is too old` — which an uncapped install did here on the next session
# start. So the pin is handed to uv's resolver as a constraint and no ceiling version is
# written; `tests/test_llmlint_release_pin.py` holds the installed release to the pin.
# When nothing satisfies the rule, or the pin cannot be read, the installed llmlint is
# left as it is.
# llmlint: ignore-file[robust_shell, tool_output_is_signal, boundary_inputs_validated] deliberate for a session-startup installer (see header): `set -e` is omitted so a flaky install can't abort the hook — the script owns its exit codes and, outside the read-only `--check`, always exits 0; success logs progress while failures log-and-continue rather than block startup; and the toolchain is installed from PyPI (`uv tool install llmlint-cli`) whose wheels ship with Trusted Publishing + PEP 740 attestations, so no unvalidated external input is executed.
set -uo pipefail

# Floor: llmlint >= 0.4.13: `llmlint rules` prints the rules that would judge given paths
# before anything is written, with no harness started and no model called
# (https://github.com/nickderobertis/llmlint/pull/268); `tests/test_llmlint_release_pin.py`
# runs it over `config/plan-checklist.llmlint.yml` for a task document not yet written. It subsumes 0.4.11, under which
# `llmlint fingerprint` prints the judge digest the cached
# `workspace:lint-llm-diff` target keys on, a reply leaving a selected rule unanswered
# is refused rather than read as a pass. It is also the release the libyaml-removal plan
# adopts: from 0.4.8 llmlint reads its configs with `serde-saphyr` in place of
# `serde_yaml_ng` (https://github.com/nickderobertis/llmlint/pull/242), so the wheel's
# SBOM declares no libyaml translation — which `tests/test_linked_libraries.py` holds of
# the installed release. It subsumes 0.4.6, under which --diff reviews
# a renamed file by its edits, not as an all-added new file, and holds an edited rename
# to the version-bump rule, and 0.4.1, which keys the on-disk plugin cache by the
# version it fetched and revalidates a stale entry instead of keeping the first version a host
# ever saw. Below it a long-lived host silently pins every plugin at whatever it first
# resolved, so a rule a plugin has since added is reported as an unknown rule and a
# suppression naming it fails — while a fresh checkout's CI passes over the same tree.
# That cost two dispatches here. `llmlint plugins list` is the same release's way of
# seeing it: per entry, its pin, the version it resolved, and when the origin last
# confirmed it.
#
# It subsumes the 0.3.29 floor, whose judge prompt requires every distinct violation of
# a failing rule to be reported, and the 0.3.25 floor's role=llmlint labelling that keeps
# judge telemetry separate from agent telemetry. It also crosses 0.4.0, which is
# breaking: positional `FILES` are intersected with the configured file globs rather
# than replacing them. Nothing here passes positional files — `just lint-llm-diff` scopes
# by `--diff` — so this host is unaffected by that half.
# llmlint: ignore[changed_behavior_has_e2e] declarative dependency floor only; the installer's selection is driven by tests/e2e/llmlint_installer/test_setup_llmlint_e2e.py.
readonly LLMLINT_MIN="0.4.13"
script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
repo_root=$(dirname -- "$script_dir")
readonly repo_root
# The one source of the ceiling: the `oneharness` release this checkout adopts.
readonly ONEHARNESS_PIN_FILE="$repo_root/config/oneharness.version"
# Where `uv tool` links the executables it installs; its own override is honoured so
# a caller pointing the install at a throwaway tool dir finds what it installed.
readonly BIN_DIR="${UV_TOOL_BIN_DIR:-$HOME/.local/bin}"

log() { printf 'setup-llmlint: %s\n' "$*" >&2; }

# Whether dotted release $1 is at or above $2, compared component by component as
# integers (a missing component reads 0); pure bash, since macOS `sort` has no `-V`.
release_at_least() {
  local -a have need
  local i
  IFS=. read -ra have <<<"$1"
  IFS=. read -ra need <<<"$2"
  for ((i = 0; i < ${#have[@]} || i < ${#need[@]}; i++)); do
    if ((10#${have[i]:-0} != 10#${need[i]:-0})); then
      ((10#${have[i]:-0} > 10#${need[i]:-0}))
      return
    fi
  done
}

# The `--check` mode. Its words open `pre-push:` because the hook is its caller and
# prints nothing of its own around them.
check_floor() {
  local repair="run 'just setup-llmlint', then retry" reported detected
  if ! command -v llmlint >/dev/null 2>&1; then
    printf 'pre-push: llmlint is not installed; required %s or later; %s\n' \
      "$LLMLINT_MIN" "$repair" >&2
    return 1
  fi
  reported=$(llmlint --version 2>/dev/null) || reported=''
  detected=$(printf '%s\n' "$reported" | grep -oE '[0-9]+(\.[0-9]+)+' | head -n 1)
  if [ -z "$detected" ]; then
    printf "pre-push: llmlint reports no version ('%s'), so it cannot be held to required %s; %s\n" \
      "$reported" "$LLMLINT_MIN" "$repair" >&2
    return 1
  fi
  if ! release_at_least "$detected" "$LLMLINT_MIN"; then
    printf 'pre-push: llmlint %s is below required %s; %s\n' "$detected" "$LLMLINT_MIN" "$repair" >&2
    return 1
  fi
}

if [ "${1:-}" = "--check" ]; then
  check_floor
  exit
fi

# The pinned `oneharness-cli` release, or a logged failure naming the file.
read_oneharness_pin() {
  local pin
  if [ ! -r "$ONEHARNESS_PIN_FILE" ]; then
    log "cannot read the oneharness pin at $ONEHARNESS_PIN_FILE; leaving the installed llmlint as it is"
    return 1
  fi
  pin=$(tr -d '[:space:]' < "$ONEHARNESS_PIN_FILE")
  case "$pin" in
    '' | *[!0-9.]*)
      log "the oneharness pin at $ONEHARNESS_PIN_FILE reads '$pin', which is not a release; leaving the installed llmlint as it is"
      return 1
      ;;
  esac
  printf '%s\n' "$pin"
}

# The `llmlint-cli` release the rule selects under the pin, as uv's resolver answers
# without installing anything; empty when nothing resolves, with uv's report logged.
selected_llmlint() {
  local resolved
  if ! resolved=$(printf '%s\n' "llmlint-cli>=$LLMLINT_MIN" "oneharness-cli==$1" \
    | uv pip compile - --no-header --no-annotate --quiet 2>&1); then
    printf '%s\n' "$resolved" >&2
    return 0
  fi
  printf '%s\n' "$resolved" | sed -n 's/^llmlint-cli==//p'
}

# The `llmlint-cli` release the tool environment holds, as `uv tool list` reports it:
# empty, with status 0, when uv lists no such tool, and status 1 when uv cannot list.
installed_llmlint() {
  local listing
  listing=$(uv tool list 2>/dev/null) || return 1
  printf '%s\n' "$listing" | sed -n 's/^llmlint-cli v\([^ ]*\)$/\1/p'
}

# Whether `uv tool install --upgrade` may be handed the host's llmlint: it rewrites the
# receipt and removes and recreates the link even when nothing changes, so for a moment
# no `llmlint` exists — a moment that lands inside other checkouts' gate runs when many
# sessions start. So it is handed only an install that is missing, not runnable, or a
# release other than the selected one, and never one this run cannot tell apart from
# the selected release: a release query that fails or answers nothing, or a tool list
# uv cannot read, leaves a runnable llmlint as it is, and
# `tests/test_llmlint_release_pin.py` names a host whose install has parted from the pin.
#
# Current is the release alone, not the receipt's `--with oneharness-cli==<pin>`: other
# repositories' installers on this host run `uv tool install --upgrade llmlint-cli` into
# the same tool directory with no `--with`, which drops that line while leaving the same
# release in place, and reinstalling over it would recreate the link on the next session
# start for nothing. The pin constrains which release resolves; the `oneharness` a
# judged run reaches is the one on PATH, which wins over the copy beside llmlint.
needs_install() {
  local pin=$1 selected installed
  if [ ! -x "$BIN_DIR/llmlint" ]; then
    log "no runnable llmlint at $BIN_DIR/llmlint"
    return 0
  fi
  if ! installed=$(installed_llmlint); then
    log "uv could not list its tools, so the installed llmlint's release is unknown; leaving it as it is"
    return 1
  fi
  if [ -z "$installed" ]; then
    log "$BIN_DIR/llmlint is not a uv tool install of llmlint-cli"
    return 0
  fi
  selected=$(selected_llmlint "$pin")
  if [ -z "$selected" ]; then
    log "the release query for llmlint-cli >= $LLMLINT_MIN under oneharness-cli $pin failed or answered nothing; leaving the installed llmlint-cli $installed as it is"
    return 1
  fi
  if [ "$installed" = "$selected" ]; then
    log "llmlint-cli $selected under oneharness-cli $pin is already installed; leaving it as it is"
    return 1
  fi
  log "llmlint-cli $installed is installed and the pin selects $selected"
  return 0
}

# Serialize the decision and the install across every run linking into this bin
# directory, whichever checkout started it: a run that finds another installing waits,
# then finds the release it installed current, rather than reinstalling over a link just
# made. The lock is the bin directory itself, opened and locked whole, so nothing is
# written beside the link and nothing into uv's tool directory, every entry of which uv
# reads as a tool. A run that cannot take it goes on unserialized, as every run did
# before the lock.
lock_bin_dir() {
  if ! command -v flock >/dev/null 2>&1; then
    log "flock not found; going on unserialized"
    return 0
  fi
  if ! mkdir -p "$BIN_DIR" 2>/dev/null || ! { exec 9<"$BIN_DIR"; } 2>/dev/null; then
    log "cannot open $BIN_DIR to lock it; going on unserialized"
    return 0
  fi
  flock 9 || log "flock could not lock $BIN_DIR; going on unserialized"
}

ensure_toolchain() {
  local pin
  if ! command -v uv >/dev/null 2>&1; then
    log "uv not found; cannot install llmlint (install uv: https://docs.astral.sh/uv/)"
    return 0
  fi
  pin=$(read_oneharness_pin) || return 0
  lock_bin_dir
  needs_install "$pin" || return 0
  log "installing the highest llmlint-cli >= $LLMLINT_MIN that runs under oneharness-cli $pin (the release config/oneharness.version pins) via uv tool"
  uv tool install --upgrade "llmlint-cli>=$LLMLINT_MIN" --with "oneharness-cli==$pin" >&2 \
    || log "no llmlint-cli >= $LLMLINT_MIN resolved under oneharness-cli $pin, or the install failed (uv's report is above); leaving the installed llmlint as it is"
}

export PATH="${BIN_DIR}:${PATH}"
ensure_toolchain
# Released before the closing checks, which only read what is installed.
exec 9>&-
if command -v llmlint >/dev/null 2>&1; then
  log "ready (llmlint: $(llmlint --version 2>/dev/null || echo unknown))"
  llmlint doctor >&2 2>&1 || log "llmlint doctor reported an issue (see above)"
else
  log "llmlint not installed"
fi
exit 0
