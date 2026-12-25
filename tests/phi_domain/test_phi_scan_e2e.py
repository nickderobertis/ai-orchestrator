"""A PHI worker's two diff scans, run inside a live area of the `phi` domain.

`scripts/phi-quick-scan.sh` is the worker's own fast check (`$PHI_QUICK_SCAN`), and
`scripts/phi-scan.sh` is the `phi-scan` command judge `graphs/phi-node-scope.yaml` puts beside
the API-key reviewer. Each scans the worktree's diff against its comparison base with
`oneanonymizer scan`, with the domain's shared `privateterms.yaml` as
`ONEANONYMIZER_PRIVATETERMS_LEVELS`, the host's plugin directory and, when the worker wrote
one, its replacement map. Both run here as a sealed node runs them: in a live area the
installed oneharness opens for a rendering of this checkout (`phi_host.PhiHost.domain_exec`),
with the declaration stored the documented way and only `oneanonymizer` doubled at its binary.
Every value is a synthetic canary.
"""

# llmlint: ignore-file[e2e_not_mocked] oneanonymizer is doubled at its binary so these wiring journeys load no detector model, and tests/phi_domain_real proves the same domain against the installed CLI and its plugins; every layer above it (oneharness, its domain and live area, onejudge, oneagentgraph, the real Claude Code CLI and its sandbox) is the installed release.  # noqa: E501 - a directive is one line

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml
from phi_host import (
    PLUGIN_LIMIT_SECS,
    PhiHost,
    key_check_stub,
    provision,
    restore_declaration,
    store_declaration,
)

pytestmark = pytest.mark.xdist_group("phi-scan")

#: A value the stand-in flags wherever it appears.
MARKER = "QUICK-SCAN-MARKER-CANARY"
#: A synthetic term the domain's declaration blocks or allows.
TERM = "Vellacourt-Term-CANARY"
#: A real value a worker's replacement map names, which the scan flags as a known value.
MAPPED_REAL = "Orlaith Quenby-CANARY"

#: Builds a repository with a bare origin inside the live area, commits a base, and adds
#: `$FIXTURE` as the diff; writes the worker's replacement map when `$MAP` is set; replaces
#: the live declaration with `$DECLARATION`, or moves it away when `$DROP_DECLARATION` is set.
PREPARE = r"""
set -e
L=$_ONEHARNESS_DOMAIN_LIVE
F=$ONEHARNESS_DOMAIN_FILES/privateterms.yaml
printf 'LEVELS=%s\n' "$F" >&2
git init -q --bare "$L/origin.git"
mkdir -p "$L/work/repo" && cd "$L/work/repo"
git init -q -b main
git commit -q --allow-empty -m base
git remote add origin "$L/origin.git"
git push -q origin main
printf '%s\n' "$FIXTURE" > fixture.yaml
if [ -n "${MAP:-}" ]; then printf '%s' "$MAP" > "$TMPDIR/phi-replacement-map.json"; fi
if [ -n "${DECLARATION:-}" ]; then printf '%s' "$DECLARATION" > "$F"; fi
if [ -n "${DROP_DECLARATION:-}" ]; then mv "$F" "$L/declaration.moved"; fi
export ONEVCS_COMPARISON_REMOTE=origin ONEVCS_COMPARISON_BASE=main
set +e
"""


@dataclass
class Scanned:
    status: int
    stdout: str
    stderr: str
    # llmlint: ignore[modern_domain_modeling] Each call is the stand-in's own JSON record line, read back for assertions on a few keys; a typed copy of the stand-in's dataclasses would be a second schema to keep in step with it.  # noqa: E501 - a directive is one line
    calls: list[dict[str, Any]]

    @property
    def levels(self) -> str:
        (line,) = [line for line in self.stderr.splitlines() if line.startswith("LEVELS=")]
        return line.removeprefix("LEVELS=")


