"""A scripted model on loopback, serving the Anthropic Messages API the real `claude` reads.

Only the paid model is doubled: the real Claude Code CLI runs every turn, with its own
permission check, sandbox and tool loop, pointed here through `ANTHROPIC_BASE_URL`. Each
request is handed to the journey's `respond` callback as a `Request` — the system text, the
turn's prompt, the tool results handed back so far in this turn and every text of the
conversation — and the callback answers with a shell command for the CLI's `Bash` tool to
run, a file for its `Write` tool, another tool call, or the turn's final text. A request
with no tools offered (a title, a summary) is answered with text and never reaches the
callback. Every request is recorded.

The same request shape `tests/judge_grant/test_judge_grant_real_cli_e2e.py` serves; the real
CLI reading it is its drift alarm, since a CLI that stops understanding it runs no tool and
the journey fails on what it then never saw.
"""

from __future__ import annotations

import http.server
import json
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Request:
    """What one model request carries, as a journey's script reads it."""

    model: str
    system: str
    #: The last text block of the user message that opened this turn.
    prompt: str
    #: The tool results handed back since that text, in order.
    results: list[str]
    #: Every text in the request, system included: what the model was shown.
    shown: str
    #: The conversation's first user message, retained across format-repair requests.
    opening: str


@dataclass(frozen=True)
class ToolCall:
    """One call of a tool the CLI offers, by its name and input."""

    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class Reply:
    """A command for the CLI's `Bash` tool, a file for its `Write` tool, any other tool call,
    or the turn's text."""

    command: str | None = None
    #: An absolute path and the content the CLI's `Write` tool writes there.
    write: tuple[str, str] | None = None
    #: Any other tool the CLI offers and its input, such as the `StructuredOutput` a turn
    #: carrying an output schema has to answer through.
    tool: ToolCall | None = None
    text: str = "done"


Respond = Callable[[Request], Reply]


@dataclass(frozen=True)
class Credentials:
    """Synthetic credentials received at the doubled provider boundary."""

    api_key: str | None
    authorization: str | None


def text_of(content: object) -> str:
    """The text of a message's content, however it nests."""
    match content:
        case str():
            return content
        case list():
            return "\n".join(text_of(part) for part in content)
        case dict():
            return "\n".join(
                text_of(content[key]) for key in ("text", "content", "output") if key in content
            )
        case _:
            return ""


def _blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [block for block in content or [] if isinstance(block, dict)]


def _request(body: dict[str, Any]) -> Request:
    messages = [message for message in body.get("messages") or [] if isinstance(message, dict)]
    opened = 0
    for index, message in enumerate(messages):
        if message.get("role") == "user" and any(
            block.get("type") == "text" for block in _blocks(message)
        ):
            opened = index
    texts = [
        str(block.get("text", ""))
        for block in (_blocks(messages[opened]) if messages else [])
        if block.get("type") == "text"
    ]
    results = [
        text_of(block.get("content"))
        for message in messages[opened:]
        for block in _blocks(message)
        if block.get("type") == "tool_result"
    ]
    system = text_of(body.get("system"))
    shown = "\n".join([system, *(text_of(message.get("content")) for message in messages)])
    opening = next(
        (text_of(message.get("content")) for message in messages if message.get("role") == "user"),
        "",
    )
    return Request(
        str(body.get("model", "")), system, texts[-1] if texts else "", results, shown, opening
    )


@dataclass
class Endpoint:
    """The scripted model. `respond` decides each tool-offering request."""

    respond: Respond
    requests: list[Request] = field(default_factory=list)
    credentials: list[Credentials] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.lock = threading.Lock()
        handler = type("Bound", (_Handler,), {"endpoint": self})
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.server.daemon_threads = True
        self.port = int(self.server.server_address[1])
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class _Handler(http.server.BaseHTTPRequestHandler):
    endpoint: Endpoint

    def log_message(self, *_args: object) -> None:
        pass

    def _send_json(self, value: object, code: int = 200) -> None:
        raw = json.dumps(value).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_events(self, events: list[tuple[str, object]]) -> None:
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for name, data in events:
            self.wfile.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())
        self.wfile.flush()

    def do_GET(self) -> None:  # noqa: N802 - the stdlib handler's name
        self._record_credentials()
        self._send_json({"object": "list", "data": [], "models": []})

    def _record_credentials(self) -> None:
        with self.endpoint.lock:
            self.endpoint.credentials.append(
                Credentials(self.headers.get("x-api-key"), self.headers.get("authorization"))
            )

    def do_POST(self) -> None:  # noqa: N802 - the stdlib handler's name
        self._record_credentials()
        length = self.headers.get("content-length") or "0"
        if not (length.isdigit() and len(length) <= 9):
            self._send_json({"error": {"message": "unreadable content-length"}}, 400)
            return
        raw = self.rfile.read(int(length))
        path = self.path.split("?")[0]
        if path.endswith("/count_tokens"):
            self._send_json({"input_tokens": 10})
            return
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict) or not path.endswith("/messages"):
            self._send_json({"error": {"message": f"unscripted request to {path}"}}, 404)
            return
        if not body.get("tools"):
            self._answer(body, Reply())
            return
        request = _request(body)
        with self.endpoint.lock:
            self.endpoint.requests.append(request)
        try:
            reply = self.endpoint.respond(request)
        except Exception as error:  # noqa: BLE001 - a script's failure is the turn's answer
            reply = Reply(text=f"scripted model error: {error!r}")
        self._answer(body, reply)

    # llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] The test's own double of the Anthropic Messages protocol, the shape tests/judge_grant serves; the real `claude` CLI reading it is its drift alarm.  # noqa: E501 - a directive is one line
    def _answer(self, body: dict[str, Any], reply: Reply) -> None:
        tid = "toolu_" + uuid.uuid4().hex[:20]
        tool: tuple[str, dict[str, Any]] | None
        match reply:
            case Reply(command=str(command)):
                tool = ("Bash", {"command": command, "description": "scripted step"})
            case Reply(write=(str(path), str(content))):
                tool = ("Write", {"file_path": path, "content": content})
            case Reply(tool=ToolCall(name=name, arguments=arguments)):
                tool = (name, arguments)
            case _:
                tool = None
        if tool is None:
            start: dict[str, Any] = {"type": "text", "text": ""}
            delta: dict[str, Any] = {"type": "text_delta", "text": reply.text}
            final: dict[str, Any] = {"type": "text", "text": reply.text}
            stop = "end_turn"
        else:
            name, arguments = tool
            start = {"type": "tool_use", "id": tid, "name": name, "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(arguments)}
            final = {"type": "tool_use", "id": tid, "name": name, "input": arguments}
            stop = "tool_use"
        message = {
            "id": "msg_" + uuid.uuid4().hex[:20],
            "type": "message",
            "role": "assistant",
            "model": body.get("model", "m"),
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 5},
        }
        if not body.get("stream"):
            self._send_json({**message, "content": [final], "stop_reason": stop})
            return
        self._send_events(
            [
                ("message_start", {"type": "message_start", "message": {**message, "content": []}}),
                (
                    "content_block_start",
                    {"type": "content_block_start", "index": 0, "content_block": start},
                ),
                (
                    "content_block_delta",
                    {"type": "content_block_delta", "index": 0, "delta": delta},
                ),
                ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                (
                    "message_delta",
                    {
                        "type": "message_delta",
                        "delta": {"stop_reason": stop, "stop_sequence": None},
                        "usage": {"output_tokens": 5},
                    },
                ),
                ("message_stop", {"type": "message_stop"}),
            ]
        )

    # llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate]
