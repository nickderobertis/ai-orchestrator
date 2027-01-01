#!/usr/bin/env bash
# The `design-approval` approval adapter `.onepipeline/config.yaml` registers under
# `human_items.approval_adapters`, and a thin exec wrapper over the plan store's own verbs:
#
#   * `scripts/design-approval.sh record` — `onetaskgraph document approval record --kind
#     design-approval --bar <digest> --label Design`, the bar being the design-doc template's digest as
#     `onepipeline template resolve design-doc --json` states it, which is what the launch
#     check (`scripts/plan-attestation-check.sh`) checks the approval under, and `Design`
#     the noun the copy's one approval comment names, kept on the document's issue on GitHub
#     Projects and on the document's project on Linear;
#   * `scripts/design-approval.sh undo` — `onetaskgraph document approval undo --kind
#     design-approval`.
#
# Standard input is the engine's `{board_copy, key, actor, on_behalf_of}` and standard output
# the store's `{board_copy, key}`, both passed through untouched: the store owns the key, its
# comparison and the record, and the engine owns what an answer means. Diagnostics go to
# standard error. The engine spawns this from its own working directory, so it enters the
# checkout it lives in before naming anything relative.
set -euo pipefail

if ! script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P) ||
    ! root=$(dirname -- "$script_dir") || ! cd -- "$root"; then
    echo "design-approval: could not enter the checkout this script lives in; run it by its path inside a readable checkout, then retry" >&2
    exit 2
fi
case "${1:-}" in
    record)
        # `</dev/null` keeps the engine's request on standard input for the store's verb.
        bar=$(scripts/onepipeline.sh template resolve design-doc --json </dev/null |
            jq -er '.digest | select(type == "string" and . != "")') || {
            echo "design-approval: the engine resolved no design-doc template digest to record the approval under, so nothing was recorded; repair the template until 'scripts/onepipeline.sh template check design-doc' passes, then approve again" >&2
            exit 2
        }
        exec scripts/plan-store.sh node_modules/.bin/onetaskgraph document approval record --kind design-approval \
            --bar "$bar" --label Design --no-interactive
        ;;
    undo)
        exec scripts/plan-store.sh node_modules/.bin/onetaskgraph document approval undo --kind design-approval \
            --no-interactive
        ;;
    *)
        echo "design-approval: expected 'record' or 'undo' and got '${1:-}'; the engine runs this as the design-approval adapter's command or undo, as .onepipeline/config.yaml registers it" >&2
        exit 2
        ;;
esac
