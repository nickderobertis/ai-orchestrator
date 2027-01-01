"""`just follow-ups-answer-comments` over comments on the tickets of two owning batches.

`onefollowup comments answer` owns the pass: it gathers each person's comment for the batch
that filed its ticket, runs the `comments.launch_command` `onefollowup.yaml` configures —
`just follow-ups-answer-batch <batch> <feedback>` — once per batch, settles every batch that
succeeded and names each comment left unanswered. This module holds this host's half: that the
recipe runs that verb in a flow, that each batch's feedback plan is rendered from
`templates/follow-up-feedback.md.j2` with its answering task through the host's
`follow-up-task` template layer and joins the flow, and what a manager sees when one batch's
run fails.

Each case files three tickets through onefollowup's own verbs — `draft`, `prepare` with the
configured `batch_preparing` hook over a recorded run root, the follow-up agent's choices
(`scripted_agent.py file`), `publish` and `settle` — so onefollowup holds each as filed by a
batch of this host. One batch files one ticket on a local destination standing in for the
board; the other files one there and one about a second repository, which the destination's
routes send to the stand-in store's private `routed` board, as this host's routes file a
private repository's tickets on a private board. A person then comments on each ticket. The
private board is a board group of its own, so the batch owning tickets on both boards is
launched once per group, its private board's comments apart from the destination's. **The
paid model alone is doubled**: `tests/e2e/fake_codex.py` runs the follow-up agent's turn as
`scripted_agent.py feedback` for its batch, the real store and onefollowup verbs answering
each comment. In the failing case the provider dies on one batch's every turn, the way
`FAKE_CODEX_UNAVAILABLE_ATTEMPTS` kills a launch, so that batch's feedback run fails while
the other's runs.

Each feedback run is listed under the project of the run whose public id its batch is. One
batch's run is placed by a label overlay, the other keeps the project it was launched from, and
in the failing case the record of the other batch's run is gone from the runs root.

The recipe's own arguments and environment are held in a throwaway checkout of the real
`justfile` and the scripts the recipe and `scripts/onepipeline.sh flow run` read, where the
published onefollowup and engine are doubled at their installed binaries and record what they
were handed: `--since` reaches `onefollowup
comments answer` on the dry run and through the flow, in either order, anything else is
refused with the usage line before anything runs, and a credential the checkout's root `.env`
alone defines reaches onefollowup on both paths, a name already exported winning.

llmlint: ignore-file[test_tiers_split_by_project_not_by_marker] `xdist_group` selects an xdist
worker under this project's `--dist loadgroup`, keeping each module-scoped pass on one
worker; it selects no test tier.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple, NewType

import boundary_home
import follow_up_filing
import follow_up_store
import follow_up_variables
import pytest
import short_state
from harness_indirections import established_indirections
from project_fixtures import helper
from waits import timeout as e2e_timeout

from orchestrator import npm_installs
from orchestrator.root import REPO_ROOT

pytestmark = [pytest.mark.usefixtures("module_tmpdir")]

FAKE_BACKEND = helper("fake_backend.py")
FAKE_CODEX = helper("fake_codex.py")
PAID_PROVIDER_GUARD = helper("no-paid-provider")
AGENT = Path(__file__).with_name("scripted_agent.py")
INDIRECTION_CALLER = "tests/e2e/follow_ups/test_follow_up_comments_e2e.py"
SESSION = "e2e-follow-up-comments"
ABOUT = "github.com/nickderobertis/some-service"
#: The repository the destination's routes send to the `routed` board.
ROUTED_ABOUT = "github.com/nickderobertis/other-service"

#: What an enclosing dispatch exports that would decide these invocations for them.
INHERITED_PREFIXES = ("ONEFOLLOWUP_",)
INHERITED = (
    "ONEPIPELINE_LAUNCHER",
    "ONEPIPELINE_LAUNCHER_SESSION",
    "ONEPIPELINE_RUN_ID",
    "ONEPIPELINE_RUN_ROOT",
    "ONEPIPELINE_NODE_ID",
    "ONEPIPELINE_NODE_SCRATCH_DIR",
    "ONEPIPELINE_FLOW",
    "ONEPIPELINE_HOOK",
    "ONEVCS_SESSION",
    "ORCHESTRATOR_ASK_MANAGER",
    "ONETASKGRAPH_DEFAULT_SOURCES",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_SESSION_ID",
    "CODEX_THREAD_ID",
    "CODEX_SESSION_ID",
    *follow_up_variables.all_names(),
    follow_up_store.RUNS_ROOT,
)

#: A follow-up batch: the public id of the run whose drafts it holds.
BatchId = NewType("BatchId", str)
#: The id the store gave a comment on a ticket.
CommentId = NewType("CommentId", str)

#: A root cause a batch files one ticket for.
RootCause = NewType("RootCause", str)

ALPHA, BETA = BatchId("alpha-batch"), BatchId("beta-batch")
#: The beta batch's root cause whose ticket the routes send to the `routed` board.
ROUTED_CAUSE = RootCause("beta-routed-cause")
#: The two owning batches, each filing a ticket on the destination for a root cause of its
#: own, each mapped to the repository it is about; beta also files one on the `routed` board,
#: so it owns tickets on both boards.
BATCHES: dict[BatchId, dict[RootCause, str]] = {
    ALPHA: {RootCause("alpha-root-cause"): ABOUT},
    BETA: {RootCause("beta-root-cause"): ABOUT, ROUTED_CAUSE: ROUTED_ABOUT},
}
#: Every root cause filed, each with the batch that filed it.
CAUSES = {cause: batch for batch, causes in BATCHES.items() for cause in causes}
#: The board group onefollowup gives the `routed` board, declared private, and the one every
#: other board shares, as it names each group's feedback file `<stamp>.<group>.md`.
PRIVATE_GROUP, SHARED_GROUP = f"private-{follow_up_store.ROUTED}", "shared"
#: The project a label overlay lists the alpha batch's run under, as a manager moves a run.
LABELLED_PROJECT = "authoring:the-plan-alpha-ran-for"
#: What the person asks on each ticket.
QUESTION = "Why is this high and not medium?\n"
#: The follow-up agent's task names its batch so, which keys each scripted turn to its batch.
FEEDBACK_MARKER = "Answer the people's comments on batch `{batch}`"


class Filed(NamedTuple):
    """One filed ticket: the batch that filed it, and the source and file holding it."""

    batch: BatchId
    source: str
    item: Path


class Ticket(NamedTuple):
    """One filed ticket, the source holding it, and the person's comment on it."""

    batch: BatchId
    source: str
    item: Path
    comment: CommentId


