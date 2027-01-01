#!/usr/bin/env bash
# Idempotent dev-toolchain setup for a session. Wired into the Claude Code
# SessionStart hook (.claude/settings.json) and also runnable by hand
# (`just session-setup` / `just bootstrap`). `.githooks/pre-push` runs it with
# `--provision-only`, which stops after step 6 (see where it is parsed below).
#
# What it ensures:
#   0. `just` itself, the entry point to every recipe this setup and a session run. A
#      fresh cloud image may ship uv but not `just`, so when none resolves, `rust-just`
#      at or above `JUST_MIN` — the PyPI package carrying the prebuilt binary — is
#      installed through `uv tool`. Quiet when one is present; a failed install is
#      logged and the rest of setup continues, its recipe-driven steps reporting that
#      `just` is unavailable.
#   1. The exact `onejudge` SDK version adopted in `config/onejudge.version` is
#      installed from PyPI. Its dependency supplies the matching `onejudge-cli`
#      wheel, and setup verifies both the Python import and resolved binary.
#   2. The exact `oneharness` version adopted in `config/oneharness.version` is
#      installed into this worktree's project venv by the same `uv sync` and
#      verified as both a distribution and CLI.
#   3. The published tools this repository is a configuration layer over —
#      oneagentgraph, onevcs, onemessagebus, onebudgetspec, onefollowup, and
#      llmlint, the LLM-judge tier, with llmlint-test — arrive from
#      PyPI through that same `uv sync` at the versions adopted in `config/`, and are
#      verified as both a distribution and a CLI (see PUBLISHED_TOOL_SPECS below). The
#      engine (`onepipeline`), the read API (`onepipeline-api`) and the plan store
#      (`onetaskgraph`) arrive from npmjs.com through step 6's locked Bun install instead,
#      and are verified as CLIs at the pins `config/` adopts (see NPM_TOOL_SPECS below).
#   4. `codex` (the fallback PRIMARY harness) is installed via npm. Auth is a
#      one-time manual `codex login`. See docs/onejudge-integration.md.
#   5. `bun` is installed via npm and verified so oneharness's `sdk-check` gate
#      can run in dispatched worktrees.
#   6. This checkout's `node_modules`, Nx and the npm-installed tools among it, is
#      installed from `bun.lock` by `scripts/workspace-install.sh`, frozen, which installs
#      only what differs from the lock and never rewrites it.
#      Setup is the one place a worktree is provisioned (AGENTS.md, "The checks"):
#      `scripts/nx.sh` installs nothing, so without this step no Nx target can run.
#   7. The schema cache holds every bundle `config/onemessagebus.yaml` links, so the
#      monitor's judge side never waits on the network (`serve` uses a cached bundle
#      without revalidating). Never fatal: each link is reported by name with the
#      version it stored, or why it could not be warmed, and a cold link is fetched on
#      first use instead.
#   8. `scripts/host-sweep.sh --detach`, which starts `just sweep` as this hook's own
#      detached job and never waits on it; docs/host-setup.md, "The host sweep", is the
#      account of when it starts one and what it reports.
#   9. Last, `just repos-bootstrap --detach`: every registered sibling checkout's own
#      `just bootstrap`, memoized per checkout, started as a job detached from this
#      hook so the gate a dispatch publishes through gets its tools however long they
#      take to fetch. Last because it is the one step about other repositories, and a
#      report from it — a sibling whose job failed — is relayed and never changes this
#      script's exit status.
#
# Every invocation times each step into the host-wide timing record `scripts/setup-record.sh`
# writes, `${XDG_CACHE_HOME:-$HOME/.cache}/ai-orchestrator/session-setup/timing.log`;
# docs/host-setup.md, "The timing record", is how to read a slow start from it.
#
# `set -e` is omitted so optional tool failures do not prevent the remaining
# setup steps. Missing or unusable onejudge, oneharness, published-tool, or bun
# binaries, and a workspace install that failed, are different: the script finishes the
# other setup work, then exits non-zero because dispatch and the complete local gate
# require them.
# llmlint: ignore-file[robust_shell, tool_output_is_signal, boundary_inputs_validated] deliberate for a session-startup installer: `set -e` is omitted so optional tool failures don't abort later setup; progress is logged to stderr; the required onejudge, oneharness, and bun dependencies are verified explicitly and control the final exit status. CLAUDE_ENV_FILE is a path Claude Code itself provides for the session (a trusted platform input, not external/untrusted data); persist_session_env reads and appends to it exactly as the harness intends, so there is no untrusted boundary to validate.
set -uo pipefail
# When this invocation began, in microseconds, for the record's `end` line: taken first,
# so the total covers everything the hook waits on.
SETUP_STARTED_US=${EPOCHREALTIME//[!0-9]/}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly SCRIPT_DIR
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
readonly REPO_ROOT
readonly ONEJUDGE_VERSION_FILE="$REPO_ROOT/config/onejudge.version"
readonly ONEHARNESS_VERSION_FILE="$REPO_ROOT/config/oneharness.version"
# The published tools this repository is a configuration layer over, as
# `<CLI binary>|<PyPI distribution>|<config version file>`. Each publishes a
# binary wheel whose console script reports `<binary> <version>`, so one table
# drives reading, validating, and verifying every one.
readonly PUBLISHED_TOOL_SPECS=(
  "oneagentgraph|oneagentgraph-cli|oneagentgraph.version"
  "onevcs|onevcs-cli|onevcs.version"
  "onemessagebus|onemessagebus-cli|onemessagebus.version"
  "onebudgetspec|onebudgetspec-cli|onebudgetspec.version"
  "onefollowup|onefollowup-cli|onefollowup.version"
  "llmlint|llmlint-cli|llmlint.version"
  "llmlint-test|llmlint-test-cli|llmlint-test.version"
)
# The published tools installed from npmjs.com instead, through `bun.lock`, as
# `<CLI binary>|<npm package>|<config version file>`: the engine, the read API whose
# release `config/onepipeline-ui.version` names, and the plan store. Each package's launcher lands in this
# checkout's `node_modules/.bin` and reports `<binary> <version>` like a wheel's console
# script, so they are verified the same way, at that path.
readonly NPM_TOOL_SPECS=(
  "onepipeline|onepipeline-cli|onepipeline.version"
  "onepipeline-api|onepipeline-api-cli|onepipeline-ui.version"
  "onetaskgraph|@onetaskgraph/cli|onetaskgraph.version"
)
declare -A PUBLISHED_TOOL_VERSIONS=()
ADOPTED_ONEJUDGE_VERSION="$(tr -d '[:space:]' <"$ONEJUDGE_VERSION_FILE")"
readonly ADOPTED_ONEJUDGE_VERSION
ADOPTED_ONEHARNESS_VERSION="$(tr -d '[:space:]' <"$ONEHARNESS_VERSION_FILE")"
readonly ADOPTED_ONEHARNESS_VERSION
readonly BIN_DIR="$HOME/.local/bin"
readonly CARGO_BIN="$HOME/.cargo/bin"
# The floor `ensure_just` installs `rust-just` at when no `just` resolves: the release
# this justfile's recipes are exercised under on this host. A floor rather than a pin,
# so `uv tool` takes the newest release above it.
readonly JUST_MIN="1.42.4"
readonly NODE_BIN="$HOME/.local/node/bin"   # npm global prefix (codex lands here)
readonly PROJECT_VENV_BIN="$REPO_ROOT/.venv/bin"
readonly NODE_MODULES_BIN="$REPO_ROOT/node_modules/.bin"
export PATH="$PROJECT_VENV_BIN:$NODE_MODULES_BIN:$BIN_DIR:$CARGO_BIN:$NODE_BIN:$PATH"
# onevcs's `gh` usage shim, once `just github-usage-install` has written it there, goes in
# front of `$BIN_DIR`, where this host's real `gh` lives, so every `gh` an agent session runs
# is recorded (docs/host-setup.md, "GitHub usage"). The same directory
# `scripts/github-usage.sh` installs into, and `tests/test_session_setup.py` and
# `tests/e2e/github_usage` hold each to it.
readonly USAGE_SHIM_DIR="${ONEVCS_USAGE_SHIM_DIR:-$HOME/.local/share/onevcs/shim}"
if [ -d "$USAGE_SHIM_DIR" ]; then
  export PATH="$USAGE_SHIM_DIR:$PATH"
fi

log() { printf 'session-setup: %s\n' "$*" >&2; }

if [[ ! $ADOPTED_ONEJUDGE_VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  log "invalid adopted onejudge version in $ONEJUDGE_VERSION_FILE: '$ADOPTED_ONEJUDGE_VERSION'"
  if [[ ${BASH_SOURCE[0]} != "$0" ]]; then
    return 1
  fi
  exit 1
fi
if [[ ! $ADOPTED_ONEHARNESS_VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  log "invalid adopted oneharness version in $ONEHARNESS_VERSION_FILE: '$ADOPTED_ONEHARNESS_VERSION'"
  if [[ ${BASH_SOURCE[0]} != "$0" ]]; then
    return 1
  fi
  exit 1
fi
for published_tool_spec in "${PUBLISHED_TOOL_SPECS[@]}" "${NPM_TOOL_SPECS[@]}"; do
  IFS='|' read -r published_tool_binary _ published_tool_version_file <<<"$published_tool_spec"
  published_tool_version_path="$REPO_ROOT/config/$published_tool_version_file"
  # An unreadable file answers empty, which the pattern below rejects by name
  # rather than as raw redirect noise.
  published_tool_version="$(tr -d '[:space:]' <"$published_tool_version_path" 2>/dev/null)"
  if [[ ! $published_tool_version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    log "invalid adopted $published_tool_binary version in $published_tool_version_path: '$published_tool_version'"
    if [[ ${BASH_SOURCE[0]} != "$0" ]]; then
      return 1
    fi
    exit 1
  fi
  PUBLISHED_TOOL_VERSIONS["$published_tool_binary"]="$published_tool_version"
done

# CI never needs this provisioning; keep it a no-op there.
if [ -n "${CI:-}" ]; then
  log "CI detected; skipping toolchain provisioning"
  exit 0
fi

holds_retired_wheel() {
  # A venv synced before a tool moved to npm still holds that tool's PyPI command, which
  # `.venv/bin` leading PATH would answer a bare call with; only a sync removes it.
  local spec binary
  for spec in "${NPM_TOOL_SPECS[@]}"; do
    IFS='|' read -r binary _ _ <<<"$spec"
    [ ! -e "$PROJECT_VENV_BIN/$binary" ] || return 0
  done
  return 1
}

install_project_dependencies() {
  if verify_onejudge >/dev/null 2>&1 && verify_oneharness >/dev/null 2>&1 \
    && verify_published_tools >/dev/null 2>&1 && ! holds_retired_wheel; then
    return 0
  fi
  if ! command -v uv >/dev/null 2>&1; then
    log "cannot install required project dependencies: uv is not installed"
    return 1
  fi
  log "syncing pinned project dependencies into $REPO_ROOT/.venv"
  if uv sync --project "$REPO_ROOT" >&2; then
    hash -r
    if verify_onejudge && verify_oneharness && verify_published_tools; then
      return 0
    fi
  else
    log "project dependency sync failed"
  fi
  log "required pinned onejudge, oneharness, and published-tool dependencies are unavailable after uv sync"
  return 1
}

verify_onejudge() {
  local binary actual expected sdk_actual python_bin
  expected="onejudge $ADOPTED_ONEJUDGE_VERSION"
  if ! binary="$(command -v onejudge 2>/dev/null)"; then
    log "onejudge verification failed: expected '$expected', but no binary is on PATH"
    return 1
  fi
  if ! actual="$("$binary" --version 2>&1)"; then
    log "onejudge verification failed: $binary could not report its version"
    return 1
  fi
  if [[ $actual != "$expected" ]]; then
    log "onejudge verification failed: expected '$expected', got '$actual' from $binary"
    return 1
  fi
  python_bin="$PROJECT_VENV_BIN/python"
  if [ ! -x "$python_bin" ]; then
    log "onejudge SDK verification failed: $python_bin is unavailable"
    return 1
  fi
  if ! sdk_actual="$("$python_bin" -c 'import onejudge_sdk; print(onejudge_sdk.__version__)' 2>&1)"; then
    log "onejudge SDK verification failed: onejudge_sdk could not be imported by $python_bin"
    return 1
  fi
  if [[ $sdk_actual != "$ADOPTED_ONEJUDGE_VERSION" ]]; then
    log "onejudge SDK verification failed: expected '$ADOPTED_ONEJUDGE_VERSION', got '$sdk_actual'"
    return 1
  fi
  return 0
}

expose_codex() {
  local codex_binary="$1"
  [ "$codex_binary" != "$BIN_DIR/codex" ] || return 0
  if ! mkdir -p "$BIN_DIR" || ! ln -sfn "$codex_binary" "$BIN_DIR/codex"; then
    log "could not expose $codex_binary at $BIN_DIR/codex (continuing)"
  fi
  hash -r
}

ensure_just() {
  command -v just >/dev/null 2>&1 && return 0
  if ! command -v uv >/dev/null 2>&1; then
    log "cannot install just: uv is not installed (install uv: https://docs.astral.sh/uv/)"
    return 0
  fi
  log "installing rust-just >= $JUST_MIN via uv tool"
  if ! uv tool install --upgrade "rust-just>=$JUST_MIN" >&2; then
    log "rust-just install failed (continuing)"
    return 0
  fi
  hash -r
  # `uv tool` links into its own bin directory, which a caller may have moved with
  # UV_TOOL_BIN_DIR; put it on PATH so the steps below and the persisted session
  # environment both resolve what was installed, still behind this checkout's own
  # two install directories so a tool it pins, llmlint among them, is never shadowed by a host-wide copy there.
  if ! command -v just >/dev/null 2>&1; then
    PATH="$PROJECT_VENV_BIN:$NODE_MODULES_BIN:$(uv tool dir --bin):$PATH"
    hash -r
  fi
}

ensure_codex() {
  # codex is the worker fallback plus the judge and llmlint primary. It runs as
  # its own process, so its tools execute directly (nested claude-code can defer
  # them; see docs/onejudge-integration.md "Harnesses and the live path").
  # Authentication is a one-time manual step (`codex login`).
  local codex_binary
  if codex_binary="$(command -v codex 2>/dev/null)"; then
    # npm under asdf installs codex inside the selected Node version, while
    # nested workers reliably inherit ~/.local/bin. Refresh a stable entry there
    # on every session so llmlint's oneharness subprocess can resolve the already
    # authenticated subscription CLI without an OPENAI_API_KEY.
    expose_codex "$codex_binary"
    return 0
  fi
  if command -v npm >/dev/null 2>&1; then
    log "installing @openai/codex via npm"
    npm install -g @openai/codex >&2 2>&1 || log "codex install failed (continuing)"
    hash -r
    if codex_binary="$(command -v codex 2>/dev/null)"; then
      expose_codex "$codex_binary"
    fi
  else
    log "npm not found; cannot install codex (live path can still use claude-code)"
  fi
}

verify_oneharness() {
  local binary actual distribution_actual expected python_bin
  expected="oneharness $ADOPTED_ONEHARNESS_VERSION"
  binary="$PROJECT_VENV_BIN/oneharness"
  python_bin="$PROJECT_VENV_BIN/python"
  if [ ! -x "$binary" ]; then
    log "oneharness verification failed: expected '$expected' at $binary"
    return 1
  fi
  if ! actual="$("$binary" --version 2>&1)"; then
    log "oneharness verification failed: $binary could not report its version"
    return 1
  fi
  if [[ $actual != "$expected" ]]; then
    log "oneharness verification failed: expected '$expected', got '$actual' from $binary"
    return 1
  fi
  if ! distribution_actual="$("$python_bin" -c 'import importlib.metadata as metadata; print(metadata.version("oneharness-cli"))' 2>&1)"; then
    log "oneharness distribution verification failed: oneharness-cli metadata is unavailable from $python_bin"
    return 1
  fi
  if [[ $distribution_actual != "$ADOPTED_ONEHARNESS_VERSION" ]]; then
    log "oneharness distribution verification failed: expected '$ADOPTED_ONEHARNESS_VERSION', got '$distribution_actual'"
    return 1
  fi
  return 0
}

verify_published_tool() {
  # One published tool, checked the same two ways `oneharness` is: the
  # worktree-local CLI reports the adopted release, and the distribution the
  # wheel installed carries that same version.
  local binary="$1" distribution="$2" expected_version="$3" python_bin="$4"
  local path actual
  path="$PROJECT_VENV_BIN/$binary"
  if [ ! -x "$path" ]; then
    log "$binary verification failed: expected '$binary $expected_version' at $path"
    return 1
  fi
  if ! actual="$("$path" --version 2>&1)"; then
    log "$binary verification failed: $path could not report its version"
    return 1
  fi
  if [[ $actual != "$binary $expected_version" ]]; then
    log "$binary verification failed: expected '$binary $expected_version', got '$actual' from $path"
    return 1
  fi
  if ! actual="$("$python_bin" -c \
    "import importlib.metadata as metadata; print(metadata.version('$distribution'))" 2>&1)"; then
    log "$binary distribution verification failed: $distribution metadata is unavailable from $python_bin"
    return 1
  fi
  if [[ $actual != "$expected_version" ]]; then
    log "$binary distribution verification failed: expected '$expected_version', got '$actual'"
    return 1
  fi
  return 0
}

verify_published_tools() {
  # Every tool is reported on, not just the first failure: an operator fixing a
  # stale environment should see the whole list in one pass.
  local spec binary distribution python_bin status=0
  python_bin="$PROJECT_VENV_BIN/python"
  for spec in "${PUBLISHED_TOOL_SPECS[@]}"; do
    IFS='|' read -r binary distribution _ <<<"$spec"
    verify_published_tool \
      "$binary" "$distribution" "${PUBLISHED_TOOL_VERSIONS[$binary]}" "$python_bin" || status=1
  done
  return "$status"
}

verify_npm_tool() {
  # One npm-installed tool: the launcher `bun.lock` put in this checkout's
  # `node_modules/.bin` reports the adopted release. Its version answer is the platform
  # binary's own, so it is the release a caller of that path runs.
  local binary="$1" expected_version="$2"
  local path actual
  path="$NODE_MODULES_BIN/$binary"
  if [ ! -x "$path" ]; then
    log "$binary verification failed: expected '$binary $expected_version' at $path, installed from bun.lock"
    return 1
  fi
  if ! actual="$("$path" --version 2>&1)"; then
    log "$binary verification failed: $path could not report its version"
    return 1
  fi
  if [[ $actual != "$binary $expected_version" ]]; then
    log "$binary verification failed: expected '$binary $expected_version', got '$actual' from $path"
    return 1
  fi
  return 0
}

verify_npm_tools() {
  local spec binary status=0
  for spec in "${NPM_TOOL_SPECS[@]}"; do
    IFS='|' read -r binary _ _ <<<"$spec"
    verify_npm_tool "$binary" "${PUBLISHED_TOOL_VERSIONS[$binary]}" || status=1
  done
  return "$status"
}

report_npm_tools() {
  # The npm half of the published tools, verified once the locked install has run.
  local spec binary
  if verify_npm_tools; then
    for spec in "${NPM_TOOL_SPECS[@]}"; do
      IFS='|' read -r binary _ _ <<<"$spec"
      log "ready ($binary: ${PUBLISHED_TOOL_VERSIONS[$binary]} at $NODE_MODULES_BIN/$binary)"
    done
    return 0
  fi
  log "the adopted onepipeline and onepipeline-ui releases are installed from bun.lock — 'just bootstrap' reinstalls them, and every recipe that runs the engine will fail until setup succeeds"
  return 1
}

warm_schema_cache() {
  local errors report link outcome version reason
  errors="$(mktemp)"
  report="$("$PROJECT_VENV_BIN/onemessagebus" schemas fetch --config "$REPO_ROOT/config/onemessagebus.yaml" --format text 2>"$errors")"
  [ -n "$report" ] || log "schema cache: no link warmed: $(tr '\n' ' ' <"$errors")"
  rm -f "$errors"
  while read -r link outcome version reason; do
    [ -n "$link" ] || continue
    case "$outcome" in
      fetched | confirmed | reused | read) log "schema cache: $link warmed, bundle version $version ($outcome)" ;;
      *) log "schema cache: $link could not be warmed ${reason:-}" ;;
    esac
  done <<<"$report"
}

create_plan_root() {
  # Every gitignored `local-md` root `onetaskgraph.yaml` configures. The source refuses a
  # root it cannot canonicalize, and it refuses it for the *whole* read: one absent
  # directory fails a project read across every source, and every budget in
  # `orchestrator/budgets.yaml` that reads the plan store errors with it. A fresh checkout
  # carries none, so each is created here rather than on first write — in a publication
  # worktree too, whose pre-push gate measures those budgets. The roots are read from the
  # document's own `sources:` block, with no interpreter, so this step needs nothing the
  # provisioning before it may have failed to install; the pre-push and bootstrap journeys
  # read the same document with a YAML parser and name any root this reading missed. A
  # relative root resolves as the store resolves it, against the document's directory.
  # `.plans` is what `just plan` authors into.
  local document="$REPO_ROOT/onetaskgraph.yaml" root
  if [ -f "$document" ]; then
    while IFS= read -r root; do
      [ -n "$root" ] || continue
      case "$root" in
        /*) ;;
        *) root="$REPO_ROOT/$root" ;;
      esac
      mkdir -p "$root" || {
        log "plan roots: $root, a local-md root onetaskgraph.yaml configures, could not be created"
        return 1
      }
    done < <(awk '
      function flush() { if (plugin == "local-md" && root != "") print root; plugin = ""; root = "" }
      function value(line) {
        sub(/^[^:]*:[ \t]*/, "", line); sub(/[ \t]+#.*$/, "", line); gsub(/^["\047]|["\047]$/, "", line)
        return line
      }
      /^[^ #]/ { flush(); in_sources = ($0 ~ /^sources:[ \t]*$/); next }
      !in_sources { next }
      /^  [^ #][^:]*:[ \t]*$/ { flush(); next }
      /^[ \t]+plugin:/ { plugin = value($0); next }
      /^[ \t]+root:/ { root = value($0); next }
      END { flush() }
    ' "$document")
  fi
  mkdir -p "$REPO_ROOT/.plans/tasks" "$REPO_ROOT/.plans/projects"
}

install_bun() {
  if verify_bun >/dev/null 2>&1; then
    return 0
  fi
  if ! command -v npm >/dev/null 2>&1; then
    log "cannot install required bun: npm is not installed"
    return 1
  fi
  log "installing bun via npm"
  if ! npm install -g bun >&2; then
    log "bun npm install failed"
    return 1
  fi
  hash -r
  if verify_bun; then
    log "bun ready ($(bun --version))"
    return 0
  fi
  log "required bun is unavailable after npm install"
  return 1
}

install_workspace_dependencies() {
  # Step 6 above: plain rather than forced, so a tree already matching `bun.lock` costs
  # one reconciling Bun call and installs nothing. Its own lines name what failed.
  if ! "$SCRIPT_DIR/workspace-install.sh"; then
    log "the locked workspace install failed — no Nx target can run until setup succeeds"
    return 1
  fi
}

verify_bun() {
  local binary actual
  if ! binary="$(command -v bun 2>/dev/null)"; then
    log "bun verification failed: no binary is on PATH"
    return 1
  fi
  if ! actual="$("$binary" --version 2>&1)" || [ -z "$actual" ]; then
    log "bun verification failed: $binary could not report its version"
    return 1
  fi
  return 0
}

ensure_codex_gate() {
  # allowlister gates codex's tool calls via its PreToolUse hook, so codex can run
  # in `--oneharness-mode bypass` (needed where its OS sandbox can't initialize —
  # e.g. a host that disallows unprivileged user namespaces) without losing a
  # guardrail. Wire the repo-write profile when both codex and allowlister exist.
  command -v codex >/dev/null 2>&1 || return 0
  if command -v allowlister >/dev/null 2>&1; then
    allowlister init --harness codex --profile repo-write -y --no-history >&2 2>&1 \
      || log "allowlister codex-hook wiring failed (continuing)"
  else
    log "allowlister not found — codex bypass mode would be ungated (install: https://github.com/nickderobertis/allowlister)"
  fi
}

append_session_env() {
  # `2>/dev/null` precedes the append deliberately: bash performs redirections left
  # to right, so a failing `>>` on a later one still writes its raw "No such file or
  # directory" to the stderr in effect at that point. Suppressing first is what turns
  # a failed append into this function's own diagnostic instead of shell noise.
  if ! printf '%s\n' "$1" 2>/dev/null >>"$CLAUDE_ENV_FILE"; then
    log "cannot persist the session environment: $CLAUDE_ENV_FILE is not writable"
    return 1
  fi
}

persist_session_env() {
  [ -n "${CLAUDE_ENV_FILE:-}" ] || return 0
  local env_dir env_export has_path=0
  env_dir="$(dirname "$CLAUDE_ENV_FILE")"
  # On the FIRST session inside a freshly created config directory — a new machine,
  # or a newly authenticated subscription — the parent of the file Claude Code names
  # does not exist yet. Create it rather than skipping: it is the directory of the
  # harness's own path, and skipping would cost that session its toolchain PATH for
  # good. Best effort either way, and never the script's exit status.
  if ! mkdir -p "$env_dir"; then
    log "cannot persist the session environment: $env_dir could not be created"
    return 0
  fi
  # Being the first writer is the normal case, and reading an absent or unreadable
  # file would leak the same raw redirect error the appends used to.
  if [ -f "$CLAUDE_ENV_FILE" ] && [ -r "$CLAUDE_ENV_FILE" ]; then
    while IFS= read -r env_export; do
      case "$env_export" in
        "export PATH="*"$NODE_BIN"*) has_path=1 ;;
      esac
    done <"$CLAUDE_ENV_FILE"
  fi
  if [ "$has_path" -eq 0 ]; then
    printf -v env_export 'export PATH=%q' "$PATH"
    append_session_env "$env_export" || return 0
  fi
}

if [[ ${BASH_SOURCE[0]} != "$0" ]]; then
  return 0
fi

# llmlint: ignore[changed_behavior_has_e2e] No lease is taken before setup because a
# run root an open session names is never reclaimed: that is `onevcs session open`'s
# own behaviour since onevcs 0.14.1 (nickderobertis/onevcs#82, widened in 0.15.6),
# proven in onevcs's repository, and `tests/family_scans/test_upstream_workaround_rule.py` keeps
# the retired lease from returning. A journey here would re-test a published CLI.
# `--provision-only` is the checkout's own toolchain and nothing else: steps 0, 1-3, 5
# and 6, verified — the npm-installed engine, read API and plan store after step 6 — and the plan store's `local-md` roots its gate's budgets read, with no
# host sweep, sibling bootstrap, codex, llmlint or
# session environment. It is what `.githooks/pre-push` runs in a publication worktree,
# which no session start ever provisioned; the follow-up "onevcs provisions a session or
# publication worktree when it opens one" tracks moving that call into onevcs.
provision_only=0
case "${1:-}" in
  "") ;;
  --provision-only) provision_only=1 ;;
  *)
    log "unknown argument '$1'; the one this script takes is --provision-only"
    exit 2
    ;;
esac
# The timing record (see the header): opened once the arguments are known, its `begin` line
# written before any step runs, so an invocation the hook's timeout kills still shows it
# started.
# shellcheck source=scripts/setup-record.sh
. "$SCRIPT_DIR/setup-record.sh"
# Which entry point ran this, and the hook's session and source, from the JSON Claude
# Code's SessionStart hook writes on stdin. Read only outside `--provision-only`, whose
# caller's stdin is the pre-push hook's own, and only off a non-terminal, through one read
# bounded at a second, so a caller that leaves stdin open never stalls setup. Parsed with
# bash's own patterns, since no JSON tool is certain to be installed yet; each value is
# taken only in the shape it is recorded in.
entry=manual hook_session="-" hook_source="-" hook_input=""
if [ "$provision_only" -eq 1 ]; then
  entry=provision-only
elif [ ! -t 0 ]; then
  IFS= read -r -d '' -t 1 hook_input || true
  hook_pattern='"hook_event_name"[[:space:]]*:[[:space:]]*"SessionStart"'
  [[ ! $hook_input =~ $hook_pattern ]] || entry="session-start"
  hook_pattern='"session_id"[[:space:]]*:[[:space:]]*"([A-Za-z0-9._:-]{1,128})"'
  [[ ! $hook_input =~ $hook_pattern ]] || hook_session=${BASH_REMATCH[1]}
  hook_pattern='"source"[[:space:]]*:[[:space:]]*"([a-z_]{1,32})"'
  [[ ! $hook_input =~ $hook_pattern ]] || hook_source=${BASH_REMATCH[1]}
fi
setup_record_open session-setup "$entry" "$hook_session" "$REPO_ROOT"
load="-"
# llmlint: ignore[changed_behavior_has_e2e] `/proc/loadavg` is readable on every Linux host this runs on, and no journey can take it away short of a mount namespace; the fallback only keeps the `begin` line whole.
if read -r load_1 load_5 load_15 _ </proc/loadavg 2>/dev/null; then
  load="$load_1,$load_5,$load_15"
fi
setup_record_live
setup_record_line "begin source=$hook_source load=$load live=$REPLY"
# The detached jobs this starts name this invocation as their `parent`.
export "$SETUP_RECORD_PARENT_VARIABLE=$$"

# One top-level step, `$1` its name and the rest the command, timed into the record; its
# exit status is the command's.
timed_step() {
  local name=$1 started status=0
  shift
  setup_record_now_us
  started=$REPLY
  "$@" || status=$?
  setup_record_now_us
  setup_record_step "$name" "$started" "$REPLY" "$status"
  return "$status"
}

# A step a branch of this script did not run, recorded as `skipped`.
skipped_step() {
  setup_record_now_us
  setup_record_step "$1" "$REPLY" "$REPLY" skipped
}

# One of the two detached starts, `$1` its step and the rest its command: what it prints
# reaches this hook's stderr as it always has, and each line of it is also recorded,
# redacted, as an `event=found` line, so the record holds what the start found running.
# shellcheck disable=SC2329 # invoked through `timed_step`, which runs its arguments
detached_start() {
  local step=$1 found status=0
  shift
  found=$("$@" 2>&1) || status=$?
  [ -z "$found" ] || printf '%s\n' "$found" >&2
  setup_record_found "$step" "$found"
  return "$status"
}

# The `end` line, the one `slow start` line an invocation at or over the threshold prints,
# and the exit with status `$1`. The threshold is 10 s unless
# `ORCHESTRATOR_SETUP_SLOW_SECONDS` names another, which a journey lowers rather than
# waiting ten seconds.
finish() {
  local status=$1 total slow=${ORCHESTRATOR_SETUP_SLOW_SECONDS:-10} slow_us whole fraction
  setup_record_now_us
  total=$((REPLY - SETUP_STARTED_US))
  setup_record_seconds "$total"
  total_seconds=$REPLY
  setup_record_seconds "$((SETUP_RECORD_SLOWEST_US < 0 ? 0 : SETUP_RECORD_SLOWEST_US))"
  slowest_seconds=$REPLY
  setup_record_line "end seconds=$total_seconds slowest=$SETUP_RECORD_SLOWEST slowest_seconds=$slowest_seconds exit=$status"
  [[ $slow =~ ^([0-9]+)(\.([0-9]{1,6}))?$ ]] || slow=10
  whole=${slow%%.*}
  fraction=""
  [[ $slow != *.* ]] || fraction=${slow#*.}
  fraction="${fraction}000000"
  slow_us=$((10#$whole * 1000000 + 10#${fraction:0:6}))
  if ((total >= slow_us)); then
    log "slow start: ${total_seconds}s, most of it in $SETUP_RECORD_SLOWEST (${slowest_seconds}s); per-step timings in ${SETUP_RECORD_PATH:-no record, which could not be written}"
  fi
  exit "$status"
}

toolchain_failed=0
timed_step ensure_just ensure_just
timed_step install_project_dependencies install_project_dependencies || toolchain_failed=1
timed_step create_plan_root create_plan_root || toolchain_failed=1
if [ "$provision_only" -eq 1 ]; then
  if timed_step install_bun install_bun; then
    timed_step install_workspace_dependencies install_workspace_dependencies || toolchain_failed=1
  else
    toolchain_failed=1
    skipped_step install_workspace_dependencies
  fi
  timed_step report_npm_tools report_npm_tools || toolchain_failed=1
  finish "$toolchain_failed"
fi
# The host sweep, detached (step 8 above): never waited on, and a report from it — the
# last sweep having failed — never touches `toolchain_failed`.
if [ -f "$REPO_ROOT/justfile" ] && command -v just >/dev/null 2>&1; then
  timed_step host_sweep detached_start host_sweep bash "$SCRIPT_DIR/host-sweep.sh" --detach \
    || log "the host sweep reported a failure or could not start (its line above names it); continuing session setup"
else
  log "host sweep unavailable; continuing session setup"
  skipped_step host_sweep
fi
if timed_step install_bun install_bun; then
  timed_step install_workspace_dependencies install_workspace_dependencies || toolchain_failed=1
else
  toolchain_failed=1
  skipped_step install_workspace_dependencies
fi
timed_step ensure_codex ensure_codex
timed_step ensure_codex_gate ensure_codex_gate
timed_step persist_session_env persist_session_env


if timed_step verify_onejudge verify_onejudge; then
  onejudge_binary="$(command -v onejudge)"
  log "ready (onejudge: $("$onejudge_binary" --version) at $onejudge_binary)"
else
  log "onejudge $ADOPTED_ONEJUDGE_VERSION is required — 'just check' will fail until setup succeeds"
  toolchain_failed=1
fi
if ! timed_step verify_oneharness verify_oneharness; then
  log "oneharness $ADOPTED_ONEHARNESS_VERSION is required — 'just check' will fail until setup succeeds"
  toolchain_failed=1
fi
if timed_step verify_published_tools verify_published_tools; then
  for published_tool_spec in "${PUBLISHED_TOOL_SPECS[@]}"; do
    IFS='|' read -r published_tool_binary _ _ <<<"$published_tool_spec"
    log "ready ($published_tool_binary: ${PUBLISHED_TOOL_VERSIONS[$published_tool_binary]} at $PROJECT_VENV_BIN/$published_tool_binary)"
  done
  timed_step warm_schema_cache warm_schema_cache
else
  log "the adopted oneagentgraph, onevcs, onemessagebus, onetaskgraph, onebudgetspec, onefollowup, llmlint, and llmlint-test releases are required — 'just check' will fail until setup succeeds"
  toolchain_failed=1
  skipped_step warm_schema_cache
fi
timed_step report_npm_tools report_npm_tools || toolchain_failed=1
if ! timed_step verify_bun verify_bun; then
  log "bun is required — the oneharness sdk-check gate will fail until setup succeeds"
  toolchain_failed=1
fi
# The sibling gates, detached (step 9 above). A non-zero exit is a report to relay,
# never a reason for this session to be without a toolchain: it never touches
# `toolchain_failed`.
if [ -f "$REPO_ROOT/justfile" ] && command -v just >/dev/null 2>&1; then
  timed_step repos_bootstrap detached_start repos_bootstrap \
    just --justfile "$REPO_ROOT/justfile" --working-directory "$REPO_ROOT" repos-bootstrap --detach \
    || log "a registered sibling checkout's bootstrap failed or was refused (its line above names it); continuing session setup"
else
  log "sibling checkout bootstrap unavailable; continuing session setup"
  skipped_step repos_bootstrap
fi
finish "$toolchain_failed"
