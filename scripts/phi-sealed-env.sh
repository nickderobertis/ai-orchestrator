# shellcheck shell=bash
# What a node sealed in the `phi` confidentiality domain, and the domain's export checks,
# need from this host beyond the role files: one of the resolvers `scripts/dispatch-env.sh`
# names, so it is established at driver start and before every dispatch, and sourced by
# `scripts/phi-export-check.sh` and `scripts/phi-export-judge.sh` themselves.
#
# It exports four families, and none of them can make an ordinary oneharness load fail —
# a `$NAME` grant and an `env_from` source are read only by a sealed run (manager
# rulings a260 and a261), and the domain's root and key are literal in
# `oneharness.identities.toml`:
#
#   * `ORCHESTRATOR_PHI_BIN_<COMMAND>`: the absolute path of each command item 3c grants a
#     sealed agent (`Bash($ORCHESTRATOR_PHI_BIN_GIT:*)` and so on), since a sealed grant
#     names an absolute executable. A command not installed, or found only through a
#     relative `PATH` entry, resolves to where `uv tool` would put it,
#     `$HOME/.local/bin/<command>`, so the grant names a path and grants nothing that
#     exists.
#   * `ORCHESTRATOR_PHI_ANTHROPIC_API_KEY` and `ORCHESTRATOR_PHI_OPENAI_API_KEY`: the
#     gitignored `.env`'s `ANTHROPIC_API_KEY` and `OPENAI_API_KEY`, the indirection only the
#     API-key twins map to the names their harness reads. Every subscription identity masks
#     both. An exported value wins, as `export_host_credentials` lets the environment win;
#     with neither, each is exported empty, which a sealed run's billing gate refuses.
#   * `ONEANONYMIZER_PLUGINS_DATA_DIR`: anonymizer-core's one plugin directory, kept when
#     already exported, else `.oneanonymizer-plugins` in this host's canonical checkout,
#     on every platform. `just bootstrap` installs the plugins there
#     (`scripts/phi-plugins.sh`); every scan only reads them. The canonical checkout is
#     the publication checkout onevcs records for this repository's identity: the helper
#     reads this checkout's `origin` with git and hands it to `onevcs resolve`, whose
#     `publication_checkout` names it, so every worktree, clone and worktree of a clone
#     reaches the same directory and none of them a copy of its own. Nothing in this tree
#     names that checkout's path. Where onevcs cannot resolve it, the helper returns 2
#     naming why; the dispatch environment then exports the variable empty rather than
#     fail an ordinary launch, and every sealed scan and PHI export re-resolves it and
#     fails closed with the reason.
#   * `ORCHESTRATOR_PHI_DEIDENTIFY_CHECK` and `ORCHESTRATOR_PHI_EXPORT_JUDGE`: this
#     checkout's two export checks, which the domain's check commands name through these
#     variables because the installed oneharness resolves a check's `command[0]` against
#     the domain root rather than the declaring file.
#   * `PHI_QUICK_SCAN`: `scripts/phi-quick-scan.sh`, a sealed worker's own fast check,
#     granted to every API-key twin as `Bash($PHI_QUICK_SCAN:*)`.
#
# `ORCHESTRATOR_PHI_ONEANONYMIZER`, when exported, is the absolute path of the
# `oneanonymizer` the domain grants and every scan runs, in place of the one `PATH` finds:
# a launch puts this checkout's `.venv/bin`, where the pinned wheel installs it, at the
# front of every dispatch's `PATH` (`scripts/dispatch-env.sh`), so nothing later on `PATH`
# can name another one.
#
# It also defines `phi_scan_diff`, the one diff scan `scripts/phi-scan.sh` (the per-turn
# command judge) and `scripts/phi-quick-scan.sh` share.
#
# Strict mode is established here rather than inherited, as the other resolvers do.
set -euo pipefail

# The commands item 3c grants, as `<variable suffix>:<command>`.
PHI_SEALED_COMMANDS=(
    GIT:git JUST:just UV:uv ONEANONYMIZER:oneanonymizer RG:rg GREP:grep FIND:find LS:ls
    CAT:cat HEAD:head TAIL:tail WC:wc DIFF:diff SED:sed JQ:jq
)

