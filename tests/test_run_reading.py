"""`orchestrator/run_reading.py`: what a reader decides from the engine's reading of a run.

The decisions are driven end to end over run roots the installed engine leaves by
`tests/e2e/launch_monitor_observer/test_reparent_waiting_human_adopted_e2e.py`; this module
holds every refusal the reader makes to an answer the engine would not give, and — marked
`reads_checkouts` — holds the reader's restated vocabulary to the schema the pinned engine
publishes.
"""

from __future__ import annotations

import json
from typing import NamedTuple

import jsonschema
import pytest
from test_engine_contracts import ONEPIPELINE_SCHEMAS, _source

from orchestrator import run_reading
from orchestrator.run_reading import RunId, Unreadable, decide

RUN = RunId("run-1")

#: A reading of `RUN` the engine would print for a run that ended `failed`.
ENDED = {
    "labels": {"onepipeline.project": "plans:1"},
    "group": "plans:1",
    "schema_version": 5,
    "run_id": RUN,
    "public_id": "run-0123456789ab",
    "word": "ENDED failed",
    "liveness": "DRIVER DEAD",
    "driven": False,
    "ending": {"kind": "failed", "nodes": [{"id": "a", "status": "failed", "outcome": None}]},
    "paused": None,
    "nodes": [
        {
            "id": "a",
            "status": "failed",
            "outcome": "checks-failed",
            "detail": "red",
            "provenance": {"settled": "run", "run": RUN},
            "changed_dependencies": ["b"],
        },
        {
            "id": "b",
            "status": "complete-but-held",
            "outcome": "held-for-release",
            "detail": None,
            "awaiting": [],
        },
    ],
}
#: The same run read while driven, paused on a human node and a question, and crashed. A
#: paused run may also read driven, its retained driver waiting on the decision.
DRIVEN = ENDED | {"word": "ACTIVE", "liveness": "ACTIVE", "driven": True, "ending": None}
PAUSED = ENDED | {
    "word": "PAUSED",
    "ending": None,
    "paused": {"human_actions": ["gate"], "blocking_surface": True},
}
CRASHED = ENDED | {"word": "DRIVER DEAD", "ending": None}
#: A live note's delivery as the engine prints it while the note waits in an inbox.
QUEUED = {"state": "queued", "node": "a", "since": "2026-10-23T00:00:00Z", "deadline": None}


def _read(reading: object) -> run_reading.Decided:
    return decide(json.dumps(reading), RUN)


