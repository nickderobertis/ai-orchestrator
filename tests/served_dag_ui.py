"""`just dag-ui` started for real over a given runs root, and the one origin it answers on.

Shared by every journey that reads what the published read API serves — the DAG UI's own
serving journeys and the takeover journey that holds the adopted engine's records to that
reader — so neither test project is keyed on the other's module.
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple, NewType

import pytest
from served_recipe import serve, stop
from waits import timeout as e2e_timeout

#: A launching session, which is what the API acts as and what a run's ownership is
#: compared against. Named apart from a bare string because every ownership assertion
#: turns on not confusing the session a server acts as with the session a run recorded,
#: and both are bare strings on the wire.
LauncherSession = NewType("LauncherSession", str)
#: Where `oneagentgraph` keeps graph-run records; the recipe is pointed at a journey's own.
GRAPH_STATE_ENV = "ONEAGENTGRAPH_STATE_DIR"
#: The variable `scripts/launcher-session.sh` resolves the acting session into, and
#: `scripts/telemetry-server.sh` renders as the server's `--session`.
LAUNCHER_SESSION_ENV = "ONEPIPELINE_LAUNCHER_SESSION"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class Answer(NamedTuple):
    """One HTTP answer, in the three fields every assertion here reads off it.

    A named triple rather than a bare tuple: these are read positionally in a dozen
    places, and `status, body, kind` in the wrong order is a passing test.
    """

    status: int
    body: bytes
    content_type: str


@dataclass
class Served:
    """The one origin this recipe started: the view, its data, and its liveness."""

    base: str

    def get(self, path: str) -> Answer:
        request = urllib.request.Request(f"{self.base}{path}")
        return self._answer(request)

    def post(self, path: str, payload: dict[str, object]) -> Answer:
        """One mutation, as the session the server was started under.

        On the served origin for the same reason every read here is: it is the only
        one the bundle asks on, so a mutation asserted anywhere else would prove
        nothing about the arrangement an operator acts through.
        """
        request = urllib.request.Request(
            f"{self.base}{path}",
            data=json.dumps(payload).encode(),
            headers={"content-type": "application/json"},
            method="POST",
        )
        return self._answer(request)

    def delete(self, path: str) -> int:
        """Retire what ``path`` names, answering only the status: the route has no body."""
        return self._answer(urllib.request.Request(f"{self.base}{path}", method="DELETE")).status

    def _answer(self, request: urllib.request.Request) -> Answer:
        try:
            with urllib.request.urlopen(request, timeout=e2e_timeout(10)) as response:
                return Answer(response.status, response.read(), response.headers.get_content_type())
        except urllib.error.HTTPError as refused:
            return Answer(refused.code, refused.read(), refused.headers.get_content_type())


def await_ready(url: str, process: subprocess.Popen[str], what: str) -> None:
    """Wait on the fact that ``url`` answers, rather than on a duration.

    A server that has not bound yet refuses every connection, which is a failure with
    nothing to do with what any journey here is measuring.
    """
    deadline = time.monotonic() + e2e_timeout(60)
    while time.monotonic() < deadline:
        if process.poll() is not None:
            pytest.fail(f"{what} exited early: {process.communicate()[1]}")
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except urllib.error.HTTPError:
            return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.1)
    pytest.fail(f"{what} never answered")


@contextlib.contextmanager
def the_recipe(
    runs_root: Path,
    graph_records: Path | None = None,
    acting_session: LauncherSession | None = None,
) -> Iterator[Served]:
    """`just dag-ui`, for real, and nothing else started beside it.

    That there is nothing else is half of what these journeys are about: the recipe
    is the published `onepipeline-api serve --ui`, so the view and its data come out
    of one process on one port. The port is chosen per test rather than taken from
    `config/read-api.address`, because a suite that bound the one documented address
    could not run twice at once; that the unflagged recipe binds the address that file
    names is asserted off the recipe's own rendering instead.
    """
    port = free_port()
    # The acting session is given the way an operator's shell gives it — through the
    # harness variable `scripts/launcher-session.sh` reads — rather than by spelling
    # `--session` here, because what this journey is about is the recipe deriving it.
    # `ONEPIPELINE_LAUNCHER_SESSION` is dropped first: this suite runs inside a
    # dispatch that exports one, and an inherited value would make every ownership
    # assertion below a statement about whoever launched the suite.
    serving = {
        **os.environ,
        GRAPH_STATE_ENV: str(graph_records or runs_root.parent / "graph-records"),
    }
    serving.pop(LAUNCHER_SESSION_ENV, None)
    serving.pop("CLAUDE_CODE_SESSION_ID", None)
    serving.pop("CLAUDE_SESSION_ID", None)
    serving.pop("CODEX_THREAD_ID", None)
    serving.pop("CODEX_SESSION_ID", None)
    if acting_session is not None:
        serving["CLAUDE_CODE_SESSION_ID"] = acting_session
    recipe = serve(
        ["just", "dag-ui", "--runs-root", str(runs_root), "--bind", f"127.0.0.1:{port}"],
        serving,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        await_ready(f"{base}/healthz", recipe, "the DAG Observatory")
        yield Served(base=base)
    finally:
        stop(recipe)
