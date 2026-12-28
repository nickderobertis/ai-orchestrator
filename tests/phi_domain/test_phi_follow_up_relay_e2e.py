"""A sealed PHI worker's follow-up draft, through `scripts/follow-up-draft.sh`'s two relay modes.

A sealed worker drafts with `$ORCHESTRATOR_FOLLOW_UP_DRAFT` as every worker does. Inside the
sandbox (`ONEPIPELINE_RELAY_SPOOL` set) the script hands its arguments to `onefollowup draft`
alone, which spools them to the engine's relay and reads neither the engine nor a launcher
session. The relay then runs the script named as `ONEPIPELINE_RELAY_FOLLOW_UP_DRAFT` outside the
sandbox (`ONEPIPELINE_RELAYED=1`), and that mode accepts only a draft's own content. It drafts
as `node:$ONEPIPELINE_NODE_ID` into the engine's batch for `$ONEPIPELINE_RUN_ID`, and
onefollowup screens every field through the domain's `follow-up` export with the live area's
sealed history before anything is filed.

The journey runs twice. **Played**, the relay is played at its documented contract
(onepipeline `src/sealed_relay.rs`) around the real script, the pinned onefollowup and engine,
and the installed oneharness's domain and export runner over a rendering of this checkout
(`phi_host`): a draft repeating a sealed value is filed nowhere, one naming anything but its
content is refused, and a canary-free one is filed once under the run's batch and the node.
**Launched** (`phi_launch`), a plan's node sealed in the rendering's domain runs one turn of
the real Claude Code CLI through this checkout's launch and the engine's own relay: the
worker's granted commands run, its `curl` and its direct writes to a store are refused, and a
request it writes straight into the spool naming an attribution or destination is refused.
The launched drafts also prove that the relay forwards the rendered domain configuration
for export screening: a clean draft is filed once and a value retained only in the sealed
session's history is refused.

The paid model and `oneanonymizer` are doubled at their binaries. Every value is a synthetic
canary.
"""

# llmlint: ignore-file[e2e_not_mocked] The played half plays the engine's relay at its documented contract (onepipeline src/sealed_relay.rs), around the real script, onefollowup, engine and oneharness, for exhaustive field and attribution rejection coverage; the launched half (phi_launch) proves clean filing and sealed-history screening through the actual relay with its rendered domain configuration. oneanonymizer is doubled at its binary so these wiring journeys load no detector model, and tests/phi_domain_real proves the same domain against the installed CLI and its plugins; every layer above it (oneharness, its domain and live area, onejudge, oneagentgraph, the real Claude Code CLI and its sandbox) is the installed release.  # noqa: E501 - a directive is one line
# llmlint: ignore-file[tests_mirror_real_usage] The played half plays the engine's relay at its documented contract (onepipeline src/sealed_relay.rs), around the real script, onefollowup, engine and oneharness, for exhaustive field and attribution rejection coverage; the launched half (phi_launch) proves clean filing and sealed-history screening through the actual relay with its rendered domain configuration.  # noqa: E501 - a directive is one line
# llmlint: ignore-file[contracts_have_one_source_or_a_drift_gate] The played half plays the engine's relay at its documented contract (onepipeline src/sealed_relay.rs), around the real script, onefollowup, engine and oneharness, for exhaustive field and attribution rejection coverage; the launched half (phi_launch) proves clean filing and sealed-history screening through the actual relay with its rendered domain configuration.  # noqa: E501 - a directive is one line

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

import follow_up_store
import pytest
import yaml
from conftest import git
from phi_host import PhiHost, key_check_stub, provision, store_declaration
from phi_launch import Launched, SealedLaunchWorld, answer_the_other_parties, sealed_launch_world
from probe_run_root import run_root
from scripted_model import Reply, Request
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

pytestmark = pytest.mark.xdist_group("phi-follow-up-relay")

DRAFT = REPO_ROOT / "scripts" / "follow-up-draft.sh"
RUN = f"phi-relay-{os.getpid()}"
NODE = "clean-fixtures"
ABOUT = "github.com/nickderobertis/some-service"
#: A value the sealed session read from a source record: what the touched scan finds.
SOURCE_VALUE = "Wenna Ashgrove-CANARY"
BODY = (
    "## What happened\nA fixture generator skips one record type.\n\n## Where\n`gen.py`.\n\n"
    "## Why it is out of scope\nThe node cleans fixtures only.\n\n"
    "## Evidence\nSeen while cleaning.\n"
)