@pytest.mark.parametrize(
    ("reading", "line"),
    [
        (ENDED, "ended"),
        (ENDED | {"ending": {"kind": "complete", "nodes": []}, "word": "SETTLED"}, "ended"),
        (
            ENDED
            | {
                "ending": {
                    "kind": "stopped",
                    "nodes": [{"id": "a", "status": "waiting", "outcome": "x"}],
                }
            },
            "ended",
        ),
        (DRIVEN, "driven ACTIVE"),
        (PAUSED, 'paused human action "gate" is waiting; a blocking surface is waiting'),
        (
            PAUSED | {"paused": {"human_actions": [], "blocking_surface": True}},
            "paused a blocking surface is waiting",
        ),
        (
            PAUSED | {"liveness": "ACTIVE", "driven": True},
            'paused human action "gate" is waiting; a blocking surface is waiting',
        ),
        (CRASHED, "crashed DRIVER DEAD"),
        (
            DRIVEN
            | {
                "unanswered": [
                    {"envelope": "7"},
                    {
                        "envelope": "8",
                        "delivery": {"state": "delivering", "node": "a", "since": "x"},
                    },
                    {"envelope": "9", "delivery": None},
                ],
                "inbox": [
                    {
                        "envelope": "10",
                        "delivery": {"state": "queued", "node": "a", "since": "x"},
                        "waited_seconds": 0,
                    },
                    {
                        "envelope": "11",
                        "delivery": {
                            "state": "queued",
                            "node": "a",
                            "since": "x",
                            "deadline": None,
                        },
                        "waited_seconds": 42,
                    },
                    {
                        "envelope": "12",
                        "delivery": QUEUED
                        | {
                            "index": 0,
                            "mode": "live",
                            "stage": "held",
                            "behind_envelope": "11",
                            "cannot_interrupt": "turn control unavailable",
                        },
                        "waited_seconds": 3,
                    },
                    {
                        "envelope": "13",
                        "delivery": QUEUED
                        | {
                            "index": None,
                            "mode": "turn-end",
                            "stage": "offered",
                            "behind_envelope": None,
                            "cannot_interrupt": None,
                        },
                        "waited_seconds": 1,
                    },
                ],
                "answered_notes": [
                    {"envelope": "9", "index": 0, "node": "a", "answer": "taken by turn 2"},
                    {
                        "envelope": "9",
                        "index": 1,
                        "node": "a",
                        "answer": "carried to the next dispatch",
                        "undelivered": "the turn had ended",
                    },
                    {
                        "envelope": "8",
                        "index": 0,
                        "node": "a",
                        "answer": "withdrawn",
                        "undelivered": None,
                    },
                ],
            },
            "driven ACTIVE",
        ),
        (CRASHED | {"group": None, "labels": {}}, "crashed DRIVER DEAD"),
    ],
    ids=[
        "failed",
        "complete",
        "stopped",
        "driven",
        "paused",
        "surface-only",
        "paused-with-its-retained-driver-waiting",
        "crashed",
        "driven-with-unanswered-envelopes-an-inbox-and-answered-notes",
        "ungrouped",
    ],
)
def test_each_reading_the_engine_gives_is_decided(reading: object, line: str) -> None:
    assert _read(reading).line() == line


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        ("", "the answer is not one JSON document"),
        ("[]", "the reading does not carry exactly"),
        (json.dumps(ENDED | {"extra": 1}), "the reading does not carry exactly"),
        (json.dumps(ENDED | {"schema_version": 1}), "it is schema 1, not 5"),
        (json.dumps(ENDED | {"labels": {"a": 1}}), "its labels are not an object of strings"),
        (json.dumps(ENDED | {"labels": []}), "its labels are not an object of strings"),
        (json.dumps(ENDED | {"group": 3}), "its group is neither a string nor null"),
        (json.dumps(ENDED | {"public_id": None}), "its public id is not a string"),
        (json.dumps(ENDED | {"public_id": ""}), "its public id is empty"),
        (json.dumps(DRIVEN | {"inbox": {}}), "its inbox is not a list"),
        (
            json.dumps(DRIVEN | {"inbox": [{"envelope": "7"}]}),
            "a note in its inbox does not carry exactly delivery, envelope, waited_seconds",
        ),
        (
            json.dumps(
                DRIVEN
                | {
                    "inbox": [
                        {
                            "envelope": 7,
                            "delivery": {"state": "queued", "node": "a", "since": "x"},
                            "waited_seconds": 0,
                        }
                    ]
                }
            ),
            "a note in its inbox has an envelope id that is not a string",
        ),
        (
            json.dumps(
                DRIVEN | {"inbox": [{"envelope": "7", "delivery": "queued", "waited_seconds": 0}]}
            ),
            "a note in its inbox's delivery does not carry exactly node, since, state",
        ),
        (
            json.dumps(
                DRIVEN | {"inbox": [{"envelope": "7", "delivery": {}, "waited_seconds": 0}]}
            ),
            "a note in its inbox's delivery does not carry exactly node, since, state",
        ),
        (
            json.dumps(
                DRIVEN
                | {
                    "inbox": [
                        {
                            "envelope": "7",
                            "delivery": {"state": "delivering", "node": "a", "since": "x"},
                            "waited_seconds": 0,
                        }
                    ]
                }
            ),
            'a note in its inbox is "delivering", not queued',
        ),
        (
            json.dumps(
                DRIVEN
                | {
                    "inbox": [
                        {
                            "envelope": "7",
                            "delivery": {"state": "queued", "node": 1, "since": "x"},
                            "waited_seconds": 0,
                        }
                    ]
                }
            ),
            "a note in its inbox names its node or its time as no string",
        ),
        (
            json.dumps(
                DRIVEN
                | {
                    "inbox": [
                        {
                            "envelope": "7",
                            "delivery": {
                                "state": "queued",
                                "node": "a",
                                "since": "x",
                                "deadline": 5,
                            },
                            "waited_seconds": 0,
                        }
                    ]
                }
            ),
            "a note in its inbox has a deadline that is not a string",
        ),
        *(
            (
                json.dumps(
                    DRIVEN
                    | {"inbox": [{"envelope": "7", "delivery": QUEUED, "waited_seconds": waited}]}
                ),
                "a note in its inbox has waited no whole number of seconds",
            )
            for waited in ("3", -1, True, None)
        ),
        *(
            (
                json.dumps(
                    DRIVEN
                    | {
                        "inbox": [
                            {"envelope": "7", "delivery": QUEUED | offer, "waited_seconds": 0}
                        ]
                    }
                ),
                said,
            )
            for offer, said in (
                ({"index": "0"}, "a note in its inbox has a index that is not integer or null"),
                (
                    {"behind_envelope": 11},
                    "a note in its inbox has a behind_envelope that is not null or string",
                ),
                (
                    {"cannot_interrupt": False},
                    "a note in its inbox has a cannot_interrupt that is not null or string",
                ),
                ({"mode": "now"}, 'a note in its inbox\'s mode is "now", which is not one'),
                ({"stage": "sent"}, 'a note in its inbox\'s stage is "sent", which is not one'),
            )
        ),
        (
            json.dumps(
                DRIVEN
                | {
                    "inbox": [
                        {"envelope": "7", "delivery": QUEUED | {"via": "x"}, "waited_seconds": 0}
                    ]
                }
            ),
            "a note in its inbox's delivery does not carry exactly node, since, state and at most",
        ),
        (json.dumps(DRIVEN | {"answered_notes": {}}), "its answered notes are not a list"),
        (
            json.dumps(
                DRIVEN | {"answered_notes": [{"envelope": "7", "node": "a", "answer": "x"}]}
            ),
            "an answered note does not carry exactly answer, envelope, index, node and at most "
            "undelivered",
        ),
        *(
            (
                json.dumps(
                    DRIVEN
                    | {
                        "answered_notes": [
                            {"envelope": "7", "index": 0, "node": "a", "answer": "x"} | broken
                        ]
                    }
                ),
                said,
            )
            for broken, said in (
                ({"envelope": 7}, "an answered note has a envelope that is not string"),
                ({"index": -1}, "an answered note has a index that is not integer"),
                ({"node": None}, "an answered note has a node that is not string"),
                ({"answer": ["x"]}, "an answered note has a answer that is not string"),
                ({"undelivered": 1}, "an answered note's undelivered reason is not a string"),
            )
        ),
        (json.dumps(DRIVEN | {"unanswered": {}}), "its unanswered envelopes are not a list"),
        (
            json.dumps(DRIVEN | {"unanswered": [{"delivery": None}]}),
            "an unanswered envelope does not carry exactly envelope and at most delivery",
        ),
        (
            json.dumps(DRIVEN | {"unanswered": [{"envelope": 7}]}),
            "an unanswered envelope has an id that is not a string",
        ),
        (
            json.dumps(DRIVEN | {"unanswered": [{"envelope": "7", "delivery": "held"}]}),
            "an unanswered envelope's delivery is not an object",
        ),
        (json.dumps(ENDED | {"schema_version": True}), "it is schema true, not 5"),
        (json.dumps(ENDED | {"run_id": "run-2"}), 'it reads run "run-2", not run-1'),
        (json.dumps(ENDED | {"word": ["SETTLED"]}), 'its word is ["SETTLED"], which'),
        (json.dumps(ENDED | {"liveness": "GONE"}), 'its liveness is "GONE", which'),
        (json.dumps(ENDED | {"driven": 0}), "its driven field is not true or false"),
        (json.dumps(ENDED | {"ending": {"kind": "failed"}}), "its ending does not carry"),
        (
            json.dumps(ENDED | {"ending": {"kind": "crashed", "nodes": []}}),
            'its ending kind is "crashed", which',
        ),
        (json.dumps(ENDED | {"ending": {"kind": "failed", "nodes": {}}}), "nodes are not a list"),
        (
            json.dumps(ENDED | {"ending": {"kind": "failed", "nodes": [{"id": "a"}]}}),
            "a node of its ending does not carry exactly",
        ),
        (
            json.dumps(
                ENDED
                | {
                    "ending": {
                        "kind": "failed",
                        "nodes": [{"id": 1, "status": "failed", "outcome": None}],
                    }
                }
            ),
            "has an id that is not a string",
        ),
        (
            json.dumps(
                ENDED
                | {
                    "ending": {
                        "kind": "failed",
                        "nodes": [{"id": "a", "status": "done", "outcome": None}],
                    }
                }
            ),
            'the status of a node of its ending is "done", which',
        ),
        (
            json.dumps(
                ENDED
                | {
                    "ending": {
                        "kind": "failed",
                        "nodes": [{"id": "a", "status": "failed", "outcome": 3}],
                    }
                }
            ),
            "has an outcome that is not a string",
        ),
        (json.dumps(PAUSED | {"paused": {"human_actions": "gate"}}), "its pause does not carry"),
        (
            json.dumps(PAUSED | {"paused": {"human_actions": [1], "blocking_surface": False}}),
            "human actions are not a list of node ids",
        ),
        (
            json.dumps(PAUSED | {"paused": {"human_actions": [], "blocking_surface": "yes"}}),
            "blocking_surface is not true or false",
        ),
        (
            json.dumps(PAUSED | {"paused": {"human_actions": [], "blocking_surface": False}}),
            "its pause names nothing waiting",
        ),
        (json.dumps(ENDED | {"nodes": {}}), "its nodes are not a list"),
        (
            json.dumps(ENDED | {"nodes": [{"id": "a", "status": "done", "outcome": None}]}),
            "a node does not carry exactly",
        ),
        (
            json.dumps(
                ENDED | {"nodes": [{"id": "a", "status": "lost", "outcome": None, "detail": None}]}
            ),
            'the status of a node is "lost", which',
        ),
        (
            json.dumps(
                ENDED | {"nodes": [{"id": "a", "status": "done", "outcome": None, "detail": 3}]}
            ),
            "a node has a detail that is not null or string",
        ),
        (
            json.dumps(
                ENDED
                | {
                    "nodes": [
                        {
                            "id": "a",
                            "status": "done",
                            "outcome": None,
                            "detail": None,
                            "awaiting": "x",
                        }
                    ]
                }
            ),
            "a node awaits releases that are not a list",
        ),
        (
            json.dumps(
                ENDED
                | {
                    "nodes": [
                        {
                            "id": "a",
                            "status": "done",
                            "outcome": None,
                            "detail": None,
                            "provenance": "run",
                        }
                    ]
                }
            ),
            "a node's provenance is not an object",
        ),
        (
            json.dumps(
                ENDED
                | {
                    "nodes": [
                        {
                            "id": "a",
                            "status": "done",
                            "outcome": None,
                            "detail": None,
                            "changed_dependencies": [3],
                        }
                    ]
                }
            ),
            "a node's changed dependencies are not a list of node ids",
        ),
        (
            json.dumps(
                ENDED
                | {
                    "nodes": [
                        {
                            "id": "a",
                            "status": "done",
                            "outcome": None,
                            "detail": None,
                            "changed_dependencies": "b",
                        }
                    ]
                }
            ),
            "a node's changed dependencies are not a list of node ids",
        ),
        (
            json.dumps(
                ENDED
                | {
                    "nodes": [
                        {
                            "id": "a",
                            "status": "done",
                            "outcome": None,
                            "detail": None,
                            "domain": ["phi"],
                        }
                    ]
                }
            ),
            "a node's confidentiality domain is not a string or null",
        ),
        (json.dumps(ENDED | {"paused": PAUSED["paused"]}), "it reads both ended and paused"),
        (json.dumps(ENDED | {"driven": True}), "it reads driven and yet ended"),
    ],
)
def test_an_answer_that_is_not_the_engines_reading_is_unreadable(answer: str, said: str) -> None:
    with pytest.raises(Unreadable, match=None) as refused:
        decide(answer, RUN)

    assert said in str(refused.value)


