"""A plan node's skills, checked by the pinned engine over this host's own node graph.

A project of its own, keyed on only what it reads, because each test runs the installed
engine: a cost no unrelated edit to the orchestrator package or this host's prose should pay.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import yaml

from orchestrator import npm_installs
from orchestrator.root import REPO_ROOT

#: The graph every dispatched plan node runs under unless its node names another.
NODE_SCOPE_GRAPH = REPO_ROOT / "graphs" / "node-scope.yaml"
#: The planner's prompt, and where it tells a planner a repository keeps its skills.
PLANNER_PERSONA = REPO_ROOT / "personas" / "planner.yaml"
SKILL_PATHS_THE_PLANNER_IS_TOLD = (
    ".agents/skills/<name>/SKILL.md",
    ".claude/skills/<name>/SKILL.md",
)


def _check_a_node_naming(skill: str, launch: Path) -> subprocess.CompletedProcess[str]:
    """The pinned engine's `plan check` over a one-node plan whose node names ``skill``.

    A direct node of a local Markdown plan under ``launch``, so its skills are located
    from that launch directory and no registry is asked for a checkout, and the graph is
    this host's own rather than the one the engine ships.
    """
    plans = launch / "plans"
    (plans / "projects").mkdir(parents=True, exist_ok=True)
    (plans / "tasks").mkdir(exist_ok=True)
    (launch / "onetaskgraph.yaml").write_text(
        "default_sources: [scratch]\n"
        "sources:\n  scratch:\n    plugin: local-md\n    config:\n      root: plans\n",
        encoding="utf-8",
    )
    (plans / "projects" / "skills.md").write_text(
        "---\ntitle: Skills\nstatus: todo\nmetadata:\n  onepipeline.schema_version: 3\n---\n"
        "A one-node plan.\n",
        encoding="utf-8",
    )
    (plans / "tasks" / "cut.md").write_text(
        "---\ntitle: Cut a release\nstatus: todo\nproject: skills\nmetadata:\n"
        "  onepipeline.id: cut\n  onepipeline.persona: engineer\n"
        f"  onepipeline.skills:\n  - {skill}\n---\n"
        "Cut the release.\n\n## Acceptance criteria\n\n- The release is cut.\n",
        encoding="utf-8",
    )
    environment = {
        name: value for name, value in os.environ.items() if not name.startswith("ONEPIPELINE_")
    }
    return subprocess.run(  # noqa: S603 - the engine this checkout's lockfile installs
        [str(npm_installs.ENGINE), "plan", "check", "scratch:skills"],
        cwd=launch,
        env={**environment, "ONEPIPELINE_NODE_GRAPH": str(NODE_SCOPE_GRAPH)},
        capture_output=True,
        text=True,
        check=False,
    )


def test_this_hosts_node_graph_carries_a_nodes_skills_to_its_worker(tmp_path: Path) -> None:
    """A plan node naming a repository skill loads over this host's own node-scope graph.

    The engine applies a node's `skills` as its worker member's `required_skills`, which a
    graph takes only from the schema version that field arrived in, so a host graph left
    behind refuses every plan that names a skill, the planner's own included. Asked of the
    pinned engine's real `plan check` rather than of the graph's `version:` line, because
    what matters is that the engine can apply the override, and the same check is what
    refuses a skill the repository lacks, naming the node and the skill. The paths that
    refusal searched are the ones `personas/planner.yaml` tells a planner to confirm a
    skill under, so the prompt cannot name a place the engine does not look.
    """
    skill = tmp_path / ".agents" / "skills" / "cut-release" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(
        "---\nname: cut-release\ndescription: Cut a release.\n---\nBump the version.\n",
        encoding="utf-8",
    )

    held = _check_a_node_naming("cut-release", tmp_path)
    assert held.returncode == 0, (
        f"{NODE_SCOPE_GRAPH.relative_to(REPO_ROOT)} cannot carry a node's skills on the "
        f"pinned engine, so no plan naming one launches here: {held.stdout.strip()}"
    )

    lacking = _check_a_node_naming("publish-crate", tmp_path)
    assert lacking.returncode != 0, "a node naming a skill its repository lacks was accepted"
    assert "node 'cut'" in lacking.stdout, lacking.stdout
    assert "skill `publish-crate` was not found" in lacking.stdout, lacking.stdout

    prompt = yaml.safe_load(PLANNER_PERSONA.read_text(encoding="utf-8"))["system_prompt"]
    assert "`onepipeline.skills`" in prompt, "the planner is not told the metadata key"
    for stated in SKILL_PATHS_THE_PLANNER_IS_TOLD:
        assert f"`{stated}`" in prompt, f"the planner's prompt no longer names {stated}"
        searched = tmp_path / stated.replace("<name>", "publish-crate")
        assert str(searched) in lacking.stdout, (
            f"the planner is told a repository skill may sit at {stated}, and the pinned "
            f"engine did not search {searched}: {lacking.stdout}"
        )
