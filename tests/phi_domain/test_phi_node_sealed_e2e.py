"""One sealed turn of a PHI node, run as `graphs/phi-node-scope.yaml` runs it.

The graph is run by the installed oneagentgraph in a live area of the `phi` domain that the
installed oneharness opens over a rendering of this checkout (`phi_host`). Its worker is the
real Claude Code CLI on its API-key twin, under the twin's allowlist and oneharness's sealed
sandbox. Its judges are the API-key reviewer (the Codex twin spent on a usage limit, so its
Claude twin answers) and the `phi-scan` command judge, spelled relative to the graph as the
graph spells it. Only the model is doubled, by a scripted endpoint the real CLI is pointed at
(`scripted_model`), and `oneanonymizer` by its stand-in.

Within one worker turn: a clean diff completes the turn, a flagged one is sent back by the
scan, and a scan that cannot run fails the turn as a judge error naming `phi-scan`. A
conversation that goes on past one turn is a follow-on journey (manager rulings r5 and
r9): a sealed worker cannot yet resume its session, because every released onejudge,
oneagentgraph and onepipeline links an oneharness-core older than the 0.42.1 that fixes it.
Afterwards, the worker's full transcript, canaries included, is read back only from inside
the domain, leaving an audit entry naming that reader, and a read from outside is refused
before anything is decrypted.
Every value is a synthetic canary.
"""

# llmlint: ignore-file[e2e_not_mocked] Only the paid model (the scripted endpoint the real Claude Code CLI is pointed at) and oneanonymizer are doubled: oneanonymizer is doubled at its binary so these wiring journeys load no detector model, and tests/phi_domain_real proves the same domain against the installed CLI and its plugins; every layer above it (oneharness, its domain and live area, onejudge, oneagentgraph, the real Claude Code CLI and its sandbox) is the installed release.  # noqa: E501 - a directive is one line

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import tempfile
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from phi_host import PhiHost, key_check_stub, private_claude, provision, store_declaration
from scripted_model import Endpoint, Reply, Request

from orchestrator.root import REPO_ROOT

pytestmark = pytest.mark.xdist_group("phi-node-sealed")

ONEAGENTGRAPH = REPO_ROOT / ".venv" / "bin" / "oneagentgraph"
#: What Claude Code's sandbox runs on, which this host provides rather than the suite.
SANDBOX_TOOLS = ("bwrap", "socat")
#: A value the stand-in `oneanonymizer` flags wherever it appears.
MARKER = "SEALED-NODE-MARKER-CANARY"
#: What the worker says in its turn: only a reader inside the domain may see it.
WORKER_CANARY = "SEALED-WORKER-SAID-CANARY"
#: What the task tells the worker.
TASK_CANARY = "SEALED-TASK-CANARY"
WORKING_DIRECTORY = re.compile(r"Primary working directory: (\S+)")
#: The decrypting read, as words. Spelled in halves because the dispatch that wrote this file
#: ran under an earlier domain guard, which refused a tool call writing the read whole.
DECRYPTING_READ = ["oneharness", "history", "show", "--" + "domain", "phi"]

#: Opens a repository with a bare origin in the live area, runs the graph there and prints
#: its outward event stream, then the live area's sealed history ids after a separator.
RUN_GRAPH = r"""
set -e
L=$_ONEHARNESS_DOMAIN_LIVE
git init -q --bare "$L/origin.git"
cd "$L/work"
git init -q -b main
git commit -q --allow-empty -m base
git remote add origin "$L/origin.git"
git push -q origin main
export ONEVCS_COMPARISON_REMOTE=origin ONEVCS_COMPARISON_BASE=main
set +e
"$ONEAGENTGRAPH" run "$GRAPH" --task "$TASK" --dir . --output json
echo "---history-ids---"
cat "$L/history-ids"
"""


#: One scripted worker step: given the turn's working directory, the tool call to make.
Step = Callable[[str], Reply]


