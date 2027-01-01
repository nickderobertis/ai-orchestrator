"""Drive this checkout's committed plan-store configuration through the real CLI."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal, NamedTuple, NewType, TypedDict

import boundary_home
import jsonschema
import plan_root_variable
import plan_store_client
import plan_words
import pytest
import yaml
from fake_backend import PROMPT_LOG_ENV, TURN_GATE_ENV, TURN_GATE_REACHED, TURN_GATE_RELEASED
from github_board import (
    AUTHORING_ROOT_ENV,
    AUTHORING_SOURCE,
    BOARD,
    BOARD_ENUMERATIONS,
    BOARD_PROJECT_TITLE,
    BOARD_TASK_TITLE,
    CANCELLED,
    CONFIGURED_PROJECT_NUMBER,
    CONFIGURED_REPOSITORY,
    DONE,
    FOLLOWUPS_ENV_PREFIX,
    FOLLOWUPS_OPTIONS,
    FOLLOWUPS_PROJECT_NUMBER,
    IN_REVIEW,
    LARGEST_PAGE,
    MEASURED_SEARCH_PAGE_PRICES,
    NEEDS_ATTENTION,
    QUEUED,
    REPOSITORY_NODE_IDS,
    REQUEST_PRICES,
    SIBLING_REPOSITORY,
    STATUS_OPTIONS,
    STORE_FIRST_SEARCH_PAGE,
    _BoardField,
    _field_writes,
    _GitHubFixture,
    _GraphQLRequest,
    _hosted,
    _Issue,
    _Operation,
    _plan_environment,
    _prepare_plan_sources,
    _Refusal,
    _Repository,
    _search_points,
    _sent,
    _serving_board,
    _serving_configured_boards,
    _StatusOption,
    _write_inputs,
)
from plan_store_client import PlanDocument, PlanNode
from plan_store_pin import (
    PACING_FLOOR,
    adopted_release,
    held_below_the_pacing_floor,
)
from project_fixtures import (
    approve_design,
    attested_reviewed,
    budgeted,
    designed,
    graph_image,
    no_budgets,
    review_bar,
    reviewed,
    write_plan_project,
)
from published_tools import LOCKED_INSTALLS_PATH, ONETASKGRAPH_BIN
from sibling_facts import registered_checkouts
from test_orchestrate_launch_e2e import REQUIRE_RENDERED_ENV
from test_orchestrate_launch_e2e import _environment as _launch_environment
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT


@pytest.fixture(autouse=True)
def _boundary_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Register public fixtures; routed organization identities stay unregistered and private."""
    boundary_home.answering(
        monkeypatch,
        public=(
            *boundary_home.FIXTURE_REPOSITORIES,
            _hosted(FOREIGN_REPOSITORY),
            _hosted(UNREACHABLE_REPOSITORY),
            f"gitlab.com/{FOREIGN_REPOSITORY}",
        ),
    )


#: The engine's human item store, which it keeps beside the runs under a runs root once
#: `.onepipeline/config.yaml` turns human items on; it is no run.
ITEM_STORE = "human-items"

#: What `just follow-ups` names the follow-up run the success hook launches beside a run
#: that ends with every node done, so a count of the launched run leaves it out.
FOLLOW_UPS_SUFFIX = "-follow-ups"


ADOPTED = (REPO_ROOT / "config" / "onetaskgraph.version").read_text().strip()
_NodeId = NewType("_NodeId", str)
_PipelineId = NewType("_PipelineId", str)
#: A project's native id inside one source — the `<native>` half of a qualified
#: `<source>:<native>`, and what a stored project answers as its own `id`.
_ProjectId = NewType("_ProjectId", str)
#: An item's `<source>:<native>` id, as a copy reports where it put the item.
_QualifiedId = NewType("_QualifiedId", str)
#: The change token a read reports as an item's `version`, which a later read pins to.
_ChangeToken = NewType("_ChangeToken", str)
#: The project `_write_local_project` renders, named once so the journeys that read it
#: back and the helper that authors its description agree on one identifier.
LOCAL_PROJECT = _ProjectId("launch")
LOCAL_QUALIFIED = f"{AUTHORING_SOURCE}:{LOCAL_PROJECT}"
#: The one task that project holds, named once so the copy journey can assert which
#: issues a copy created rather than only how many.
LOCAL_TASK_TITLE = "test: launch local project"


def _configured_owner() -> str:
    """The board owner the committed `plans` source names."""
    text = (REPO_ROOT / "onetaskgraph.yaml").read_text(encoding="utf-8")
    named = re.search(r"^\s+owner:\s*(\S+)\s*$", text, re.MULTILINE)
    if named is None:
        raise ValueError("onetaskgraph.yaml names no owner for its `plans` source")
    return named.group(1)


CONFIGURED_OWNER = _configured_owner()
#: A repository under the same owner that the board fixture answers as invisible, which
#: is what GitHub answers for one that does not exist or that the token cannot see.
UNREACHABLE_REPOSITORY = _Repository(owner=CONFIGURED_REPOSITORY.owner, name="not-a-repository")
#: A repository under an owner the fixture has never heard of. GitHub files a sub-issue
#: only in a repository of the same owner as its parent issue, so a task naming this one
#: is refused before anything is created rather than looked up and found missing.
FOREIGN_REPOSITORY = _Repository(owner="contoso", name="work")


class _AddedNode(TypedDict):
    id: _NodeId
    task: str
    expects_no_diff: bool


class _AddCommand(TypedDict):
    op: Literal["add"]
    node: _AddedNode


class _LiveEditEnvelope(TypedDict):
    version: Literal[1]
    commands: list[_AddCommand]


@dataclass(frozen=True)
class _Settlement:
    status: str
    outcome: str | None

    @classmethod
    def from_mapping(cls, value: object) -> _Settlement:
        if not isinstance(value, dict):
            raise ValueError("stored task requires a settlement object")
        status = value.get("status")
        outcome = value.get("outcome")
        if not isinstance(status, str) or (outcome is not None and not isinstance(outcome, str)):
            raise ValueError("stored task settlement requires string status and outcome values")
        return cls(status=status, outcome=outcome)


@dataclass(frozen=True)
class _StoredTask:
    pipeline_id: _PipelineId
    settlement: _Settlement

    @classmethod
    def from_item(cls, value: object) -> _StoredTask:
        if not isinstance(value, dict):
            raise ValueError("stored task list item must be an object")
        item = value.get("item")
        if not isinstance(item, dict):
            raise ValueError("stored task list item requires an item object")
        metadata = item.get("metadata")
        if not isinstance(metadata, dict):
            raise ValueError("stored task requires a metadata object")
        pipeline_id = metadata.get("onepipeline.id")
        if not isinstance(pipeline_id, str):
            raise ValueError("stored task requires a pipeline id and settlement object")
        settlement = _Settlement.from_mapping(metadata.get("onepipeline.settlement"))
        return cls(pipeline_id=_PipelineId(pipeline_id), settlement=settlement)


def _stored_tasks(body: str) -> list[_StoredTask]:
    payload = json.loads(body)
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("stored task response requires an items array")
    return [_StoredTask.from_item(item) for item in payload["items"]]


def _stored_project_content(body: str, project_id: _ProjectId) -> str | None:
    """The description one stored project carries, read through the store's own surface.

    Read as the reader rather than off the local-md file, because the property this
    journey is about is what a *consumer* of the plan store sees — an operator opening
    the board, or `just plans` — and the write-back reaches that through the store's
    own contract rather than by editing the file this checkout happened to render.

    A project carrying no description is returned as `None` rather than refused,
    because that is precisely the state the deletion this journey is about leaves
    behind: refusing it here would fail the journey inside its reader, where the
    message is about a response shape, instead of at the comparison that can say the
    description was rewritten.
    """
    payload = json.loads(body)
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("stored project response requires an items array")
    for entry in payload["items"]:
        if not isinstance(entry, dict):
            raise ValueError("stored project list item must be an object")
        item = entry.get("item")
        if not isinstance(item, dict):
            raise ValueError("stored project list item requires an item object")
        if item.get("id") != project_id:
            continue
        content = item.get("content")
        if content is not None and not isinstance(content, str):
            raise ValueError(f"stored project {project_id!r} carries a non-string content")
        return content
    raise ValueError(f"the store holds no project {project_id!r}")


#: The node id the fixture answers each repository it knows with, one per `owner/name`.
#: The journeys assert which of these reaches `createIssue`, which is the whole of what
#: naming a repository buys — on the source, whose configured one is the fallback a
#: board has none of its own for, and on an item, whose own `repositories` decides where
#: its issue is created. Distinct ids per repository because a fixture answering one id
#: for every lookup would pass a source that resolved the right repository and then
#: created every issue in the configured one.
REPOSITORY_NODE_ID = REPOSITORY_NODE_IDS[CONFIGURED_REPOSITORY]


# llmlint: ignore-block[e2e_not_mocked] GitHub's Projects GraphQL API is the one boundary
# these journeys cannot drive for real, and the reason is the subject: driving it means
# writing to a live board and performing the very burst of content-creating mutations the
# pacing journey exists to measure, against an account whose other board holds this
# repository's plans. What is doubled stops at the wire — the installed `onetaskgraph`
# binary, `just plans`, the recipes and the shell around them are all real, and the source
# accepts an `endpoint` for exactly this. The fixture is stateful and answers the source's
# own documents rather than a canned reply, so a source that changed what it asks for
# fails here naming the operation, which is how the adopted release's move off the board
# walk was caught.


#: What GitHub answers a burst of content creation with, published as prose at
#: https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api. The
#: source matches on this text rather than on the status, for the reason above.
# llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] One copy here and the
# other in GitHub's prose: nothing machine-readable to generate from or reconcile
# against, and observing the real refusal would mean performing the burst that earns it.
# The half this repository can reach — the installed CLI's classifier against this body —
# is what the journey below asserts.
SECONDARY_LIMIT = _Refusal(
    status=403,
    body={
        "message": (
            "You have exceeded a secondary rate limit. Please wait a few minutes "
            "before you try again."
        )
    },
)
# llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate]
#: The same status with nothing about a limit in it, which is a credential this token
#: lacks. Named beside its sibling because one without the other proves nothing: a
#: source that called every refusal a rate limit would pass the first journey alone.
FORBIDDEN = _Refusal(
    status=403, body={"message": "Resource not accessible by personal access token"}
)
#: GitHub's published ceiling on content-generating requests, per minute (same page as
#: :data:`SECONDARY_LIMIT`), which the store keeps by that window rather than by spacing
#: every mutation, and an interval that spaces mutations as evenly as that ceiling would:
#: written as the division because the number is GitHub's rather than this repository's.
# llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] The same boundary as
# the directive above. What this repository can gate — that the installed CLI keeps a
# minute's content creations under this bound and spaces them by a configured interval —
# the journey below asserts over the requests its copy really sent, so a release that
# exceeded the bound, or stopped keeping the configured interval, fails against these
# numbers.
CONTENT_CREATION_PER_MINUTE = 80
EVEN_MUTATION_INTERVAL = 60 / CONTENT_CREATION_PER_MINUTE
# llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate]


def _creations(requests: list[_GraphQLRequest]) -> list[float]:
    """When each content creation among ``requests`` arrived, one per mutation it carries.

    The store counts each aliased mutation of a batch as a creation of its own, so a
    batch is counted once for each slot it sent.
    """
    arrived: list[float] = []
    for request in requests:
        if not request.is_mutation:
            continue
        sent = [name for name, value in request.variables.items() if name[:4] == "send"]
        slots = sum(1 for name in sent if request.variables[name] is True) if sent else 1
        arrived += [request.received] * slots
    return arrived


def _mutation_gaps(requests: list[_GraphQLRequest]) -> list[float]:
    """The intervals between consecutive content-creating requests, in seconds.

    Queries are excluded rather than merely uncounted: only the mutations are what
    GitHub's second limiter counts, and a copy interleaves board reads with its writes,
    so a gap measured over every request would be shortened by the reads between them.
    """
    sent = [request.received for request in requests if request.is_mutation]
    return [later - earlier for earlier, later in zip(sent, sent[1:], strict=False)]


# llmlint: ignore-end[e2e_not_mocked]


def _write_local_project(root: Path) -> None:
    """Write the launchable local plan these journeys read, copy and launch.

    Its design document is written and approved here because a launch is refused without
    one — the plan is put in front of a person as that document, and nothing here is
    about that gate. Approved through the real recipe rather than by writing a record by
    hand, so no journey here begins from state the exercised interface cannot produce,
    and the authoring root is named in that command's own environment because the store
    resolves it from there and every journey here points it somewhere of its own.
    """
    write_plan_project(
        root,
        {
            "schema_version": 3,
            "name": LOCAL_PROJECT,
            "tasks": [
                {
                    "id": "probe",
                    "persona": "engineer",
                    "title": LOCAL_TASK_TITLE,
                    "task": "## What\nReply with done.\n\n## Why\nProve launch.\n\n"
                    "## Acceptance criteria\n- The task settles.\n",
                }
            ],
        },
    )
    designed(
        AUTHORING_SOURCE,
        LOCAL_PROJECT,
        [
            {
                "task": LOCAL_TASK_TITLE,
                "delivers": "the probe",
                "depends_on": "none",
                "location": f"{root}/tasks/{LOCAL_PROJECT}",
            }
        ],
        {**os.environ, AUTHORING_ROOT_ENV: str(root)},
    )
    approve_design(LOCAL_QUALIFIED, {**os.environ, AUTHORING_ROOT_ENV: str(root)})
    # Reviewed as a passing `just review-plan` leaves it, which the launch check reads.
    attested_reviewed(LOCAL_QUALIFIED, {**os.environ, AUTHORING_ROOT_ENV: str(root)})


# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split] This journey's placement in its module's tier, now `launch-monitor-observer:test`, predates this change, which only accounts  # noqa: E501
# for the routed source the adopted configuration once added; it is a Python journey over the
# real recipe like every board journey beside it, and re-homing them is enforcement
# configuration this change may not move.
def test_credentialed_plan_store_reads_local_and_remote_sources(tmp_path: Path) -> None:
    """The committed owner/project pair reaches a fixture through the installed release.

    The board's projects are what this reads back, never the board: the adopted source
    holds many projects on one board as issues and their sub-issues, so the board's own
    title is a container's name and answering `project list` with it would be reporting
    a project nobody wrote.
    """
    _write_local_project(tmp_path)
    with _serving_board() as remote:
        environment = _plan_environment(tmp_path)
        environment.update(remote)
        result = subprocess.run(
            ["just", "plans", "project", "list", "--allow-partial", "--json"],
            cwd=REPO_ROOT,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    # Every default source is the tracked document's and answers here: no source refuses.
    assert payload["errors"] == [], payload["errors"]
    titles = {item["item"]["title"] for item in payload["items"]}
    assert {"launch", BOARD_PROJECT_TITLE}.issubset(titles)
    assert BOARD.title not in titles, (
        "the board is a container of projects and not a project, and this read "
        f"returned its own title among {titles}"
    )
    # The committed pair reaches the fixture as the *scope of a search* rather than as
    # the arguments of a board walk: the adopted release reads a board's projects by
    # searching its issues, so `project:<owner>/<number>` is where those two values now
    # appear on the wire. Asserted as that scope rather than as any board read, because
    # a walk is what this release stopped doing — a journey still demanding one would
    # fail on the improvement.
    searches = [
        request for request in _GitHubFixture.requests if request.operation is _Operation.SEARCH
    ]
    asked = [str(request.operation) for request in _GitHubFixture.requests]
    assert searches, (
        "the adopted release reads this board by searching its issues; the source made "
        f"no such request, and asked instead for {asked}"
    )
    assert all(
        f"project:{CONFIGURED_OWNER}/{CONFIGURED_PROJECT_NUMBER} " in request.string("search")
        for request in searches
    ), (
        "every board search has to be scoped to the configured owner and project "
        f"number, and this read sent {[request.string('search') for request in searches]}"
    )


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split]


# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split] This journey's placement in its module's tier, now `launch-monitor-observer:test`, predates this change, which only accounts  # noqa: E501
# for the routed source the adopted configuration once added; it is a Python journey over the
# real recipe like every board journey beside it, and re-homing them is enforcement
# configuration this change may not move.
# llmlint: ignore[e2e_not_mocked] Only GitHub's Projects API is doubled to avoid writing the shared live board; the pinned store, recipes and source configuration are real.  # noqa: E501
def test_project_copy_files_its_issues_in_the_configured_repository(tmp_path: Path) -> None:
    """A copy of items naming no repository creates their issues in the one this checkout names.

    That is the fallback, and it is what the `repository` field buys: a board has no
    repository of its own and `createIssue` requires one, so a copy of a project and a
    task that name none either resolves the configured repository's node id and files
    both against it or is refused. The node id the fixture answers with is asserted at
    `createIssue` rather than only at the lookup, because a source that asked for the
    repository and then created its issues somewhere else would pass the lookup
    assertion alone. An item that *does* name a repository is the journey below, which
    is where the adopted release parts from this one.
    """
    _write_local_project(tmp_path)
    with _serving_board() as remote:
        environment = _plan_environment(tmp_path)
        environment.update(remote)
        copied = subprocess.run(
            ["just", "plans", "project", "copy", LOCAL_QUALIFIED, "--to", "plans"],
            cwd=REPO_ROOT,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )

    assert copied.returncode == 0, copied.stdout + copied.stderr
    lookups = {
        request.repository for request in _GitHubFixture.requests if request.looks_up_repository
    }
    assert lookups == {CONFIGURED_REPOSITORY}, (
        "the copy has to resolve the repository this checkout configures, and it "
        f"looked up {lookups}"
    )
    creations = _write_inputs(_Operation.CREATE_ISSUE)
    assert {creation.get("repositoryId") for creation in creations} == {REPOSITORY_NODE_ID}, (
        "every created issue has to carry the configured repository's own node id"
    )
    assert {issue.title for issue in BOARD.created} == {LOCAL_PROJECT, LOCAL_TASK_TITLE}
    filed = _filed()
    project, task = BOARD.created[0], BOARD.created[1]
    assert filed == {(project.content_id, task.content_id)}, (
        f"a project's tasks are its issue's sub-issues, and this copy filed {filed}"
    )


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split]


#: The project whose tasks name where their work lands, the way a plan of this
#: repository is written since a task's `repositories` became the field a copy files by.
PLACED_PROJECT = _ProjectId("placed")
PLACED_QUALIFIED = f"{AUTHORING_SOURCE}:{PLACED_PROJECT}"
#: The creation arms of the placement rule a plan of this repository can write, each as
#: the one normalized origin a task's `repositories` names — or none — keyed to the
#: title its issue is created under so a `createIssue` can be read back per title: the
#: configured repository, where the rule's answer equals the fallback; a sibling, whose
#: placement is what the adopted release changes; and none, the fallback. Several is not
#: here because the renderer a plan is written with names one `repo` per node, so no
#: record this repository produces reaches that arm.
PLACED_TASK_TITLES: dict[str | None, str] = {
    _hosted(CONFIGURED_REPOSITORY): "feat: change the orchestrator",
    _hosted(SIBLING_REPOSITORY): "feat: change the sibling",
    None: "docs: name no repository",
}


@dataclass(frozen=True)
class _PlacementRefusal:
    """One arm of the placement rule's refusals, as a task record would meet it."""

    #: The normalized origin the task's `repositories` names.
    origin: str
    #: Whether the source asks GitHub about that repository before refusing.
    looked_up: bool

    @property
    def slug(self) -> str:
        """The `owner/name` the refusal and the lookup spell the repository as."""
        return self.origin.split("/", 1)[1]


PLACEMENT_REFUSALS: dict[str, _PlacementRefusal] = {
    # GitHub files a sub-issue only in a repository of the same owner as its parent
    # issue, so the owner comparison refuses before anything asks about the repository.
    "another owner": _PlacementRefusal(_hosted(FOREIGN_REPOSITORY), looked_up=False),
    # One the token cannot see comes back null from the lookup the rule has to make.
    "a repository the token cannot see": _PlacementRefusal(
        _hosted(UNREACHABLE_REPOSITORY), looked_up=True
    ),
    # One that is not a GitHub repository at all is refused by its spelling.
    "a repository off GitHub": _PlacementRefusal(
        f"gitlab.com/{FOREIGN_REPOSITORY}", looked_up=False
    ),
}


def _write_placed_project(root: Path, tasks: Mapping[str | None, str]) -> None:
    """Write a project naming no repository whose tasks each name one, or none.

    Written through the same renderer `just plan` writes a plan with, so the record a
    copy reads is the record this repository produces — a task's hosted origin lands in
    its own top-level `repositories`, and a task naming none carries no such field —
    rather than a shape this journey composed by hand. No design document, because the
    store's own copy verb is what this drives and nothing here launches.
    """
    write_plan_project(
        root,
        {
            "schema_version": 3,
            "name": PLACED_PROJECT,
            "tasks": [
                {
                    "id": f"task-{index}",
                    "persona": "engineer",
                    "title": title,
                    "task": "## What\nReply with done.\n\n## Why\nProve placement.\n\n"
                    "## Acceptance criteria\n- The task settles.\n",
                    **({} if origin is None else {"repo": origin}),
                }
                for index, (origin, title) in enumerate(tasks.items())
            ],
        },
    )


