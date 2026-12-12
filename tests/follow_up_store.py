"""A follow-up store of a test's own, so nothing a journey drafts, files or answers lands here.

onefollowup reads its store from `ONEFOLLOWUP_STORE` — an `onetaskgraph.yaml`, or the
directory holding one — and keeps its working files, `.onefollowup/`, beside it. The
follow-up recipes create their plans in this checkout's `follow-up-runs` source. So a
journey points all three under its own directory: a store whose `drafts` source is a
local folder and whose `followups` destination is another, standing in for the board;
the `drafts` root at the plan store's environment layer, so a process reading this
checkout's configuration agrees with onefollowup on where drafts are; and the
`follow-up-runs` root, so the plans the recipes create are the journey's own.

Beside that destination the store declares a second local folder, `routed`, standing in for a
board this host's routes file some repositories' tickets on: declared `visibility: private`, as
this host's real routed boards are, and reached by the destination's `routes` for whichever
repositories a journey names. onefollowup grooms and answers comments on every board a
destination's routes reach, so a journey routing a repository there holds that reach.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

import follow_up_variables
import yaml

from orchestrator.root import REPO_ROOT

#: This checkout's own store configuration.
CHECKOUT_STORE = yaml.safe_load((REPO_ROOT / "onetaskgraph.yaml").read_text(encoding="utf-8"))

#: The plan source the follow-up recipes create their plans in, at the store's environment
#: layer.
RUNS_ROOT = "ONETASKGRAPH_SOURCES__FOLLOW_UP_RUNS__CONFIG__ROOT"

#: The source standing in for the board. It is a name of its own rather than `followups`,
#: which `onefollowup.yaml` names, so the suite's settings pointing `followups` at an empty
#: loopback board stay in force for every process that reads this checkout's configuration,
#: and nothing a journey runs can reach a real board; onefollowup is pointed at it through
#: its own environment layer, `ONEFOLLOWUP_DESTINATION`.
DESTINATION = "stand-in-followups"
DESTINATION_ENV = "ONEFOLLOWUP_DESTINATION"

#: The source standing in for a board the destination's routes send a repository's tickets to,
#: named for that and nothing real.
ROUTED = "routed"


#: The ticket-record keys onefollowup leaves a private source's drafts out of when it writes the
#: record to a source not declared private, as its README's "Private drafts" states: this
#: checkout's `drafts` source is declared private and its `followups` board public, so a
#: public ticket's record names none of its drafts in them, and the board's Drafts and
#: Transcripts fields, which read two of them, stay empty.
PRIVATE_DRAFT_KEYS = ("drafts", "draft_sources", "transcripts")


def names_no_private_draft(record: Mapping[str, object]) -> bool:
    """Whether a ticket record holds no private draft: each of `PRIVATE_DRAFT_KEYS` empty or
    absent, and no qualified id in the private `drafts` source anywhere in it."""
    source = follow_up_variables.source()
    assert CHECKOUT_STORE["sources"][source]["visibility"] == "private", source
    return not any(record.get(key) for key in PRIVATE_DRAFT_KEYS) and (
        f'"{source}:' not in json.dumps(record, default=str)
    )


class Store(NamedTuple):
    """One journey's follow-up store: its directory, the drafts, board and routed board
    folders, and the environment pointing every party at them."""

    directory: Path
    drafts: Path
    board: Path
    plans: Path
    environment: dict[str, str]
    routed: Path

    def over(self, inherited: dict[str, str]) -> dict[str, str]:
        """``inherited`` with every party pointed at this store."""
        return inherited | self.environment

    @property
    def work(self) -> Path:
        """onefollowup's working files, beside the store's `onetaskgraph.yaml`."""
        return self.directory / ".onefollowup"


def isolated(root: Path, routed: tuple[str, ...] = ()) -> Store:
    """A store under ``root`` whose destination is a local folder standing in for the board,
    its routes sending each repository of ``routed`` (`host/owner/name`) to the private
    `routed` folder instead."""
    directory = root / "follow-up-store"
    drafts, board, plans = directory / ".follow-ups", directory / "board", root / "follow-up-runs"
    routed_board = directory / ROUTED
    for folder in (drafts, board, plans, routed_board):
        folder.mkdir(parents=True, exist_ok=True)
    destination: dict[str, object] = {"plugin": "local-md", "config": {"root": "board"}}
    if routed:
        destination["routes"] = [{"repositories": list(routed), "to": ROUTED}]
    (directory / "onetaskgraph.yaml").write_text(
        yaml.safe_dump(
            {
                # This checkout's boundary policy, so every write is classified and checked
                # as the checkout's own store would classify and check it.
                "write_policy": CHECKOUT_STORE["write_policy"],
                "default_sources": [follow_up_variables.source()],
                "sources": {
                    # The checkout's drafts source with its root here, so a draft is
                    # classified as the checkout's own declaration classifies it.
                    follow_up_variables.source(): CHECKOUT_STORE["sources"][
                        follow_up_variables.source()
                    ]
                    | {"config": {"root": ".follow-ups"}},
                    DESTINATION: destination,
                    ROUTED: {
                        "plugin": "local-md",
                        "visibility": "private",
                        "config": {"root": ROUTED},
                    },
                    # The board `onefollowup.yaml` names, as this checkout declares it, so the
                    # settings pointing it at the suite's empty loopback board complete it here
                    # as they do in the checkout's own configuration. Nothing writes to it.
                    "followups": CHECKOUT_STORE["sources"]["followups"],
                },
            }
        ),
        encoding="utf-8",
    )
    environment = {
        follow_up_variables.ONEFOLLOWUP_STORE: str(directory),
        follow_up_variables.root_name(): str(drafts),
        follow_up_variables.plugin_name(): "local-md",
        RUNS_ROOT: str(plans),
        DESTINATION_ENV: DESTINATION,
    }
    return Store(directory, drafts, board, plans, environment, routed_board)