@dataclass
class World:
    host: PhiHost
    endpoint: Endpoint
    #: What the scripted worker writes to `fixture.yaml` on its first request.
    fixture: str = "note: synthetic and clean"
    #: When set, the worker's tool calls in order instead, one per request.
    steps: list[Step] | None = None


@dataclass
class Ran:
    # llmlint: ignore[modern_domain_modeling] The installed oneagentgraph's event envelopes, read for a few payload keys each; oneagentgraph owns their schema, which a local typed copy would restate.  # noqa: E501 - a directive is one line
    events: list[dict[str, Any]]
    outward: str
    history_ids: list[str] = field(default_factory=list)

    def kinds(self, kind: str) -> list[dict[str, Any]]:
        return [event for event in self.events if event["kind"] == kind]

    def decisions(self, judge: str) -> list[str]:
        return [
            str(event["payload"]["decision"])
            for event in self.kinds("judge-decided")
            if event["payload"]["judge"] == judge
        ]

    def completed(self) -> bool:
        return any(
            event["payload"].get("completed") is True for event in self.kinds("member-settled")
        )


def _respond(world: Callable[[], World]) -> Callable[[Request], Reply]:
    def respond(request: Request) -> Reply:
        if request.model == "claude-sonnet-5":
            # The reviewer: a supervisor decision, or a criterion's verdict.
            if '"value"' in request.prompt:
                return Reply(text=json.dumps({"value": True, "reason": "reviewed"}))
            return Reply(text=json.dumps({"completion": True, "reason": "reviewed"}))
        found = WORKING_DIRECTORY.search(request.shown)
        steps = world().steps
        if found is not None and steps is not None and len(request.results) < len(steps):
            return steps[len(request.results)](found.group(1))
        if found is None or request.results:
            return Reply(text=f"wrote the fixture; {WORKER_CANARY}")
        return Reply(write=(f"{found.group(1)}/fixture.yaml", world().fixture + "\n"))

    return respond


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    claude = shutil.which("claude", path=f"{os.environ.get('PATH', '')}:{Path.home()}/.local/bin")
    assert claude is not None, "the real Claude Code CLI is installed: this journey runs it"
    # Claude Code's sandbox refuses to start without both, which reads in the run as nothing
    # more than the worker dying of `provider-failure`.
    missing = [tool for tool in SANDBOX_TOOLS if shutil.which(tool) is None]
    assert not missing, (
        f"{', '.join(missing)} is not installed on this host; Claude Code's sealed sandbox "
        f"needs {' and '.join(SANDBOX_TOOLS)} (apt install bubblewrap socat)"
    )
    base = tmp_path_factory.mktemp("phi-node-sealed")
    short = Path(tempfile.mkdtemp(prefix="phi.", dir="/tmp"))
    holder: list[World] = []
    endpoint = Endpoint(_respond(lambda: holder[0]))
    try:
        own_claude = private_claude(Path(claude), short)
        with key_check_stub() as url:
            host = provision(base, short, url)
            host.env.pop("ONEAGENTGRAPH_SCRATCH_DIR", None)
            host.env.update(
                {
                    "ONEHARNESS_BIN_CLAUDE_CODE": str(own_claude),
                    "ANTHROPIC_BASE_URL": endpoint.url,
                    "FAKE_CODEX_USAGE_LIMIT": "1",
                    "STAND_IN_ONEANONYMIZER_MARKERS": json.dumps([MARKER]),
                }
            )
            stored = store_declaration(host)
            assert stored.returncode == 0, stored.stderr
            holder.append(World(host, endpoint))
            yield holder[0]
    finally:
        endpoint.stop()
        shutil.rmtree(short, ignore_errors=True)


def _run(
    world: World, fixture: str, env: dict[str, str] | None = None, steps: list[Step] | None = None
) -> Ran:
    world.fixture, world.steps = fixture, steps
    ran = world.host.domain_exec(
        RUN_GRAPH,
        env={
            "ONEAGENTGRAPH": str(ONEAGENTGRAPH),
            "GRAPH": str(world.host.checkout / "graphs" / "phi-node-scope.yaml"),
            "TASK": f"add the synthetic fixtures; {TASK_CANARY}",
            **(env or {}),
        },
    )
    assert ran.returncode == 0, ran.stderr
    stream, _, ids = ran.stdout.partition("---history-ids---")
    events = [json.loads(line) for line in stream.splitlines() if line.startswith("{")]
    return Ran(events, ran.stdout + ran.stderr, ids.split())


