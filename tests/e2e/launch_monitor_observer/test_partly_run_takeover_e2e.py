"""Cold launch recovery through the installed engine and the registered launch checks.

Only paid turns and the external GitHub transport are doubled. Each host has its own
runs, registry, clones and harness state; only the plan store and origin are shared.
"""

# Each journey here drives `just orchestrate` through the launch tier's own environment
# and node fixtures in test_orchestrate_launch_e2e, so it shares that tier's edge and
# its registered launch checks rather than standing behind one of its own.
# llmlint: ignore-file[expensive_tests_stay_behind_their_own_edge] Uses the launch tier's fixtures.

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

import pytest
from fake_backend import RUN_ON_MARKER_ENV
from project_fixtures import approve_design, project_from_plan
from scratch_identity import seeded
from served_dag_ui import the_recipe
from served_recipe import serve, stop_launch
from test_orchestrate_launch_e2e import SETTLES_UNWATCHED, _environment, _node
from waits import deadline
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

pytestmark = pytest.mark.usefixtures("module_tmpdir")
MARKER = "Continue the interrupted change."
ABSENT_DRIVER = object()


def command(environment: dict[str, str], *argv: str) -> subprocess.CompletedProcess[str]:
    """Run the operator's public interface, retaining its diagnostic evidence."""
    return subprocess.run(
        argv,
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(240),
        check=False,
    )


def succeeded(environment: dict[str, str], *argv: str) -> str:
    result = command(environment, *argv)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def wait_for(path: Path) -> None:
    limit = deadline(180)
    while time.monotonic() < limit:
        if path.exists():
            return
        time.sleep(0.1)
    raise AssertionError(f"worker never reached {path}")


def driver(environment: dict[str, str], project: str) -> object:
    shown = json.loads(
        succeeded(environment, "just", "plans", "project", "show", project, "--json")
    )
    return shown["items"][0]["item"]["metadata"].get("onepipeline.driver", ABSENT_DRIVER)


def review(environment: dict[str, str], project: str) -> None:
    reviewing = {
        **environment,
        "FAKE_CODEX_ANSWERS": json.dumps(
            [json.dumps({"completion": True, "reason": "the scripted reviewer passes the plan"})]
        ),
    }
    succeeded(reviewing, "just", "review-plan", project)


def test_takeover_cannot_turn_a_refused_first_launch_into_approval(
    tmp_path: Path, oneharness_bin: str
) -> None:
    environment = _environment(tmp_path, oneharness_bin)
    plan = tmp_path / "unapproved.json"
    plan.write_text(json.dumps({"schema_version": 3, "tasks": [_node(id="unapproved-work")]}))
    project = project_from_plan(plan, approve=False, environment=environment)
    review(environment, project)
    for _ in range(2):
        refused = command(
            environment, "just", "orchestrate", project, "--take-over", *SETTLES_UNWATCHED
        )
        said = refused.stdout + refused.stderr
        assert refused.returncode != 0, said
        assert "design-approval" in said, said
        assert driver(environment, project) is ABSENT_DRIVER
    questions = succeeded(environment, "just", "human-items", "list", "--all", "--full", "--json")
    assert "design-approval" in questions and "approve" in questions, questions