# llmlint: ignore-block[shell_test_tiers_stay_split, test_tiers_split_by_project_not_by_marker] This
# module's project, the root `orchestrator`, splits its tiers by pytest marker over the keys of its
# four targets. The subject of the tests below is the engine's registered checkout, read at the
# pinned tag the way `tests/test_engine_contracts.py` reads it, which lives outside this workspace
# and so outside every one of those keys — hence `reads_checkouts`, the uncached tier, where a memo
# cannot replay a green across the pin bump these exist to catch.
#: The published document, at the release `config/onepipeline.version` pins.
def _schema() -> dict[str, object]:
    document: object = json.loads(_source(ONEPIPELINE_SCHEMAS, "run-reading.schema.json"))
    assert isinstance(document, dict)
    return document


def _definition(schema: dict[str, object], name: str) -> dict[str, object]:
    definitions = schema["$defs"]
    assert isinstance(definitions, dict)
    found = definitions[name]
    assert isinstance(found, dict)
    return found


def _enum(definition: dict[str, object], field: str) -> frozenset[str]:
    properties = definition["properties"]
    assert isinstance(properties, dict)
    return frozenset(properties[field]["enum"])


@pytest.mark.reads_checkouts
def test_the_vocabulary_the_reader_restates_is_the_published_schemas() -> None:
    """Each set the reader checks against is the schema's own, at the pinned engine's tag.

    The reader restates the document because the schema is not shipped in the wheel this
    host installs; this is what makes the restatement a copy with a drift gate rather than
    a second source.
    """
    schema = _schema()
    ending = _definition(schema, "Ending")
    node = _definition(schema, "EndedNode")
    paused = _definition(schema, "Paused")
    properties = schema["properties"]
    assert isinstance(properties, dict)

    assert frozenset(schema["required"]) == run_reading.READING_FIELDS
    assert (
        frozenset(properties)
        == run_reading.READING_FIELDS | run_reading.OPTIONAL_FIELDS["RunReading"]
    )
    for name, optional in run_reading.OPTIONAL_FIELDS.items():
        declared = schema if name == "RunReading" else _definition(schema, name)
        assert frozenset(declared["properties"]) - frozenset(declared["required"]) == optional, name
    assert properties["schema_version"]["const"] == run_reading.SCHEMA_VERSION
    assert _enum(schema, "word") == run_reading.WORDS
    assert _enum(schema, "liveness") == run_reading.LIVENESS
    assert frozenset(ending["required"]) == run_reading.ENDING_FIELDS
    assert frozenset(node["required"]) == run_reading.NODE_FIELDS
    assert _enum(node, "status") == run_reading.NODE_STATUSES
    assert _enum(_definition(schema, "ReadingNode"), "status") == run_reading.READING_NODE_STATUSES
    assert frozenset(paused["required"]) == run_reading.PAUSE_FIELDS
    kind = _definition(schema, "EndingKind")
    named = kind.get("enum") or [one["const"] for one in kind["oneOf"]]
    assert frozenset(named) == run_reading.ENDING_KINDS