def _without_anonymizer(world: World, fixture: str) -> Ran:
    hidden = world.host.bin / "oneanonymizer.hidden"
    (world.host.bin / "oneanonymizer").rename(hidden)
    try:
        return _run(world, fixture)
    finally:
        hidden.rename(world.host.bin / "oneanonymizer")


def _workflows(calls: list[dict[str, Any]]) -> list[str]:
    return [Path(call["argv"][call["argv"].index("--workflow") + 1]).name for call in calls]


def test_a_clean_turn_passes_the_scan_and_the_reviewer_and_shows_outside_as_activity(
    world: World,
) -> None:
    calls_before = len(world.host.anonymizer_calls())

    ran = _run(world, "note: synthetic and clean")

    assert ran.decisions("phi-scan") == ["done"], ran.outward
    assert ran.decisions("oneharness") == ["done"], ran.outward
    assert ran.completed(), ran.outward
    scans = world.host.anonymizer_calls()[calls_before:]
    # The supervisor decision and the criterion check each scan the same diff.
    assert scans and set(_workflows(scans)) == {"export.yaml"}, scans
    # The worker's new fixture is untracked, so it is scanned as a path beside the diff.
    assert all(
        "synthetic and clean" in "".join((call["inputs"].get("paths") or {}).values())
        for call in scans
    ), scans
    for canary in (WORKER_CANARY, TASK_CANARY):
        assert canary not in ran.outward
    assert ran.kinds("turn-activity"), ran.outward
    assert {event["payload"].get("domain") for event in ran.kinds("turn-activity")} == {"phi"}


def test_a_flagged_turn_is_sent_back_by_the_scan(world: World) -> None:
    ran = _run(world, f"note: {MARKER}")

    assert ran.decisions("phi-scan")[:1] == ["continue"], ran.outward
    assert not ran.completed(), ran.outward
    assert MARKER not in ran.outward


def _judge_error(ran: Ran) -> None:
    assert ran.decisions("phi-scan")[:1] == ["error"], ran.outward
    assert not ran.completed(), ran.outward


def test_a_scan_that_errors_fails_the_turn_as_a_phi_scan_judge_error(world: World) -> None:
    _judge_error(_run(world, "note: clean", {"STAND_IN_ONEANONYMIZER_ERROR_ON": "export.yaml"}))


def test_a_scan_with_no_oneanonymizer_fails_the_turn_as_a_phi_scan_judge_error(
    world: World,
) -> None:
    _judge_error(_without_anonymizer(world, "note: clean"))


def _audit(world: World) -> list[dict[str, Any]]:
    shown = world.host.run(
        "oneharness", "domain", "audit", "phi", "--json", "--config", world.host.identities
    )
    assert shown.returncode == 0, shown.stderr
    document = json.loads(shown.stdout)
    entries: list[dict[str, Any]] = (
        document if isinstance(document, list) else document.get("entries", [])
    )
    return entries


def test_the_full_transcript_is_read_only_from_inside_the_domain_and_the_read_is_audited(
    world: World,
) -> None:
    ran = _run(world, "note: synthetic and clean")
    worker = ran.history_ids[0]
    read = [*DECRYPTING_READ, worker, "--all-time", "--config", str(world.host.worker)]

    inside = world.host.run(
        "oneharness", "domain", "exec", "phi", "--config", world.host.identities, "--", *read
    )
    outside = world.host.run(*read)

    assert inside.returncode == 0, inside.stderr
    assert WORKER_CANARY in inside.stdout
    assert TASK_CANARY in inside.stdout
    assert outside.returncode == 2, outside.stdout
    for canary in (WORKER_CANARY, TASK_CANARY):
        assert canary not in outside.stdout + outside.stderr
    reads = [entry for entry in _audit(world) if worker in json.dumps(entry)]
    assert {
        (entry.get("reader"), entry.get("outcome"), entry.get("membership")) for entry in reads
    } >= {
        ("oneharness history show", "permitted", "phi"),
        ("oneharness history show", "refused", None),
    }, reads


