"""A journey polling the `gh` double's change requests never reads one half written.

The double rewrites a record while a journey polls it, and a poll landing between an
in-place rewrite's truncation and its write read an empty file and failed the journey.
A handle opened before the rewrite makes that window deterministic: it still reads the
whole earlier record only when the new one was moved into place.
"""

from __future__ import annotations

import json
from pathlib import Path

import fake_gh


def test_a_reader_already_holding_a_record_keeps_it_whole_through_a_rewrite(
    tmp_path: Path,
) -> None:
    opened = fake_gh.hold(
        tmp_path, fake_gh.REPOSITORY, number=1, head="work", head_sha="0" * 40, draft=True
    )
    records = fake_gh.records(tmp_path, fake_gh.REPOSITORY)
    with (records / "pr-1.json").open(encoding="utf-8") as reader:
        closed = fake_gh.close(tmp_path, fake_gh.REPOSITORY, number=1)
        assert json.loads(reader.read()) == opened

    assert closed["state"] == "CLOSED"
    assert [json.loads(path.read_text(encoding="utf-8")) for path in records.iterdir()] == [closed]
