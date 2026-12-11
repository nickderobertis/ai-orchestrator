"""The real `pre-push` hook in a checkout nothing provisioned: a publication's worktree.

A publication runs this repository's hook in a worktree `onevcs` cut for it, which no
session start ever ran in, and `scripts/nx.sh` installs nothing. So the hook provisions
the checkout through session setup's own provisioning before the gate. This journey runs
the tracked hook in a copy that arrives with neither `.venv` nor `node_modules`. It shows
the gate is reached over a toolchain that setup built, with every plan-store root its
budgets read, and that none of the session's host steps ran.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
from nx_workspace import (
    copy_working_tree,
    missing_plan_roots,
    pinned_nx_installation_problems,
    read_a_plan_graph,
)
from offline_installs import NO_NETWORK

#: Every way a caller points uv at an environment, or the hook at a comparison base,
#: dropped so the hook provisions the copy's own and compares against the base named here.
PROVIDED_ENVIRONMENT = (
    "UV_NO_SYNC",
    "UV_PROJECT_ENVIRONMENT",
    "VIRTUAL_ENV",
    "ORCHESTRATOR_COMPARISON_REMOTE",
    "ORCHESTRATOR_COMPARISON_BASE",
    "ONEVCS_COMPARISON_REMOTE",
    "ONEVCS_COMPARISON_BASE",
)
#: The copy's `llmlint.yml`, which the gate's first step — the real, model-free `llmlint
#: validate` of the copy's own `.venv` — refuses, so the gate ends there rather than
#: spending a judged turn.
UNREADABLE_LLMLINT_CONFIG = "rules: 7\n"
#: The file the decoy `llmlint` appends each call's arguments to.
DECOY_CALLS = "decoy-llmlint.calls"
#: What that refusal says of it.
LLMLINT_REFUSAL = "expected sequence start"


@dataclass(frozen=True)
class Pushed:
    """The copy the hook ran in, and what the hook said."""

    root: Path
    ran: subprocess.CompletedProcess[str]
    env: dict[str, str]
    #: Where the host-wide `llmlint` first on the hook's PATH records each call.
    decoy_calls: Path


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Journey", "-c", "user.email=j@example.invalid", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


@pytest.fixture(scope="module")
def pushed(tmp_path_factory: pytest.TempPathFactory) -> Pushed:
    """A copy of this checkout's tracked files, with no toolchain, after its real hook ran.

    The copy is committed and pushed to an origin of its own, so the hook compares the
    branch against a base it can resolve and finds no launch path changed, as a
    publication of a branch level with its base would. `UV_NO_SYNC=1` is in force, as it
    is under every recipe that publishes. The copy keeps this host's home, so its installs
    come from the host's caches and reach no index (`NO_NETWORK`), and it names its own
    state, caches and an empty sibling list.
    """
    base = tmp_path_factory.mktemp("pre-push")
    root = base / "checkout"
    root.mkdir()
    copy_working_tree(root)
    (root / "llmlint.yml").write_text(UNREADABLE_LLMLINT_CONFIG, encoding="utf-8")
    _git(root, "init", "-q", "--initial-branch", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "--no-verify", "-m", "seed")
    origin = base / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True, capture_output=True)
    _git(root, "remote", "add", "origin", str(origin))
    _git(root, "push", "-q", "--no-verify", "origin", "main")
    _git(root, "fetch", "-q", "origin")
    assert not (root / ".venv").exists() and not (root / "node_modules").exists()
    assert missing_plan_roots(root), "the copy arrived holding every plan root"

    # Another repository's host-wide `llmlint`, first on PATH: the gate runs the copy's own,
    # so this one records nothing.
    tools = base / "tools"
    tools.mkdir()
    llmlint = tools / "llmlint"
    llmlint.write_text(f'#!/bin/sh\necho "$*" >>"{base / DECOY_CALLS}"\nexit 0\n', encoding="utf-8")
    llmlint.chmod(0o755)
    listing = base / "checkouts"
    listing.write_text("", encoding="utf-8")
    for directory in ("oneagentgraph-state", "tmp"):
        (base / directory).mkdir()
    environment = {
        **{name: value for name, value in os.environ.items() if name not in PROVIDED_ENVIRONMENT},
        "UV_NO_SYNC": "1",
        **NO_NETWORK,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "ORCHESTRATOR_COMPARISON_BASE": "main",
        "ORCHESTRATOR_REPOS_BOOTSTRAP_CHECKOUTS": str(listing),
        "XDG_CACHE_HOME": str(base / "cache"),
        "XDG_STATE_HOME": str(base / "state"),
        "ONEVCS_HOME": str(base / "onevcs-home"),
        "ONEAGENTGRAPH_STATE_DIR": str(base / "oneagentgraph-state"),
        "TMPDIR": str(base / "tmp"),
        "UV_TOOL_DIR": str(base / "uv-tools"),
        "UV_TOOL_BIN_DIR": str(base / "uv-tool-bin"),
        "NX_DAEMON": "false",
    }
    ran = subprocess.run(
        [str(root / ".githooks" / "pre-push"), "origin", str(origin)],
        cwd=root,
        env=environment,
        input="",
        text=True,
        capture_output=True,
        check=False,
    )
    return Pushed(root=root, ran=ran, env=environment, decoy_calls=base / DECOY_CALLS)


def test_the_hook_provisions_an_unprovisioned_worktree_before_its_gate(pushed: Pushed) -> None:
    """The gate is reached, over a `.venv` and `node_modules` the hook's setup built."""
    root = pushed.root
    said = pushed.ran.stdout + pushed.ran.stderr

    # The gate ran, and ended at its first step: the copy's own llmlint refusing its config,
    # with the llmlint first on PATH never run.
    assert pushed.ran.returncode != 0, said
    assert LLMLINT_REFUSAL in pushed.ran.stderr, said
    assert "gate: llmlint validate failed" in pushed.ran.stderr, said
    assert not pushed.decoy_calls.exists(), pushed.decoy_calls.read_text(encoding="utf-8")
    # It did not end on the toolchain it found missing.
    assert "is not provisioned" not in said
    assert "no onebudgetspec is installed" not in said

    assert (root / ".venv" / "bin" / "python").is_file()
    assert os.access(root / ".venv" / "bin" / "onebudgetspec", os.X_OK)
    problems = pinned_nx_installation_problems(root)
    assert not problems, problems


