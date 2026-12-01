#!/usr/bin/env bash
# Exit 0 when any ref update changes what a dispatch's judge reads or the paid journeys that
# prove it; 1 otherwise. The pre-push hook then runs `just judge-bar`: the real judge over the
# merge-path-verified and judge-verified cases, and the real plan checklist over its fixtures,
# a few paid judge turns that only a change to these files can move.
set -euo pipefail

judge_paths=(
  # The judge's bar: its shared completion clause, the task it reads, and the notes beside it.
  "config/onejudge.base.yaml"
  "templates/plan-task.md.j2"
  "templates/dispatch-appendix.md"
  # The graph member the journey judges through, and the engine that composes its task.
  "graphs/node-scope.yaml"
  "config/onepipeline.version"
  # The judge's harness routing: its own role config and the parents it extends.
  "oneharness.judge.toml"
  "oneharness.dispatch.toml"
  "oneharness.identities.toml"
  # The plan checklist and the routing its judge runs under.
  "config/plan-checklist.llmlint.yml"
  "oneharness.llmlint.toml"
  # The paid journeys themselves, their fixtures and their project configuration.
  "tests/judge_bar/"
)
if [[ ${1:-} == --print-paths ]]; then
  # llmlint: ignore[tool_output_is_signal] the declared path list is this query mode's product: tests/tree_scans/test_smoke_selector.py reads it line by line as the authoritative contract instead of duplicating the array. The selector mode below stays silent and speaks only through its exit status.
  printf '%s\n' "${judge_paths[@]}"
  exit 0
fi
script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd) || {
  echo "pre-push-judge-bar-needed: could not resolve the directory this script lives in; run it by its path inside a readable checkout, then retry" >&2
  exit 2
}
exec "$script_dir/pre-push-paths-touched.sh" pre-push-judge-bar-needed "${1:?comparison ref is required}" "${judge_paths[@]}"
