"""A plan launched through `just orchestrate` whose sealed node works in a rendered test domain.

A node sealed in `phi` is dispatched in the domain its graph's own worker configuration
declares: the engine opens it from the first sealed member's `oneharness_config`, resolved
against the graph file (onepipeline `src/sealed.rs`, `domain_for`). So a node naming the
rendered checkout's `graphs/phi-node-scope.yaml` (`phi_host`) is sealed in that rendering's
domain, never the host's, and the launch itself is this checkout's real recipe, wrapper,
engine, onevcs, oneagentgraph, onejudge and oneharness. The domain's two export checks are
this checkout's scripts, which the dispatch environment names; their role files are pointed
at the rendering through `ORCHESTRATOR_PHI_JUDGE_CONFIG` and
`ORCHESTRATOR_PHI_ONEHARNESS_CONFIG`, the overrides those scripts read.

Only the paid model and, unless a journey names the installed one, `oneanonymizer` are
doubled. A sealed run's Claude Code is the real CLI, pointed at the journey's scripted model
(`scripted_model`), which answers through `answer_the_other_parties` every party but the
worker: the API-key reviewer (whose Codex twin is spent), the export judge and the change-
request drafter. Every run outside the domain reaches the stand-ins every launch journey
uses: the subscription sides at `tests/e2e/fake_backend.py`, and a single-sided member's
Claude Code at `tests/e2e/stand_in_claude.py`, so no unsealed turn reaches the real CLI.

The journey's scratch identity is a bare origin with two registered clones, published
`local-direct`, in a scratch `ONEVCS_HOME`; its follow-up store is `follow_up_store`'s.
`SealedLaunchWorld.launch` is the entry point: one plan, launched attached to settlement,
then stopped, with the follow-up run its success hook starts.
"""

# llmlint: ignore-file[e2e_not_mocked] Only the paid model (the scripted endpoint the real Claude Code CLI is pointed at, and the stand-ins every launch journey puts at the oneharness and Claude Code seams for unsealed turns) and oneanonymizer are doubled: this suite doubles oneanonymizer so its wiring journeys load no detector model, and `provision`'s `anonymizer` runs the installed CLI in its place for tests/phi_domain_real. The recipe, the engine and its relay, onevcs, oneagentgraph, onejudge, oneharness, its domain and the real Claude Code CLI with its sandbox are the installed releases.  # noqa: E501 - a directive is one line

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import follow_up_store
import plan_words
import short_state
import user_turns
from conftest import git
from phi_host import (
    PhiHost,
    key_check_stub,
    private_claude,
    provision,
    store_declaration,
    write_executable,
)
from project_fixtures import helper, project_from_plan
from scripted_model import Endpoint, Reply, Request, ToolCall
from served_recipe import attached, stop_launch

from orchestrator.root import REPO_ROOT

FAKE_BACKEND = helper("fake_backend.py")
STAND_IN_CLAUDE = helper("stand_in_claude.py")
PAID_PROVIDER_GUARD = helper("no-paid-provider")
#: The registered alias of the clone a session is cut from.
EXECUTION_ALIAS = "execution"
#: The model the API-key reviewer twin runs on once its Codex twin is spent.
REVIEWER_MODEL = "claude-sonnet-5"
#: The launching session a journey states rather than inherits from the dispatch running it.
LAUNCHING_SESSION = "e2e-phi-launch"

#: Published in the local checkout with no verifier: the scratch identity has no hook.
RULES = """version: 3
trailer_prefix: Orchestrator-
rules:
  - match: {path: "*"}
    publication: local-direct
    approvals: none
default:
  publication: local-direct
  approvals: none
"""

#: What a dispatch running this suite holds for its own run, node, launcher and history,
#: which a launch here must not inherit.
INHERITED = (
    "ONEPIPELINE_LAUNCHER",
    "ONEPIPELINE_LAUNCHER_SESSION",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_SESSION_ID",
    "CODEX_THREAD_ID",
    "CODEX_SESSION_ID",
    "ONEHARNESS_HISTORY_DIR",
    "ONEHARNESS_HISTORY_POINTER_FILE",
    "ONEHARNESS_HISTORY_LABELS",
    "ONEPIPELINE_NODE_SCRATCH_DIR",
    "ONEPIPELINE_RUN_ID",
    "ONEPIPELINE_NODE_ID",
    "ONEPIPELINE_CHANNEL_ASKER",
)

#: The task every node of a journey's plan carries unless it names its own.
TASK = (
    "## What\nAdd the synthetic fixtures.\n\n## Why\nThe journey's subject is the sealed "
    "node's dispatch, not this work.\n\n## Acceptance criteria\n- The fixtures are added.\n"
)


