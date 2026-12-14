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
    "onejudge": Divergence(
        linked="0.29.2",
        pinned="0.29.1",
        because=(
            "main's engine 0.135.2 adoption (9f5389e6) introduced this mismatch; "
            "adopting the host's onejudge pin is separate work"
        ),
    ),
    "oneagentgraph": Divergence(
        linked="0.20.1",
        pinned="0.21.0",
        because=(
            "main's engine 0.135.2 adoption (9f5389e6) introduced this mismatch; "
            "the host CLI 0.21.0 carries the judgment-only plan-review bar; an engine "
            "linking 0.21.0, adopted between runs, retires this divergence"
        ),
    ),
    # onefollowup links its own plan store rather than the engine's: keyed by the linking
    # tool and the family, so `tests/test_linked_libraries.py`'s onefollowup gate reads it.
    ONEFOLLOWUP_PLAN_STORE: Divergence(
        linked="0.18.5",
        pinned="0.20.0",
        because=(
            "onefollowup-cli 0.24.0 links onetaskgraph 0.18.5, while this host pins 0.20.0 "
            "so reviews survive tracker presentation rewrites; an onefollowup-cli release "
            "linking onetaskgraph 0.20.0, adopted between runs, retires it"
        ),
    ),
    "onevcs": Divergence(
        linked="0.73.6",
        pinned="0.73.5",
        because=(
            "the adopted engine 0.135.2 links onevcs 0.73.6 for the commit-pinned file links "
            "each dispatch's `skills-linked` record carries and for reading a landing that "
            "retired its branch as landed, while this host's CLI stays at 0.73.5, the release "
            "whose check watch reads each check execution once; the adoption that moved the "
            "engine was told not to move this pin because the onevcs registry is host-wide, and "
            "both releases state registry schema 7, so neither migrates the registry the other "
            "reads (`tests/test_engine_contracts.py`); an adoption moving `config/onevcs.version` "
            "to the linked release, between runs and against every live run's engine, retires it"
        ),
    ),
}
