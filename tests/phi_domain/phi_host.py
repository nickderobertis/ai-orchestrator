"""The `phi` domain this host declares, rendered where a journey may create and destroy it.

The committed role files name the host's one `phi` domain literally —
`/var/lib/oneharness/domains/phi`, its key file beside it and the skills linked at
`/var/lib/oneharness/skills` (manager rulings a260 and a261) — which a test may neither
create nor touch. So a journey renders a copy of this checkout's harness surface into its
own temporary directory: every `oneharness*.toml` byte for byte but those three paths, and
the files the domain's checks read beyond their request (`config/phi/`, the check scripts
and the resolver they source, the skills). The copy is a checkout of its own as far as
`scripts/phi-sealed-env.sh` can tell, so the checks it names are the copy's, and a change
in place to the copy is a change the domain's cache sees.

Only the paid model and `oneanonymizer` are doubled, each at its binary:
`tests/e2e/stand_in_claude.py`, `tests/e2e/fake_codex.py` and
`tests/phi_domain/stand_in_oneanonymizer.py`. Everything else — `oneharness`, its domain
store, its sealed runs and its export runner — is the installed release. `provision` can
put the installed `oneanonymizer` in the stand-in's place instead, which
`tests/phi_domain_real` does, so the same rendering is proven against the real detectors.
"""

from __future__ import annotations

import errno
import http.server
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from project_fixtures import helper

REPO_ROOT = Path(__file__).resolve().parents[2]
ROLE_FILES = tuple(sorted(REPO_ROOT.glob("oneharness*.toml")))
STAND_IN_CLAUDE = helper("stand_in_claude.py")
FAKE_CODEX = helper("fake_codex.py")
STAND_IN_ONEANONYMIZER = Path(__file__).with_name("stand_in_oneanonymizer.py")

#: The three host paths the committed role files name, which a rendering replaces.
HOST_ROOT = "/var/lib/oneharness/domains/phi"
HOST_KEY = "/var/lib/oneharness/keys/phi.key"
HOST_SKILLS = "/var/lib/oneharness/skills"

#: What the domain's checks read beyond their request, copied into a rendering.
CHECK_FILES = (
    "scripts/phi-sealed-env.sh",
    "scripts/credentials-env.sh",
    "scripts/phi-export-check.sh",
    "scripts/phi-export-judge.sh",
    "scripts/phi-export-request.sh",
    "scripts/phi-scan.sh",
    "scripts/phi-quick-scan.sh",
    "scripts/comparison-base.sh",
    "graphs/phi-node-scope.yaml",
    "graphs/node-scope.yaml",
    "config/onejudge.base.yaml",
)
#: The `--plugins-timeout-secs` every scan the domain's scripts run must receive.
PLUGIN_LIMIT_SECS = "600"
SKILLS = ("sealed-domain", "phi-cleaning-loop", "phi-export-review")

#: Synthetic API keys: canaries, never a credential.
FAKE_ANTHROPIC_KEY = "sk-ant-phi-domain-canary-anthropic"  # noqa: S105
FAKE_OPENAI_KEY = "sk-phi-domain-canary-openai"  # noqa: S105


