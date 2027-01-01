"""A checkout running the real planning recipes over the real store, with the engine traced.

Shared by the journeys that read what `just plan`, `just finish-plan` and `just orchestrate`
hand the engine: `test_plan_names_e2e.py`, which holds the names they store and launch under,
and `test_parent_labels_e2e.py`, which holds the group and labels each launch names. The
recipes, their wrapper scripts, the shell and the plan store are real; the engine is doubled
at the published CLI's boundary, recording each call's argument vector, since a real
`onepipeline start` would launch agents.

llmlint: ignore-file[e2e_not_mocked] The engine is doubled at the published CLI's boundary,
since a real `onepipeline start` would launch agents; what it records is the argument vector
the recipe handed it, which is what the journeys importing this hold.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import plan_root_variable
from delegation_checkout import ENGINE, PINNED_ENGINE, run_recipe
from delegation_checkout import at as engine_at
from delegation_checkout import delegation_checkout as checkout_for
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

TITLE = "Make run names readable"
NATIVE = "run-names-readable-2026-11-16"
PLAN = f"authoring:{NATIVE}"
BRIEF = "briefs/run-names-readable.yaml"

#: The engine: one JSON argument vector per call, the release the pin names on `--version`,
#: and a flow's program run after its `--`, as the engine's `flow run` runs it — refusing, as
#: the pinned engine does, a `--name` outside the characters a flow id is minted from.
ARGV_RECORDING_ENGINE = f"""#!/usr/bin/env python3
import json, os, re, sys

argv = sys.argv[1:]
with open(os.environ["TRACE_FILE"], "a", encoding="utf-8") as trace:
    trace.write(json.dumps(argv) + "\\n")
match argv:
    case ["--version"]:
        print("onepipeline {PINNED_ENGINE}")
    case ["flow", "run", *rest]:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", rest[rest.index("--name") + 1]):
            sys.exit("error: --name takes letters, digits, `.`, `_` and `-`; nothing was run")
        program = rest[rest.index("--") + 1 :]
        os.execvp(program[0], program)
"""

#: `llmlint rules`, answering the checklist `just plan` composes into the draft's task.
CHECKLIST_LLMLINT = """#!/usr/bin/env bash
printf -- '- **plan_rule**: the plan is written to the checklist.\\n'
"""


def brief(title: str | None) -> str:
    """The brief template's answers for this plan, titled ``title``, or with no title."""
    answers: dict[str, object] = {
        "plan_project": PLAN,
        "user_words": [{"quote": "Name every run by what its plan changes."}],
        "manager_guidance": "A supervisor picks a run out of a truncated list by its first words.",
    }
    if title is not None:
        answers = {"title": title, **answers}
    return json.dumps(answers)


class Bench(NamedTuple):
    """A checkout running the real recipes over the real store, with the engine traced."""

    checkout: Path
    trace: Path
    environment: dict[str, str]


def make_bench(tmp_path: Path) -> Bench:
    """A recorded-launch bench in ``tmp_path``."""
    checkout, trace = checkout_for(tmp_path)
    shutil.copytree(REPO_ROOT / "templates/planning", checkout / "templates/planning")
    shutil.copy2(REPO_ROOT / "templates/brief.md.j2", checkout / "templates/brief.md.j2")
    store = checkout / "node_modules/.bin/onetaskgraph"
    store.write_text(f'#!/bin/sh\nexec {REPO_ROOT / "node_modules/.bin/onetaskgraph"} "$@"\n')
    store.chmod(0o755)
    # `just plan` runs this checkout's own llmlint, from its `.venv`.
    llmlint = checkout / ".venv/bin/llmlint"
    llmlint.write_text(CHECKLIST_LLMLINT)
    llmlint.chmod(0o755)
    Path(engine_at(checkout, ENGINE)).write_text(ARGV_RECORDING_ENGINE)
    (checkout / ".plans").mkdir()
    config_home = tmp_path / "config-home"
    config_home.mkdir()
    environment = {
        plan_root_variable.plugin_name(): "local-md",
        # No user layer of this host's reaches the store: only the authoring root above.
        "XDG_CONFIG_HOME": str(config_home),
        # The manager session `just plan` names as whose words the brief quotes.
        "CLAUDE_CODE_SESSION_ID": "e2e-plan-names",
    }
    return Bench(checkout, trace, environment)


def just(bench: Bench, *arguments: str) -> subprocess.CompletedProcess[str]:
    return run_recipe(bench.checkout, bench.trace, *arguments, env=bench.environment)


def store_json(bench: Bench, *arguments: str) -> dict[str, object]:
    """The real store's JSON answer, over the checkout's authoring root."""
    environment = {
        **os.environ,
        **bench.environment,
        plan_root_variable.name(): str(bench.checkout / ".plans"),
    }
    answered = subprocess.run(  # noqa: S603 - the pinned store this checkout installs
        [
            str(REPO_ROOT / "node_modules/.bin/onetaskgraph"),
            *arguments,
            "--json",
            "--no-interactive",
        ],
        cwd=bench.checkout,
        env=environment,
        text=True,
        capture_output=True,
        timeout=e2e_timeout(120),
        check=False,
    )
    assert answered.returncode == 0, answered.stdout + answered.stderr
    found = json.loads(answered.stdout)
    assert isinstance(found, dict), found
    return found


def engine_calls(bench: Bench) -> list[list[str]]:
    """Every argument vector the doubled engine was handed, in order."""
    if not bench.trace.is_file():
        return []
    return [json.loads(line) for line in bench.trace.read_text(encoding="utf-8").splitlines()]
