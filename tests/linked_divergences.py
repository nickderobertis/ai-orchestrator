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
#: installable from PyPI at all, where this host's own verbs must run a later release
#: than any engine links, or where the pin moves for the whole host at once in a change of
#: its own, as `onevcs`'s does — never as a convenience, and never as "not yet looked at",
#: because both read identically from here a release cycle later. A linked crate family
#: is declared under its pin's name, as `tests/test_linked_libraries.py`'s
#: `RECONCILED_FAMILIES` keys it, and the plan store onefollowup links under
#: `ONEFOLLOWUP_PLAN_STORE`.
DECLARED_DIVERGENCES: dict[str, Divergence] = {
    "onevcs": Divergence(
        linked="0.80.2",
        pinned="0.80.1",
        because="the onevcs pin moves for the whole host at once, in the change adopting the "
        "release that reads history faster; both releases share one registry schema",
    ),
    "onetaskgraph": Divergence(
        linked="0.23.0",
        pinned="0.24.0",
        because="0.24.0 is the release that lists plans and documents without reading a whole "
        "board, which this host's own commands need and no engine links yet",
    ),
    ONEFOLLOWUP_PLAN_STORE: Divergence(
        linked="0.23.1",
        pinned="0.24.0",
        because="no onefollowup release links 0.24.0 yet; both tell a document by its recorded "
        "title template",
    ),
}
