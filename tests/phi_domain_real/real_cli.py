"""The installed `oneanonymizer` and the plugin directory this project's journeys scan from.

`tests/phi_domain` proves the `phi` domain's wiring with `oneanonymizer` doubled; this
project runs the same renderings (`phi_host`, `phi_launch`) against the pinned
`oneanonymizer-cli` with its `presidio` and `stanford` plugins installed, so a detector or
configuration mismatch surfaces here rather than on a real PHI task. Only the paid model is
doubled, by the stand-in Claude Code binary and scripted endpoint `tests/phi_domain` uses.

The plugins are provisioned once per test session, outside every domain, through the real
`just bootstrap` plugin step (`just phi-plugins`) into a directory standing in for the
host's, named to it only as `ONEANONYMIZER_PLUGINS_DATA_DIR` for the path helper. Every
journey of the `test` target scans from that one directory; the `test-host` quick-scan
journey instead reads the host's own, which `just bootstrap` provisioned.

Each journey's `oneanonymizer` is a recording wrapper around the installed one: it notes the
argv and environment a call ran with and then runs the real CLI, so a journey can show what
the scans read and that none of them installed anything.
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from phi_host import PhiHost

REPO_ROOT = Path(__file__).resolve().parents[2]
# The renderings and doubles this project reuses rather than copies: `tests/phi_domain` has
# no package, so its modules are imported from its directory as pytest imports them there.
sys.path.insert(0, str(REPO_ROOT / "tests" / "phi_domain"))

#: The installed CLI, from the pinned `oneanonymizer-cli` wheel in this checkout's `.venv`.
ANONYMIZER = REPO_ROOT / ".venv" / "bin" / "oneanonymizer"
#: The two plugins `just phi-plugins` installs and the export workflow runs.
PLUGINS = ("presidio", "stanford")
#: The variables a scan's own home and caches are named by, which a live area routes.
HOME_VARIABLES = ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")


def pinned_version() -> str:
    return (REPO_ROOT / "config" / "oneanonymizer.version").read_text(encoding="utf-8").strip()


def snapshot(directory: Path) -> dict[str, int]:
    """Every file under `directory` with its modification time, to show nothing wrote there."""
    return {
        str(path.relative_to(directory)): path.lstat().st_mtime_ns
        for path in sorted(directory.rglob("*"))
    }


@dataclass(frozen=True)
class Provisioned:
    """The plugin directory the bootstrap step installed into, and what it saw while it did."""

    directory: Path
    #: The provisioning process's own home and XDG directories.
    home: dict[str, str]
    #: The directory's files and their modification times right after provisioning.
    files: dict[str, int]


def provision_plugins(shared: Path) -> Provisioned:
    """Install the plugins into `shared/plugins` through the real `just phi-plugins`, once for
    every xdist worker of the session: the first to take the lock installs, the rest read
    what it recorded."""
    shared.mkdir(parents=True, exist_ok=True)
    directory = shared / "plugins"
    record = shared / "provisioned.json"
    with (shared / "provision.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not record.exists():
            just = shutil.which("just")
            assert just is not None, "just is installed: provisioning is its bootstrap step"
            env = {k: v for k, v in os.environ.items() if not k.startswith("ONEANONYMIZER_")}
            env["ONEANONYMIZER_PLUGINS_DATA_DIR"] = str(directory)
            ran = subprocess.run(
                [just, "--justfile", str(REPO_ROOT / "justfile"), "phi-plugins"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=1800,
                check=False,
            )
            assert ran.returncode == 0, ran.stdout + ran.stderr
            installed = [json.loads(line)["name"] for line in ran.stdout.splitlines()]
            assert installed == list(PLUGINS), ran.stdout
            home = {name: env.get(name, "") for name in HOME_VARIABLES}
            record.write_text(json.dumps(home), encoding="utf-8")
        home = json.loads(record.read_text(encoding="utf-8"))
    return Provisioned(directory, home, snapshot(directory))


#: The wrapper each journey puts on `PATH` as `oneanonymizer`: it appends one JSON line per
#: call to `$REAL_ANONYMIZER_RECORD` and then runs the installed CLI with the same argv. A
#: record it cannot write — from inside a sealed harness's sandbox — never stops the call.
WRAPPER = """#!/bin/sh
{python} -I -c '
import json, os, sys
names = ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME",
         "TMPDIR", "HF_HOME", "TRANSFORMERS_CACHE", "UV_CACHE_DIR")
with open(os.environ["REAL_ANONYMIZER_RECORD"], "a", encoding="utf-8") as out:
    out.write(json.dumps({{
        "argv": sys.argv[1:],
        "cwd": os.getcwd(),
        "env": {{name: os.environ.get(name) for name in names}},
        "oneanonymizer": {{k: v for k, v in os.environ.items() if k.startswith("ONEANONYMIZER_")}},
    }}) + "\\n")
' "$@"
exec "{anonymizer}" "$@"
"""


class Recorder(NamedTuple):
    """The recording wrapper, and the file it appends one line per call to."""

    wrapper: Path
    record: Path


class RealHost(NamedTuple):
    """A rendering whose `oneanonymizer` is the recording wrapper, and that wrapper's record."""

    host: PhiHost
    record: Path


def recording_anonymizer(bin_dir: Path, records: Path) -> Recorder:
    """The wrapper at `bin_dir/oneanonymizer-real`, and the file it records calls to."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    wrapper = bin_dir / "oneanonymizer-real"
    wrapper.write_text(
        WRAPPER.format(python=sys.executable, anonymizer=ANONYMIZER), encoding="utf-8"
    )
    wrapper.chmod(0o755)
    return Recorder(wrapper, records / "real-oneanonymizer.jsonl")


# llmlint: ignore[modern_domain_modeling] Each is the wrapper's own JSON line, read back for a few keys; a typed copy would restate the wrapper's shape beside it.  # noqa: E501 - a directive is one line
def calls(record: Path) -> list[dict[str, Any]]:
    if not record.exists():
        return []
    return [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]


def real_host(  # noqa: PLR0913 - each is one fact about the rendering a journey runs against
    base: Path, short: Path, key_check_url: str, plugins: Path | None
) -> RealHost:
    """A `phi_host` rendering whose `oneanonymizer` is the recording wrapper around the
    installed CLI, scanning from `plugins` (the helper's default when `None`), with the
    domain's declaration stored the documented way. Answers the host and its call record."""
    from phi_host import provision, store_declaration

    records = base / "anonymizer-records"
    records.mkdir()
    wrapper, record = recording_anonymizer(base / "real-bin", records)
    host = provision(base, short, key_check_url, anonymizer=wrapper, plugins=plugins)
    host.env["REAL_ANONYMIZER_RECORD"] = str(record)
    stored = store_declaration(host)
    assert stored.returncode == 0, stored.stderr
    return RealHost(host, record)