class Pass(NamedTuple):
    """One case: its environment, the tickets, and what the recipe did."""

    environment: dict[str, str]
    store: follow_up_store.Store
    runs: Path
    tickets: dict[RootCause, Ticket]
    answered: subprocess.CompletedProcess[str]
    gathered_after: dict[str, object]


def _environment(root: Path, oneharness_bin: str) -> tuple[dict[str, str], follow_up_store.Store]:
    inherited = {
        name: value
        for name, value in os.environ.items()
        if name not in INHERITED and not name.startswith(INHERITED_PREFIXES)
    }
    # The repository the tickets are about is registered public, as the store classifies a
    # ticket by its repository and a private one never reaches a destination declared public.
    environment = boundary_home.environment(
        inherited, boundary_home.registered_home(root, public=(ABOUT, ROUTED_ABOUT))
    )
    store = follow_up_store.isolated(root, routed=(ROUTED_ABOUT,))
    environment = store.over(environment)
    environment["CLAUDE_CODE_SESSION_ID"] = SESSION
    environment["ONEFOLLOWUP_HOOKS__OWNER__SESSION"] = SESSION
    environment["ONEPIPELINE_RUNS_DIR"] = str(root / "runs")
    environment["XDG_STATE_HOME"] = str(short_state.state_home(root))
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment["ONEAGENTGRAPH_ONEHARNESS_BIN"] = str(FAKE_BACKEND)
    environment["REAL_ONEHARNESS_BIN"] = oneharness_bin
    # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
    environment["ONEHARNESS_BIN_CODEX"] = str(FAKE_CODEX)
    environment["PATH"] = (
        f"{PAID_PROVIDER_GUARD}{os.pathsep}{REPO_ROOT / '.venv' / 'bin'}{os.pathsep}"
        f"{REPO_ROOT / 'node_modules' / '.bin'}{os.pathsep}{environment['PATH']}"
    )
    environment.update(established_indirections(INDIRECTION_CALLER))
    return environment, store


