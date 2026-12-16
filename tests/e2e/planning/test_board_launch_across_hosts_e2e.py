"""A plan authored, reviewed and copied on one host launches from its board copy on another.

Two planning hosts share one plans board and nothing else. **Host A** authors each plan in
`authoring`, reviews it with `just review-plan` and copies it with `just copy-plan`, as the
planning road does; its `route` task changes a repository through a lifecycle session that
prefers A's execution checkout. **Host B** starts with empty authoring, history and run-ledger
roots, and registers the same repository under different checkout aliases. Everything B does is
against the board copy alone:

* **Approval.** `plan check` with the launch's registered check refuses the unapproved copy and
  carries the approval question on its refusal, raising nothing. `just orchestrate` refuses it
  and raises that question in B's own item store, once however often it is repeated. When the
  design changes on A before the question is answered, Approve on it is refused as stale, the
  next launch asks again about the current version, and Approve on that one lets the launch
  run, its lifecycle session cloned from B's publication checkout because A's alias is not
  registered here.
* **Review invalidation.** A plan with its description's quote claim, a task's body and a
  task's dependency tampered with on the board is refused naming each of them beside its
  missing approval, in one refusal; one whose design changed without a renewed review is
  refused for the design document's output review as well as its approval.
* **Board recovery.** That tampered plan is reviewed afresh on B with `just review-plan` over
  the board copy — no stored template answers, no history — and once its design is approved
  there it launches and settles.

Everything is real but the paid model and GitHub's transport: the recipes, the engine, the plan
store, the `design-approval` adapter and the onevcs lifecycle run as installed. The board is
the loopback GitHub Projects board `tests/github_board.py` serves, and the repository's origin
is reached through the fake `ssh` `scratch_identity` serves it with.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import copied_clearance as road
import design_approval
import onetaskgraph_user_layer
import pytest
from copied_clearance import APPROVAL, REVIEW, Launch, QualifiedId, Records
from design_approval import Question
from drafting import STORE
from github_board import _serving_board
from planning_bench import Bench, bench, just, mark, run, store_json
from scratch_identity import PLANNING_FLOW_ORIGIN, seeded

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("board-launch-across-hosts"),
]

PLANS = "plans"
#: Each host's checkout aliases for the one repository the plans change.
PUBLICATION = {"a": "publication-a", "b": "publication-b"}
EXECUTION = {"a": "execution-a", "b": "execution-b"}
#: The registered check a launch runs, which `plan check` is given as the launch gives it.
GATE = "scripts/plan-attestation-check.sh"
#: The adapter the question approves through, and the start of every question's dedup key.
ADAPTER = "design-approval"
#: What the tampering writes, so each changed record is told apart.
TAMPERED_QUOTE = "Ship whatever seems best."
TAMPERED_BODY = "Delete the health route."


class Host(NamedTuple):
    """One planning host: its bench, and where its publication checkout is."""

    bench: Bench
    publication: Path


def _host(root: Path, oneharness_bin: str, name: str, remote: dict[str, str]) -> Host:
    """A bench whose registry holds the plans' repository under ``name``'s own aliases."""
    root.mkdir()
    identity = seeded(
        root / "identity",
        publication=PUBLICATION[name],
        execution=EXECUTION[name],
        origin=PLANNING_FLOW_ORIGIN,
        visibility="public",
    )
    home = onetaskgraph_user_layer.installed(root / "config-home", {"sources": {}})
    bench_ = bench(
        root,
        oneharness_bin,
        f"e2e-board-launch-{name}",
        ONEVCS_HOME=str(identity.home),
        XDG_CONFIG_HOME=str(home),
        # How fast a copy writes is the pacing journey's subject, not this one's.
        ONETASKGRAPH_SOURCES__PLANS__CONFIG__PACING__MIN_MUTATION_INTERVAL_MS="0",
        **identity.environment,
        **remote,
    )
    return Host(bench_, identity.publication)


def _emptied_history(host: Host) -> None:
    """Host B never saw the planning session: its history root holds no turn at all."""
    history = host.bench.tmp / "history"
    shutil.rmtree(history)
    history.mkdir()


def _recipe(host: Host, *arguments: str) -> None:
    done = just(host.bench, *arguments)
    assert done.returncode == 0, f"just {' '.join(arguments)}\n{done.stdout}{done.stderr}"


def _planned(a: Host, native: str) -> tuple[QualifiedId, Records]:
    """On A: a plan whose `route` changes the repository through A's execution checkout,
    designed, reviewed and copied onto the board; answers it and its board copy's records."""
    plan = road.authored(a.bench, native)
    road.designed(a.bench, native)
    route = road.records(a.bench, plan).route
    road.sh(
        a.bench,
        f"{STORE} task update {route} --repository {PLANNING_FLOW_ORIGIN} "
        f"--metadata {shlex.quote('onepipeline.execution_checkout=' + json.dumps(EXECUTION['a']))} "
        "--no-interactive > /dev/null",
    )
    _recipe(a, "review-plan", plan, PLANS)
    return plan, road.copied(a.bench, plan, PLANS)