@dataclass(frozen=True)
class PhiHost:
    """One rendered `phi` domain and the checkout copy that declares it."""

    checkout: Path
    root: Path
    key: Path
    bin: Path
    records: Path
    env: dict[str, str]

    @property
    def identities(self) -> Path:
        return self.checkout / "oneharness.identities.toml"

    @property
    def worker(self) -> Path:
        return self.checkout / "oneharness.toml"

    @property
    def judge(self) -> Path:
        return self.checkout / "oneharness.judge.toml"

    def run(
        self, *argv: str | Path, input: str | None = None, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(word) for word in argv],
            input=input,
            env={**self.env, **(env or {})},
            cwd=self.checkout,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )

    def domain_exec(
        self, script: str, *, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run a shell script in a live area of the domain, as the documented steps do."""
        return self.run(
            "oneharness",
            "domain",
            "exec",
            "phi",
            "--config",
            self.identities,
            "--",
            "sh",
            "-c",
            script,
            env=env,
        )

    def export(
        self,
        kind: str,
        content: object,
        history_ids: list[str] | None = None,
        *,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        request = json.dumps({"content": content, "history_ids": history_ids or []})
        return self.run(
            "oneharness",
            "domain",
            "export",
            "--domain",
            "phi",
            "--kind",
            kind,
            "--input",
            "-",
            "--json",
            "--config",
            self.identities,
            input=request,
            env=env,
        )

    def anonymizer_calls(self, record: Path | None = None) -> list[dict[str, Any]]:
        """The stand-in's calls, off the host's own record or the one a run was given."""
        path = record or self.records / "oneanonymizer.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def claude_launches(self) -> list[dict[str, Any]]:
        path = self.records / "claude.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def render_checkout(dest: Path, root: Path, key: Path, skills: Path) -> Path:
    """Copy this checkout's harness surface into `dest`, the three host paths replaced."""
    dest.mkdir(parents=True, exist_ok=True)
    for role in ROLE_FILES:
        text = role.read_text(encoding="utf-8")
        text = text.replace(HOST_ROOT, str(root)).replace(HOST_KEY, str(key))
        text = text.replace(HOST_SKILLS, str(skills))
        (dest / role.name).write_text(text, encoding="utf-8")
    for relative in CHECK_FILES:
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / relative, target)
    shutil.copytree(REPO_ROOT / "config" / "phi", dest / "config" / "phi")
    for skill in SKILLS:
        shutil.copytree(REPO_ROOT / "skills" / skill, dest / "skills" / skill, symlinks=True)
    return dest


