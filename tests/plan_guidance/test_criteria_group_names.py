"""The names this host's planning guidance uses for the two criteria groups are the engine's.

`personas/planner.yaml`, `AGENTS.md`'s `amend` paragraph, `scripts/review-plan-item.sh`'s
framing and the criteria rules of `config/plan-checklist.llmlint.yml` each tell a planner or a
judge how to write or read a criterion that names its verifier. The shape they describe is not
this host's: it is the adopted engine's built-in `plan-task`, which declares the one
`acceptance_criteria` list and renders each group under its own heading. So every name these
files use — the variable, its entry keys, its verifier values, the two headings and the
`Check:` line — is read here off what the installed engine declares and what it renders, and a
release that renamed any of them fails here rather than in a plan a judge then misreads.

Read through the pinned engine's own `template resolve` and the locked store's `template
render`, the two commands a planner's task is rendered with.
"""

from __future__ import annotations

import json
import re
import subprocess
from functools import cache

import pytest
import yaml

from orchestrator.root import REPO_ROOT

WRAPPER = str(REPO_ROOT / "scripts" / "onepipeline.sh")
STORE = str(REPO_ROOT / "node_modules" / ".bin" / "onetaskgraph")
#: The engine's own task template, as `template resolve` lists the built-in layer.
BUILT_IN = "onepipeline/plan-task.md.j2"

#: What each file states, by the names it uses. Every name is held to the engine below.
STATED: dict[str, tuple[str, ...]] = {
    "personas/planner.yaml": (
        "`acceptance_criteria`",
        "`merge-path`",
        "`merge_path`",
        "Judge-verified",
        "Merge-path-verified",
    ),
    "AGENTS.md": ("`amend`", "`###\nMerge-path-verified`"),
    "scripts/review-plan-item.sh": ("\\`### Merge-path-verified\\`", "\\`Check:\\`"),
    "config/plan-checklist.llmlint.yml": ("`### Merge-path-verified`", "`Check:`"),
}
#: A group heading as these files spell one, and a verifier value an entry is said to carry.
HEADING = re.compile(r"###\s+([A-Z][\w-]*-verified)")
#: Verifier-shaped: an `entry object` beside the list names one, and any `...-path` value
#: or `judge` is read as one wherever it stands.
VERIFIER_OBJECT = re.compile(r"`([\w-]+-path|judge)`")
#: A key of an entry, as these files name one in backticks beside the list.
ENTRY_KEY = re.compile(r"`(criterion|verifier|check|merge_path|acceptance_criteria)`")


@cache
def _resolved() -> dict[str, object]:
    done = subprocess.run(  # noqa: S603 - this checkout's engine wrapper
        [WRAPPER, "template", "resolve", "plan-task", "--json"],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(done.stdout)


@cache
def _declared() -> dict[str, object]:
    """The engine's own declaration of `acceptance_criteria`, from its front matter."""
    templates = _resolved()["templates"]
    assert isinstance(templates, list)
    (source,) = [t["source"] for t in templates if t["name"] == BUILT_IN]
    front = source.split("---\n", 2)[1]
    variables = yaml.safe_load(front)["variables"]
    return variables["acceptance_criteria"]


def _entry_shapes() -> tuple[set[str], set[str]]:
    """The verifier values the declaration admits, and every key an entry may carry."""
    shapes = _declared()["schema"]["items"]["oneOf"]
    verifiers = {s["properties"]["verifier"]["const"] for s in shapes if s["type"] == "object"}
    keys = {k for s in shapes if s["type"] == "object" for k in s["properties"]}
    return verifiers, keys


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> str:
    """A task the engine's template renders with an entry of each verifier."""
    answers = tmp_path_factory.mktemp("criteria-group-names") / "answers.json"
    answers.write_text(
        json.dumps(
            {
                "what": "W.",
                "why": "Y.",
                "goals": ["G."],
                "user_words": [{"quote": "Q."}],
                "acceptance_criteria": [
                    "A judged one.",
                    {
                        "criterion": "A checked one.",
                        "verifier": "merge-path",
                        "check": "tests/test_x.py",
                        "merge_path": "pre-push",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    done = subprocess.run(  # noqa: S603 - the locked store
        [STORE, "template", "render", "--template-loader", "-", "--answers", str(answers)]
        + ["--no-interactive"],
        cwd=REPO_ROOT,
        input=json.dumps(_resolved()),
        text=True,
        capture_output=True,
        check=True,
    )
    return done.stdout


def _text(path: str) -> str:
    return (REPO_ROOT / path).read_text(encoding="utf-8")


@pytest.mark.parametrize("path", sorted(STATED))
def test_each_file_still_states_the_groups_in_the_names_it_is_held_to(path: str) -> None:
    text = _text(path)
    for name in STATED[path]:
        assert name in text, f"{path} no longer names {name!r} for the criteria groups"


def test_the_engine_declares_the_one_list_and_the_names_the_guidance_uses() -> None:
    declared = _declared()
    assert declared["items"] == "any", declared
    verifiers, keys = _entry_shapes()
    assert verifiers == {"judge", "merge-path"}, verifiers
    assert keys == {"criterion", "verifier", "check", "merge_path"}, keys


#: The `Check:` line the engine renders under each merge-path-verified criterion.
CHECK_LINE = re.compile(
    r"^  Check: `tests/test_x\.py`, run on the merge path by `pre-push`\.$", re.MULTILINE
)


def test_the_engine_renders_the_two_headings_and_the_check_line(rendered: str) -> None:
    assert set(HEADING.findall(rendered)) == {"Judge-verified", "Merge-path-verified"}, rendered
    assert CHECK_LINE.search(rendered), rendered


@pytest.mark.parametrize("path", sorted(STATED))
def test_every_heading_verifier_and_key_a_file_names_is_the_engines(
    path: str, rendered: str
) -> None:
    text = " ".join(_text(path).split())
    verifiers, keys = _entry_shapes()
    named = set(HEADING.findall(text))
    assert named <= set(HEADING.findall(rendered)), (
        f"{path} names a group heading the engine's plan-task never renders: {sorted(named)}"
    )
    for value in VERIFIER_OBJECT.findall(text):
        assert value in verifiers, f"{path} names a `{value}` entry the engine never admits"
    for key in ENTRY_KEY.findall(text):
        assert key in keys | {"acceptance_criteria"}, f"{path} names an entry key `{key}`"
    if "Check:" in text:
        assert "Check:" in rendered, f"{path} names a `Check:` line the engine never renders"


#: The host templates that redeclare the engine's criteria list, each copying its entry schema
#: because onetaskgraph refuses a redeclaration whose shape differs from the base's.
REDECLARED = ("templates/design-doc.md.j2", "templates/follow-up-task.md.j2")


@pytest.mark.parametrize("path", REDECLARED)
def test_a_template_redeclaring_the_criteria_list_copies_the_engines_entry_schema(
    path: str,
) -> None:
    """Each copy is the engine's entry schema exactly, so an engine release that changes an
    entry's shape — a key, a verifier, a constraint — fails here rather than in a render."""
    front = _text(path).split("---\n", 2)[1]
    declared = yaml.safe_load(front)["variables"]["acceptance_criteria"]
    assert declared["items"] == _declared()["items"] == "any", declared
    assert declared["schema"] == _declared()["schema"], (
        f"{path}'s `acceptance_criteria` schema is no longer the engine's `plan-task` entry "
        f"schema:\n{declared['schema']}\n!=\n{_declared()['schema']}"
    )