def _questions(host: Host, plan: str) -> list[Question]:
    """Every open approval question host's item store holds for ``plan``."""
    listed = run(
        host.bench,
        *("scripts/onepipeline.sh", "human-items", "list", "--plan", plan),
        *("--state", "open", "--json"),
    )
    assert listed.returncode == 0, listed.stdout + listed.stderr
    return [
        entry["item"]
        for entry in json.loads(listed.stdout)
        if str(entry["item"]["dedup_key"]).startswith(f"{ADAPTER}:")
    ]


def _launched(host: Host, plan: str) -> Launch:
    return road.launched(host.bench, QualifiedId(plan))


def _said(done: subprocess.CompletedProcess[str]) -> str:
    return done.stdout + done.stderr


def _raised(launch: Launch) -> tuple[str, str]:
    """The id and dedup key of the approval question a refused launch raised, as the engine
    reports it."""
    ((item, key),) = re.findall(
        rf"raised human item (\S+) \('({ADAPTER}:[^']+)'\)", _said(launch.result)
    )
    return str(item), str(key)


def _asked(launch: Launch) -> str:
    """The id of the approval question a refused launch raised."""
    return _raised(launch)[0]


def _tampered(b: Host, copy: Records) -> None:
    """On B, on the board: the description's quote claim, `route`'s body and `docs`'s
    dependency each changed by hand."""
    claim = store_json(b.bench, "project", "show", copy.project)["items"]
    assert isinstance(claim, list), claim
    said = dict(claim[0]["item"]["metadata"]["onepipeline.user_words"])
    said["quotes"] = [TAMPERED_QUOTE, *said["quotes"][1:]]
    route = store_json(b.bench, "task", "show", copy.route)["items"]
    assert isinstance(route, list), route
    body = b.bench.tmp / "tampered-route.md"
    body.write_text(f"{route[0]['item']['content']}\n\n{TAMPERED_BODY}\n", encoding="utf-8")
    for line in (
        f"{STORE} project metadata set {copy.project} onepipeline.user_words "
        f"{shlex.quote(json.dumps(said))} --no-interactive > /dev/null",
        f"{STORE} task update {copy.route} --body-file {shlex.quote(str(body))} "
        "--no-interactive > /dev/null",
        f"{STORE} task update {copy.docs} --no-depends-on --no-interactive > /dev/null",
    ):
        road.sh(b.bench, line)


class Approval(NamedTuple):
    """The approval road of the main plan on B, step by step."""

    copy: Records
    #: B's roots before B did anything: authoring files, history files and runs.
    b_roots: dict[str, list[str]]
    #: Where B's checkouts of the repository live.
    b_identity: Path
    #: `plan check` with the launch's check, and the questions B held right after it.
    checked: subprocess.CompletedProcess[str]
    after_check: list[Question]
    #: Two launches of the unapproved copy, and the open questions after each.
    first: Launch
    after_first: list[Question]
    second: Launch
    after_second: list[Question]
    #: The launch once the design changed on A and was copied unreviewed.
    unreviewed: Launch
    #: Approve on the first question once the design changed under it.
    stale: subprocess.CompletedProcess[str]
    #: The launch after A reviewed the change, and the open questions right after it.
    renewed: Launch
    after_renewed: list[Question]
    #: Approve on the current question, the launch it permits, and its nodes.
    approved: subprocess.CompletedProcess[str]
    launch: Launch
    nodes: dict[str, str]


class Recovery(NamedTuple):
    """The tampered plan on B: refused, reviewed afresh, approved, launched."""

    copy: Records
    refused: Launch
    reviewed: subprocess.CompletedProcess[str]
    rereviewed: Launch
    approved: subprocess.CompletedProcess[str]
    launch: Launch
    nodes: dict[str, str]


class Crossed(NamedTuple):
    approval: Approval
    recovery: Recovery


