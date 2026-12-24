"""`just follow-ups` over a batch its verifying agent leaves unsound.

The engine records a finished run and three follow-ups are drafted against it through the
installed onefollowup. `just follow-ups` then launches the real follow-up plan, whose steps are
the pinned `onefollowup prepare|check|publish|settle`; only the paid model is doubled. The
agent validates and copies the first draft's ticket, answers that draft, and ends its turn with
the other two unanswered. So a write is staged when the `check` step runs, and what keeps it off
the destination is that step failing. A batch whose every input is answered is
`test_follow_ups_e2e.py`'s.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import follow_up_filing
import follow_up_store
import short_state
from harness_indirections import established_indirections
from project_fixtures import helper
from scratch_identity import seeded
from test_follow_ups_e2e import ABOUT, INHERITED, INHERITED_PREFIXES, VERIFY_MARKER
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

FAKE_CODEX = helper("fake_codex.py")
PAID_PROVIDER_GUARD = helper("no-paid-provider")
AGENT = Path(__file__).with_name("scripted_agent.py")
INDIRECTION_CALLER = "tests/e2e/follow_ups/test_follow_up_unsound_batch_e2e.py"
SESSION = "e2e-follow-ups-unsound"

#: The root cause of the one draft the agent answers, and of the two it leaves.
ANSWERED = "cursor-skips-last-page"
UNANSWERED = ("theme-resets", "zoom-resets")


def _environment(root: Path) -> tuple[dict[str, str], follow_up_store.Store]:
    inherited = {
        name: value
        for name, value in os.environ.items()
        if name not in INHERITED and not name.startswith(INHERITED_PREFIXES)
    }
    store = follow_up_store.isolated(root)
    environment = store.over(inherited)
    environment["CLAUDE_CODE_SESSION_ID"] = SESSION
    environment["ONEVCS_HOME"] = str(seeded(root / "identity", public=(ABOUT,)).home)
    environment["ONEPIPELINE_RUNS_DIR"] = str(root / "runs")
    environment["XDG_STATE_HOME"] = str(short_state.state_home(root))
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment["ONEHARNESS_BIN_CODEX"] = str(FAKE_CODEX)
    environment["PATH"] = f"{PAID_PROVIDER_GUARD}{os.pathsep}{environment['PATH']}"
    environment.update(established_indirections(INDIRECTION_CALLER))
    return environment, store


def _just(
    environment: Mapping[str, str], *arguments: str, seconds: int = 300
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - this checkout's own recipes
        ["just", *arguments],  # noqa: S607 - `just` from the search path, as a manager runs it
        cwd=REPO_ROOT,
        env=dict(environment),
        text=True,
        capture_output=True,
        timeout=e2e_timeout(seconds),
        check=False,
    )


def test_inputs_left_unanswered_fail_the_run_at_check_and_publish_nothing(tmp_path: Path) -> None:
    environment, store = _environment(tmp_path)
    batch = f"left-unanswered-{os.getpid()}"
    drafting = environment | {"ONEFOLLOWUP_HOOKS__OWNER__SESSION": SESSION}
    follow_up_filing.finished_run(drafting, tmp_path, batch)
    for cause in (ANSWERED, *UNANSWERED):
        follow_up_filing.ok(
            drafting,
            ["onefollowup", "draft", "--batch", batch, "--title", f"The {cause} drafted"]
            + ["--repository", ABOUT],
            follow_up_filing.DRAFT_BODY,
        )
    commands = tmp_path / "agent-commands.json"
    turn = [sys.executable, str(AGENT), "leave-unanswered", str(REPO_ROOT), batch, ANSWERED]
    commands.write_text(json.dumps({VERIFY_MARKER: [turn]}), encoding="utf-8")
    ran = tmp_path / "agent-ran.jsonl"
    environment["FAKE_CODEX_RUN_ON_MARKER"] = str(commands)
    environment["FAKE_CODEX_RUN_ON_MARKER_LOG"] = str(ran)
    follow_up = f"{batch}-follow-ups"

    try:
        launched = _just(environment, "follow-ups", batch)
        assert launched.returncode == 0, launched.stdout + launched.stderr
        assert f"follow-up run: {follow_up};" in launched.stdout, launched.stdout
        watched = _just(
            environment, "watch", follow_up, "--until", "settled", "--timeout", "600", seconds=660
        )
        read = _just(environment, "results", follow_up, "--json", seconds=60)
    finally:
        if (tmp_path / "runs" / follow_up).exists():
            _just(environment, "stop", follow_up, seconds=60)

    assert read.stdout.strip(), watched.stdout + watched.stderr + read.stderr
    nodes = {str(node["id"]): node for node in json.loads(read.stdout)["nodes"]}
    assert {name: node["status"] for name, node in nodes.items()} == {
        "prepare": "done",
        "verify": "done",
        "check": "failed",
        "publish": "skipped",
        "settle": "skipped",
    }, nodes
    said = f"batch `{batch}` is not sound: {len(UNANSWERED)} problems stand"
    assert said in str(nodes["check"].get("detail")), nodes["check"]
    assert not list((store.board / "tasks").glob("*.md")), sorted(store.board.rglob("*"))
    # The agent's own turn succeeded, so the ticket it copied was staged for `publish` to send.
    (turned,) = [json.loads(line) for line in ran.read_text(encoding="utf-8").splitlines()]
    assert turned["status"] == 0, turned
