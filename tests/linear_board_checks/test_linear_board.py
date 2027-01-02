"""The installed CLI writes and reads the loopback Linear service."""

from __future__ import annotations

import base64
import copy
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

import onetaskgraph_user_layer
import plan_root_variable
import plan_store_client
import pytest
from linear_board import MEASURED_REWRITES, Rewrite, linear_board, linear_stored
from published_tools import ONETASKGRAPH_BIN

from orchestrator.root import REPO_ROOT


def test_each_documented_rewrite() -> None:
    for rule in MEASURED_REWRITES:
        assert linear_stored(rule.written, MEASURED_REWRITES) == rule.stored, rule.name
        assert linear_stored(rule.stored, MEASURED_REWRITES) == rule.stored, rule.name
        if not rule.block:
            assert linear_stored(f"`{rule.written}`", MEASURED_REWRITES) == f"`{rule.written}`"
        fenced = f"```md\n{rule.written}\n```"
        assert linear_stored(fenced, MEASURED_REWRITES) == fenced
    protected = "```md\n- [x] ~ _y_ example.com\n```\n`[x] example.com`"
    assert linear_stored(protected, MEASURED_REWRITES) == protected
    inline = (
        "`code`- inline\n[link](https://example.com)- inline\n`code`--> inline\ntext | --- | prose"
    )
    assert linear_stored(inline, MEASURED_REWRITES) == inline


#: A long form holding every measured construct, in the order a design document holds them.
EVERY_CONSTRUCT = (
    "## Heading\n- first\n3. lazy continuation\n- next\n\n"
    "Paragraph.\n- another\n\n"
    "See `code span\nwraps` and **bold text\nnext line** at example.com [x] ~5 _y_.\n\n"
    "Run it:\n\n    code\n    more\n\n"
    "- a list item\n\n  - nested item\n\n"
    "```sh\n- [x] **not\nbold** `kept\n```\n\n"
    "| Column |\n| --- |\n| value |\n"
)
#: The collapsed metadata block onetaskgraph 0.14.19 writes, in the bytes its
#: `docs/metadata.md` ("Linear's slot, settled") states.
BLOCK = '+++ onetaskgraph metadata\n\n`{"onetaskgraph.origin":"authoring:wire"}`\n\n+++'
#: The one-line comment slot earlier releases wrote, which seeded fixtures still hold.
LEGACY_SLOT = '<!-- onetaskgraph.metadata `{"onetaskgraph.origin":"authoring:wire"}` -->'


@pytest.mark.parametrize("slot", [BLOCK, LEGACY_SLOT], ids=["block", "legacy"])
@pytest.mark.parametrize(
    "written", [rule.written for rule in MEASURED_REWRITES] + [EVERY_CONSTRUCT, "Plain prose."]
)
def test_what_the_wire_stored_is_kept_byte_for_byte_beneath_a_slot(written: str, slot: str) -> None:
    """Linear holds its own stored content stable, as the spike measured on every probe.

    A stored form written again is stored as it is, and so is one with the metadata block
    or the legacy slot after it, but for the one change the spike found there: a stored form
    ending in a table row keeps a single line break before it rather than a blank line.
    """
    stored = linear_stored(written, MEASURED_REWRITES)
    assert linear_stored(stored, MEASURED_REWRITES) == stored
    answered = linear_stored(stored + "\n\n" + slot, MEASURED_REWRITES)
    separator = "\n" if re.search(r"^\|[^\n]+\|\n\Z", stored, re.M) else "\n\n"
    assert answered == stored + separator + slot
    assert linear_stored(answered, MEASURED_REWRITES) == answered


@pytest.mark.parametrize("slot", [BLOCK, LEGACY_SLOT], ids=["block", "legacy"])
def test_a_table_ending_long_form_keeps_one_line_break_before_its_slot(slot: str) -> None:
    """The spike's `pipe-table` write-back: S kept, its `\\n\\n` separator stored as `\\n`."""
    # llmlint: ignore[contracts_have_one_source_or_a_drift_gate] The bytes session 3 of the spike recorded raw for `pipe-table`, held as the measurement this wire reproduces.  # noqa: E501
    stored = "| Column A | Column B |\n| -- | -- |\n| one | two |\n| three | four |\n"
    assert linear_stored(stored + "\n\n" + slot, MEASURED_REWRITES) == stored + "\n" + slot
    assert linear_stored(stored + "\n" + slot, MEASURED_REWRITES) == stored + "\n" + slot