def _approval_road(a: Host, b: Host, native: str) -> Approval:
    plan, copy = _planned(a, native)
    b_roots = {
        "authoring": sorted(
            str(path.relative_to(b.bench.checkout / ".plans"))
            for path in (b.bench.checkout / ".plans").rglob("*")
            if path.is_file()
        ),
        "history": sorted(path.name for path in (b.bench.tmp / "history").rglob("*")),
        "runs": sorted(path.name for path in b.bench.runs.glob("*"))
        if b.bench.runs.is_dir()
        else [],
    }
    checked = run(
        b.bench,
        *("scripts/onepipeline.sh", "plan", "check", copy.project, "--check", GATE, "--json"),
    )
    after_check = _questions(b, copy.project)
    first = _launched(b, copy.project)
    after_first = _questions(b, copy.project)
    second = _launched(b, copy.project)
    after_second = _questions(b, copy.project)

    # The design changes on A while B's question waits, copied before it is reviewed.
    source = road.records(a.bench, plan)
    road.design_edited(a.bench, source.design)
    assert road.copied(a.bench, plan, PLANS) == copy
    unreviewed = _launched(b, copy.project)
    stale = design_approval.approved_by_person(b.bench, str(after_first[0]["id"]))
    _recipe(a, "review-plan", plan, PLANS)
    assert road.copied(a.bench, plan, PLANS) == copy
    renewed = _launched(b, copy.project)
    after_renewed = _questions(b, copy.project)
    approved = design_approval.approved_by_person(b.bench, _asked(renewed))
    launch = _launched(b, copy.project)
    return Approval(
        copy,
        b_roots,
        b.publication.parent,
        checked,
        after_check,
        first,
        after_first,
        second,
        after_second,
        unreviewed,
        stale,
        renewed,
        after_renewed,
        approved,
        launch,
        road.node_states(b.bench, launch.run) if launch.run else {},
    )


def _recovery_road(a: Host, b: Host, native: str) -> Recovery:
    _, copy = _planned(a, native)
    _tampered(b, copy)
    refused = _launched(b, copy.project)
    reviewed = just(b.bench, "review-plan", copy.project, PLANS)
    rereviewed = _launched(b, copy.project)
    approved = design_approval.approved_by_person(b.bench, _asked(rereviewed))
    launch = _launched(b, copy.project)
    return Recovery(
        copy,
        refused,
        reviewed,
        rereviewed,
        approved,
        launch,
        road.node_states(b.bench, launch.run) if launch.run else {},
    )


@pytest.fixture(scope="module")
def crossed(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Crossed]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("board-launch-across-hosts")
    # llmlint: ignore[e2e_not_mocked] Only GitHub's Projects API is substituted, by a board that stores what the plan store writes.  # noqa: E501 - a directive is one line
    with _serving_board() as remote:
        a = _host(tmp / "a", oneharness_bin, "a", remote)
        b = _host(tmp / "b", oneharness_bin, "b", remote)
        _emptied_history(b)
        # B's `route` worker changes the repository, in the worktree its session cut.
        mark(
            b.bench,
            "Do route.",
            'printf "health\\n" > "health-$ONEPIPELINE_RUN_ID.txt"',
            'git add "health-$ONEPIPELINE_RUN_ID.txt"',
            "git -c user.email=test@example.com -c user.name=test commit -qm "
            '"feat: add the health route"',
        )
        try:
            yield Crossed(
                _approval_road(a, b, f"across-{os.getpid()}"),
                _recovery_road(a, b, f"recovered-{os.getpid()}"),
            )
        finally:
            road.stopped(a.bench)
            road.stopped(b.bench)


def test_host_b_starts_with_no_authoring_history_or_run_ledger(crossed: Crossed) -> None:
    assert crossed.approval.b_roots == {"authoring": [], "history": [], "runs": []}


def test_plan_check_carries_the_question_and_raises_none(crossed: Crossed) -> None:
    done = crossed.approval.checked
    assert done.returncode == 1, _said(done)
    refusals = json.loads(done.stdout)["refusals"]
    asked = [one["human_item"] for one in refusals if "human_item" in one]
    design = crossed.approval.copy.design
    (item,) = asked
    assert item["approval"]["board_copy"] == design, item
    assert item["approval_action"] == {"adapter": ADAPTER, "choice": "approve"}, item
    assert item["block"] == {"scope": "nothing"}, item
    assert item["owner"] == {
        "session": "e2e-board-launch-b",
        "run": None,
        "plan": crossed.approval.copy.project,
    }, item
    assert item["kind"] == "question" and item["priority"] == "medium", item
    assert [choice["id"] for choice in item["choices"]] == ["approve"], item
    assert item["dedup_key"] == f"{ADAPTER}:{design}:{item['approval']['key']}", item
    assert crossed.approval.after_check == [], crossed.approval.after_check


