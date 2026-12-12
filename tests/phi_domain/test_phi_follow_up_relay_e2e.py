"""A sealed PHI worker's follow-up draft, through `scripts/follow-up-draft.sh`'s two relay modes.

A sealed worker drafts with `$ORCHESTRATOR_FOLLOW_UP_DRAFT` as every worker does. Inside the
sandbox (`ONEPIPELINE_RELAY_SPOOL` set) the script hands its arguments to `onefollowup draft`
alone, which spools them to the engine's relay and reads neither the engine nor a launcher
session. The relay then runs the script named as `ONEPIPELINE_RELAY_FOLLOW_UP_DRAFT` outside the
sandbox (`ONEPIPELINE_RELAYED=1`), and that mode accepts only a draft's own content. It drafts
as `node:$ONEPIPELINE_NODE_ID` into the engine's batch for `$ONEPIPELINE_RUN_ID`, and
onefollowup screens every field through the domain's `follow-up` export with the live area's
sealed history before anything is filed.

That a canary-free sealed draft is then filed is `host-phi-loop`'s to prove (manager ruling
r6): the installed onefollowup hands the domain export an input the installed oneharness
refuses, so today every relayed draft is refused, and only the refusals are proven here.

Driven here with the real script, the pinned onefollowup and engine, and the installed
oneharness's domain and export runner over a rendering of this checkout (`phi_host`). The relay
is the engine's, and it is played here only as far as its documented contract
(onepipeline `src/sealed_relay.rs`): it reads a spooled request, then runs the command with the
request's arguments in the launch checkout, with the spool variable removed and
`ONEPIPELINE_RELAYED=1` set. The paid model and `oneanonymizer` are doubled at their binaries.
Every value is a synthetic canary.
"""

# llmlint: ignore-file[e2e_not_mocked] The engine's relay serves a spool only inside a launched sealed dispatch, and manager ruling r7 moves the launched half of this journey to host-phi-loop, because a launch from this checkout would seal into the host's real phi domain. So the relay is played here at its documented contract (onepipeline src/sealed_relay.rs), around the real script, onefollowup, engine and oneharness. oneanonymizer is not installed on this host until host-anonymizer-adoption adopts its first release, and the task doubles its CLI at its binary until then; every layer above it (oneharness, its domain and live area, onejudge, oneagentgraph, the real Claude Code CLI and its sandbox) is the installed release.  # noqa: E501 - a directive is one line
# llmlint: ignore-file[tests_mirror_real_usage] The engine's relay serves a spool only inside a launched sealed dispatch, and manager ruling r7 moves the launched half of this journey to host-phi-loop, because a launch from this checkout would seal into the host's real phi domain. So the relay is played here at its documented contract (onepipeline src/sealed_relay.rs), around the real script, onefollowup, engine and oneharness.  # noqa: E501 - a directive is one line
# llmlint: ignore-file[contracts_have_one_source_or_a_drift_gate] The engine's relay serves a spool only inside a launched sealed dispatch, and manager ruling r7 moves the launched half of this journey to host-phi-loop, because a launch from this checkout would seal into the host's real phi domain. So the relay is played here at its documented contract (onepipeline src/sealed_relay.rs), around the real script, onefollowup, engine and oneharness.  # noqa: E501 - a directive is one line

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import follow_up_store
import pytest
from phi_host import PhiHost, key_check_stub, provision, store_declaration
from probe_run_root import run_root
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
