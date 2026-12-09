#!/usr/bin/env bash
# `pre-push-skills-needed.sh COMPARISON` — print, one per line, the name of each skill under
# `skills/` whose `skilltest` inputs any ref update Git hands the pre-push hook on stdin
# changes: its own `skills/<name>/` directory, or a file every skill's cases share,
# `skills/skilltest.yaml`, `skills/skilltest.oneharness.toml` or the runner
# `scripts/skilltest-sealed.sh`. Prints nothing when no
# skill's inputs changed; exits 2 when the input or the comparison is unusable. Each skill's
# cases spend API-key turns, so the hook runs only the skills printed here, and `just gate`
# runs none.
set -euo pipefail

comparison=${1:?pre-push-skills-needed: comparison ref is required}
script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd) || {
  echo "pre-push-skills-needed: could not resolve the directory this script lives in; run it by its path inside a readable checkout, then retry" >&2
  exit 2
}
root=$(dirname -- "$script_dir")
shared=("skills/skilltest.yaml" "skills/skilltest.oneharness.toml" "scripts/skilltest-sealed.sh")
# Read once, because every skill's check below reads the same updates; command
# substitution drops the final newline, which `feed` puts back for `read` to see the
# last line.
updates=$(cat) || {
  echo "pre-push-skills-needed: could not read the ref updates on standard input; run it as the pre-push hook does, with Git's updates piped in" >&2
  exit 2
}
feed() {
  if [ -n "$updates" ]; then
    printf '%s\n' "$updates"
  fi
}

for project in "$root"/skills/*/project.json; do
  [ -e "$project" ] || continue
  name=$(basename -- "$(dirname -- "$project")")
  status=0
  feed | "$script_dir/pre-push-paths-touched.sh" pre-push-skills-needed \
    "$comparison" "skills/$name/" "${shared[@]}" || status=$?
  case $status in
    0) printf '%s\n' "$name" ;;
    1) ;;
    *) exit "$status" ;;
  esac
done