@pytest.mark.parametrize(
    "description,metadata",
    [
        ("Body.\n\n" + BLOCK, {"onetaskgraph.origin": "authoring:wire"}),
        (
            "Body.\n\n+++ Fields\n\n* **Owner**: `nick`\n\n+++\n\n"
            '+++ onetaskgraph metadata\n\n`onetaskgraph.fields`\n\n`{"k":1}`\n\n+++',
            {"k": 1},
        ),
        ("Body.\n\n" + LEGACY_SLOT, {"onetaskgraph.origin": "authoring:wire"}),
        # A caller's own block with the same summary is content anywhere but last.
        (BLOCK + "\n\nMore of the body.", {}),
        ("Plain prose.", {}),
    ],
    ids=["block", "fields-section", "legacy", "block-not-last", "none"],
)
def test_the_wire_observes_metadata_in_the_block_and_the_legacy_slot(
    description: str, metadata: dict[str, object]
) -> None:
    """An item's observed metadata is read out of the collapsed block or the legacy slot."""
    with linear_board() as board:
        board.create_issue("seeded", "Seeded", description)
        [issue] = board.issues()
        assert issue["metadata"] == metadata
        assert issue["description"] == description


def test_the_wire_logs_what_each_request_read_wrote_and_rewrote() -> None:
    """A write names its item and whether it was stored as sent; a read names what it carried."""
    with linear_board() as board:

        def ask(query: str, variables: dict[str, object]) -> dict[str, object]:
            request = urllib.request.Request(
                board.endpoint,
                data=json.dumps({"query": query, "variables": variables}).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - loopback
                answered: dict[str, object] = json.load(response)["data"]
                return answered

        def created(content: str) -> str:
            answer = ask(
                "mutation DocumentCreate { documentCreate { success } }",
                {"input": {"title": content[:5], "content": content}},
            )["documentCreate"]
            assert isinstance(answer, dict)
            return str(answer["document"]["id"])

        rewritten = created("- one")
        kept = created("Plain prose.")
        ask(
            "mutation DocumentUpdate { documentUpdate { success } }",
            {"id": rewritten, "input": {"content": "* one\n\n" + BLOCK}},
        )
        ask("query Document { document { id } }", {"id": rewritten})
        ask("query Documents { documents { nodes { id } } }", {})
        logged = [
            (
                request["operation"],
                request["written"],
                request["rewritten"],
                request["read"],
                request["mutation"],
            )
            for request in board.requests()
        ]
    assert logged == [
        ("DocumentCreate", rewritten, True, [], True),
        ("DocumentCreate", kept, False, [], True),
        ("DocumentUpdate", rewritten, False, [], True),
        ("Document", None, False, [rewritten], False),
        ("Documents", None, False, sorted([rewritten, kept]), False),
    ]


def test_an_aliased_batch_is_answered_per_alias_and_a_refused_one_lands_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The batched documents onetaskgraph 0.14.12 sends Linear, as the wire answers them.

    The `i`th root field is aliased `a<i>` and its variables suffixed `_<i>`. Each alias is
    answered under its alias and logged as its own entry. A mutation document with one alias
    refused answers no data and an error whose `path` is that alias, and lands no alias of it.
    """
    created = (
        "mutation IssueCreate($input_0: IssueCreateInput!,$input_1: IssueCreateInput!)"
        "{ a0: issueCreate(input: $input_0) { success } a1: issueCreate(input: $input_1)"
        " { success } }"
    )
    monkeypatch.setenv(
        "XDG_CONFIG_HOME", str(onetaskgraph_user_layer.installed(tmp_path / "config"))
    )
    with linear_board() as board:
        board.environment(onetaskgraph_user_layer.ORGANIZATION_PLANS)

        def ask(query: str, variables: dict[str, object]) -> dict[str, Any]:
            request = urllib.request.Request(
                board.endpoint,
                data=json.dumps({"query": query, "variables": variables}).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - loopback
                answered: dict[str, Any] = json.load(response)
                return answered

        held = "5f2c7a10-0000-5000-8000-0000000000aa"
        landed = ask(
            created,
            {
                "input_0": {"id": held, "title": "first", "description": "- one"},
                "input_1": {"title": "second", "description": "Plain prose."},
            },
        )["data"]
        assert [landed["a0"]["issue"]["title"], landed["a1"]["issue"]["title"]] == [
            "first",
            "second",
        ]
        entries = board.requests()
        assert [(entry["alias"], entry["written"], entry["rewritten"]) for entry in entries] == [
            ("a0", held, True),
            ("a1", landed["a1"]["issue"]["id"], False),
        ]
        assert entries[0]["variables"] == {
            "input": {"id": held, "title": "first", "description": "- one"}
        }

        refused = ask(
            created,
            {"input_0": {"title": "third"}, "input_1": {"id": held, "title": "conflicting"}},
        )
        assert "data" not in refused
        (error,) = refused["errors"]
        assert error["path"] == ["a1"]
        assert error["message"] == "conflict on insert of Issue"
        assert sorted(issue["title"] for issue in board.issues()) == ["first", "second"]
        assert [entry["written"] for entry in board.requests()[len(entries) :]] == [None, None]


def test_a_document_thread_is_refused_and_its_approval_is_a_project_comment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Linear's refusal of a new thread on a document, quoted text or not, and the installed
    CLI's whole approval against it: recorded, approved again, read and undone on the project.

    Approving again adds a comment and leaves the earlier one as it was, the newest being the
    approval that counts, and an undo takes back every one."""
    source = onetaskgraph_user_layer.ORGANIZATION_PLANS
    layer = onetaskgraph_user_layer.example()
    layer["sources"] = {source: layer["sources"][source]}
    monkeypatch.setenv(
        "XDG_CONFIG_HOME", str(onetaskgraph_user_layer.installed(tmp_path / "config", layer))
    )
    with linear_board() as board:
        for key, value in board.environment(source).items():
            monkeypatch.setenv(key, value)

        def cli(*args: str, input: str | None = None, exits: tuple[int, ...] = (0,)) -> Any:
            result = subprocess.run(
                [str(ONETASKGRAPH_BIN), "--json", *args, "--no-interactive"],
                cwd=REPO_ROOT,
                env=os.environ.copy(),
                input=input,
                text=True,
                capture_output=True,
                timeout=60,
            )
            assert result.returncode in exits, result.stderr + result.stdout
            return json.loads(result.stdout)

        body = tmp_path / "body.md"
        body.write_text("What the approver reads.")
        cli(
            *("project", "create", source, "--id", "plan"),
            *("--title", "Approved plan", "--body-file", str(body)),
        )
        project = board.projects()[0]["id"]
        for title in ("Approved design", "Sibling design"):
            cli(
                *("document", "create", source, "--project", project, "--id", title.split()[0]),
                *("--title", title, "--body-file", str(body)),
            )
        approved, sibling = (f"{source}:{held['id']}" for held in board.documents())
        native = approved.removeprefix(f"{source}:")

        def thread(**fields: str) -> Any:
            request = urllib.request.Request(
                board.endpoint,
                data=json.dumps(
                    {
                        "query": "mutation($input:CommentCreateInput!)"
                        "{ commentCreate(input:$input){success} }",
                        "variables": {"input": {"body": "approved", **fields}},
                    }
                ).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.load(response)

        content = board.documents()[0]["documentContentId"]
        for quoted in ({}, {"quotedText": "What the approver reads."}):
            answer = thread(documentContentId=content, **quoted)
            assert "data" not in answer, answer
            (error,) = answer["errors"]
            assert error["message"] == "comment thread on document content without a highlight"
            assert error["extensions"]["code"] == "INPUT_ERROR", error
        (error,) = thread(projectId="no-such-project")["errors"]
        assert error["message"] == "Entity not found: Project"
        assert board.document_project_comments(native) == []

        bar = ("--kind", "design-approval", "--bar", "bar-1")

        def recorded(actor: str) -> str:
            key = cli("document", "approval", "snapshot", approved, *bar)
            asked = json.dumps({**key, "actor": actor, "on_behalf_of": None})
            record = ("document", "approval", "record", *bar, "--label", "Design")
            assert cli(*record, input=asked) == key
            return asked

        def state(document: str) -> str:
            # The check exits 3 for an attestation that is absent or void.
            checked = cli("document", "attestation", "check", document, *bar, exits=(0, 3))
            return str(checked["state"])

        recorded("user:first-approver")
        (first,) = board.document_project_comments(native)
        assert "first-approver" in first and board.documents()[0]["url"] in first, first
        assert (state(approved), state(sibling)) == ("valid", "absent")

        asked = recorded("user:second-approver")
        held = board.document_project_comments(native)
        assert len(held) == 2 and first in held, held
        (second,) = (comment for comment in held if comment != first)
        assert "second-approver" in second and "first-approver" not in second, second
        assert state(approved) == "valid"

        cli("document", "approval", "undo", "--kind", "design-approval", input=asked)
        assert board.document_project_comments(native) == []
        assert state(approved) == "absent"


@pytest.mark.parametrize(
    "kind,field", [("issue", "title"), ("project", "name"), ("document", "title")]
)
def test_a_create_is_filed_under_the_id_it_names_and_a_held_id_is_refused(
    kind: str, field: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real Linear's answer over the wire: HTTP 200, its own wording, the held record untouched."""
    native = "5f2c7a10-0000-5000-8000-000000000001"
    name = kind.title()

    with linear_board() as board:
        layer = onetaskgraph_user_layer.example()
        source = onetaskgraph_user_layer.ORGANIZATION_PLANS
        monkeypatch.setenv(
            "XDG_CONFIG_HOME", str(onetaskgraph_user_layer.installed(tmp_path / "config", layer))
        )
        board.environment(source)  # gives the team the states its records start in

        def create(value: str) -> tuple[int, dict[str, Any]]:
            request = urllib.request.Request(
                board.endpoint,
                data=json.dumps(
                    {
                        "query": f"mutation {name}Create {{ {kind}Create {{ success }} }}",
                        "variables": {"input": {"id": native, field: value}},
                    }
                ).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - loopback
                return response.status, json.load(response)

        status, filed = create("first")
        assert status == 200
        assert filed["data"][f"{kind}Create"][kind]["id"] == native

        status, refused = create("second")
        assert status == 200
        # llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] Real Linear's answer as onetaskgraph's Linear crate holds it and its live journey re-takes it; this test proves the wire reproduces those bytes.  # noqa: E501 - a directive is one line
        assert refused == {
            "errors": [
                {
                    "message": f"conflict on insert of {name}",
                    "extensions": {
                        "userPresentableMessage": f"Entity {name} with id {native} already exists."
                    },
                }
            ]
        }
        # llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate]
        held = {"issue": board.issues, "project": board.projects, "document": board.documents}[kind]
        (kept,) = [item for item in held() if item["id"] == native]
        assert kept["title"] == "first"


#: onetaskgraph's recording of what real Linear stored for a section nested in a section,
#: in each spelling, beside its control of one section (`fixtures/linear_nested_sections.json`,
#: an excerpt of the file its `source` names).
NESTED_RECORDING = json.loads(
    (Path(__file__).parent / "fixtures" / "linear_nested_sections.json").read_text("utf-8")
)
#: The long-form field each recorded kind of record keeps its Markdown in.
LONG_FORM = {"issue": "description", "document": "content"}


@pytest.mark.parametrize(
    "record",
    NESTED_RECORDING["records"],
    ids=[f"{one['kind']}-{one['form']}" for one in NESTED_RECORDING["records"]],
)
def test_a_nested_section_is_stored_as_the_recording_holds_real_linear_storing_it(
    record: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each recorded write through the wire answers the bytes real Linear stored, and keeps them.

    The `+++` section inside a `+++` section, which the plan store writes for a nested block, is
    stored byte for byte; Linear's editor shortcut `>>>` is stored as that same `+++` form.
    """
    kind, field = record["kind"], LONG_FORM[record["kind"]]
    layer = onetaskgraph_user_layer.example()
    monkeypatch.setenv(
        "XDG_CONFIG_HOME", str(onetaskgraph_user_layer.installed(tmp_path / "config", layer))
    )
    with linear_board() as board:
        board.environment(onetaskgraph_user_layer.ORGANIZATION_PLANS)

        def write(operation: str, content: str, native: str | None = None) -> object:
            variables: dict[str, object] = {"input": {field: content, "title": record["form"]}}
            if native:
                variables["id"] = native
            request = urllib.request.Request(
                board.endpoint,
                data=json.dumps(
                    {"query": "mutation { " + operation + " { success } }", "variables": variables}
                ).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.load(response)["data"][operation][kind]

        created = write(kind + "Create", record["sent"])
        assert isinstance(created, dict)
        assert created[field] == record["stored"]
        again = write(kind + "Update", record["stored"], str(created["id"]))
        assert isinstance(again, dict)
        assert again[field] == record["stored"]


@pytest.mark.parametrize(
    "kind,field", [("issue", "description"), ("project", "content"), ("document", "content")]
)
def test_long_forms_match_the_spikes_stored_bytes(
    kind: str, field: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each long-form wire answers the measured bytes on create and metadata update."""
    monkeypatch.setenv(
        "XDG_CONFIG_HOME",
        str(
            onetaskgraph_user_layer.installed(
                tmp_path / "config", onetaskgraph_user_layer.example()
            )
        ),
    )
    written = (
        "## Heading\n- first\n3. lazy continuation\n- next\n\n"
        "Paragraph.\n- another\n\n"
        "See `code span\nwraps` and **bold text\nnext line**.\n\n"
        "    code\n    more\n\n"
        "| Column |\n| --- |\n| value |\n"
    )
    # llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] These are the historical
    # spike f2344284 bytes this task requires the loopback to reproduce, not a claim about
    # current Linear. This task excludes real-workspace writes and leaves that check to
    # the manager after adoption; a service-drift gate here would violate that boundary.
    expected = (
        "## Heading\n\n* first\n  3\\. lazy continuation\n* next\n\n"
        "Paragraph.\n\n* another\n\n"
        "See `code span wraps` and **bold text**\n**next line**.\n\n"
        "```\ncode\nmore\n```\n\n"
        "| Column |\n| -- |\n| value |\n"
    )
    # llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate]
    with linear_board() as board:
        board.environment(onetaskgraph_user_layer.ORGANIZATION_PLANS)

        def write(operation: str, content: str, native: str | None = None) -> dict[str, object]:
            variables: dict[str, object] = {"input": {field: content, "title": "Measured"}}
            if native:
                variables["id"] = native
            request = urllib.request.Request(
                board.endpoint,
                data=json.dumps(
                    {"query": "mutation { " + operation + " { success } }", "variables": variables}
                ).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.load(response)["data"][operation][kind]

        created = write(kind + "Create", written)
        assert created[field] == expected
        slot = '+++ onetaskgraph metadata\n\n`{"approved":true}`\n\n+++'
        updated = write(kind + "Update", str(created[field]) + "\n\n" + slot, str(created["id"]))
        assert updated[field] == expected + "\n" + slot
        repeated = write(kind + "Update", str(updated[field]), str(created["id"]))
        assert repeated[field] == updated[field]


def test_caller_rewrite_is_stored_and_read_by_the_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    layer = onetaskgraph_user_layer.example()
    source = "sandbox-linear"
    layer["sources"] = {source: layer["sources"][onetaskgraph_user_layer.ORGANIZATION_PLANS]}
    monkeypatch.setenv(
        "XDG_CONFIG_HOME", str(onetaskgraph_user_layer.installed(tmp_path / "config", layer))
    )
    body = tmp_path / "body.md"
    body.write_text("- one\n\nunmodeled-token")
    extra = Rewrite("caller-token", lambda text: text.replace("unmodeled-token", "caller-stored"))
    with linear_board(rewrites=(*MEASURED_REWRITES, extra)) as board:
        for key, value in board.environment(source).items():
            monkeypatch.setenv(key, value)

        def cli(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [str(ONETASKGRAPH_BIN), "--json", *args],
                cwd=REPO_ROOT,
                env=os.environ.copy(),
                text=True,
                capture_output=True,
                timeout=60,
            )

        created = cli(
            "project",
            "create",
            source,
            "--id",
            "caller",
            "--title",
            "Caller rewrite",
            "--body-file",
            str(body),
        )
        # From onetaskgraph 0.12.4 the store records what Linear answers it stored rather
        # than refusing a write Linear rewrote, so the create succeeds on the stored form.
        assert created.returncode == 0, created.stdout + created.stderr
        project = board.projects()[0]
        expected = "* one\n\ncaller-stored"
        assert project["content"] == expected
        returned = cli("project", "show", source + ":" + project["id"])
        assert returned.returncode == 0, returned.stderr
        assert json.loads(returned.stdout)["items"][0]["item"]["content"] == expected
        assert "unmodeled-token" not in returned.stdout


def test_real_store_copy_and_person_edit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    layer = onetaskgraph_user_layer.example()
    source = "sandbox-linear"
    layer["sources"] = {
        source: layer["sources"][onetaskgraph_user_layer.ORGANIZATION_PLANS],
    }
    secondary = copy.deepcopy(layer["sources"][source])
    secondary["config"]["status_mapping"]["todo"] = {
        "task": "Another Todo",
        "project": "Another Planned",
    }
    layer["sources"]["sandbox-secondary"] = secondary
    home = onetaskgraph_user_layer.installed(tmp_path / "config", layer)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    monkeypatch.setenv(plan_root_variable.name(), str(tmp_path / "authoring"))
    (tmp_path / "authoring").mkdir()
    with linear_board() as board:
        for key, value in board.environment(source).items():
            monkeypatch.setenv(key, value)
        for key, value in board.environment("sandbox-secondary").items():
            monkeypatch.setenv(key, value)
        environment = os.environ.copy()
        assert environment["HIDDENCO_LINEAR_API_KEY"] == "loopback-not-a-production-credential"

        def cli(*args: str, input: str | None = None) -> str:
            result = subprocess.run(
                [str(ONETASKGRAPH_BIN), "--json", *args],
                cwd=REPO_ROOT,
                env=environment,
                input=input,
                text=True,
                capture_output=True,
                timeout=60,
            )
            assert result.returncode == 0, result.stderr + result.stdout
            return result.stdout

        body = tmp_path / "body.md"
        content = (
            "\n\n".join(
                rule.written for rule in MEASURED_REWRITES if rule.name != "table-slot-separator"
            )
            + "\n\n| Column |\n| --- |\n| value |\n"
        )
        body.write_text(content)
        cli(
            "project",
            "create",
            "authoring",
            "--id",
            "wire",
            "--title",
            "Wire project",
            "--body-file",
            str(body),
        )
        cli(
            "task",
            "create",
            "authoring",
            "--project",
            "wire",
            "--title",
            "Wire task",
            "--body-file",
            str(body),
        )
        cli(
            "document",
            "create",
            "authoring",
            "--project",
            "wire",
            "--id",
            "doc",
            "--title",
            "Wire document",
            "--body-file",
            str(body),
        )
        cli("project", "copy", "authoring:wire", "--to", source)
        cli("document", "copy", "authoring:doc", "--to", source)
        assert len(board.issues()) == len(board.projects()) == len(board.documents()) == 1
        task_origin = json.loads(cli("task", "list", "--source", "authoring", "--project", "wire"))[
            "items"
        ][0]["id"]
        for item, field, title, origin in [
            (board.issues()[0], "description", "Wire task", task_origin),
            (board.projects()[0], "content", "Wire project", "authoring:wire"),
            (board.documents()[0], "content", "Wire document", "authoring:doc"),
        ]:
            assert item["title"] == title
            assert item["metadata"]["onetaskgraph.origin"] == origin
            metadata = json.dumps(item["metadata"], sort_keys=True, separators=(",", ":"))
            assert item[field] == (
                linear_stored(
                    content + "\n\n+++ onetaskgraph metadata\n\n`" + metadata + "`\n\n+++",
                    MEASURED_REWRITES,
                )
            )
            assert "<!-- onetaskgraph.metadata" not in item[field]
        task = source + ":" + board.issues()[0]["id"]
        cli("task", "status", "set", task, "done")
        settings = plan_store_client.configured_settings()
        assert (
            board.issues()[0]["state"]["name"]
            == settings[f"sources.{source}.config.status_mapping.done.task"]
        )
        comment = "<!-- marker example.com [x] -->"
        cli("task", "comment", "add", task, input=comment)
        assert comment in cli("task", "comment", "list", task)
        board.edit(board.issues()[0]["id"], "A person edited this")
        assert "A person edited this" in cli("task", "show", task)
        assert board.requests()[0]["operation"]

        unknown = subprocess.run(
            [
                str(ONETASKGRAPH_BIN),
                "--set",
                f"sources.{source}.config.status_mapping.todo.task=New State",
                "sources",
                "fields",
                source,
                "--apply",
            ],
            cwd=REPO_ROOT,
            env=environment,
            text=True,
            capture_output=True,
            timeout=60,
        )
        assert unknown.returncode != 0
        assert "unsupported operation workflowStateCreate" in unknown.stderr
        assert "A person edited this" in cli("task", "show", task)
        request = urllib.request.Request(
            board.endpoint,
            data=json.dumps(
                {
                    "query": "query FutureOperation { futureEntity { id } }",
                    "operationName": "FutureOperation",
                    "variables": {},
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            assert json.load(response)["errors"] == [
                {"message": "unsupported operation FutureOperation"}
            ]

        comment_id = board.issues()[0]["comments"]["nodes"][0]["id"]
        cli("task", "comment", "edit", task, comment_id, input="A corrected comment")
        assert "A corrected comment" in cli("task", "comment", "list", task)
        cli("task", "comment", "delete", task, comment_id)
        assert not board.issues()[0]["comments"]["nodes"]

        for body_text in ("First ordered comment", "Second ordered comment"):
            cli("task", "comment", "add", task, input=body_text)
        ordered = cli("task", "comment", "list", task)
        assert ordered.index("First ordered comment") < ordered.index("Second ordered comment")
        for held in board.issues()[0]["comments"]["nodes"]:
            cli("task", "comment", "delete", task, held["id"])

        cli(
            "task",
            "create",
            source,
            "--project",
            board.projects()[0]["id"],
            "--title",
            "Dependent task",
            "--body-file",
            str(body),
            "--depends-on",
            task,
        )
        dependent = (
            source
            + ":"
            + next(item["id"] for item in board.issues() if item["title"] == "Dependent task")
        )
        assert board.issues()[0]["id"] in cli("task", "deps", dependent)
        cli("task", "update", dependent, "--no-depends-on")
        assert json.loads(cli("task", "deps", dependent))["items"] == []

        cli("project", "create", "authoring", "--id", "dependent", "--title", "Dependent project")
        project_file = tmp_path / "authoring/projects/dependent.md"
        authored = project_file.read_text()
        project_file.write_text(authored.replace("---\n", "---\ndepends_on: [wire]\n", 1))
        cli("project", "copy", "authoring:dependent", "--to", source)
        project = (
            source
            + ":"
            + next(item["id"] for item in board.projects() if item["title"] == "Dependent project")
        )
        assert board.projects()[0]["id"] in cli("project", "deps", project)
        project_file.write_text(authored)
        cli("project", "copy", "authoring:dependent", "--to", source)
        assert json.loads(cli("project", "deps", project))["items"] == []

        pixel = tmp_path / "pixel.png"
        pixel.write_bytes(
            base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
            )
        )
        asset_body = tmp_path / "asset.md"
        asset_body.write_text("![pixel](./pixel.png)")
        cli(
            "task",
            "create",
            "authoring",
            "--project",
            "wire",
            "--title",
            "Asset task",
            "--body-file",
            str(asset_body),
            "--asset",
            str(pixel),
        )
        cli("project", "copy", "authoring:wire", "--to", source)
        asset_issue = next(item for item in board.issues() if item["title"] == "Asset task")
        url = re.search(r"http://127\.0\.0\.1:[0-9]+/assets/[a-z0-9-]+", asset_issue["description"])
        assert url is not None
        with urllib.request.urlopen(url[0], timeout=5) as uploaded:
            assert uploaded.read() == pixel.read_bytes()
        assert url[0].startswith(board.endpoint.removesuffix("/graphql") + "/assets/")
        asset_path = url[0].removeprefix(board.endpoint.removesuffix("/graphql"))
        requests = board.requests()
        upload = next(
            i for i, request in enumerate(requests) if request["operation"] == "AssetUpload"
        )
        assert requests[upload + 1]["operation"] == "PUT"
        assert requests[upload + 1]["variables"] == {"path": asset_path}
        assert (requests[-1]["operation"], requests[-1]["variables"]) == (
            "GET",
            {"path": asset_path},
        )


@pytest.mark.skipif(os.geteuid() == 0, reason="root bypasses the filesystem write refusal")
@pytest.mark.parametrize("kind", ["project", "task", "document"])
def test_a_source_that_cannot_hold_the_copy_leaves_no_item_on_the_board(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """A copy whose source refuses its write leaves the board holding none of what it copied.

    The store holds the item being copied, and writes its create intent onto it, before any
    create of that item is sent, so a source it cannot write refuses the copy before the item's
    own create; a project a task's copy created first is taken back.
    """
    layer = onetaskgraph_user_layer.example()
    source = "sandbox-linear"
    layer["sources"] = {source: layer["sources"][onetaskgraph_user_layer.ORGANIZATION_PLANS]}
    monkeypatch.setenv(
        "XDG_CONFIG_HOME", str(onetaskgraph_user_layer.installed(tmp_path / "config", layer))
    )
    root = tmp_path / "authoring"
    root.mkdir()
    monkeypatch.setenv(plan_root_variable.name(), str(root))
    body = tmp_path / "body.md"
    body.write_text("unmodeled-token")

    def command(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(ONETASKGRAPH_BIN), "--json", *args],
            cwd=REPO_ROOT,
            env=os.environ.copy(),
            text=True,
            capture_output=True,
            timeout=60,
        )

    created = command(
        "project",
        "create",
        "authoring",
        "--id",
        "rollback",
        "--title",
        "Rollback",
        *(["--body-file", str(body)] if kind == "project" else []),
    )
    assert created.returncode == 0, created.stderr
    if kind in ("task", "document"):
        created = command(
            kind,
            "create",
            "authoring",
            "--project",
            "rollback",
            "--title",
            "Rollback item",
            "--body-file",
            str(body),
            *(["--id", "rollback-doc"] if kind == "document" else []),
        )
        assert created.returncode == 0, created.stderr
    with linear_board() as board:
        for key, value in board.environment(source).items():
            monkeypatch.setenv(key, value)
        if kind == "document":
            copied = command("project", "copy", "authoring:rollback", "--to", source)
            assert copied.returncode == 0, copied.stderr
        protected = root / {"task": "tasks", "project": "projects", "document": "documents"}[kind]
        mode = protected.stat().st_mode & 0o777
        before = len(board.requests())
        try:
            protected.chmod(0o555)
            refused = (
                command("document", "copy", "authoring:rollback-doc", "--to", source)
                if kind == "document"
                else command("project", "copy", "authoring:rollback", "--to", source)
            )
        finally:
            protected.chmod(mode)
        assert refused.returncode != 0
        assert str(protected) in refused.stderr + refused.stdout
        sent = [request["operation"] for request in board.requests()[before:]]
        creates = {"task": "issueCreate", "project": "projectCreate", "document": "documentCreate"}
        assert creates[kind] not in sent, sent
        assert not {"task": board.issues, "project": board.projects, "document": board.documents}[
            kind
        ]()
        if kind == "task":
            # The task's project was created before the task's own hold refused, and taken back.
            assert "projectDelete" in sent, sent
            assert not board.projects()
