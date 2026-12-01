#!/usr/bin/env bash
# `pre-push-paths-touched.sh NAME COMPARISON PATH...` — exit 0 when any ref update Git hands
# the pre-push hook on stdin changes one of PATH (a path ending in `/` is a directory, any
# other an exact file); 1 when none does; 2 when the input or the comparison is unusable.
# NAME prefixes every diagnostic. This is the one selection the hook's paid tiers share:
# `scripts/pre-push-smoke-needed.sh` and `scripts/pre-push-judge-bar-needed.sh` each name
# their own paths and call it.
set -euo pipefail

name=${1:?pre-push-paths-touched: the name of the calling selector is required}
comparison=${2:?"$name: comparison ref is required"}
shift 2
paths=("$@")
zero=0000000000000000000000000000000000000000
git rev-parse --verify --quiet "$comparison^{commit}" >/dev/null || {
  echo "$name: comparison '$comparison' is not a commit; fetch it or choose a valid comparison base" >&2
  exit 2
}
updates=()
while IFS= read -r update; do
  read -r -a fields <<<"$update"
  (( ${#fields[@]} == 4 )) || {
    echo "$name: Git supplied an invalid ref update; retry the push after checking repository integrity" >&2
    exit 2
  }
  local_ref=${fields[0]}
  local_sha=${fields[1]}
  remote_ref=${fields[2]}
  remote_sha=${fields[3]}
  [[ -n $local_ref && -n $remote_ref && $local_sha =~ ^[0-9a-f]{40}$ && $remote_sha =~ ^[0-9a-f]{40}$ ]] || {
    echo "$name: Git supplied an invalid ref update; retry the push after checking repository integrity" >&2
    exit 2
  }
  updates+=("$local_sha $remote_sha")
done
if (( ${#updates[@]} == 0 )); then
  updates+=("HEAD $zero")
fi

for update in "${updates[@]}"; do
  read -r local_sha remote_sha <<<"$update"
  [[ $local_sha != "$zero" ]] || continue
  git rev-parse --verify --quiet "$local_sha^{commit}" >/dev/null || {
    echo "$name: local object '$local_sha' is not a commit; push a branch commit" >&2
    exit 2
  }
  base=$remote_sha
  [[ $base != "$zero" ]] || base=$comparison
  changed=$(git diff --name-only "$base" "$local_sha" --) || {
    echo "$name: cannot compare '$base' with '$local_sha'; fetch the remote and retry" >&2
    exit 2
  }
  while IFS= read -r path; do
    for selected in "${paths[@]}"; do
      if [[ $selected == */ && $path == "$selected"* ]] || [[ $path == "$selected" ]]; then
        exit 0
      fi
    done
  done <<<"$changed"
done
exit 1
