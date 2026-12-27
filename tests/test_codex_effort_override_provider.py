"""The installed Codex still lets the follow-up role turn `reasoning_effort_override` off.

With that feature on, the role's turn ends having verified nothing of its batch
(`docs/onejudge-integration.md`), and every other journey only checks that oneharness
forwards the setting, which it would do for one Codex has dropped. This gate asks the
installed Codex itself, with no paid turn: `codex features list` prints each feature's
state under the arguments it is given. A renamed feature is refused by some releases
(0.180.0) and ignored by others (0.159.2), so what catches one everywhere is the listing no
longer naming it. Its subject is outside this workspace and every cache key, hence
`reads_checkouts`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
from command_ceiling import CODEX_EFFORT_OVERRIDE

from orchestrator.root import REPO_ROOT

# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] `reads_checkouts` is
# this repository's tier mechanism rather than a shortcut around one: it routes a test
# to the uncached target `orchestrator:test-checkouts`, the tier that exists because no
# key over this workspace can describe state outside it, and the installed `codex` is such
# state. `tests/tree_scans/test_nx_cache_scope.py` holds the selectors to a partition.
# llmlint: ignore-block[shell_test_tiers_stay_split] Same site, same reason; and this is
# a pytest gate over an installed provider, not a shell test suite.
pytestmark = pytest.mark.reads_checkouts

FALLBACK = (
    'docs/onejudge-integration.md names the measured fallback, `reasoning = "medium"` under '
    "[harness.codex] in oneharness.follow-up.toml"
)


def _follow_up_codex_args() -> list[str]:
    """The role file's own list, which replaces any inherited one whole."""
    role = tomllib.loads((REPO_ROOT / "oneharness.follow-up.toml").read_text(encoding="utf-8"))
    args: list[str] = role["harness"]["codex"]["args"]
    return args


def _assert_effort_override_off(codex_home: Path, args: list[str]) -> None:
    """Fail unless the installed Codex, given ``args``, lists the feature as off.

    ``codex_home`` is an empty one, so the host's own Codex configuration cannot turn the
    feature off in the arguments' place.
    """
    codex = shutil.which("codex")
    assert codex is not None, "no codex on this host's PATH, which oneharness spawns it from"
    listed = subprocess.run(
        [codex, "features", "list", *args],
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
        env={**os.environ, "CODEX_HOME": str(codex_home)},
    )
    assert listed.returncode == 0, f"codex refused {args}: {listed.stderr}\n{FALLBACK}"
    _assert_listed_off(listed.stdout)


def _assert_listed_off(listing: str) -> None:
    """Fail unless ``listing``, one `<name>  <stage>  <state>` line a feature, has it off."""
    states = [
        words[-1]
        for words in map(str.split, listing.splitlines())
        if words and words[0] == CODEX_EFFORT_OVERRIDE
    ]
    assert states, f"codex no longer lists {CODEX_EFFORT_OVERRIDE}; {FALLBACK}"
    assert states == ["false"], f"codex reports {CODEX_EFFORT_OVERRIDE} as {states}; {FALLBACK}"


def test_the_follow_up_roles_arguments_turn_the_effort_override_off(tmp_path: Path) -> None:
    _assert_effort_override_off(tmp_path, _follow_up_codex_args())


@pytest.mark.parametrize(
    ("setting", "refusal"),
    [
        (f"features.{CODEX_EFFORT_OVERRIDE}=true", r"reports reasoning_effort_override as"),
        (f'features.{CODEX_EFFORT_OVERRIDE}="off"', r"codex refused"),
    ],
    ids=["left-on", "not-a-boolean"],
)
def test_a_setting_that_does_not_turn_it_off_fails_the_check(
    tmp_path: Path, setting: str, refusal: str
) -> None:
    with pytest.raises(AssertionError, match=refusal):
        _assert_effort_override_off(tmp_path, ["-c", setting])


def test_a_listing_without_the_feature_fails_the_check() -> None:
    with pytest.raises(AssertionError, match="no longer lists"):
        _assert_listed_off("apps    stable    true\n")


# llmlint: ignore-end[shell_test_tiers_stay_split]
# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]
