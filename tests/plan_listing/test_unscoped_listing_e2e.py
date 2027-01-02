"""What listing this host's plan board costs: never a read of the whole board.

`document list` and `project list` naming no project are what a person waits for, and until
onetaskgraph 0.24.0 each walked every page of the board. This runs both recipes through the
installed plan store over the tracked `onetaskgraph.yaml`, against the loopback GitHub board
`tests/github_board.py` serves, which refuses an answer of its own that leaves out a field the
store's document selects. Only GitHub is doubled.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import NamedTuple

from github_board import (
    BOARD,
    BOARD_ENUMERATIONS,
    BOARD_PROJECT_TITLE,
    _BoardItemId,
    _GitHubFixture,
    _Issue,
    _IssueNodeId,
    _Operation,
    _plan_environment,
    _serving_board,
)

from orchestrator.root import REPO_ROOT


class _Planted(NamedTuple):
    """One kind of issue the board is filled with."""

    #: The issue it is a sub-issue of, or `None` for one filed under nothing.
    filed_under: _IssueNodeId | None
    #: What its body's metadata slot records, which is what makes it a project or a document.
    recorded: dict[str, str]


def _body(recorded: dict[str, str]) -> str:
    """An issue body carrying ``recorded`` in the slot the store writes metadata in."""
    return f"Planted.\n\n<!-- onetaskgraph.metadata\n{json.dumps(recorded)}\n-->"


def test_listings_naming_no_project_answer_a_large_board_without_reading_it_whole(
    tmp_path: Path,
) -> None:
    """`document list` and `project list` find every one of theirs, and never walk the board.

    The board holds more of each than three pages, so every read of a later page is sent, from
    both ends; loose tasks sit beside the projects, and only a body tells the two apart.
    """
    with _serving_board() as remote:
        environment = _plan_environment(tmp_path) | remote
        planted: dict[str, set[str]] = {"project": {BOARD_PROJECT_TITLE}, "document": set()}
        parent = BOARD.issues[0].content_id
        kinds = {
            "project": _Planted(None, {"onetaskgraph.item_kind": "project"}),
            "loose": _Planted(None, {"kept": "a task filed under nothing"}),
            "document": _Planted(parent, {"onetaskgraph.title_template": "DESIGN: {{ title }}"}),
        }
        for number in range(1_000, 1_000 + 3 * 330):
            kind = list(kinds)[number % 3]
            shape = kinds[kind]
            issue = _Issue(
                item_id=_BoardItemId(f"PVTI_planted_{number}"),
                content_id=_IssueNodeId(f"I_planted_{number}"),
                number=number,
                title=f"{'DESIGN: ' if kind == 'document' else ''}{kind} {number}",
                body=_body(shape.recorded),
                parent_id=shape.filed_under,
            )
            issue.board = BOARD
            BOARD.issues.append(issue)
            planted.setdefault(kind, set()).add(f"{kind} {number}")

        for kind in ("project", "document"):
            _GitHubFixture.requests.clear()
            listed: list[str] = []
            page: str | None = None
            while True:
                result = subprocess.run(
                    ["just", "plans", kind, "list", "--source", "plans", "--json"]
                    + ["--limit", "100", *(["--page", page] if page else [])],
                    cwd=REPO_ROOT,
                    env=environment,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                assert result.returncode == 0, result.stderr
                answer = json.loads(result.stdout)
                listed += [item["item"]["title"] for item in answer["items"]]
                page = answer["next"]
                if page is None:
                    break

            assert len(listed) == len(set(listed)) and set(listed) == planted[kind]
            asked = {request.operation for request in _GitHubFixture.requests}
            assert not BOARD_ENUMERATIONS & asked, asked
            paged = {
                "project": {_Operation.LISTED_FORWARD, _Operation.LISTED_BACKWARD}
                | {_Operation.LISTED_BODIES},
                "document": {_Operation.LISTED_DOCUMENTS_PAGE, _Operation.LISTED_NEWEST},
            }[kind]
            assert paged <= asked, asked
