#!/usr/bin/env bash
# `skilltest-sealed.sh NAME` — run `skills/NAME/cases/` with skilltest as a sealed agent: inside
# a throwaway `skilltest` confidentiality domain declared by `skills/skilltest.oneharness.toml`,
# whose only skill is `skills/NAME`, on the API-key twins of the worker's two harnesses, each
# with the worker's model. Every case therefore meets its skill exactly as a sealed worker does,
# through a fresh config directory and nothing else. Exits 0 when every case passed on both
# harnesses, 1 when one failed, and 2 when the run could not start; skilltest's own report says
# which case and eval failed. Each case spends API-key turns: `skills/NAME/project.json`'s
# `skilltest` target is the only caller, and only the pre-push hook selects it.
# llmlint: ignore-file[changed_behavior_has_e2e] Every line here runs only around real sealed API-key turns, so its proof is each skill's own `skilltest` run: a case meets its skill only through the rendered domain, which the run with the skill left out of the domain shows by failing, and the seeded shared list is what the shared-list cases read. Driving it from the suite would spend those turns on every run.
set -euo pipefail

name=${1:-}
[[ $name =~ ^[a-z0-9][a-z0-9-]*$ ]] || {
  echo "skilltest-sealed: expected the name of one skill under skills/ (lowercase letters, digits and dashes); pass it as the only argument" >&2
  exit 2
}
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd) || {
  echo "skilltest-sealed: could not resolve this checkout's root; run the script by its path inside a readable checkout" >&2
  exit 2
}
skill="$root/skills/$name"
# The path is written into a sed replacement and a TOML string below, neither escaped.
[[ $skill =~ ^/[A-Za-z0-9/._-]+$ ]] || {
  echo "skilltest-sealed: this checkout's path holds a character other than letters, digits, '/', '.', '_' or '-', which the rendered test domain cannot carry; run from a checkout at a plain path" >&2
  exit 2
}
for required in "$skill/SKILL.md" "$skill/privateterms.yaml" "$skill/cases"; do
  [ -e "$required" ] || {
    echo "skilltest-sealed: $required is missing; a skill under test needs its SKILL.md, its cases/ and the privateterms.yaml its cases seed the domain with" >&2
    exit 2
  }
done

# The `.env` names reach the sealed runs as the domain's API keys; an exported one wins.
# shellcheck source=scripts/credentials-env.sh
. "$root/scripts/credentials-env.sh" || {
  echo "skilltest-sealed: could not load $root/scripts/credentials-env.sh; restore it from git, then retry" >&2
  exit 2
}
export_host_credentials skilltest-sealed || {
  echo "skilltest-sealed: could not read the credential file (its error is above); fix $root/.env, then retry" >&2
  exit 2
}
for key in ANTHROPIC_API_KEY OPENAI_API_KEY; do
  [ -n "${!key:-}" ] || {
    echo "skilltest-sealed: $key is not set; export it or add it to $root/.env, since every sealed case bills an API key" >&2
    exit 2
  }
done

oneharness="$root/.venv/bin/oneharness"
skilltest=$("$root/.venv/bin/python" -c \
  'import pathlib, skilltest_sdk; print(pathlib.Path(skilltest_sdk.__file__).parent / "_bin" / "skilltest")' \
  2>&1) || {
  echo "skilltest-sealed: could not find the skilltest CLI skilltest-sdk bundles ($skilltest); run 'just session-setup', then retry" >&2
  exit 2
}
GIT=$(command -v git) || {
  echo "skilltest-sealed: git is not on PATH; install it, since the cases grant it to the sealed agent" >&2
  exit 2
}
# A sealed Codex turn reads a file, its own installed skill among them, only through a granted
# shell executable: its guard refuses a bare `cat` of the skill's SKILL.md.
# Its guard also refuses a command holding `$`, so `printenv` is how it learns a variable's path.
CAT=$(command -v cat) || {
  echo "skilltest-sealed: cat is not on PATH; install coreutils, since the cases grant it to the sealed Codex agent" >&2
  exit 2
}
PRINTENV=$(command -v printenv) || {
  echo "skilltest-sealed: printenv is not on PATH; install coreutils, since the cases grant it to the sealed Codex agent" >&2
  exit 2
}
export GIT CAT PRINTENV

# A short root under /tmp: the sandbox's socket path under the root must fit `sun_path`, which
# oneharness holds to a root of at most 47 bytes on Linux.
scratch=$(mktemp -d /tmp/skt.XXXXXX) || {
  echo "skilltest-sealed: could not create a scratch directory under /tmp; free space there, then retry" >&2
  exit 2
}
trap 'rm -rf -- "$scratch" || echo "skilltest-sealed: could not remove $scratch; remove it by hand" >&2' EXIT
export SKILLTEST_DOMAIN_ROOT="$scratch/root" SKILLTEST_DOMAIN_KEY="$scratch/key"
config="$scratch/oneharness.toml"
sed "s|@SKILL_UNDER_TEST@|$skill|" "$root/skills/skilltest.oneharness.toml" >"$config" || {
  echo "skilltest-sealed: could not render $root/skills/skilltest.oneharness.toml into $config; check both are readable and /tmp is writable, then retry" >&2
  exit 2
}
# Every `oneharness run` skilltest starts, its judge's among them, loads this one config.
export ONEHARNESS_CONFIG="$config"

# Both steps are quiet when they work; their output is the diagnosis when one does not.
initialized=$("$oneharness" domain init skilltest --config "$config" 2>&1) || {
  echo "skilltest-sealed: could not create the test domain ($initialized); fix the cause it names in skills/skilltest.oneharness.toml or under /tmp, then retry" >&2
  exit 2
}
# The worker's two harnesses, each with its own model: skilltest runs every platform with
# every model, so each pair is a run of its own. `tests/tree_scans/test_skills_scope.py` holds
# them to the worker's identities.
pairs=("claude-code claude-opus-5-5" "codex gpt-6.1-sol")
status=0
for pair in "${pairs[@]}"; do
  read -r platform model <<<"$pair"
  # Closing the area seals the seeded shared list into the domain store for every later area.
  # Seeded again per harness, since a case that adds to the list seals its edit back too.
  # shellcheck disable=SC2016  # expanded by the inner shell, inside the live area
  seeded=$("$oneharness" domain exec skilltest --config "$config" -- \
    sh -c 'cp -- "$1" "$ONEHARNESS_DOMAIN_FILES/privateterms.yaml"' sh "$skill/privateterms.yaml" 2>&1) || {
    echo "skilltest-sealed: could not seed the test domain's privateterms.yaml ($seeded); fix the cause it names, then retry" >&2
    exit 2
  }
  # A sealed run must start inside its live area, so skilltest runs from the area's TMPDIR.
  # shellcheck disable=SC2016  # expanded by the inner shell, inside the live area
  "$oneharness" domain exec skilltest --config "$config" -- \
    sh -c 'cd "$TMPDIR" && exec "$@"' sh \
    "$skilltest" run "$skill/cases" --config "$root/skills/skilltest.yaml" \
    --oneharness-bin "$oneharness" --platform "$platform" --model "$model" || status=1
done
exit "$status"
