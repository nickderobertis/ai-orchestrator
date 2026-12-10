"""The **Action items** page lists a planning run's design question beside every other item,
and its Approve alone records the approval the launch accepts.

The page is the adopted run UI (`config/onepipeline-ui.version`), served by `just dag-ui`
from the planning host's own checkout over the host's runs root, and driven over HTTP the way
the browser drives it: `GET /api/human-items` for the list, then `POST
/api/human-items/{id}/answer` with the **Approve** choice. Behind that route the server runs the
engine's human-item mutation, which runs this host's `design-approval` adapter over the real
plan store, records the answer and attests the step. Nothing else acts between the press and
the launch check: no manager answer, no recipe, no attest.

Everything is real but the paid model and GitHub's API: the plan is reviewed, designed and
copied onto the loopback GitHub Projects board `tests/github_board.py` serves as `plans`, and
the approval node is the real planning template's, launched through the adopted engine behind
its `copy` step (`design_approval`).
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, NamedTuple

import copied_clearance as road
import design_approval as approval
import onetaskgraph_user_layer
import pytest
from github_board import BOARD, _serving_board
from planning_bench import Bench, bench, just, run
from served_recipe import serve, stop
from waits import timeout as e2e_timeout

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("action-items-page"),
]

PLANS = "plans"
#: The two items raised beside the design question, by title: a question and a task.
OTHERS = ("Docs page or reference table first?", "Rotate the staging deploy key")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _request(url: str, payload: dict[str, object] | None = None) -> tuple[int, Any]:
    """One request to the page's API: a POST of ``payload`` as JSON, or a GET without one."""
    data = None if payload is None else json.dumps(payload).encode()
    sent = urllib.request.Request(url, data=data, method="GET" if data is None else "POST")
    sent.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(sent, timeout=e2e_timeout(300)) as answered:
            return answered.status, json.loads(answered.read())
    except urllib.error.HTTPError as refused:
        return refused.code, refused.read().decode()


def _await_ready(url: str, process: subprocess.Popen[str]) -> None:
    deadline = time.monotonic() + e2e_timeout(60)
    while time.monotonic() < deadline:
        if process.poll() is not None:
            pytest.fail(f"`just dag-ui` exited early: {process.communicate()[1]}")
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except urllib.error.HTTPError:
            return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.1)
    pytest.fail("`just dag-ui` never answered")


def _raised(bench_: Bench, kind: str, title: str) -> str:
    """Raise one more item owned by the bench's manager session through `just human-items`."""
    raised = bench_.tmp / f"{kind}.json"
    raised.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "dedup_key": f"action-items-page:{kind}",
                "kind": kind,
                "title": title,
                "body": "Raised beside the design question.",
                "priority": "medium",
                "owner": {
                    "session": bench_.environment["CLAUDE_CODE_SESSION_ID"],
                    "run": None,
                    "plan": None,
                },
                "block": {"scope": "nothing"},
                "approval": None,
                "expiry": [],
            }
        ),
        encoding="utf-8",
    )
    done = just(bench_, "human-items", "raise", "--input", str(raised))
    assert done.returncode == 0, done.stdout + done.stderr
    item = json.loads(done.stdout)["item"]
    return str(item.get("id") or item["item"]["id"])


class Page(NamedTuple):
    #: The design question's id, and every other item's.
    question: str
    others: list[str]
    #: The items the page's list answered before the press, by id.
    listed: dict[str, dict[str, Any]]
    #: The answer route's status and receipt.
    pressed: tuple[int, Any]
    #: The design-approval record on the copy after the press, and its comments on the board.
    recorded: approval.Attestation | None
    comments: list[str]
    #: The approval node's state, and the launch check's answer over the copy.
    nodes: dict[str, str]
    checked: dict[str, Any]


