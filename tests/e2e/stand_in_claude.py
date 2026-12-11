#!/usr/bin/env python3
"""A `claude` stand-in that records that it, and not a real binary, ran.

Each invocation appends one JSON line to the file `STAND_IN_CLAUDE_RECORD` names —
its argv, the `CLAUDE_CONFIG_DIR` it was handed, which is the variant's own
identity routing, and the *names* of every variable in its environment, never a
value, which is how a journey proves a credential was or was not handed over — then
answers the prompt with the one `result` line claude-code's output carries.
It reaches no network, so a journey that selected it spent nothing.

**A sealed turn is answered as claude answers one.** oneharness runs a turn sealed in
a confidentiality domain only on API-key billing, and proves that before the prompt:
it asks `--version`, then opens the stream with an `initialize` control request whose
answer names the credential claude would bill. When the first line on stdin is such a
request this answers that the key in `ANTHROPIC_API_KEY` is what bills — the API-key
credential the sealed path requires — then reads the prompt line, records it beside
the launch with every file of the config directory's `skills` by its digest,
and answers with the `system/init` event and the `result` line. The
answer is `STAND_IN_CLAUDE_ANSWER` (default `stand-in answered`), unless a key of the
JSON object `STAND_IN_CLAUDE_ANSWER_ON_MARKER` occurs in the prompt, when it is that
key's value. `STAND_IN_CLAUDE_FAIL_ON_MARKER` names a marker whose turn exits 1 with
nothing answered, and `STAND_IN_CLAUDE_HOLD_ON_MARKER` one whose turn holds for
`STAND_IN_CLAUDE_HOLD_SECONDS` (default 30) first, which is how a journey reaches a
caller's error and timeout paths deterministically.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

#: A claude-code release new enough for oneharness's sealed billing check.
VERSION = "2.1.341 (Claude Code)"


def skills_seen() -> dict[str, str] | None:
    """Every file under the config directory's `skills`, by relative path, to its digest."""
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    if not config or not (Path(config) / "skills").is_dir():
        return None
    root = Path(config) / "skills"
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def record(entry: dict[str, object]) -> None:
    with open(os.environ["STAND_IN_CLAUDE_RECORD"], "a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry) + "\n")


def prompt_text(line: str) -> str:
    """Every string in the stream-json user message, which is where the prompt sits."""
    texts: list[str] = []

    def walk(value: object) -> None:
        match value:
            case str():
                texts.append(value)
            case dict():
                for item in value.values():
                    walk(item)
            case list():
                for item in value:
                    walk(item)

    try:
        walk(json.loads(line).get("message"))
    except (ValueError, AttributeError):
        return line
    return "\n".join(texts)


def sealed_answer(prompt: str) -> str:
    on_marker = json.loads(os.environ.get("STAND_IN_CLAUDE_ANSWER_ON_MARKER") or "{}")
    for marker, answer in on_marker.items():
        if marker in prompt:
            return str(answer)
    return os.environ.get("STAND_IN_CLAUDE_ANSWER", "stand-in answered")


# llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] Claude Code's initialize account block for API-key billing, apiKeySource ANTHROPIC_API_KEY, as the real CLI reported it in host-phi-domain's paid evidence turn. Reconciling it against the producer needs a paid turn, and no committed test makes one, so it is re-taken by hand on a Claude Code bump.  # noqa: E501 - a directive is one line
def serve_sealed(request: dict[str, object], launch: dict[str, object]) -> int:
    print(
        json.dumps(
            {
                "type": "control_response",
                "response": {
                    "request_id": request.get("request_id"),
                    "subtype": "success",
                    "response": {
                        "account": {
                            "apiKeySource": "ANTHROPIC_API_KEY",
                            "apiProvider": "firstParty",
                            "tokenSource": "none",
                        }
                    },
                },
            }
        ),
        flush=True,
    )
    prompt = prompt_text(sys.stdin.readline())
    record({**launch, "sealed": True, "prompt": prompt, "skills": skills_seen()})
    fail = os.environ.get("STAND_IN_CLAUDE_FAIL_ON_MARKER")
    if fail and fail in prompt:
        print("stand_in_claude: failed on its marker", file=sys.stderr)
        return 1
    hold = os.environ.get("STAND_IN_CLAUDE_HOLD_ON_MARKER")
    if hold and hold in prompt:
        time.sleep(float(os.environ.get("STAND_IN_CLAUDE_HOLD_SECONDS") or "30"))
    session = "stand-in-session"
    print(
        json.dumps(
            {
                "type": "system",
                "subtype": "init",
                "apiKeySource": "ANTHROPIC_API_KEY",
                "session_id": session,
            }
        )
    )
    print(
        json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": sealed_answer(prompt),
                "session_id": session,
            }
        ),
        flush=True,
    )
    return 0


# llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate]
def main() -> int:
    if sys.argv[1:] == ["--version"]:
        # A probe is not a launch, so it is answered without a record.
        print(VERSION)
        return 0
    launch: dict[str, object] = {
        "argv": sys.argv,
        "claude_config_dir": os.environ.get("CLAUDE_CONFIG_DIR"),
        "env_names": sorted(os.environ),
    }
    first = sys.stdin.readline()
    try:
        request = json.loads(first)
    except ValueError:
        request = None
    if isinstance(request, dict) and request.get("type") == "control_request":
        return serve_sealed(request, launch)
    record(launch)
    sys.stdin.read()
    print(
        json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": "stand-in answered",
                "session_id": "stand-in-session",
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
