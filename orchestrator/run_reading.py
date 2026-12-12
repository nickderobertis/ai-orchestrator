"""The engine's reading of one run, and whether it has ended.

`onepipeline status <run> --json` answers one document — the run's word, whether it is
driven, and how it ended or what it is paused on — which the engine publishes as
`schemas/run-reading.schema.json`. :func:`decide` reads that answer into one decision:

* ``ended`` — the reading carries an ending, of any kind, so the run's drafts are final;
* ``paused <what waits>`` — it waits on a decision, whether nothing drives it or a
  retained driver waits on that decision to drive it on;
* ``driven <word>`` — something still drives the run, and it waits on no decision;
* ``crashed <word>`` — nothing drives it, it has not ended, and nothing is decided on;
* ``unreadable <why>`` — the answer is not the engine's document.

The answer crosses a process boundary, so every field is checked against the document
before anything is decided from it: an answer that half-matches is not one to launch on.
The vocabulary below restates the published schema, and
`tests/test_run_reading.py` holds it to that schema at the pinned engine's tag.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from typing import NewType

__all__ = [
    "ENDING_KINDS",
    "FIELD_TYPES",
    "LIVENESS",
    "NODE_STATUSES",
    "NOTE_MODES",
    "NOTE_STAGES",
    "OPTIONAL_FIELDS",
    "READING_FIELDS",
    "SCHEMA_VERSION",
    "WORDS",
    "Decided",
    "Decision",
    "RunId",
    "Unreadable",
    "decide",
]

#: The run a reading is asked of, which the reading has to name back.
RunId = NewType("RunId", str)

#: The version of the document this reader reads.
SCHEMA_VERSION = 5
#: The JSON type of every field of each object the document carries, keyed by the name
#: the schema gives the object (`RunReading` for the document itself). A type is a JSON
#: type name, another object's name, or `array[<item type>]`. Every field is present
#: unless :data:`OPTIONAL_FIELDS` names it, which the engine omits when it is empty.
FIELD_TYPES: dict[str, dict[str, frozenset[str]]] = {
    "RunReading": {
        "labels": frozenset({"object"}),
        "group": frozenset({"string", "null"}),
        "schema_version": frozenset({"integer"}),
        "run_id": frozenset({"string"}),
        "public_id": frozenset({"string"}),
        "word": frozenset({"string"}),
        "liveness": frozenset({"string"}),
        "driven": frozenset({"boolean"}),
        "ending": frozenset({"Ending", "null"}),
        "paused": frozenset({"Paused", "null"}),
        "unanswered": frozenset({"array[UnansweredEnvelope]"}),
        "inbox": frozenset({"array[InboxNote]"}),
        "nodes": frozenset({"array[ReadingNode]"}),
        "answered_notes": frozenset({"array[AnsweredNote]"}),
    },
    "ReadingNode": {
        "id": frozenset({"string"}),
        "status": frozenset({"string"}),
        "outcome": frozenset({"string", "null"}),
        "detail": frozenset({"string", "null"}),
        "awaiting": frozenset({"array", "null"}),
        "provenance": frozenset({"Provenance", "null"}),
        "changed_dependencies": frozenset({"array[string]"}),
        "domain": frozenset({"string", "null"}),
    },
    "Ending": {"kind": frozenset({"EndingKind"}), "nodes": frozenset({"array[EndedNode]"})},
    "EndedNode": {
        "id": frozenset({"string"}),
        "status": frozenset({"string"}),
        "outcome": frozenset({"string", "null"}),
    },
    "Paused": {
        "human_actions": frozenset({"array[string]"}),
        "blocking_surface": frozenset({"boolean"}),
    },
    "UnansweredEnvelope": {
        "envelope": frozenset({"string"}),
        "delivery": frozenset({"Delivery", "null"}),
    },
    "InboxNote": {
        "envelope": frozenset({"string"}),
        "delivery": frozenset({"InboxDelivery"}),
        "waited_seconds": frozenset({"integer"}),
    },
    "AnsweredNote": {
        "envelope": frozenset({"string"}),
        "index": frozenset({"integer"}),
        "node": frozenset({"string"}),
        "answer": frozenset({"string"}),
        "undelivered": frozenset({"string", "null"}),
    },
}
#: The fields of each object the schema leaves out of its `required`.
OPTIONAL_FIELDS: dict[str, frozenset[str]] = {
    "RunReading": frozenset({"unanswered", "inbox", "answered_notes"}),
    "UnansweredEnvelope": frozenset({"delivery"}),
    "InboxNote": frozenset(),
    "AnsweredNote": frozenset({"undelivered"}),
    "ReadingNode": frozenset({"awaiting", "provenance", "changed_dependencies", "domain"}),
}
#: Every field the document always carries.
READING_FIELDS = frozenset(FIELD_TYPES["RunReading"]) - OPTIONAL_FIELDS["RunReading"]
#: The word `status` and `runs` print for a run.
WORDS = frozenset(
    {
        "SETTLED",
        "ENDED failed",
        "ENDED unfinished",
        "ENDED stopped",
        "PAUSED",
        "ACTIVE",
        "PARKED",
        "DRIVER DEAD",
        "UNDRIVEN",
    }
)
#: The driver-liveness word.
LIVENESS = frozenset({"ACTIVE", "PARKED", "DRIVER DEAD", "UNDRIVEN"})
#: The fields of an ending, and the ways a run ends.
ENDING_FIELDS = frozenset(FIELD_TYPES["Ending"])
ENDING_KINDS = frozenset({"complete", "failed", "unfinished", "stopped"})
#: The fields of a node an ending lists, and the status words such a node can carry:
#: every status but `done`, since an ending lists only the nodes that are not.
NODE_FIELDS = frozenset(FIELD_TYPES["EndedNode"])
NODE_STATUSES = frozenset(
    {
        "pending",
        "ready",
        "running",
        "waiting",
        "blocked",
        "parked",
        "cancelled",
        "complete-but-draft",
        "complete-but-held",
        "failed",
        "skipped",
    }
)
#: The fields every node of the run's graph carries, and the status words it can carry:
#: an ending's, and `done`.
READING_NODE_FIELDS = frozenset(FIELD_TYPES["ReadingNode"]) - OPTIONAL_FIELDS["ReadingNode"]
READING_NODE_STATUSES = NODE_STATUSES | {"done"}
#: The fields of a pause.
PAUSE_FIELDS = frozenset(FIELD_TYPES["Paused"])
#: The fields every envelope the run has claimed and not answered carries.
UNANSWERED_FIELDS = (
    frozenset(FIELD_TYPES["UnansweredEnvelope"]) - OPTIONAL_FIELDS["UnansweredEnvelope"]
)
#: The fields every live note a receiver's inbox holds carries.
INBOX_FIELDS = frozenset(FIELD_TYPES["InboxNote"])
#: The one state a note in an inbox has, and the fields its delivery carries: the receiving
#: node and since when, always; a deadline where the note carries one; and, where the driver
#: wrote them, the note's position in its envelope, how it reaches the running turn, whether
#: it is offered or held, the note a held one waits behind, and why the turn cannot be
#: interrupted.
INBOX_STATE = "queued"
INBOX_DELIVERY_FIELDS = frozenset({"state", "node", "since"})
INBOX_DELIVERY_OPTIONAL = frozenset(
    {"deadline", "index", "mode", "stage", "behind_envelope", "cannot_interrupt"}
)
#: The JSON types of that delivery's fields besides its one `state`, as the schema declares
#: them in its `InboxDelivery`, which states its one shape as a `oneOf` alternative rather than
#: as the plain object :data:`FIELD_TYPES` spells.
INBOX_DELIVERY_TYPES: dict[str, frozenset[str]] = {
    "node": frozenset({"string"}),
    "since": frozenset({"string"}),
    "deadline": frozenset({"string", "null"}),
    "index": frozenset({"integer", "null"}),
    "mode": frozenset({"NoteMode", "null"}),
    "stage": frozenset({"NoteStage", "null"}),
    "behind_envelope": frozenset({"string", "null"}),
    "cannot_interrupt": frozenset({"string", "null"}),
}
#: How a note waiting in an inbox reaches its receiver's running turn, and where it is.
NOTE_MODES = frozenset({"live", "turn-end"})
NOTE_STAGES = frozenset({"offered", "held"})
#: The fields every note that has left its inbox carries.
ANSWERED_NOTE_FIELDS = frozenset(FIELD_TYPES["AnsweredNote"]) - OPTIONAL_FIELDS["AnsweredNote"]


class Unreadable(ValueError):
    """The answer is not the engine's reading of the run, and says why."""