@pytest.fixture(scope="module")
def host(tmp_path_factory: pytest.TempPathFactory) -> Iterator[PhiHost]:
    base = tmp_path_factory.mktemp("phi-scan")
    short = Path(tempfile.mkdtemp(prefix="phi.", dir="/tmp"))
    try:
        with key_check_stub() as url:
            provisioned = provision(base, short, url)
            provisioned.env["STAND_IN_ONEANONYMIZER_MARKERS"] = json.dumps([MARKER])
            stored = store_declaration(provisioned)
            assert stored.returncode == 0, stored.stderr
            yield provisioned
    finally:
        shutil.rmtree(short, ignore_errors=True)


def _plugins(host: PhiHost) -> Path:
    return Path(host.env["ONEANONYMIZER_PLUGINS_DATA_DIR"])


def _scan(
    host: PhiHost, command: str, *, fixture: str, stdin: str = "", env: dict[str, str] | None = None
) -> Scanned:
    before = len(host.anonymizer_calls())
    ran = host.domain_exec(
        PREPARE + f'printf %s "$REQUEST" | {command}\nexit $?\n',
        env={"FIXTURE": fixture, "REQUEST": stdin, **(env or {})},
    )
    if env and ({"DECLARATION", "DROP_DECLARATION"} & set(env)):
        # The write-only put leaves an existing version alone; edits require a cleared live area.
        stored = restore_declaration(host)
        assert stored.returncode == 0, stored.stderr
    return Scanned(ran.returncode, ran.stdout, ran.stderr, host.anonymizer_calls()[before:])


def _quick(host: PhiHost, **kwargs: Any) -> Scanned:
    return _scan(host, '"$PHI_QUICK_SCAN"', **kwargs)


def _judge(host: PhiHost, **kwargs: Any) -> Scanned:
    request = json.dumps({"op": "supervisor", "task": "clean the fixtures", "messages": []})
    return _scan(host, f'"{host.checkout}/scripts/phi-scan.sh"', stdin=request, **kwargs)


def _argv(call: dict[str, Any]) -> list[str]:
    return [str(word) for word in call["argv"]]


def _value(argv: list[str], flag: str) -> str | None:
    return argv[argv.index(flag) + 1] if flag in argv else None


def _without_anonymizer(host: PhiHost, run: Any) -> Scanned:
    """`run()` with the stand-in taken off `PATH`, put back whatever happens."""
    hidden = host.bin / "oneanonymizer.hidden"
    (host.bin / "oneanonymizer").rename(hidden)
    try:
        scanned: Scanned = run()
    finally:
        hidden.rename(host.bin / "oneanonymizer")
    return scanned


def test_the_quick_scan_flags_a_marker_with_the_quick_workflow_and_the_domain_list(
    host: PhiHost,
) -> None:
    """Exit 1 printing the finding: the stand-in saw `config/phi/quick.yaml` (which it
    validates as a step graph), `--git-diff` the comparison base, no map, the helper's plugin
    directory, read and never written, and the live `privateterms.yaml` as its level."""
    plugins_before = sorted(_plugins(host).rglob("*"))

    scanned = _quick(host, fixture=f"note: {MARKER}")

    assert scanned.status == 1, scanned.stderr
    assert MARKER in scanned.stdout
    (call,) = scanned.calls
    argv = _argv(call)
    assert "scan" in argv
    assert _value(argv, "--plugins-timeout-secs") == PLUGIN_LIMIT_SECS
    assert Path(str(_value(argv, "--workflow"))).name == "quick.yaml"
    assert call["inputs"]["workflow"] == (host.checkout / "config/phi/quick.yaml").read_text()
    assert _value(argv, "--git-diff") == "origin/main"
    assert "--replacement-map" not in argv
    assert call["plugins_data_dir"] == str(_plugins(host))
    assert sorted(_plugins(host).rglob("*")) == plugins_before
    assert call["privateterms_levels_env"] == scanned.levels
    assert scanned.levels.startswith(str(host.root)), scanned.levels


