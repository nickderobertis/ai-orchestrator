"""Real session-setup journeys kept behind their own host-tool target."""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, TypeIs, get_args

import budget_telemetry
import pytest
from nx_workspace import copy_working_tree, pinned_nx_installation_problems
from offline_installs import NO_NETWORK
from waits import until

from orchestrator.root import REPO_ROOT

#: The variable session setup's last step reads its checkout list from, in place of the
#: tracked one. Named here so a run of the real setup provisions the stand-ins below and
#: never this host's registered siblings — the one thing a journey may not do to them.
REGISTERED_CHECKOUTS_OVERRIDE = "ORCHESTRATOR_REPOS_BOOTSTRAP_CHECKOUTS"
#: The file a held stand-in's bootstrap waits for before it finishes, named through this
#: variable, which the detached job inherits from the session setup that started it.
RELEASE_VARIABLE = "STAND_IN_RELEASE"
#: How long a held stand-in's bootstrap waits for its release: longer than the three
#: session starts it has to outlast, and bounded so a journey that never releases it
#: leaves nothing running for long.
HELD_BOOTSTRAP_SECONDS = 600
#: Every status a job's state records, as the script writes it;
#: `tests/release_pins/test_repos_bootstrap_docs.py` holds this to the script's own vocabulary.
JobStatus = Literal["running", "done", "failed", "stale"]
JOB_ENDINGS: frozenset[JobStatus] = frozenset({"done", "failed", "stale"})


def _is_job_status(value: str) -> TypeIs[JobStatus]:
    return value in get_args(JobStatus)


@dataclass(frozen=True)
class JobState:
    """What one checkout's `state` file records: how its job stands, and its process."""

    status: JobStatus | None = None
    pid: int | None = None
    exit: int | None = None

    @classmethod
    def read(cls, memo_dir: Path) -> JobState:
        state = memo_dir / "state"
        if not state.exists():
            return cls()
        fields = dict(
            row.split(" ", 1) for row in state.read_text(encoding="utf-8").splitlines() if row
        )
        status = fields.get("status")
        assert status is None or _is_job_status(status), fields
        return cls(
            status=status,
            pid=int(fields["pid"]) if "pid" in fields else None,
            exit=int(fields["exit"]) if "exit" in fields else None,
        )

    @property
    def ended(self) -> bool:
        return self.status in JOB_ENDINGS

    @property
    def alive(self) -> bool:
        """Whether the process the job recorded of itself still exists: a read, not a signal."""
        return self.pid is not None and Path(f"/proc/{self.pid}").exists()

    @property
    def stopped(self) -> bool:
        """Whether nothing is left running for this state, however it ended.

        Every job records its process before it bootstraps, so a state with no `pid` is
        one whose job has not yet begun — unless it has ended, when no job wrote it.
        """
        if self.pid is None:
            return self.ended
        return not self.alive


def _stand_in(root: Path, *, marks: Path, body: str = "") -> Path:
    """A real checkout whose `just bootstrap` leaves a mark and then runs `body`."""
    root.mkdir()
    (root / "justfile").write_text(
        f'bootstrap:\n    @echo "{root.name}" >> "{marks}"\n{body}',
        encoding="utf-8",
    )
    subprocess.run(
        ["git", "init", "-q", "--initial-branch", "main"], cwd=root, check=True, capture_output=True
    )
    _commit(root, "seed")
    return root


def _commit(root: Path, subject: str) -> None:
    for command in (
        ["git", "add", "-A"],
        [
            "git",
            "-c",
            "user.name=Journey",
            "-c",
            "user.email=j@example.invalid",
            "commit",
            "-q",
            "-m",
            subject,
        ],
    ):
        subprocess.run(command, cwd=root, check=True, capture_output=True)


def _held_body() -> str:
    return (
        f"    @for _ in $(seq 1 {HELD_BOOTSTRAP_SECONDS * 10}); do"
        f' [ -f "${RELEASE_VARIABLE}" ] && break; sleep 0.1; done\n'
    )


@dataclass(frozen=True)
class ReportLine:
    """One checkout's line of the recipe's report: what happened to it, and its log."""

    outcome: str
    text: str
    log: Path | None

    @classmethod
    def of(cls, stderr: str, checkout: Path) -> ReportLine:
        """The one line naming `checkout`, which has to be there exactly once."""
        lines = [line for line in stderr.splitlines() if str(checkout) in line.split()]
        assert len(lines) == 1, stderr
        text = lines[0].strip()
        _, _, log = text.partition("(log: ")
        return cls(outcome=text.split()[0], text=text, log=Path(log.rstrip(")")) if log else None)

    @property
    def memo_dir(self) -> Path:
        assert self.log is not None, self.text
        return self.log.parent


def _await_ending(memo_dir: Path) -> JobState:
    """Wait on the sentinel a job writes — the ending in its state — and return it."""
    until(
        f"the job for {memo_dir.name} to record how it ended",
        lambda: JobState.read(memo_dir).ended,
        seconds=60,
        state=lambda: f"state {JobState.read(memo_dir)}",
    )
    return JobState.read(memo_dir)


def _await_stopped(memo_dir: Path) -> None:
    """Wait until the job for `memo_dir` has ended, or its recorded process is gone."""
    until(
        f"the job for {memo_dir.name} to stop",
        lambda: JobState.read(memo_dir).stopped,
        seconds=60,
        state=lambda: f"state {JobState.read(memo_dir)}",
    )