class Decision(StrEnum):
    """What a reader does with a run, decided from its reading."""

    ENDED = "ended"
    DRIVEN = "driven"
    PAUSED = "paused"
    CRASHED = "crashed"


@dataclass(frozen=True)
class Decided:
    """One decision, and the detail a reader's message names."""

    decision: Decision
    detail: str

    def line(self) -> str:
        return f"{self.decision} {self.detail}".rstrip()


def _is(value: object, types: frozenset[str]) -> bool:
    """Whether ``value`` is one of the scalar JSON ``types`` a field is declared as."""
    held = {
        "string": isinstance(value, str),
        "boolean": isinstance(value, bool),
        "null": value is None,
        "object": isinstance(value, dict),
        "integer": isinstance(value, int) and not isinstance(value, bool) and value >= 0,
    }
    return any(held[each] for each in types)


def _item(declared: frozenset[str]) -> frozenset[str]:
    """The item types of an array field declared as ``array[<item>]``."""
    return frozenset(each.removeprefix("array[").removesuffix("]") for each in declared)


def _object(
    value: object, fields: frozenset[str], what: str, optional: frozenset[str] = frozenset()
) -> dict[str, object]:
    if not isinstance(value, dict) or not fields <= set(value) <= fields | optional:
        carried = ", ".join(sorted(fields))
        also = f" and at most {', '.join(sorted(optional))}" if optional else ""
        raise Unreadable(f"{what} does not carry exactly {carried}{also}")
    return {str(key): held for key, held in value.items()}


