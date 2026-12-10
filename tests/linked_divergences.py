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
    # onefollowup links its own plan store rather than the engine's: keyed by the linking
    # tool and the family, so `tests/test_linked_libraries.py`'s onefollowup gate reads it.
    ONEFOLLOWUP_PLAN_STORE: Divergence(
        linked="0.18.5",
        pinned="0.18.7",
        because=(
            "onefollowup-cli 0.20.0, adopted so its evidence comments reach a ticket whatever "
            "host owns it while every other write stays the owning host's, links onetaskgraph "
            "0.18.5, while this host pins "
            "0.18.7, whose `project copy` writes each dependency link once, so a reviewed plan "
            "with dependencies reaches the board, and whose `document approval` verbs record the "
            "design approval, on a GitHub Projects or Linear copy as one comment; an "
            "onefollowup-cli release linking onetaskgraph 0.18.7, adopted between runs, retires it"
        ),
    ),
    "onetaskgraph": Divergence(
        linked="0.18.3",
        pinned="0.18.7",
        because=(
            "`just copy-plan` runs the onetaskgraph CLI's `project copy`, which this host must "
            "run at 0.18.7, the release that writes each dependency link once, because an "
            "earlier copy has GitHub refuse a repeated link as already taken and deletes the "
            "issues it created, so no reviewed plan with a dependency reaches the board; the "
            "host's `design-approval` adapter (`scripts/design-approval.sh`) runs its "
            "`document approval` verbs, which record a GitHub Projects or Linear copy's "
            "approval as one comment beside the document; the adopted engine 0.129.2 links "
            "0.18.3, whose attestation check reads the record those verbs write, so its launch "
            "accepts what the adapter records (`tests/e2e/planning/design_approval.py`); an "
            "onepipeline release linking onetaskgraph 0.18.7, adopted between runs, retires it"
        ),
    ),
}