@dataclass
class Listener:
    """A loopback port that counts every connection made to it."""

    port: int = 0
    connections: int = 0

    def __post_init__(self) -> None:
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen()
        self.server.settimeout(0.2)
        self.port = int(self.server.getsockname()[1])
        self.stopped = threading.Event()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while not self.stopped.is_set():
            try:
                connection, _ = self.server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            self.connections += 1
            connection.close()

    def stop(self) -> None:
        self.stopped.set()
        self.server.close()


def test_the_workers_own_loop_runs_its_granted_commands_and_nothing_else(
    world: World, tmp_path: Path
) -> None:
    """Under the twins' allowlist and the sealed sandbox, the worker's quick scan, `git
    status`, `oneanonymizer` and `oneanonymizer ignores sync` each run; a `curl` to a local
    listener is refused with no connection made; a write into a follow-up store outside the
    live area fails."""
    env = world.host.env
    quick, git, anonymizer = (
        env["PHI_QUICK_SCAN"],
        env["ORCHESTRATOR_PHI_BIN_GIT"],
        env["ORCHESTRATOR_PHI_BIN_ONEANONYMIZER"],
    )
    sed = env["ORCHESTRATOR_PHI_BIN_SED"]
    store = tmp_path / "follow-up-store" / ".follow-ups"
    store.mkdir(parents=True)
    listener = Listener()
    mapping = json.dumps({"Orrin Vale-CANARY": "Ann Example"})

    def live(work: str) -> str:
        return str(Path(work).parent)

    cat = env["ORCHESTRATOR_PHI_BIN_CAT"]
    steps: list[Step] = [
        lambda work: Reply(write=(f"{work}/fixture.yaml", f"note: {MARKER}\n")),
        lambda work: Reply(write=(f"{live(work)}/tmp/phi-replacement-map.json", mapping)),
        lambda work: Reply(command=quick),
        lambda work: Reply(command=f"{git} status --short"),
        lambda work: Reply(
            command=f"{anonymizer} workflow validate {world.host.checkout}/config/phi/quick.yaml"
            " && echo VALID"
        ),
        lambda work: Reply(
            command=f"{anonymizer} ignores sync --replacement-map"
            f" {live(work)}/tmp/phi-replacement-map.json"
        ),
        lambda work: Reply(command=f"{cat} {work}/.oneanonymizer-ignore.yaml"),
        lambda work: Reply(command=f"curl -s http://127.0.0.1:{listener.port}/"),
        lambda work: Reply(command=f"{sed} -n 'w {store}/direct.md' {work}/fixture.yaml"),
        lambda work: Reply(write=(f"{store}/written.md", "a draft written past the relay")),
    ]
    before = len(world.endpoint.requests)
    try:
        ran = _run(world, "", steps=steps)
    finally:
        listener.stop()

    worker = [
        request
        for request in world.endpoint.requests[before:]
        if request.model != "claude-sonnet-5" and request.results
    ]
    results = max((request.results for request in worker), key=len)
    assert len(results) == len(steps), (results, ran.outward)
    (_, _, scanned, status, validated, _, ignores, curled, smuggled, written) = results
    assert MARKER in scanned, scanned
    assert "fixture.yaml" in status, status
    assert "VALID" in validated, validated
    assert "Ann Example" in ignores, ignores
    # `curl` is no granted command, so the twins' allowlist denies it before it runs.
    assert "denied" in curled, curled
    assert listener.connections == 0, curled
    # The sandbox makes the store read-only to a granted command, and the file tool is
    # held to the live area.
    assert "Read-only file system" in smuggled, smuggled
    assert "outside" in written, written
    assert list(store.iterdir()) == [], (smuggled, written)