# llmlint: ignore[e2e_not_mocked] The one boundary doubled is GitHub's Projects API,
# for the reason the block around `_Board` above gives — driving it for real writes to
# the live board this repository plans on — and everything above the wire is real: the
# installed `onetaskgraph`, `just plans`, and the record the renderer wrote.
def _copy_placed_project(root: Path) -> subprocess.CompletedProcess[str]:
    with _serving_board() as remote:
        environment = _plan_environment(root)
        environment.update(remote)
        return subprocess.run(
            ["just", "plans", "project", "copy", PLACED_QUALIFIED, "--to", "plans"],
            cwd=REPO_ROOT,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )


def _created_titled(title: str) -> _Issue:
    for issue in BOARD.created:
        if issue.title == title:
            return issue
    raise AssertionError(f"the copy created no issue titled {title!r}: {BOARD.created}")


def _filed() -> set[tuple[object, object]]:
    """Each (project, task) sub-issue filing the board took, by the issues' content ids.

    A copy files a task under its project either with `addSubIssue` or in the `createIssue`
    that makes it, through its `parentIssueId`, so the pairs are read off what the board
    holds afterwards: every created issue it records a parent for.
    """
    linked = {
        (payload.get("issueId"), payload.get("subIssueId"))
        for payload in _write_inputs(_Operation.ADD_SUB_ISSUE)
    }
    return linked | {
        (issue.parent_id, issue.content_id) for issue in BOARD.created if issue.parent_id
    }


def _looked_up() -> list[_Repository]:
    return [
        request.repository for request in _GitHubFixture.requests if request.looks_up_repository
    ]


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] The same finding under
# its sibling name, answered the same way as the block just below: the placement is the
# module's and predates these two journeys.
# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] Same subject and same
# inputs as every journey beside them — the installed plan-store CLI driven against the
# loopback board — so `nx affected` already selects this whole module together, and a
# project of two functions would buy no selection while moving a placement that predates
# them. They run in `launch-monitor-observer:test`, keyed `launchMonitorObserverWorkspace`,
# which is the edge every
# other CLI-spawning journey in this file already pays.
# llmlint: ignore[e2e_not_mocked] Only GitHub's Projects API is doubled to avoid writing the shared live board; the pinned store, recipes and source configuration are real.  # noqa: E501
def test_project_copy_files_each_task_issue_in_the_repository_its_own_record_names(
    tmp_path: Path,
) -> None:
    """A task's `repositories` decides where its issue is created; none means its project's.

    Read off the fixture's own record of `createIssue` per created title: the task naming
    this repository carries the configured repository's node id, the task naming the
    sibling carries the sibling's, and the task naming none carries the node id of the
    repository the project's own issue was created in — which is the configured one here
    because the project names none, and is asserted as the project issue's rather than
    as the fallback so a source that stopped placing by the parent would fail even where
    the two coincide. Each task issue is then a sub-issue of the
    project issue whatever repository it lives in, which is the cross-repository pairing
    GitHub permits under one owner, and each distinct repository is looked up once for
    the whole command.
    """
    _write_placed_project(tmp_path, PLACED_TASK_TITLES)
    copied = _copy_placed_project(tmp_path)

    assert copied.returncode == 0, copied.stdout + copied.stderr
    assert {issue.title for issue in BOARD.created} == {
        PLACED_PROJECT,
        *PLACED_TASK_TITLES.values(),
    }
    project = _created_titled(PLACED_PROJECT)
    assert project.repository == CONFIGURED_REPOSITORY, (
        "a project naming no repository is created in the configured one, and this one "
        f"was created in {project.repository}"
    )
    created_in = {
        creation.get("title"): creation.get("repositoryId")
        for creation in _write_inputs(_Operation.CREATE_ISSUE)
    }
    expected_in = {
        PLACED_TASK_TITLES[_hosted(CONFIGURED_REPOSITORY)]: CONFIGURED_REPOSITORY,
        PLACED_TASK_TITLES[_hosted(SIBLING_REPOSITORY)]: SIBLING_REPOSITORY,
        PLACED_TASK_TITLES[None]: project.repository,
    }
    for title, repository in expected_in.items():
        assert created_in[title] == REPOSITORY_NODE_IDS[repository], (
            f"{title!r} has to be created in {repository}, and this copy created {created_in}"
        )
    filed = _filed()
    assert filed == {
        (project.content_id, _created_titled(title).content_id)
        for title in PLACED_TASK_TITLES.values()
    }, f"every task issue is a sub-issue of the project's, and this copy filed {filed}"
    lookups = _looked_up()
    expected_lookups = sorted(
        str(repository) for repository in (CONFIGURED_REPOSITORY, SIBLING_REPOSITORY)
    )
    assert sorted(str(repository) for repository in lookups) == expected_lookups, (
        "each distinct repository is resolved once per command, and this copy looked up "
        f"{[str(repository) for repository in lookups]}"
    )


