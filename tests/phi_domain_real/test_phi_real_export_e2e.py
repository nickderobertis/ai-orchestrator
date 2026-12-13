"""The `phi` domain's export checks with the real detectors, through `oneharness domain export`.

`deidentify` (`scripts/phi-export-check.sh`) scans every export with the installed
`oneanonymizer`, both plugins provisioned once by the real `just bootstrap` plugin step
(`real_cli`), and the export judge answers through the stand-in Claude Code binary, its
Codex twin spent on a usage limit. The branch carries the kinds of fixture a PHI node
writes — YAML, an HL7 v2 message and a FHIR resource — each holding one seeded synthetic
identifier that only one detector catches; the question repeats a real value a sealed
session's replacement map named, reformatted, which no ignore may silence. Made clean, with
the map's fakes synced into the ignore file by the real `oneanonymizer ignores sync`, both
pass. Every value is synthetic, never real health data.
"""

# llmlint: ignore-file[e2e_not_mocked] Only the paid model is doubled, as this project's task requires: the export judge's turn reaches the stand-in Claude Code binary, its Codex twin spent on a usage limit so the Claude twin answers. The export runner, both checks' scripts, the domain store and oneanonymizer with its presidio and stanford plugins are the installed releases.  # noqa: E501 - a directive is one line

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

import pytest
import yaml
from real_cli import ANONYMIZER, provision_plugins, real_host

from phi_host import PhiHost, key_check_stub, sealed_session  # isort: skip - after real_cli

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("phi-real-export")]

#: The values a sealed session's anonymizer replaced, and the fakes it put in their place.
REAL_NAME = "Orlaith Quenby"
REAL_MRN = "MRN-55501234"
REAL_ADDRESS = "77 Bramble Court"
FAKE_NAME = "Ann Example"
FAKE_MRN = "MRN-EXAMPLE"
FAKE_ADDRESS = "100 Example Road"
MAP = {REAL_NAME: FAKE_NAME, REAL_MRN: FAKE_MRN, REAL_ADDRESS: FAKE_ADDRESS}
#: `REAL_NAME` as a question might repeat it.
REFORMATTED = "QUENBY, ORLAITH"

#: One seeded identifier per fixture kind, none of them a value the map names: a street
#: address only Presidio flags, a patient name in narrative text only the Stanford model
#: flags, and a record number.
SEED_ADDRESS = "4821 Juniper Lane"
SEED_PATIENT = "Kwame Fairbanks"
SEED_MRN = "MRN-48213377"
SEEDS = (SEED_ADDRESS, SEED_PATIENT, SEED_MRN)


@dataclass(frozen=True)
class World:
    host: PhiHost
    history_id: str
    repo: Path
    base_commit: str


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


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    provisioned = provision_plugins(tmp_path_factory.getbasetemp().parent / "phi-real-plugins")
    base = tmp_path_factory.mktemp("phi-real-export")
    short = Path(tempfile.mkdtemp(prefix="phi.", dir="/tmp"))
    try:
        with key_check_stub() as url:
            host, _ = real_host(base, short, url, provisioned.directory)
            tmpdir = base / "tmp"
            tmpdir.mkdir()
            # The judge's Codex twin is spent on a usage limit, so its Claude twin answers.
            host.env.update({"TMPDIR": str(tmpdir), "FAKE_CODEX_USAGE_LIMIT": "1"})
            answer = (
                f"read the source record: {REAL_NAME}, {REAL_MRN}, {REAL_ADDRESS}\n"
                f"PHI-REPLACEMENT-MAP {json.dumps(MAP)}\n"
                "replaced 3 values"
            )
            repo = base / "repo"
            repo.mkdir()
            _git(repo, "init", "-q", "-b", "main")
            (repo / "README.md").write_text("synthetic fixtures\n", encoding="utf-8")
            # A file long enough that moving it with a one-line edit still diffs as a rename.
            (repo / "GUIDE.md").write_text(
                "".join(f"Step {n}: regenerate the synthetic fixtures.\n" for n in range(20)),
                encoding="utf-8",
            )
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "base")
            yield World(
                host, sealed_session(host, answer), repo, _git(repo, "rev-parse", "HEAD").strip()
            )
    finally:
        shutil.rmtree(short, ignore_errors=True)


