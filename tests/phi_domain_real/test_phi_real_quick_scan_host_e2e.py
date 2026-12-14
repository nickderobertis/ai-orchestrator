"""A PHI worker's quick scan over a full-size diff, with this host's own plugins.

`scripts/phi-quick-scan.sh` (`$PHI_QUICK_SCAN`) is what a sealed worker runs before
every turn ends, so its wall clock is budgeted (`phi-quick-scan-seconds`). This journey
is the `test-host` target's alone: it installs nothing and sets no plugin directory of
its own, so the scan reaches the plugins `just bootstrap` installed where the path
helper's default names them — the canonical checkout onevcs resolves, read from this
host's registry — and it skips naming the missing plugins and directory where they are
absent. Inside a live area of a rendered `phi` domain it scans the workload the budget
states — 1,500 added lines across 25 files grown from `tests/phi_domain`'s synthetic
generator, a 40-value replacement map, a domain list of 50 terms and 20 patterns —
seeded with a street address, a record number and, reformatted, a real value of the map;
then the same diff made clean. It records the clean run's wall clock, and the
`oneanonymizer scan` share of it, for `tests/budget_telemetry.py`.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import statistics
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import budget_telemetry
import onevcs_state_snapshot
import pytest
from real_cli import ANONYMIZER, PLUGINS, REPO_ROOT

from phi_host import PhiHost, key_check_stub, provision, restore_declaration, store_declaration  # isort: skip - real_cli adds fixture helpers to sys.path first
from synthetic_words import FIRST, TYPES, identifier  # isort: skip - both after real_cli

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("phi-real-quick-scan"),
]

BUDGET = "phi-quick-scan-seconds"
FILES = 25
LINES_PER_FILE = 60
#: The generated fixtures' directory, which one reviewed ignore entry covers: every value
#: in it is drawn from the synthetic word lists.
FIXTURES = "tests/fixtures/synthetic"
#: The seeds, in a file the ignore does not cover: a street address and a record number
#: Presidio flags, and a real value of the map, reformatted, which the known values flag.
SEED_ADDRESS = "4821 Juniper Lane"
SEED_MRN = "MRN-48213377"
#: Surnames for the map's real names that `synthetic_words` never draws, so no generated
#: fixture repeats one.
INVENTED_SURNAMES = ("Vexhollow", "Quenby", "Ashgrove", "Oxcroft", "Marrowdale")

#: The timing wrapper put on `PATH` as `oneanonymizer`: it notes when the installed CLI
#: started and ended, by the shell's own clock, and passes its status through.
TIMER = """#!/usr/bin/env bash
started=$EPOCHREALTIME
"{anonymizer}" "$@"
status=$?
printf '%s %s\\n' "$started" "$EPOCHREALTIME" >>"{record}"
exit "$status"
"""

#: Opens a repository with a bare origin in the live area, commits the base, then commits
#: the generated diff on a branch; writes the map and the domain list. `$WORKLOAD` names the
#: directory of generated files to copy in.
PREPARE = r"""
set -e
L=$_ONEHARNESS_DOMAIN_LIVE
git init -q --bare "$L/origin.git"
mkdir -p "$L/work/repo" && cd "$L/work/repo"
git init -q -b main
git commit -q --allow-empty -m base
git remote add origin "$L/origin.git"
git push -q origin main
git checkout -q -b work
cp -R "$WORKLOAD/." .
git add -A
git commit -q -m "add the synthetic fixtures"
cp "$WORKLOAD_MAP" "$TMPDIR/phi-replacement-map.json"
cp "$WORKLOAD_DECLARATION" "$ONEHARNESS_DOMAIN_FILES/privateterms.yaml"
export ONEVCS_COMPARISON_REMOTE=origin ONEVCS_COMPARISON_BASE=main
"""

#: Runs the quick scan `$RUNS` times over the same diff, timed: the first run's findings,
#: then each run's status and clock. Later runs print nothing else, as the first did not
#: need to either.
SCAN = r"""
set +e
run=0
while [ "$run" -lt "$RUNS" ]; do
    run=$((run + 1))
    began=$(date +%s.%N)
    if [ "$run" -eq 1 ]; then "$PHI_QUICK_SCAN"; else "$PHI_QUICK_SCAN" >/dev/null; fi
    status=$?
    ended=$(date +%s.%N)
    echo "---quick-scan--- $status $began $ended"