@pytest.mark.parametrize("saved", [True, False], ids=["origin-branch", "missing-origin"])
def test_partly_run_plan_takeover(tmp_path: Path, oneharness_bin: str, saved: bool) -> None:
    """A cold host skips finished work and continues or explicitly restarts the worker."""
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    # llmlint: ignore[e2e_not_mocked] Only external hosting transport is doubled, as permitted.
    identity = seeded(first, origin="github.com/acme-corp/hosted")
    old = _environment(first, oneharness_bin)
    old.update(identity.environment)
    old["ONEVCS_HOME"] = str(identity.home)
    old["ONEPIPELINE_CLAIM_INTERVAL_SECONDS"] = "1"
    old["ONEPIPELINE_CANCEL_GRACE_SECONDS"] = "1"
    # llmlint: ignore[e2e_not_mocked] Only the permitted GitHub API transport is doubled.
    old["ONEVCS_GH"] = str(REPO_ROOT / "tests/e2e/fake_gh.py")
    old["FAKE_GH_STATE"] = str(tmp_path / "hosting")
    old["FAKE_GH_ORIGIN"] = str(first / "origin.git")
    old["FAKE_GH_CALLS"] = str(tmp_path / "hosting-calls.jsonl")
    reached = first / "worker.json"
    instruction = first / "commands.json"
    worker = (
        "import json,os,pathlib,subprocess,time; "
        "p=pathlib.Path('earlier-work'); p.write_text('committed on the lost host'); "
        "subprocess.run(['git','add','earlier-work'],check=True); "
        "subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.com',"
        "'commit','-m','feat: retain interrupted work'],check=True); "
        + ("subprocess.run(['git','push','origin','HEAD'],check=True); " if saved else "")
        + f"pathlib.Path({str(reached)!r}).write_text(json.dumps({{'cwd':os.getcwd(),"
        "'pid':os.getpid(),'head':subprocess.check_output(['git','rev-parse','HEAD'],"
        "text=True).strip()})); time.sleep(600)"
    )
    instruction.write_text(json.dumps({MARKER: [["python3", "-c", worker]]}))
    old[RUN_ON_MARKER_ENV] = str(instruction)
    plan = tmp_path / "partial.json"
    plan.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "name": "partial-takeover",
                "tasks": [
                    _node(id="finished"),
                    _node(
                        id="interrupted",
                        deps=["finished"],
                        repo="github.com/acme-corp/hosted",
                        execution_checkout="execution",
                        body="Recover the interrupted change.",
                        task=f"## What\n{MARKER}\n\n## Why\nRecover work.\n\n"
                        "## Acceptance criteria\n- Reported.",
                    ),
                ],
            }
        )
    )
    project = project_from_plan(plan, approve=False, environment=old)
    review(old, project)
    # The real question flow is covered by planning/test_design_url_step_output_e2e.py.
    # llmlint: ignore[tests_mirror_real_usage] No planning run exists to bind an approval question.
    approve_design(project, old)
    run = "partial-takeover"
    with (first / "stdout").open("w+") as out, (first / "stderr").open("w+") as err:
        process = serve(
            ["just", "orchestrate", project, *SETTLES_UNWATCHED],
            old,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
        )
        try:
            wait_for(reached)
            receipt = json.loads(reached.read_text())
            # Abrupt loss, without the orderly shutdown that would preserve this work.
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=e2e_timeout(30))
            with contextlib.suppress(ProcessLookupError):
                os.kill(receipt["pid"], signal.SIGKILL)

            cold = _environment(second, oneharness_bin)
            cold.update(identity.environment)
            for key in ("ONEVCS_GH", "FAKE_GH_STATE", "FAKE_GH_ORIGIN", "FAKE_GH_CALLS"):
                cold[key] = old[key]
            cold["ONEVCS_HOME"] = str(second / "onevcs")
            cold["ONEPIPELINE_CLAIM_INTERVAL_SECONDS"] = "1"
            cold["ONEPIPELINE_CANCEL_GRACE_SECONDS"] = "1"
            cold["XDG_CONFIG_HOME"] = str(second / "config")
            manifest = second / "checkouts"
            clones = [second / "publication", second / "execution"]
            for clone in clones:
                succeeded(cold, "git", "clone", "git@github.com:acme-corp/hosted.git", str(clone))
            manifest.write_text("".join(f"{clone}\n" for clone in clones))
            succeeded(
                cold,
                "just",
                "repos-apply",
                "--checkouts",
                str(manifest),
                "--rules",
                str(first / "onevcs.rules.yml"),
            )
            assert not Path(cold["ONEPIPELINE_RUNS_DIR"]).exists()
            assert not (second / "onevcs/workspaces").exists()
            prior_driver = driver(cold, project)
            assert isinstance(prior_driver, dict), prior_driver
            refused = command(cold, "just", "orchestrate", project, *SETTLES_UNWATCHED)
            said = refused.stdout + refused.stderr
            print(said)
            assert refused.returncode != 0, said
            assert "project driven elsewhere refused" in said, said
            assert "since" in said and "--take-over" in said and project in said, said
            for text in (prior_driver["run"], prior_driver["host"], prior_driver["claimed_at"]):
                assert text in said, said
            exact = (
                f" start --launch-config {REPO_ROOT}/config/onepipeline.launch.yaml "
                f"{project} {' '.join(SETTLES_UNWATCHED)} "
                "--review-reply-graph graphs/review-reply.yaml --label kind=main --take-over"
            )
            assert exact in said, said

            listed = json.loads(
                succeeded(
                    cold,
                    "just",
                    "plans",
                    "task",
                    "list",
                    "--source",
                    project.split(":")[0],
                    "--project",
                    project,
                    "--json",
                )
            )
            task = next(
                entry
                for entry in listed["items"]
                if entry["item"]["metadata"]["onepipeline.id"] == "interrupted"
            )
            original = second / "original.md"
            original.write_text(task["item"]["content"])
            tampered = second / "tampered.md"
            tampered.write_text(task["item"]["content"] + "\nAn unreviewed requirement.\n")
            succeeded(
                cold, "just", "plans", "task", "update", task["id"], "--body-file", str(tampered)
            )
            invalid = command(
                cold, "just", "orchestrate", project, "--take-over", *SETTLES_UNWATCHED
            )
            assert invalid.returncode != 0, invalid.stdout + invalid.stderr
            assert "plan-review" in invalid.stdout + invalid.stderr
            assert not Path(cold["ONEPIPELINE_RUNS_DIR"]).exists()
            assert driver(cold, project) == prior_driver
            succeeded(
                cold, "just", "plans", "task", "update", task["id"], "--body-file", str(original)
            )

            observed = second / "worker.json"
            resumed = (
                "import json,pathlib,subprocess; "
                f"pathlib.Path({str(observed)!r}).write_text(json.dumps({{"
                "'earlier':pathlib.Path('earlier-work').exists(),"
                "'head':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()})); "
                "pathlib.Path('resumed-work').write_text('finished by the replacement'); "
                "subprocess.run(['git','add','resumed-work'],check=True); "
                "subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.com',"
                "'commit','-m','feat: finish recovered work'],check=True)"
            )
            instructions = second / "commands.json"
            instructions.write_text(json.dumps({MARKER: [["python3", "-c", resumed]]}))
            cold[RUN_ON_MARKER_ENV] = str(instructions)
            taken = command(cold, "just", "orchestrate", project, "--take-over", *SETTLES_UNWATCHED)
            said = taken.stdout + taken.stderr
            print(said)
            assert taken.returncode == 0, said
            last_driver = driver(cold, project)
            assert isinstance(last_driver, dict), last_driver
            assert last_driver["record_version"] == 1 and last_driver["released"] is True
            new_run = last_driver["run"]
            runs_root = Path(cold["ONEPIPELINE_RUNS_DIR"])
            records = [
                json.loads(line)
                for line in (runs_root / new_run / "events.jsonl").read_text().splitlines()
            ]
            takeover = next(record for record in records if record["kind"] == "driver-taken-over")
            previous = takeover["payload"]["previous"]
            assert previous["record_version"] == 1 and previous["released"] is False, previous
            if not saved:
                assert takeover["payload"]["restarting"] == ["interrupted"], takeover
            with the_recipe(runs_root) as api:
                detail = api.get(f"/api/v2/runs/{new_run}")
                assert detail.status == 200, detail.body
                assert new_run in detail.body.decode(), detail.body
                page = api.get(f"/api/v2/runs/{new_run}/timeline/events?scope=run&limit=100")
                assert page.status == 200, page.body
                assert "driver-taken-over" in page.body.decode(), page.body
                assert prior_driver["host"] in page.body.decode(), page.body
            wait_for(observed)
            continued = json.loads(observed.read_text())
            assert continued["earlier"] is saved, continued
            if saved:
                assert continued["head"] == receipt["head"], continued
                assert "restarting task 'interrupted'" not in said, said
            else:
                for text in (
                    "restarting task 'interrupted'",
                    "task base",
                    prior_driver["host"],
                    "transcript",
                ):
                    assert text in said, said
            results = json.loads(succeeded(cold, "just", "results", new_run, "--json"))
            nodes = {node["id"]: node for node in results["nodes"]}
            assert nodes["finished"]["status"] == "done", results
            assert "continues 1 settled node from the store" in said, said
            assert re.search(r"graph:finished\s+node-dispatched", said) is None, said
            assert re.search(r"graph:interrupted\s+node-dispatched", said), said
            assert nodes["interrupted"]["status"] == "done", results
            if saved:
                worktree = Path(receipt["cwd"])
                (worktree / "old-extra").write_text("retained on the returning host")
                succeeded(old, "git", "-C", str(worktree), "add", "old-extra")
                succeeded(
                    old,
                    "git",
                    "-C",
                    str(worktree),
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.com",
                    "commit",
                    "-m",
                    "feat: retain returning host extra work",
                )
                old[RUN_ON_MARKER_ENV] = str(instructions)
                returned = command(old, "just", "orchestrate", "--adopt", run)
                print(returned.stdout + returned.stderr)
                assert returned.returncode == 3, returned.stdout + returned.stderr
                assert "superseded" in returned.stdout + returned.stderr
                assert driver(cold, project) == last_driver
                assert (worktree / "old-extra").exists()
                base = succeeded(
                    cold, "git", "--git-dir", str(first / "origin.git"), "ls-tree", "main"
                )
                assert "old-extra" not in base, base
        finally:
            stop_launch(run, old, process)
            if "cold" in locals():
                stop_launch(new_run if "new_run" in locals() else run, cold)