def test_the_hooks_provisioning_runs_none_of_the_sessions_host_steps(pushed: Pushed) -> None:
    """A publication's hook provisions its checkout and starts no host sweep or sibling
    bootstrap, as a session start would."""
    stderr = pushed.ran.stderr

    assert "host-sweep:" not in stderr
    assert "host sweep" not in stderr
    assert "sibling checkout" not in stderr
    assert "repos-bootstrap" not in stderr


def test_the_hooks_provisioning_leaves_every_plan_root_its_budgets_read(pushed: Pushed) -> None:
    """Every `local-md` root `onetaskgraph.yaml` configures exists once the hook provisioned,
    so a gate budget reading the plan store measures rather than errors.

    The store refuses every read while any configured root is absent, which is how a
    publication of this repository was once refused: its worktree held no
    `.follow-ups/runs`, and `orchestrator:budgets` errored on the design-document graph's
    budgets. The read here is the one those budgets make, by the copy's own store CLI.
    """
    missing = missing_plan_roots(pushed.root)
    assert not missing, f"configured plan roots left missing: {missing}"
    read = read_a_plan_graph(pushed.root, pushed.env)
    assert read.returncode == 0, read.stdout + read.stderr


#: The steps `--provision-only` runs, in order: the checkout's own toolchain and nothing
#: about the host.
PROVISION_ONLY_STEPS = [
    "ensure_just",
    "install_project_dependencies",
    "create_plan_root",
    "install_bun",
    "install_workspace_dependencies",
    "report_npm_tools",
]
#: The fields every line of the timing record opens with.
RECORD_LINE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z pid=(?P<pid>\d+) entry=(?P<entry>\S+)"
    r" session=(?P<session>\S+) checkout=(?P<checkout>.+?) event=(?P<event>\S+)"
    r"(?: (?P<rest>.*))?$"
)