def write_executable(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def private_claude(installed: Path, directory: Path) -> Path:
    """The installed Claude Code CLI under a name in `directory` only this journey uses.

    A global reinstall, which any other session on this host may run, removes the shared
    name for seconds, and a sealed turn starting then dies `not-installed`. A hard link
    costs no space; a copy stands in where `directory` is on another filesystem."""
    source, target = installed.resolve(), directory / "claude"
    try:
        os.link(source, target)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        shutil.copy2(source, target)
    return target


def write_stand_in_oneanonymizer(bin_dir: Path, *, extra: str = "") -> Path:
    """The stand-in `oneanonymizer` as an executable on `bin_dir`, run by this interpreter."""
    return write_executable(
        bin_dir / "oneanonymizer",
        f'#!/bin/sh\n{extra}exec "{sys.executable}" -I "{STAND_IN_ONEANONYMIZER}" "$@"\n',
    )


@contextmanager
def key_check_stub() -> Iterator[str]:
    """A loopback `GET /v1/models` answering 200, the URL oneharness's key check reads."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the stdlib's handler name
            body = b'{"data": []}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - the stdlib override's own parameter name
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1/models"
    finally:
        server.shutdown()
        server.server_close()


def closed_port() -> int:
    """A loopback port nothing listens on: bound, read, released."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def sealed_environment(checkout: Path, env: dict[str, str]) -> dict[str, str]:
    """What the copy's own resolver exports, as `scripts/dispatch-env.sh` would export it."""
    script = (
        ". scripts/phi-sealed-env.sh && export_phi_sealed_environment phi-domain-test && "
        'for name in "${phi_sealed_environment_names[@]}"; do '
        'printf "%s\\0%s\\0" "$name" "${!name}"; done'
    )
    resolved = subprocess.run(
        ["bash", "-c", script], cwd=checkout, env=env, capture_output=True, check=True
    ).stdout.decode()
    words = resolved.split("\0")[:-1]
    return dict(zip(words[0::2], words[1::2], strict=True))


def _tools(directory: Path, oneharness: Path, *, anonymizer: Path | None) -> Path:
    """`directory` holding every command installed beside `oneharness` but `oneanonymizer`,
    which the pinned wheel installs there too, and `anonymizer` in its place when given: so a
    journey reaches exactly the `oneanonymizer` it chose, or none."""
    directory.mkdir()
    for installed in oneharness.parent.iterdir():
        if installed.name != "oneanonymizer":
            (directory / installed.name).symlink_to(installed)
    if anonymizer is not None:
        (directory / "oneanonymizer").symlink_to(anonymizer)
    return directory


def provision(  # noqa: PLR0913 - each keyword chooses one double or path a journey runs against
    base: Path,
    short: Path,
    key_check_url: str,
    *,
    with_anonymizer: bool = True,
    anonymizer: Path | None = None,
    plugins: Path | None = None,
) -> PhiHost:
    """A rendered checkout under `base`, an initialised `phi` domain under `short`, and the
    stand-ins.

    `anonymizer` names an installed `oneanonymizer` to run in the stand-in's place, and
    `plugins` the plugin directory it reads, set for the path helper as
    `ONEANONYMIZER_PLUGINS_DATA_DIR`. With an `anonymizer` and no `plugins` nothing sets
    that variable, so every script reaches the host's directory through the helper's
    default. With neither, the stand-in runs over a fresh, empty directory.

    The domain root sits under `short` because a sealed Claude Code binds a unix socket
    inside it, and oneharness refuses a root longer than that address allows (47 bytes on
    Linux), which a pytest temporary path exceeds. The domain's declaration (item 3b) is
    not stored here: `store_declaration` does it the documented way, so a journey can also
    run without it.
    """
    root = short / "root"
    key = base / "keys" / "phi.key"
    key.parent.mkdir(mode=0o700)
    checkout = render_checkout(base / "checkout", root, key, base / "checkout" / "skills")
    bin_dir = base / "bin"
    bin_dir.mkdir()
    records = base / "records"
    records.mkdir()
    if plugins is None and anonymizer is None:
        plugins = base / "plugins"
        plugins.mkdir()
    write_executable(
        bin_dir / "claude", f'#!/bin/sh\nexec "{sys.executable}" "{STAND_IN_CLAUDE}" "$@"\n'
    )
    write_executable(bin_dir / "codex", f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_CODEX}" "$@"\n')
    if with_anonymizer and anonymizer is None:
        write_stand_in_oneanonymizer(bin_dir)
    oneharness = shutil.which("oneharness")
    assert oneharness is not None, "the installed oneharness is on PATH"
    tools = _tools(base / "tools", Path(oneharness), anonymizer=anonymizer)
    env = {
        key_: value
        for key_, value in os.environ.items()
        if not key_.startswith(("ONEHARNESS_", "ORCHESTRATOR_PHI_", "ONEANONYMIZER_"))
    }
    env.update(
        {
            "PATH": f"{bin_dir}:{tools}:/usr/bin:/bin",
            "ONEHARNESS_BIN_CLAUDE_CODE": str(bin_dir / "claude"),
            "ONEHARNESS_BIN_CODEX": str(bin_dir / "codex"),
            "ONEHARNESS_ANTHROPIC_KEY_CHECK_URL": key_check_url,
            "ONEHARNESS_CODEX_KEY_CHECK_URL": key_check_url,
            "ORCHESTRATOR_PHI_ANTHROPIC_API_KEY": FAKE_ANTHROPIC_KEY,
            "ORCHESTRATOR_PHI_OPENAI_API_KEY": FAKE_OPENAI_KEY,
            "ORCHESTRATOR_PHI_JUDGE_TIMEOUT": "60",
            "STAND_IN_CLAUDE_RECORD": str(records / "claude.jsonl"),
            "STAND_IN_CLAUDE_ANSWER": "NO",
            "FAKE_CODEX_ANSWERS": json.dumps(["NO"]),
            "FAKE_CODEX_PROMPT_LOG": str(records / "codex-prompts.jsonl"),
            "FAKE_CODEX_LOGIN_LOG": str(records / "codex-login.jsonl"),
            "FAKE_CODEX_ENV_LOG": str(records / "codex-env.jsonl"),
            "STAND_IN_ONEANONYMIZER_RECORD": str(records / "oneanonymizer.jsonl"),
            # What every launch exports, which a sealed twin's grants name.
            "ORCHESTRATOR_ASK_MANAGER": str(REPO_ROOT / "scripts" / "ask-manager.sh"),
            "ORCHESTRATOR_DECLINE_RULING": str(REPO_ROOT / "scripts" / "decline-ruling.sh"),
            "ORCHESTRATOR_FOLLOW_UP_DRAFT": str(REPO_ROOT / "scripts" / "follow-up-draft.sh"),
            "GIT_AUTHOR_NAME": "phi-domain-test",
            "GIT_AUTHOR_EMAIL": "phi-domain-test@example.com",
            "GIT_COMMITTER_NAME": "phi-domain-test",
            "GIT_COMMITTER_EMAIL": "phi-domain-test@example.com",
        }
    )
    if plugins is not None:
        env["ONEANONYMIZER_PLUGINS_DATA_DIR"] = str(plugins)
    sealed = sealed_environment(checkout, env)
    if plugins is None:
        # The helper resolved the host's directory; every script resolves it again itself.
        del sealed["ONEANONYMIZER_PLUGINS_DATA_DIR"]
    env.update(sealed)
    host = PhiHost(checkout=checkout, root=root, key=key, bin=bin_dir, records=records, env=env)
    init = host.run("oneharness", "domain", "init", "phi", "--config", host.identities)
    assert init.returncode == 0, init.stderr
    return host


def declaration_command() -> list[str]:
    """Read the command journeys must keep working from the host setup instructions."""
    document = (REPO_ROOT / "docs/phi-domain.md").read_text(encoding="utf-8")
    setup = document.split("## Host setup\n", 1)[1].split("```sh\n", 1)[1].split("```", 1)[0]
    commands = [line for line in setup.splitlines() if line.startswith("oneharness domain put ")]
    assert len(commands) == 1, "Host setup must hold exactly one declaration put command"
    return shlex.split(commands[0])


def store_declaration(host: PhiHost) -> subprocess.CompletedProcess[str]:
    """Item 3b's one-time host step, exactly as docs/phi-domain.md states it."""
    return host.run(*declaration_command())


def restore_declaration(host: PhiHost) -> subprocess.CompletedProcess[str]:
    """Restore an edited synthetic declaration through a cleared live area, as a person must."""
    return host.domain_exec(
        'cp config/phi/privateterms.template.yaml "$ONEHARNESS_DOMAIN_FILES/privateterms.yaml"'
    )


def sealed_session(host: PhiHost, answer: str) -> str:
    """One sealed worker turn whose answer is `answer`, returning its domain history id.

    It runs as a sealed `phi` member does — inside a live area, on the worker's own role
    file — so its chain is the twins and its record is sealed in the domain's history.
    """
    pointer = host.records / f"pointer-{len(list(host.records.glob('pointer-*')))}.jsonl"
    ran = host.run(
        "oneharness",
        "domain",
        "exec",
        "phi",
        "--config",
        host.worker,
        "--",
        "sh",
        "-c",
        'cd "$_ONEHARNESS_DOMAIN_LIVE/work" && exec "$@"',
        "sealed-worker",
        "oneharness",
        "run",
        "--config",
        host.worker,
        "--prompt",
        "clean the records",
        "--history-pointer-file",
        pointer,
        "--format",
        "json",
        env={"STAND_IN_CLAUDE_ANSWER": answer},
    )
    assert ran.returncode == 0, ran.stderr
    records = [json.loads(line) for line in pointer.read_text(encoding="utf-8").splitlines()]
    sealed = [record for record in records if record.get("domain") == "phi"]
    assert sealed, records
    return str(sealed[-1]["history_id"])