# Every name `export_phi_sealed_environment` exports, for the dispatch hook to hand on.
phi_sealed_environment_names=()

# The plugin directory's name inside the canonical checkout. Gitignored, and a dot
# directory at the checkout root that no Nx project, sweep or worktree pruning reaches.
PHI_PLUGINS_DIRECTORY=.oneanonymizer-plugins

# How long one detector plugin may take before a scan gives up on it and fails, for every
# scan here and in `scripts/phi-export-check.sh`. A node of several turns records megabytes
# of session text, which Presidio reads at about a minute per MB of processor time, so the
# CLI's default of 120 holds a clean export on a busy host. Each `deidentify` `timeout_secs`
# in `oneharness.identities.toml` is worked out from it, so the two change together.
PHI_PLUGIN_TIMEOUT_SECS=600

# The host's one oneanonymizer plugin directory, kept when already exported, else
# `$PHI_PLUGINS_DIRECTORY` in the canonical checkout onevcs resolves for this checkout's
# origin: the path helper every provisioning step and scan reads it through.
# Returns 2, naming why and the variable that overrides it, when the canonical checkout
# cannot be resolved or the exported value is not an absolute path.
export_phi_plugins_dir() {
    local here origin onevcs resolved canonical
    local override="export ONEANONYMIZER_PLUGINS_DATA_DIR naming the plugin directory to override it, then retry"
    if [ -z "${ONEANONYMIZER_PLUGINS_DATA_DIR:-}" ]; then
        # llmlint: ignore[changed_behavior_has_e2e] Reachable only when this helper's own directory stops being enterable between a caller sourcing it and calling this, which no journey can produce without racing the filesystem the test runs on.
        here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || {
            echo "phi-sealed-env: this checkout's root could not be resolved, so the canonical checkout holding the oneanonymizer plugins is unknown; $override" >&2
            return 2
        }
        origin=$(git -C "$here" remote get-url origin 2>/dev/null) || {
            echo "phi-sealed-env: $here has no readable git origin, so onevcs cannot name the canonical checkout holding the oneanonymizer plugins; run from a checkout of this repository, or $override" >&2
            return 2
        }
        onevcs=$(PATH="$PATH:$here/.venv/bin" type -P onevcs) || {
            echo "phi-sealed-env: onevcs is not installed, so the canonical checkout holding the oneanonymizer plugins cannot be resolved; run scripts/session-setup.sh to sync it into $here/.venv, or $override" >&2
            return 2
        }
        resolved=$("$onevcs" resolve "$origin" 2>&1) || {
            echo "phi-sealed-env: onevcs could not resolve $origin to the canonical checkout holding the oneanonymizer plugins ($resolved); register it with 'just repos-apply', or $override" >&2
            return 2
        }
        canonical=$(jq -er '.publication_checkout | select(type == "string" and startswith("/"))' <<<"$resolved" 2>/dev/null) || {
            echo "phi-sealed-env: onevcs named no absolute publication checkout for $origin ($resolved), so the oneanonymizer plugin directory is unknown; register its canonical checkout with 'just repos-apply', or $override" >&2
            return 2
        }
        ONEANONYMIZER_PLUGINS_DATA_DIR="$canonical/$PHI_PLUGINS_DIRECTORY"
    fi
    # Provisioning and every scan run from different directories, so only an absolute path
    # names one directory to all of them.
    case $ONEANONYMIZER_PLUGINS_DATA_DIR in
        /*) ;;
        *)
            echo "phi-sealed-env: ONEANONYMIZER_PLUGINS_DATA_DIR is '$ONEANONYMIZER_PLUGINS_DATA_DIR', not an absolute path, so provisioning and the scans would read different directories; export it as an absolute path, then retry" >&2
            return 2
            ;;
    esac
    export ONEANONYMIZER_PLUGINS_DATA_DIR
}

# Return 2, naming why, when `ORCHESTRATOR_PHI_ONEANONYMIZER` is exported as anything but
# an absolute path, which every scan, run from its own worktree, resolves alike.
phi_chosen_anonymizer() {
    case $ORCHESTRATOR_PHI_ONEANONYMIZER in
        /*) ;;
        *)
            echo "$1: ORCHESTRATOR_PHI_ONEANONYMIZER is '$ORCHESTRATOR_PHI_ONEANONYMIZER', not an absolute path, so a scan run from its worktree would not find it; export it as an absolute path, or unset it to use the oneanonymizer on PATH, then retry" >&2
            return 2
            ;;
    esac
}

export_phi_sealed_environment() {
    local caller=${1:?export_phi_sealed_environment: pass the calling script name as the first argument, so its diagnostics stay attributable}
    local here entry suffix command path index key
    phi_sealed_environment_names=()
    if ! here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd); then
        echo "$caller: this checkout's root could not be resolved; run from a readable checkout, then retry" >&2
        return 2
    fi
    case ${HOME:-} in
        /*) ;;
        *)
            echo "$caller: HOME must be an absolute path to name where an uninstalled granted command would live; set it, then retry" >&2
            return 2
            ;;
    esac
    for entry in "${PHI_SEALED_COMMANDS[@]}"; do
        suffix=${entry%%:*}
        command=${entry#*:}
        if [ "$suffix" = ONEANONYMIZER ] && [ -n "${ORCHESTRATOR_PHI_ONEANONYMIZER:-}" ]; then
            phi_chosen_anonymizer "$caller" || return 2
            path=$ORCHESTRATOR_PHI_ONEANONYMIZER
        else
            path=$(type -P -- "$command" || true)
        fi
        # A grant names an absolute executable, so a command found only through a relative
        # PATH entry is treated as not installed.
        case $path in
            /*) ;;
            *) path="$HOME/.local/bin/$command" ;;
        esac
        export "ORCHESTRATOR_PHI_BIN_$suffix=$path"
        phi_sealed_environment_names+=("ORCHESTRATOR_PHI_BIN_$suffix")
    done

    # shellcheck source=scripts/credentials-env.sh
    if ! . "$here/scripts/credentials-env.sh"; then
        echo "$caller: could not load scripts/credentials-env.sh from $here; restore it there, then retry" >&2
        return 2
    fi
    read_env_file "$caller" "$here/.env" credential || return $?
    for index in "${!env_file_names[@]}"; do
        key=${env_file_names[$index]}
        case $key in
            ANTHROPIC_API_KEY | OPENAI_API_KEY)
                if [[ ! -v ORCHESTRATOR_PHI_$key ]]; then
                    export "ORCHESTRATOR_PHI_$key=${env_file_values[$index]}"
                fi
                ;;
        esac
    done
    # Exported even when `.env` holds no key, as an empty value: the adopted engine refuses
    # a dispatch whose role files name an `env_from` source absent from its environment,
    # twins included, and an empty key is one a sealed run's billing gate refuses.
    for key in ORCHESTRATOR_PHI_ANTHROPIC_API_KEY ORCHESTRATOR_PHI_OPENAI_API_KEY; do
        [[ -v $key ]] || export "$key="
        phi_sealed_environment_names+=("$key")
    done

    if [ -n "${ONEANONYMIZER_PLUGINS_DATA_DIR:-}" ]; then
        export_phi_plugins_dir || return 2
    elif ! export_phi_plugins_dir 2>/dev/null; then
        # A host whose registry does not resolve this repository still launches ordinary
        # nodes: the variable is exported empty, so a sealed grant naming it grants
        # nothing, and every sealed scan and PHI export re-resolves it, failing closed
        # with the reason.
        export ONEANONYMIZER_PLUGINS_DATA_DIR=
    fi
    export ORCHESTRATOR_PHI_DEIDENTIFY_CHECK="$here/scripts/phi-export-check.sh"
    export ORCHESTRATOR_PHI_EXPORT_JUDGE="$here/scripts/phi-export-judge.sh"
    export PHI_QUICK_SCAN="$here/scripts/phi-quick-scan.sh"
    phi_sealed_environment_names+=(
        ONEANONYMIZER_PLUGINS_DATA_DIR ORCHESTRATOR_PHI_DEIDENTIFY_CHECK ORCHESTRATOR_PHI_EXPORT_JUDGE
        PHI_QUICK_SCAN
    )
}

# Scan the diff of the worktree `$3` against its comparison base with this checkout's
# workflow `config/phi/$2` — its tracked changes through `--git-diff`, which reads them with
# `git diff`, and every untracked file git does not ignore, named as a path beside it, since
# a file the worker wrote and has not added is in no `git diff` — printing the scan's
# findings on stdout and returning its status:
# 0 clean, 1 findings, 2 when it could not scan. The domain's shared block-and-allow list
# is handed as `ONEANONYMIZER_PRIVATETERMS_LEVELS`, one more level beside the repository's
# own declarations, and the worker's replacement map, when it has written one, as
# `--replacement-map`. It fails closed: an absent `oneanonymizer`, an absent domain list or
# a base it cannot resolve is a 2, never a pass. It writes nothing; the scan itself only
# reads the plugin directory and writes under `TMPDIR`.
phi_scan_diff() {
    local caller=$1 workflow=$2 worktree=$3 here anonymizer base map path untracked status
    here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || {
        echo "$caller: this checkout's root could not be resolved; run from a readable checkout, then retry" >&2
        return 2
    }
    export_phi_plugins_dir || return 2
    if [ -z "${ONEHARNESS_DOMAIN_FILES:-}" ] || [ ! -f "$ONEHARNESS_DOMAIN_FILES/privateterms.yaml" ]; then
        echo "$caller: the domain's privateterms.yaml is absent from \$ONEHARNESS_DOMAIN_FILES, so nothing can be scanned against its shared list; run inside the phi domain's live area, with the list stored as docs/phi-domain.md says" >&2
        return 2
    fi
    export ONEANONYMIZER_PRIVATETERMS_LEVELS="$ONEHARNESS_DOMAIN_FILES/privateterms.yaml"
    if [ -n "${ORCHESTRATOR_PHI_ONEANONYMIZER:-}" ]; then
        phi_chosen_anonymizer "$caller" || return 2
        anonymizer=$ORCHESTRATOR_PHI_ONEANONYMIZER
    fi
    [ -n "${anonymizer:-}" ] || anonymizer=$(type -P oneanonymizer) || {
        echo "$caller: oneanonymizer is not on PATH, so no diff can be scanned; install it as docs/phi-domain.md says" >&2
        return 2
    }
    # A dispatch's PATH opens with the relative `.venv/bin` (scripts/dispatch-env.sh), so
    # the CLI may be found relative to this directory; the scan runs from the worktree.
    case $anonymizer in
        /*) ;;
        *) anonymizer="$PWD/$anonymizer" ;;
    esac
    base=$(cd -- "$worktree" && "$here/scripts/comparison-base.sh") || {
        echo "$caller: no comparison base resolves in $worktree, so its diff cannot be scanned; run from the dispatch's worktree" >&2
        return 2
    }
    map=()
    if [ -n "${TMPDIR:-}" ] && [ -f "$TMPDIR/phi-replacement-map.json" ]; then
        map=(--replacement-map "$TMPDIR/phi-replacement-map.json")
    fi
    # NUL-delimited, so every name arrives as written. Only readable regular files: a sealed
    # sandbox leaves unreadable placeholders for the names it protects, which hold nothing
    # the worker wrote.
    untracked=()
    while IFS= read -r -d '' path; do
        if [ -f "$worktree/$path" ] && [ -r "$worktree/$path" ]; then
            untracked+=("$path")
        fi
    done < <(git -C "$worktree" ls-files -z --others --exclude-standard)
    wait "$!" || {
        echo "$caller: could not list the untracked files of $worktree, so its diff cannot be scanned whole; run from the dispatch's worktree" >&2
        return 2
    }
    status=0
    # The plugins' Python would otherwise cache bytecode beside its modules, writing into
    # the plugin directory every scan only reads.
    (cd -- "$worktree" && PYTHONDONTWRITEBYTECODE=1 "$anonymizer" --plugins-timeout-secs "$PHI_PLUGIN_TIMEOUT_SECS" \
        scan --workflow "$here/config/phi/$workflow" --git-diff "$base" ${map[@]+"${map[@]}"} -- ${untracked[@]+"${untracked[@]}"}) || status=$?
    case $status in
        0 | 1) return "$status" ;;
        *)
            echo "$caller: the scan failed (oneanonymizer exit $status); check its plugins under $ONEANONYMIZER_PLUGINS_DATA_DIR with \`oneanonymizer plugins check\`, install any missing one with \`just bootstrap\`, then retry" >&2
            return 2
            ;;
    esac
}