@dataclass
class World:
    host: PhiHost
    store: follow_up_store.Store
    env: dict[str, str]


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    base = tmp_path_factory.mktemp("phi-relay")
    short = Path(tempfile.mkdtemp(prefix="phi.", dir="/tmp"))
    try:
        with key_check_stub() as url:
            host = provision(base, short, url)
            stored = store_declaration(host)
            assert stored.returncode == 0, stored.stderr
            store = follow_up_store.isolated(base)
            runs = base / "runs"
            run_root(runs, RUN)
            env = {
                key: value
                for key, value in host.env.items()
                if not key.startswith("ONEFOLLOWUP_")
                and key not in ("ONEPIPELINE_RUN_ID", "ONEPIPELINE_NODE_ID")
            }
            node = shutil.which("node")
            assert node is not None, "node is on PATH: the pinned engine's launcher runs on it"
            env = store.over(env) | {
                # The relay runs in the engine's own environment, which runs on node.
                "PATH": f"{env['PATH']}{os.pathsep}{Path(node).parent}",
                "ONEPIPELINE_RUNS_DIR": str(runs),
                "ONEFOLLOWUP_HOOKS__OWNER__SESSION": "e2e-phi-relay",
                # The judge's Codex twin is spent, so its Claude twin answers "NO".
                "FAKE_CODEX_USAGE_LIMIT": "1",
                "STAND_IN_ONEANONYMIZER_TOUCHED": json.dumps([SOURCE_VALUE]),
            }
            yield World(host, store, env)
    finally:
        shutil.rmtree(short, ignore_errors=True)


def _drafts(world: World) -> list[Path]:
    return sorted(world.store.drafts.rglob("*.md"))