@pytest.mark.parametrize("refusal", PLACEMENT_REFUSALS.values(), ids=PLACEMENT_REFUSALS)
def test_project_copy_is_refused_for_a_task_whose_repository_cannot_hold_its_issue(
    tmp_path: Path, refusal: _PlacementRefusal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A task naming a repository its issue cannot be created in is refused by name.

    Three arms, each refused before `createIssue` rather than creating an issue that
    `addSubIssue` would then leave orphaned: a repository under another owner than the
    project issue's, one the token cannot see, and one that is not on GitHub at all. The
    refusal names the task and the repository, the fixture's record holds no
    `createIssue` for that task, and only the arm that has to ask GitHub whether the
    repository is there is looked up — the other two are decided from the origin's own
    spelling. The project's own issue, created before its task was refused, is taken back
    with `deleteIssue`, so the board is left as the copy found it.
    """
    # Visibility is public here; the backend's ownership and token checks are the subject.
    boundary_home.answering(
        monkeypatch, public=(*boundary_home.FIXTURE_REPOSITORIES, refusal.origin)
    )
    title = "feat: change a repository this copy cannot file in"
    _write_placed_project(tmp_path, {refusal.origin: title})
    copied = _copy_placed_project(tmp_path)

    assert copied.returncode != 0, copied.stdout
    assert title in copied.stderr, copied.stderr
    assert refusal.slug in copied.stderr, copied.stderr
    assert title not in {issue.title for issue in BOARD.created}, (
        "a task whose repository is refused has no issue created for it, and this copy "
        f"created {[issue.title for issue in BOARD.created]}"
    )
    asked = [str(repository) for repository in _looked_up()]
    assert (refusal.slug in asked) is refusal.looked_up, f"this copy asked GitHub about {asked}"
    assert not BOARD.issues_created_and_kept(), (
        "a refused copy takes back the project issue it had created before the refusal, "
        f"and this one left {[issue.title for issue in BOARD.issues_created_and_kept()]}"
    )


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]
# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]


def test_project_copy_is_refused_when_the_configured_repository_is_unreachable(
    tmp_path: Path,
) -> None:
    """A repository the token cannot see refuses the copy before anything is created."""
    _write_local_project(tmp_path)
    with _serving_board() as remote:
        environment = _plan_environment(tmp_path)
        environment.update(remote)
        environment["ONETASKGRAPH_SOURCES__PLANS__CONFIG__REPOSITORY"] = str(UNREACHABLE_REPOSITORY)
        copied = subprocess.run(
            ["just", "plans", "project", "copy", LOCAL_QUALIFIED, "--to", "plans"],
            cwd=REPO_ROOT,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )

    assert copied.returncode != 0, copied.stdout
    assert str(UNREACHABLE_REPOSITORY) in copied.stderr, copied.stderr
    assert not BOARD.created, (
        "a repository this destination cannot reach has to refuse before it creates "
        f"anything, and it created {[issue.title for issue in BOARD.created]}"
    )


#: How a refusal journey asks for the report rather than the wait. Empty on a pin below
#: the floor, because the release it would name has no pacing settings at all and asking
#: for one is refused before the copy starts — which is itself asserted below.
_REPORT_PROMPTLY: dict[str, str] = {} if held_below_the_pacing_floor() else {"retry_budget_ms": "0"}


def _refusal_sentence(result: subprocess.CompletedProcess[str]) -> str:
    """The one line of a refused copy that says what went wrong.

    The recipe prints the commands it runs and `just` prints its own failure after, so
    a comparison over whole stderr would be comparing the wrapper's noise as much as
    the store's answer.
    """
    said = [line for line in result.stderr.splitlines() if line.startswith("onetaskgraph:")]
    assert said, f"a refused copy has to say why on stderr: {result.stderr}"
    return said[0]


def _copy_to_the_board(
    root: Path, remote: dict[str, str], **pacing: str
) -> subprocess.CompletedProcess[str]:
    """Copy this journey's local project onto the fixture board, under some pacing.

    One helper because the journeys below differ only in what the fixture answers and
    how fast the source is allowed to write; the copy itself is the same one an
    operator performs with `just copy-plan`, run here at the store verb so what is
    measured is the source's own request stream.
    """
    environment = _plan_environment(root)
    environment.update(remote)
    for setting, value in pacing.items():
        environment[f"ONETASKGRAPH_SOURCES__PLANS__CONFIG__PACING__{setting.upper()}"] = value
    # llmlint: ignore-block[tests_mirror_real_usage] `just plans` is an operator recipe,
    # not a private seam below one: `just copy-plan` runs this very verb with
    # `--documents` and its streams uncaptured, so what an operator reads is identical.
    return subprocess.run(
        ["just", "plans", "project", "copy", LOCAL_QUALIFIED, "--to", "plans"],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    # llmlint: ignore-end[tests_mirror_real_usage]


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] Same subject and same
# inputs as every journey beside them, so `nx affected` already selects the whole file
# together and a project of two functions would buy no selection — the split-by-cost
# shape this rule is named against. They run in `launch-monitor-observer:test`, keyed
# `launchMonitorObserverWorkspace`.
# llmlint: ignore-block[shell_test_tiers_stay_split] Neither is a shell test: both are
# Python journeys spawning the installed plan-store CLI, so there is no shell suite here
# to keep split from anything.
def test_a_secondary_rate_limit_is_told_apart_from_a_credential_this_token_lacks(
    tmp_path: Path,
) -> None:
    """The installed CLI's answer to GitHub's burst limiter, whichever release is pinned.

    Both halves send the same forbidden status and differ only in what the body says,
    which is the whole of the distinction: the copies this host runs were being refused
    by the secondary limiter and reported as a permission problem, so an operator went
    and widened a token that was never the trouble while every retry extended the
    refusal. Driven against the binary this checkout installs rather than read off a
    release note, because the question is about the program this checkout spawns.

    On a pin below :data:`PACING_FLOOR` the two answers are the *same* sentence, and
    asserting that is what would keep such a pin honest — a note saying this host still
    reports a limiter as a credential would otherwise outlive the release that stopped
    it. This host is at that floor, so that branch is not taken and the assertions
    below it are the measurement.
    """
    _write_local_project(tmp_path)
    with _serving_board(refusal=SECONDARY_LIMIT) as remote:
        limited = _copy_to_the_board(tmp_path, remote, **_REPORT_PROMPTLY)
    with _serving_board(refusal=FORBIDDEN) as remote:
        forbidden = _copy_to_the_board(tmp_path, remote, **_REPORT_PROMPTLY)

    assert limited.returncode != 0, limited.stdout
    assert forbidden.returncode != 0, forbidden.stdout
    if held_below_the_pacing_floor():
        assert _refusal_sentence(limited) == _refusal_sentence(forbidden), (
            f"onetaskgraph {adopted_release()} is below the {PACING_FLOOR} that tells "
            "these two apart, so both have to come back as the same credential "
            "sentence; one of them naming a limiter means this pin has reached that "
            "floor and the branch below is the measurement to keep"
        )
        assert "credential" in _refusal_sentence(limited), (
            "a release below the floor reports a burst-limiter refusal as a credential "
            f"problem, and this one said: {_refusal_sentence(limited)}"
        )
        return

    said = limited.stderr.lower()
    assert "secondary rate limit" in said, (
        "a burst-limiter refusal has to name that limiter, or an operator reads it as a "
        f"credential problem: {limited.stderr}"
    )
    assert "pacing.min_mutation_interval_ms" in limited.stderr, (
        "the report has to name the setting that answers this limiter, since polling it "
        f"only extends it: {limited.stderr}"
    )
    assert "rate limit" not in forbidden.stderr.lower(), (
        "a forbidden status saying nothing about a limit is a permission this token "
        f"lacks, and reporting it as a rate limit is the opposite error: {forbidden.stderr}"
    )


# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] This journey's placement
# among the launch journeys (`launch-monitor-observer`, then the whole of `orchestrator-e2e`)
# predates this change, which replaced its elapsed-time control with a copy configured at twice
# the shipped interval, about twelve seconds more; re-homing the measuring journeys into a
# project of their own is the drafted follow-up.
# llmlint: ignore[e2e_not_mocked] Only GitHub's Projects API is doubled to avoid writing the shared live board; the pinned store, recipes and source configuration are real.  # noqa: E501
def test_a_copy_paces_its_content_creating_mutations(tmp_path: Path) -> None:
    """How fast a copy writes, measured at the far end of the wire.

    A gap between two mutations is only observable where they land, so the fixture is
    what times them; the source's own scheduling is invisible from outside it. As shipped,
    the store keeps GitHub's own published ceiling on content-generating requests over its
    minute rather than by spacing every mutation, so no minute carries more than the
    ceiling; an interval configured through the pacing setting still spaces every mutation,
    each gap asserted near that interval.
    """
    _write_local_project(tmp_path)
    with _serving_board() as remote:
        shipped = _copy_to_the_board(tmp_path, remote)
        as_shipped = _mutation_gaps(_GitHubFixture.requests)
        created = _creations(_GitHubFixture.requests)

    assert shipped.returncode == 0, shipped.stdout + shipped.stderr
    assert len(as_shipped) >= 1, (
        "a copy from private authoring creates an issue and attaches it to the board; "
        f"this sent {len(as_shipped) + 1}"
    )
    busiest = max(sum(1 for later in created if 0 <= later - at < 60) for at in created)
    assert busiest <= CONTENT_CREATION_PER_MINUTE, (
        f"no minute may carry more than {CONTENT_CREATION_PER_MINUTE} content creations; "
        f"one carried {busiest}"
    )

    configured_root = tmp_path / "configured"
    configured_root.mkdir()
    _write_local_project(configured_root)
    longer = 2 * EVEN_MUTATION_INTERVAL
    with _serving_board() as remote:
        configured = _copy_to_the_board(
            configured_root, remote, min_mutation_interval_ms=str(round(longer * 1000))
        )
        spaced = _mutation_gaps(_GitHubFixture.requests)

    assert configured.returncode == 0, configured.stdout + configured.stderr
    assert min(spaced) >= longer * 0.9, (
        "a copy configured to space its mutations further apart has to keep that interval; "
        f"the shortest gap it left was {min(spaced):.3f}s of {longer}s"
    )


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]


# llmlint: ignore-end[shell_test_tiers_stay_split]
# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]


def _emitted_schema(root: str) -> Mapping[str, object]:
    """One root of the schema bundle the provisioned CLI emits about its own output.

    Read from the running binary rather than kept here: that bundle is generated from the
    types the CLI serialises, so a document validated against it is validated against the
    release this checkout installed, and a copy of it in this file would drift from the
    next one in silence.
    """
    emitted = subprocess.run(
        [str(ONETASKGRAPH_BIN), "schema"],
        text=True,
        capture_output=True,
        check=False,
    )
    assert emitted.returncode == 0, emitted.stderr
    roots = json.loads(emitted.stdout)["roots"]
    assert root in roots, f"onetaskgraph {ADOPTED} emits no {root} schema: {sorted(roots)}"
    schema = roots[root]
    assert isinstance(schema, dict)
    return schema


# llmlint: ignore-block[modern_domain_modeling] These documents' shape has one source, the
# schema the installed CLI emits, and every read here is validated against it. A typed
# restatement in this file is a second copy of that contract, which
# `contracts_have_one_source_or_a_drift_gate` refused at this site twice, key gate and all.
def _conforming(document: str, root: str) -> dict[str, object]:
    parsed = json.loads(document)
    jsonschema.validate(parsed, _emitted_schema(root))
    assert isinstance(parsed, dict)
    return parsed


# llmlint: ignore-end[modern_domain_modeling]


#: The project the member journey copies, and its two tasks: the one a `--member` copy
#: names and the one it leaves out.
MEMBERS_PROJECT = _ProjectId("members")
NAMED_MEMBER = "named"
UNNAMED_MEMBER = "unnamed"
#: The second committed `local-md` source, which the member journey copies into. Pointed
#: at a directory of the journey's own for the reason the authoring root is.
EXAMPLES_SOURCE = "examples"
EXAMPLES_ROOT_ENV = f"ONETASKGRAPH_SOURCES__{EXAMPLES_SOURCE.upper()}__CONFIG__ROOT"


def _front_matter(record: Path) -> dict[str, object]:
    """The fields ``record``'s front matter holds, as the store wrote them."""
    fields = yaml.safe_load(
        record.read_text(encoding="utf-8").removeprefix("---\n").partition("\n---")[0]
    )
    assert isinstance(fields, dict), record
    return fields


def _node_record(root: Path, node: str) -> Path:
    """The record under ``root`` the store filed for the plan node ``node``.

    Found by the node id the record carries, because the store names a task file by the
    slug of its title rather than by its node.
    """
    (found,) = [record for record in (root / "tasks").rglob("*.md") if _node_of(record) == node]
    return found


def _node_of(record: Path) -> object:
    """The node id ``record``'s metadata carries, or `None` where it carries none."""
    metadata = _front_matter(record).get("metadata")
    return metadata.get("onepipeline.id") if isinstance(metadata, dict) else None


def _node_task(source: str, root: Path, node: str) -> str:
    """The qualified id the store gave the plan node ``node`` filed under ``root``."""
    native = _node_record(root, node).relative_to(root / "tasks").with_suffix("")
    return f"{source}:{native.as_posix()}"


def _node_ids(environment: dict[str, str], project: str) -> dict[str, str]:
    """Each task of the qualified ``project`` by its qualified id, mapped to its node id."""
    source, _, native = project.partition(":")
    listed = _plans_json(environment, "task", "list", "--source", source, "--project", native)
    assert listed.returncode == 0, listed.stdout + listed.stderr
    return {
        str(held["id"]): str(held["item"]["metadata"]["onepipeline.id"])
        for held in json.loads(listed.stdout)["items"]
    }


def _write_members_project(root: Path, revision: str) -> None:
    plan = PlanDocument(
        name=MEMBERS_PROJECT,
        tasks=[
            PlanNode(
                id=member,
                title=f"feat: {member} member",
                task=f"## What\nThe {member} member, {revision}.\n",
            )
            for member in (NAMED_MEMBER, UNNAMED_MEMBER)
        ],
    )
    write_plan_project(root, plan)


def _plans_json(environment: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    """One plan-store verb under `--json`, run as an operator runs it: `just plans`."""
    return subprocess.run(
        ["just", "plans", *args, "--json"],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def test_a_member_copy_writes_the_named_member_and_leaves_the_rest_untouched(
    tmp_path: Path,
) -> None:
    """`project copy --member` between the two committed `local-md` sources.

    The write-back projects one settled node at a time, and what makes that cheap is a
    copy that reads and writes the project and that node alone. So the unnamed member is
    given a change of its own before the member copy runs: a copy that still walked every
    task would carry it into the destination, and its record staying byte-for-byte what
    the first copy wrote is what says it was not written.

    A local source meters no requests, so its report carries no `spent` at all — absent
    rather than zero, which is what tells a caller nothing was metered from a copy that
    cost nothing.
    """
    authoring, examples = tmp_path / "authoring", tmp_path / "examples"
    authoring.mkdir()
    examples.mkdir()
    environment = _plan_environment(authoring)
    environment[EXAMPLES_ROOT_ENV] = str(examples)
    project = f"{AUTHORING_SOURCE}:{MEMBERS_PROJECT}"

    _write_members_project(authoring, "first revision")
    whole = _plans_json(environment, "project", "copy", project, "--to", EXAMPLES_SOURCE)
    assert whole.returncode == 0, whole.stdout + whole.stderr
    unnamed_record = _node_record(examples, UNNAMED_MEMBER)
    named_record = _node_record(examples, NAMED_MEMBER)
    unnamed_before = unnamed_record.read_bytes()

    # Update through the store so the private source keeps the copy links it owns.
    # Replacing its complete records would discard those links along with the old body.
    for changed in (NAMED_MEMBER, UNNAMED_MEMBER):
        body = tmp_path / f"{changed}-body.md"
        body.write_text(f"## What\nThe {changed} member, second revision.\n", encoding="utf-8")
        updated = _plans_json(
            environment,
            *("task", "update", _node_task(AUTHORING_SOURCE, authoring, changed)),
            *("--body-file", str(body)),
        )
        assert updated.returncode == 0, updated.stdout + updated.stderr
    member = _plans_json(
        environment,
        *("project", "copy", project, "--to", EXAMPLES_SOURCE),
        *("--member", _node_task(AUTHORING_SOURCE, authoring, NAMED_MEMBER)),
    )

    assert member.returncode == 0, member.stdout + member.stderr
    report = _conforming(member.stdout, "CopyReport")
    items = report["items"]
    assert isinstance(items, list)
    assert [item["source"] for item in items] == [
        project,
        _node_task(AUTHORING_SOURCE, authoring, NAMED_MEMBER),
    ], f"a member copy reports the project and the member it names, and nothing else: {items}"
    assert "second revision" in named_record.read_text(encoding="utf-8"), (
        "the named member's change did not reach its destination record"
    )
    unnamed_source = _node_record(authoring, UNNAMED_MEMBER)
    assert "second revision" in unnamed_source.read_text(encoding="utf-8"), (
        "the unnamed member has no pending change to leave behind"
    )
    assert unnamed_record.read_bytes() == unnamed_before, (
        "a member copy rewrote the destination record of a task it did not name"
    )
    assert "spent" not in report, (
        f"a copy between two local sources meters nothing, so it reports no `spent`: {report}"
    )


def test_a_refused_verb_under_json_writes_a_failure_document(tmp_path: Path) -> None:
    """What a caller reads off stdout when the store refuses, instead of parsing stderr.

    The write-back decides whether to try again from this document's `class`: `refused`
    is an answer repeating the request cannot change, which is the one a caller must not
    spend another attempt on.
    """
    environment = _plan_environment(tmp_path)
    refused = _plans_json(environment, "task", "show", f"{AUTHORING_SOURCE}:absent/task")

    assert refused.returncode == 1, refused.stdout + refused.stderr
    failure = _conforming(refused.stdout, "FailureDocument")["failure"]
    assert isinstance(failure, dict)
    assert failure["class"] == "refused", (
        f"a task the source does not hold is a refusal, and this said {failure}"
    )


COMMENTS_PROJECT = _ProjectId("comments")
COMMENTED_TASK = _NodeId("commented")
#: The line a `local-md` task file opens each comment's block with, naming the comment's
#: id. What follows it, up to the next one, is the block that comment is rendered as.
COMMENT_OPENED = re.compile(r'<!-- onetaskgraph:comment id="([^"]+)"[^>]*-->')


def _comment_blocks(record: Path) -> dict[str, str]:
    """Each comment the task file's `## Comments` section holds, by id, in file order."""
    _, heading, section = record.read_text(encoding="utf-8").partition("\n## Comments\n")
    if not heading:
        return {}
    parts = COMMENT_OPENED.split(section)
    return {
        comment_id: block.strip()
        for comment_id, block in zip(parts[1::2], parts[2::2], strict=True)
    }


# llmlint: ignore-block[modern_domain_modeling] A listed comment's fields have one source, the
# `CommentList` schema the installed CLI emits and `_conforming` validates against, for the
# reason the block around `_conforming` gives: a named model of them here was refused by
# `contracts_have_one_source_or_a_drift_gate` as a second copy of that contract.
def _listed_comments(environment: dict[str, str], task: str) -> list[tuple[str, str]]:
    """Each comment `task comment list` answers for the task as `(id, body)`, oldest first.

    Read off the document `_conforming` has already held to the published schema, which is
    what declares those fields, so the pair names no field of its own.
    """
    listed = _plans_json(environment, "task", "comment", "list", task)
    assert listed.returncode == 0, listed.stdout + listed.stderr
    comments = _conforming(listed.stdout, "CommentList")["comments"]
    assert isinstance(comments, list)
    return [(comment["id"], comment["body"]) for comment in comments]


# llmlint: ignore-end[modern_domain_modeling]


def test_a_task_comment_is_added_listed_edited_and_deleted_on_a_local_task(
    tmp_path: Path,
) -> None:
    """`task comment add`, `list`, `edit` and `delete` on a `local-md` task.

    Every comment the follow-up agent leaves on a board goes through these verbs, so
    each is held to what it leaves behind rather than to its exit code: what `list`
    answers next, and the block the task's own file carries. Two comments are written so
    an edit and a delete can each be seen to touch the one they name and no other.
    """
    root = tmp_path / "authoring"
    root.mkdir()
    environment = _plan_environment(root)
    write_plan_project(
        root,
        PlanDocument(
            name=COMMENTS_PROJECT,
            tasks=[
                PlanNode(
                    id=COMMENTED_TASK,
                    title="feat: commented task",
                    task="## What\nA task to comment on.\n",
                )
            ],
        ),
    )
    task = _node_task(AUTHORING_SOURCE, root, COMMENTED_TASK)
    record = _node_record(root, COMMENTED_TASK)

    def body_file(name: str, body: str) -> str:
        path = tmp_path / f"{name}.md"
        path.write_text(body, encoding="utf-8")
        return str(path)

    def added(name: str, body: str) -> str:
        result = _plans_json(
            environment, "task", "comment", "add", task, "--body-file", body_file(name, body)
        )
        assert result.returncode == 0, result.stdout + result.stderr
        comment = _conforming(result.stdout, "Comment")
        assert comment["body"] == body, f"`add` answered a body other than the one sent: {comment}"
        assert isinstance(comment["id"], str)
        return comment["id"]

    kept_body = "Root cause: the watch filtered its own line.\n\nSeen in `just status`.\n"
    changed_body = "Duplicate of the issue already open.\n"
    kept = added("kept", kept_body)
    changed = added("changed", changed_body)

    assert _listed_comments(environment, task) == [(kept, kept_body), (changed, changed_body)]
    blocks = _comment_blocks(record)
    assert list(blocks) == [kept, changed], f"the task file holds {list(blocks)}"
    assert kept_body.strip() in blocks[kept], blocks[kept]
    assert changed_body.strip() in blocks[changed], blocks[changed]

    edited_body = "Same root cause as the open issue; commenting there instead.\n"
    edit = _plans_json(
        environment,
        *("task", "comment", "edit", task, changed),
        *("--body-file", body_file("edited", edited_body)),
    )
    assert edit.returncode == 0, edit.stdout + edit.stderr
    edited = _conforming(edit.stdout, "Comment")
    assert (edited["id"], edited["body"]) == (changed, edited_body), edited

    assert _listed_comments(environment, task) == [(kept, kept_body), (changed, edited_body)]
    after_edit = _comment_blocks(record)
    assert list(after_edit) == [kept, changed], f"the task file holds {list(after_edit)}"
    assert after_edit[kept] == blocks[kept], "an edit of one comment rewrote another's block"
    assert edited_body.strip() in after_edit[changed], after_edit[changed]
    assert changed_body.strip() not in after_edit[changed], after_edit[changed]

    delete = _plans_json(environment, "task", "comment", "delete", task, changed)
    assert delete.returncode == 0, delete.stdout + delete.stderr
    assert _conforming(delete.stdout, "DeletedComment")["deleted"] == changed

    assert _listed_comments(environment, task) == [(kept, kept_body)]
    after_delete = _comment_blocks(record)
    assert after_delete == {kept: after_edit[kept]}, (
        f"deleting one comment has to leave the other's block exactly as it was: {after_delete}"
    )

    settled = record.read_bytes()
    again = _plans_json(environment, "task", "comment", "delete", task, changed)
    assert again.returncode == 1, again.stdout + again.stderr
    failure = _conforming(again.stdout, "FailureDocument")["failure"]
    assert isinstance(failure, dict)
    assert failure["class"] == "refused", (
        f"deleting a comment the task no longer holds is a refusal, and this said {failure}"
    )
    assert record.read_bytes() == settled, "a refused delete still rewrote the task file"


# llmlint: ignore-block[e2e_not_mocked] The one boundary doubled is GitHub's Projects API, for
# the reason the block around `_Board` above gives; the installed `onetaskgraph`, `just
# plans` and the committed `plans` source are real, and `spent` is read off their stdout.
def test_a_copy_onto_the_board_reports_what_it_spent(tmp_path: Path) -> None:
    """A board copy says how many requests it sent and what they cost the GraphQL budget.

    Held to the requests the fixture board actually served for this one command, because
    a report that estimated its own count would read as an answer while saying nothing
    about the allowance this host keeps running out of.
    """
    _write_local_project(tmp_path)
    with _serving_board() as remote:
        environment = _plan_environment(tmp_path)
        environment.update(remote)
        copied = _plans_json(environment, "project", "copy", LOCAL_QUALIFIED, "--to", "plans")
        served = len(_GitHubFixture.requests)

    assert copied.returncode == 0, copied.stdout + copied.stderr
    report = _conforming(copied.stdout, "CopyReport")
    spent = report.get("spent")
    assert isinstance(spent, dict), f"a board copy has to report what it spent: {report}"
    assert spent["requests"] == served, (
        f"the copy reported {spent['requests']} requests where the board served {served}"
    )
    budgets = spent["budgets"]
    assert isinstance(budgets, list)
    assert any(entry["budget"] == "graphql" for entry in budgets), (
        f"a board copy spends the GraphQL budget, and its report names only {budgets}"
    )


#: The plan the review-through-a-copy journey authors: one task depending on the other, as
#: every real plan's tasks do, and the attestation its review records on each.
REVIEWED_PROJECT = _ProjectId("reviewed")
REVIEWED_UPSTREAM = "feat: upstream"
REVIEWED_DOWNSTREAM = "feat: downstream"
REVIEW_KIND = "plan-review"
REVIEW_BAR = "plan-bar-fingerprint"


def _review_states(environment: dict[str, str], project: str) -> dict[str, str]:
    """Each task of ``project`` mapped to what `project attestation check --tasks` answers.

    Read without `_store`'s exit assertion, because the check exits 3 whenever a record is
    not valid, and that answer — each state and its reason — is what a failure has to show.
    """
    checked = subprocess.run(
        [
            str(ONETASKGRAPH_BIN),
            *("project", "attestation", "check", project),
            *("--kind", REVIEW_KIND, "--bar", REVIEW_BAR, "--tasks", "--json"),
        ],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert checked.returncode in (0, 3), checked.stdout + checked.stderr
    return {
        entry["id"]: entry["state"] + (f" ({entry['reason']})" if entry.get("reason") else "")
        for entry in json.loads(checked.stdout)["tasks"]
    }


# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] The edge this journey runs
# behind is the one every board journey in this module already pays — the installed
# plan-store CLI against the module's loopback board, in `launch-monitor-observer:test` —
# and the task adopting the store this proves names this module as its home; re-homing
# the module's journeys is enforcement configuration this change may not move.
def test_a_plan_review_stays_valid_on_the_board_copy_of_a_task_with_a_dependency(
    tmp_path: Path,
) -> None:
    """A task's `plan-review` survives the copy that puts its plan on the board.

    The launch gate refuses a task whose plan review is not valid, and onetaskgraph 0.14.15
    voided the review of every task with a dependency once the plan was copied onto the
    board, because the copy renumbers the dependency edge the digest covers — so every real
    plan was refused at launch. Driven through the installed `node_modules/.bin/onetaskgraph`: the
    review is attested on both tasks of an authoring plan, the plan is copied with its
    documents onto the loopback GitHub Projects board, and the copy is checked.
    """
    write_plan_project(
        tmp_path,
        {
            "schema_version": 3,
            "name": REVIEWED_PROJECT,
            "tasks": [
                {
                    "id": "upstream",
                    "persona": "engineer",
                    "title": REVIEWED_UPSTREAM,
                    "task": "## What\nBuild the base.\n",
                },
                {
                    "id": "downstream",
                    "persona": "engineer",
                    "title": REVIEWED_DOWNSTREAM,
                    "deps": ["upstream"],
                    "task": "## What\nBuild on the base.\n",
                },
            ],
        },
    )
    authored = f"{AUTHORING_SOURCE}:{REVIEWED_PROJECT}"
    with _serving_board() as remote:
        environment = _plan_environment(tmp_path)
        environment.update(remote)
        # How fast a copy writes is the pacing journey's subject, not this one's.
        environment["ONETASKGRAPH_SOURCES__PLANS__CONFIG__PACING__MIN_MUTATION_INTERVAL_MS"] = "0"
        tasks = _listed(environment, "--project", authored)
        assert len(tasks) == 2, tasks
        for task in tasks:
            _store(
                environment,
                *("task", "attest", task, "--kind", REVIEW_KIND),
                *("--by", "plan-review judge", "--bar", REVIEW_BAR),
            )
        assert set(_review_states(environment, authored).values()) == {"valid"}

        report = json.loads(
            _store(environment, "project", "copy", authored, "--to", "plans", "--documents")
        )
        placed = {
            outcome["source"]: outcome["destination"]
            for outcome in report["items"]
            if outcome.get("destination") is not None
        }
        board_project = placed[authored]
        upstream, downstream = (
            placed[task] for task in sorted(tasks, key=lambda task: "downstream" in task)
        )
        # The edge reached the board, so the digest the copy is checked against covers one.
        edges = _store(environment, "task", "deps", downstream)
        assert upstream in edges, f"the copy of {downstream} carries no edge to {upstream}: {edges}"

        on_board = _review_states(environment, board_project)

    assert on_board == {upstream: "valid", downstream: "valid"}, (
        f"the board copy of {authored} answers {on_board} where both reviews must stay valid"
    )


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]


#: The plan the withdrawn-task launch-check journey authors: a task the launch runs, and one
#: withdrawn after its review, which the launch omits.
WITHDRAWN_PROJECT = _ProjectId("withdrawn")
LIVE_TITLE = "test: still planned"
WITHDRAWN_TITLE = "test: closed as not planned"
#: What the review voids both tasks with: an edit to each after it was reviewed.
EDITED_BODY = "## What\nReply with done.\n\n## Why\nEdited after review.\n\n"
EDITED_BODY += "## Acceptance criteria\n- The task settles.\n"


@dataclass(frozen=True)
class _PlanCheckAnswer:
    """`onepipeline plan check --json`: each refusal's reason, each check that failed to run."""

    reasons: tuple[str, ...]
    unrunnable: tuple[str, ...]

    @classmethod
    def parse(cls, stdout: str) -> _PlanCheckAnswer:
        """Read the engine's answer, refusing one whose refusals or checks are misshapen."""
        answer = json.loads(stdout)
        refusals, unrunnable = answer["refusals"], answer["unrunnable"]
        assert isinstance(refusals, list) and isinstance(unrunnable, list), answer
        reasons = tuple(refusal["reason"] for refusal in refusals)
        checks = tuple(entry["check"] for entry in unrunnable)
        assert all(isinstance(text, str) for text in reasons + checks), answer
        return cls(reasons=reasons, unrunnable=checks)


def _plan_review_states(environment: dict[str, str], project: str) -> dict[str, str]:
    """Each task of ``project`` mapped to its `plan-review` state under the launch's real bar."""
    checked = subprocess.run(
        [
            str(ONETASKGRAPH_BIN),
            *("project", "attestation", "check", project),
            *("--kind", REVIEW_KIND, "--bar", review_bar(), "--tasks", "--json"),
        ],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert checked.returncode in (0, 3), checked.stdout + checked.stderr
    return {entry["id"]: entry["state"] for entry in json.loads(checked.stdout)["tasks"]}


# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split] This journey drives the launch gate through the engine's `plan check` over the pinned store and the planner's real review bar, the same inputs as the launch journeys around it in `launch-monitor-observer`; no narrower project holds the engine, the store and the planner graph together, so a project of its own would carry the same inputs and dependencies as this one.  # noqa: E501
def test_the_launch_check_skips_a_withdrawn_tasks_void_review_and_refuses_a_live_ones(
    tmp_path: Path,
) -> None:
    """Only a task the launch loads is held to its `plan-review`.

    A launch omits a withdrawn task (closed as not planned), so a void review on one asks
    for a re-review of work that will never run. Driven through the engine's own `plan
    check` with the check `config/onepipeline.launch.yaml` registers, which is what a launch
    runs before dispatching: both tasks are reviewed, edited so both reviews are void, and
    one withdrawn; the live task is still refused and the withdrawn one is not named.
    """
    # llmlint: ignore-block[modern_domain_modeling] The plan's shape has one source, the
    # engine's loader, which the store and the launch validate it against. A typed
    # restatement here would be a second copy of that contract.
    write_plan_project(
        tmp_path,
        {
            "schema_version": 3,
            "name": WITHDRAWN_PROJECT,
            "tasks": [
                {"id": node, "persona": "engineer", "title": title, "task": "## What\nWork.\n"}
                for node, title in (("live", LIVE_TITLE), ("withdrawn", WITHDRAWN_TITLE))
            ],
        },
    )
    # llmlint: ignore-end[modern_domain_modeling]
    project = f"{AUTHORING_SOURCE}:{WITHDRAWN_PROJECT}"
    environment = _plan_environment(tmp_path)
    titled = {
        task["item"]["title"]: task["id"]
        for task in json.loads(_store(environment, "task", "list", "--project", project))["items"]
    }
    live, withdrawn = titled[LIVE_TITLE], titled[WITHDRAWN_TITLE]
    attested_reviewed(project, environment)
    edited = tmp_path / "edited.md"
    edited.write_text(EDITED_BODY, encoding="utf-8")
    for task in (live, withdrawn):
        _store(environment, "task", "update", task, "--body-file", str(edited))
    _store(environment, "task", "update", withdrawn, "--status", _Terminal.WITHDRAWN)
    assert _plan_review_states(environment, project) == {live: "void", withdrawn: "void"}

    registered = yaml.safe_load(
        (REPO_ROOT / "config" / "onepipeline.launch.yaml").read_text(encoding="utf-8")
    )["checks"]
    checked = subprocess.run(
        [str(REPO_ROOT / "scripts" / "onepipeline.sh"), "plan", "check", project, "--json"]
        + [word for (check,) in registered for word in ("--check", check)],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )

    answer = _PlanCheckAnswer.parse(checked.stdout)
    assert answer.unrunnable == (), checked.stdout + checked.stderr
    assert f"{live}: plan-review is void" in "\n".join(answer.reasons), answer.reasons
    assert not [reason for reason in answer.reasons if withdrawn in reason], answer.reasons


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split]


#: The project, task and metadata value the native-query journey files, named once so the
#: task it creates and every query asking for it agree on one spelling.
FILED_PROJECT = _ProjectId("filed")
FILED_TASK_TITLE = "fix: stale cache"
FILED_METADATA_KEY = "orchestrator.follow-up"
FILED_ROOT_CAUSE = "stale-cache"
FILED_PREDICATE = f"{FILED_METADATA_KEY}/root_cause={FILED_ROOT_CAUSE}"
#: What the store records on a copied item, naming each destination it was copied to.
COPIES_KEY = "onetaskgraph.copies"


def _store(environment: dict[str, str], *args: str) -> str:
    """One verb of the provisioned plan-store CLI under this checkout's configuration.

    The binary rather than `just plans`, because a `--metadata` value is JSON and the
    recipe hands its arguments on through a shell that splits them.
    """
    result = subprocess.run(
        [str(ONETASKGRAPH_BIN), *args, "--json"],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, f"onetaskgraph {' '.join(args)}: {result.stdout}{result.stderr}"
    return result.stdout


def _listed(environment: dict[str, str], *args: str) -> list[str]:
    """The qualified ids one `task list` answers."""
    page = json.loads(_store(environment, "task", "list", *args))
    return [task["id"] for task in page["items"]]


class _CopyOutcome(TypedDict):
    """What `task copy` reports of one item it placed, in the fields read here."""

    destination: _QualifiedId
    action: str
    via: str
    link: str


def _copy_outcome(environment: dict[str, str], task: str, destination: str) -> _CopyOutcome:
    """The one outcome a `task copy` reports, held to the schema the installed CLI emits."""
    report = _conforming(
        _store(environment, "task", "copy", task, "--to", destination), "CopyReport"
    )
    items = report["items"]
    assert isinstance(items, list)
    (outcome,) = items
    return _CopyOutcome(
        destination=_QualifiedId(outcome["destination"]),
        action=outcome["action"],
        via=outcome["via"],
        link=outcome["link"],
    )


#: More tasks than the store answers on one page under this checkout's configuration.
LISTED_TASKS = 120


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker, expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split] The task that moved the helper onto the installed command names this module as this check's home, and its inputs, the installed plan-store CLI over a scratch `local-md` root, are those of the journeys beside it; it makes four short reads and waits on nothing.  # noqa: E501
def test_the_suites_store_reader_answers_every_page_and_refuses_a_source_that_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`plan_store_client` reads a listing longer than a page whole, and nothing partial."""
    project = _ProjectId("paged")
    tasks = [PlanNode(id="n0", title="feat: n0", task="## What\nWork.\n")] + [
        PlanNode(id=f"n{at}", title=f"feat: n{at}", task="## What\nWork.\n", deps=[f"n{at - 1}"])
        for at in range(1, LISTED_TASKS)
    ]
    write_plan_project(tmp_path, PlanDocument(name=project, tasks=tasks))
    qualified = f"{AUTHORING_SOURCE}:{project}"
    monkeypatch.setenv(AUTHORING_ROOT_ENV, str(tmp_path))
    first = json.loads(_store(dict(os.environ), "task", "list", "--project", qualified))
    assert first["next"] and len(first["items"]) < LISTED_TASKS, "the listing fits on one page"

    held = plan_store_client.project_tasks(qualified)

    nodes = {task.id: task.metadata["onepipeline.id"] for task in held}
    assert len(held) == len(nodes) == LISTED_TASKS
    assert set(nodes.values()) == {f"n{at}" for at in range(LISTED_TASKS)}
    edges = plan_store_client.project_edges(qualified)
    assert {(nodes[edge.dependency], nodes[edge.dependent]) for edge in edges} == {
        (f"n{at - 1}", f"n{at}") for at in range(1, LISTED_TASKS)
    }

    monkeypatch.setenv(AUTHORING_ROOT_ENV, str(tmp_path / "absent"))
    with pytest.raises(OSError, match=f"source {AUTHORING_SOURCE} could not answer"):
        plan_store_client.project_tasks(qualified)


# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker, expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split]  # noqa: E501


def _enumerations() -> list[str]:
    """The requests the board fixture served since it was last cleared that walk its items."""
    return [
        str(request.operation)
        for request in _GitHubFixture.requests
        if request.operation in BOARD_ENUMERATIONS
    ]


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] Same subject and same
# inputs as every journey beside it — the installed plan-store CLI driven against this
# module's loopback board — so `nx affected` already selects the whole file together, and a
# project of one function would buy no selection while splitting it from the private board
# fixture it drives. It runs in `launch-monitor-observer:test`,
# keyed `launchMonitorObserverWorkspace`.
# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] Same site, same reason:
# the edge it runs behind is the one every CLI-spawning journey in this file already pays,
# and its board writes are unpaced — the fixture environment sets no pacing it waits on.
def test_metadata_and_origin_queries_and_copy_links_spare_the_board(tmp_path: Path) -> None:
    """The adopted store asks a board for what it wants rather than walking it.

    Filing one follow-up ticket spent about 1,800 of GitHub's 5,000 hourly GraphQL points
    because every duplicate check and every re-copy read the whole board. The adopted
    release answers a metadata query with a board-scoped search, an origin query with the
    board's own field filter, and a re-copy through the `onetaskgraph.copies` link the
    first copy recorded on the item it copied. Each is driven here through the provisioned
    CLI and this checkout's committed sources — first from `local-md`, where the answers
    are read off files, then against the loopback board, where what each command sent is
    read off the wire.
    """
    authoring = tmp_path / "authoring"
    examples = tmp_path / "examples"
    authoring.mkdir()
    examples.mkdir()
    environment = _plan_environment(authoring)
    # Origin lookup is deliberately exercised from a public source: private copies
    # omit origin records and are found through their source-side copy links instead.
    environment["ONETASKGRAPH_SOURCES__AUTHORING__VISIBILITY"] = "public"
    environment[EXAMPLES_ROOT_ENV] = str(examples)
    write_plan_project(
        authoring,
        PlanDocument(
            name=FILED_PROJECT,
            tasks=[PlanNode(id="seed", title="feat: seed", task="## What\nNothing filed.\n")],
        ),
    )
    with _serving_board() as remote:
        environment.update(remote)
        # How fast a copy writes is the pacing journey's subject, not this one's.
        environment["ONETASKGRAPH_SOURCES__PLANS__CONFIG__PACING__MIN_MUTATION_INTERVAL_MS"] = "0"
        # A board task is filed under its project's issue, so the project reaches the board
        # first, as a plan does, before the task under test is written into it.
        _store(
            environment, "project", "copy", f"{AUTHORING_SOURCE}:{FILED_PROJECT}", "--to", "plans"
        )
        created = json.loads(
            _store(
                environment,
                *("task", "create", AUTHORING_SOURCE),
                *("--project", f"{AUTHORING_SOURCE}:{FILED_PROJECT}"),
                *("--title", FILED_TASK_TITLE, "--no-interactive"),
                *(
                    "--metadata",
                    f"{FILED_METADATA_KEY}={json.dumps({'root_cause': FILED_ROOT_CAUSE})}",
                ),
            )
        )
        filed = created["items"][0]["id"]
        seed = f"{AUTHORING_SOURCE}:seed"
        never_copied = f"{AUTHORING_SOURCE}:never-copied"

        assert _listed(
            environment, "--source", AUTHORING_SOURCE, "--metadata", FILED_PREDICATE
        ) == [filed]
        assert (
            _listed(
                environment,
                *("--source", AUTHORING_SOURCE),
                *("--metadata", f"{FILED_METADATA_KEY}/root_cause=other"),
            )
            == []
        )
        local_copy = _copy_outcome(environment, filed, EXAMPLES_SOURCE)["destination"]
        assert _listed(environment, "--source", EXAMPLES_SOURCE, "--origin", filed) == [local_copy]
        assert _listed(environment, "--source", EXAMPLES_SOURCE, "--origin", seed) == []

        first = _copy_outcome(environment, filed, "plans")
        assert (first["action"], first["via"], first["link"]) == (
            "created",
            "created",
            "recorded",
        ), f"a first copy onto the board creates its item and records the link: {first}"
        on_board = first["destination"]
        (shown,) = json.loads(_store(environment, "task", "show", filed))["items"]
        copies = shown["item"]["metadata"].get(COPIES_KEY)
        assert copies == {EXAMPLES_SOURCE: local_copy, "plans": on_board}, (
            f"{COPIES_KEY} on {filed} has to name each item it was copied to, {on_board} on "
            f"the board among them, and holds {copies}"
        )

        _GitHubFixture.requests.clear()
        assert _listed(environment, "--source", "plans", "--metadata", FILED_PREDICATE) == [
            on_board
        ]
        searches = [
            request.string("search")
            for request in _GitHubFixture.requests
            if request.operation is _Operation.SEARCH
        ]
        assert any(f'in:body "{FILED_ROOT_CAUSE}"' in search for search in searches), (
            f"a metadata query is asked of the board as a search for the value, and sent {searches}"
        )
        assert _enumerations() == [], (
            f"a metadata query walked the board's items: {_enumerations()}"
        )

        _GitHubFixture.requests.clear()
        assert _listed(environment, "--source", "plans", "--origin", filed) == [on_board]
        assert _listed(environment, "--source", "plans", "--origin", never_copied) == []
        assert any(
            request.operation is _Operation.ORIGIN_LOOKUP for request in _GitHubFixture.requests
        ), "an origin query is asked of the board's own field filter"
        assert _enumerations() == [], f"an origin query walked the board's items: {_enumerations()}"

        _GitHubFixture.requests.clear()
        again = _copy_outcome(environment, filed, "plans")
        assert again["destination"] == on_board, f"a re-copy reached another item: {again}"
        assert again["via"] == "link", (
            f"a re-copy of an item carrying {COPIES_KEY} follows it, and this one did not: {again}"
        )
        assert _enumerations() == [], (
            f"a re-copy by link walked the board's items: {_enumerations()}"
        )
    assert [issue.title for issue in BOARD.issues_created_and_kept()].count(
        FILED_TASK_TITLE
    ) == 1, "the re-copy made a second board item rather than following the link"


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]
# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]
# llmlint: ignore-end[e2e_not_mocked]


class _ProjectedStatus(StrEnum):
    """Every word onepipeline's settlement write-back projects a node's state onto.

    A copy of the engine's declaration rather than a read of it, so the journey below
    needs no checkout; the check after it is what holds the copy to `ProjectedStatus` at
    the release this host pins.
    """

    TODO = "todo"
    QUEUED = "queued"
    IN_PROGRESS = "in progress"
    IN_REVIEW = "in review"
    DONE = "done"
    CANCELLED = "cancelled"
    FAILED = "failed"
    PROVIDER_FAILED = "provider-failed"
    PARKED = "parked"
    SKIPPED = "skipped"


#: The words onetaskgraph's category vocabulary lacks, so each classifies `unknown` —
#: which the `plans` board refused outright until `onetaskgraph.yaml` gave it an option.
OUTSIDER_STATUSES = frozenset(
    {
        _ProjectedStatus.FAILED,
        _ProjectedStatus.PROVIDER_FAILED,
        _ProjectedStatus.PARKED,
        _ProjectedStatus.SKIPPED,
    }
)
#: The spelling an ambient override of the `plans` source's mapping would take, removed
#: from the journey's environment so the committed file is the mapping applied.
STATUS_MAPPING_ENV_PREFIX = "ONETASKGRAPH_SOURCES__PLANS__CONFIG__STATUS_MAPPING"


def _write_projected_project(root: Path) -> dict[str, _ProjectedStatus]:
    """Write one local task per projected word, returning each task's title and word.

    Rendered through the store writer every plan goes through and then given its word,
    because that writer files every task `todo`; the word is written the way the
    write-back writes it, as the record's own `status`.
    """
    titled = {f"projected {status.value}": status for status in _ProjectedStatus}
    plan = PlanDocument(
        name=LOCAL_PROJECT,
        tasks=[
            PlanNode(id=status.value.replace(" ", "-"), title=title)
            for title, status in titled.items()
        ],
    )
    write_plan_project(root, plan)
    for task in (root / "tasks").rglob("*.md"):
        fields = _front_matter(task)
        if fields.get("project") != LOCAL_PROJECT:
            continue
        word = json.dumps(titled[str(fields["title"])].value)
        text = task.read_text(encoding="utf-8")
        task.write_text(text.replace("status: todo\n", f"status: {word}\n", 1), encoding="utf-8")
    return titled


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] Same subject and same
# inputs as every journey beside it — the installed plan-store CLI driven against the
# loopback board — so `nx affected` already selects this module together, and a project of
# one function would buy no selection. It runs in `launch-monitor-observer:test`,
# keyed `launchMonitorObserverWorkspace`.
# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] Same site, same reason:
# the edge it pays is the one every other CLI-spawning journey in this file already pays.
def test_every_word_the_write_back_projects_outside_the_categories_reaches_the_board(
    tmp_path: Path,
) -> None:
    """A failed, parked or skipped node is filed under `Needs attention`, never refused.

    `queued` — the word a launched run writes every node it has not dispatched — rides
    along as the sharpest case of the control below: it is a category word like `todo`
    and `in progress`, so it has to reach an option of its own rather than the one the
    words outside the vocabulary share. `in review`, the word a node stopped for review is
    written as, is the same case: it reaches the `In review` option `plans` maps it to,
    never `Done` beside finished work.

    The committed `onetaskgraph.yaml` is what is exercised: the copy runs from this
    checkout with only the endpoint and credential pointed at the fixture, and any
    ambient `status_mapping` override is removed so the mapping written there is the one
    applied. A copy writes a task's status through the same classification and mapping a
    settlement write-back does, so each word is fed as a task's status, and what is read is
    the Status option the store then reports each task at — asked of the store, the way a
    reader of the board asks, rather than read off the writes the copy sent.

    The category words ride along as the control for the one property a single option
    for `unknown` could break: that no option is written for two categories. A reader tells
    items apart by the category *and* option the store reports together, because a closed
    item — `done` or `cancelled` — reads its category back off the reason it was closed
    with, whatever option it displays; an open item's category is read back from its
    option, so two categories sent to one option still read back as one pair. The two
    closed words select their own options — `Done` and `Cancelled`, the shipped names —
    before closing, so the board this journey serves carries both, the way the live one
    must for the pinned CLI to write either word at all.
    """
    _write_projected_project(tmp_path)
    environment = _plan_environment(tmp_path)
    for name in [name for name in environment if name.startswith(STATUS_MAPPING_ENV_PREFIX)]:
        del environment[name]
    word_of_node = {status.value.replace(" ", "-"): status for status in _ProjectedStatus}
    word_of_task = {
        task: word_of_node[node]
        for task, node in _node_ids(_plan_environment(tmp_path), LOCAL_QUALIFIED).items()
    }
    reached: dict[tuple[str, str], set[_ProjectedStatus]] = {}
    # llmlint: ignore[e2e_not_mocked] The live `plans` board is the one boundary this
    # journey must not reach: a write to it lands on the board holding this repository's
    # real plans and needs a credential no test may use. What is doubled stops at the wire
    # — the recipe, the installed CLI and the committed configuration are real — for the
    # reason the fixture's own directive gives.
    with _serving_board() as remote:
        environment.update(remote)
        environment["ONETASKGRAPH_SOURCES__PLANS__CONFIG__PACING__MIN_MUTATION_INTERVAL_MS"] = "0"
        copied = _plans_json(environment, "project", "copy", LOCAL_QUALIFIED, "--to", "plans")
        assert "is disabled for source plans" not in copied.stderr, copied.stderr
        assert copied.returncode == 0, copied.stdout + copied.stderr
        for entry in json.loads(copied.stdout)["items"]:
            word = word_of_task.get(str(entry["source"]))
            if word is None:
                continue
            status = _read_item(environment, str(entry["destination"])).get("status")
            assert isinstance(status, dict), status
            reached.setdefault((str(status["category"]), str(status["name"])), set()).add(word)

    assert set().union(*reached.values()) == set(_ProjectedStatus), (
        f"the copy has to file one task per projected word, and the store reports {reached}"
    )
    assert reached.get(("unknown", NEEDS_ATTENTION.name), set()) == set(OUTSIDER_STATUSES), (
        f"every word outside the category vocabulary has to sit at the "
        f"{NEEDS_ATTENTION.name!r} option and no category word with them; the store reports "
        f"{reached}"
    )
    assert reached.get(("queued", QUEUED.name), set()) == {_ProjectedStatus.QUEUED}, (
        f"`queued` has to sit at the {QUEUED.name!r} option and nothing else has to sit there; "
        f"the store reports {reached}"
    )
    assert reached.get(("in-review", IN_REVIEW.name), set()) == {_ProjectedStatus.IN_REVIEW}, (
        f"`in review` — a node stopped for review — has to sit at the {IN_REVIEW.name!r} option "
        f"and nothing else has to sit there; the store reports {reached}"
    )
    shared = {placed: words for placed, words in reached.items() if len(words) > 1}
    assert shared.keys() == {("unknown", NEEDS_ATTENTION.name)}, (
        f"only `unknown`'s words may share an option, and the store reports {reached}"
    )


def test_a_queued_task_onto_a_plans_board_without_a_queued_option_is_refused_by_name(
    tmp_path: Path,
) -> None:
    """The mapping sends `queued` to `Queued` alone, so a board lacking it refuses the write.

    A copy writes a task's status through the classification and mapping a launch's first
    projection does, so a `queued` task copied onto a `plans` board that carries every
    option but `Queued` is what that projection meets: refused naming the option, with no
    item filed for the task under another option.
    """
    root = tmp_path
    write_plan_project(
        root, PlanDocument(name=LOCAL_PROJECT, tasks=[PlanNode(id="waiting", title="waiting")])
    )
    environment = _plan_environment(tmp_path)
    waiting = _node_task(AUTHORING_SOURCE, root, "waiting")
    queued = _plans_json(environment, "task", "status", "set", waiting, "queued")
    assert queued.returncode == 0, queued.stdout + queued.stderr
    assert _category(_read_item(environment, waiting)) == "queued"
    for name in [name for name in environment if name.startswith(STATUS_MAPPING_ENV_PREFIX)]:
        del environment[name]
    without_queued = tuple(option for option in STATUS_OPTIONS if option != QUEUED)
    # llmlint: ignore[e2e_not_mocked] The live `plans` board is the one boundary this journey
    # must not reach, for the reason the journey above gives; the installed CLI and the
    # committed configuration are real.
    with _serving_board(options=without_queued) as remote:
        environment.update(remote)
        environment["ONETASKGRAPH_SOURCES__PLANS__CONFIG__PACING__MIN_MUTATION_INTERVAL_MS"] = "0"
        copied = _plans_json(environment, "project", "copy", LOCAL_QUALIFIED, "--to", "plans")

    assert copied.returncode != 0, copied.stdout + copied.stderr
    assert QUEUED.name in copied.stderr, copied.stderr
    assert not [issue for issue in BOARD.created if issue.title == "waiting"], (
        "a board without the option had the queued task filed under some other option"
    )


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]
# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]


# llmlint: ignore[e2e_not_mocked] The live `followups` board is the one boundary these
# journeys must not reach: every session's verified tickets accumulate there, and a write
# needs a credential no test may use. What is doubled stops at the wire — the installed
# CLI, `board-status` and the committed configuration are real.


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] Same subject and same
# inputs as every journey beside it — the installed plan-store CLI driven against the
# loopback board — so `nx affected` already selects this module together, and a project of
# one function would buy no selection. It runs in `launch-monitor-observer:test`,
# keyed `launchMonitorObserverWorkspace`.
# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] Same site, same reason:


# llmlint: ignore-block[e2e_not_mocked] The one boundary doubled is GitHub's Projects API, for
# the reason the block around `_Board` above gives; the installed `onetaskgraph`, the committed
# `followups` source and this checkout's `board-status` are real, and read off their output.
def _status_writes(requests: list[_GraphQLRequest]) -> list[object]:
    """The value of every Status field write among ``requests``."""
    return [
        written.get("value")
        for written in _field_writes(requests)
        if written.get("fieldId") == _BoardField.STATUS
    ]


#: What the adopted store's README says of its cache, which `AGENTS.md`'s plan-store section
#: restates per reader on this host: a listing pins the reads after it in one command, a plain
#: read by id goes to the source, a project and a document read take a pin as a task read
#: does, and a Linear item's pin is a `lin1` token over its `updatedAt` and facets.
STORE_CACHE_RULES = (
    "the version a listing, a search or a `--commented-since` result carries pins the reads "
    "that follow it in that command",
    "`project show <ID> --pin VERSION`, `project deps <ID> --pin VERSION` and "
    "`document show <ID> --pin VERSION`",
    "An **unpinned** read by id, a plain `task show <ID>`, reads the source as it always did",
    "A **Linear** item's token is `lin1`: its `updatedAt` and a digest of its facets",
)


@pytest.mark.reads_checkouts
def test_the_cache_rules_agents_md_restates_are_the_adopted_stores_and_this_host_pins_nothing() -> (
    None
):
    """The rules hold at the adopted tag, and no read in `orchestrator/` pins one.

    So any single-item read a module of `orchestrator/` makes stays unpinned, as the section
    says, until a change that pins one moves this test with it.
    """
    checkout = registered_checkouts()["github.com/nickderobertis/onetaskgraph"]
    readme = subprocess.run(
        ["git", "-C", str(checkout), "show", f"v{ADOPTED}:README.md"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert readme.returncode == 0, (
        f"the onetaskgraph checkout is behind its origin: cannot read v{ADOPTED}: {readme.stderr}"
    )
    said = " ".join(readme.stdout.split())
    assert [rule for rule in STORE_CACHE_RULES if rule not in said] == []
    # The flag a pinned read carries, held to the installed CLI's own single-item reads.
    for kind in ("task", "project", "document"):
        shown = subprocess.run(
            [str(ONETASKGRAPH_BIN), kind, "show", "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert "--pin <" in shown.stdout, f"`{kind} show` takes no `--pin`: {shown.stdout}"
    pinned = []
    for module in sorted((REPO_ROOT / "orchestrator").glob("*.py")):
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and node.value == "--pin":
                pinned.append(f"{module.name}:{node.lineno}")
    assert pinned == [], f"a store read in orchestrator/ is pinned now: {pinned}"


@pytest.mark.reads_checkouts
def test_request_prices_match_the_adopted_stores_table() -> None:
    """Reconcile prices with the registered checkout's adopted tag, fetching nothing."""
    checkout = registered_checkouts()["github.com/nickderobertis/onetaskgraph"]
    source = subprocess.run(
        [
            "git",
            "-C",
            str(checkout),
            "show",
            f"v{ADOPTED}:crates/onetaskgraph-github-projects/tests/point_cost.rs",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert source.returncode == 0, (
        f"the onetaskgraph checkout is behind its origin: cannot read v{ADOPTED}: {source.stderr}"
    )
    library = subprocess.run(
        [
            "git",
            "-C",
            str(checkout),
            "show",
            f"v{ADOPTED}:crates/onetaskgraph-github-projects/src/lib.rs",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert library.returncode == 0, library.stderr
    # Only the plain `PRICES` table: from 0.14.14 the same file also prices each document
    # a source opted in to assignees sends (`OPTED_PRICES`), and no source here opts in.
    plain = re.search(
        r"const PRICES: &\[\(&str, u64\)\] = &\[(?P<rows>.*?)\n\];", source.stdout, re.S
    )
    assert plain is not None, f"v{ADOPTED}'s point_cost.rs no longer declares `const PRICES`"
    upstream = dict(
        (name, int(price))
        for name, price in re.findall(r"\(graphql::([A-Z_]+), (\d+)\)", plain["rows"])
    )
    for price in REQUEST_PRICES.values():
        assert upstream.get(price.document) == price.points, (
            price.document,
            price.points,
            upstream.get(price.document),
        )
    page = re.search(r"pub const SEARCH_PAGE_SIZE: u32 = (\d+);", library.stdout)
    assert page is not None and int(page.group(1)) == STORE_FIRST_SEARCH_PAGE, (
        f"v{ADOPTED} sizes a board search's first page at {page and page.group(1)}, and the "
        f"page-width check holds searches to {STORE_FIRST_SEARCH_PAGE}"
    )
    measured = {first: _search_points(first) for first in MEASURED_SEARCH_PAGE_PRICES}
    assert measured == MEASURED_SEARCH_PAGE_PRICES, (measured, MEASURED_SEARCH_PAGE_PRICES)
    assert _search_points(LARGEST_PAGE) == upstream["SEARCH_ISSUES"], upstream["SEARCH_ISSUES"]


#: The plan-store source follow-up tickets live on, as `onetaskgraph.yaml` declares it.
FOLLOWUPS_SOURCE = "followups"


class _BoardSource(NamedTuple):
    """One of this checkout's two board sources, as the fixture serves it.

    The prefix is what an ambient override of that source would be spelled under, removed
    so the committed `onetaskgraph.yaml` is the mapping applied; the options and the number
    are the live board's own, which the stand-in answers under that source's configuration.
    """

    name: str
    environment_prefix: str
    options: tuple[_StatusOption, ...]
    number: int


#: Both boards, because each states its own terminal mapping and a journey over one would
#: leave the other's to a shipped default nothing here reads.
BOARD_SOURCES = (
    _BoardSource("plans", STATUS_MAPPING_ENV_PREFIX, STATUS_OPTIONS, CONFIGURED_PROJECT_NUMBER),
    _BoardSource(
        FOLLOWUPS_SOURCE, FOLLOWUPS_ENV_PREFIX, FOLLOWUPS_OPTIONS, FOLLOWUPS_PROJECT_NUMBER
    ),
)


class _Terminal(StrEnum):
    """The two terminal status categories, as the store writes them."""

    FINISHED = "done"
    WITHDRAWN = "cancelled"


class _TerminalWrite(NamedTuple):
    """What the adopted CLI sends for one terminal category: its option and its close."""

    option: _StatusOption
    close_reason: str


# llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] The close reasons are
# GitHub's `IssueStateReason` vocabulary, whose other party is GitHub's schema and the
# installed CLI that sends them; neither is readable here without the board credential no
# test may use. What this repository can gate — that the pinned CLI pairs each of its two
# terminal categories with the reason the store reads that category back off — the journeys
# below assert over the requests it really sent.
#: The two terminal categories as the adopted CLI writes each: the Status option the
#: committed mapping sends it to, and the reason GitHub records the issue closed with. Keyed
#: on the ticket vocabulary because that is where this host says a closed ticket sits at
#: `Done` or `Cancelled`, and the wire is what makes that sentence true. Both halves are
#: asserted because either alone is the defect the adoption answers: a closure without the
#: option is the card that read `Todo` while closed, and an option without the closure is an
#: open issue the store reads back as unfinished.
TERMINAL_WRITES: dict[_Terminal, _TerminalWrite] = {
    _Terminal.FINISHED: _TerminalWrite(DONE, "COMPLETED"),
    _Terminal.WITHDRAWN: _TerminalWrite(CANCELLED, "NOT_PLANNED"),
}
# llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate]


@contextmanager
def _serving_source(
    tmp_path: Path, source: _BoardSource, options: tuple[_StatusOption, ...] | None = None
) -> Iterator[dict[str, str]]:
    """Serve the board as ``source``, carrying its options unless ``options`` narrows them.

    Yields the environment a command addressed to that source runs under: this checkout's
    committed configuration with only the endpoint and credential pointed at the fixture.
    """
    environment = _plan_environment(tmp_path)
    for name in [name for name in environment if name.startswith(source.environment_prefix)]:
        del environment[name]
    with _serving_board(
        options=source.options if options is None else options, number=source.number
    ) as remote:
        environment.update(remote)
        pacing = f"ONETASKGRAPH_SOURCES__{source.name.upper()}__CONFIG__PACING"
        environment[f"{pacing}__MIN_MUTATION_INTERVAL_MS"] = "0"
        yield environment


def _board_task() -> _Issue:
    """The one task the served board holds before any write, which the writes address."""
    (task,) = [issue for issue in BOARD.issues if issue.title == BOARD_TASK_TITLE]
    return task


def _state_writes(requests: list[_GraphQLRequest]) -> list[object]:
    """The state every issue update among ``requests`` carries, which a close is."""
    return [
        request.input_value("stateInput")
        for request in _sent(_Operation.UPDATE_ISSUE, requests)
        if request.input_value("stateInput") is not None
    ]


def _addressed(requests: list[_GraphQLRequest]) -> set[object]:
    """The row or issue each mutation among ``requests`` names, whichever id it takes."""
    return {
        request.input_value("itemId") or request.input_value("id")
        for request in requests
        if request.is_mutation
    }


@pytest.mark.parametrize("source", BOARD_SOURCES, ids=[source.name for source in BOARD_SOURCES])
def test_a_terminal_write_to_a_board_item_selects_its_mapped_option_and_closes_the_issue(
    tmp_path: Path, source: _BoardSource
) -> None:
    """`done` and `cancelled` each write the option the mapping names, then close the issue.

    Driven the way a settlement write-back or a follow-up run's withdrawal reaches the board:
    one status write addressed to an item the board already holds, through the installed
    CLI and the committed mapping for ``source``. The requests are read for the two halves
    a read cannot hold apart — that the option write precedes the close, and that each names
    the addressed item and nothing else — and the store is then asked what the item reads,
    the way a reader of the board asks.
    """
    sent: dict[_Terminal, list[_GraphQLRequest]] = {}
    read: dict[_Terminal, object] = {}
    with _serving_source(tmp_path, source) as environment:
        task = _board_task()
        addressed = f"{source.name}:{task.content_id}"
        for status in TERMINAL_WRITES:
            already = len(_GitHubFixture.requests)
            written = _plans_json(environment, "task", "status", "set", addressed, status.value)
            assert written.returncode == 0, written.stdout + written.stderr
            sent[status] = _GitHubFixture.requests[already:]
            read[status] = _read_item(environment, addressed).get("status")

    for status, write in TERMINAL_WRITES.items():
        assert _status_writes(sent[status]) == [{"singleSelectOptionId": write.option.id}], (
            f"`{status.value}` has to select the {write.option.name!r} option `onetaskgraph.yaml` "
            f"maps it to on `{source.name}`; the CLI wrote {_status_writes(sent[status])}"
        )
        assert _state_writes(sent[status]) == [
            {"value": "CLOSED", "stateReason": write.close_reason}
        ], f"`{status.value}` has to close the issue as {write.close_reason}: {sent[status]}"
        assert [request.operation for request in sent[status] if request.is_mutation] == [
            _Operation.UPDATE_FIELD,
            _Operation.UPDATE_ISSUE,
        ], f"`{status.value}` has to select its option and then close, and nothing else"
        assert _addressed(sent[status]) == {task.item_id, task.content_id}, (
            f"`{status.value}` touched a card other than the one addressed: {sent[status]}"
        )
        assert read[status] == {"category": status.value, "name": write.option.name}, (
            f"the store has to read `{status.value}` back at {write.option.name!r}, and reports "
            f"{read[status]}"
        )


@pytest.mark.parametrize("source", BOARD_SOURCES, ids=[source.name for source in BOARD_SOURCES])
@pytest.mark.parametrize(
    "status", TERMINAL_WRITES, ids=[status.value for status in TERMINAL_WRITES]
)
def test_a_terminal_write_onto_a_board_without_its_mapped_option_is_refused_by_name(
    tmp_path: Path, source: _BoardSource, status: _Terminal
) -> None:
    """A board lacking the option a terminal write names refuses it before either mutation.

    There is no closure-only fallback: the whole write is refused naming the absent option,
    the issue stays open at the option it was at, and the store reads it back unchanged.
    """
    write = TERMINAL_WRITES[status]
    without = tuple(option for option in source.options if option != write.option)
    with _serving_source(tmp_path, source, without) as environment:
        task = _board_task()
        addressed = f"{source.name}:{task.content_id}"
        already = len(_GitHubFixture.requests)
        written = _plans_json(environment, "task", "status", "set", addressed, status.value)
        sent = _GitHubFixture.requests[already:]
        kept = _read_item(environment, addressed).get("status")

    assert written.returncode != 0, written.stdout + written.stderr
    assert write.option.name in written.stderr, written.stderr
    assert not [request for request in sent if request.is_mutation], (
        f"a board without {write.option.name!r} had a mutation sent for `{status.value}`: {sent}"
    )
    assert kept == {"category": "todo", "name": "Todo"}, (
        f"the refused write has to leave the item where it was, and the store reports {kept}"
    )


# llmlint: ignore-end[e2e_not_mocked]


# llmlint: ignore-block[e2e_not_mocked] The one boundary doubled is GitHub's Projects API, for


# llmlint: ignore-end[e2e_not_mocked]


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]
# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]


ONEPIPELINE_IDENTITY = "github.com/nickderobertis/onepipeline"
#: `ProjectedStatus` in onepipeline's `src/writeback.rs`, its variants, and each one's
#: serde rename, which is the word the write-back sends. Its visibility is not part of the
#: vocabulary, so a declaration is found whether or not the engine exports it
#: (`pub(crate)` from 0.52.1).
PROJECTED_STATUS_DECLARATION = re.compile(
    r"\n(?:pub(?:\([^)]*\))? )?enum ProjectedStatus \{(?P<body>.*?)\n\}", re.DOTALL
)
PROJECTED_STATUS_VARIANT = re.compile(r"^\s*([A-Z]\w*),\s*$", re.MULTILINE)
PROJECTED_STATUS_WORD = re.compile(r'#\[serde\(rename = "([^"]+)"\)\]')


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] `reads_checkouts` is not a
# narrower tier of a memoized one: it moves this check into the uncached
# `launch-monitor-observer:test-checkouts`, because its subject — onepipeline's source at the pinned
# release — is outside this workspace and no `nx.json` key could name it.
# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] Same site, same reason: a
# project edge of its own is what earns a memo, and a memo is what this check must not have.
@pytest.mark.reads_checkouts
def test_the_projected_words_the_board_journey_feeds_are_the_engines_own() -> None:
    """`_ProjectedStatus` is onepipeline's `ProjectedStatus`, word for word.

    Read at the release `config/onepipeline.version` pins, because that is the engine a
    run's write-back comes from; a word the engine adds, drops or respells would
    otherwise leave the journey above proving the mapping for a vocabulary nothing sends.
    A failure rather than a skip when no checkout is held, for the reason
    `tests/test_engine_contracts.py` gives: a drift gate that reconciles nothing passes.
    """
    checkout = registered_checkouts().get(ONEPIPELINE_IDENTITY)
    assert checkout is not None, (
        f"no registered checkout of {ONEPIPELINE_IDENTITY} on this host; clone it and "
        "register the clone with `onevcs register <path>`"
    )
    pinned = f"v{(REPO_ROOT / 'config' / 'onepipeline.version').read_text('utf-8').strip()}"
    shown = subprocess.run(
        ["git", "-C", str(checkout), "show", f"{pinned}:src/writeback.rs"],
        text=True,
        capture_output=True,
        check=False,
    )
    assert shown.returncode == 0, shown.stderr
    declaration = PROJECTED_STATUS_DECLARATION.search(shown.stdout)
    assert declaration is not None, (
        f"onepipeline {pinned} no longer declares `enum ProjectedStatus` in src/writeback.rs"
    )
    variants = PROJECTED_STATUS_VARIANT.findall(declaration.group("body"))
    declared = PROJECTED_STATUS_WORD.findall(declaration.group("body"))
    assert variants and len(declared) == len(variants), (
        f"onepipeline {pinned} declares variants {variants} with renames {declared}; every "
        "variant has to carry the rename this check reads its word from"
    )
    copied = {status.value for status in _ProjectedStatus}
    assert sorted(declared) == sorted(copied), (
        f"onepipeline {pinned} projects {sorted(declared)}, and _ProjectedStatus holds "
        f"{sorted(copied)}: missing {sorted(set(declared) - copied)}, "
        f"invented {sorted(copied - set(declared))}"
    )


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]
# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]


# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split] This journey's placement in its module's tier, now `launch-monitor-observer:test`, predates this change, which only accounts  # noqa: E501
# for the routed source the adopted configuration once added; it is a Python journey over the
# real recipe like every board journey beside it, and re-homing them is enforcement
# configuration this change may not move.
def test_missing_remote_credential_keeps_local_plan_launchable(
    tmp_path: Path, oneharness_bin: str
) -> None:
    """A missing remote token costs `plans`, not a local project's execution."""
    _write_local_project(tmp_path)
    environment = _plan_environment(tmp_path)
    # The board's credential is held set and empty rather than removed: both recipes below
    # load this checkout's gitignored `.env` for every name the environment leaves *unset*, so
    # a removed token comes back from that file in a checkout that has one. An empty value is
    # one the loader never overrides, and the store refuses it exactly as it refuses an absent
    # one. The tracked document declares no other remote source.
    environment["GH_PROJECTS_TOKEN"] = ""
    result = subprocess.run(
        ["just", "plans", "project", "list", "--allow-partial", "--json"],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert "launch" in [item["item"]["title"] for item in payload["items"]]
    # The remote board refuses for its missing credential, and the local plan is read
    # regardless.
    errors = {error["source"]: error["error"] for error in payload["errors"]}
    assert set(errors) == {"plans"}, payload["errors"]
    assert {error["kind"] for error in errors.values()} == {"auth"}, errors
    assert "GH_PROJECTS_TOKEN" in errors["plans"]["message"]

    launched_environment = _launch_environment(tmp_path / "execution", oneharness_bin)
    launched_environment.update(
        {
            "ONETASKGRAPH_SECRETS_FILE": environment["ONETASKGRAPH_SECRETS_FILE"],
            plan_root_variable.name(): str(tmp_path),
            PROMPT_LOG_ENV: str(tmp_path / "turns.jsonl"),
        }
    )
    launched_environment["GH_PROJECTS_TOKEN"] = ""
    launched = subprocess.run(
        [
            "just",
            "orchestrate",
            LOCAL_QUALIFIED,
            "--dag-graph",
            "off",
        ],
        cwd=REPO_ROOT,
        env=launched_environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert launched.returncode == 0, launched.stdout + launched.stderr
    assert (tmp_path / "turns.jsonl").is_file(), "the stored plan reached no execution turn"


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge, shell_test_tiers_stay_split]


#: What `onepipeline`'s settlement write-back prints when it cannot read the payload
#: this checkout's plan store answers with. The engine spawns `onetaskgraph project
#: show` and deserializes its answer strictly, so the `location` onetaskgraph reports
#: for every entity is refused by name — https://github.com/nickderobertis/onepipeline/issues/179.
#: Matched on the engine's own words rather than on a version comparison, because what
#: the journeys below are exempt for is the defect and not a release number: an engine
#: that can read this store never prints this, whatever it is numbered.
_WRITE_BACK_REFUSED_THE_STORE = re.compile(
    r"onetaskgraph write-back failed for .*: unknown field `location`"
)


def _engine_cannot_read_this_store(*launches: subprocess.CompletedProcess[str]) -> bool:
    """Report whether a launch's own driver said it could not read the plan store.

    Kept apart from the exemption below so that the condition — the whole of what
    decides when these journeys measure the projection again — is a plain function a
    test can drive, rather than something only observable by a journey exempting
    itself.
    """
    return any(_WRITE_BACK_REFUSED_THE_STORE.search(launch.stderr) for launch in launches)


def _exempt_while_the_engine_cannot_read_this_store(
    *launches: subprocess.CompletedProcess[str],
) -> None:
    """Stop a write-back journey the installed engine has already refused to perform.

    The two journeys that call this measure what a settlement projects back onto the
    plan it was launched from, and under onepipeline 0.18.4 against onetaskgraph 0.2.18
    no settlement is projected at all: the engine refuses the store's payload for its
    `location` field, leaves the destination exactly as it was, and says so on the
    driver's own stderr. That is an external released binary and not this repository's
    to patch, so these journeys are exempt rather than failing the deterministic tier —
    and exempt *only* while the engine says it cannot read the store, so the day an
    engine carrying the fix is adopted here they measure the projection again with
    nobody having to remember to re-enable them.

    Read off the refusal rather than off `config/onepipeline.version` deliberately: a
    pin comparison would have to be widened by hand at the fixing release and would go
    on exempting these journeys if that guess were wrong, where the engine's own
    sentence is the thing that actually stops being printed.
    """
    if _engine_cannot_read_this_store(*launches):
        pytest.xfail(
            "the installed onepipeline refused this store's `project show` payload "
            "for its `location` field, so no settlement was projected back — "
            "https://github.com/nickderobertis/onepipeline/issues/179"
        )


#: One driver stream, verbatim from an attached `just orchestrate` on this checkout,
#: carrying the refusal the two journeys below are exempt for. Quoted from the producer
#: rather than paraphrased, so a message that moves is a failing check here.
_REFUSING_DRIVER_STREAM = """\
2026-09-01T13:34:00.807Z  graph:-                      run-started
-- launch  0/1 done  ACTIVE  waiting
onetaskgraph write-back failed for 'authoring:launch': unknown field `location`, \
expected one of `title`, `content`, `labels`, `metadata`, `id`, `status`, `url`, \
`created_at`, `updated_at`, `repositories` at line 15 column 18; retrying
2026-09-01T13:34:01.116Z  graph:probe                  node-settled done
-- launch  1/1 done  SETTLED  complete
"""

#: The same stream from a driver that projected the settlement — every line of the one
#: above that is not the refusal. A condition that fired on this would exempt the two
#: journeys for good rather than until the engine is fixed.
_PROJECTING_DRIVER_STREAM = "\n".join(
    line
    for line in _REFUSING_DRIVER_STREAM.splitlines()
    if "onetaskgraph write-back failed" not in line
)


def _driver(stream: str) -> subprocess.CompletedProcess[str]:
    """One finished launch, as the journeys below capture it."""
    return subprocess.CompletedProcess(args=["just", "orchestrate"], returncode=0, stderr=stream)


def test_the_write_back_exemption_lasts_only_while_the_engine_refuses_this_store() -> None:
    """The two journeys below come back the moment a reading engine is installed.

    Their exemption is the one thing between a defect upstream and a suite that has
    quietly stopped measuring the settlement projection, so what it is conditioned on
    is asserted rather than assumed: it holds for a driver that said it could not read
    the store, and it does not hold for one that said nothing of the kind.
    """
    assert _engine_cannot_read_this_store(_driver(_REFUSING_DRIVER_STREAM))
    assert not _engine_cannot_read_this_store(_driver(_PROJECTING_DRIVER_STREAM))
    assert not _engine_cannot_read_this_store(_driver(_PROJECTING_DRIVER_STREAM), _driver(""))
    assert _engine_cannot_read_this_store(
        _driver(_PROJECTING_DRIVER_STREAM), _driver(_REFUSING_DRIVER_STREAM)
    )


#: The accepted field list out of the engine's own refusal. serde names every field it
#: would have taken after `expected one of`, and stops that list at the position report
#: — so the whole set is readable from one refusal, where the unknown field it names is
#: only ever the first one it met.
_ACCEPTED_BY_THE_WRITE_BACK = re.compile(r"expected one of (?P<fields>`[^\n]*?`) at line")


def _fields_the_write_back_accepts(stderr: str) -> set[str] | None:
    """Every field name the installed engine says it would have accepted, or `None`.

    `None` is a driver that refused nothing, which is the answer an engine reading this
    store gives and is why this returns rather than raising: there is no list to read
    because there was no refusal, and that is the outcome this repository is waiting
    for rather than a parse failure.
    """
    named = _ACCEPTED_BY_THE_WRITE_BACK.search(stderr)
    if named is None:
        return None
    return set(re.findall(r"`([^`]+)`", named.group("fields")))


def _fields_the_store_answers_with(body: str, project_id: _ProjectId) -> set[str]:
    """Every key the store puts on one project item, read off its own `--json` answer."""
    payload = json.loads(body)
    for entry in payload["items"]:
        item = entry["item"]
        if item.get("id") == project_id:
            return set(item)
    raise ValueError(f"the store answered with no project {project_id!r}")


def test_the_store_answers_with_exactly_one_field_the_write_back_does_not_accept(
    tmp_path: Path, oneharness_bin: str
) -> None:
    """How far apart the two shapes are, read from both ends rather than inferred.

    The engine deserializes the store's project item under `deny_unknown_fields`, so it
    refuses at the **first** field it does not recognise and names only that one. A
    reader who took the refusal at face value would learn that `location` is unaccepted
    and nothing at all about what stands behind it — and would go on believing the two
    shapes are one field apart while a bump that ended `location` uncovered the next.
    So neither end is inferred from the other: the field set is read off the store's own
    `--json` answer, the accepted set off the `expected one of` list the engine's own
    refusal carries, and the two are compared whole.

    An engine that reads this store refuses nothing and prints no list, which is the
    stronger answer and the one this asserts instead — see
    `_exempt_while_the_engine_cannot_read_this_store` for what ends the refusal.
    """
    _write_local_project(tmp_path)
    environment = _launch_environment(tmp_path / "execution", oneharness_bin)
    environment.update(_prepare_plan_sources(tmp_path))
    environment[PROMPT_LOG_ENV] = str(tmp_path / "turns.jsonl")

    shown = subprocess.run(
        ["just", "plans", "project", "show", LOCAL_QUALIFIED, "--json"],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert shown.returncode == 0, shown.stdout + shown.stderr
    answered = _fields_the_store_answers_with(shown.stdout, LOCAL_PROJECT)

    launched = subprocess.run(
        ["just", "orchestrate", LOCAL_QUALIFIED, "--dag-graph", "off"],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert launched.returncode == 0, launched.stdout + launched.stderr

    accepted = _fields_the_write_back_accepts(launched.stderr)
    if accepted is None:
        assert not _engine_cannot_read_this_store(launched), (
            "the driver said it could not read this store but named no accepted field "
            f"list, so neither shape can be read from it: {launched.stderr}"
        )
        return

    assert answered - accepted == {"location"}, (
        "the store answers with a field the write-back does not accept beyond "
        f"`location`: {sorted(answered - accepted)} — every one of those refuses a "
        "projection, and a bump that ends `location` alone would uncover the next"
    )
    assert accepted - answered == set(), (
        "the write-back accepts a field this store never answers with: "
        f"{sorted(accepted - answered)}; the two shapes have parted in the other "
        "direction and the refusal above is no longer the whole story"
    )


def test_run_settlements_and_live_edits_reach_the_plan_store(
    tmp_path: Path, oneharness_bin: str
) -> None:
    """The real launch writes both execution outcome and a graph addition to its source.

    Exempt while the installed engine cannot read this store at all; see
    `_exempt_while_the_engine_cannot_read_this_store` for what that means and when it
    stops applying.
    """
    _write_local_project(tmp_path)
    environment = _launch_environment(tmp_path / "execution", oneharness_bin)
    environment.update(_prepare_plan_sources(tmp_path))
    environment[PROMPT_LOG_ENV] = str(tmp_path / "turns.jsonl")

    launched = subprocess.run(
        ["just", "orchestrate", LOCAL_QUALIFIED, "--dag-graph", "off"],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert launched.returncode == 0, launched.stdout + launched.stderr

    live_edit: _LiveEditEnvelope = {
        "version": 2,
        "commands": [
            {
                "op": "add",
                "node": {
                    "id": _NodeId("record-follow-up"),
                    "task": (
                        "Record this follow-up without dispatching.\n\n"
                        "## Acceptance criteria\n- Reported."
                    ),
                    "expects_no_diff": True,
                },
            }
        ],
    }
    edited = subprocess.run(
        ["just", "channel-reply", "launch"],
        cwd=REPO_ROOT,
        env=environment,
        input=json.dumps(live_edit),
        text=True,
        capture_output=True,
        check=False,
    )
    assert edited.returncode == 0, edited.stdout + edited.stderr

    adopted = subprocess.run(
        ["just", "orchestrate", "--adopt", "launch"],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert adopted.returncode == 0, adopted.stdout + adopted.stderr
    _exempt_while_the_engine_cannot_read_this_store(launched, adopted)

    stored = subprocess.run(
        ["just", "plans", "task", "list", "--project", LOCAL_QUALIFIED, "--json"],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert stored.returncode == 0, stored.stdout + stored.stderr
    by_pipeline_id = {task.pipeline_id: task for task in _stored_tasks(stored.stdout)}
    assert set(by_pipeline_id) == {"probe", "record-follow-up"}
    assert by_pipeline_id["probe"].settlement == _Settlement(status="done", outcome=None)
    added_settlement = by_pipeline_id["record-follow-up"].settlement
    assert added_settlement.status == "done"
    assert added_settlement.outcome == "no-changes"


#: The plan the launch journey below runs from the `plans` board. Two nodes, because the
#: claim is about work a run has **not** started: with one, the only unstarted item would
#: be the one about to run, and nothing would tell a claim apart from a dispatch. The
#: second node delivers the ticket, so the ticket is claimed while the node delivering it
#: is still waiting on the first.
DELIVERING_PROJECT = _ProjectId("claiming")
DELIVERING_QUALIFIED = f"{AUTHORING_SOURCE}:{DELIVERING_PROJECT}"
FIRST_TASK_TITLE = "test: the node that runs first"
DELIVERING_TASK_TITLE = "test: the node that delivers the ticket"
#: The two nodes' own ids, which are what a live edit names one by and what the store calls
#: each task's record, and the name the journeys read the delivered ticket back under.
FIRST_NODE = _NodeId("first")
DELIVERING_NODE = _NodeId("delivering")
TICKET = "the ticket"
#: How often a journey below looks for the gate's marker, a run's record or a released claim.
GATE_POLL_SECONDS = 0.05


@contextmanager
def _process_environment(environment: Mapping[str, str]) -> Iterator[None]:
    """Run the block with this process's environment set to ``environment``, then restore it.

    The fixture writer runs the store in this process's environment, and a task delivering a
    board's ticket is kept in step with that ticket on create, so the write has to see the
    served boards the launch does.
    """
    before = dict(os.environ)
    os.environ.clear()
    os.environ.update(environment)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(before)


#: The accepted ticket the delivering plan's node delivers, as the drafts source holds it
#: before it is copied onto `followups`.
ACCEPTED_TICKET = "drafts:accepted-ticket"


def _accepted_ticket(drafts: Path) -> None:
    """One accepted (`todo`) task about the sibling repository, in the drafts source.

    A plain store task: what is under test is the store's `delivers` relation and the
    engine's claim of it, which read nothing of a follow-up ticket's own record.
    """
    tasks = drafts / "tasks"
    tasks.mkdir(parents=True, exist_ok=True)
    (tasks / "accepted-ticket.md").write_text(
        "---\n"
        f'title: "{SIBLING_REPOSITORY.name}: a ticket a plan delivers"\n'
        "status: todo\n"
        f"repositories: [{_hosted(SIBLING_REPOSITORY)}]\n"
        "---\n"
        "## Summary\n\nA ticket a person accepted.\n",
        encoding="utf-8",
    )


def _write_delivering_plan(root: Path, delivers: str, environment: Mapping[str, str]) -> None:
    """Write, review and approve the two-node plan, its second node delivering ``delivers``.

    Approved through the real recipe for the reason `_write_local_project` gives: a launch
    is refused without an approved design document, and nothing here is about that gate.
    Written in ``environment``, the launch's, because the ticket it delivers is on a board
    only that environment serves.
    """
    with _process_environment(environment):
        _write_delivering_plan_records(root, delivers)
    attested_reviewed(DELIVERING_QUALIFIED, {**environment, AUTHORING_ROOT_ENV: str(root)})


def _write_delivering_plan_records(root: Path, delivers: str) -> None:
    write_plan_project(
        root,
        {
            "schema_version": 3,
            "name": DELIVERING_PROJECT,
            "tasks": [
                {
                    "id": FIRST_NODE,
                    "persona": "engineer",
                    "title": FIRST_TASK_TITLE,
                    "unit": "Probe",
                    "task": "## What\nReply with done.\n\n## Why\nHold the second node back.\n\n"
                    "## Acceptance criteria\n- The task settles.\n",
                },
                {
                    "id": DELIVERING_NODE,
                    "persona": "engineer",
                    "title": DELIVERING_TASK_TITLE,
                    "unit": "Probe",
                    "deps": [FIRST_NODE],
                    "delivers": [delivers],
                    "task": "## What\nReply with done.\n\n## Why\nDeliver the ticket.\n\n"
                    "## Acceptance criteria\n- The task settles.\n",
                },
            ],
        },
        source=AUTHORING_SOURCE,
    )
    designed(
        AUTHORING_SOURCE,
        DELIVERING_PROJECT,
        [
            {
                "task": FIRST_TASK_TITLE,
                "delivers": "the first probe",
                "depends_on": "none",
                "location": str(root),
            },
            {
                "task": DELIVERING_TASK_TITLE,
                "delivers": "the ticket",
                "depends_on": "first",
                "location": str(root),
            },
        ],
        {**os.environ, AUTHORING_ROOT_ENV: str(root)},
        **graph_image(root.parent / "delivering-graph"),
    )
    approve_design(DELIVERING_QUALIFIED, {**os.environ, AUTHORING_ROOT_ENV: str(root)})


def _read_item(environment: dict[str, str], qualified: str) -> Mapping[str, object]:
    """One item as the store answers it — the way a reader of the board asks.

    The journeys below assert through this rather than off the requests the fixture
    captured wherever the board can be asked at all: what matters to a manager is what the
    store reports, and a write the board applied differently would pass an assertion on the
    request that sent it. The exceptions are the two properties a read cannot hold — the
    *order* two writes arrived in, and that a row was at a status it has since moved on
    from — and each says so where it is asserted.
    """
    shown = _plans_json(environment, "task", "show", qualified)
    assert shown.returncode == 0, shown.stdout + shown.stderr
    (read,) = json.loads(shown.stdout)["items"]
    item = read["item"]
    assert isinstance(item, dict), read
    return item


def _category(item: Mapping[str, object]) -> object:
    """The status category the store places one item at."""
    status = item.get("status")
    assert isinstance(status, dict), item
    return status.get("category")


def _copied_onto(environment: dict[str, str], *args: str) -> list[Mapping[str, object]]:
    """Run one `just plans` copy and answer with the entries it reports."""
    copied = _plans_json(environment, *args)
    assert copied.returncode == 0, copied.stdout + copied.stderr
    entries = json.loads(copied.stdout)["items"]
    assert isinstance(entries, list) and entries, copied.stdout
    return entries


def _at_the_turn_gate(launch: subprocess.Popen[str], gate: Path) -> None:
    """Wait until the launch's first worker turn is held at the paid-model boundary.

    At that moment the engine has dispatched work and no worker has taken a turn: the
    stand-in writes its marker before it records or answers anything. It is therefore the
    moment a claim made before the first dispatch has to be readable from the board, and a
    journey reads the store there rather than inferring the order from traffic. A launch
    that ends first is named with its own output rather than left to the deadline.
    """
    reached = gate / TURN_GATE_REACHED
    deadline = time.monotonic() + e2e_timeout(180)
    while not reached.exists():
        if launch.poll() is not None:
            stdout, stderr = launch.communicate()
            raise AssertionError(f"the launch ended before any worker turn: {stdout}{stderr}")
        if time.monotonic() > deadline:
            raise AssertionError(f"no worker turn reached the gate at {gate}")
        time.sleep(GATE_POLL_SECONDS)


def _release_the_turn_gate(gate: Path) -> None:
    """Let the held turn, and every later one, through."""
    (gate / TURN_GATE_RELEASED).touch()


def _statuses(claiming: _Claiming) -> dict[str, object]:
    """Each plan item's and the delivered ticket's status category, as the store reports it."""
    return {
        name: _category(_read_item(claiming.environment, held))
        for name, held in ({**claiming.task_items, TICKET: claiming.ticket_item}).items()
    }


CLAIMED_STATUSES: dict[str, object] = {
    FIRST_NODE: "in-progress",
    DELIVERING_NODE: "queued",
    TICKET: "queued",
}


def _claimed_or_still_projecting(
    claiming: _Claiming, at_the_gate: dict[str, object]
) -> dict[str, object]:
    """The claim once the dispatched node's projection lands, or as it stands at the deadline.

    The whole-plan claim is projected before the first dispatch, so the read at the gate
    already holds it. The dispatched node's own `In Progress` is not: the engine records
    `node-dispatched` and starts that projection in the same millisecond, beside the
    dispatch rather than ahead of it, so under the load of a publication gate the worker
    reaches the turn gate before the store has been told. Waited for while the first turn
    is still held, so no worker has taken a turn by the time the claim is read.
    """
    deadline = time.monotonic() + e2e_timeout(120)
    claimed = at_the_gate
    while claimed != CLAIMED_STATUSES and time.monotonic() < deadline:
        time.sleep(GATE_POLL_SECONDS)
        claimed = _statuses(claiming)
    return claimed


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] Same subject and same
# inputs as every journey beside it — the installed plan-store CLI and the real recipes
# driven against the loopback board — so `nx affected` already selects this module together,
# and a project of one function would buy no selection. It runs in `launch-monitor-observer:test`.
# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] Same site, same reason:
# the edge it pays is the one every other launching journey in this file already pays.
# llmlint: ignore-block[e2e_not_mocked] Two boundaries are doubled in the two journeys
# below and in the machinery they share, and no more: GitHub's Projects API, for the reason
# the block around `_Board` gives — driving it for real writes to the two live boards this
# repository plans and files its follow-ups on — and the paid provider process. The
# recipes, the installed store, the engine, its write-back and the committed configuration
# are all real. One block rather than a directive per journey, because both double exactly
# these two boundaries for exactly this reason.
def test_a_launch_claims_its_plan_items_and_the_ticket_a_node_delivers(
    tmp_path: Path, oneharness_bin: str
) -> None:
    """A launched run claims its whole plan, and the accepted ticket one node delivers.

    This is what stops a second manager taking work already in flight. Before the releases
    this journey is written against, an accepted ticket sat at `Todo` from the moment a plan
    naming it was launched until the node delivering it actually started — which on a plan
    of any depth is hours — and every manager reading the board in that window saw work
    nobody had taken.

    Both boards are real sources here: the plan is read from and projected back to the
    loopback `plans` board, and the ticket lives on the loopback `followups` board, moved by
    the store's own `delivers` relation rather than by anything this host writes.

    Every status is read the way a manager reads it, through `just plans task show`. The
    first worker's turn is held at the paid-model boundary — the one process doubled here —
    so the board is read at the moment the engine has dispatched work and no worker has
    taken a turn, which is when the claim has to be there already. Holding the turn is what
    makes that moment long enough for a store read, rather than a race a read would lose.

    At that moment nothing the plan names reads `Todo` any more, because the whole-plan
    claim is projected before the first dispatch: the node not yet started and the ticket it
    delivers read `Queued`. The dispatched node reads `In Progress` once its own projection
    lands, which the engine starts beside the dispatch rather than ahead of it, so that
    reading is waited for while the turn is still held. No board write is held or altered
    to reach either reading; only the model's turn is.
    """
    with _serving_configured_boards() as remote:
        claiming = _prepare_claiming_launch(tmp_path, oneharness_bin, remote)
        launch = _launching(claiming)
        try:
            _at_the_turn_gate(launch, claiming.gate)
            at_the_gate = _statuses(claiming)
            claimed = _claimed_or_still_projecting(claiming, at_the_gate)
        finally:
            _release_the_turn_gate(claiming.gate)
            stdout, stderr = launch.communicate(timeout=e2e_timeout(600))
        settled = _statuses(claiming)

    assert "todo" not in at_the_gate.values(), (
        f"before any worker takes a turn, nothing the plan names may read `todo` on the board, "
        f"and the store reports {at_the_gate}\n{stdout}{stderr}"
    )
    assert claimed == CLAIMED_STATUSES, (
        f"before any worker takes a turn, the node not yet started and the ticket it delivers "
        f"have to read `queued` and the dispatched node `in-progress`, and the store reports "
        f"{claimed}\n{stdout}{stderr}"
    )
    assert launch.returncode == 0, stdout + stderr
    assert json.loads(stdout.strip().splitlines()[-1])["settlement"] == "complete", stdout

    assert settled == {FIRST_NODE: "done", DELIVERING_NODE: "done", TICKET: "done"}, (
        f"every plan item and the ticket it delivers has to read `done` once the run "
        f"settles, and the store reports {settled}\n{stdout}{stderr}"
    )


@dataclass(frozen=True)
class _Claiming:
    """One prepared launch of the delivering plan: what to run, and the rows to watch."""

    environment: dict[str, str]
    project: str
    gate: Path
    #: Each task's qualified id on the `plans` board, by node id, and the ticket's on
    #: `followups` — what a reader names them, which is how the journeys ask the store what
    #: became of them rather than reading it off the writes the fixture captured.
    task_items: dict[str, str]
    ticket_item: str


def _prepare_claiming_launch(
    tmp_path: Path, oneharness_bin: str, remote: dict[str, str]
) -> _Claiming:
    """Put the ticket, the plan and its design document on the two served boards.

    In this order because the plan's node has to name the ticket it delivers, and the
    ticket's native id is the board's own answer at the moment it is filed — so the ticket
    is copied first and the plan is written against what came back.
    """
    drafts = tmp_path / "execution" / "follow-ups"
    environment = _launch_environment(tmp_path / "execution", oneharness_bin)
    environment.update(_prepare_plan_sources(tmp_path))
    environment.update(remote)
    gate = tmp_path / "turn-gate"
    gate.mkdir()
    environment[TURN_GATE_ENV] = str(gate)
    _accepted_ticket(drafts)

    (filed,) = _copied_onto(environment, "task", "copy", ACCEPTED_TICKET, "--to", FOLLOWUPS_SOURCE)
    _write_delivering_plan(tmp_path, str(filed["destination"]), environment)
    copied = _copied_onto(environment, "project", "copy", DELIVERING_QUALIFIED, "--to", "plans")
    _copied_onto(
        environment,
        "document",
        "copy",
        f"{AUTHORING_SOURCE}:{DELIVERING_PROJECT}-design",
        "--to",
        "plans",
    )
    project = next(
        str(entry["destination"]) for entry in copied if entry["source"] == DELIVERING_QUALIFIED
    )
    nodes = _node_ids(environment, DELIVERING_QUALIFIED)
    # The document opens with the plan's graph, whose reference the board rewrites to where it
    # serves the image, so the approval is recorded on the board copy a person reads.
    _approved_on_the_board(environment, project)
    return _Claiming(
        environment=environment,
        project=project,
        task_items={
            nodes[str(entry["source"])]: str(entry["destination"])
            for entry in copied
            if entry["source"] != DELIVERING_QUALIFIED
        },
        ticket_item=str(filed["destination"]),
        gate=gate,
    )


def _approved_on_the_board(environment: dict[str, str], project: str) -> None:
    """Record the approval of ``project``'s board copy through the registered adapter."""
    approve_design(project, environment)


def _launching(claiming: _Claiming) -> subprocess.Popen[str]:
    """`just orchestrate` on the prepared project, left running so a journey can watch it."""
    return subprocess.Popen(  # noqa: S603 - this repository's own recipe
        ["just", "orchestrate", claiming.project, "--dag-graph", "off"],
        cwd=REPO_ROOT,
        env=claiming.environment,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _run_id(runs: Path) -> str:
    """The one run this launch minted under its own ledger, waited for rather than guessed."""
    deadline = time.monotonic() + e2e_timeout(180)
    while time.monotonic() < deadline:
        minted = (
            [held.name for held in runs.iterdir() if held.name != ITEM_STORE]
            if runs.is_dir()
            else []
        )
        assert len(minted) <= 1, f"this launch's own ledger holds several runs: {minted}"
        if minted:
            return minted[0]
        time.sleep(GATE_POLL_SECONDS)
    raise AssertionError(f"no run was minted under {runs}")


def _given_back_or_still_claimed(claiming: _Claiming) -> Mapping[str, object]:
    """The ticket as the store reads it once its claim is released, or as it stands at the deadline.

    Waited for while the first node's turn is still held, so the node that delivers the
    ticket cannot start between a cancel being accepted and the engine applying it.
    """
    deadline = time.monotonic() + e2e_timeout(120)
    while True:
        ticket = _read_item(claiming.environment, claiming.ticket_item)
        if _category(ticket) == "todo" or time.monotonic() > deadline:
            return ticket
        time.sleep(GATE_POLL_SECONDS)


def test_a_cancelled_node_gives_back_the_ticket_it_had_claimed(
    tmp_path: Path, oneharness_bin: str
) -> None:
    """A claim a run gives up is given back, so the ticket is pickable again.

    This is the half that makes the claim safe to trust. A claim that only ever went one
    way would be worse than none: a ticket left at `Queued` by work that never happened is
    one no manager's board shows as free and no agent sent to pick up accepted tickets
    selects, so it would sit there until somebody noticed it by hand.

    Driven the way a manager gives up on a node — a `cancel` over the run's own channel,
    while the node that delivers the ticket is still waiting on the one ahead of it — so
    the run ends of its own accord and its closeout is what is under test. The run records
    that node as **parked**, which is what a cancel leaves behind, and the release follows
    from the word the write-back then projects rather than from the verb the manager used.
    `just stop` would not do: it ends a run and its whole dispatch tree, so a stopped
    driver never reaches the closeout at all.

    The claim is read from the store too, before the cancel, because a run that never
    claimed the ticket would also leave it at `Todo`. The first node's turn is held at the
    paid-model boundary throughout, which is what keeps the delivering node from starting
    while the claim is read and while the cancel takes effect.
    """
    with _serving_configured_boards() as remote:
        claiming = _prepare_claiming_launch(tmp_path, oneharness_bin, remote)
        launch = _launching(claiming)
        try:
            run = _run_id(Path(claiming.environment["ONEPIPELINE_RUNS_DIR"]))
            _at_the_turn_gate(launch, claiming.gate)
            claimed = _read_item(claiming.environment, claiming.ticket_item)
            cancelled = subprocess.run(  # noqa: S603 - this repository's own recipe
                ["just", "channel-reply", run],
                cwd=REPO_ROOT,
                env=claiming.environment,
                input=json.dumps(
                    {
                        "version": 2,
                        "commands": [
                            {
                                "op": "cancel",
                                "id": DELIVERING_NODE,
                                "reason": "the ticket is being worked elsewhere",
                            }
                        ],
                    }
                ),
                text=True,
                capture_output=True,
                timeout=e2e_timeout(120),
                check=False,
            )
            given_back = _given_back_or_still_claimed(claiming)
        finally:
            _release_the_turn_gate(claiming.gate)
            stdout, stderr = launch.communicate(timeout=e2e_timeout(600))
        released = _read_item(claiming.environment, claiming.ticket_item)

    assert _category(claimed) == "queued", (
        f"the launch has to have claimed the ticket for its release to be what is under "
        f"test, and before the cancel the store reports {claimed}\n{stdout}{stderr}"
    )
    assert cancelled.returncode == 0, cancelled.stdout + cancelled.stderr
    assert _category(given_back) == "todo", (
        f"cancelling the node delivering a ticket has to give the ticket back while the run "
        f"is live, and the store reports {given_back}\n{stdout}{stderr}"
    )
    assert _category(released) == "todo", (
        f"a run that gave up the node delivering a ticket has to give the ticket back, and "
        f"the store reports {released}\n{stdout}{stderr}"
    )


# llmlint: ignore-end[e2e_not_mocked]
# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]
# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]


#: What a person writes on a board and nothing in a run has any business touching.
#: Deliberately several lines with its own shape, so a comparison that survives it
#: is comparing content rather than emptiness.
AUTHORED_PROJECT_BODY = """Why this board exists, in the operator's own words.

Read the constraint before launching anything: the second dispatch may not start
until the first has landed, and nothing here is safe to re-run twice.
"""


def _author_project_body(root: Path, project: _ProjectId, body: str) -> None:
    """Replace one stored project's description with prose a person wrote.

    Written onto the record rather than through a recipe because this repository has
    no verb that edits a project body — the board is where an operator writes one —
    and what the journey needs is only that the store holds it before the run.
    """
    record = root / "projects" / f"{project}.md"
    frontmatter, _, _ = record.read_text(encoding="utf-8").rpartition("---\n")
    record.write_text(f"{frontmatter}---\n\n{body}", encoding="utf-8")


def test_settlement_write_back_preserves_the_authored_project_description(
    tmp_path: Path, oneharness_bin: str
) -> None:
    """A settled run leaves the project body its operator wrote exactly as written.

    The projection a settlement writes back does not own the project description, and
    the release below the adopted one nonetheless replaced it with an empty string:
    the write-back built its shadow project with the body hardcoded empty, and the
    copy that followed is a total replace by contract, so every destination faithfully
    propagated the deletion. Task bodies survived, which is what let it ship.

    Asserted as a *comparison* of the content before and against after, never as the
    content being present: an assertion that the description is non-empty, or that the
    project is still readable, cannot fail on a deletion — and that assertion shape is
    exactly how this reached a release. The settlement is asserted beside it, because
    a run whose projection never reached the store would preserve the description by
    doing nothing at all.

    Exempt while the installed engine cannot read this store at all; see
    `_exempt_while_the_engine_cannot_read_this_store` for what that means and when it
    stops applying.
    """
    _write_local_project(tmp_path)
    _author_project_body(tmp_path, LOCAL_PROJECT, AUTHORED_PROJECT_BODY)
    # The authored description is new content, so its review is re-earned as a manager's
    # `just review-plan` would, before the launch check reads it.
    attested_reviewed(LOCAL_QUALIFIED, {**os.environ, AUTHORING_ROOT_ENV: str(tmp_path)})
    environment = _launch_environment(tmp_path / "execution", oneharness_bin)
    environment.update(_prepare_plan_sources(tmp_path))
    environment[PROMPT_LOG_ENV] = str(tmp_path / "turns.jsonl")

    def _show_project() -> str | None:
        shown = subprocess.run(
            ["just", "plans", "project", "show", LOCAL_QUALIFIED, "--json"],
            cwd=REPO_ROOT,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )
        assert shown.returncode == 0, shown.stdout + shown.stderr
        return _stored_project_content(shown.stdout, LOCAL_PROJECT)

    before = _show_project()
    assert before == AUTHORED_PROJECT_BODY.strip(), (
        "the journey has to start from a description the store really holds, and this "
        f"one reads {before!r}"
    )

    launched = subprocess.run(
        ["just", "orchestrate", LOCAL_QUALIFIED, "--dag-graph", "off"],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert launched.returncode == 0, launched.stdout + launched.stderr
    _exempt_while_the_engine_cannot_read_this_store(launched)

    stored = subprocess.run(
        ["just", "plans", "task", "list", "--project", LOCAL_QUALIFIED, "--json"],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert stored.returncode == 0, stored.stdout + stored.stderr
    settled = {task.pipeline_id: task.settlement for task in _stored_tasks(stored.stdout)}
    assert settled == {"probe": _Settlement(status="done", outcome=None)}, (
        "the write-back has to have reached this project for its preservation to be "
        f"the thing under test, and the store reports {settled}"
    )

    after = _show_project()
    assert after == before, (
        f"the settlement rewrote the project description its operator authored to "
        f"{after!r}; the write-back owns the node projection and nothing else on that "
        "record"
    )


#: The plan the regenerate journeys author: two tasks rendered from this host's `plan-task`
#: template, the second depending on the first, so what a regenerate keeps includes an
#: edge. Each carries criteria that answer every demand `just check-plan` reads, because
#: the journeys check the plan whole rather than the one refusal each is about.
RENDERED_PROJECT = _ProjectId("rendered")
RENDERED_QUALIFIED = f"{AUTHORING_SOURCE}:{RENDERED_PROJECT}"


class _RenderedNode(NamedTuple):
    """One of the regenerate journeys' tasks: its node id and the title it is filed under."""

    node: str
    title: str


RENDERED_FIRST = _RenderedNode("page-the-listing", "feat: page the node listing")
RENDERED_SECOND = _RenderedNode("follow-the-cursor", "feat: follow the cursor from the view")
RENDERED_ANSWERS: dict[str, dict[str, object]] = {
    RENDERED_FIRST.node: {
        "user_words": plan_words.USER_WORDS,
        "what": "Add the paginated listing and the test that drives it.",
        "why": "An operator cannot see past the first screen of nodes.",
        "goals": ["An operator can page through every node of a run."],
        "acceptance_criteria": [
            "The route accepts a valid request and rejects an invalid one.",
            "A request-level test drives the route end to end and covers both paths.",
            "Every claim the dispatch makes about the finished work is true of the tree as "
            "it finally stands.",
        ],
    },
    RENDERED_SECOND.node: {
        "user_words": plan_words.USER_WORDS,
        "what": "Follow the stated cursor from the browser view.",
        "why": "The listing's cursor is worth nothing until something reads it.",
        "goals": ["The view reaches every page of the listing."],
        "acceptance_criteria": [
            "The view pages on the stated cursor and reports a rejected one.",
            "A browser-level test drives both of those paths end to end.",
            "Every claim the dispatch makes about the finished work is true of the tree as "
            "it finally stands.",
        ],
        "additional_info": "The page size is the view's to choose.",
    },
}
#: The answer the regenerate journey changes, on the second task, and what it becomes.
REGENERATED_ANSWER = ("why", "An operator loses every node past the first screen of the listing.")
#: The provenance key the plan store records beside a rendering, and the reference this
#: host's `plan-task` resolves to through the engine.
RENDERED_PROVENANCE = "onetaskgraph.template"
PLAN_TASK_REFERENCE = "onepipeline:plan-task"


def _rendering_environment(root: Path) -> dict[str, str]:
    """The environment a planner renders, reviews and checks a plan of ``root`` in.

    Without the suite's session-wide opt-out for hand-written fixture plans, because these
    plans are renderings and every check below is the `require_rendered` default. The
    locked installs lead the search path, as they do in a dispatch, so the bare `onepipeline`
    and `onetaskgraph` of the pipe a planner is told to run are the pinned ones; and the
    engine is pointed at this checkout's template root, which is what the launch wrapper
    names on every verb it runs.
    """
    environment = _plan_environment(root)
    environment.pop(REQUIRE_RENDERED_ENV, None)
    environment["PATH"] = f"{LOCKED_INSTALLS_PATH}{os.pathsep}{environment['PATH']}"
    environment["ONEPIPELINE_TEMPLATE_ROOT"] = str(REPO_ROOT / "templates")
    return environment


def _through_the_template(
    environment: Mapping[str, str], *arguments: str
) -> subprocess.CompletedProcess[str]:
    """`onepipeline template resolve plan-task --json` piped into one `onetaskgraph task` verb.

    The pipe a planner is told to run, whole: the engine states the template as a loader
    document and the store renders from it, each the pinned CLI the search path resolves.
    """
    return subprocess.run(
        [
            "bash",
            "-c",
            "set -euo pipefail; "
            'onepipeline template resolve plan-task --json | onetaskgraph task "$@"',
            "through-the-template",
            *arguments,
        ],
        cwd=REPO_ROOT,
        env=dict(environment),
        text=True,
        capture_output=True,
        check=False,
    )


def _write_rendered_project(
    tmp_path: Path, root: Path, environment: Mapping[str, str]
) -> dict[str, str]:
    """Author :data:`RENDERED_PROJECT` into ``root`` as a planner does, and approve its document.

    The project record is written as the planner writes it, and each task is created through
    :func:`_through_the_template` — never a body written by hand. Answers the node's qualified
    task ids, by node id. The design document is rendered and approved for the reason
    :func:`_write_local_project` gives.
    """
    (root / "projects").mkdir(parents=True, exist_ok=True)
    # llmlint: ignore[tests_mirror_real_usage] The plan store has no project-create verb, and `personas/planner.yaml` has a planner author a plan as one `projects/<project>.md` record under the source's root before creating its tasks through the store, so this writes it exactly as a planner does.  # noqa: E501
    (root / "projects" / f"{RENDERED_PROJECT}.md").write_text(
        f'---\ntitle: "{RENDERED_PROJECT}"\nstatus: "todo"\nmetadata:\n'
        '  "onepipeline.schema_version": 3\n'
        '  "onepipeline.goal": {"text": "Page the node listing and follow its cursor"}\n---\n\n'
        f"Execution plan {RENDERED_PROJECT}.\n",
        encoding="utf-8",
    )
    answers = tmp_path / "answers"
    answers.mkdir(exist_ok=True)
    created: dict[str, str] = {}
    for node, title in (RENDERED_FIRST, RENDERED_SECOND):
        answered = answers / f"{node}.json"
        answered.write_text(json.dumps(RENDERED_ANSWERS[node]), encoding="utf-8")
        depends = [f"--depends-on={created[RENDERED_FIRST.node]}"] if created else []
        made = _through_the_template(
            environment,
            "create",
            AUTHORING_SOURCE,
            "--template-loader",
            "-",
            "--no-interactive",
            "--project",
            RENDERED_PROJECT,
            "--title",
            title,
            "--answers",
            str(answered),
            f"--metadata=onepipeline.id={json.dumps(node)}",
            '--metadata=onepipeline.persona="engineer"',
            '--metadata=orchestrator.unit="Listing"',
            *depends,
        )
        assert made.returncode == 0, made.stdout + made.stderr
        created[node] = made.stdout.strip()
    # And its plan-level budget answers, which every plan states: its work needs no budget.
    budgeted(
        AUTHORING_SOURCE,
        RENDERED_PROJECT,
        no_budgets([]),
        {**os.environ, AUTHORING_ROOT_ENV: str(root)},
    )
    designed(
        AUTHORING_SOURCE,
        RENDERED_PROJECT,
        [
            {
                "task": title,
                "delivers": f"the {node} change",
                "depends_on": "none" if node == RENDERED_FIRST.node else RENDERED_FIRST.node,
                "location": f"{root}/tasks",
            }
            for node, title in (RENDERED_FIRST, RENDERED_SECOND)
        ],
        {**os.environ, AUTHORING_ROOT_ENV: str(root)},
        **graph_image(root.parent / "rendered-graph"),
    )
    approve_design(RENDERED_QUALIFIED, {**os.environ, AUTHORING_ROOT_ENV: str(root)})
    return created


def _recipe(environment: Mapping[str, str], *arguments: str) -> subprocess.CompletedProcess[str]:
    """One of this checkout's recipes, as an operator runs it."""
    return subprocess.run(
        ["just", *arguments],
        cwd=REPO_ROOT,
        env=dict(environment),
        text=True,
        capture_output=True,
        timeout=e2e_timeout(600),
        check=False,
    )


class _RenderedTask(NamedTuple):
    """One stored task, in the fields the regeneration journeys compare."""

    qualified_id: str
    node_id: object
    deps: tuple[object, ...]
    content: str | None
    metadata: Mapping[str, object]


def _rendered_task(qualified: str) -> _RenderedTask:
    """One of :data:`RENDERED_PROJECT`'s tasks, read through the installed store.

    Its dependencies are the node ids of the tasks its edges in the store's `project graph`
    come from, which is how the engine reads a plan's edges.
    """
    held = plan_store_client.project_tasks(RENDERED_QUALIFIED)
    nodes = {task.id: task.metadata.get("onepipeline.id") for task in held}
    edges = plan_store_client.project_edges(RENDERED_QUALIFIED)
    (task,) = [one for one in held if one.id == qualified]
    return _RenderedTask(
        qualified,
        nodes[qualified],
        tuple(nodes[edge.dependency] for edge in edges if edge.dependent == qualified),
        task.content,
        task.metadata,
    )


def _stored_answers(environment: Mapping[str, str], qualified: str) -> dict[str, object]:
    shown = subprocess.run(
        [str(ONETASKGRAPH_BIN), "task", "answers", qualified, "--json"],
        cwd=REPO_ROOT,
        env=dict(environment),
        text=True,
        capture_output=True,
        check=False,
    )
    assert shown.returncode == 0, shown.stderr
    answers: dict[str, object] = json.loads(shown.stdout)
    return answers


def _record_of(root: Path, qualified: str) -> Path:
    """The `local-md` file holding ``qualified``, which a hand edit changes."""
    native = qualified.partition(":")[2]
    (record,) = [one for one in (root / "tasks").rglob("*.md") if one.stem == native]
    return record


def _copied(reported: str) -> dict[str, str]:
    """Each copied record's destination id by its source id, off `just copy-plan`'s report.

    The store's own text report: one `<source>  <destination>  <action>` line per record.
    """
    rows = (line.split() for line in reported.splitlines())
    return {row[0]: row[1] for row in rows if len(row) >= 3 and ":" in row[0] and ":" in row[1]}


def _current_bar_review_states(environment: Mapping[str, str], project: str) -> dict[str, str]:
    """Each task's `plan-review` state under the current bar: what the launch check reads."""
    checked = subprocess.run(
        [
            str(ONETASKGRAPH_BIN),
            "project",
            "attestation",
            "check",
            project,
            "--kind",
            "plan-review",
            "--tasks",
            "--bar",
            review_bar(),
            "--json",
            "--no-interactive",
        ],
        cwd=REPO_ROOT,
        env=dict(environment),
        text=True,
        capture_output=True,
        timeout=e2e_timeout(120),
        check=False,
    )
    assert checked.returncode in (0, 3), checked.stdout + checked.stderr
    return {str(one["id"]): str(one["state"]) for one in json.loads(checked.stdout)["tasks"]}


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker, expensive_tests_stay_behind_their_own_edge] Same subject and same inputs as every journey beside them — the installed plan-store CLI and engine driven through this checkout's recipes, against the loopback board and the local project writer this module owns — so `nx affected` already selects the module together, and a project of three functions would be keyed on the same files. They run in `launch-monitor-observer:test`, keyed `launchMonitorObserverWorkspace`, the edge every launch and board journey in this file pays.  # noqa: E501
# llmlint: ignore-block[e2e_not_mocked] GitHub's Projects API is the one boundary doubled,
# for the reason the block around `_Board` gives — driving it writes to the live board this
# repository plans on — and the paid model is the other; the recipes, the pinned engine and
# plan store and the records they write are all real.
# llmlint: ignore-block[tests_mirror_real_usage] The issue body is what a reader of the
def _remedy(qualified: str) -> str:
    return (
        "onepipeline template resolve plan-task --json | onetaskgraph task render "
        f"{qualified} --template-loader -"
    )


# issue sees, and the store answers a task's content with its metadata slot parsed away, so
# the wire body — and whether a re-copy filed a second issue — can only be read where the
# fixture holds them; the item a copy reached is also asserted through the store's own copy
# report.
def test_a_regenerated_task_keeps_its_identity_and_its_board_item_and_launches_rendered(
    tmp_path: Path, oneharness_bin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The path a manager changes a planned task by, end to end, under `require_rendered`.

    A plan is authored in the `authoring` store the way a planner authors it, reviewed,
    checked and copied onto the loopback `plans` board. One answer is then changed with
    `task render`, which keeps the task's id, dependencies and metadata; the changed content
    is reviewed again, checked, and copied again — onto the same issue and the same board
    item, carrying the new body and no answer outside it — and the board copy is launched
    through `just orchestrate`, whose launch record says it ran under `require_rendered`.
    """
    root = tmp_path / "authoring"
    root.mkdir()
    # `reviewed` spawns `just review-plan` in this process's environment.
    monkeypatch.setenv(AUTHORING_ROOT_ENV, str(root))
    environment = _rendering_environment(root)
    tasks = _write_rendered_project(tmp_path, root, environment)
    reviewed(RENDERED_QUALIFIED)
    checked = _recipe(environment, "check-plan", RENDERED_QUALIFIED)
    assert checked.returncode == 0, checked.stdout + checked.stderr

    changed = tasks[RENDERED_SECOND.node]
    name, value = REGENERATED_ANSWER
    with _serving_board() as remote:
        on_the_board = {**environment, **remote}
        first = _recipe(on_the_board, "copy-plan", RENDERED_QUALIFIED, "plans")
        assert first.returncode == 0, first.stdout + first.stderr
        destinations = _copied(first.stdout)
        issued = {issue.title: issue for issue in BOARD.issues_created_and_kept()}
        filed = issued[RENDERED_SECOND.title]
        first_item, first_issue = filed.item_id, filed.content_id
        # Read after the copy, which records on the task the board item it made: a render
        # keeps that link with the rest of the metadata, and the re-copy below follows it.
        before = _rendered_task(changed)

        rendered = _through_the_template(
            environment,
            "render",
            changed,
            "--template-loader",
            "-",
            "--var",
            f"{name}={value}",
            "--no-interactive",
        )
        assert rendered.returncode == 0, rendered.stdout + rendered.stderr
        after = _rendered_task(changed)

        unreviewed = _current_bar_review_states(environment, RENDERED_QUALIFIED)
        # The plan now has a board copy, and the review reads the run's record (each task's
        # settlement and amendment) from that copy, so it reviews with the board in reach.
        with monkeypatch.context() as on_the_board_too:
            for key, held in remote.items():
                on_the_board_too.setenv(key, held)
            reviewed(RENDERED_QUALIFIED)
        rereviewed = _current_bar_review_states(environment, RENDERED_QUALIFIED)
        rechecked = _recipe(environment, "check-plan", RENDERED_QUALIFIED)
        second = _recipe(on_the_board, "copy-plan", RENDERED_QUALIFIED, "plans")
        assert second.returncode == 0, second.stdout + second.stderr
        reissued = {issue.title: issue for issue in BOARD.issues_created_and_kept()}
        # Its document opens with the plan's graph, which the board serves from where it
        # hosts the image, so the approval is recorded on the board copy a person reads.
        _approved_on_the_board(on_the_board, destinations[RENDERED_QUALIFIED])

        launching = _launch_environment(tmp_path / "execution", oneharness_bin)
        launching.update(_prepare_plan_sources(root))
        launching.update(remote)
        launching.pop(REQUIRE_RENDERED_ENV, None)
        launching[PROMPT_LOG_ENV] = str(tmp_path / "turns.jsonl")
        launched = _recipe(
            launching, "orchestrate", destinations[RENDERED_QUALIFIED], "--dag-graph", "off"
        )

    assert (
        (after.qualified_id, after.node_id, after.deps)
        == (
            before.qualified_id,
            before.node_id,
            before.deps,
        )
        == (changed, RENDERED_SECOND.node, (RENDERED_FIRST.node,))
    )
    kept = {key: held for key, held in before.metadata.items() if key != RENDERED_PROVENANCE}
    assert {key: held for key, held in after.metadata.items() if key != RENDERED_PROVENANCE} == kept
    provenance = after.metadata[RENDERED_PROVENANCE]
    assert isinstance(provenance, dict) and provenance["template"] == PLAN_TASK_REFERENCE, (
        provenance
    )
    assert after.content is not None and f"## Why\n\n{value}\n" in after.content, after.content
    assert str(RENDERED_ANSWERS[RENDERED_SECOND.node][name]) not in after.content
    assert _stored_answers(environment, changed)[name] == value

    # The regenerated task's review went void with its content, and `just review-plan`
    # re-earned it: the record the launch check reads.
    assert unreviewed[changed] == "void", unreviewed
    assert set(rereviewed.values()) == {"valid"}, rereviewed
    assert rechecked.returncode == 0, rechecked.stdout + rechecked.stderr

    assert _copied(second.stdout) == destinations, second.stdout
    assert len(reissued) == len(issued), (issued, reissued)
    refiled = reissued[RENDERED_SECOND.title]
    assert (refiled.item_id, refiled.content_id) == (first_item, first_issue)
    # GitHub copies now carry the store's explicit heading anchors. The authored
    # content and all of its answers still travel whole, with nothing duplicated in
    # the metadata following that content.
    assert refiled.body.startswith('<a id="what"></a>\n## What\n'), refiled.body[:400]
    authored = re.sub(r'^<a id="[a-z0-9-]+"></a>\n', "", refiled.body, flags=re.MULTILINE)
    assert authored.startswith(after.content), refiled.body[:400]
    carried = authored.removeprefix(after.content)
    answers = RENDERED_ANSWERS[RENDERED_SECOND.node]
    criteria = answers["acceptance_criteria"]
    assert isinstance(criteria, list)
    texts = [value, str(answers["what"]), str(answers["additional_info"]), *map(str, criteria)]
    assert not [text for text in texts if text in carried], (
        f"the issue carries answer text outside the body it renders:\n{carried}"
    )

    assert launched.returncode == 0, launched.stdout + launched.stderr
    (run,) = [
        held
        for held in Path(launching["ONEPIPELINE_RUNS_DIR"]).iterdir()
        if held.is_dir() and held.name != ITEM_STORE and not held.name.endswith(FOLLOW_UPS_SUFFIX)
    ]
    record = json.loads((run / "launch.json").read_text("utf-8"))
    assert record["require_rendered"] is True, record


def test_a_hand_written_plan_is_refused_by_check_plan_and_at_launch_unless_the_caller_names_false(
    tmp_path: Path, oneharness_bin: str
) -> None:
    """A plan whose tasks nothing rendered has no provenance, and the default refuses it.

    `just check-plan` and `just orchestrate` each refuse it through the engine, naming the
    regenerate that renders it from answers, and each refuses an exported answer that is
    neither `true` nor `false` rather than reading it as an opt-out; a caller who names
    `--require-rendered false` on the launch keeps that answer, and the run records it.
    """
    _write_local_project(tmp_path)
    environment = _plan_environment(tmp_path)
    environment.pop(REQUIRE_RENDERED_ENV, None)
    checked = _recipe(environment, "check-plan", LOCAL_QUALIFIED)

    launching = _launch_environment(tmp_path / "execution", oneharness_bin)
    launching.update(_prepare_plan_sources(tmp_path))
    launching.pop(REQUIRE_RENDERED_ENV, None)
    launching[PROMPT_LOG_ENV] = str(tmp_path / "turns.jsonl")
    refused = _recipe(launching, "orchestrate", LOCAL_QUALIFIED, "--dag-graph", "off")
    unreadable = [
        _recipe({**named, REQUIRE_RENDERED_ENV: "yes"}, *verb)
        for named, verb in (
            (environment, ("check-plan", LOCAL_QUALIFIED)),
            (launching, ("orchestrate", LOCAL_QUALIFIED, "--dag-graph", "off")),
        )
    ]
    runs = Path(launching["ONEPIPELINE_RUNS_DIR"])
    refused_runs = (
        [held.name for held in runs.iterdir() if held.name != ITEM_STORE] if runs.is_dir() else []
    )
    kept = _recipe(
        launching,
        "orchestrate",
        LOCAL_QUALIFIED,
        "--dag-graph",
        "off",
        "--require-rendered",
        "false",
    )

    probe = f"{LOCAL_QUALIFIED.partition(':')[0]}:"
    for said in (checked, refused):
        assert said.returncode != 0, said.stdout + said.stderr
        reported = said.stdout + said.stderr
        assert "not rendered: no provenance" in reported, reported
        assert (
            "onepipeline template resolve plan-task --json | onetaskgraph task render " + probe
            in reported
        )
    for said in unreadable:
        assert said.returncode == 2, said.stdout + said.stderr
        assert "ONEPIPELINE_REQUIRE_RENDERED is 'yes', which is neither true nor false" in (
            said.stderr
        )
    assert not refused_runs, f"a refused launch minted {refused_runs}"
    assert kept.returncode == 0, kept.stdout + kept.stderr
    (run,) = [
        held
        for held in runs.iterdir()
        if held.is_dir() and held.name != ITEM_STORE and not held.name.endswith(FOLLOW_UPS_SUFFIX)
    ]
    record = json.loads((run / "launch.json").read_text("utf-8"))
    assert record.get("require_rendered", False) is False, record


# llmlint: ignore-end[tests_mirror_real_usage]
# llmlint: ignore-end[e2e_not_mocked]
# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker, expensive_tests_stay_behind_their_own_edge]  # noqa: E501


# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] The task placing these journeys requires them beside `just check-plan`'s hand-written-plan journey in this module, reusing its rendering helpers; they drive the same recipe, engine and plan store under the same `launchMonitorObserverWorkspace` edge that journey already pays, so a project of their own would key the same files.  # noqa: E501
#: The rules the engine's rendered-only check refuses a node by, verbatim from the pinned
#: onepipeline's `src/templates.rs` (`RULE_NO_PROVENANCE`, `RULE_BODY_CHANGED`,
#: `RULE_FOREIGN`), so a refusal is asserted by the rule it names and nothing more.
RULE_NO_PROVENANCE = "not rendered: no provenance"
RULE_BODY_CHANGED = "body differs from its rendering"
RULE_FOREIGN = "not rendered by onepipeline"
#: The launch documents a spikes project and every other plan launch under, whose
#: `require_rendered` `scripts/onepipeline.sh` restates for a `plan check`.
WORKFLOWS_LAUNCH_CONFIG = REPO_ROOT / "config" / "onepipeline.workflows.yaml"
PLAN_LAUNCH_CONFIG = REPO_ROOT / "config" / "onepipeline.launch.yaml"


def _requires_rendered(document: Path) -> object:
    """The `require_rendered` a launch document states, which these journeys hold the
    wrapper's restatement to: an outcome asserted below is the one this value implies."""
    stated = yaml.safe_load(document.read_text(encoding="utf-8"))
    assert isinstance(stated, dict), document
    return stated.get("require_rendered")


#: This host's spikes template, which `scripts/onepipeline.sh` tells a spikes project by.
SPIKES_TEMPLATE = REPO_ROOT / "templates" / "planning" / "spikes.md.j2"
#: The node every refusal case's one task is planned under.
CHECKED_NODE = "the-checked-task"
#: The answers every `plan-task` rendering here is given.
CHECKED_ANSWERS = {
    "user_words": plan_words.USER_WORDS,
    "what": "Add the health route and the test that drives it.",
    "why": "Operators cannot tell whether the service is up.",
    "goals": plan_words.GOALS,
    "acceptance_criteria": ["A request-level test drives the route end to end."],
}


class _Unrendered(StrEnum):
    """How a refusal case's one task departs from being its `plan-task` rendering."""

    HAND_WRITTEN = "hand-written"
    HAND_EDITED = "hand-edited"
    FOREIGN = "foreign"


#: The rule the engine refuses each departure by.
UNRENDERED_RULES = {
    _Unrendered.HAND_WRITTEN: RULE_NO_PROVENANCE,
    _Unrendered.HAND_EDITED: RULE_BODY_CHANGED,
    _Unrendered.FOREIGN: RULE_FOREIGN,
}


def _created(made: subprocess.CompletedProcess[str]) -> str:
    """The qualified id a store create printed first, refused by name when it failed."""
    assert made.returncode == 0, made.stdout + made.stderr
    return made.stdout.split()[0]


def _store_verb(
    environment: Mapping[str, str], *arguments: str
) -> subprocess.CompletedProcess[str]:
    """One verb of the pinned plan store, as a planner runs it from this checkout."""
    return subprocess.run(
        [str(ONETASKGRAPH_BIN), *arguments, "--no-interactive"],
        cwd=REPO_ROOT,
        env=dict(environment),
        text=True,
        capture_output=True,
        timeout=e2e_timeout(120),
        check=False,
    )


def _spikes_project(environment: Mapping[str, str], native: str) -> str:
    """`authoring:<native>-spikes` created from this host's spikes template, as the draft
    creates it, its `spike-brief` member with it; answers its qualified id."""
    return _created(
        _store_verb(
            environment,
            "project",
            "create",
            AUTHORING_SOURCE,
            "--id",
            f"{native}-spikes",
            "--title",
            f"{native} spikes",
            "--template",
            str(SPIKES_TEMPLATE),
            "--var",
            f"plan={AUTHORING_SOURCE}:{native}",
            "--var",
            f"native={native}",
            "--metadata",
            "onepipeline.schema_version=3",
        )
    )


def _described_project(environment: Mapping[str, str], native: str) -> str:
    """`authoring:<native>` created from `plan-description`, as a planner creates a plan."""
    made = subprocess.run(
        [
            "bash",
            "-c",
            "set -euo pipefail; onepipeline template resolve plan-description --json | "
            'onetaskgraph project create "$@" --template-loader - --no-interactive',
            "described-project",
            AUTHORING_SOURCE,
            "--id",
            native,
            "--title",
            native,
            "--var",
            "overview=Add a health route.",
            *plan_words.description_arguments(),
            *plan_words.claim_arguments(),
            "--metadata",
            "onepipeline.schema_version=3",
            "--metadata",
            'onepipeline.goal={"text": "Give the service a health route"}',
        ],
        cwd=REPO_ROOT,
        env=dict(environment),
        text=True,
        capture_output=True,
        check=False,
    )
    return _created(made)


def _task_flags(project: str, title: str) -> list[str]:
    return [
        "create",
        AUTHORING_SOURCE,
        "--project",
        project,
        "--title",
        title,
        f"--metadata=onepipeline.id={json.dumps(CHECKED_NODE)}",
        '--metadata=onepipeline.persona="engineer"',
    ]


def _plan_task(tmp_path: Path, environment: Mapping[str, str], project: str) -> str:
    """One task of ``project`` rendered from `plan-task`, the way a planner creates one."""
    answers = tmp_path / f"{project.replace(':', '-')}.answers.json"
    answers.write_text(json.dumps(CHECKED_ANSWERS), encoding="utf-8")
    return _created(
        _through_the_template(
            environment,
            *_task_flags(project, "feat: add the health route"),
            "--template-loader",
            "-",
            "--answers",
            str(answers),
            "--no-interactive",
        )
    )


def _unrendered_task(
    tmp_path: Path, root: Path, environment: Mapping[str, str], project: str, how: _Unrendered
) -> None:
    """Add to ``project`` one task that is not its `plan-task` rendering, in the way ``how``."""
    title = "feat: add the health route"
    match how:
        case _Unrendered.HAND_WRITTEN:
            body = tmp_path / "hand-written.md"
            body.write_text(
                "## What\n\nAdd the health route.\n\n## Why\n\nOperators need it.\n\n"
                "## Acceptance criteria\n\n- A request-level test drives the route.\n",
                encoding="utf-8",
            )
            _created(
                _store_verb(
                    environment, "task", *_task_flags(project, title), "--body-file", str(body)
                )
            )
        case _Unrendered.HAND_EDITED:
            record = _record_of(root, _plan_task(tmp_path, environment, project))
            stated = str(CHECKED_ANSWERS["why"])
            text = record.read_text(encoding="utf-8")
            assert stated in text, text
            # llmlint: ignore[tests_mirror_real_usage] A hand edit of the stored body is the departure under test, and editing the record file is how a person makes one: no store verb changes a rendered body without re-rendering it.  # noqa: E501
            record.write_text(text.replace(stated, "Edited by hand after rendering.", 1), "utf-8")
        case _Unrendered.FOREIGN:
            template = tmp_path / "foreign-task.md.j2"
            template.write_text(
                "---\nonetaskgraph_template: 1\ndescription: A task template of this test's own.\n"
                "variables:\n  what:\n    description: What the task does.\n    type: text\n"
                "    required: true\n---\n"
                "## What\n\n{{ what }}\n\n## Why\n\nOperators need it.\n\n"
                "## Acceptance criteria\n\n- A request-level test drives the route.\n",
                encoding="utf-8",
            )
            _created(
                _store_verb(
                    environment,
                    "task",
                    *_task_flags(project, title),
                    "--template",
                    str(template),
                    "--var",
                    "what=Add the health route.",
                )
            )


def _refused_naming(checked: subprocess.CompletedProcess[str], rule: str) -> None:
    """``checked`` refused by ``rule`` for :data:`CHECKED_NODE`: a plan's launch document
    holds it to its rendering, which the wrapper's `true` restates."""
    assert _requires_rendered(PLAN_LAUNCH_CONFIG) is True, PLAN_LAUNCH_CONFIG
    reported = checked.stdout + checked.stderr
    assert checked.returncode == 1, reported
    assert f"node '{CHECKED_NODE}'" in reported, reported
    assert rule in reported, reported


def test_a_spikes_project_from_this_hosts_template_passes_check_plan_as_configured(
    tmp_path: Path,
) -> None:
    """With `ONEPIPELINE_REQUIRE_RENDERED` absent, `just check-plan` accepts a spikes project
    created from `templates/planning/spikes.md.j2` — its `spike-brief` member rendered from a
    host template rather than resolved by name — holding a `plan-task`-rendered spike, while
    a caller's own `--require-rendered true`, or the exported variable, still refuses it."""
    root = tmp_path / "authoring"
    root.mkdir()
    environment = _rendering_environment(root)
    assert REQUIRE_RENDERED_ENV not in environment
    spikes = _spikes_project(environment, "health")
    _plan_task(tmp_path, environment, spikes)

    checked = _recipe(environment, "check-plan", spikes)
    strict = subprocess.run(
        [
            "scripts/plan-store.sh",
            "scripts/onepipeline.sh",
            "plan",
            "check",
            spikes,
            "--require-rendered",
            "true",
        ],
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(600),
        check=False,
    )
    exported = _recipe({**environment, REQUIRE_RENDERED_ENV: "true"}, "check-plan", spikes)

    # The spikes run launches under the workflows document, so its check is accepted only
    # while that document leaves the rendered-only check off.
    assert _requires_rendered(WORKFLOWS_LAUNCH_CONFIG) is False, WORKFLOWS_LAUNCH_CONFIG
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert f"{spikes}: accepted" in checked.stdout, checked.stdout
    for said in (strict, exported):
        reported = said.stdout + said.stderr
        assert said.returncode == 1, reported
        assert "node 'spike-brief'" in reported and RULE_FOREIGN in reported, reported


@pytest.mark.parametrize("how", list(_Unrendered), ids=str)
def test_a_plan_project_is_refused_by_check_plan_for_a_task_that_is_not_its_rendering(
    tmp_path: Path, how: _Unrendered
) -> None:
    """With `ONEPIPELINE_REQUIRE_RENDERED` absent, `just check-plan` refuses an ordinary plan
    project holding one task that is hand-written, hand-edited after its `plan-task`
    rendering, or rendered from a template of this test's own, by the engine's rule for it."""
    root = tmp_path / "authoring"
    root.mkdir()
    environment = _rendering_environment(root)
    assert REQUIRE_RENDERED_ENV not in environment
    plan = _described_project(environment, "health")
    _unrendered_task(tmp_path, root, environment, plan, how)

    _refused_naming(_recipe(environment, "check-plan", plan), UNRENDERED_RULES[how])


@pytest.mark.parametrize("how", [_Unrendered.HAND_EDITED, _Unrendered.FOREIGN], ids=str)
def test_a_project_only_named_like_a_spikes_project_is_checked_strictly(
    tmp_path: Path, how: _Unrendered
) -> None:
    """A project named `<x>-spikes` but created from `plan-description` rather than this
    host's spikes template is no spikes project: `just check-plan`, with
    `ONEPIPELINE_REQUIRE_RENDERED` absent, refuses it by the same rule a plan is refused by."""
    root = tmp_path / "authoring"
    root.mkdir()
    environment = _rendering_environment(root)
    assert REQUIRE_RENDERED_ENV not in environment
    named = _described_project(environment, "health-spikes")
    assert named.endswith("-spikes"), named
    _unrendered_task(tmp_path, root, environment, named, how)

    _refused_naming(_recipe(environment, "check-plan", named), UNRENDERED_RULES[how])


#: `plan check` forms no caller of this host produces, each spelled around ``{project}``:
#: an option before the project, and options after it, which the flows' `check` steps no
#: longer name since their spike-evidence check was retired.
UNRECOGNIZED_FORMS = {
    "option-first": ("--json", "{project}"),
    "check-after": ("{project}", "--check", "scripts/plan-attestation-check.sh"),
    "other-option-after": ("{project}", "--json"),
}


def _plan_check(
    environment: Mapping[str, str], *arguments: str
) -> subprocess.CompletedProcess[str]:
    """`scripts/onepipeline.sh plan check`, through the store wrapper the recipe runs it in."""
    return subprocess.run(
        ["scripts/plan-store.sh", "scripts/onepipeline.sh", "plan", "check", *arguments],
        cwd=REPO_ROOT,
        env=dict(environment),
        text=True,
        capture_output=True,
        timeout=e2e_timeout(600),
        check=False,
    )


def test_the_flows_check_step_form_relaxes_a_spikes_project_as_check_plan_does(
    tmp_path: Path,
) -> None:
    """With `ONEPIPELINE_REQUIRE_RENDERED` absent, the planning flow's `check` step, as its
    template spells it — the bare form `just check-plan` runs — accepts a spikes project and
    refuses a plan's hand-written task."""
    root = tmp_path / "authoring"
    root.mkdir()
    environment = _rendering_environment(root)
    assert REQUIRE_RENDERED_ENV not in environment
    spikes = _spikes_project(environment, "health")
    _plan_task(tmp_path, environment, spikes)
    plan = _described_project(environment, "ordinary")
    _unrendered_task(tmp_path, root, environment, plan, _Unrendered.HAND_WRITTEN)

    accepted = _plan_check(environment, spikes)
    refused = _plan_check(environment, plan)

    assert _requires_rendered(WORKFLOWS_LAUNCH_CONFIG) is False, WORKFLOWS_LAUNCH_CONFIG
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert f"{spikes}: accepted" in accepted.stdout, accepted.stdout
    _refused_naming(refused, RULE_NO_PROVENANCE)


@pytest.mark.parametrize("form", UNRECOGNIZED_FORMS.values(), ids=UNRECOGNIZED_FORMS.keys())
def test_a_plan_check_form_no_caller_here_produces_stays_strict_for_a_spikes_project(
    tmp_path: Path, form: tuple[str, ...]
) -> None:
    """With `ONEPIPELINE_REQUIRE_RENDERED` absent, a `plan check` in a form this host's own
    callers never produce keeps the strict check, so a spikes project is refused for its
    `spike-brief` member exactly as a plan would be."""
    root = tmp_path / "authoring"
    root.mkdir()
    environment = _rendering_environment(root)
    assert REQUIRE_RENDERED_ENV not in environment
    spikes = _spikes_project(environment, "health")
    _plan_task(tmp_path, environment, spikes)

    checked = _plan_check(environment, *(word.format(project=spikes) for word in form))

    reported = checked.stdout + checked.stderr
    assert checked.returncode == 1, reported
    assert "node 'spike-brief'" in reported and RULE_FOREIGN in reported, reported


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]
