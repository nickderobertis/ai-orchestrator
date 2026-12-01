#!/usr/bin/env bash
# Exit 0 when any ref update changes the paid-smoke launch path; 1 otherwise.
set -euo pipefail

launch_paths=(
  "scripts/"
  "config/oneharness.version"
  "config/onejudge.base.yaml"
  # The two shared parents every role config extends. They are where an identity, a
  # model or a credential mask now changes, so a change to either moves the launch path
  # for every role below even when no role file is touched at all.
  "oneharness.identities.toml"
  "oneharness.dispatch.toml"
  "oneharness.toml"
  "oneharness.judge.toml"
  "oneharness.orchestrator.toml"
)
if [[ ${1:-} == --print-paths ]]; then
  # llmlint: ignore[tool_output_is_signal] the declared launch-path list is this query mode's product: tests/tree_scans/test_smoke_selector.py reads it line by line as the authoritative contract instead of duplicating the array, so one line would have to re-encode it. The selector mode below stays silent and speaks only through its exit status.
  printf '%s\n' "${launch_paths[@]}"
  exit 0
fi

script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd) || {
  echo "pre-push-smoke-needed: could not resolve the directory this script lives in; run it by its path inside a readable checkout, then retry" >&2
  exit 2
}
exec "$script_dir/pre-push-paths-touched.sh" pre-push-smoke-needed "${1:?comparison ref is required}" "${launch_paths[@]}"