def _ran(
    environment: Mapping[str, str], argv: list[str], *, stdin: str = "", seconds: int = 300
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - this checkout's recipes and the installed verbs
        argv,
        cwd=REPO_ROOT,
        env=dict(environment),
        input=stdin,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(seconds),
        check=False,
    )


def _ok(environment: Mapping[str, str], argv: list[str], stdin: str = "") -> str:
    ran = _ran(environment, argv, stdin=stdin)
    assert ran.returncode == 0, f"{argv}: {ran.stdout}{ran.stderr}"
    return ran.stdout


def _filed(
    environment: dict[str, str], store: follow_up_store.Store, root: Path
) -> dict[RootCause, Filed]:
    """File each batch's tickets through onefollowup's own verbs; answer where each landed."""
    for batch, causes in BATCHES.items():
        follow_up_filing.file_tickets(environment, root, batch, causes)
    found: dict[RootCause, Filed] = {}
    boards = {follow_up_store.DESTINATION: store.board, follow_up_store.ROUTED: store.routed}
    for source, board in boards.items():
        for item in (board / "tasks").glob("*.md"):
            front = item.read_text("utf-8").split("\n---\n", 1)[0]
            for cause, batch in CAUSES.items():
                if follow_up_filing.title(cause, BATCHES[batch][cause]) in front:
                    found[cause] = Filed(batch, source, item)
    landed = sorted(path.relative_to(store.directory) for path in store.directory.rglob("*.md"))
    assert sorted(found) == sorted(CAUSES), landed
    # The routes sent the routed repository's ticket to the `routed` board, and only that one.
    assert {cause: filed.source for cause, filed in found.items()} == {
        cause: follow_up_store.ROUTED if cause == ROUTED_CAUSE else follow_up_store.DESTINATION
        for cause in CAUSES
    }, landed
    return found


def _commented(
    environment: Mapping[str, str], store: follow_up_store.Store, filed: Filed
) -> CommentId:
    """A person's comment on ``filed``'s ticket, through the store; answer its id."""
    added = subprocess.run(  # noqa: S603 - a person writing through the store
        ["onetaskgraph", "task", "comment", "add", f"{filed.source}:{filed.item.stem}"]
        + ["--author", "alice", "--json", "--no-interactive"],
        cwd=store.directory,
        env=dict(environment),
        input=QUESTION,
        text=True,
        capture_output=True,
        check=False,
    )
    assert added.returncode == 0, added.stdout + added.stderr
    return CommentId(str(json.loads(added.stdout)["id"]))


def _scripted(root: Path, environment: dict[str, str], failing: BatchId | None) -> None:
    """Key the follow-up agent's turn for each batch to the commands it runs; the provider
    dies on every turn of ``failing``'s, the way a launch that started and then failed does."""
    script = root / "agent-commands.json"
    keyed = {
        FEEDBACK_MARKER.format(batch=batch): (
            [["bash", "-c", "kill -KILL $PPID"]]
            if batch == failing
            else [[sys.executable, str(AGENT), "feedback", str(REPO_ROOT), batch]]
        )
        for batch in BATCHES
    }
    script.write_text(json.dumps(keyed), encoding="utf-8")
    environment["FAKE_CODEX_RUN_ON_MARKER"] = str(script)
    environment["FAKE_CODEX_RUN_ON_MARKER_LOG"] = str(root / "agent-ran.jsonl")


