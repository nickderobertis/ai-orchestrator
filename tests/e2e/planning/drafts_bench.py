"""A planning host whose plan's two nodes end as stacked draft change requests.

`route` and `docs` — `docs` behind `route` — each change the plan's repository through a
lifecycle session, and the repository is routed `change-open` with approvals required, so
each publication opens a draft change request kept for a person's review and the run settles
with both `done` as unlanded drafts, `docs`'s stacked on `route`'s. That is the state a plan
is in after its first launch, which the post-launch journeys update.

Everything is real but the paid model and the host's transport and decisioning: the recipes,
the engine, the plan store, the `design-approval` adapter and the onevcs lifecycle run as
installed in a copy of this checkout (`planning_bench`); the repository's origin is a bare
repository on disk reached through the fake `ssh` `scratch_identity` serves it with, and the
remote host's decisioning is `tests/e2e/fake_gh.py` at onevcs's own `ONEVCS_GH` seam.
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any, NamedTuple

import copied_clearance as road
import fake_gh
import onetaskgraph_user_layer
from copied_clearance import Launch, QualifiedId, Records
from drafting import STORE
from planning_bench import BOARD, Bench, bench, just, mark, run
from post_launch import said
from scratch_identity import PLANNING_FLOW_ORIGIN, seeded

#: The repository as the remote host names it, and its checkout aliases on this host.
REPOSITORY = PLANNING_FLOW_ORIGIN.split("/", 1)[1]
PUBLICATION, EXECUTION = "publication", "execution"
#: What the drafting double answers every codex turn with: a judge's acceptance and a
#: change request body drafter's answer at once, so either reads what it asks for.
ANSWER = json.dumps(
    {
        "completion": True,
        "reason": "the stand-in accepts",
        "body": "Adds the health route and its documentation.",
        "title_check": "keeps",
    }
)


class Drafts(NamedTuple):
    """One host: its bench, where the host's change requests are recorded, and the origin."""

    bench: Bench
    state: Path
    origin: Path


def drafts_bench(tmp: Path, oneharness_bin: str, session: str) -> Drafts:
    """A planning bench whose repository opens a draft change request per published node."""
    identity = seeded(
        tmp / "identity",
        publication=PUBLICATION,
        execution=EXECUTION,
        origin=PLANNING_FLOW_ORIGIN,
        visibility="public",
        reviewed=True,
    )
    state = tmp / "gh-state"
    origin = tmp / "identity" / "origin.git"
    home = onetaskgraph_user_layer.installed(tmp / "config-home", {"sources": {}})
    # llmlint: ignore[e2e_not_mocked] Only the remote host's decisioning, at onevcs's own seam.
    host = {
        "ONEVCS_GH": str(Path(fake_gh.__file__).resolve()),
        fake_gh.STATE_ENV: str(state),
        fake_gh.CALLS_ENV: str(tmp / "gh-calls.jsonl"),
        fake_gh.ORIGINS_ENV: json.dumps({REPOSITORY: str(origin)}),
    }
    bench_ = bench(
        tmp / "host",
        oneharness_bin,
        session,
        ONEVCS_HOME=str(identity.home),
        XDG_CONFIG_HOME=str(home),
        FAKE_CODEX_ANSWERS=json.dumps([ANSWER]),
        **identity.environment,
        **host,
    )
    return Drafts(bench_, state, origin)


def committing(marker: str, name: str, message: str) -> list[str]:
    """The commands a worker whose task carries ``marker`` runs: commit ``name``."""
    return [
        f'printf "%s\\n" "$ONEPIPELINE_RUN_ID" > {shlex.quote(name)}',
        f"git add {shlex.quote(name)}",
        f"git -c user.email=test@example.com -c user.name=test commit -qm {shlex.quote(message)}",
    ]


def mark_commit(bench_: Bench, marker: str, name: str, message: str) -> None:
    """Have the worker whose task carries ``marker`` commit ``name`` once per run."""
    mark(bench_, marker, *committing(marker, name, message))


def lifecycle(bench_: Bench, *tasks: QualifiedId) -> None:
    """Route each task through the repository's lifecycle, from its execution checkout."""
    for task in tasks:
        road.sh(
            bench_,
            f"{STORE} task update {task} --repository {PLANNING_FLOW_ORIGIN} --metadata "
            f"{shlex.quote('onepipeline.execution_checkout=' + json.dumps(EXECUTION))} "
            "--no-interactive > /dev/null",
        )


def launched_with_drafts(drafts: Drafts, native: str) -> tuple[QualifiedId, Records, Launch]:
    """A plan authored, designed, reviewed and copied to the board, its board copy approved,
    and launched there to settlement with `route` and `docs` as stacked drafts."""
    bench_ = drafts.bench
    plan = road.authored(bench_, native)
    road.designed(bench_, native)
    source = road.records(bench_, plan)
    lifecycle(bench_, source.route, source.docs)
    done = just(bench_, "review-plan", plan, BOARD)
    assert done.returncode == 0, said(done)
    copy = road.copied(bench_, plan, BOARD)
    mark_commit(bench_, "Do route.", "health.txt", "feat: add the health route")
    mark_commit(bench_, "Do docs.", "docs.txt", "docs: document the health route")
    road.approved_on_question(bench_, plan, native, BOARD, "planning")
    launch = road.launched(bench_, copy.project)
    assert launch.result.returncode == 0 and launch.run is not None, said(launch.result)
    return plan, copy, launch


def changes(drafts: Drafts) -> list[dict[str, Any]]:
    """Every change request the remote host recorded, by number."""
    found = sorted(
        fake_gh.records(drafts.state, REPOSITORY).glob("pr-*.json"),
        key=lambda path: int(path.stem.split("-")[1]),
    )
    return [json.loads(path.read_text(encoding="utf-8")) for path in found]


def settlements(bench_: Bench, run_id: str) -> dict[str, dict[str, Any]]:
    """Each node's settlement in ``run_id``, as `onepipeline status` reports it."""
    answered = run(bench_, "scripts/onepipeline.sh", "status", run_id, "--json", seconds=120)
    assert answered.returncode == 0, said(answered)
    nodes = json.loads(answered.stdout)["nodes"]
    return {str(node["id"]): node for node in nodes}


def journal(bench_: Bench, run_id: str) -> list[dict[str, Any]]:
    """Every record of ``run_id``'s journal."""
    path = bench_.runs / run_id / "events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def origin_log(drafts: Drafts, branch: str) -> list[str]:
    """The subjects of every commit ``branch`` holds on the origin."""
    done = run(drafts.bench, "git", "--git-dir", str(drafts.origin), "log", "--format=%s", branch)
    assert done.returncode == 0, said(done)
    return done.stdout.splitlines()