def _types(field: dict[str, object]) -> frozenset[str]:
    """A schema field's types, spelled as `run_reading.FIELD_TYPES` spells them."""
    match field:
        case {"$ref": str(reference)}:
            return frozenset({reference.rsplit("/", 1)[-1]})
        case {"anyOf": list(alternatives)}:
            return frozenset().union(*(_types(each) for each in alternatives))
        case {"type": "array", "items": dict(items)}:
            (item,) = _types(items)
            return frozenset({f"array[{item}]"})
        case {"type": "object", "additionalProperties": {"type": "string"}}:
            return frozenset({"object"})
        case {"type": str(declared)}:
            return frozenset({declared})
        case {"type": list(declared)}:
            return frozenset(str(each) for each in declared)
        case _:
            raise AssertionError(f"a schema field of no shape the reader spells: {field}")


@pytest.mark.reads_checkouts
def test_the_inbox_delivery_the_reader_checks_is_the_published_schemas() -> None:
    """The one shape an inbox note's delivery has: its fields, which are required, and its state."""
    (shape,) = _definition(_schema(), "InboxDelivery")["oneOf"]
    assert frozenset(shape["required"]) == run_reading.INBOX_DELIVERY_FIELDS
    assert frozenset(shape["properties"]) == (
        run_reading.INBOX_DELIVERY_FIELDS | run_reading.INBOX_DELIVERY_OPTIONAL
    )
    assert shape["properties"]["state"]["const"] == run_reading.INBOX_STATE
    typed = {field: _types(declared) for field, declared in shape["properties"].items()}
    assert {field: typed[field] for field in run_reading.INBOX_DELIVERY_TYPES} == (
        run_reading.INBOX_DELIVERY_TYPES
    )
    assert frozenset(run_reading.INBOX_DELIVERY_TYPES) == frozenset(typed) - {"state"}
    for name, words in (
        ("NoteMode", run_reading.NOTE_MODES),
        ("NoteStage", run_reading.NOTE_STAGES),
    ):
        named = _definition(_schema(), name)["oneOf"]
        assert isinstance(named, list)
        assert frozenset(one["const"] for one in named) == words, name