def _await_mark(marks: Path, name: str) -> None:
    """Wait until the stand-in `name`'s bootstrap has left its mark."""
    until(
        f"the job for {name} to be inside its bootstrap",
        lambda: name in _marks(marks),
        seconds=30,
        state=lambda: f"marks {_marks(marks)}",
    )


#: The line a session start that launched the host sweep prints, naming the job's own
#: pid: `started job <pid>`, or `started again as job <pid>` after a failed one.
HOST_SWEEP_JOB = re.compile(r"^host-sweep: .*\bstarted (?:again as )?job (\d+)\b", re.MULTILINE)
#: How long the host sweep a start launched may take over this journey's sandboxed state:
#: seconds of real work, bounded far above it.
HOST_SWEEP_SECONDS = 120


def _host_sweep_jobs(stderr: str) -> list[int]:
    """The pid of every host sweep job a session start's output says it launched."""
    return [int(pid) for pid in HOST_SWEEP_JOB.findall(stderr)]


def _await_host_sweeps(jobs: list[int]) -> None:
    """Wait until every host sweep job this journey's starts launched has exited.

    Session setup returns while its job still runs, by design, so the journey waits it
    out by reading the process table for exactly the pids those starts printed. Only a
    job that outlives the bound is signalled — that pid and no other — and the journey
    then fails naming it.
    """

    def alive() -> list[int]:
        return [pid for pid in jobs if Path(f"/proc/{pid}").exists()]

    try:
        until(
            "the host sweep jobs this journey started to exit",
            lambda: not alive(),
            seconds=HOST_SWEEP_SECONDS,
            state=lambda: f"still running: {alive()}",
        )
    finally:
        for pid in alive():
            os.kill(pid, signal.SIGTERM)


def _marks(marks: Path) -> list[str]:
    return sorted(marks.read_text(encoding="utf-8").split()) if marks.exists() else []


#: One line of the timing record `scripts/setup-record.sh` writes: the fields every writer
#: opens with, then the event's own `key=value` words.
RECORD_LINE = re.compile(
    r"^(?P<time>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z) pid=(?P<pid>\d+)"
    r" entry=(?P<entry>\S+) session=(?P<session>\S+) checkout=(?P<checkout>.+?)"
    r" event=(?P<event>\S+)(?: (?P<rest>.*))?$"
)
#: Every step a full session start records, in the order it runs them.
SESSION_STEPS = (
    "ensure_just",
    "install_project_dependencies",
    "create_plan_root",
    "host_sweep",
    "install_bun",
    "install_workspace_dependencies",
    "ensure_codex",
    "ensure_codex_gate",
    "persist_session_env",
    "verify_onejudge",
    "verify_oneharness",
    "verify_published_tools",
    "warm_schema_cache",
    "report_npm_tools",
    "verify_bun",
    "repos_bootstrap",
)
#: The session the stdin the journeys hand setup names, as Claude Code's hook writes it.
HOOK_SESSION = "8d2e-journey-session"


def _hook_input(source: str) -> str:
    return (
        f'{{"session_id":"{HOOK_SESSION}","transcript_path":"/x.jsonl","cwd":"/x",'
        f'"hook_event_name":"SessionStart","source":"{source}"}}'
    )


def _stamp(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)


@dataclass(frozen=True)
class RecordLine:
    """One parsed line of the timing record."""

    time: datetime
    pid: int
    entry: str
    session: str
    checkout: str
    event: str
    values: dict[str, str]

    @classmethod
    def parse(cls, text: str) -> RecordLine:
        match = RECORD_LINE.match(text)
        assert match is not None, f"not a whole record line: {text!r}"
        words = (match.group("rest") or "").split(" ")
        values = {}
        for index, word in enumerate(words):
            key, _, value = word.partition("=")
            if key == "line":
                values[key] = " ".join([value, *words[index + 1 :]])
                break
            values[key] = value
        return cls(
            time=_stamp(match.group("time")),
            pid=int(match.group("pid")),
            entry=match.group("entry"),
            session=match.group("session"),
            checkout=match.group("checkout"),
            event=match.group("event"),
            values=values,
        )