def _gathered(environment: Mapping[str, str]) -> dict[str, object]:
    answer: dict[str, object] = json.loads(
        _ok(environment, ["onefollowup", "comments", "gather", "--dry-run"])
    )
    return answer


def _stop_feedback_runs(environment: Mapping[str, str], runs: Path) -> None:
    for path in runs.glob("*-answers-*"):
        _ran(environment, ["just", "stop", path.name], seconds=60)


def _pass(
    root: Path, oneharness_bin: str, failing: BatchId | None, forgotten: BatchId | None = None
) -> Pass:
    """One comment pass; ``forgotten``'s run is gone from the runs root before it starts."""
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    environment, store = _environment(root, oneharness_bin)
    runs = root / "runs"
    filed = _filed(environment, store, root)
    tickets = {
        cause: Ticket(*one, _commented(environment, store, one)) for cause, one in filed.items()
    }
    _scripted(root, environment, failing)
    engine = "scripts/onepipeline.sh"
    _ok(environment, [engine, "label", ALPHA, f"--group={LABELLED_PROJECT}"])
    if forgotten is not None:
        shutil.rmtree(runs / forgotten)
    try:
        answered = _ran(environment, ["just", "follow-ups-answer-comments"], seconds=900)
        return Pass(environment, store, runs, tickets, answered, _gathered(environment))
    finally:
        _stop_feedback_runs(environment, runs)