done
"""
#: How many clean scans the budget's figure is the median of: one slow sample on this
#: shared host moves the median of three no further than the middle one.
CLEAN_RUNS = 3


@dataclass(frozen=True)
class Workload:
    directory: Path
    map: Path
    declaration: Path
    #: The map's real value the seeded diff repeats, reformatted.
    reformatted: str


@dataclass(frozen=True)
class Scanned:
    status: int
    #: The quick scan's wall clock, and the `oneanonymizer scan` share of it.
    seconds: float
    scan_seconds: float
    findings: list[str]


class TimedHost(NamedTuple):
    """The rendering, and the file its timing wrapper writes each scan's clock to."""

    host: PhiHost
    clock: Path


def _normalized(text: str) -> str:
    return "".join(character for character in text.lower() if character.isalnum())


def _workload(base: Path) -> Workload:
    """The budget's workload, every value from the synthetic generator."""
    rng = random.Random(1500)
    directory = base / "workload"
    fixtures = directory / FIXTURES
    fixtures.mkdir(parents=True)
    for index in range(FILES):
        lines = [f"# synthetic patients, file {index}", "patients:"]
        while len(lines) < LINES_PER_FILE:
            kind = TYPES[len(lines) % len(TYPES)]
            lines.append(f"  - {kind.lower()}: {identifier(kind, rng, len(lines) % 3)!r}")
        (fixtures / f"patients-{index:02d}.yaml").write_text("\n".join(lines) + "\n")
    (directory / ".oneanonymizer-ignore.yaml").write_text(
        "schema_version: 1\nignores:\n"
        f"  - pattern: '.*'\n    paths: ['{FIXTURES}/**']\n"
        "    reason: generated from the synthetic word lists, never a record\n"
    )
    generated = _normalized("".join(path.read_text() for path in fixtures.iterdir()))
    # Forty real values the worker replaced, none of them in the generated fixtures in any
    # spelling: a known value matches across case and punctuation, and no ignore silences
    # it. Names take surnames the word lists never draw.
    reals: dict[str, str] = {}
    source = random.Random(40)
    while len(reals) < 40:
        kind = TYPES[len(reals) % len(TYPES)]
        if kind == "PERSON":
            real = f"{source.choice(FIRST)} {source.choice(INVENTED_SURNAMES)}"
        else:
            real = identifier(kind, source, 0)
        if _normalized(real) not in generated and real not in reals:
            reals[real] = f"FAKE-{len(reals):02d}-EXAMPLE"
    mapping = base / "map.json"
    mapping.write_text(json.dumps(reals))
    first, last = next(name for name in reals if " " in name and "," not in name).split(" ", 1)
    declaration = base / "privateterms.yaml"
    declaration.write_text(
        "schema_version: 3\n"
        + "terms:\n"
        + "".join(f"  - 'Vellacourt Term {n:02d} Canary'\n" for n in range(50))
        + "patterns:\n"
        + "".join(f"  - '\\bZQX{n:02d}-\\d{{6}}\\b'\n" for n in range(20))
        + "public_patterns: []\n"
    )
    return Workload(directory, mapping, declaration, f"{last.upper()}, {first.upper()}")


