"""`scripts/pre-push-skills-needed.sh`: which skills' paid `skilltest` cases a push runs.

Each skill's cases spend API-key turns, so the pre-push hook runs a skill's `skilltest`
target only when the pushed range touches that skill's inputs: its own `skills/<name>/`
directory, or one of the files every skill's cases share: the two shared configs and the
runner every skill's target calls. These cases drive the real
selector, beside the real `scripts/pre-push-paths-touched.sh` it delegates to, over ranges
of a temporary repository laid out like `skills/`, with the ref updates Git hands the hook.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import git

ROOT = Path(__file__).parents[2]
SELECTOR = "scripts/pre-push-skills-needed.sh"
SKILLS = ("alpha", "beta", "gamma")
SHARED = (
    "skills/skilltest.yaml",
    "skills/skilltest.oneharness.toml",
    "scripts/skilltest-sealed.sh",
)

pytestmark = [pytest.mark.reads_docs]


def _repository(path: Path) -> tuple[Path, str]:
    """A repository holding the two selector scripts and three skills, and its first commit."""
    git("init", "-q", "--initial-branch", "main", str(path))
    for script in (SELECTOR, "scripts/pre-push-paths-touched.sh"):
        target = path / script
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / script, target)
    for name in SKILLS:
        (path / "skills" / name / "cases").mkdir(parents=True)
        (path / "skills" / name / "SKILL.md").write_text(f"# {name}\n", encoding="utf-8")
        (path / "skills" / name / "project.json").write_text("{}\n", encoding="utf-8")
    for shared in SHARED:
        (path / shared).write_text("# shared\n", encoding="utf-8")
    (path / "README.md").write_text("readme\n", encoding="utf-8")
    return path, _commit(path, "base")


def _commit(repository: Path, message: str) -> str:
    git("add", "-A", cwd=repository)
    git("commit", "-q", "-m", message, cwd=repository)
    return git("rev-parse", "HEAD", cwd=repository).strip()


def _touch(repository: Path, relative: str) -> str:
    target = repository / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    previous = target.read_text(encoding="utf-8") if target.exists() else ""
    target.write_text(previous + "changed\n", encoding="utf-8")
    return _commit(repository, f"touch {relative}")


def _selected(repository: Path, comparison: str, updates: str) -> list[str]:
    ran = subprocess.run(
        [str(repository / SELECTOR), comparison],
        cwd=repository,
        input=updates,
        text=True,
        capture_output=True,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stderr == ""
    return ran.stdout.splitlines()


def _range(before: str, after: str) -> str:
    return f"refs/heads/main {after} refs/heads/main {before}\n"


@pytest.mark.parametrize("shared", SHARED)
def test_a_range_touching_a_shared_file_selects_every_skill(tmp_path: Path, shared: str) -> None:
    repository, base = _repository(tmp_path / "repo")
    after = _touch(repository, shared)
    assert _selected(repository, base, _range(base, after)) == list(SKILLS)


@pytest.mark.parametrize("name", SKILLS)
def test_a_range_touching_one_skill_selects_that_skill_alone(tmp_path: Path, name: str) -> None:
    repository, base = _repository(tmp_path / "repo")
    after = _touch(repository, f"skills/{name}/cases/new-case.yaml")
    assert _selected(repository, base, _range(base, after)) == [name]


def test_a_range_touching_no_skill_input_selects_none(tmp_path: Path) -> None:
    repository, base = _repository(tmp_path / "repo")
    after = _touch(repository, "README.md")
    after = _touch(repository, "skills/README.md")
    assert _selected(repository, base, _range(base, after)) == []


def test_each_ref_update_is_read_and_a_new_branch_compares_against_the_base(
    tmp_path: Path,
) -> None:
    """Two updates in one push: an unchanged branch and a new one touching `beta`."""
    repository, base = _repository(tmp_path / "repo")
    ordinary = _touch(repository, "README.md")
    touched = _touch(repository, "skills/beta/SKILL.md")
    updates = _range(base, ordinary) + f"refs/heads/topic {touched} refs/heads/topic {'0' * 40}\n"
    assert _selected(repository, base, updates) == ["beta"]


def test_an_unusable_comparison_or_update_exits_2_naming_the_fix(tmp_path: Path) -> None:
    repository, base = _repository(tmp_path / "repo")
    for comparison, updates, said in (
        ("not-a-revision", "", "not a commit"),
        (base, f"refs/heads/main {base}\n", "invalid ref update"),
    ):
        ran = subprocess.run(
            [str(repository / SELECTOR), comparison],
            cwd=repository,
            input=updates,
            text=True,
            capture_output=True,
            check=False,
        )
        assert ran.returncode == 2, ran
        assert said in ran.stderr and ran.stdout == ""