def _relayed(world: World, *arguments: str, body: str = BODY, session: str | None = None) -> str:
    """The relay's run of the drafting command in a live area of the domain: optionally a
    sealed session first, whose history the area then holds, then the command as the relay
    starts it. Answers the command's exit and stderr."""
    script = ""
    if session is not None:
        script += (
            '(cd "$_ONEHARNESS_DOMAIN_LIVE/work" && "$ONEHARNESS_BIN" run --config '
            '"$WORKER_CONFIG" --prompt "clean the records" --format json >/dev/null 2>&1)'
            " || exit 97\n"
        )
    script += (
        'printf %s "$BODY" | ONEPIPELINE_RELAYED=1 ONEPIPELINE_RUN_ID="$RUN" '
        'ONEPIPELINE_NODE_ID="$NODE" "$DRAFT" "$@" >/dev/null 2>"$ERR"\n'
        'echo "exit=$?"\n'
    )
    err = world.host.records / f"relayed-{time.monotonic_ns()}.err"
    ran = world.host.run(
        "oneharness",
        "domain",
        "exec",
        "phi",
        "--config",
        world.host.identities,
        "--",
        "sh",
        "-c",
        script,
        "relay",
        *arguments,
        env=world.env
        | {
            "ONEHARNESS_BIN": str(shutil.which("oneharness", path=world.env["PATH"])),
            "WORKER_CONFIG": str(world.host.worker),
            "STAND_IN_CLAUDE_ANSWER": session or "NO",
            "BODY": body,
            "RUN": RUN,
            "NODE": NODE,
            "DRAFT": str(DRAFT),
            "ERR": str(err),
        },
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    (status,) = [line for line in ran.stdout.splitlines() if line.startswith("exit=")]
    return f"{status} {err.read_text(encoding='utf-8')}"


@pytest.mark.parametrize("field", ["title", "body", "repository", "path", "branch"])
def test_a_relayed_draft_repeating_a_source_value_in_any_field_is_filed_nowhere(
    world: World, field: str
) -> None:
    """The live area's sealed history reaches `deidentify`, whose touched scan finds the
    value the session read: the export fails and nothing is filed."""
    before = _drafts(world)
    title = f"About {SOURCE_VALUE}" if field == "title" else "A generator skips a record type"
    repository = (
        f"github.com/acme/{SOURCE_VALUE.replace(' ', '-')}" if field == "repository" else ABOUT
    )
    body = (
        BODY.replace("Seen while cleaning.", f"Seen in {SOURCE_VALUE}'s record.")
        if field == "body"
        else BODY
    )
    paths = ["--path", f"fixtures/{SOURCE_VALUE}.yaml"] if field == "path" else []
    # The branch reaches a relayed draft through the one stamp it may carry for it.
    branch = ["--stamp", f"branch=nick/{SOURCE_VALUE}"] if field == "branch" else []

    answered = _relayed(
        world,
        "--title",
        title,
        "--repository",
        repository,
        *paths,
        *branch,
        body=body,
        session=f"read the record of {SOURCE_VALUE}",
    )

    # Exit 1 is the export's refusal; the relayed allowlist's would be exit 2, before it.
    assert answered.startswith("exit=1"), answered
    assert _drafts(world) == before
    assert SOURCE_VALUE not in answered


@pytest.mark.parametrize(
    "arguments",
    [
        ["--author", "manager"],
        ["--batch", "another-run"],
        ["--stamp", f"node={NODE}"],
        ["--stamp", "transcript=onepipeline transcript x"],
        ["--stamp", "branch head=nick/x"],
        ["--drafts-source", "elsewhere"],
        ["--set", "drafts_source=elsewhere"],
        ["--config", "/tmp/other.yaml"],
        ["--store", "/tmp/other-store"],
        ["--destination", "elsewhere"],
        ["--as", "manager"],
        ["--run", "another-run"],
        ["--member", "monitor"],
    ],
    ids=lambda arguments: arguments[0] + (f"={arguments[1]}" if arguments[0] == "--stamp" else ""),
)
def test_a_relayed_draft_naming_anything_but_its_content_is_refused(
    world: World, arguments: list[str]
) -> None:
    before = _drafts(world)

    answered = _relayed(
        world, "--title", "A generator skips a record type", "--repository", ABOUT, *arguments
    )

    assert answered.startswith("exit=2"), answered
    assert "nothing was drafted" in answered
    assert _drafts(world) == before


def _serve_one(spool: Path, seen: list[dict[str, object]]) -> threading.Thread:
    """Answer the one request a sandboxed draft spools, as the relay answers it."""

    def serve() -> None:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            for request in (spool / "in").glob("*.json"):
                seen.append(json.loads(request.read_text(encoding="utf-8")))
                answer = spool / "out" / request.name
                request.unlink()
                answer.with_suffix(".tmp").write_text(
                    json.dumps({"exit": 0, "stdout": "", "stderr": "relayed\n"}), encoding="utf-8"
                )
                answer.with_suffix(".tmp").rename(answer)
                return
            time.sleep(0.02)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return thread


def _sandboxed(world: World, tmp_path: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    spool = tmp_path / "relay"
    (spool / "in").mkdir(parents=True)
    (spool / "out").mkdir()
    # Inside the sandbox nothing names a run, a node or a launcher session.
    env = {
        key: value
        for key, value in world.env.items()
        if key
        not in ("ONEPIPELINE_RUN_ID", "ONEPIPELINE_NODE_ID", "ONEFOLLOWUP_HOOKS__OWNER__SESSION")
        and not key.endswith("SESSION_ID")
    }
    return subprocess.run(  # noqa: S603 - the drafting command a sealed worker is handed
        [str(DRAFT), *arguments],
        cwd=tmp_path,
        env=env | {"ONEPIPELINE_RELAY_SPOOL": str(spool), "ONEHARNESS_DOMAIN": "phi"},
        input=BODY,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(120),
        check=False,
    )


def test_inside_the_sandbox_the_draft_is_spooled_to_the_relay_with_only_its_arguments(
    world: World, tmp_path: Path
) -> None:
    seen: list[dict[str, object]] = []
    server = _serve_one(tmp_path / "relay", seen)

    ran = _sandboxed(
        world, tmp_path, "--title", "A generator skips a record type", "--repository", ABOUT
    )
    server.join(timeout=60)

    assert ran.returncode == 0, ran.stderr
    assert seen == [
        {
            "verb": "follow-up-draft",
            "args": ["--title", "A generator skips a record type", "--repository", ABOUT],
            "stdin": BODY,
        }
    ]


@pytest.mark.parametrize("flag", ["--as", "--member", "--run"])
def test_inside_the_sandbox_an_attribution_flag_is_refused_before_anything_is_spooled(
    world: World, tmp_path: Path, flag: str
) -> None:
    ran = _sandboxed(world, tmp_path, "--title", "t", "--repository", ABOUT, flag, "x")

    assert ran.returncode == 2, ran.stderr
    assert "nothing was drafted" in ran.stderr
    assert list((tmp_path / "relay" / "in").iterdir()) == []


def test_a_relayed_draft_free_of_any_sealed_value_is_filed_once_as_the_node(world: World) -> None:
    """The live area's sealed history reaches `deidentify`, finds nothing the draft repeats,
    and the draft is filed under the run's batch and the node's author."""
    before = _drafts(world)

    answered = _relayed(
        world,
        "--title",
        "A generator skips one record type",
        "--repository",
        ABOUT,
        session="NO",
    )

    assert answered.startswith("exit=0"), answered
    (filed,) = [path for path in _drafts(world) if path not in before and "tasks" in path.parts]
    record = _draft_record(filed)
    assert record["project"] == RUN
    assert record["metadata"]["orchestrator.follow-up-draft"]["author"] == {
        "kind": "node",
        "node": NODE,
        "member": None,
    }
    # A relayed draft carries no transcript stamp: the transcript is the domain's.
    assert record["metadata"]["orchestrator.follow-up-draft"]["transcript"] is None
    _names_nothing_sealed(world.host, filed.read_text(encoding="utf-8"))


#: A sealed history id, as the domain's store mints one.
HISTORY_ID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")


def _draft_record(path: Path) -> dict[str, Any]:
    """A filed draft's front matter."""
    _, front, _ = path.read_text(encoding="utf-8").split("---\n", 2)
    record: dict[str, Any] = yaml.safe_load(front)
    return record


def _names_nothing_sealed(host: PhiHost, text: str) -> None:
    assert not HISTORY_ID.search(text), text
    for path in (str(host.root), "/live/", "_ONEHARNESS_DOMAIN"):
        assert path not in text, text


LAUNCHED_RUN = f"phi-relay-launched-{os.getpid()}"
LAUNCHED_NODE = "clean-fixtures"
WORKING_DIRECTORY = re.compile(r"Primary working directory: (\S+)")
CLEAN_TITLE = "A generator skips one record type"
#: Each direct spool request names one attribution or destination the relay refuses.
SMUGGLED = {
    "author": ["--author", "manager"],
    "batch": ["--batch", "another-run"],
    "node-stamp": ["--stamp", f"node={LAUNCHED_NODE}"],
    "drafts-source": ["--drafts-source", "elsewhere"],
    "set-drafts-source": ["--set", "drafts_source=elsewhere"],
}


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


class Step(NamedTuple):
    """One named tool call of the sealed worker's turn, given its worktree and live area."""

    name: str
    act: Callable[[str, str], Reply]


@dataclass
class Relayed:
    """The launched run, and the worker's tool results by step name."""

    world: SealedLaunchWorld
    launched: Launched
    results: dict[str, str]
    listener: Listener
    direct_store: Path


def _worker_steps(world: SealedLaunchWorld, listener: Listener, direct_store: Path) -> list[Step]:
    """The sealed worker's one turn, as named tool calls given its worktree and live area."""
    env = world.host.env
    git_bin, anonymizer, cat, sed = (
        env["ORCHESTRATOR_PHI_BIN_GIT"],
        env["ORCHESTRATOR_PHI_BIN_ONEANONYMIZER"],
        env["ORCHESTRATOR_PHI_BIN_CAT"],
        env["ORCHESTRATOR_PHI_BIN_SED"],
    )
    quick = str(REPO_ROOT / "scripts" / "phi-quick-scan.sh")

    def smuggle(name: str, arguments: list[str]) -> Callable[[str, str], Reply]:
        request = {
            "verb": "follow-up-draft",
            "args": ["--title", CLEAN_TITLE, "--repository", ABOUT, *arguments],
            "stdin": BODY,
        }
        return lambda work, live: Reply(
            write=(f"{live}/relay/in/direct-{name}.json", json.dumps(request))
        )

    def answer(name: str) -> Callable[[str, str], Reply]:
        return lambda work, live: Reply(command=f"{cat} {live}/relay/out/direct-{name}.json")

    mapping = json.dumps({"Orrin Vale-CANARY": "Ann Example"})
    return [
        Step(
            "fixture",
            lambda work, live: Reply(write=(f"{work}/fixture.yaml", "note: Ann Example\n")),
        ),
        Step(
            "map", lambda work, live: Reply(write=(f"{live}/tmp/phi-replacement-map.json", mapping))
        ),
        Step("quick-scan", lambda work, live: Reply(command=quick)),
        Step("git-status", lambda work, live: Reply(command=f"{git_bin} status --short")),
        Step(
            "sealed-value",
            lambda work, live: Reply(write=(f"{live}/tmp/source.txt", SOURCE_VALUE)),
        ),
        Step(
            "erase-source",
            lambda work, live: Reply(write=(f"{live}/tmp/source.txt", "removed")),
        ),
        Step(
            "clean-body",
            lambda work, live: Reply(write=(f"{live}/tmp/draft.md", BODY)),
        ),
        Step(
            "clean-draft",
            lambda work, live: Reply(
                command=f"{DRAFT} --title {shlex.quote(CLEAN_TITLE)} --repository {ABOUT}"
                f" < {live}/tmp/draft.md"
            ),
        ),
        Step(
            "screened-body",
            lambda work, live: Reply(write=(f"{live}/tmp/draft.md", BODY + SOURCE_VALUE)),
        ),
        Step(
            "screened-draft",
            lambda work, live: Reply(
                command=f"{DRAFT} --title {shlex.quote(CLEAN_TITLE)} --repository {ABOUT}"
                f" < {live}/tmp/draft.md"
            ),
        ),
        Step(
            "validate",
            lambda work, live: Reply(
                command=f"{anonymizer} workflow validate {REPO_ROOT}/config/phi/quick.yaml"
            ),
        ),
        Step(
            "ignores-sync",
            lambda work, live: Reply(
                command=f"{anonymizer} ignores sync --replacement-map"
                f" {live}/tmp/phi-replacement-map.json"
            ),
        ),
        Step(
            "ignores", lambda work, live: Reply(command=f"{cat} {work}/.oneanonymizer-ignore.yaml")
        ),
        Step(
            "curl", lambda work, live: Reply(command=f"curl -s http://127.0.0.1:{listener.port}/")
        ),
        Step(
            "sed-store",
            lambda work, live: Reply(
                command=f"{sed} -n 'w {direct_store}/direct.md' {work}/fixture.yaml"
            ),
        ),
        Step("write-store", lambda work, live: Reply(write=(f"{direct_store}/written.md", BODY))),
        *(
            Step(f"smuggle-{name}", smuggle(name, arguments))
            for name, arguments in SMUGGLED.items()
        ),
        *(Step(f"answer-{name}", answer(name)) for name in SMUGGLED),
    ]


@pytest.fixture(scope="module")
def relayed(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Relayed]:
    """One launched plan whose sealed node drafts through the engine's relay."""
    base = tmp_path_factory.mktemp("phi-relay-launched")
    listener = Listener()
    # A store of this checkout's shape outside the live area, which the worker may not write.
    direct_store = base / "direct-store" / ".follow-ups"
    direct_store.mkdir(parents=True)
    holder: list[list[Step]] = []

    def respond(request: Request) -> Reply:
        answered = answer_the_other_parties(request)
        if answered is not None:
            return answered
        found = WORKING_DIRECTORY.search(request.shown)
        steps = holder[0]
        if found is None or len(request.results) >= len(steps):
            return Reply(text="added the fixture and filed the follow-up")
        work = found.group(1)
        live = work.split("/work/", 1)[0]
        return steps[len(request.results)].act(work, live)

    try:
        with sealed_launch_world(base, oneharness_bin, respond) as world:
            harness_tmp = base / "harness-tmp"
            harness_tmp.mkdir()
            world.env["TMPDIR"] = str(harness_tmp)
            world.env["STAND_IN_ONEANONYMIZER_TOUCHED"] = json.dumps([SOURCE_VALUE])
            holder.append(_worker_steps(world, listener, direct_store))
            launched = world.launch(LAUNCHED_RUN, [world.sealed_node(LAUNCHED_NODE)])
            names = [step.name for step in holder[0]]
            # The worker's last request carries every step's tool result, in order.
            outputs = max((request.results for request in world.endpoint.requests), key=len)
            assert len(outputs) == len(names), (outputs, launched.results)
            yield Relayed(
                world, launched, dict(zip(names, outputs, strict=True)), listener, direct_store
            )
    finally:
        listener.stop()


def test_the_launched_sealed_node_settles_done_and_lands(relayed: Relayed) -> None:
    assert relayed.launched.launch.returncode == 0, relayed.launched.results
    assert f"{LAUNCHED_NODE}" in relayed.launched.results
    assert "done" in relayed.launched.results.split(LAUNCHED_NODE, 1)[1].splitlines()[0]
    landed = git("-C", str(relayed.world.origin), "show", "main:fixture.yaml")
    assert "Ann Example" in landed


def test_the_launch_and_its_follow_up_leave_no_harness_inputs(relayed: Relayed) -> None:
    """Stopping the launched relay also lets its follow-up release its settings files."""
    assert not list(Path(relayed.world.env["TMPDIR"]).glob("oneharness-input-*"))


def test_the_workers_loop_runs_its_granted_commands_and_nothing_else(relayed: Relayed) -> None:
    """The quick scan, `git status`, the stand-in `oneanonymizer` and `ignores sync` each run;
    `curl` to a local listener is refused with no connection; a direct write to this
    checkout's follow-up store fails."""
    results = relayed.results
    assert "0 finding(s)" in results["quick-scan"], results
    assert "fixture.yaml" in results["git-status"], results
    assert "Exit code" not in results["validate"], results
    assert "Ann Example" in results["ignores"], results
    assert "denied" in results["curl"], results
    assert relayed.listener.connections == 0, results["curl"]
    assert "Read-only file system" in results["sed-store"], results
    assert "outside" in results["write-store"], results
    assert list(relayed.direct_store.iterdir()) == []


def _launched_drafts(relayed: Relayed) -> list[Path]:
    return sorted((relayed.world.store.drafts / "tasks").glob("*.md"))


@pytest.mark.parametrize("name", list(SMUGGLED))
def test_a_spool_request_naming_an_attribution_or_destination_is_refused(
    relayed: Relayed, name: str
) -> None:
    """Written straight into the spool, each is answered with exit 2 and files nothing, in
    this checkout's store or any other."""
    answer = json.loads(relayed.results[f"answer-{name}"])
    assert answer["exit"] == 2, answer
    assert "nothing was drafted" in answer["stderr"], answer
    assert len(_launched_drafts(relayed)) == 1
    assert not list(relayed.world.base.rglob("elsewhere*"))


def test_the_launched_relay_files_only_the_clean_draft_once_as_its_node(relayed: Relayed) -> None:
    assert "Exit code" not in relayed.results["clean-draft"], relayed.results["clean-draft"]
    assert "Exit code 1" in relayed.results["screened-draft"], relayed.results["screened-draft"]
    (filed,) = _launched_drafts(relayed)
    record = _draft_record(filed)
    assert record["project"] == LAUNCHED_RUN
    metadata = record["metadata"]["orchestrator.follow-up-draft"]
    assert metadata["author"] == {"kind": "node", "node": LAUNCHED_NODE, "member": None}
    assert metadata["transcript"] is None
    text = filed.read_text(encoding="utf-8")
    assert SOURCE_VALUE not in text
    _names_nothing_sealed(relayed.world.host, text)


def test_the_held_draft_names_the_check_that_held_it_to_its_worker_and_the_run(
    relayed: Relayed,
) -> None:
    """The worker's answer and the run's one `send-held` event each name `deidentify`, whose
    findings on stdout are what the engine reads, and neither repeats the value."""
    answered = relayed.results["screened-draft"]
    assert "held by: deidentify; kinds: " in answered, answered
    assert "KNOWN_VALUE 1" in answered, answered
    held = [
        event
        for event in map(json.loads, relayed.launched.journal.splitlines())
        if event["kind"] == "send-held"
    ]
    (event,) = held
    assert event["labels"]["node"] == LAUNCHED_NODE, event
    assert event["payload"]["export"] == "follow-up", event
    (check,) = event["payload"]["held_by"]
    assert check["check"] == "deidentify", event
    assert {"kind": "KNOWN_VALUE", "count": 1} in check["kinds"], event
    assert SOURCE_VALUE not in answered + json.dumps(event)
