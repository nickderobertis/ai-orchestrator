"""The `phi` domain's export checks, driven through `oneharness domain export`.

Content leaves a PHI domain only when both blocking checks this host declares on its
kind pass: `deidentify` (`scripts/phi-export-check.sh`, over `oneanonymizer scan`) and the
export judge (`scripts/phi-export-judge.sh`, one sealed `oneharness run` on the
supervisor's role file). Every journey here runs the installed oneharness's own export
runner over a freshly initialised domain rendered from the committed role files
(`phi_host`), with only the paid model and `oneanonymizer` doubled
at their binaries. The judge reaches its Claude Code twin by the Codex twin failing on a
usage limit, so both stand-ins are spent and the Claude one answers by marker.

Every value is synthetic: names and identifiers from the spike's generator
(`synthetic_words`) and canary strings, never real health data.
"""

# llmlint: ignore-file[e2e_not_mocked] Only the paid model and oneanonymizer are doubled, each at its binary: oneanonymizer is doubled so these wiring journeys load no detector model and can read back exactly what each check handed the CLI, and tests/phi_domain_real/test_phi_real_export_e2e.py drives the same export checks with the installed CLI and its plugins. oneharness, its domain store and export runner are the installed release.  # noqa: E501 - a directive is one line

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

import pytest
import yaml
from phi_host import (
    PLUGIN_LIMIT_SECS,
    REPO_ROOT,
    SKILLS,
    PhiHost,
    closed_port,
    key_check_stub,
    provision,
    restore_declaration,
    sealed_session,
    store_declaration,
    write_stand_in_oneanonymizer,
)
from synthetic_words import TYPES, identifier

pytestmark = pytest.mark.xdist_group("phi-export")

KINDS = ("branch", "question", "proposal", "reply", "follow-up")

#: The values a sealed session's anonymizer replaced, and the fakes it put in their place.
REAL_NAME = "Quorra Vexhollow-CANARY"
REAL_MRN = "MRN-CANARY-77310442"
FAKE_NAME = "Ann Example"
FAKE_MRN = "MRN-0000-FAKE-0142"
#: A value the session's tool output held that no map names: what the touched scan finds.
TOUCHED = "Bramwell Oxcroft-CANARY"
#: A value the stand-in `oneanonymizer` reports as a finding wherever it appears.
FINDING = "STAND-IN-FINDING-CANARY"
#: A value only the stand-in judge recognizes: it answers YES to a prompt holding it.
JUDGE_ONLY = "JUDGE-ONLY-CANARY-5521"

#: The ignore file's entries at the base commit, and the one the branch adds.
KEPT_IGNORE = "555-0101"
REMOVED_IGNORE = "OBSOLETE-IGNORE-CANARY"
ADDED_IGNORE = FAKE_NAME


@dataclass
class World:
    host: PhiHost
    history_id: str
    declaration: str
    plugins: Path
    tmpdir: Path
    repo: Path
    base_commit: str


def _skill_map_marker() -> str:
    """The marker the cleaning skill tells a session to print its map line with, read from
    the skill itself, so a session answering as the skill instructs is what the checks parse
    and an edit to either side alone fails the journeys that read the map."""
    skill = (REPO_ROOT / "skills" / "phi-cleaning-loop" / "SKILL.md").read_text()
    markers: list[str] = re.findall(r"`(\S+) <the JSON object>`", skill)
    (marker,) = markers
    return marker


def _session_answer() -> str:
    mapping = json.dumps({REAL_NAME: FAKE_NAME, REAL_MRN: FAKE_MRN})
    return (
        f"read tests/fixtures/patients.yaml: {REAL_NAME} {REAL_MRN}, seen with {TOUCHED}\n"
        f"{_skill_map_marker()} {mapping}\n"
        "replaced 2 values"
    )


def _environment(host: PhiHost, base: Path) -> Path:
    """The variables every journey's checks run under, applied to `host`."""
    tmpdir = base / "tmp"
    tmpdir.mkdir()
    proxy = f"http://127.0.0.1:{closed_port()}"
    host.env.update(
        {
            "TMPDIR": str(tmpdir),
            # Every outbound request would reach a closed port and fail; only the loopback
            # key-check stub is exempt, as the request it answers is no outbound one.
            **{name: proxy for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")},
            **{name.lower(): proxy for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")},
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
            # The judge's Codex twin is spent on a usage limit, so its Claude twin answers.
            "FAKE_CODEX_USAGE_LIMIT": "1",
            "STAND_IN_CLAUDE_ANSWER_ON_MARKER": json.dumps({JUDGE_ONLY: "YES"}),
            "STAND_IN_ONEANONYMIZER_MARKERS": json.dumps([FINDING]),
            "STAND_IN_ONEANONYMIZER_TOUCHED": json.dumps([TOUCHED]),
        }
    )
    return tmpdir


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "phi",
            "GIT_AUTHOR_EMAIL": "phi@example.com",
            "GIT_COMMITTER_NAME": "phi",
            "GIT_COMMITTER_EMAIL": "phi@example.com",
        },
    ).stdout


def _ignore_file(*entries: str) -> str:
    return yaml.safe_dump(
        {
            "schema_version": 1,
            "ignores": [{"value": value, "reason": "synthetic fixture"} for value in entries],
        }
    )


