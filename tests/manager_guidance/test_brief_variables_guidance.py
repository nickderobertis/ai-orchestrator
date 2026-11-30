"""AGENTS.md's brief step names exactly the variables the brief template declares.

A manager writes a brief as `templates/brief.md.j2`'s answers, handed to `just plan`, and
learns which answers those are from the one step of `AGENTS.md` that says how to write a
brief. The template's front matter is what the recipe renders against, so the two are read
side by side here: a variable added, renamed or dropped on one side and not the other fails.
The brief's `user_words` shape is also the shape every plan task and description answers, so
the three templates declare one schema for it.
"""

from __future__ import annotations

import json
import re

import yaml

from orchestrator.root import REPO_ROOT

AGENTS = REPO_ROOT / "AGENTS.md"
STEP = "2. **Write the planner's brief**"
NEXT_STEP = "3. **Answer its questions while it plans.**"


def _declared(template: str) -> dict[str, dict[str, object]]:
    """``template``'s own front matter's variables, by name, in the order it declares them."""
    text = (REPO_ROOT / "templates" / template).read_text(encoding="utf-8")
    front = yaml.safe_load(text.split("---\n", 2)[1])
    variables = front["variables"]
    assert isinstance(variables, dict), variables
    return variables


def _named_in_agents() -> list[str]:
    """The variables the brief step's opening sentence lists, in its order."""
    text = AGENTS.read_text(encoding="utf-8")
    step = " ".join(text[text.index(STEP) : text.index(NEXT_STEP)].split())
    listed = step.split("handed to `just plan` —", 1)[1].split("—", 1)[0]
    return re.findall(r"`([a-z_]+)`", listed)


def test_agents_md_names_the_brief_templates_variables() -> None:
    declared = list(_declared("brief.md.j2"))
    assert _named_in_agents() == declared, (
        f"AGENTS.md's brief step names {_named_in_agents()}, while templates/brief.md.j2 "
        f"declares {declared}; a manager writes the brief from that step, so change both"
    )


def test_every_template_answering_the_users_words_declares_one_shape() -> None:
    shapes = {
        template: _declared(template)["user_words"]
        for template in ("brief.md.j2", "plan-task.md.j2", "plan-description.md.j2")
    }
    schemas = {template: shape.get("schema") for template, shape in shapes.items()}
    assert len({json.dumps(schema, sort_keys=True) for schema in schemas.values()}) == 1, schemas
    assert all(shape.get("required") is True for shape in shapes.values()), shapes
    assert all("default" not in shape for shape in shapes.values()), shapes