def _record(cache: Path) -> list[RecordLine]:
    """The timing record under the cache home ``cache``, line by line."""
    path = cache / "ai-orchestrator" / "session-setup" / "timing.log"
    if not path.exists():
        return []
    return [RecordLine.parse(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _job_lines(cache: Path, entry: str, checkout: Path) -> list[RecordLine]:
    """The lines the detached `entry` job working on ``checkout`` wrote."""
    return [
        line
        for line in _record(cache)
        if line.entry == entry and Path(line.checkout).resolve() == checkout.resolve()
    ]


@dataclass(frozen=True)
class FirstSetup:
    """The copy of this checkout session setup provisioned, and what that first run said."""

    root: Path
    started: subprocess.CompletedProcess[str]
    cache: Path
    environment: dict[str, str]
    sibling: Path
    sibling_memo: Path


#: Every way a caller points uv at an environment, dropped so the setup syncs the copy's own.
PROVIDED_ENVIRONMENT = ("UV_NO_SYNC", "UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV")


@pytest.fixture(scope="module")
def first_setup(tmp_path_factory: pytest.TempPathFactory) -> FirstSetup:
    """A copy of this checkout's tracked files with no toolchain, provisioned by real setup.

    The copy carries what a fresh worktree carries — what git would commit, and no
    `.venv` or `node_modules` — and the real `scripts/session-setup.sh` is the only thing
    that provisions it, as it is the only thing that provisions a worktree. It keeps this
    host's home, so the Bun and uv caches it installs from are the host's, and names its
    own state and an empty sibling list, so it neither reaches this host's registered
    checkouts nor sweeps this host's state, and installs offline, from those caches alone.
    One per module: the toolchain is the cost.
    """
    base = tmp_path_factory.mktemp("setup-root")
    root = base / "checkout"
    root.mkdir()
    copy_working_tree(root)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, capture_output=True)
    assert not (root / ".venv").exists() and not (root / "node_modules").exists()
    # One quick stand-in sibling, so the first start's sibling bootstrap job is a real one
    # whose lines the timing record holds.
    sibling = _stand_in(base / "quick-sibling", marks=base / "marks")
    listing = base / "checkouts"
    listing.write_text(f"{sibling}\n", encoding="utf-8")
    for directory in ("oneagentgraph-state", "tmp"):
        (base / directory).mkdir()
    environment = {
        **{name: value for name, value in os.environ.items() if name not in PROVIDED_ENVIRONMENT},
        **NO_NETWORK,
        REGISTERED_CHECKOUTS_OVERRIDE: str(listing),
        "XDG_CACHE_HOME": str(base / "cache"),
        "ONEVCS_HOME": str(base / "onevcs-home"),
        "ONEAGENTGRAPH_STATE_DIR": str(base / "oneagentgraph-state"),
        "TMPDIR": str(base / "tmp"),
        **_private_tool_directories(base),
    }
    sweeps: list[int] = []
    try:
        # Driven as Claude Code's SessionStart hook drives it: the hook's JSON on stdin.
        started = subprocess.run(
            ["bash", str(root / "scripts" / "session-setup.sh")],
            cwd=root,
            input=_hook_input("startup"),
            text=True,
            capture_output=True,
            check=False,
            env=environment,
        )
        sweeps.extend(_host_sweep_jobs(started.stderr))
    finally:
        _await_host_sweeps(sweeps)
    memo = ReportLine.of(started.stderr, sibling).memo_dir
    _await_ending(memo)
    return FirstSetup(
        root=root,
        started=started,
        cache=base / "cache",
        environment=environment,
        sibling=sibling,
        sibling_memo=memo,
    )


@pytest.fixture(scope="module")
def setup_root(first_setup: FirstSetup) -> Path:
    """The provisioned copy every later journey sets up again, as a later session would."""
    assert first_setup.started.returncode == 0, first_setup.started.stderr
    return first_setup.root


def test_session_setup_provisions_a_checkout_that_arrives_with_no_toolchain(
    first_setup: FirstSetup,
) -> None:
    """Setup is what provisions a worktree: both environments, from nothing, at the pins.

    Nothing else installs: `scripts/nx.sh` no longer heals a missing `node_modules`, so a
    setup that synced `.venv` alone would leave a fresh worktree unable to run any target.
    """
    started = first_setup.started
    root = first_setup.root

    assert started.returncode == 0, started.stdout + started.stderr
    assert (root / ".venv" / "bin" / "python").is_file()
    problems = pinned_nx_installation_problems(root)
    assert not problems, problems


#: The lines each detached start prints: the sweep's one line, and the sibling recipe's
#: memo line, one report row per listed checkout, and its summary.
DETACHED_START_LINE = {
    "host_sweep": re.compile(r"^host-sweep: "),
    "repos_bootstrap": re.compile(
        r"^(repos-bootstrap: |  (started|running|stale|unchanged|skip|refused|failed) )"
    ),
}


def _found_lines(stderr: str, step: str) -> list[str]:
    """The lines of ``stderr`` the detached start ``step`` printed."""
    return [line for line in stderr.splitlines() if DETACHED_START_LINE[step].match(line)]


def test_the_first_start_leaves_its_whole_timing_record_and_its_jobs(
    first_setup: FirstSetup,
) -> None:
    """The hook-driven start's own lines are, in order, its begin, every step, what its two
    detached starts printed, and its end; and the jobs it started each leave a `job-start`
    naming it as their parent and a `job-end` with the exit their own state records."""
    started = first_setup.started
    assert started.returncode == 0, started.stderr
    lines = _record(first_setup.cache)
    setup_pid = lines[0].pid
    own = [line for line in lines if line.pid == setup_pid]

    begin, end = own[0], own[-1]
    assert begin.event == "begin" and end.event == "end", own
    assert (begin.entry, begin.session, begin.values["source"]) == (
        "session-start",
        HOOK_SESSION,
        "startup",
    )
    assert {(line.entry, line.session) for line in own} == {("session-start", HOOK_SESSION)}
    assert Path(begin.checkout) == first_setup.root
    assert re.fullmatch(r"\d+\.\d+,\d+\.\d+,\d+\.\d+", begin.values["load"]), begin
    steps = [line for line in own if line.event == "step"]
    assert [line.values["step"] for line in steps] == list(SESSION_STEPS)
    for line in steps:
        assert begin.time <= _stamp(line.values["started"]) <= end.time, line
        assert float(line.values["seconds"]) >= 0, line
        assert re.fullmatch(r"\d+|skipped", line.values["status"]), line
    for step in ("host_sweep", "repos_bootstrap"):
        recorded = [
            line.values["line"]
            for line in own
            if line.event == "found" and line.values["step"] == step
        ]
        assert recorded, (step, own)
        assert recorded == _found_lines(started.stderr, step), (step, started.stderr)
    assert own.index(end) == len(own) - 1
    assert end.values["exit"] == str(started.returncode)
    assert end.values["slowest"] in SESSION_STEPS

    # The host sweep it started, and its stand-in sibling's bootstrap, each in the record.
    sweep_job = _host_sweep_jobs(started.stderr)[0]
    sweep = [line for line in lines if line.pid == sweep_job]
    assert [line.event for line in sweep] == ["job-start", "job-end"], sweep
    assert sweep[0].entry == "host-sweep" and sweep[0].values["parent"] == str(setup_pid)
    completed = dict(
        row.split(" ", 1)
        for row in (first_setup.cache / "ai-orchestrator" / "sweep" / "completed")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    assert sweep[1].values["exit"] == completed["exit"]
    sibling = _job_lines(first_setup.cache, "repos-bootstrap", first_setup.sibling)
    assert [line.event for line in sibling] == ["job-start", "job-end"], sibling
    assert sibling[0].values["parent"] == str(setup_pid)
    state = JobState.read(first_setup.sibling_memo)
    assert state.status == "done"
    assert sibling[0].pid == state.pid
    assert sibling[1].values["exit"] == str(state.exit)


def _private_tool_directories(root: Path) -> dict[str, str]:
    """Where a `uv tool install` a journey's setup runs lands: under ``root``, its own."""
    return {
        "UV_TOOL_DIR": str(root / "uv-tools"),
        "UV_TOOL_BIN_DIR": str(root / "uv-tool-bin"),
    }


def _uv_tool_dir(environment: dict[str, str], *flags: str) -> Path:
    """Where `uv` itself says a tool lands, asked in ``environment``."""
    answered = subprocess.run(
        ["uv", "tool", "dir", *flags],
        env=environment,
        text=True,
        capture_output=True,
        check=True,
    )
    return Path(answered.stdout.strip())


def test_session_setup_keeps_the_locked_plan_store_and_plan_root_in_force(
    tmp_path: Path, setup_root: Path
) -> None:
    """The real setup verifies the locked CLI, ensures the plan root, and detaches the siblings.

    Its own exit status stays the one its toolchain earned whatever the sibling jobs do.
    """
    plans = setup_root / ".plans"
    marks = tmp_path / "marks"
    release = tmp_path / "release"
    held = _stand_in(tmp_path / "held-sibling", marks=marks, body=_held_body())
    moving = _stand_in(tmp_path / "moving-sibling", marks=marks, body=_held_body())
    failing = _stand_in(
        tmp_path / "failing-sibling",
        marks=marks,
        body='    @echo "no cargo-deny here" >&2\n    @exit 3\n',
    )
    listing = tmp_path / "checkouts"
    listing.write_text(
        f"{held}\n{moving}\n{failing}\n{tmp_path / 'absent-sibling'}\n", encoding="utf-8"
    )
    cache = tmp_path / "cache"
    scratch = tmp_path / "tmp"
    scratch.mkdir()
    graph_state = tmp_path / "oneagentgraph-state"
    graph_state.mkdir()
    sweeps: list[int] = []
    tools = _private_tool_directories(tmp_path)
    environment = {
        **os.environ,
        REGISTERED_CHECKOUTS_OVERRIDE: str(listing),
        RELEASE_VARIABLE: str(release),
        "XDG_CACHE_HOME": str(cache),
        # A registry of the journey's own: it registers its stand-ins through the
        # checkout list above and nothing in onevcs, so setup's workspace sweep has
        # no identity to walk. The suite's copy of this host's registry names every
        # real checkout, and sweeping their origins outlasts the held job's release.
        "ONEVCS_HOME": str(tmp_path / "onevcs-home"),
        # The families the sweep's second verb judges, the journey's own for the
        # same reason: its detached job would otherwise reclaim this host's real
        # oneagentgraph runs and scratch.
        "ONEAGENTGRAPH_STATE_DIR": str(graph_state),
        "TMPDIR": str(scratch),
        # This journey keeps the real home, so any `uv tool install` setup makes lands in
        # tool directories of its own rather than the ones this host's sessions share.
        **tools,
    }

    def session_start() -> subprocess.CompletedProcess[str]:
        started = subprocess.run(
            ["bash", str(setup_root / "scripts" / "session-setup.sh")],
            cwd=setup_root,
            text=True,
            capture_output=True,
            check=False,
            env=environment,
        )
        sweeps.extend(_host_sweep_jobs(started.stderr))
        return started

    try:
        first = session_start()

        assert first.returncode == 0, first.stdout + first.stderr
        adopted = (REPO_ROOT / "config" / "onetaskgraph.version").read_text().strip()
        located = setup_root / "node_modules" / ".bin" / "onetaskgraph"
        assert f"ready (onetaskgraph: {adopted} at {located})" in first.stderr
        assert (plans / "tasks").is_dir()
        assert (plans / "projects").is_dir()
        assert (setup_root / ".follow-ups" / "runs").is_dir()

        # Each stand-in's job was started and the absent one skipped the way the
        # registration recipe skips it; the setup returned with the held jobs still
        # inside their bootstraps, holding no memo that claims they finished.
        memo = {}
        for stand_in in (held, moving, failing):
            line = ReportLine.of(first.stderr, stand_in)
            assert line.outcome == "started", line
            memo[stand_in] = line.memo_dir
        assert ReportLine.of(first.stderr, tmp_path / "absent-sibling").outcome == "skip"
        assert "3 started, 0 running, 0 stale, 0 unchanged, 1 skipped, 0 refused, 0 failed" in (
            first.stderr
        )
        for stand_in in (held, moving):
            _await_mark(marks, stand_in.name)
            state = JobState.read(memo[stand_in])
            assert state.status == "running", state
            assert state.alive, state
            assert not (memo[stand_in] / "stamp").exists()
        # From here the held job is inside its bootstrap, until the journey releases it.
        inside = datetime.now(UTC)
        assert _await_ending(memo[failing]).status == "failed"

        (moving / "README").write_text("moved under a running job\n", encoding="utf-8")
        _commit(moving, "move HEAD under the job")

        second = session_start()

        assert second.returncode == 0, second.stdout + second.stderr
        assert ReportLine.of(second.stderr, held).outcome == "running"
        # The start made while the held job ran names it live, by the pid its state records.
        held_pid = JobState.read(memo[held]).pid
        begins = [line for line in _record(cache) if line.event == "begin"]
        assert len(begins) == 2, begins
        live = begins[1].values["live"].split(",")
        assert f"repos-bootstrap:{held.resolve()}:{held_pid}" in live, begins[1]
        held_start = _job_lines(cache, "repos-bootstrap", held)
        assert [(line.pid, line.event) for line in held_start] == [(held_pid, "job-start")]
        stale = ReportLine.of(second.stderr, moving)
        assert stale.outcome == "stale" and "still running" in stale.text, stale
        failed = ReportLine.of(second.stderr, failing)
        assert failed.outcome == "failed" and "exit 3; started again" in failed.text, failed
        assert failed.log is not None
        assert "no cargo-deny here" in failed.log.read_text(encoding="utf-8")
        assert (
            "session-setup: a registered sibling checkout's bootstrap failed or was refused"
            in second.stderr
        )
        # The failed one was started again; neither held checkout was, while its lock
        # was held.
        assert _await_ending(memo[failing]).status == "failed"
        assert _marks(marks) == sorted([held.name, moving.name, failing.name, failing.name])

        released = datetime.now(UTC)
        release.write_text("", encoding="utf-8")
        assert _await_ending(memo[held]).status == "done"
        assert (memo[held] / "stamp").exists()
        # The moved checkout's job succeeded at a tree it no longer is: never trusted.
        assert _await_ending(memo[moving]).status == "stale"
        assert not (memo[moving] / "stamp").exists()

        third = session_start()

        assert third.returncode == 0, third.stdout + third.stderr
        complete = ReportLine.of(third.stderr, held)
        assert complete.outcome == "unchanged" and "completed" in complete.text, complete
        assert ReportLine.of(third.stderr, moving).outcome == "stale"
        assert _marks(marks).count(held.name) == 1
        # Every later start appended to the record: the held job's `job-start` is still
        # there beside its `job-end`, and the two bracket the time it was held.
        held_lines = _job_lines(cache, "repos-bootstrap", held)
        assert [(line.pid, line.event) for line in held_lines] == [
            (held_pid, "job-start"),
            (held_pid, "job-end"),
        ], held_lines
        assert held_lines[0] == held_start[0]
        assert held_lines[0].time <= inside
        assert held_lines[1].time >= released.replace(
            microsecond=released.microsecond // 1000 * 1000
        )
        assert float(held_lines[1].values["seconds"]) >= (released - inside).total_seconds()
        assert held_lines[1].values["exit"] == str(JobState.read(memo[held]).exit) == "0"

        # The host sweep the first start launched ran inside this journey's sandbox: its
        # second verb judged the journey's own state root and never this host's.
        assert sweeps, first.stderr
        _await_host_sweeps(sweeps)
        swept = (cache / "ai-orchestrator" / "sweep" / "sweep.log").read_text(encoding="utf-8")
        assert f'examined family "runs" at {graph_state} ' in swept, swept
        assert f'examined family "temp" at {scratch} ' in swept, swept
        assert str(Path.home() / ".local" / "state" / "oneagentgraph") not in swept, swept
    finally:
        release.write_text("", encoding="utf-8")
        for memo_dir in (state.parent for state in cache.rglob("state")):
            _await_stopped(memo_dir)
        _await_host_sweeps(sweeps)


def _path_lacking(shims: Path, *missing: str) -> str:
    """This process's PATH with no ``missing`` tool on it and every other tool kept.

    A directory holding one of them is dropped, and every other executable it held is
    linked into ``shims``, searched last, so the session keeps it: on this host `uv`
    shares a directory with `codex`, whose absence setup would answer with a real npm
    install.
    """
    shims.mkdir()
    kept: list[str] = []
    for directory in filter(None, os.environ["PATH"].split(os.pathsep)):
        held = Path(directory)
        if not any((held / tool).exists() for tool in missing):
            kept.append(directory)
            continue
        for entry in sorted(held.iterdir()) if held.is_dir() else ():
            # A link names its shim even when its target is gone, so a directory PATH
            # repeats keeps the first entry for every name rather than linking it twice.
            shim = shims / entry.name
            if entry.name not in missing and not (shim.is_symlink() or shim.exists()):
                shim.symlink_to(entry)
    # Last, so a tool a kept directory provides is still found there first, as it was.
    return os.pathsep.join([*kept, str(shims)])


def test_a_repeated_path_directory_holding_a_dangling_link_keeps_its_first_shim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A PATH naming a dropped directory twice, which holds a link to nothing, still reduces.

    Hosts carry stale interpreter links in a tool directory and repeat it on PATH; the
    second visit found the first visit's shim to that link and, reading it as absent
    because its target is, linked the same name again and crashed the fixture. The PATH
    is built here alone, so nothing on this host's own can hide that.
    """
    kept = tmp_path / "kept"
    first = tmp_path / "first"
    second = tmp_path / "second"
    for directory, tools in (
        (kept, ("git",)),
        (first, ("codex", "uv")),
        (second, ("codex", "ruff")),
    ):
        directory.mkdir()
        for tool in tools:
            (directory / tool).write_text("#!/bin/sh\n", encoding="utf-8")
            (directory / tool).chmod(0o755)
    (first / "python3.14").symlink_to(tmp_path / "gone" / "python3.14")
    (second / "python3.14").symlink_to(tmp_path / "also-gone" / "python3.14")
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, (kept, first, first, second))))

    reduced = _path_lacking(tmp_path / "shims", "codex")

    shims = tmp_path / "shims"
    assert reduced.split(os.pathsep) == [str(kept), str(shims)], reduced
    assert (shims / "python3.14").readlink() == first / "python3.14"
    assert shutil.which("codex", path=reduced) is None
    for tool, home in (("git", kept), ("uv", first), ("ruff", second)):
        found = shutil.which(tool, path=reduced)
        assert found is not None, tool
        assert Path(found).resolve() == (home / tool).resolve(), (tool, found)


@dataclass(frozen=True)
class Session:
    """A session start's environment, its persisted environment file, its home, and the
    copy of this checkout it sets up."""

    env: dict[str, str]
    env_file: Path
    home: Path
    root: Path

    def start(self, sweeps: list[int]) -> subprocess.CompletedProcess[str]:
        started = subprocess.run(
            ["bash", str(self.root / "scripts" / "session-setup.sh")],
            cwd=self.root,
            text=True,
            capture_output=True,
            check=False,
            env=self.env,
        )
        sweeps.extend(_host_sweep_jobs(started.stderr))
        return started

    def resolve_just(self) -> subprocess.CompletedProcess[str]:
        """What a later command of the session finds, reading what setup persisted."""
        return subprocess.run(
            ["bash", "-c", f'source "{self.env_file}" && command -v just && just --version'],
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )


def _session(root: Path, tmp_path: Path, *missing: str, **overrides: str) -> Session:
    """A session setting up ``root``, with none of ``missing`` on its PATH, a home and `uv`
    tool directories of its own, and this host's uv cache and interpreters unless
    ``overrides`` names others."""
    home = tmp_path / "home"
    home.mkdir()
    listing = tmp_path / "checkouts"
    listing.write_text("", encoding="utf-8")
    for directory in ("oneagentgraph-state", "tmp"):
        (tmp_path / directory).mkdir()
    uv = shutil.which("uv")
    assert uv is not None
    uv_dirs = {
        variable: subprocess.run(
            [uv, *command], check=True, text=True, capture_output=True
        ).stdout.strip()
        for variable, command in (
            ("UV_CACHE_DIR", ["cache", "dir"]),
            ("UV_PYTHON_INSTALL_DIR", ["python", "dir"]),
        )
    }
    env = {
        **os.environ,
        **uv_dirs,
        "HOME": str(home),
        "PATH": _path_lacking(tmp_path / "shims", *missing),
        "CLAUDE_ENV_FILE": str(tmp_path / "session.env"),
        REGISTERED_CHECKOUTS_OVERRIDE: str(listing),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "ONEVCS_HOME": str(tmp_path / "onevcs-home"),
        "ONEAGENTGRAPH_STATE_DIR": str(tmp_path / "oneagentgraph-state"),
        "TMPDIR": str(tmp_path / "tmp"),
        # Where uv would put them under this home anyway, stated so that no tool directory
        # this process inherited can send a session's installs anywhere else.
        "UV_TOOL_DIR": str(home / ".local" / "share" / "uv" / "tools"),
        "UV_TOOL_BIN_DIR": str(home / ".local" / "bin"),
    }
    env.pop("UV_OFFLINE", None)
    env.update(overrides)
    for tool in missing:
        assert (
            subprocess.run(["bash", "-c", f"command -v {tool}"], env=env, check=False).returncode
            != 0
        ), f"the session under test must start without {tool}"
    return Session(env=env, env_file=tmp_path / "session.env", home=home, root=root)


def test_session_setup_provisions_just_into_a_session_that_lacks_it(
    tmp_path: Path, setup_root: Path
) -> None:
    """A session with no `just` anywhere ends the real setup with one on its persisted PATH.

    The session's home is the journey's own, so neither the `~/.cargo/bin` nor the
    `~/.local/bin` setup prepends holds this host's `just`; uv keeps this host's cache
    and interpreters so the install reads the index rather than rebuilding them. The
    second start, with `just` now present, stays quiet about it.
    """
    session = _session(setup_root, tmp_path, "just")
    sweeps: list[int] = []
    try:
        first = session.start(sweeps)

        assert first.returncode == 0, first.stdout + first.stderr
        assert "session-setup: installing rust-just >= " in first.stderr, first.stderr
        resolved = session.resolve_just()
        assert resolved.returncode == 0, resolved.stdout + resolved.stderr
        located, version = resolved.stdout.splitlines()
        assert Path(located) == session.home / ".local" / "bin" / "just", resolved.stdout
        assert version.startswith("just "), resolved.stdout

        second = session.start(sweeps)

        assert second.returncode == 0, second.stdout + second.stderr
        assert "rust-just" not in second.stderr, second.stderr
    finally:
        _await_host_sweeps(sweeps)


def test_session_setup_puts_a_moved_uv_tool_bin_on_the_persisted_path(
    tmp_path: Path, setup_root: Path
) -> None:
    """With `UV_TOOL_BIN_DIR` pointing elsewhere, the `just` installed there is the one found."""
    tool_bin = tmp_path / "tool-bin"
    session = _session(setup_root, tmp_path, "just", UV_TOOL_BIN_DIR=str(tool_bin))
    sweeps: list[int] = []
    try:
        started = session.start(sweeps)

        assert started.returncode == 0, started.stdout + started.stderr
        resolved = session.resolve_just()
        assert resolved.returncode == 0, resolved.stdout + resolved.stderr
        assert Path(resolved.stdout.splitlines()[0]) == tool_bin / "just", resolved.stdout
    finally:
        _await_host_sweeps(sweeps)


#: The release of llmlint this checkout pins, which setup installs into its `.venv`.
PINNED_LLMLINT = (REPO_ROOT / "config" / "llmlint.version").read_text(encoding="utf-8").strip()


@dataclass(frozen=True)
class FileSnapshot:
    """What a file must still be afterwards: its bytes, mode and modification time."""

    content: bytes
    mode: int
    mtime: float

    @classmethod
    def of(cls, path: Path) -> FileSnapshot:
        held = path.stat()
        return cls(path.read_bytes(), held.st_mode, held.st_mtime)


def _decoy_llmlint(path: Path, calls: Path) -> FileSnapshot:
    """A host-wide `llmlint` another repository installed: it records each call and answers
    as an older release. Returned as what must be unchanged afterwards."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'#!/bin/sh\nprintf \'%s\\n\' "$*" >>"{calls}"\necho "llmlint 0.0.1-decoy"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)
    return FileSnapshot.of(path)


def test_session_setup_runs_its_own_llmlint_and_leaves_a_host_wide_one_alone(
    tmp_path: Path, setup_root: Path
) -> None:
    """A session whose home already holds another repository's `llmlint`, first on its PATH,
    ends setup with this checkout's pinned llmlint in `.venv` and reached by a bare `llmlint`
    under the PATH setup persists, the home's copy untouched and never run, and no llmlint
    installed into the home's `uv tool` directories."""
    session = _session(setup_root, tmp_path)
    home_bin = session.home / ".local" / "bin"
    calls = tmp_path / "decoy-llmlint.calls"
    decoy = home_bin / "llmlint"
    before = _decoy_llmlint(decoy, calls)
    session.env["PATH"] = f"{home_bin}{os.pathsep}{session.env['PATH']}"
    sweeps: list[int] = []
    try:
        started = session.start(sweeps)

        assert started.returncode == 0, started.stdout + started.stderr
        venv_llmlint = setup_root / ".venv" / "bin" / "llmlint"
        reported = subprocess.run(
            [str(venv_llmlint), "--version"], text=True, capture_output=True, check=False
        )
        assert reported.returncode == 0, reported.stderr
        assert reported.stdout.strip() == f"llmlint {PINNED_LLMLINT}", reported.stdout
        assert f"ready (llmlint: {PINNED_LLMLINT} at {venv_llmlint})" in started.stderr, (
            started.stderr
        )

        # Nothing was installed or replaced in the home: the one llmlint there is the decoy,
        # byte for byte, and no `uv tool` environment of llmlint-cli exists under it.
        assert FileSnapshot.of(decoy) == before
        assert sorted(entry.name for entry in home_bin.iterdir() if "llmlint" in entry.name) == [
            "llmlint"
        ]
        tool_dir = _uv_tool_dir(session.env)
        assert tool_dir == session.home / ".local" / "share" / "uv" / "tools", tool_dir
        assert not (tool_dir / "llmlint-cli").exists()

        # A bare `llmlint` a later command of the session types reaches the `.venv` copy.
        bare = subprocess.run(
            [
                "bash",
                "-c",
                f'source "{session.env_file}" && command -v llmlint && llmlint --version',
            ],
            env=session.env,
            text=True,
            capture_output=True,
            check=False,
        )
        assert bare.returncode == 0, bare.stdout + bare.stderr
        located, version = bare.stdout.splitlines()
        assert Path(located) == venv_llmlint, bare.stdout
        assert version == f"llmlint {PINNED_LLMLINT}", bare.stdout
        assert not calls.exists(), calls.read_text(encoding="utf-8")
    finally:
        _await_host_sweeps(sweeps)


def test_session_setup_continues_when_just_cannot_be_installed(
    tmp_path: Path, setup_root: Path
) -> None:
    """An install uv cannot complete — offline, over an empty cache — is logged, and the rest
    of setup still runs to the exit status its required tools earn."""
    cache = tmp_path / "uv-cache"
    cache.mkdir()
    session = _session(setup_root, tmp_path, "just", UV_CACHE_DIR=str(cache), UV_OFFLINE="1")
    sweeps: list[int] = []
    try:
        started = session.start(sweeps)

        assert started.returncode == 0, started.stdout + started.stderr
        assert "session-setup: rust-just install failed (continuing)" in started.stderr
        assert "session-setup: host sweep unavailable; continuing session setup" in started.stderr
        assert session.resolve_just().returncode != 0
    finally:
        _await_host_sweeps(sweeps)


def test_session_setup_names_uv_when_it_cannot_install_just(
    tmp_path: Path, setup_root: Path
) -> None:
    """With neither `just` nor `uv` on PATH, setup says which is missing and goes on."""
    session = _session(setup_root, tmp_path, "just", "uv")
    sweeps: list[int] = []
    try:
        started = session.start(sweeps)

        assert started.returncode == 0, started.stdout + started.stderr
        assert "session-setup: cannot install just: uv is not installed" in started.stderr
        assert session.resolve_just().returncode != 0
    finally:
        _await_host_sweeps(sweeps)


def test_an_unwritable_record_changes_nothing_a_sibling_job_does(
    tmp_path: Path, setup_root: Path
) -> None:
    """A sibling bootstrap job whose record cannot be written runs its bootstrap and leaves
    the same state and exit as the same job beside a writable record, the one line saying
    so in its own log."""
    marks = tmp_path / "marks"
    sibling = _stand_in(
        tmp_path / "failing-sibling",
        marks=marks,
        body='    @echo "no cargo-deny here" >&2\n    @exit 3\n',
    )
    listing = tmp_path / "checkouts"
    listing.write_text(f"{sibling}\n", encoding="utf-8")
    states = {}
    logs = {}
    for name in ("writable", "unwritable"):
        cache = tmp_path / name
        blocker = cache / "ai-orchestrator" / "session-setup"
        if name == "unwritable":
            blocker.parent.mkdir(parents=True)
            blocker.write_text("a file where the record's directory goes\n", encoding="utf-8")
        # The start session setup makes, run on its own: the job is the subject.
        started = subprocess.run(
            ["just", "--justfile", str(setup_root / "justfile"), "repos-bootstrap", "--detach"],
            cwd=setup_root,
            text=True,
            capture_output=True,
            check=False,
            stdin=subprocess.DEVNULL,
            env={
                **os.environ,
                REGISTERED_CHECKOUTS_OVERRIDE: str(listing),
                "XDG_CACHE_HOME": str(cache),
            },
        )
        line = ReportLine.of(started.stdout + started.stderr, sibling)
        assert line.outcome == "started", started.stdout + started.stderr
        states[name] = _await_ending(line.memo_dir)
        logs[name] = (line.memo_dir / "bootstrap.log").read_text(encoding="utf-8")

    assert (states["writable"].status, states["writable"].exit) == ("failed", 3)
    assert (states["unwritable"].status, states["unwritable"].exit) == (
        states["writable"].status,
        states["writable"].exit,
    )
    assert _marks(marks) == [sibling.name, sibling.name]
    blocker = tmp_path / "unwritable" / "ai-orchestrator" / "session-setup"
    assert (
        f"repos-bootstrap: timing record not written: cannot create {blocker};"
        in (logs["unwritable"])
    ), logs["unwritable"]
    assert "timing record" not in logs["writable"], logs["writable"]
    assert [
        line.event for line in _job_lines(tmp_path / "writable", "repos-bootstrap", sibling)
    ] == ["job-start", "job-end"]
    assert blocker.is_file()


#: The budget the warm start below records, `tests/session_setup/budgets.yaml`'s one entry.
WARM_START_BUDGET = "session-setup-warm-start"


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] The warm start is a
# start of the copy this module's `first_setup` fixture provisions, so its tier is a
# `test-host` target of this project, deselected from `test`, as `tests/unfinished` splits
# its host-scale journey: a project of its own would have to move that fixture into a
# module both tiers' cache keys read.
def test_a_warm_session_start_is_timed_for_its_budget(first_setup: FirstSetup) -> None:
    """One warm start of the copy the first start provisioned, driven as the hook drives
    it: its wall clock is what the user waits on, recorded with each step's seconds from
    its own record lines as the breakdown. It asserts no bound; onebudgetspec judges it.
    """
    assert first_setup.started.returncode == 0, first_setup.started.stderr
    sweeps: list[int] = []
    try:
        began = time.monotonic()
        warm = subprocess.run(
            ["bash", str(first_setup.root / "scripts" / "session-setup.sh")],
            cwd=first_setup.root,
            input=_hook_input("resume"),
            text=True,
            capture_output=True,
            check=False,
            env=first_setup.environment,
        )
        elapsed = time.monotonic() - began
        sweeps.extend(_host_sweep_jobs(warm.stderr))
    finally:
        _await_host_sweeps(sweeps)
    # Said on standard output, so a run with `-s` or a failing one states the measurement.
    print(f"warm session start: {elapsed:.2f}s")
    assert warm.returncode == 0, warm.stderr
    own = [
        line
        for line in _record(first_setup.cache)
        if line.entry == "session-start" and line.values.get("source") == "resume"
    ]
    assert len(own) == 1, own
    steps = [
        line
        for line in _record(first_setup.cache)
        if line.pid == own[0].pid and line.event == "step"
    ]
    assert [line.values["step"] for line in steps] == list(SESSION_STEPS)
    budget_telemetry.record(
        WARM_START_BUDGET, "warm SessionStart-driven session setup", elapsed, unit="seconds"
    )
    for line in steps:
        budget_telemetry.record(
            WARM_START_BUDGET,
            f"step {line.values['step']}",
            float(line.values["seconds"]),
            unit="seconds",
            counted=False,
        )


# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]