@pytest.fixture(scope="module")
def answered(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Pass:
    return _pass(tmp_path_factory.mktemp("comments-answered"), oneharness_bin, None)


@pytest.fixture(scope="module")
def one_failed(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Pass:
    return _pass(tmp_path_factory.mktemp("comments-one-failed"), oneharness_bin, ALPHA, BETA)


def _replies(ticket: Ticket) -> int:
    return ticket.item.read_text("utf-8").count(f'kind="reply" answers="{ticket.comment}"')


def _feedback_runs(case: Pass) -> dict[BatchId, dict[str, str]]:
    """Each feedback run under the runs root, by the batch it answers and then the board group
    whose feedback file it answers: `just follow-ups-answer-batch` names a run for its batch
    and its file, `<stamp>.<group>.md`, as `<batch>-answers-<stamp>-<group>`."""
    found: dict[BatchId, dict[str, str]] = {}
    for path in sorted(case.runs.glob("*-answers-*")):
        batch = next(one for one in BATCHES if path.name.startswith(f"{one}-answers-"))
        group = path.name.removeprefix(f"{batch}-answers-").partition("-")[2]
        assert group not in found.get(batch, {}), sorted(case.runs.iterdir())
        found.setdefault(batch, {})[group] = path.name
    return found


def _runs(case: Pass) -> dict[str, BatchId]:
    """Every feedback run, each with the batch it answers."""
    return {run: batch for batch, groups in _feedback_runs(case).items() for run in groups.values()}


def _launch(case: Pass, run: str) -> dict[str, object]:
    record: dict[str, object] = json.loads((case.runs / run / "launch.json").read_text("utf-8"))
    return record


def _nodes(case: Pass, run: str) -> dict[str, str]:
    read = _ran(case.environment, ["just", "results", run, "--json"], seconds=60)
    assert read.returncode == 0, read.stdout + read.stderr
    return {str(node["id"]): str(node["status"]) for node in json.loads(read.stdout)["nodes"]}


def _listed_under(case: Pass, run: str) -> str | None:
    """The project the installed engine lists ``run`` under, through `status --json`."""
    shown = _ok(case.environment, ["scripts/onepipeline.sh", "status", run, "--json"])
    group: str | None = json.loads(shown)["group"]
    return group


class FeedbackPlan(NamedTuple):
    """A feedback plan as the store holds it: its own record and its tasks' records."""

    project: dict[str, Any]
    tasks: list[dict[str, Any]]


def _project(case: Pass, run: str) -> FeedbackPlan:
    """The feedback plan ``run`` was launched from, with its one task, as the store holds them."""
    project = str(_launch(case, run)["project"])
    shown = json.loads(
        _ok(case.environment, ["onetaskgraph", "project", "show", project, "--json"])
    )
    listed = json.loads(
        _ok(
            case.environment,
            ["onetaskgraph", "task", "list", "--source", "follow-up-runs", "--project", project]
            + ["--json", "--no-interactive"],
        )
    )
    return FeedbackPlan(shown["items"][0]["item"], [one["item"] for one in listed["items"]])


#: Where a gathering starts on a destination no comment pass has settled on.
UNSETTLED = "no watermark yet: every comment"


def _after(case: Pass) -> dict[str, object]:
    """The snapshot a dry gathering after the pass wrote, as onefollowup recorded it."""
    snapshot = Path(str(case.gathered_after["snapshot"])) / "snapshot.json"
    held: dict[str, object] = json.loads(snapshot.read_text("utf-8"))
    return held


def _still_selected(case: Pass) -> set[CommentId]:
    """Which of the people's comments a dry gathering after the pass still selects to answer."""
    selection = json.dumps(_after(case)["selection"])
    return {ticket.comment for ticket in case.tickets.values() if ticket.comment in selection}


def _starts_from(case: Pass, board: str = follow_up_store.DESTINATION) -> str:
    """Where that gathering starts on ``board``: only a settle moves its watermark."""
    starts = _after(case)["starts"]
    assert isinstance(starts, dict), starts
    return str(starts[board]["origin"])


@pytest.mark.xdist_group("follow-up-comments")
def test_dry_run_reports_exactly_what_onefollowups_dry_gathering_reports(tmp_path: Path) -> None:
    environment, store = _environment(tmp_path, "")
    filed = _filed(environment, store, tmp_path)
    for one in filed.values():
        _commented(environment, store, one)

    recipe = _ran(environment, ["just", "follow-ups-answer-comments", "--dry-run"])
    gathered = _ran(environment, ["onefollowup", "comments", "gather", "--dry-run"])

    assert recipe.returncode == gathered.returncode == 0, recipe.stderr + gathered.stderr
    ours, theirs = json.loads(recipe.stdout), json.loads(gathered.stdout)
    # The recipe's dry run writes no file, so it names no snapshot; a dry gathering names the
    # one it wrote, stamped with its own second.
    assert ours.pop("snapshot") is None, recipe.stdout
    theirs.pop("snapshot")
    for answer in (ours, theirs):
        answer.pop("launch_command", None)
    assert ours == theirs
    assert ours["items"] == len(CAUSES), ours
    assert ours["unanswered"] == [], ours
    assert not list((tmp_path / "runs").glob("*-answers-*"))


@pytest.mark.xdist_group("follow-up-comments")
def test_each_batch_runs_its_own_feedback_plan_in_the_recipes_flow(answered: Pass) -> None:
    assert answered.answered.returncode == 0, answered.answered.stdout + answered.answered.stderr
    runs = _runs(answered)
    assert sorted(set(runs.values())) == sorted(BATCHES), sorted(answered.runs.iterdir())
    flows = {str(_launch(answered, run).get("flow") or "") for run in runs}
    assert len(flows) == 1 and "" not in flows, flows
    for run, batch in runs.items():
        assert _nodes(answered, run) == {"answer": "done"}, (batch, run)


@pytest.mark.xdist_group("follow-up-comments")
def test_each_feedback_run_is_listed_under_the_project_of_its_batchs_run(answered: Pass) -> None:
    launched_from = str(_launch(answered, BETA)["project"])
    projects = {ALPHA: LABELLED_PROJECT, BETA: launched_from}
    for run, batch in _runs(answered).items():
        assert _listed_under(answered, batch) == projects[batch], batch
        assert _listed_under(answered, run) == projects[batch], (batch, run)


@pytest.mark.xdist_group("follow-up-comments")
def test_a_batch_whose_run_is_no_longer_recorded_is_answered_under_its_own_project(
    one_failed: Pass,
) -> None:
    assert not (one_failed.runs / BETA).exists()
    for run, batch in _runs(one_failed).items():
        own = str(_launch(one_failed, run)["project"])
        assert _listed_under(one_failed, run) == (own if batch == BETA else LABELLED_PROJECT)


@pytest.mark.xdist_group("follow-up-comments")
def test_a_batch_owning_tickets_on_both_boards_runs_once_per_board_group(answered: Pass) -> None:
    """The private `routed` board's comments reach only the feedback file of its own group."""
    groups = {batch: sorted(runs) for batch, runs in _feedback_runs(answered).items()}
    assert groups == {ALPHA: [SHARED_GROUP], BETA: sorted([PRIVATE_GROUP, SHARED_GROUP])}, groups
    feedback = answered.store.work / "feedback" / BETA
    quoted = {
        group: next(feedback.glob(f"*.{group}.md")).read_text("utf-8")
        for group in (PRIVATE_GROUP, SHARED_GROUP)
    }
    for cause, ticket in answered.tickets.items():
        if ticket.batch != BETA:
            continue
        group = PRIVATE_GROUP if cause == ROUTED_CAUSE else SHARED_GROUP
        other = SHARED_GROUP if group == PRIVATE_GROUP else PRIVATE_GROUP
        assert ticket.comment in quoted[group], (cause, quoted[group])
        assert ticket.comment not in quoted[other], (cause, quoted[other])
        assert f"{cause} fails" not in quoted[other], (cause, quoted[other])


@pytest.mark.xdist_group("follow-up-comments")
def test_each_feedback_plan_is_rendered_from_the_hosts_templates(answered: Pass) -> None:
    for run, batch in _runs(answered).items():
        held = _project(answered, run)
        provenance = held.project["metadata"]["onetaskgraph.template"]
        assert Path(provenance["template"]).name == "follow-up-feedback.md.j2", provenance
        (task,) = held.tasks
        assert "follow-up-task" in str(task["metadata"]["onetaskgraph.template"]), task["metadata"]
        assert FEEDBACK_MARKER.format(batch=batch) in str(task["content"]), task["content"]


@pytest.mark.xdist_group("follow-up-comments")
def test_every_comment_is_answered_once_and_then_settled(answered: Pass) -> None:
    assert answered.tickets[ROUTED_CAUSE].source == follow_up_store.ROUTED
    for ticket in answered.tickets.values():
        assert _replies(ticket) == 1, ticket.item.read_text("utf-8")
    assert _still_selected(answered) == set(), answered.gathered_after
    assert _starts_from(answered) != UNSETTLED, _after(answered)
    assert _starts_from(answered, follow_up_store.ROUTED) != UNSETTLED, _after(answered)


@pytest.mark.xdist_group("follow-up-comments")
def test_a_failed_batch_leaves_the_other_batch_answered_and_settled_and_its_own_to_retry(
    one_failed: Pass,
) -> None:
    result = one_failed.answered
    assert result.returncode != 0, result.stdout + result.stderr
    assert ALPHA in result.stdout + result.stderr, result.stdout + result.stderr
    runs = _runs(one_failed)
    assert sorted(set(runs.values())) == sorted(BATCHES), sorted(one_failed.runs.iterdir())
    for run, batch in runs.items():
        done = _nodes(one_failed, run) == {"answer": "done"}
        assert done == (batch == BETA), (batch, run)
    for ticket in one_failed.tickets.values():
        assert _replies(ticket) == (ticket.batch == BETA), ticket.item.read_text("utf-8")
    # The batch that succeeded settled, moving each board's watermark, while the failed batch's
    # comment, named unanswered, is still gathered to answer on the next pass.
    assert _starts_from(one_failed) != UNSETTLED, _after(one_failed)
    assert _starts_from(one_failed, follow_up_store.ROUTED) != UNSETTLED, _after(one_failed)
    failed = {ticket.comment for ticket in one_failed.tickets.values() if ticket.batch == ALPHA}
    assert _still_selected(one_failed) == failed, _after(one_failed)


#: The instant a re-gathering starts from, as a manager types it.
SINCE = "2026-11-01T00:00:00Z"
#: The board credential `onefollowup.yaml`'s destination reads, which a manager's shell never
#: loads by hand: only the checkout's root `.env` defines it.
CREDENTIAL = "GH_PROJECTS_TOKEN"
USAGE = "usage: just follow-ups-answer-comments [--dry-run] [--since <RFC3339>]"
#: What the recipe and `scripts/onepipeline.sh flow run` source, each the checkout's real one:
#: the session ladder, the template root and the dispatch-environment definition with every
#: resolver it names.
RECIPE_SCRIPTS = (
    "launcher-session.sh",
    "onepipeline.sh",
    "template-env.sh",
    "dispatch-env.sh",
    "phi-sealed-env.sh",
    "credentials-env.sh",
    "claude-alt-config-dir.sh",
    "codex-alt-home.sh",
    "decline-ruling-env.sh",
    "decline-ruling.sh",
)


class Checkout(NamedTuple):
    """A throwaway checkout the real recipe runs in, and the file its doubles record into."""

    root: Path
    trace: Path
    #: The doubled engine's path, as it records itself.
    engine: Path


def _executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _recipe_checkout(tmp_path: Path) -> Checkout:
    """The real `justfile` and scripts, with the engine and onefollowup doubled.

    Copied rather than run in place, so the `.env` the credentials resolver reads beside
    `scripts/` is the case's own and never the tree's.
    """
    root = tmp_path / "checkout"
    (root / "scripts").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "justfile", root / "justfile")
    for name in RECIPE_SCRIPTS:
        shutil.copy2(REPO_ROOT / "scripts" / name, root / "scripts" / name)
    (root / "templates").mkdir()
    shutil.copy2(REPO_ROOT / "templates" / "templates.yaml", root / "templates" / "templates.yaml")
    engine = root / "node_modules" / npm_installs.ENGINE.relative_to(npm_installs.NODE_MODULES)
    # llmlint: ignore[e2e_not_mocked] The engine is a published CLI, doubled at its installed binary as this host's invariant allows: it records the flow it was asked for and runs the flow's program, as `flow run` does, so the recipe, the wrapper and the resolvers above it run for real.  # noqa: E501
    _executable(
        engine,
        '#!/usr/bin/env bash\nprintf "%s %s\\n" "$0" "$*" >>"$TRACE_FILE"\n'
        '[ "${1:-} ${2:-}" = "flow run" ] || exit 0\n'
        'while [ "$1" != -- ]; do shift; done\nshift\nexec "$@"\n',
    )
    # llmlint: ignore[e2e_not_mocked] onefollowup is a published CLI, doubled at the binary the recipe runs: what this host decides is the arguments and the credential it hands it, which the double records; what onefollowup does with them is held in its own repository and by the comment-pass journeys above.  # noqa: E501
    _executable(
        root / ".venv" / "bin" / "onefollowup",
        '#!/usr/bin/env bash\nprintf "onefollowup %s\\n" "$*" >>"$TRACE_FILE"\n'
        f'printf "credential %s\\n" "${{{CREDENTIAL}-<unset>}}" >>"$TRACE_FILE"\n',
    )
    return Checkout(root, root / "trace", engine)


def _recipe(
    checkout: Checkout, tmp_path: Path, *args: str, **env: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the recipe as a manager does, answering what it ran: each traced line."""
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in INHERITED and not name.startswith(INHERITED_PREFIXES) and name != CREDENTIAL
    }
    (tmp_path / "home").mkdir(exist_ok=True)
    environment.update(
        HOME=str(tmp_path / "home"),
        TRACE_FILE=str(checkout.trace),
        CLAUDE_CODE_SESSION_ID=SESSION,
        ONEFOLLOWUP_HOOKS__OWNER__SESSION=SESSION,
        **env,
    )
    ran = subprocess.run(  # noqa: S603 - this checkout's own recipe
        ["just", "follow-ups-answer-comments", *args],
        cwd=checkout.root,
        env=environment,
        text=True,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=e2e_timeout(60),
        check=False,
    )
    traced = checkout.trace.read_text("utf-8").splitlines() if checkout.trace.exists() else []
    return ran, traced


class Invocation(NamedTuple):
    """One way a manager types the recipe's arguments, and what it must start."""

    args: tuple[str, ...]
    #: Whether it runs onefollowup in a flow, rather than directly as a dry run.
    flows: bool
    #: The arguments onefollowup is handed.
    handed: str


INVOCATIONS = {
    "flow": Invocation((), True, "comments answer"),
    "flow-since": Invocation(("--since", SINCE), True, f"comments answer --since {SINCE}"),
    "dry-run": Invocation(("--dry-run",), False, "comments answer --dry-run"),
    "dry-run-then-since": Invocation(
        ("--dry-run", "--since", SINCE), False, f"comments answer --dry-run --since {SINCE}"
    ),
    "since-then-dry-run": Invocation(
        ("--since", SINCE, "--dry-run"), False, f"comments answer --dry-run --since {SINCE}"
    ),
}


@pytest.mark.parametrize("invocation", list(INVOCATIONS))
def test_since_reaches_comments_answer_on_both_paths_in_either_order(
    invocation: str, tmp_path: Path
) -> None:
    case = INVOCATIONS[invocation]
    checkout = _recipe_checkout(tmp_path)

    ran, traced = _recipe(checkout, tmp_path, *case.args)

    assert ran.returncode == 0, ran.stdout + ran.stderr
    ran_onefollowup = [line for line in traced if line.startswith("onefollowup ")]
    assert ran_onefollowup == [f"onefollowup {case.handed}"], traced
    flow_runs = [line for line in traced if line.startswith(f"{checkout.engine} flow run ")]
    if case.flows:
        (flow_run,) = flow_runs
        assert flow_run.endswith(f" -- onefollowup {case.handed}"), flow_run
    else:
        assert flow_runs == [], traced


@pytest.mark.parametrize(
    "args",
    [("--force",), ("--since",), ("--dry-run", "--all"), ("--since", SINCE, "extra")],
    ids=["unknown", "since-without-instant", "unknown-after-dry-run", "trailing-word"],
)
def test_any_other_argument_is_refused_with_the_usage_line_and_nothing_run(
    args: tuple[str, ...], tmp_path: Path
) -> None:
    checkout = _recipe_checkout(tmp_path)

    ran, traced = _recipe(checkout, tmp_path, *args)

    assert ran.returncode == 2, ran.stdout + ran.stderr
    assert USAGE in ran.stderr, ran.stderr
    assert traced == []


@pytest.mark.parametrize("args", [(), ("--dry-run",)], ids=["flow", "dry-run"])
def test_a_credential_only_the_checkouts_env_defines_reaches_onefollowup(
    args: tuple[str, ...], tmp_path: Path
) -> None:
    checkout = _recipe_checkout(tmp_path)
    (checkout.root / ".env").write_text(f"{CREDENTIAL}=from-the-checkout-env\n", encoding="utf-8")

    ran, traced = _recipe(checkout, tmp_path, *args)

    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "credential from-the-checkout-env" in traced, traced


@pytest.mark.parametrize("args", [(), ("--dry-run",)], ids=["flow", "dry-run"])
def test_an_exported_credential_wins_over_the_checkouts_env(
    args: tuple[str, ...], tmp_path: Path
) -> None:
    checkout = _recipe_checkout(tmp_path)
    (checkout.root / ".env").write_text(f"{CREDENTIAL}=from-the-checkout-env\n", encoding="utf-8")

    ran, traced = _recipe(checkout, tmp_path, *args, **{CREDENTIAL: "exported"})

    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "credential exported" in traced, traced
