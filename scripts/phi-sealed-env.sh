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
#     already exported, else `/var/lib/oneanonymizer`, Linux being the one platform this
#     domain serves.
#   * `ORCHESTRATOR_PHI_DEIDENTIFY_CHECK` and `ORCHESTRATOR_PHI_EXPORT_JUDGE`: this
#     checkout's two export checks, which the domain's check commands name through these
#     variables because the installed oneharness resolves a check's `command[0]` against
#     the domain root rather than the declaring file.
#   * `PHI_QUICK_SCAN`: `scripts/phi-quick-scan.sh`, a sealed worker's own fast check,
#     granted to every API-key twin as `Bash($PHI_QUICK_SCAN:*)`.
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

phi_default_plugins_dir=/var/lib/oneanonymizer

# The host's one oneanonymizer plugin directory, kept when already exported.
export_phi_plugins_dir() {
    if [ -z "${ONEANONYMIZER_PLUGINS_DATA_DIR:-}" ]; then
        ONEANONYMIZER_PLUGINS_DATA_DIR=$phi_default_plugins_dir
    fi
    export ONEANONYMIZER_PLUGINS_DATA_DIR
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
        path=$(type -P -- "$command" || true)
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

    export_phi_plugins_dir
    export ORCHESTRATOR_PHI_DEIDENTIFY_CHECK="$here/scripts/phi-export-check.sh"
    export ORCHESTRATOR_PHI_EXPORT_JUDGE="$here/scripts/phi-export-judge.sh"
    export PHI_QUICK_SCAN="$here/scripts/phi-quick-scan.sh"
    phi_sealed_environment_names+=(
        ONEANONYMIZER_PLUGINS_DATA_DIR ORCHESTRATOR_PHI_DEIDENTIFY_CHECK ORCHESTRATOR_PHI_EXPORT_JUDGE
        PHI_QUICK_SCAN
    )
}

# Scan the diff of the worktree `$3` against its comparison base with this checkout's
# workflow `config/phi/$2`, printing the scan's findings on stdout and returning its status:
# 0 clean, 1 findings, 2 when it could not scan. The domain's shared block-and-allow list
# is handed as `ONEANONYMIZER_PRIVATETERMS_LEVELS`, one more level beside the repository's
# own declarations, and the worker's replacement map, when it has written one, as
# `--replacement-map`. It fails closed: an absent `oneanonymizer`, an absent domain list or
# a base it cannot resolve is a 2, never a pass. It writes nothing; the scan itself only
# reads the plugin directory and writes under `TMPDIR`.
phi_scan_diff() {
    local caller=$1 workflow=$2 worktree=$3 here anonymizer base map status
    here=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || {
        echo "$caller: this checkout's root could not be resolved; run from a readable checkout, then retry" >&2
        return 2
    }
    export_phi_plugins_dir
    if [ -z "${ONEHARNESS_DOMAIN_FILES:-}" ] || [ ! -f "$ONEHARNESS_DOMAIN_FILES/privateterms.yaml" ]; then
        echo "$caller: the domain's privateterms.yaml is absent from \$ONEHARNESS_DOMAIN_FILES, so nothing can be scanned against its shared list; run inside the phi domain's live area, with the list stored as docs/phi-domain.md says" >&2
        return 2
    fi
    export ONEANONYMIZER_PRIVATETERMS_LEVELS="$ONEHARNESS_DOMAIN_FILES/privateterms.yaml"
    anonymizer=$(type -P oneanonymizer) || {
        echo "$caller: oneanonymizer is not on PATH, so no diff can be scanned; install it as docs/phi-domain.md says" >&2
        return 2
    }
    base=$(cd -- "$worktree" && "$here/scripts/comparison-base.sh") || {
        echo "$caller: no comparison base resolves in $worktree, so its diff cannot be scanned; run from the dispatch's worktree" >&2
        return 2
    }
    map=()
    if [ -n "${TMPDIR:-}" ] && [ -f "$TMPDIR/phi-replacement-map.json" ]; then
        map=(--replacement-map "$TMPDIR/phi-replacement-map.json")
    fi
    status=0
    (cd -- "$worktree" && "$anonymizer" scan --workflow "$here/config/phi/$workflow" \
        --git-diff "$base" ${map[@]+"${map[@]}"}) || status=$?
    case $status in
        0 | 1) return "$status" ;;
        *)
            echo "$caller: the scan failed (oneanonymizer exit $status); check its plugins under $ONEANONYMIZER_PLUGINS_DATA_DIR, then retry" >&2
            return 2
            ;;
    esac
}
