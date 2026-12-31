"""Each `deidentify` deadline covers every detector its export check runs in sequence.

oneharness holds an export whose check outlasts its `timeout_secs`, so a deadline shorter
than the detector limits the check can use holds a clean export only because the host was
slow. The sequence is read off what `scripts/phi-export-check.sh` really runs for each kind,
through `oneharness domain export` over a rendered domain (`phi_host`), and the workflows it
hands the scanner; every value here is synthetic.
"""

# llmlint: ignore-file[e2e_not_mocked] Only the paid model and oneanonymizer are doubled, each at its binary: a real detector cannot be made to take just under its limit, and tests/phi_domain_real/test_phi_real_export_e2e.py drives the same check with the installed CLI. oneharness, its export runner and its deadline are the installed release.  # noqa: E501 - a directive is one line
# llmlint: ignore-file[shell_test_tiers_stay_split] A file belongs to the project whose directory holds it, and phi-domain is the project the rule asks for: its inputs are the phi scripts, configs and tools its journeys drive through the installed oneharness, and its other modules run there the same way.  # noqa: E501 - a directive is one line

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import tomllib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NewType, TypedDict

import pytest
from phi_host import (
    REPO_ROOT,
    PhiHost,
    key_check_stub,
    provision,
    sealed_session,
    store_declaration,
)
from stand_in_oneanonymizer import detector_runs_in_sequence

pytestmark = pytest.mark.xdist_group("phi-export-deadline")

IDENTITIES = (REPO_ROOT / "oneharness.identities.toml").read_text(encoding="utf-8")
KINDS = tuple(tomllib.loads(IDENTITIES)["domains"]["phi"]["export"])

#: A `deidentify` entry's deadline and the sum its comment states.
DEADLINE = re.compile(
    r'^\[\[domains\.phi\.export\.(?P<kind>[\w-]+)\]\]\nname = "deidentify"\ncommand = .*\n'
    r"timeout_secs = (?P<deadline>\d+) # (?P<runs>\d+) detector runs x (?P<limit>\d+) s"
    r" \+ (?P<allowance>\d+) s allowance$",
    re.MULTILINE,
)

#: The scaled journey, in seconds. Three waits alone outlast a deadline one limit short, its
#: allowance included, so that export is stopped whatever the host adds; they fit inside
#: three limits, so the covering deadline keeps its whole allowance, the declared one, for
#: the other steps.
SCALED_LIMIT = 5
SCALED_ALLOWANCE = 4
SCALED_WAIT = 4.7


HistoryId = NewType("HistoryId", str)


class BaseCommit(TypedDict):
    checkout: str
    commit: str


class TextContent(TypedDict):
    text: str


class BranchContent(TypedDict):
    title: str
    diff: str
    paths: list[str]
    base: BaseCommit


class ExportRequest(TypedDict):
    content: TextContent | BranchContent
    history_ids: list[HistoryId]


@dataclass(frozen=True)
class World:
    host: PhiHost
    history_id: HistoryId
    base: BaseCommit


@dataclass(frozen=True)
class SlowExport:
    ran: subprocess.CompletedProcess[str]
    #: The scans that finished, as the stand-in recorded them.
    scans: list[dict[str, Any]]  # `Any` is `PhiHost.anonymizer_calls`' own record type


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    base = tmp_path_factory.mktemp("phi-deadline")
    short = Path(tempfile.mkdtemp(prefix="phi.", dir="/tmp"))
    try:
        with key_check_stub() as url:
            host = provision(base, short, url)
            stored = store_declaration(host)
            assert stored.returncode == 0, stored.stderr
            repo = base / "repo"
            for command in (
                ("init", "-q", "-b", "main", repo),
                ("-C", repo, "commit", "-q", "--allow-empty", "-m", "base"),
            ):
                made = host.run("git", *command)
                assert made.returncode == 0, made.stderr
            commit = host.run("git", "-C", repo, "rev-parse", "HEAD").stdout.strip()
            yield World(
                host=host,
                history_id=HistoryId(sealed_session(host, "read a synthetic fixture")),
                base={"checkout": str(repo), "commit": commit},
            )
    finally:
        shutil.rmtree(short, ignore_errors=True)


def _clean_content(world: World, kind: str, note: str) -> TextContent | BranchContent:
    if kind != "branch":
        return {"text": note}
    return {
        "title": note,
        "diff": (
            "diff --git a/notes.txt b/notes.txt\nnew file mode 100644\nindex 0000000..1111111\n"
            f"--- /dev/null\n+++ b/notes.txt\n@@ -0,0 +1 @@\n+{note}\n"
        ),
        "paths": ["notes.txt"],
        "base": world.base,
    }