def _word(value: object, allowed: frozenset[str], what: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise Unreadable(f"{what} is {json.dumps(value)}, which is not one the engine publishes")
    return value


def _ending(value: object) -> None:
    ending = _object(value, ENDING_FIELDS, "its ending")
    _word(ending["kind"], ENDING_KINDS, "its ending kind")
    nodes = ending["nodes"]
    if not isinstance(nodes, list):
        raise Unreadable("its ending's nodes are not a list")
    for listed in nodes:
        node = _object(listed, NODE_FIELDS, "a node of its ending")
        if not _is(node["id"], FIELD_TYPES["EndedNode"]["id"]):
            raise Unreadable("a node of its ending has an id that is not a string")
        _word(node["status"], NODE_STATUSES, "the status of a node of its ending")
        if not _is(node["outcome"], FIELD_TYPES["EndedNode"]["outcome"]):
            raise Unreadable("a node of its ending has an outcome that is not a string")


def _nodes(value: object) -> None:
    """Check every node of the run's graph, which decides nothing but is the engine's own."""
    if not isinstance(value, list):
        raise Unreadable("its nodes are not a list")
    types = FIELD_TYPES["ReadingNode"]
    for listed in value:
        node = _object(listed, READING_NODE_FIELDS, "a node", OPTIONAL_FIELDS["ReadingNode"])
        _word(node["status"], READING_NODE_STATUSES, "the status of a node")
        for field in ("id", "outcome", "detail"):
            if not _is(node[field], types[field]):
                raise Unreadable(
                    f"a node has a {field} that is not {' or '.join(sorted(types[field]))}"
                )
        if not isinstance(node.get("awaiting"), list | None):
            raise Unreadable("a node awaits releases that are not a list")
        if not isinstance(node.get("provenance"), dict | None):
            raise Unreadable("a node's provenance is not an object")
        changed = node.get("changed_dependencies", [])
        items = _item(types["changed_dependencies"])
        if not isinstance(changed, list) or not all(_is(each, items) for each in changed):
            raise Unreadable("a node's changed dependencies are not a list of node ids")
        if not _is(node.get("domain"), types["domain"]):
            raise Unreadable("a node's confidentiality domain is not a string or null")


def _unanswered(value: object) -> None:
    """Check the envelopes the run claimed and has not answered, which decide nothing."""
    if not isinstance(value, list):
        raise Unreadable("its unanswered envelopes are not a list")
    for listed in value:
        envelope = _object(
            listed,
            UNANSWERED_FIELDS,
            "an unanswered envelope",
            OPTIONAL_FIELDS["UnansweredEnvelope"],
        )
        if not _is(envelope["envelope"], FIELD_TYPES["UnansweredEnvelope"]["envelope"]):
            raise Unreadable("an unanswered envelope has an id that is not a string")
        delivery = envelope.get("delivery")
        if delivery is not None and not isinstance(delivery, dict):
            raise Unreadable("an unanswered envelope's delivery is not an object")


def _inbox(value: object) -> None:
    """Check the live notes waiting in receivers' inboxes, which decide nothing."""
    if not isinstance(value, list):
        raise Unreadable("its inbox is not a list")
    for listed in value:
        note = _object(listed, INBOX_FIELDS, "a note in its inbox")
        if not _is(note["envelope"], FIELD_TYPES["InboxNote"]["envelope"]):
            raise Unreadable("a note in its inbox has an envelope id that is not a string")
        delivery = _object(
            note["delivery"],
            INBOX_DELIVERY_FIELDS,
            "a note in its inbox's delivery",
            INBOX_DELIVERY_OPTIONAL,
        )
        if delivery["state"] != INBOX_STATE:
            raise Unreadable(
                f"a note in its inbox is {json.dumps(delivery['state'])}, not {INBOX_STATE}"
            )
        if not all(
            _is(delivery[field], INBOX_DELIVERY_TYPES[field]) for field in ("node", "since")
        ):
            raise Unreadable("a note in its inbox names its node or its time as no string")
        if not _is(delivery.get("deadline"), INBOX_DELIVERY_TYPES["deadline"]):
            raise Unreadable("a note in its inbox has a deadline that is not a string")
        if not _is(note["waited_seconds"], FIELD_TYPES["InboxNote"]["waited_seconds"]):
            raise Unreadable("a note in its inbox has waited no whole number of seconds")
        _offer(delivery)


def _offer(delivery: dict[str, object]) -> None:
    """Check how an inbox note is offered to its receiver's turn, where the driver wrote it."""
    for field in ("index", "behind_envelope", "cannot_interrupt"):
        if not _is(delivery.get(field), INBOX_DELIVERY_TYPES[field]):
            raise Unreadable(
                f"a note in its inbox has a {field} that is not "
                f"{' or '.join(sorted(INBOX_DELIVERY_TYPES[field]))}"
            )
    for field, words in (("mode", NOTE_MODES), ("stage", NOTE_STAGES)):
        if delivery.get(field) is not None:
            _word(delivery[field], words, f"a note in its inbox's {field}")


def _answered(value: object) -> None:
    """Check the notes that have left their inbox, which decide nothing."""
    if not isinstance(value, list):
        raise Unreadable("its answered notes are not a list")
    types = FIELD_TYPES["AnsweredNote"]
    for listed in value:
        note = _object(
            listed, ANSWERED_NOTE_FIELDS, "an answered note", OPTIONAL_FIELDS["AnsweredNote"]
        )
        for field in ("envelope", "index", "node", "answer"):
            if not _is(note[field], types[field]):
                raise Unreadable(
                    f"an answered note has a {field} that is not "
                    f"{' or '.join(sorted(types[field]))}"
                )
        if not _is(note.get("undelivered"), types["undelivered"]):
            raise Unreadable("an answered note's undelivered reason is not a string")


def _labelled(reading: dict[str, object]) -> None:
    """Check the run's labels, its group and its public id, which decide nothing."""
    labels = reading["labels"]
    if not isinstance(labels, dict) or not all(isinstance(each, str) for each in labels.values()):
        raise Unreadable("its labels are not an object of strings")
    if not _is(reading["group"], FIELD_TYPES["RunReading"]["group"]):
        raise Unreadable("its group is neither a string nor null")
    if not _is(reading["public_id"], FIELD_TYPES["RunReading"]["public_id"]):
        raise Unreadable("its public id is not a string")


def _waiting(value: object) -> str:
    """What a pause names as waiting, as the recipe's message says it."""
    paused = _object(value, PAUSE_FIELDS, "its pause")
    actions = paused["human_actions"]
    items = _item(FIELD_TYPES["Paused"]["human_actions"])
    if not isinstance(actions, list) or not all(_is(each, items) for each in actions):
        raise Unreadable("its pause's human actions are not a list of node ids")
    if not _is(paused["blocking_surface"], FIELD_TYPES["Paused"]["blocking_surface"]):
        raise Unreadable("its pause's blocking_surface is not true or false")
    waiting = [f"human action {json.dumps(each)} is waiting" for each in actions]
    if paused["blocking_surface"]:
        waiting.append("a blocking surface is waiting")
    if not waiting:
        raise Unreadable("its pause names nothing waiting")
    return "; ".join(waiting)


def _checked(answer: str, run: RunId) -> dict[str, object]:
    """The engine's ``answer`` about ``run``, every field it carries held to the document."""
    try:
        parsed: object = json.loads(answer)
    except ValueError as error:
        raise Unreadable("the answer is not one JSON document") from error
    reading = _object(parsed, READING_FIELDS, "the reading", OPTIONAL_FIELDS["RunReading"])
    version = reading["schema_version"]
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise Unreadable(f"it is schema {json.dumps(version)}, not {SCHEMA_VERSION}")
    if reading["run_id"] != run:
        raise Unreadable(f"it reads run {json.dumps(reading['run_id'])}, not {run}")
    _labelled(reading)
    if not reading["public_id"]:
        raise Unreadable("its public id is empty")
    _word(reading["word"], WORDS, "its word")
    _word(reading["liveness"], LIVENESS, "its liveness")
    if not _is(reading["driven"], FIELD_TYPES["RunReading"]["driven"]):
        raise Unreadable("its driven field is not true or false")
    _nodes(reading["nodes"])
    if "unanswered" in reading:
        _unanswered(reading["unanswered"])
    if "inbox" in reading:
        _inbox(reading["inbox"])
    if "answered_notes" in reading:
        _answered(reading["answered_notes"])
    ending, paused = reading["ending"], reading["paused"]
    if ending is not None:
        _ending(ending)
    if paused is not None:
        _waiting(paused)
    if ending is not None and paused is not None:
        raise Unreadable("it reads both ended and paused")
    if reading["driven"] and ending is not None:
        raise Unreadable("it reads driven and yet ended")
    return reading


def decide(answer: str, run: RunId) -> Decided:
    """Decide what a reader does with ``run`` from the engine's ``answer`` about it."""
    reading = _checked(answer, run)
    word = str(reading["word"])
    driven = reading["driven"]
    ending, paused = reading["ending"], reading["paused"]
    waiting = None if paused is None else _waiting(paused)
    if ending is not None:
        return Decided(Decision.ENDED, "")
    if waiting is not None:
        return Decided(Decision.PAUSED, waiting)
    if driven:
        return Decided(Decision.DRIVEN, word)
    return Decided(Decision.CRASHED, word)