@contextmanager
def _served(bench_: Bench) -> Iterator[str]:
    """`just dag-ui` from the planning host's checkout, as a person's browser reaches it."""
    port = _free_port()
    environment = dict(bench_.environment)
    for unattributed in ("CLAUDE_CODE_SESSION_ID", "ONEPIPELINE_LAUNCHER_SESSION"):
        environment.pop(unattributed, None)
    process = serve(
        ["just", "dag-ui", "--runs-root", str(bench_.runs), "--bind", f"127.0.0.1:{port}"],
        environment,
        cwd=bench_.checkout,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        _await_ready(f"{base}/healthz", process)
        yield base
    finally:
        stop(process)


def _journey(bench_: Bench) -> Page:
    native = f"page-{os.getpid()}"
    plan = road.authored(bench_, native)
    done = just(bench_, "review-plan", plan, PLANS)
    assert done.returncode == 0, done.stdout + done.stderr
    road.designed(bench_, native)
    copy = road.copied(bench_, plan, PLANS)
    waiting = approval.launched(bench_, plan, native, "planning", PLANS)
    question = str(waiting.item["id"])
    others = [_raised(bench_, "question", OTHERS[0]), _raised(bench_, "task", OTHERS[1])]

    with _served(bench_) as base:
        status, listed = _request(f"{base}/api/human-items")
        assert status == 200, listed
        pressed = _request(f"{base}/api/human-items/{question}/answer", {"choice": "approve"})
    checked = run(
        bench_,
        *("scripts/onepipeline.sh", "plan", "check", copy.project, "--json"),
        *("--check", "scripts/plan-attestation-check.sh"),
        seconds=300,
    )
    page = Page(
        question,
        others,
        {str(view["item"]["id"]): view["item"] for view in listed["items"]},
        pressed,
        approval.approval_of(bench_, copy.design),
        BOARD.comments_on(copy.design.split(":", 1)[1]),
        approval.nodes(bench_, waiting.run_id),
        json.loads(checked.stdout),
    )
    just(bench_, "stop", waiting.run_id, seconds=120)
    return page


@pytest.fixture(scope="module")
def page(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Page]:
    tmp = tmp_path_factory.mktemp("action-items-page")
    home = onetaskgraph_user_layer.installed(tmp / "config-home", {"sources": {}})
    # llmlint: ignore[e2e_not_mocked] Only GitHub's Projects API is substituted, by a board that stores what the plan store writes.  # noqa: E501 - a directive is one line
    with _serving_board() as remote:
        bench_ = bench(
            tmp,
            oneharness_bin,
            "e2e-action-items-page",
            **remote,
            XDG_CONFIG_HOME=str(home),
            ONETASKGRAPH_SOURCES__PLANS__CONFIG__PACING__MIN_MUTATION_INTERVAL_MS="0",
        )
        try:
            yield _journey(bench_)
        finally:
            road.stopped(bench_)


def test_the_page_lists_the_design_question_beside_every_other_item(page: Page) -> None:
    """The list the page renders holds the planning run's approval question and both others."""
    assert {page.question, *page.others} <= set(page.listed), sorted(page.listed)
    shown = page.listed[page.question]
    assert shown["approval_action"] == {"adapter": "design-approval", "choice": "approve"}, shown
    assert sorted(str(page.listed[one]["title"]) for one in page.others) == sorted(OTHERS)


def test_the_pages_approve_alone_records_the_approval_the_launch_accepts(page: Page) -> None:
    """One press: the store records the person's approval as the copy's one comment, the
    engine attests the step, and the launch check refuses nothing."""
    status, receipt = page.pressed
    assert status == 200, receipt
    assert receipt["item"]["item"]["state"] == "answered", receipt
    record = page.recorded
    assert isinstance(record, dict), record
    said = json.loads(record["note"])
    assert said["actor"].startswith("browser") and said["on_behalf_of"] is None, said
    (comment,) = page.comments
    assert len(road.visible_lines(comment)) == 1, comment
    assert page.nodes[approval.APPROVE] == "done", page.nodes
    assert page.checked["unrunnable"] == [], page.checked
    assert page.checked["refusals"] == [], page.checked