def _verdicts(ran: subprocess.CompletedProcess[str]) -> dict[str, str]:
    report = json.loads(ran.stdout)
    return {check["name"]: check["verdict"] for check in report["checks"]}


def _detector_runs(scans: list[dict[str, Any]]) -> int:
    """The detector runs one export made in sequence: the script waits for each scan."""
    return sum(detector_runs_in_sequence(scan["inputs"]["workflow"]) for scan in scans)


@pytest.mark.parametrize("kind", KINDS)
def test_each_deadline_covers_every_detector_run_and_the_allowance(world: World, kind: str) -> None:
    (stated,) = [entry for entry in DEADLINE.finditer(IDENTITIES) if entry["kind"] == kind]
    before = len(world.host.anonymizer_calls())

    ran = world.host.export(
        kind, _clean_content(world, kind, f"a clean {kind}"), [world.history_id]
    )

    assert _verdicts(ran)["deidentify"] == "pass", ran.stderr
    scans = world.host.anonymizer_calls()[before:]
    runs = _detector_runs(scans)
    (limit,) = {
        int(scan["argv"][scan["argv"].index("--plugins-timeout-secs") + 1]) for scan in scans
    }
    assert (int(stated["runs"]), int(stated["limit"])) == (runs, limit)
    allowance = int(stated["allowance"])
    assert allowance > 0
    assert int(stated["deadline"]) >= runs * limit + allowance


# llmlint: ignore[test_tiers_split_by_project_not_by_marker, expensive_tests_stay_behind_their_own_edge] The two exports wait side by side, about 18 seconds on one of the target's four workers, for the scripts and config the rest of phi-domain already reruns on; a project of its own would repeat those inputs and skip nothing more.  # noqa: E501 - a directive is one line
def test_a_clean_slow_export_passes_only_under_a_deadline_covering_every_scan(
    world: World,
) -> None:
    host = world.host
    script = host.checkout / "scripts" / "phi-sealed-env.sh"
    script.write_text(
        re.sub(
            r"^PHI_PLUGIN_TIMEOUT_SECS=\d+$",
            f"PHI_PLUGIN_TIMEOUT_SECS={SCALED_LIMIT}",
            script.read_text(encoding="utf-8"),
            flags=re.MULTILINE,
        ),
        encoding="utf-8",
    )
    (stated,) = [entry for entry in DEADLINE.finditer(IDENTITIES) if entry["kind"] == "branch"]
    every_run = int(stated["runs"])
    covering = every_run * SCALED_LIMIT + int(stated["allowance"])
    one_run_short = (every_run - 1) * SCALED_LIMIT + SCALED_ALLOWANCE

    def export_under(deadline: int) -> SlowExport:
        rendered = host.identities.read_text(encoding="utf-8")
        config = host.checkout / f"oneharness.deadline-{deadline}.toml"
        record = host.records / f"oneanonymizer.deadline-{deadline}.jsonl"
        config.write_text(
            rendered.replace(
                stated[0],
                re.sub(r"timeout_secs = \d+", f"timeout_secs = {deadline}", stated[0]),
            ),
            encoding="utf-8",
        )
        request: ExportRequest = {
            "content": _clean_content(world, "branch", f"a slow branch under {deadline} s"),
            "history_ids": [world.history_id],
        }
        ran = host.run(
            *("oneharness", "domain", "export", "--domain", "phi", "--kind", "branch"),
            *("--input", "-", "--json", "--config", config),
            input=json.dumps(request),
            env={
                "STAND_IN_ONEANONYMIZER_DETECTOR_WAIT": str(SCALED_WAIT),
                "STAND_IN_ONEANONYMIZER_RECORD": str(record),
            },
        )
        return SlowExport(ran=ran, scans=host.anonymizer_calls(record))

    with ThreadPoolExecutor() as pool:
        covered, short = pool.map(export_under, (covering, one_run_short))

    assert _verdicts(covered.ran)["deidentify"] == "pass", covered.ran.stderr
    # `error` is the export runner's word for a check it stopped at its deadline.
    assert _verdicts(short.ran)["deidentify"] == "error", short.ran.stdout
    assert json.loads(short.ran.stdout)["verdict"] == "fail"
    # The time the passing export's detectors took by themselves, off the scans it made: one
    # limit fewer does not hold it, and the limits the declaration counts do.
    detecting = SCALED_WAIT * _detector_runs(covered.scans)
    assert one_run_short < detecting <= every_run * SCALED_LIMIT
    # No scan in either export overran its own limit.
    assert all(scan["status"] == 0 for scan in (*covered.scans, *short.scans))