def answer_the_other_parties(request: Request) -> Reply | None:
    """The scripted answer of every party of a sealed node but its worker, else `None`.

    The export judge answers `NO`, the drafter its change-request body, and the reviewer
    completes the turn and passes its criterion.
    """
    if "Answer with exactly one word" in request.shown:
        return Reply(text="NO")
    if "StructuredOutput" in request.prompt or "write the change request's body" in request.prompt:
        return Reply(tool=ToolCall("StructuredOutput", {"body": "Adds the synthetic fixtures."}))
    if request.model == REVIEWER_MODEL:
        if '"value"' in request.prompt:
            return Reply(text=json.dumps({"value": True, "reason": "reviewed"}))
        return Reply(text=json.dumps({"completion": True, "reason": "reviewed"}))
    return None


@dataclass(frozen=True)
class Launched:
    """One settled launch: what the recipe said, and the run's views and records."""

    run: str
    launch: subprocess.CompletedProcess[str]
    results: str
    journal: str
    channel: str
    human_items: str


@dataclass
class SealedLaunchWorld:
    """A rendered `phi` domain, a scratch identity, a follow-up store and the launch
    environment over them."""

    host: PhiHost
    endpoint: Endpoint
    store: follow_up_store.Store
    origin: Path
    publication: Path
    env: dict[str, str]
    base: Path

    def sealed_node(self, node_id: str, task: str = TASK) -> dict[str, Any]:
        """A lifecycle node of the scratch identity, sealed by the rendered graph."""
        return {
            "id": node_id,
            "repo": str(self.publication),
            "execution_checkout": EXECUTION_ALIAS,
            "persona": "engineer",
            "agent_graph": str(self.host.checkout / "graphs" / "phi-node-scope.yaml"),
            "task": task,
        }

    def just(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["just", *arguments],
            cwd=REPO_ROOT,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=300,
            check=False,
        )

    def launch(self, run: str, tasks: list[dict[str, Any]]) -> Launched:
        """Launch a plan of `tasks` named `run` attached to settlement, read it, stop it."""
        plan = self.base / f"{run}.plan.json"
        plan.write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "name": run,
                    "goal": {"text": "Run a sealed node"},
                    "tasks": tasks,
                }
            ),
            encoding="utf-8",
        )
        try:
            launch = attached(
                ["just", "orchestrate", project_from_plan(plan), "--dag-graph", "off"],
                self.env,
                seconds=900,
                related_runs=(f"{run}-follow-ups",),
            )
            results = self.just("results", run)
            items = self.just("human-items", "report", "--full", "--all")
            runs = Path(self.env["ONEPIPELINE_RUNS_DIR"]) / run
            journal = runs / "events.jsonl"
            channel = "".join(
                path.read_text(encoding="utf-8", errors="replace")
                for path in sorted((runs / "channel").rglob("*"))
                if path.is_file()
            )
            return Launched(
                run=run,
                launch=launch,
                results=results.stdout + results.stderr,
                journal=journal.read_text(encoding="utf-8") if journal.is_file() else "",
                channel=channel,
                human_items=items.stdout + items.stderr,
            )
        finally:
            stop_launch(run, self.env)
            # A run whose every node is done launches its follow-up run from its success
            # hook; that run is this journey's to end too.
            if (Path(self.env["ONEPIPELINE_RUNS_DIR"]) / f"{run}-follow-ups").is_dir():
                stop_launch(f"{run}-follow-ups", self.env)


def _identity(root: Path, home: Path) -> tuple[Path, Path]:
    """A bare origin with one commit on `main`, two clones of it registered through the
    real `just repos-apply`. Answers the origin and the publication clone."""
    origin, seed = root / "origin.git", root / "seed"
    git("init", "-q", "--bare", "-b", "main", str(origin))
    git("init", "-q", "-b", "main", str(seed))
    (seed / "README.md").write_text("seed\n", encoding="utf-8")
    git("add", "-A", cwd=seed)
    # The fixture runs before the per-test committer `tests/conftest.py` exports.
    git(
        "-c",
        "user.email=phi@example.com",
        "-c",
        "user.name=phi",
        "commit",
        "-qm",
        "chore: seed",
        cwd=seed,
    )
    git("remote", "add", "origin", str(origin), cwd=seed)
    git("push", "-q", "origin", "main", cwd=seed)
    publication, execution = root / "publication", root / EXECUTION_ALIAS
    git("clone", "-q", str(origin), str(publication))
    git("clone", "-q", str(origin), str(execution))
    (root / "checkouts").write_text(f"{publication}\n{execution}\n", encoding="utf-8")
    (root / "rules.yml").write_text(RULES, encoding="utf-8")
    applied = subprocess.run(
        [
            "just",
            "repos-apply",
            "--checkouts",
            str(root / "checkouts"),
            "--rules",
            str(root / "rules.yml"),
        ],
        cwd=REPO_ROOT,
        env={**os.environ, "ONEVCS_HOME": str(home)},
        text=True,
        capture_output=True,
        timeout=300,
        check=False,
    )
    assert applied.returncode == 0, applied.stdout + applied.stderr
    return origin, publication