@pytest.mark.reads_checkouts
def test_the_field_types_the_reader_checks_are_the_published_schemas() -> None:
    """Each field the reader type-checks has the types the schema declares, and no other."""
    schema = _schema()
    objects = {"RunReading": schema} | {
        name: _definition(schema, name) for name in run_reading.FIELD_TYPES if name != "RunReading"
    }
    for name, fields in run_reading.FIELD_TYPES.items():
        properties = objects[name]["properties"]
        assert isinstance(properties, dict)
        published = {field: _types(declared) for field, declared in properties.items()}
        assert published == fields, name


@pytest.mark.reads_checkouts
@pytest.mark.parametrize("reading", [ENDED, DRIVEN, PAUSED, CRASHED])
def test_every_reading_the_reader_decides_on_is_one_the_schema_admits(reading: object) -> None:
    """Nothing the reader acts on is a document the engine's schema would refuse."""
    _read(reading)
    jsonschema.validate(reading, _schema())


# llmlint: ignore-end[shell_test_tiers_stay_split, test_tiers_split_by_project_not_by_marker]


class WordPassage(NamedTuple):
    """One passage of prose that enumerates the run's words."""

    #: The document, relative to the repository root.
    document: str
    #: The text the passage starts at.
    opens: str
    #: The text it stops before.
    closes: str


#: Each passage of this repository's prose that enumerates the run's words, and where it
#: starts and stops. Read so each restatement is held to the reader's words, which the gate
#: above holds to the engine's schema.
WORD_PASSAGES = (
    WordPassage("AGENTS.md", "**The word a view", "unrelated to a node you parked with `cancel`."),
    WordPassage(
        "docs/telemetry.md", "The word printed for the run puts its ending first", "(`just status"
    ),
)