def test_the_hooks_provisioning_leaves_its_own_timing_record(pushed: Pushed) -> None:
    """The hook's `--provision-only` run records itself under the journey's own cache home:
    a provision-only entry with no session, its own steps only, and an end line."""
    record = Path(pushed.env["XDG_CACHE_HOME"]) / "ai-orchestrator" / "session-setup" / "timing.log"
    lines = [RECORD_LINE.match(line) for line in record.read_text(encoding="utf-8").splitlines()]
    assert all(lines), record.read_text(encoding="utf-8")
    parsed = [line for line in lines if line is not None]
    assert {line["pid"] for line in parsed} == {parsed[0]["pid"]}, "one invocation wrote it"
    assert {(line["entry"], line["session"]) for line in parsed} == {("provision-only", "-")}
    assert Path(parsed[0]["checkout"]) == pushed.root
    events = [line["event"] for line in parsed]
    assert events[0] == "begin" and events[-1] == "end", events
    steps = [
        dict(word.split("=", 1) for word in (line["rest"] or "").split())["step"]
        for line in parsed
        if line["event"] == "step"
    ]
    assert steps == PROVISION_ONLY_STEPS


#: The checkout's own llmlint and the release its provisioning holds it to, relative to a
#: checkout.
VENV_LLMLINT = Path(".venv") / "bin" / "llmlint"
LLMLINT_FLOOR = Path("config") / "llmlint.version"
#: The hook's own words when its provisioning refuses, naming the repair that reinstalls the
#: pinned llmlint.
REPAIR = (
    "pre-push: provisioning this checkout's pinned toolchain failed (session setup's words "
    "are above); run 'just bootstrap', then retry"
)


def _push_again(pushed: Pushed) -> subprocess.CompletedProcess[str]:
    """The real hook, run again in the journey's copy its first run provisioned."""
    return subprocess.run(
        [
            str(pushed.root / ".githooks" / "pre-push"),
            "origin",
            str(pushed.root.parent / "origin.git"),
        ],
        cwd=pushed.root,
        env=pushed.env,
        input="",
        text=True,
        capture_output=True,
        check=False,
    )


def _refused_before_the_gate(pushed: Pushed, ran: subprocess.CompletedProcess[str]) -> None:
    said = ran.stdout + ran.stderr
    assert ran.returncode != 0, said
    assert "running one real-harness smoke" not in said
    assert "gate: llmlint validate failed" not in said
    assert LLMLINT_REFUSAL not in said
    assert not pushed.decoy_calls.exists(), pushed.decoy_calls.read_text(encoding="utf-8")


def test_the_hook_refuses_a_checkout_llmlint_below_its_pinned_floor(pushed: Pushed) -> None:
    """With `config/llmlint.version` ahead of the release the copy's `.venv` holds, the hook's
    provisioning names the detected and required releases, the hook names the repair, and no
    gate step starts; the decoy first on PATH is never what it reads."""
    floor = pushed.root / LLMLINT_FLOOR
    pinned = floor.read_text(encoding="utf-8")
    installed = subprocess.run(
        [str(pushed.root / VENV_LLMLINT), "--version"], capture_output=True, text=True, check=True
    ).stdout.split()[-1]
    assert installed == pinned.strip(), (installed, pinned)
    major, minor, micro = (int(part) for part in installed.split("."))
    ahead = f"{major}.{minor}.{micro + 1}"
    floor.write_text(f"{ahead}\n", encoding="utf-8")
    try:
        ran = _push_again(pushed)
    finally:
        floor.write_text(pinned, encoding="utf-8")

    _refused_before_the_gate(pushed, ran)
    said = ran.stdout + ran.stderr
    assert f"expected 'llmlint {ahead}', got 'llmlint {installed}'" in ran.stderr, said
    assert ran.stderr.rstrip().endswith(REPAIR), said


def test_the_hook_refuses_a_checkout_without_its_own_llmlint(pushed: Pushed) -> None:
    """With the copy's `.venv` llmlint gone, the hook's provisioning names the release it
    requires, the hook names the same repair, and the llmlint first on PATH is never run."""
    own = pushed.root / VENV_LLMLINT
    kept = own.with_name("llmlint.kept")
    own.rename(kept)
    try:
        ran = _push_again(pushed)
    finally:
        kept.rename(own)

    _refused_before_the_gate(pushed, ran)
    said = ran.stdout + ran.stderr
    floor = (pushed.root / LLMLINT_FLOOR).read_text(encoding="utf-8").strip()
    assert f"expected 'llmlint {floor}' at {own}" in ran.stderr, said
    assert ran.stderr.rstrip().endswith(REPAIR), said