def _which(name: str) -> str:
    found = shutil.which(name, path=f"{os.environ.get('PATH', '')}:{Path.home()}/.local/bin")
    assert found is not None, f"{name} is installed: a launched phi journey runs it"
    return found


@contextmanager
def sealed_launch_world(
    base: Path,
    oneharness_bin: str,
    respond: Callable[[Request], Reply],
    *,
    anonymizer: Path | None = None,
    plugins: Path | None = None,
) -> Iterator[SealedLaunchWorld]:
    """Everything a launch with a sealed node needs, under `base`, torn down after.

    `anonymizer` and `plugins` are `phi_host.provision`'s: an installed `oneanonymizer` to
    run in the stand-in's place, and the plugin directory it reads."""
    installed = _which("claude")
    short = Path(tempfile.mkdtemp(prefix="phi.", dir="/tmp"))
    endpoint = Endpoint(respond)
    try:
        claude = private_claude(Path(installed), short)
        with key_check_stub() as url:
            host = provision(base, short, url, anonymizer=anonymizer, plugins=plugins)
            stored = store_declaration(host)
            assert stored.returncode == 0, stored.stderr
            home = base / "onevcs"
            home.mkdir()
            identity = base / "identity"
            identity.mkdir()
            origin, publication = _identity(identity, home)
            store = follow_up_store.isolated(base)
            # A sealed side's turn — `_ONEHARNESS_DOMAIN_LIVE` set — reaches the real
            # oneharness and Claude Code; every other turn the launch journeys' stand-ins.
            oneharness_router = write_executable(
                host.bin / "oneharness-router",
                "#!/bin/sh\n"
                'if [ -n "${_ONEHARNESS_DOMAIN_LIVE:-}" ]; then\n'
                '    exec "$REAL_ONEHARNESS_BIN" "$@"\n'
                "fi\n"
                f'exec "{sys.executable}" "{FAKE_BACKEND}" "$@"\n',
            )
            claude_router = write_executable(
                host.bin / "claude-router",
                "#!/bin/sh\n"
                f'if [ -n "${{_ONEHARNESS_DOMAIN_LIVE:-}}" ]; then exec "{claude}" "$@"; fi\n'
                f'exec "{sys.executable}" "{STAND_IN_CLAUDE}" "$@"\n',
            )
            env = {
                key: value
                for key, value in host.env.items()
                if key not in INHERITED and not key.startswith("ONEFOLLOWUP_")
            }
            env = store.over(env) | {
                "PATH": os.pathsep.join(
                    [
                        str(PAID_PROVIDER_GUARD),
                        env["PATH"],
                        str(Path(_which("node")).parent),
                        str(Path(_which("just")).parent),
                    ]
                ),
                "CLAUDE_CODE_SESSION_ID": LAUNCHING_SESSION,
                "ONEVCS_HOME": str(home),
                "ONEPIPELINE_RUNS_DIR": str(base / "runs"),
                "XDG_STATE_HOME": str(short_state.state_home(base)),
                "ONEAGENTGRAPH_STATE_DIR": str(base / "graph-state"),
                "ONEAGENTGRAPH_ONEHARNESS_BIN": str(oneharness_router),
                "REAL_ONEHARNESS_BIN": oneharness_bin,
                "ONEHARNESS_BIN_CLAUDE_CODE": str(claude_router),
                "ANTHROPIC_BASE_URL": endpoint.url,
                # The reviewer's Codex twin is spent, so its Claude twin answers here.
                "FAKE_CODEX_USAGE_LIMIT": "1",
                "ORCHESTRATOR_PHI_JUDGE_CONFIG": str(host.judge),
                "ORCHESTRATOR_PHI_ONEHARNESS_CONFIG": str(host.worker),
                "ONEFOLLOWUP_HOOKS__OWNER__SESSION": LAUNCHING_SESSION,
            }
            if anonymizer is None:
                # A launch puts this checkout's `.venv/bin`, which holds the pinned
                # oneanonymizer, ahead of every dispatch's PATH, so the stand-in is named.
                env["ORCHESTRATOR_PHI_ONEANONYMIZER"] = str(host.bin / "oneanonymizer")
            history = base / "history"
            plan_words.record(history, base=env)
            env[user_turns.HISTORY_DIR] = str(history)
            yield SealedLaunchWorld(host, endpoint, store, origin, publication, env, base)
    finally:
        endpoint.stop()
        shutil.rmtree(short, ignore_errors=True)