def test_the_quick_workflow_is_the_step_graph_the_task_names(host: PhiHost) -> None:
    workflow = yaml.safe_load((host.checkout / "config/phi/quick.yaml").read_text())
    assert workflow == {
        "schema_version": 1,
        "steps": {"presidio": {"uses": "presidio@1"}, "privateterms": {"uses": "privateterms"}},
    }
    validated = host.run("oneanonymizer", "workflow", "validate", "config/phi/quick.yaml")
    assert validated.returncode == 0, validated.stderr


def test_a_clean_diff_passes_the_quick_scan(host: PhiHost) -> None:
    scanned = _quick(host, fixture="note: 555-0101 is a reserved fake number")
    assert scanned.status == 0, scanned.stdout + scanned.stderr
    assert len(scanned.calls) == 1


def test_the_replacement_map_is_passed_exactly_when_it_exists_and_flags_its_real_values(
    host: PhiHost,
) -> None:
    mapping = json.dumps({MAPPED_REAL: "Ann Example"})

    scanned = _quick(host, fixture=f"name: {MAPPED_REAL}", env={"MAP": mapping})

    assert scanned.status == 1, scanned.stderr
    assert MAPPED_REAL in scanned.stdout
    (call,) = scanned.calls
    map_path = _value(_argv(call), "--replacement-map")
    assert map_path is not None and map_path.endswith("/phi-replacement-map.json")
    assert map_path.startswith(str(host.root)), map_path
    assert call["inputs"]["replacement_map"] == mapping


@pytest.mark.parametrize(
    ("env", "named"),
    [
        ({"DROP_DECLARATION": "1"}, "privateterms.yaml is absent"),
        ({"STAND_IN_ONEANONYMIZER_ERROR_ON": "quick.yaml"}, "failed to load"),
        (
            {"STAND_IN_ONEANONYMIZER_PLUGIN_SECONDS": '{"quick.yaml": 3600}'},
            "plugin presidio timed out",
        ),
    ],
    ids=["the domain file is missing", "a detector errors", "a detector times out"],
)
def test_the_quick_scan_exits_2_naming_why_it_cannot_scan(
    host: PhiHost, env: dict[str, str], named: str
) -> None:
    scanned = _quick(host, fixture="note: clean", env=env)
    assert scanned.status == 2, (scanned.stdout, scanned.stderr)
    assert named in scanned.stderr, scanned.stderr


def test_the_quick_scan_exits_2_with_no_oneanonymizer_on_path(host: PhiHost) -> None:
    scanned = _without_anonymizer(host, lambda: _quick(host, fixture="note: clean"))
    assert scanned.status == 2, (scanned.stdout, scanned.stderr)
    assert scanned.calls == []


