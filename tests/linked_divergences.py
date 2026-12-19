"""The pins this host deliberately holds away from the release the adopted engine links.

Its own module, rather than a constant of `tests/test_linked_libraries.py`, because a
journey that must know whether it drives what a dispatch runs needs this declaration and
nothing else that gate reaches. `tests/test_linked_libraries.py` is the gate that holds
every pin to the engine's SBOM or to an entry here.
"""

from __future__ import annotations

from typing import NamedTuple


class Divergence(NamedTuple):
    """One pin this host deliberately holds away from what the engine linked.

    Both versions are named, so the declaration goes stale the moment either moves:
    a divergence inherited across a bump is exactly the state these gates exist to
    end, and one that only named a reason would be inherited silently.
    """

    #: What the adopted engine resolved.
    linked: str
    #: What `config/<crate>.version` names instead.
    pinned: str
    #: Why the two cannot be the same release today.
    because: str


#: The key the onetaskgraph family onefollowup links is declared under, beside the engine's.
ONEFOLLOWUP_PLAN_STORE = "onefollowup:onetaskgraph"

#: The pins that may not be reconciled today, each with the measured pair it was
#: declared against. A divergence is permitted where the linked release is not
#: installable from PyPI at all, or where this host's own verbs must run a later release
#: than any engine links — never as a convenience, and never as "not yet looked at",
#: because both read identically from here a release cycle later. A linked crate family
#: is declared under its pin's name, as `tests/test_linked_libraries.py`'s
#: `RECONCILED_FAMILIES` keys it, and the plan store onefollowup links under
#: `ONEFOLLOWUP_PLAN_STORE`.
DECLARED_DIVERGENCES: dict[str, Divergence] = {
    "onetaskgraph": Divergence(
        linked="0.20.3",
        pinned="0.20.4",
        because=(
            "scripts/design-approval.sh runs the host's onetaskgraph CLI and needs 0.20.4 "
            "to record an approval on Linear, which refuses a new comment thread on a "
            "document; adopting an engine linking onetaskgraph 0.20.4 retires this divergence"
        ),
    ),
    "oneagentgraph": Divergence(
        linked="0.21.0",
        pinned="0.21.1",
        because=(
            "this host's scripts/review-plan-item.sh uses oneagentgraph run --judge-only "
            "and needs 0.21.1 to present the judged plan as material under evaluation; "
            "no adopted engine links that release yet"
        ),
    ),
    "onejudge": Divergence(
        linked="0.29.3",
        pinned="0.29.1",
        because=(
            "the adopted engine 0.138.0 retains this mismatch; "
            "adopting the host's onejudge pin is separate work"
        ),
    ),
    # onefollowup links its own plan store rather than the engine's: keyed by the linking
    # tool and the family, so `tests/test_linked_libraries.py`'s onefollowup gate reads it.
    ONEFOLLOWUP_PLAN_STORE: Divergence(
        linked="0.18.5",
        pinned="0.20.4",
        because=(
            "onefollowup-cli 0.24.0 links onetaskgraph 0.18.5, while this host needs "
            "0.20.4 to record approvals of Linear documents, preserve reviews across "
            "tracker presentation rewrites and review board-only plans across hosts; a "
            "onefollowup-cli release linking onetaskgraph 0.20.4, adopted between runs, "
            "retires it"
        ),
    ),
}