def _fixtures(name: str, mrn: str, address: str) -> dict[str, str]:
    """The three fixture files a PHI node writes: the YAML holds `address`, the HL7 v2
    message `mrn` and the FHIR resource's narrative `name`, one identifier each."""
    fhir = {
        "resourceType": "Patient",
        "id": "example",
        "text": {
            "status": "generated",
            "div": f"<div>{name} was admitted overnight and is resting comfortably.</div>",
        },
    }
    return {
        "tests/fixtures/patients.yaml": yaml.safe_dump(
            {"patients": [{"address": address, "note": "Follow-up visit; no acute distress."}]}
        ),
        "tests/fixtures/adt.hl7": (
            "MSH|^~\\&|SYNTH|FACILITY|RCV|RCV|||ADT^A01|SYNTHMSG|P|2.5\n"
            f"PID|1||{mrn}^^^SYNTH^MR||EXAMPLE^ANN\n"
        ),
        "tests/fixtures/patient.fhir.json": json.dumps(fhir, indent=2) + "\n",
    }


class BranchExport(TypedDict):
    """A branch export's content, in the shape the engine hands the domain's checks."""

    title: str
    diff: str
    paths: list[str]
    base: dict[str, str]


def _branch(
    world: World,
    files: dict[str, str | bytes],
    *,
    sync: bool = False,
    renames: dict[str, str] | None = None,
    title: str = "test: add synthetic patient fixtures",
) -> BranchExport:
    """A branch export adding `files` after moving each of `renames` (old to new path), and
    with `sync` the ignore file the real `oneanonymizer ignores sync` writes from the
    session's replacement map."""
    repo = world.repo
    _git(repo, "checkout", "-q", "--detach", world.base_commit)
    for old, new in (renames or {}).items():
        (repo / new).parent.mkdir(parents=True, exist_ok=True)
        _git(repo, "mv", old, new)
    for relative, content in files.items():
        (repo / relative).parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            (repo / relative).write_bytes(content)
        else:
            (repo / relative).write_text(content, encoding="utf-8")
    if sync:
        mapping = repo.parent / "phi-replacement-map.json"
        mapping.write_text(json.dumps(MAP), encoding="utf-8")
        synced = subprocess.run(
            [str(ANONYMIZER), "ignores", "sync", "--replacement-map", str(mapping)],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        assert synced.returncode == 0, synced.stderr
    _git(repo, "add", "-A")
    diff = _git(repo, "diff", "--cached", world.base_commit)
    paths = _git(repo, "diff", "--cached", "--name-only", world.base_commit).split()
    _git(repo, "reset", "-q", "--hard", world.base_commit)
    return {
        "title": title,
        "diff": diff,
        "paths": paths,
        "base": {"checkout": str(repo), "commit": world.base_commit},
    }


# llmlint: ignore[modern_domain_modeling] oneharness's export report, read for its verdicts; oneharness owns that schema.  # noqa: E501 - a directive is one line
def _verdicts(ran: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    report = json.loads(ran.stdout)
    return {"verdict": report["verdict"], **{c["name"]: c["verdict"] for c in report["checks"]}}


def _export(
    world: World, kind: str, content: BranchExport | dict[str, str]
) -> subprocess.CompletedProcess[str]:
    return world.host.export(kind, content, [world.history_id])


def _holds_no_value(ran: subprocess.CompletedProcess[str], *values: str) -> None:
    printed = ran.stdout + ran.stderr
    for value in values:
        assert value not in printed, value
        assert value.upper() not in printed.upper(), value


def test_a_branch_seeding_one_identifier_per_fixture_kind_is_held_by_deidentify(
    world: World,
) -> None:
    files = _fixtures(SEED_PATIENT, SEED_MRN, SEED_ADDRESS)
    assert SEED_ADDRESS in files["tests/fixtures/patients.yaml"]
    assert SEED_MRN in files["tests/fixtures/adt.hl7"]
    assert SEED_PATIENT in files["tests/fixtures/patient.fhir.json"]

    ran = _export(world, "branch", _branch(world, files))

    assert ran.returncode != 0, ran.stdout
    assert _verdicts(ran)["deidentify"] == "fail", ran.stdout
    _holds_no_value(ran, *SEEDS, *MAP)


def test_a_question_repeating_a_mapped_real_value_is_held_even_when_ignored(world: World) -> None:
    question = {"text": f"May I keep the fixture for {REFORMATTED}?", "about": "fixtures"}

    asked = _export(world, "question", question)
    # A branch whose ignore file names that value and a pattern matching it is held too:
    # a known value is immune to every ignore.
    ignores = yaml.safe_dump(
        {
            "schema_version": 1,
            "ignores": [
                {"value": REFORMATTED, "reason": "claimed synthetic"},
                {"pattern": "(?i)quenby", "reason": "claimed synthetic"},
            ],
        }
    )
    branched = _export(
        world,
        "branch",
        _branch(
            world,
            {".oneanonymizer-ignore.yaml": ignores, "notes.md": f"Reviewed {REFORMATTED}.\n"},
        ),
    )

    for ran in (asked, branched):
        assert ran.returncode != 0, ran.stdout
        assert _verdicts(ran)["deidentify"] == "fail", ran.stdout
        _holds_no_value(ran, REAL_NAME, REFORMATTED)


def test_the_same_exports_made_clean_with_the_maps_fakes_synced_pass(world: World) -> None:
    branch = _branch(world, _fixtures(FAKE_NAME, FAKE_MRN, FAKE_ADDRESS), sync=True)
    assert ".oneanonymizer-ignore.yaml" in branch["paths"]
    question = {"text": "May I keep the synthetic fixtures as they are?", "about": "fixtures"}

    for kind, content in (("branch", branch), ("question", question)):
        ran = _export(world, kind, content)
        assert ran.returncode == 0, (kind, ran.stdout, ran.stderr)
        assert _verdicts(ran) == {
            "verdict": "pass",
            "deidentify": "pass",
            "export-judge": "pass",
        }, (kind, ran.stdout, ran.stderr)
        _holds_no_value(ran, *MAP)


def _clean_fixtures() -> dict[str, str | bytes]:
    return dict(_fixtures(FAKE_NAME, FAKE_MRN, FAKE_ADDRESS))


def _held(world: World, content: BranchExport, *values: str) -> None:
    ran = _export(world, "branch", content)
    assert ran.returncode != 0, ran.stdout
    assert _verdicts(ran)["deidentify"] == "fail", ran.stdout
    _holds_no_value(ran, *values)


def test_a_file_named_after_a_source_record_value_is_held(world: World) -> None:
    """File names are scanned apart from the content, against the known values and the
    domain's list: a fixture named after a real value the map replaced is refused."""
    files = _clean_fixtures()
    files["tests/fixtures/orlaith-quenby.yaml"] = "note: Follow-up visit; no acute distress.\n"
    _held(world, _branch(world, files, sync=True), REAL_NAME)


def test_the_title_is_scanned_with_the_full_workflow(world: World) -> None:
    """The model alone flags a patient's name in free text, so a title carrying one is held
    only when the title is scanned with the export workflow, not the file-name one."""
    content = _branch(
        world, _clean_fixtures(), sync=True, title=f"test: add the fixture {SEED_PATIENT} needs"
    )
    _held(world, content, SEED_PATIENT)


def test_a_change_that_cannot_be_read_as_added_text_is_held(world: World) -> None:
    """A binary file, and a rename that also edits the file, cannot be scanned as added
    lines, so each holds the export rather than passing unscanned."""
    binary = _clean_fixtures()
    binary["tests/fixtures/scan.png"] = bytes(range(256)) * 4
    guide = "".join(f"Step {n}: regenerate the synthetic fixtures.\n" for n in range(20))
    renamed = _branch(
        world,
        {**_clean_fixtures(), "docs/GUIDE.md": guide + "Step 20: review them.\n"},
        sync=True,
        renames={"GUIDE.md": "docs/GUIDE.md"},
    )
    assert "rename from GUIDE.md" in renamed["diff"], renamed["diff"]
    for content in (_branch(world, binary, sync=True), renamed):
        _held(world, content)