def test_the_quick_scan_exits_2_when_the_worktrees_untracked_files_cannot_be_listed(
    host: PhiHost,
) -> None:
    """An untracked file is scanned as a path beside the diff, so a listing that fails
    leaves the diff unscanned whole, which is a 2 rather than a pass."""
    git = shutil.which("git")
    assert git is not None
    wrapper = host.bin / "git"
    wrapper.write_text(
        '#!/bin/sh\ncase " $* " in *" ls-files "*"--others"*) exit 128 ;; esac\n'
        f'exec "{git}" "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    try:
        scanned = _quick(host, fixture="note: clean")
    finally:
        wrapper.unlink()
    assert scanned.status == 2, (scanned.stdout, scanned.stderr)
    assert "could not list the untracked files" in scanned.stderr, scanned.stderr
    assert scanned.calls == []


def test_the_quick_scan_scans_readable_untracked_files_and_skips_placeholders(
    host: PhiHost,
) -> None:
    """The worker's untracked fixture is scanned as a path; an entry a sealed sandbox leaves
    unreadable, or one that is no regular file, holds nothing the worker wrote and is left
    out rather than failing the scan."""
    placeholders = (
        "sh -c 'printf protected > unreadable.txt && chmod 000 unreadable.txt"
        ' && mkfifo pipe && exec "$PHI_QUICK_SCAN"\''
    )
    scanned = _scan(host, placeholders, fixture=f"note: {MARKER}")
    assert scanned.status == 1, (scanned.stdout, scanned.stderr)
    (call,) = scanned.calls
    assert set(call["inputs"]["paths"]) == {"fixture.yaml"}, call["inputs"]["paths"]
    assert MARKER in call["inputs"]["paths"]["fixture.yaml"]


def test_the_judge_completes_a_clean_turn_and_sends_a_flagged_one_back_with_its_findings(
    host: PhiHost,
) -> None:
    """onejudge's command-judge protocol: `completion: true` on a clean scan of the export
    workflow, `completion: false` with the findings as the worker's next message."""
    clean = _judge(host, fixture="note: clean")
    flagged = _judge(host, fixture=f"note: {MARKER}")

    assert clean.status == 0, clean.stderr
    assert json.loads(clean.stdout)["completion"] is True
    assert flagged.status == 0, flagged.stderr
    answer = json.loads(flagged.stdout)
    assert answer["completion"] is False
    assert MARKER in answer["message"]
    for scanned in (clean, flagged):
        (call,) = scanned.calls
        assert Path(str(_value(_argv(call), "--workflow"))).name == "export.yaml"
        assert _value(_argv(call), "--git-diff") == "origin/main"
        assert _value(_argv(call), "--plugins-timeout-secs") == PLUGIN_LIMIT_SECS
        assert call["plugins_data_dir"] == str(_plugins(host))
        assert call["privateterms_levels_env"] == scanned.levels


def test_a_term_the_domain_blocks_fails_the_turn_and_passes_once_listed_public(
    host: PhiHost,
) -> None:
    blocked = yaml.safe_dump({"schema_version": 3, "terms": [TERM], "patterns": []})
    public = yaml.safe_dump(
        {"schema_version": 3, "terms": [TERM], "patterns": [], "public_terms": [TERM]}
    )

    held = _judge(host, fixture=f"name: {TERM}", env={"DECLARATION": blocked})
    passed = _judge(host, fixture=f"name: {TERM}", env={"DECLARATION": public})

    assert json.loads(held.stdout)["completion"] is False, held.stderr
    assert TERM in json.loads(held.stdout)["message"]
    assert held.calls[0]["inputs"]["privateterms_levels"] == [blocked]
    assert json.loads(passed.stdout)["completion"] is True, passed.stderr


@pytest.mark.parametrize(
    ("env", "named"),
    [
        ({"DROP_DECLARATION": "1"}, "privateterms.yaml is absent"),
        ({"DECLARATION": "terms: [unclosed"}, "declaration is not YAML"),
        ({"STAND_IN_ONEANONYMIZER_ERROR_ON": "export.yaml"}, "failed to load"),
        (
            {"STAND_IN_ONEANONYMIZER_PLUGIN_SECONDS": '{"export.yaml": 3600}'},
            "plugin presidio timed out",
        ),
    ],
    ids=[
        "the domain file is missing",
        "the domain file is invalid",
        "a detector errors",
        "a detector times out",
    ],
)
def test_the_judge_exits_2_and_answers_nothing_when_it_cannot_scan(
    host: PhiHost, env: dict[str, str], named: str
) -> None:
    """Exit 2 is what onejudge fails the turn on as a judge error, so no turn passes."""
    scanned = _judge(host, fixture="note: clean", env=env)
    assert scanned.status == 2, (scanned.stdout, scanned.stderr)
    assert named in scanned.stderr, scanned.stderr
    assert scanned.stdout.strip() == ""


def test_the_judge_exits_2_with_no_oneanonymizer_on_path(host: PhiHost) -> None:
    scanned = _without_anonymizer(host, lambda: _judge(host, fixture="note: clean"))
    assert scanned.status == 2, (scanned.stdout, scanned.stderr)
    assert scanned.stdout.strip() == ""


def test_the_judge_scans_with_a_cli_found_through_the_dispatchs_relative_venv_entry(
    host: PhiHost,
) -> None:
    """A dispatch's PATH opens with the relative `.venv/bin` (scripts/dispatch-env.sh), and
    onejudge may start the judge outside the worktree it names: the CLI found that way is
    still the one the scan runs from inside the worktree."""
    hidden = host.bin / "oneanonymizer.hidden"
    script = (
        PREPARE
        + 'J="$L/judge" && mkdir -p "$J/.venv/bin"\n'
        + 'ln -s "$HIDDEN" "$J/.venv/bin/oneanonymizer"\n'
        + 'jq -nc --arg w "$PWD" \'{op: "supervisor", task: "t", messages: [], worktree: $w}\' |'
        + f' (cd "$J" && PATH=".venv/bin:$PATH" "{host.checkout}/scripts/phi-scan.sh")\n'
        + "exit $?\n"
    )
    before = len(host.anonymizer_calls())

    def run() -> Scanned:
        ran = host.domain_exec(script, env={"FIXTURE": f"note: {MARKER}", "HIDDEN": str(hidden)})
        return Scanned(ran.returncode, ran.stdout, ran.stderr, host.anonymizer_calls()[before:])

    scanned = _without_anonymizer(host, run)

    assert scanned.status == 0, (scanned.stdout, scanned.stderr)
    answer = json.loads(scanned.stdout)
    assert answer["completion"] is False
    assert MARKER in answer["message"]
    assert len(scanned.calls) == 1


def test_the_judge_scans_with_the_oneanonymizer_the_host_names_over_the_one_on_path(
    host: PhiHost,
) -> None:
    """A launch puts this checkout's `.venv/bin` ahead of every dispatch's PATH, so
    `ORCHESTRATOR_PHI_ONEANONYMIZER` is how a host names another CLI: the scan runs it, and
    never the one PATH finds first."""
    script = (
        PREPARE
        + 'J="$L/shadow" && mkdir -p "$J"\n'
        + "printf '#!/bin/sh\\necho shadowing oneanonymizer ran >&2\\nexit 2\\n'"
        + ' > "$J/oneanonymizer"\n'
        + 'chmod +x "$J/oneanonymizer"\n'
        + 'jq -nc --arg w "$PWD" \'{op: "supervisor", task: "t", messages: [], worktree: $w}\' |'
        + f' PATH="$J:$PATH" "{host.checkout}/scripts/phi-scan.sh"\n'
        + "exit $?\n"
    )
    before = len(host.anonymizer_calls())
    ran = host.domain_exec(
        script,
        env={
            "FIXTURE": f"note: {MARKER}",
            "ORCHESTRATOR_PHI_ONEANONYMIZER": str(host.bin / "oneanonymizer"),
        },
    )

    assert ran.returncode == 0, (ran.stdout, ran.stderr)
    assert "shadowing oneanonymizer ran" not in ran.stderr
    answer = json.loads(ran.stdout)
    assert answer["completion"] is False
    assert MARKER in answer["message"]
    assert len(host.anonymizer_calls()[before:]) == 1


def test_the_quick_scan_refuses_a_relative_named_oneanonymizer(host: PhiHost) -> None:
    """A scan runs from its own worktree, so a relative name would find a different file."""
    scanned = _quick(
        host, fixture="note: clean", env={"ORCHESTRATOR_PHI_ONEANONYMIZER": "bin/oneanonymizer"}
    )

    assert scanned.status == 2, (scanned.stdout, scanned.stderr)
    assert "ORCHESTRATOR_PHI_ONEANONYMIZER is 'bin/oneanonymizer'" in scanned.stderr
    assert scanned.calls == []
