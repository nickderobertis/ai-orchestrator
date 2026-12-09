"""Each sealed-agent skill's paid `skilltest` cases run behind an edge of their own.

A skill's cases spend API-key turns, so its Nx project must be re-run by a change to that
skill alone — its own `skills/<name>/` directory, the two configs every skill's cases share and
the runner every skill's target calls — never by an unrelated change, and never by the gate.
These read each skill's real `project.json` and the real `check` and `gate` recipes.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest
from nx_inputs import SKILL_PROJECTS

ROOT = Path(__file__).parents[2]
SKILLS = sorted(path.parent for path in (ROOT / "skills").glob("*/SKILL.md"))
SHARED_INPUTS = {
    "{workspaceRoot}/skills/skilltest.yaml",
    "{workspaceRoot}/skills/skilltest.oneharness.toml",
    "{workspaceRoot}/scripts/skilltest-sealed.sh",
}
#: The recipes whose targets `just gate` runs: its own body, and the `check` it calls.
GATE_RECIPES = ("gate", "check")

pytestmark = [pytest.mark.reads_docs]


def _project(skill: Path) -> dict[str, object]:
    loaded: dict[str, object] = json.loads((skill / "project.json").read_text(encoding="utf-8"))
    return loaded


def _recipe(name: str) -> str:
    """The body of one `justfile` recipe: its header line up to the next blank line."""
    text = (ROOT / "justfile").read_text(encoding="utf-8")
    found = re.search(rf"^{name}\b[^\n]*:\n(?P<body>(?:[ \t]+[^\n]*\n)+)", text, re.MULTILINE)
    assert found is not None, f"the justfile no longer declares the `{name}` recipe"
    return found["body"]


def test_every_skill_is_a_project_of_its_own() -> None:
    """Each `skills/<name>/SKILL.md` has its own `skill-<name>` project, catalogued as one."""
    assert {_project(skill)["name"]: f"skills/{skill.name}" for skill in SKILLS} == SKILL_PROJECTS
    assert len(SKILL_PROJECTS) == 3


@pytest.mark.parametrize("skill", SKILLS, ids=lambda skill: skill.name)
def test_a_skills_cases_take_inputs_only_from_that_skill_and_the_shared_files(
    skill: Path,
) -> None:
    project = _project(skill)
    targets = project["targets"]
    assert isinstance(targets, dict) and set(targets) == {"skilltest"}
    target = targets["skilltest"]
    assert target["command"] == f"scripts/skilltest-sealed.sh {skill.name}"
    assert set(target["inputs"]) == {"{projectRoot}/**/*", *SHARED_INPUTS}
    assert "dependsOn" not in target
    assert "implicitDependencies" not in project
    assert "namedInputs" not in project


def test_the_gate_runs_no_skilltest_target() -> None:
    selected = {
        name
        for recipe in GATE_RECIPES
        for listed in re.findall(r"\s-t\s+([\w,-]+)", _recipe(recipe))
        for name in listed.split(",")
    }
    assert selected, "the gate's recipes no longer name the targets they run with `-t`"
    assert "skilltest" not in selected
    assert "just skilltest" not in _recipe("gate") + _recipe("check")


def test_the_hook_refuses_a_failed_selection_and_runs_exactly_the_selected_skills() -> None:
    """Driving the hook would spend sealed turns, so its two lines of wiring are read here.

    A selector that fails must stop the push rather than read as "no skill changed", which
    a process substitution would do silently; and `just skilltest` gets the names the
    selector printed, one argument each.
    """
    hook = (ROOT / ".githooks" / "pre-push").read_text(encoding="utf-8")
    assert re.search(
        r'selection=\$\("\$hook_root/scripts/pre-push-skills-needed\.sh" "\$comparison" '
        r'<"\$updates"\) \|\| \{\n[^}]*\n  exit 1\n\}',
        hook,
    ), "the hook no longer refuses the push when the skills selector fails"
    assert 'mapfile -t skills <<<"$selection"' in hook
    assert 'just skilltest "${skills[@]}"' in hook
    assert "<(" not in hook.split("pre-push-skills-needed.sh", 1)[1].split("fi\n", 1)[0]


def _variant_model(config: str, harness: str) -> str:
    """The `model` a role config's `primary` identity of ``harness`` states."""
    declared = tomllib.loads((ROOT / config).read_text(encoding="utf-8"))["harness"][harness]
    model = declared.get("variant", {}).get("primary", {}).get("model") or declared["model"]
    assert isinstance(model, str)
    return model


def test_the_cases_run_on_the_workers_models_and_are_judged_on_the_judges() -> None:
    """The runner's harness/model pairs and the shared judge model restate role configs."""
    runner = (ROOT / "scripts" / "skilltest-sealed.sh").read_text(encoding="utf-8")
    found = re.search(r"^pairs=\((?P<pairs>[^)]*)\)$", runner, re.MULTILINE)
    assert found is not None, "scripts/skilltest-sealed.sh no longer declares its `pairs`"
    pairs = dict(pair.split() for pair in re.findall(r'"([^"]+)"', found["pairs"]))
    assert pairs == {
        harness: _variant_model("oneharness.identities.toml", harness)
        for harness in ("claude-code", "codex")
    }
    shared = (ROOT / "skills" / "skilltest.yaml").read_text(encoding="utf-8")
    judge = re.search(r"^judge_model: (?P<model>\S+)$", shared, re.MULTILINE)
    assert judge is not None
    assert judge["model"] == _variant_model("oneharness.judge.toml", "claude-code")
