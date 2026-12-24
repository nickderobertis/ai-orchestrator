"""A copy of a run directory the engine may still be writing.

`shutil.copytree` over a live run races its atomic writers, which stage a record beside
itself and rename it into place, so the copy lists `summary.tmp.<pid>` and then finds it
gone (https://github.com/nickderobertis/ai-orchestrator/issues/1138). `snapshot_run`
copies from one listing per directory, leaves out every record a writer stages and renames
away, and re-reads only the entry that vanished after its listing — never the tree.

A staged record is recognised two ways, so the next writer's does not bring the race back.
`STAGING_NAME` is the general shape such a name takes, which spares the copy a race it
would otherwise run; `tests/test_engine_contracts.py` holds it to every name the pinned
engine release stages in a run directory. A name it does not recognise is judged by what
happened to it: a listed file found under another name in the run once its own is gone was
renamed away, whatever it was called (`_renamed_away`).

`MARKERS` are the other exception: a record a live driver keeps in the run directory
only while some work is in progress and takes back when it ends, so a listed marker that
vanishes is a finished sweep rather than a lost file, and is left out without a wait. The same gate
holds it to the engine's `RunPaths`.
"""

from __future__ import annotations

import enum
import errno
import os
import re
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import NamedTuple

from waits import timeout

#: The shape of a name a writer stages under, by the two conventions such names follow: a
#: `.tmp` or `.partial` component after the record's own name, or a hidden name ending in
#: the writer's number. A durable dotfile such as `.lock` is neither.
STAGING_NAME = re.compile(r"[^.]\.(?:tmp|partial)(?:\.|$)|^\..+\.\d+$")

#: How long a vanished entry is given to come back under its name before its absence is
#: reported, in unscaled seconds; `snapshot_run` scales it like every wall-clock guard in
#: this tier. A stable name goes and returns when a lock is released and re-claimed, and
#: the re-claim is a journaled write that a loaded host can stall for seconds, so a short
#: grace blames the file for the host. Only a copy that is already failing spends it.
VANISH_GRACE = 10.0

#: The records a live driver writes when some work starts and removes when it ends, each
#: relative to the run directory it keeps them in, at the pinned engine release:
#: `maintenance.json`, which `RunPaths::maintenance` names and the driver takes back when
#: its pool-maintenance sweep is joined. A sweep over a registry holding nothing ends
#: within moments, so its marker is routinely listed and gone by its copy's turn, and
#: waiting for it to come back waits for the next sweep. A file of the same name deeper
#: in the tree is nothing the driver takes back, and is waited for like any record.
MARKERS = frozenset({"maintenance.json"})

RE_READ_INTERVAL = 0.001


class Snapshot(NamedTuple):
    """What one copy left out and what it had to re-read, each relative to the source."""

    excluded: tuple[str, ...]
    re_read: tuple[str, ...]
    withdrawn: tuple[str, ...] = ()


def is_staging_name(name: str) -> bool:
    """Whether `name` is one an atomic writer stages under and never leaves behind."""
    return STAGING_NAME.search(name) is not None


def snapshot_run(source: Path, destination: Path, *, vanish_grace: float | None = None) -> Snapshot:
    """Copy `source` to `destination` from one listing, leaving every staging file out.

    Each directory is listed exactly once, and the listing is what gets copied: an entry
    that appears afterwards is not part of the snapshot, and a staging name in the listing
    is dropped rather than copied, since by the time its turn comes it has been renamed
    into the record it was staging for. A listed file whose name is gone by its turn, and
    which the run now holds under another, was staged under a name of some other shape and
    is left out the same way. Any other listed entry that has vanished by its turn is
    re-read on its own — copied once it is back under its name, and reported by name if
    it is not within the grace — because a stable file the listing found and the copy
    lost is exactly the silent hole a snapshot must not paper over.

    `vanish_grace` is that wait in seconds. Left unset it is `VANISH_GRACE` scaled like
    every hang guard in this tier; a caller whose subject is the wait *expiring* names its
    own, unscaled, because a deadline whose expiry is the behaviour under test belongs at
    the call site rather than behind a scale factor.

    `destination` is created here and must not exist beforehand, the way `copytree`'s
    must not. The report says which staged records were left out, which entries were
    re-read, and which markers were withdrawn between the listing and their copy, so a
    journey can say what its copy did.
    """
    grace = timeout(VANISH_GRACE) if vanish_grace is None else vanish_grace
    excluded: list[str] = []
    re_read: list[str] = []
    withdrawn: list[str] = []
    _snapshot_directory(source, destination, source, grace, excluded, re_read, withdrawn)
    return Snapshot(excluded=tuple(excluded), re_read=tuple(re_read), withdrawn=tuple(withdrawn))