def test_a_refused_start_raises_one_question_however_often_it_is_repeated(
    crossed: Crossed,
) -> None:
    road_ = crossed.approval
    for launch in (road_.first, road_.second):
        assert launch.result.returncode != 0 and launch.run is None, _said(launch.result)
        assert launch.refusals(road_.copy) == {REVIEW: [], APPROVAL: ["design"]}, _said(
            launch.result
        )
    (question,) = road_.after_first
    assert road_.after_second == road_.after_first
    assert _asked(road_.first) == _asked(road_.second) == question["id"]
    assert question["title"].startswith("Is the design of"), question
    assert "Read the design document" in question["body"], question
    assert question["approval"]["board_copy"] == road_.copy.design, question


def test_a_design_changed_without_review_is_refused_for_its_output_review_and_approval(
    crossed: Crossed,
) -> None:
    launch = crossed.approval.unreviewed
    assert launch.result.returncode != 0 and launch.run is None, _said(launch.result)
    assert launch.refusals(crossed.approval.copy) == {
        REVIEW: ["design"],
        APPROVAL: ["design"],
    }, _said(launch.result)


def test_approve_on_a_question_the_design_moved_past_is_refused(crossed: Crossed) -> None:
    stale = crossed.approval.stale
    assert stale.returncode != 0, _said(stale)
    assert design_approval.REREAD in _said(stale), _said(stale)


def test_the_launch_after_the_change_asks_about_the_version_that_stands_now(
    crossed: Crossed,
) -> None:
    """One question per version of the design, never one per launch: the launch after the
    change raises a question of its own, bound to the document's current version."""
    road_ = crossed.approval
    assert road_.renewed.result.returncode != 0 and road_.renewed.run is None
    assert road_.renewed.refusals(road_.copy) == {REVIEW: [], APPROVAL: ["design"]}
    first, first_key = _raised(road_.first)
    current, current_key = _raised(road_.renewed)
    assert current != first and current_key != first_key, (first_key, current_key)
    assert current_key.startswith(f"{ADAPTER}:{road_.copy.design}:"), current_key
    # The listing is how a person finds the question: the current one is open there, and the
    # one the design moved past is not. Its total is not asserted, as the engine's
    # replacement for the outdated question may be open beside the launch's own.
    listed = [str(question["id"]) for question in road_.after_renewed]
    assert current in listed, (current, listed)
    assert first not in listed, (first, listed)


def test_approval_on_host_b_permits_the_launch_from_its_own_publication_checkout(
    crossed: Crossed,
) -> None:
    road_ = crossed.approval
    assert road_.approved.returncode == 0, _said(road_.approved)
    result = road_.launch.result
    assert result.returncode == 0, _said(result)
    assert road_.nodes == {road.ROUTE: "done", road.DOCS: "done"}, (road_.nodes, _said(result))
    (fallback,) = [
        line
        for line in result.stderr.splitlines()
        if f"execution checkout '{EXECUTION['a']}' is not registered on this host" in line
    ]
    assert "its sessions are cloned from the publication checkout" in fallback, fallback
    assert f" at {road_.b_identity}{os.sep}" in fallback, (fallback, road_.b_identity)


def test_tampering_on_the_board_is_refused_beside_the_missing_approval(
    crossed: Crossed,
) -> None:
    refused = crossed.recovery.refused
    assert refused.result.returncode != 0 and refused.run is None, _said(refused.result)
    # The design document's review is bound to the tasks and description, so it is void too.
    assert refused.refusals(crossed.recovery.copy) == {
        REVIEW: ["design", "docs", "project", "route"],
        APPROVAL: ["design"],
    }, _said(refused.result)


def test_a_board_only_plan_is_reviewed_afresh_and_launched_on_host_b(crossed: Crossed) -> None:
    recovery = crossed.recovery
    assert recovery.reviewed.returncode == 0, _said(recovery.reviewed)
    assert recovery.rereviewed.refusals(recovery.copy) == {REVIEW: [], APPROVAL: ["design"]}, _said(
        recovery.rereviewed.result
    )
    assert recovery.approved.returncode == 0, _said(recovery.approved)
    assert recovery.launch.result.returncode == 0, _said(recovery.launch.result)
    assert recovery.nodes == {road.ROUTE: "done", road.DOCS: "done"}, recovery.nodes