def _host_plugins() -> Path:
    """The plugin directory the path helper's default names on this host, resolved from this
    checkout against the host's registry, as `just bootstrap` resolves it."""
    named = subprocess.run(
        [
            "bash",
            "-c",
            ". scripts/phi-sealed-env.sh && export_phi_plugins_dir && "
            'printf %s "$ONEANONYMIZER_PLUGINS_DATA_DIR"',
        ],
        cwd=REPO_ROOT,
        env=onevcs_state_snapshot.host_registry_environment(
            {k: v for k, v in os.environ.items() if not k.startswith("ONEANONYMIZER_")}
        ),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if named.returncode != 0:
        pytest.skip(
            "this host is not ready for the phi domain: its oneanonymizer plugins "
            f"{' and '.join(PLUGINS)} are unavailable because "
            "the path helper could not name this host's plugin directory; "
            "register this repository's canonical checkout and run `just bootstrap`:\n"
            + named.stderr
        )
    return Path(named.stdout)


@pytest.fixture(scope="module")
def host(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TimedHost]:
    base = tmp_path_factory.mktemp("phi-real-quick-scan")
    short = Path(tempfile.mkdtemp(prefix="phi.", dir="/tmp"))
    bin_dir = base / "timer-bin"
    bin_dir.mkdir()
    record = base / "scan-clock.txt"
    timer = bin_dir / "oneanonymizer-timed"
    timer.write_text(TIMER.format(anonymizer=ANONYMIZER, record=record))
    timer.chmod(0o755)
    try:
        with key_check_stub() as url:
            plugins = _host_plugins()
            provisioned = provision(base, short, url, anonymizer=timer, plugins=plugins)
            assert provisioned.env["ONEANONYMIZER_PLUGINS_DATA_DIR"] == str(plugins)
            # Through the path helper, as every scan reaches the directory: a bare check
            # inside the live area reads anonymizer-core's default under the routed XDG.
            # The directory is printed first, so a host not ready is told which it lacks.
            checked = provisioned.domain_exec(
                'bash -c \'. "$CHECKOUT/scripts/phi-sealed-env.sh" && '
                'export_phi_plugins_dir && printf "%s\\n" "$ONEANONYMIZER_PLUGINS_DATA_DIR" && '
                "oneanonymizer plugins check'",
                env={"CHECKOUT": str(provisioned.checkout)},
            )
            if checked.returncode != 0:
                directory = (checked.stdout.splitlines() or ["the helper's"])[0]
                pytest.skip(
                    "this host is not ready for the phi domain: its oneanonymizer plugins "
                    f"{' and '.join(PLUGINS)} are not installed in {directory}, the plugin "
                    "directory the path helper names; set the host up as docs/phi-domain.md "
                    "says and run `just bootstrap`, then run this journey again:\n"
                    + checked.stdout
                    + checked.stderr
                )
            stored = store_declaration(provisioned)
            assert stored.returncode == 0, stored.stderr
            yield TimedHost(provisioned, record)
    finally:
        shutil.rmtree(short, ignore_errors=True)


def _scan(
    host: PhiHost, workload: Workload, clean: bool, record: Path, runs: int = 1
) -> list[Scanned]:
    """`runs` quick scans of the workload in one live area, seeded unless `clean`."""
    seeds = (
        ""
        if clean
        else (
            f"printf '%s\\n' 'Seen at {SEED_ADDRESS} today.' 'Chart {SEED_MRN} reviewed.' "
            f"'Spoke with {workload.reformatted}.' >> notes.md\n"
        )
    )
    clocks = len(record.read_text().splitlines()) if record.exists() else 0
    ran = host.domain_exec(
        PREPARE + "printf 'handoff notes\\n' > notes.md\n" + seeds + SCAN,
        env={
            "WORKLOAD": str(workload.directory),
            "WORKLOAD_MAP": str(workload.map),
            "WORKLOAD_DECLARATION": str(workload.declaration),
            "RUNS": str(runs),
        },
    )
    restored = restore_declaration(host)
    assert restored.returncode == 0, restored.stderr
    assert ran.returncode == 0, ran.stderr
    findings, *_ = ran.stdout.split("---quick-scan---")
    tails = [line.split()[1:] for line in ran.stdout.splitlines() if line.startswith("---quick")]
    scans = record.read_text().splitlines()[clocks:]
    assert len(tails) == len(scans) == runs, (tails, scans)
    scanned = []
    for (status, began, ended), clock in zip(tails, scans, strict=True):
        scan_started, scan_ended = (float(stamp) for stamp in clock.split())
        scanned.append(
            Scanned(
                int(status),
                float(ended) - float(began),
                scan_ended - scan_started,
                findings.strip().splitlines(),
            )
        )
    return scanned


def test_the_quick_scan_flags_each_seed_by_its_detector_and_passes_the_diff_made_clean(
    host: TimedHost, tmp_path: Path
) -> None:
    phi_host, record = host
    workload = _workload(tmp_path)

    (seeded,) = _scan(phi_host, workload, clean=False, record=record)
    clean = _scan(phi_host, workload, clean=True, record=record, runs=CLEAN_RUNS)

    assert seeded.status == 1, seeded
    flagged = "\n".join(seeded.findings)
    assert any("presidio" in f and SEED_ADDRESS in f for f in seeded.findings), flagged
    assert any("presidio" in f and SEED_MRN in f for f in seeded.findings), flagged
    assert any("known-values" in f and workload.reformatted in f for f in seeded.findings), flagged
    assert "stanford" not in flagged
    assert all(run.status == 0 for run in clean), clean
    # The figure is the median of the clean runs, read by onebudgetspec; nothing here
    # asserts a time. The scan's own share, and each sample, are its breakdown.
    median = statistics.median(run.seconds for run in clean)
    scan_median = statistics.median(run.scan_seconds for run in clean)
    print(f"quick scan median {median:.3f}s, oneanonymizer scan median {scan_median:.3f}s")
    budget_telemetry.record(
        BUDGET,
        f"median of {CLEAN_RUNS} quick scans of the 1,500-line diff",
        median,
        unit="seconds",
    )
    budget_telemetry.record(
        BUDGET,
        "the oneanonymizer scan inside it, median",
        scan_median,
        unit="seconds",
        counted=False,
    )
    for index, run in enumerate(clean, start=1):
        budget_telemetry.record(
            BUDGET, f"quick scan sample {index}", run.seconds, unit="seconds", counted=False
        )