def _snapshot_directory(
    source: Path,
    destination: Path,
    root: Path,
    grace: float,
    excluded: list[str],
    re_read: list[str],
    withdrawn: list[str],
) -> None:
    """One directory of the snapshot, recursing into the directories its listing holds."""
    with os.scandir(source) as listing:
        entries = list(listing)
    stable = []
    for entry in entries:
        if is_staging_name(entry.name):
            excluded.append(str(Path(entry.path).relative_to(root)))
        else:
            stable.append(entry)
    destination.mkdir(parents=True)
    directories = [entry for entry in stable if entry.is_dir(follow_symlinks=False)]
    files = [entry for entry in stable if not entry.is_dir(follow_symlinks=False)]
    with _pinned(files) as pins:
        for entry in files:
            target = destination / entry.name
            relative = str(Path(entry.path).relative_to(root))
            if relative in MARKERS:
                try:
                    shutil.copy2(entry.path, target, follow_symlinks=False)
                except FileNotFoundError:
                    withdrawn.append(relative)
                continue
            match _copy_entry(Path(entry.path), target, grace, root, pins.get(entry.name)):
                case Copied.AT_ONCE:
                    pass
                case Copied.RE_READ:
                    re_read.append(relative)
                case Copied.RENAMED_AWAY:
                    excluded.append(relative)
    for entry in directories:
        target = destination / entry.name
        _snapshot_directory(Path(entry.path), target, root, grace, excluded, re_read, withdrawn)


class Copied(enum.Enum):
    """How one listed file's copy went."""

    AT_ONCE = enum.auto()
    RE_READ = enum.auto()
    RENAMED_AWAY = enum.auto()


@contextmanager
def _pinned(entries: list[os.DirEntry[str]]) -> Iterator[dict[str, int]]:
    """Hold each listed file open without reading it, by name, for the block's duration.

    A held file keeps its inode from being given to another, so finding that inode under a
    different name later says it is this very file. One already gone has no pin.
    """
    pins: dict[str, int] = {}
    try:
        for entry in entries:
            with suppress(FileNotFoundError):
                pins[entry.name] = os.open(entry.path, os.O_PATH | os.O_NOFOLLOW)
        yield pins
    finally:
        for pin in pins.values():
            os.close(pin)


def _renamed_away(pin: int, root: Path) -> bool:
    """Whether the file `pin` holds is somewhere under `root`, its listed name being gone."""
    held = os.fstat(pin)
    if held.st_nlink == 0:
        return False
    for directory, _, names in os.walk(root):
        for name in names:
            with suppress(FileNotFoundError):
                if os.path.samestat(held, os.lstat(os.path.join(directory, name))):
                    return True
    return False


def _copy_entry(entry: Path, target: Path, grace: float, root: Path, pin: int | None) -> Copied:
    """Copy one listed file, re-reading it if it vanished after its listing.

    A vanished file the run holds under another name was renamed away, and is left out
    without a wait. Otherwise the re-read is the entry alone: a `copy2` that fails with
    `ENOENT` is tried again on the same name, every `RE_READ_INTERVAL`, until it goes
    through or the grace runs out — a name that comes back and goes again before its copy
    is simply tried once more, and a name that is back is copied whatever the clock says.
    Only a copy that is still failing when the grace is spent is refused, as a
    `FileNotFoundError` naming the file and saying that it vanished after its listing and
    stayed gone, chained to the first failure: the bare re-raise this replaced carried the
    first attempt's traceback, which read as the first `open` escaping the wait rather than
    the wait ending. Nothing here re-lists the directory or re-copies a neighbour.
    """
    try:
        shutil.copy2(entry, target, follow_symlinks=False)
    except FileNotFoundError as vanished:
        first = vanished
    else:
        return Copied.AT_ONCE
    if pin is not None and _renamed_away(pin, root):
        return Copied.RENAMED_AWAY
    deadline = time.monotonic() + grace
    while True:
        time.sleep(RE_READ_INTERVAL)
        try:
            shutil.copy2(entry, target, follow_symlinks=False)
        except FileNotFoundError:
            if time.monotonic() >= deadline:
                raise FileNotFoundError(
                    errno.ENOENT,
                    f"vanished after its listing and was not back within {grace:.0f}s",
                    str(entry),
                ) from first
        else:
            return Copied.RE_READ