def _base_repository(base: Path) -> tuple[Path, str]:
    repo = base / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / ".oneanonymizer-ignore.yaml").write_text(
        _ignore_file(KEPT_IGNORE, REMOVED_IGNORE), encoding="utf-8"
    )
    (repo / "README.md").write_text("synthetic fixtures\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    with _provisioned_world(tmp_path_factory.mktemp("phi-export")) as provisioned:
        yield provisioned


@pytest.fixture(scope="module")
def cache_world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    """A world of its own for the journey that edits what the checks read in place, so no
    other journey reads a rendering it changed."""
    with _provisioned_world(tmp_path_factory.mktemp("phi-cache")) as provisioned:
        yield provisioned


@contextmanager
def _provisioned_world(base: Path) -> Iterator[World]:
    short = Path(tempfile.mkdtemp(prefix="phi.", dir="/tmp"))
    try:
        with key_check_stub() as url:
            host = provision(base, short, url)
            tmpdir = _environment(host, base)
            stored = store_declaration(host)
            assert (stored.returncode, stored.stdout, stored.stderr) == (0, "", "")
            repo, commit = _base_repository(base)
            yield World(
                host=host,
                history_id=sealed_session(host, _session_answer()),
                declaration=(REPO_ROOT / "config/phi/privateterms.template.yaml").read_text(
                    encoding="utf-8"
                ),
                plugins=Path(host.env["ONEANONYMIZER_PLUGINS_DATA_DIR"]),
                tmpdir=tmpdir,
                repo=repo,
                base_commit=commit,
            )
    finally:
        shutil.rmtree(short, ignore_errors=True)


def _records(rng: random.Random, count: int) -> list[str]:
    """`count` lines of synthetic patient records, each value from the spike's generator."""
    lines = []
    for index in range(count):
        kind = TYPES[index % len(TYPES)]
        lines.append(f"  - {kind.lower()}: {identifier(kind, rng, index % 3)!r}")
    return lines


def _branch(world: World, *, extra: str = "", ignored: tuple[str, ...] = ()) -> dict[str, Any]:
    """A 1,500-line generated branch export whose diff also changes the ignore file, adding
    `ADDED_IGNORE` and each of `ignored`."""
    repo = world.repo
    _git(repo, "checkout", "-q", "--detach", world.base_commit)
    (repo / ".oneanonymizer-ignore.yaml").write_text(
        _ignore_file(KEPT_IGNORE, ADDED_IGNORE, *ignored), encoding="utf-8"
    )
    fixture = repo / "tests" / "fixtures" / "patients.yaml"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# M-branch-file synthetic patients", "patients:", *_records(random.Random(7), 1490)]
    if extra:
        lines.append(f"  - note: {extra!r}")
    fixture.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _git(repo, "add", "-A")
    diff = _git(repo, "diff", "--cached", world.base_commit)
    _git(repo, "reset", "-q", "--hard", world.base_commit)
    assert len(diff.splitlines()) >= 1500
    return {
        "title": "M-branch-title: add synthetic patient fixtures",
        "diff": diff,
        "paths": [".oneanonymizer-ignore.yaml", "tests/fixtures/patients.yaml"],
        "base": {"checkout": str(repo), "commit": world.base_commit},
    }


def _content(world: World, kind: str, *, extra: str = "", ignored: tuple[str, ...] = ()) -> Any:
    """A clean export of `kind`, every field carrying its own marker."""
    tail = f" {extra}" if extra else ""
    rng = random.Random(kind)
    sample = "; ".join(line.strip() for line in _records(rng, 4))
    match kind:
        case "branch":
            return _branch(world, extra=extra, ignored=ignored)
        case "question":
            return {
                "text": f"M-question-text: may I keep {sample}?{tail}",
                "about": "M-question-about",
            }
        case "proposal":
            return {"title": "M-proposal-title", "text": f"M-proposal-text: {sample}{tail}"}
        case "reply":
            return {
                "envelope": {
                    "message": f"M-reply-message: {sample}{tail}",
                    "reason": "M-reply-reason",
                }
            }
        case _:
            return {
                "title": "M-follow-up-title",
                "body": f"M-follow-up-body: {sample}{tail}",
                "labels": ["M-follow-up-label"],
            }


def _strings(value: object) -> list[str]:
    match value:
        case str():
            return [value]
        case dict():
            return [text for item in value.values() for text in _strings(item)]
        case list():
            return [text for item in value for text in _strings(item)]
        case _:
            return []


def _verdict(ran: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    report: dict[str, Any] = json.loads(ran.stdout)
    return {"verdict": report["verdict"], **{c["name"]: c["verdict"] for c in report["checks"]}}


def _judge_prompts(host: PhiHost) -> list[str]:
    return [
        str(launch["prompt"])
        for launch in host.claude_launches()
        if launch.get("sealed") and "PHI export judge" in str(launch.get("prompt"))
    ]


def _export(world: World, kind: str, content: Any, **env: str) -> subprocess.CompletedProcess[str]:
    return world.host.export(kind, content, [world.history_id], env=env or None)


def _workflow(call: dict[str, Any]) -> str:
    argv = [str(word) for word in call["argv"]]
    return Path(argv[argv.index("--workflow") + 1]).name


@pytest.mark.parametrize("leaks", [False, True])
def test_repeated_session_strings_are_scanned_once_and_still_hold_values(
    world: World, leaks: bool
) -> None:
    host = world.host
    repeated = f"repeated tool output: {TOUCHED}\nkeep this shared line"
    distinct = f"different tool output: {TOUCHED}\nkeep this shared line"
    histories = [sealed_session(host, text) for text in (repeated, repeated, distinct)]
    before = len(host.anonymizer_calls())
    content = {"text": TOUCHED if leaks else "clean distinct-string export"}

    ran = host.export("question", content, histories)

    assert _verdict(ran)["deidentify"] == ("fail" if leaks else "pass"), ran.stderr
    (touched,) = [c for c in host.anonymizer_calls()[before:] if _workflow(c) == "touched.yaml"]
    scanned = "".join(touched["inputs"]["paths"].values())
    assert scanned.count(repeated) == 1
    assert scanned.count(distinct) == 1
    assert scanned.index(repeated) < scanned.index(distinct)
    # Identical lines inside different whole strings remain intact.
    assert scanned.splitlines().count("keep this shared line") == 2


def _skill_digests() -> dict[str, str]:
    root = REPO_ROOT / "skills"
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for skill in SKILLS
        for path in sorted((root / skill).rglob("*"))
        if path.is_file()
    }


@pytest.mark.parametrize("kind", KINDS)
def test_a_clean_export_passes_both_checks_over_everything_it_carries(
    world: World, kind: str
) -> None:
    host = world.host
    calls_before = len(host.anonymizer_calls())
    prompts_before = len(_judge_prompts(host))
    content = _content(world, kind)

    ran = _export(world, kind, content)

    assert _verdict(ran) == {"verdict": "pass", "deidentify": "pass", "export-judge": "pass"}, (
        ran.stderr
    )
    calls = host.anonymizer_calls()[calls_before:]
    (touched,) = [c for c in calls if _workflow(c) == "touched.yaml"]
    (scan,) = [c for c in calls if _workflow(c) == "export.yaml"]
    assert "--emit" in touched["argv"] and "values" in touched["argv"]
    assert TOUCHED in "".join(touched["inputs"]["paths"].values())
    if kind == "branch":
        # A branch is scanned as what its node wrote: every added line, per file, and every
        # field but the diff and its base, with the file names scanned apart.
        fields = {k: v for k, v in content.items() if k not in ("diff", "base", "paths")}
        assert json.loads(scan["inputs"]["json"]) == fields
        added = "\n".join(scan["inputs"]["paths"].values())
        for line in content["diff"].splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                assert line[1:] in added, line
        (named,) = [c for c in calls if _workflow(c) == "paths.yaml"]
        assert set(json.loads(named["inputs"]["json"])["paths"]) == set(content["paths"])
    else:
        assert json.loads(scan["inputs"]["json"]) == content
    known = set(scan["inputs"]["known_values"].splitlines())
    assert {REAL_NAME, REAL_MRN, TOUCHED} <= known
    for call in calls:
        limit = call["argv"].index("--plugins-timeout-secs") + 1
        assert call["argv"][limit] == PLUGIN_LIMIT_SECS
        assert "--privateterms-levels" in call["argv"]
        assert call["inputs"]["privateterms_levels"] == [world.declaration]
        assert call["plugins_data_dir"] == str(world.plugins)
        assert str(call["cwd"]).startswith(str(host.root)), call["cwd"]
    assert list(world.plugins.iterdir()) == []
    if kind == "branch":
        ignores = scan["inputs"]["ignores"]
        assert KEPT_IGNORE in ignores and ADDED_IGNORE in ignores
        assert REMOVED_IGNORE not in ignores

    (prompt,) = _judge_prompts(host)[prompts_before:]
    for text in _strings(content):
        for line in text.splitlines():
            assert json.dumps(line)[1:-1] in prompt, line
    assert prompt.count("can be incomplete") >= 3
    assert FAKE_NAME in prompt and FAKE_MRN in prompt
    assert "public_patterns" in prompt
    if kind == "branch":
        assert ADDED_IGNORE in prompt.split("IGNORE FILE ENTRIES", 1)[1]
    assert REAL_NAME not in prompt and REAL_MRN not in prompt


@pytest.mark.parametrize("kind", KINDS)
def test_a_value_only_the_judge_recognizes_holds_the_export(world: World, kind: str) -> None:
    ran = _export(world, kind, _content(world, kind, extra=JUDGE_ONLY))

    assert _verdict(ran) == {"verdict": "fail", "deidentify": "pass", "export-judge": "fail"}
    assert JUDGE_ONLY not in ran.stdout + ran.stderr


@pytest.mark.parametrize("kind", KINDS)
def test_a_finding_the_scan_reports_fails_the_export(world: World, kind: str) -> None:
    ran = _export(world, kind, _content(world, kind, extra=FINDING))

    assert _verdict(ran)["verdict"] == "fail"
    assert _verdict(ran)["deidentify"] == "fail"


@pytest.mark.parametrize(("answer", "verdict"), [("NO", "pass"), ("YES", "fail")])
def test_the_judges_codex_twin_decides_when_it_answers(
    world: World, answer: str, verdict: str
) -> None:
    """The judge chain's first twin, Codex, answering itself rather than spent on a usage
    limit: its answer is the verdict, and the Claude twin is never launched."""
    host = world.host
    claude_before = len(host.claude_launches())

    ran = _export(
        world,
        "reply",
        # Each answer its own content, so neither reuses the other's cached verdict.
        _content(world, "reply", extra=f"codex-{answer}"),
        FAKE_CODEX_USAGE_LIMIT="0",
        FAKE_CODEX_ANSWERS=json.dumps([answer]),
    )

    assert _verdict(ran) == {"verdict": verdict, "deidentify": "pass", "export-judge": verdict}
    assert len(host.claude_launches()) == claude_before


@pytest.mark.parametrize("value", [REAL_NAME, REAL_MRN, TOUCHED])
@pytest.mark.parametrize("kind", ["reply", "branch"])
def test_a_value_a_session_replaced_or_touched_fails_the_export_even_when_ignored(
    world: World, kind: str, value: str
) -> None:
    """A real value a session's map names, or one its tool output held, is a known value of
    the export scan: carried in the export it holds it, and a branch whose own ignore file
    allows that value does not let it through."""
    calls_before = len(world.host.anonymizer_calls())
    content = _content(world, kind, extra=value, ignored=(value,))

    ran = _export(world, kind, content)

    assert _verdict(ran)["verdict"] == "fail"
    assert _verdict(ran)["deidentify"] == "fail"
    assert value not in ran.stdout + ran.stderr
    (scan,) = [
        c for c in world.host.anonymizer_calls()[calls_before:] if _workflow(c) == "export.yaml"
    ]
    if kind == "branch":
        assert value in scan["inputs"]["ignores"]


@pytest.mark.parametrize(
    ("case", "env"),
    [
        ("errors", {"STAND_IN_CLAUDE_FAIL_ON_MARKER": "PHI export judge"}),
        (
            "times out",
            {
                "STAND_IN_CLAUDE_HOLD_ON_MARKER": "PHI export judge",
                "STAND_IN_CLAUDE_HOLD_SECONDS": "30",
                "ORCHESTRATOR_PHI_JUDGE_TIMEOUT": "3",
            },
        ),
        ("answers anything else", {"STAND_IN_CLAUDE_ANSWER": "Probably not."}),
        ("ends a YES with a NO", {"STAND_IN_CLAUDE_ANSWER": "YES\nNO"}),
    ],
)
def test_a_judge_that_gives_no_explicit_no_fails_a_clean_export(
    world: World, case: str, env: dict[str, str]
) -> None:
    ran = _export(world, "question", _content(world, "question", extra=f"judge {case}"), **env)

    assert _verdict(ran) == {"verdict": "fail", "deidentify": "pass", "export-judge": "fail"}


def test_a_cached_pass_is_rerun_when_what_the_checks_read_changes(world: World) -> None:
    host = world.host
    content = _content(world, "proposal", extra="cache journey")
    assert _verdict(_export(world, "proposal", content))["verdict"] == "pass"
    calls, prompts = len(host.anonymizer_calls()), len(_judge_prompts(host))
    assert _verdict(_export(world, "proposal", content))["verdict"] == "pass"
    assert (len(host.anonymizer_calls()), len(_judge_prompts(host))) == (calls, prompts), (
        "an identical export after a pass is answered from the domain's cache"
    )

    def rerun_fails() -> None:
        before = (len(host.anonymizer_calls()), len(_judge_prompts(host)))
        ran = _export(world, "proposal", content)
        assert _verdict(ran)["verdict"] == "fail"
        assert _verdict(ran)["deidentify"] == "fail"
        assert len(host.anonymizer_calls()) > before[0]
        assert len(_judge_prompts(host)) > before[1], "both checks run again"

    workflow = host.checkout / "config" / "phi" / "export.yaml"
    original = workflow.read_text(encoding="utf-8")
    workflow.write_text("schema_version: 1\nsequence: [presidio]\n", encoding="utf-8")
    try:
        rerun_fails()
    finally:
        workflow.write_text(original, encoding="utf-8")
    assert _verdict(_export(world, "proposal", content))["verdict"] == "pass"

    write_stand_in_oneanonymizer(host.bin, extra="export STAND_IN_ONEANONYMIZER_REJECT=1\n")
    try:
        rerun_fails()
    finally:
        write_stand_in_oneanonymizer(host.bin)

    blocked = "Ilsabet Thornquay"
    content = _content(world, "follow-up", extra=f"seen by {blocked}")
    assert _verdict(_export(world, "follow-up", content))["verdict"] == "pass"
    for field, rule in (("terms", blocked), ("patterns", r"Ilsa\w+ Thorn\w+")):
        declaration = world.declaration.replace(f"{field}: []", f"{field}: [{json.dumps(rule)}]")
        added = host.domain_exec(
            'printf %s "$DECLARATION" >"$ONEHARNESS_DOMAIN_FILES/privateterms.yaml"',
            env={"DECLARATION": declaration},
        )
        assert added.returncode == 0, added.stderr
        try:
            before = (len(host.anonymizer_calls()), len(_judge_prompts(host)))
            ran = _export(world, "follow-up", content)
            assert _verdict(ran)["verdict"] == "fail", rule
            assert _verdict(ran)["deidentify"] == "fail", rule
            assert len(host.anonymizer_calls()) > before[0]
            assert len(_judge_prompts(host)) > before[1]
            assert json.dumps(rule) in _judge_prompts(host)[-1].split("PRIVATE-TERMS", 1)[1]
        finally:
            assert restore_declaration(host).returncode == 0
        assert _verdict(_export(world, "follow-up", content))["verdict"] == "pass"


def test_every_sealed_run_gets_exactly_the_domains_skills(world: World) -> None:
    expected = _skill_digests()
    sealed = [launch for launch in world.host.claude_launches() if launch.get("sealed")]
    assert sealed, "no sealed Claude Code run was recorded"
    assert any("PHI export judge" in str(launch["prompt"]) for launch in sealed)
    assert any("clean the records" in str(launch["prompt"]) for launch in sealed)
    for launch in sealed:
        assert launch["skills"] == expected
    codex = (world.host.records / "codex-env.jsonl").read_text(encoding="utf-8").splitlines()
    homes = [json.loads(line) for line in codex if line.startswith("{")]
    assert homes and all(home == expected for home in homes)
    logins = (world.host.records / "codex-login.jsonl").read_text(encoding="utf-8")
    assert '"key_given": true' in logins


def test_the_declaration_is_stored_only_encrypted(world: World) -> None:
    marker = b"public_patterns"
    leaked = [
        path
        for path in world.host.root.rglob("*")
        if path.is_file()
        and "live" not in path.relative_to(world.host.root).parts
        and marker in path.read_bytes()
    ]
    assert not leaked
    shown = world.host.domain_exec('cat "$ONEHARNESS_DOMAIN_FILES/privateterms.yaml"')
    assert shown.returncode == 0
    assert shown.stdout == world.declaration


def test_the_documented_put_preserves_a_stored_declaration(world: World) -> None:
    source = world.host.checkout / "config/phi/privateterms.template.yaml"
    original = source.read_bytes()
    try:
        source.write_bytes(b"terms: [synthetic-blocking-term]\n")
        stored = store_declaration(world.host)
        assert (stored.returncode, stored.stdout, stored.stderr) == (0, "", "")
        shown = world.host.domain_exec('cat "$ONEHARNESS_DOMAIN_FILES/privateterms.yaml"')
        assert shown.returncode == 0, shown.stderr
        assert shown.stdout.encode() == original
        assert original == (REPO_ROOT / "config/phi/privateterms.template.yaml").read_bytes()
    finally:
        source.write_bytes(original)


def test_no_check_leaves_a_working_file_outside_the_domain_root(world: World) -> None:
    assert _verdict(_export(world, "reply", _content(world, "reply", extra="tidy")))
    assert list(world.tmpdir.iterdir()) == []
    assert list((world.host.root / "live").iterdir()) == []


def test_a_temporary_directory_outside_the_domain_root_is_never_created(world: World) -> None:
    outside = world.tmpdir / "not-yet-created"
    content = _content(world, "reply", extra="outside")

    assert _verdict(_export(world, "reply", content, TMPDIR=str(outside)))["verdict"] == "pass"
    assert not outside.exists()


@pytest.mark.parametrize("missing", ["oneanonymizer", "declaration"])
def test_every_kind_fails_closed_without_what_deidentify_needs(
    tmp_path: Path, missing: str
) -> None:
    short = Path(tempfile.mkdtemp(prefix="phi.", dir="/tmp"))
    try:
        with key_check_stub() as url:
            host = provision(tmp_path, short, url, with_anonymizer=missing != "oneanonymizer")
            _environment(host, tmp_path)
            if missing != "declaration":
                assert store_declaration(host).returncode == 0
            for kind in KINDS:
                content: dict[str, Any] = {"text": f"M-{kind}: nothing private", "title": "t"}
                if kind == "branch":
                    content = {
                        "title": "t",
                        "diff": "",
                        "paths": [],
                        "base": {"checkout": str(tmp_path), "commit": "HEAD"},
                    }
                ran = host.export(kind, content)
                verdict = _verdict(ran)
                assert verdict["verdict"] == "fail", (kind, ran.stderr)
                assert verdict["deidentify"] != "pass", kind
    finally:
        shutil.rmtree(short, ignore_errors=True)


def _held_by_both(ran: subprocess.CompletedProcess[str]) -> None:
    assert _verdict(ran) == {"verdict": "fail", "deidentify": "fail", "export-judge": "fail"}, (
        ran.stdout + ran.stderr
    )


def test_a_session_the_export_cannot_read_holds_it(world: World) -> None:
    content = _content(world, "question", extra="unread session")

    _held_by_both(world.host.export("question", content, [world.history_id, "no-such-session"]))


@pytest.mark.parametrize(
    "line",
    [
        "PHI-REPLACEMENT-MAP {not: valid json}",
        "PHI-REPLACEMENT-MAP",
        'PHI-REPLACEMENT-MAP {"Real One": "Fake One"} {"Real Two": "Fake Two"}',
        'PHI-REPLACEMENT-MAP {"Real One": 7}',
        # A value spanning two lines, which would otherwise be screened as two halves.
        'PHI-REPLACEMENT-MAP {"Real\\nOne": "Fake One"}',
    ],
)
def test_a_replacement_map_that_is_not_one_object_holds_the_export(world: World, line: str) -> None:
    malformed = sealed_session(world.host, line)
    content = _content(world, "proposal", extra=f"malformed map {line[-12:]}")

    _held_by_both(world.host.export("proposal", content, [malformed]))


# llmlint: ignore[shell_test_tiers_stay_split] phi-domain is the separate project the rule asks for, not the scripts' offline one: its declared inputs are the scripts, configs and tools they exercise, and this suite already runs under its own `test-host` target, so an edit to an unrelated script pays for none of it.  # noqa: E501 - a directive is one line
@pytest.mark.parametrize(
    ("failure", "value", "named"),
    [
        ("STAND_IN_ONEANONYMIZER_ERROR_ON", "{workflow}", "failed to load"),
        (
            "STAND_IN_ONEANONYMIZER_PLUGIN_SECONDS",
            '{{"{workflow}": 3600}}',
            "plugin presidio timed out",
        ),
    ],
    ids=["errors", "times out"],
)
@pytest.mark.parametrize(
    ("kind", "workflow"),
    [("reply", "touched.yaml"), ("reply", "export.yaml"), ("branch", "paths.yaml")],
)
def test_a_scan_whose_detector_fails_holds_the_export_naming_the_failure(
    world: World,
    tmp_path: Path,
    kind: str,
    workflow: str,
    failure: str,
    value: str,
    named: str,
) -> None:
    # Content of its own: a pass is cached by content, and the failure is no input of it.
    content = _content(world, kind, extra=f"{workflow} {named}")
    # The export runner seals what a check prints, so the real check is run through a
    # wrapper that keeps its stderr.
    script = world.host.checkout / "scripts" / "phi-export-check.sh"
    stderr = tmp_path / "stderr.txt"
    kept = tmp_path / "check.sh"
    kept.write_text(f'#!/bin/sh\nexec "{script}" 2>"{stderr}"\n', encoding="utf-8")
    kept.chmod(0o755)

    ran = _export(
        world,
        kind,
        content,
        ORCHESTRATOR_PHI_DEIDENTIFY_CHECK=str(kept),
        **{failure: value.format(workflow=workflow)},
    )

    assert _verdict(ran)["verdict"] == "fail", ran.stdout
    assert _verdict(ran)["deidentify"] == "fail", ran.stdout
    said = stderr.read_text(encoding="utf-8")
    assert named in said, said
    assert "failed (oneanonymizer exit 2)" in said, said


def test_a_slow_extraction_of_the_touched_values_does_not_hold_a_clean_export(
    world: World,
) -> None:
    """Several real turns' session text takes Presidio minutes on a busy host, past the
    CLI's default plugin timeout."""
    content = _content(world, "reply", extra="a slow extraction")

    ran = _export(
        world,
        "reply",
        content,
        STAND_IN_ONEANONYMIZER_PLUGIN_SECONDS=json.dumps({"touched.yaml": 500}),
    )

    assert _verdict(ran)["deidentify"] == "pass", ran.stderr
    assert _verdict(ran)["verdict"] == "pass"


#: A clean hunk adding two lines to a new file.
CLEAN_HUNK = "@@ -0,0 +1,2 @@\n+note: synthetic\n+note: clean\n"


def _new_file(path: str, *, name: str | None = None, hunk: str = CLEAN_HUNK) -> str:
    """A diff block adding `path`, its `+++` line naming `name` when given."""
    return (
        f"diff --git a/{path} b/{path}\nnew file mode 100644\nindex 0000000..1111111\n"
        f"--- /dev/null\n+++ {name or 'b/' + path}\n{hunk}"
    )


class BranchExport(TypedDict):
    """A branch export's content, in the shape the engine hands the domain's checks."""

    title: str
    diff: str
    paths: list[str]
    base: dict[str, str]


def _crafted(world: World, diff: str) -> BranchExport:
    """A branch export carrying `diff` as the engine would hand it over."""
    return {
        "title": "M-branch-title: crafted",
        "diff": diff,
        "paths": ["notes.md"],
        "base": {"checkout": str(world.repo), "commit": world.base_commit},
    }


def test_a_well_formed_crafted_branch_passes(world: World) -> None:
    """The control for the held cases below: each differs from this one in its defect."""
    ran = _export(world, "branch", _crafted(world, _new_file("notes.md")))

    assert _verdict(ran) == {"verdict": "pass", "deidentify": "pass", "export-judge": "pass"}


#: Diffs the branch scan cannot read as added lines, each holding the export.
UNREADABLE = {
    "mode change with an edit": (
        "diff --git a/README.md b/README.md\nold mode 100644\nnew mode 100755\n"
        "index 1111111..2222222\n--- a/README.md\n+++ b/README.md\n"
        "@@ -1 +1,2 @@\n synthetic fixtures\n+note: clean\n"
    ),
    "quoted file name": _new_file("notes.md", name='"b/na\\303\\257ve.md"'),
    "unprefixed file name": _new_file("notes.md", name="notes.md"),
    "climbing file name": _new_file("notes.md", name="b/../outside.md"),
    "no diff header": "--- /dev/null\n+++ b/notes.md\n" + CLEAN_HUNK,
    "truncated hunk": _new_file("notes.md", hunk="@@ -0,0 +1,3 @@\n+note: clean\n"),
    "line outside a hunk": _new_file("notes.md") + "stray: line\n",
    "malformed hunk header": _new_file("notes.md", hunk="@@ bogus @@\n+note: clean\n"),
    "a hunk under no file": "diff --git a/notes.md b/notes.md\nindex 1111111..2222222\n"
    + CLEAN_HUNK,
    "a quoted rename destination": (
        "diff --git a/README.md b/notes.md\nsimilarity index 100%\n"
        'rename from README.md\nrename to "na\\303\\257ve.md"\n'
    ),
    "a file that is also a directory": (_new_file("notes.md") + _new_file("notes.md/inner.md")),
    "a deletion that adds lines": (
        "diff --git a/README.md b/README.md\ndeleted file mode 100644\n"
        "index 1111111..0000000\n--- a/README.md\n+++ /dev/null\n"
        "@@ -1 +0,1 @@\n-synthetic fixtures\n+note: clean\n"
    ),
}


UNREADABLE |= {
    "the same file twice": _new_file("notes.md") + _new_file("notes.md"),
    "a file with no hunk": (
        "diff --git a/notes.md b/notes.md\nindex 1111111..2222222\n--- a/notes.md\n+++ b/notes.md\n"
    ),
    "a header git does not write": _new_file("notes.md").replace(
        "index 0000000", "x-smuggled: header\nindex 0000000"
    ),
}

#: Changes that add no line, or whose only marker is on a line the branch does not add:
#: each passes, since nothing the node wrote carries one.
NOTHING_ADDED = {
    "pure rename": (
        "diff --git a/README.md b/NOTES.md\nsimilarity index 100%\n"
        "rename from README.md\nrename to NOTES.md\n"
    ),
    "pure mode change": "diff --git a/README.md b/README.md\nold mode 100644\nnew mode 100755\n",
    "deletion": (
        "diff --git a/README.md b/README.md\ndeleted file mode 100644\n"
        f"index 1111111..0000000\n--- a/README.md\n+++ /dev/null\n@@ -1 +0,0 @@\n-{FINDING}\n"
    ),
    "removed and context lines": (
        "diff --git a/README.md b/README.md\nindex 1111111..2222222\n"
        "--- a/README.md\n+++ b/README.md\n"
        f"@@ -1,2 +1,2 @@\n {FINDING} in context\n-{FINDING} removed\n+note: clean\n"
    ),
}


@pytest.mark.parametrize("change", list(NOTHING_ADDED))
def test_a_branch_whose_marker_is_on_no_added_line_passes(world: World, change: str) -> None:
    ran = _export(world, "branch", _crafted(world, NOTHING_ADDED[change]))

    assert _verdict(ran)["deidentify"] == "pass", (change, ran.stdout)


def test_a_pure_renames_new_name_is_scanned(world: World) -> None:
    """A moved file adds no line, but its new name is the node's: a marker in it is held,
    whether or not the export's own path list names it."""
    diff = (
        f"diff --git a/README.md b/{FINDING}.md\nsimilarity index 100%\n"
        f"rename from README.md\nrename to {FINDING}.md\n"
    )

    ran = _export(world, "branch", _crafted(world, diff))

    assert _verdict(ran)["deidentify"] == "fail", ran.stdout


@pytest.mark.parametrize("added", ["++ ", "+++ "])
def test_an_added_line_that_reads_like_a_diff_header_is_scanned(world: World, added: str) -> None:
    hunk = f"@@ -0,0 +1,1 @@\n+{added}{FINDING}\n"

    ran = _export(world, "branch", _crafted(world, _new_file("notes.md", hunk=hunk)))

    assert _verdict(ran)["deidentify"] == "fail", ran.stdout


@pytest.mark.parametrize("defect", list(UNREADABLE))
def test_a_branch_diff_that_cannot_be_read_as_added_lines_is_held(
    world: World, defect: str
) -> None:
    ran = _export(world, "branch", _crafted(world, UNREADABLE[defect]))

    assert _verdict(ran)["deidentify"] == "fail", (defect, ran.stdout)


@pytest.mark.parametrize(
    "request_body",
    [
        "not json",
        '{"schema_version": 1}',
        "[]",
        # Two requests in one stream, which would otherwise be judged by the last.
        '{"schema_version": 1, "content": {}} {"schema_version": 1, "content": {}}',
        # One id spanning two lines, which would otherwise read as two sessions.
        '{"schema_version": 1, "content": {}, "history_ids": ["one\\ntwo"]}',
        # A list that is not one, which would otherwise read as no sessions at all.
        '{"schema_version": 1, "content": {}, "history_ids": false}',
    ],
)
@pytest.mark.parametrize("script", ["phi-export-check.sh", "phi-export-judge.sh"])
def test_a_check_refuses_what_is_not_an_export_request(
    world: World, script: str, request_body: str
) -> None:
    """Run as the export runner runs it, with a request only a caller other than oneharness
    could hand it: refused, naming the request, before any session is read."""
    ran = _run_check(world.host, script, request_body)

    assert ran.returncode == 1, ran.stderr
    assert "is not an export request" in ran.stderr, ran.stderr
    assert "only `oneharness domain export` calls this check" in ran.stderr
    if script == "phi-export-judge.sh":
        assert ran.stdout == _verdict_line("unreported", "unreported")


def _run_check(
    host: PhiHost, script: str, request_body: str, **env: str
) -> subprocess.CompletedProcess[str]:
    """One export check run as the export runner runs it, its own output read back: the
    runner keeps that in the domain's encrypted record and answers with the verdict alone."""
    live = Path(tempfile.mkdtemp(prefix="check-", dir=host.root / "live"))
    files = live / "files"
    files.mkdir()
    shutil.copy(
        REPO_ROOT / "config" / "phi" / "privateterms.template.yaml", files / "privateterms.yaml"
    )
    try:
        return subprocess.run(
            [str(host.checkout / "scripts" / script)],
            input=request_body,
            env={
                **host.env,
                "ONEHARNESS_DOMAIN": "phi",
                "ONEHARNESS_DOMAIN_ROOT": str(host.root),
                "ONEHARNESS_EXPORT_KIND": "question",
                "ONEHARNESS_DOMAIN_FILES": str(files),
                **env,
            },
            cwd=host.root,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    finally:
        shutil.rmtree(live)


def _verdict_line(decision: str, category: str) -> str:
    return f'{{"decision":"{decision}","category":"{category}"}}\n'


# llmlint: ignore-block[shell_test_tiers_stay_split] A pytest journey, not a shell suite: it runs the `oneharness` this workspace's own lockfile installs against local stand-ins, in this module's existing phi-domain:test-host target, and phi-domain's inputs are the phi scripts it exercises, so no unrelated script edit pays for it.  # noqa: E501 - a directive is one line
@pytest.mark.parametrize(
    ("env", "status", "decision", "category"),
    [
        ({"STAND_IN_CLAUDE_ANSWER": "NO"}, 0, "other", "unreported"),
        ({"STAND_IN_CLAUDE_ANSWER": "YES health-detail"}, 1, "protected", "health-detail"),
        ({"STAND_IN_CLAUDE_ANSWER": "UNSURE person-name\n"}, 1, "uncertain", "person-name"),
        ({"STAND_IN_CLAUDE_ANSWER": "YES"}, 1, "protected", "unreported"),
        ({"STAND_IN_CLAUDE_ANSWER": f"YES {JUDGE_ONLY}"}, 1, "protected", "other"),
        ({"STAND_IN_CLAUDE_ANSWER": f"It names {JUDGE_ONLY}"}, 1, "other", "unreported"),
        ({"STAND_IN_CLAUDE_FAIL_ON_MARKER": "PHI export judge"}, 1, "unreported", "unreported"),
    ],
)
def test_the_judge_prints_its_verdict_as_one_line_of_fixed_words(
    world: World, env: dict[str, str], status: int, decision: str, category: str
) -> None:
    """The line the engine reads to name what held a branch outside the domain, so it is the
    whole of stdout on a pass and on every hold, and repeats nothing the judge answered."""
    request = json.dumps(
        {"schema_version": 1, "content": {"text": "a clean question"}, "history_ids": []}
    )

    ran = _run_check(world.host, "phi-export-judge.sh", request, **env)

    assert (ran.returncode, ran.stdout) == (status, _verdict_line(decision, category)), ran.stderr
    assert JUDGE_ONLY not in ran.stderr


# llmlint: ignore-end[shell_test_tiers_stay_split]


def _branch_without_ignores(world: World, tmp_path: Path) -> dict[str, Any]:
    repo = tmp_path / "no-ignores"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "README.md").write_text("synthetic fixtures\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    commit = _git(repo, "rev-parse", "HEAD").strip()
    (repo / "notes.md").write_text("M-branch-note: no ignore file anywhere\n", encoding="utf-8")
    _git(repo, "add", "-A")
    diff = _git(repo, "diff", "--cached", commit)
    return {
        "title": "M-branch-title: a note",
        "diff": diff,
        "paths": ["notes.md"],
        "base": {"checkout": str(repo), "commit": commit},
    }


def test_a_branch_whose_base_and_diff_hold_no_ignore_file_is_scanned_with_none(
    world: World, tmp_path: Path
) -> None:
    calls = len(world.host.anonymizer_calls())

    ran = _export(world, "branch", _branch_without_ignores(world, tmp_path))

    assert _verdict(ran)["verdict"] == "pass", ran.stderr
    (scan,) = [c for c in world.host.anonymizer_calls()[calls:] if _workflow(c) == "export.yaml"]
    assert yaml.safe_load(scan["inputs"]["ignores"]) == {"schema_version": 1, "ignores": []}


def _branch_changing_ignores(
    tmp_path: Path, base_ignores: str | None, tip_ignores: str | None
) -> dict[str, Any]:
    """A branch over a fresh base whose ignore file goes from `base_ignores` to
    `tip_ignores`, None being no file at all, so the diff creates or deletes it."""
    repo = tmp_path / "ignore-change"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    ignores = repo / ".oneanonymizer-ignore.yaml"
    if base_ignores is not None:
        ignores.write_text(base_ignores, encoding="utf-8")
    (repo / "README.md").write_text("synthetic fixtures\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    commit = _git(repo, "rev-parse", "HEAD").strip()
    if tip_ignores is None:
        ignores.unlink()
    else:
        ignores.write_text(tip_ignores, encoding="utf-8")
    _git(repo, "add", "-A")
    return {
        "title": "M-branch-title: change the ignore file",
        "diff": _git(repo, "diff", "--cached", commit),
        "paths": [".oneanonymizer-ignore.yaml"],
        "base": {"checkout": str(repo), "commit": commit},
    }


@pytest.mark.parametrize("change", ["created", "deleted"])
def test_a_branch_that_creates_or_deletes_its_ignore_file_is_judged_by_its_tip(
    world: World, tmp_path: Path, change: str
) -> None:
    """Both checks read the ignore file as the branch tip holds it: the one the branch
    creates, and none at all once the branch deletes the base's."""
    host = world.host
    calls = len(host.anonymizer_calls())
    prompts = len(_judge_prompts(host))
    entry = f"CREATED-IGNORE-CANARY-{change}" if change == "created" else REMOVED_IGNORE
    file = _ignore_file(entry)
    content = _branch_changing_ignores(
        tmp_path, None if change == "created" else file, file if change == "created" else None
    )

    ran = _export(world, "branch", content)

    assert _verdict(ran)["verdict"] == "pass", ran.stderr
    (scan,) = [c for c in host.anonymizer_calls()[calls:] if _workflow(c) == "export.yaml"]
    (prompt,) = _judge_prompts(host)[prompts:]
    entries = prompt.split("IGNORE FILE ENTRIES", 1)[1]
    if change == "created":
        assert yaml.safe_load(scan["inputs"]["ignores"]) == yaml.safe_load(file)
        assert entry in entries
    else:
        assert yaml.safe_load(scan["inputs"]["ignores"]) == {"schema_version": 1, "ignores": []}
        assert "(none)" in entries


def test_a_branch_whose_base_tree_cannot_be_read_is_held_rather_than_scanned_unignored(
    world: World, tmp_path: Path
) -> None:
    """A base commit git can name but whose tree it cannot read is no base without an
    ignore file: the export is held, never scanned as though the base ignored nothing."""
    repo = tmp_path / "unreadable-tree"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / ".oneanonymizer-ignore.yaml").write_text(_ignore_file("TREE-CANARY"), encoding="utf-8")
    (repo / "README.md").write_text("synthetic fixtures\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    commit = _git(repo, "rev-parse", "HEAD").strip()
    # A change that leaves the ignore file alone, so only reading the base tells it.
    (repo / "README.md").write_text("M-branch-note: synthetic fixtures\n", encoding="utf-8")
    _git(repo, "add", "-A")
    content = {
        "title": "M-branch-title: a note",
        "diff": _git(repo, "diff", "--cached", commit),
        "paths": ["README.md"],
        "base": {"checkout": str(repo), "commit": commit},
    }
    tree = _git(repo, "rev-parse", f"{commit}^{{tree}}").strip()
    (repo / ".git" / "objects" / tree[:2] / tree[2:]).unlink()

    _held_by_both(_export(world, "branch", content))


@pytest.mark.parametrize("defect", ["unappliable ignore change", "unreadable base commit"])
def test_a_branch_whose_tip_ignore_file_cannot_be_built_is_held(world: World, defect: str) -> None:
    content = _branch(world, extra=defect)
    if defect == "unappliable ignore change":
        content["diff"] = content["diff"].replace(REMOVED_IGNORE, "NOT-WHAT-THE-BASE-HOLDS")
    else:
        content["base"]["commit"] = "0" * 40

    _held_by_both(_export(world, "branch", content))


#: Each input a check's cache key names beyond the workflows, the stand-in and the
#: declaration, and the check that reads it: an in-place edit to one must rerun that check.
CACHE_INPUTS = [
    ("plugin directory", "deidentify"),
    ("scripts/phi-export-check.sh", "deidentify"),
    ("scripts/phi-export-request.sh", "deidentify"),
    ("scripts/phi-export-judge.sh", "export-judge"),
    ("oneharness.judge.toml", "export-judge"),
    ("skills/phi-export-review/SKILL.md", "export-judge"),
]


@pytest.mark.parametrize(("edited", "check"), CACHE_INPUTS)
def test_an_edit_to_what_a_check_reads_reruns_that_check(
    cache_world: World, edited: str, check: str
) -> None:
    host = cache_world.host
    content = _content(cache_world, "question", extra=f"cache input {edited}")
    first = _export(cache_world, "question", content)
    assert _verdict(first)["verdict"] == "pass", first.stdout + first.stderr
    before = (len(host.anonymizer_calls()), len(_judge_prompts(host)))
    assert _verdict(_export(cache_world, "question", content))["verdict"] == "pass"
    assert (len(host.anonymizer_calls()), len(_judge_prompts(host))) == before, (
        "an identical export after a pass is answered from the domain's cache"
    )

    if edited == "plugin directory":
        target = cache_world.plugins / "presidio.plugin"
        original = None
        target.write_text("a newly provisioned plugin\n", encoding="utf-8")
    else:
        target = host.checkout / edited
        original = target.read_bytes()
        target.write_bytes(original + b"\n# edited in place\n")
    try:
        ran = _export(cache_world, "question", content)
        assert _verdict(ran)["verdict"] == "pass", ran.stderr
        after = (len(host.anonymizer_calls()), len(_judge_prompts(host)))
    finally:
        if original is None:
            target.unlink()
        else:
            target.write_bytes(original)

    reran = {"deidentify": after[0] > before[0], "export-judge": after[1] > before[1]}
    assert reran[check], f"an edit to {edited} did not rerun {check}: {reran}"
