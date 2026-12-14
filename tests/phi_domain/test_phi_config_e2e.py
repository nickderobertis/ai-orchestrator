"""The `phi` confidentiality domain as the installed oneharness resolves this host's role files.

A node sealed in `phi` must run only on the API-key twins of its role's own harnesses and
models, and every subscription identity must never be handed an API key. Both are
decided by `oneharness.identities.toml` and the role files over it, read here by the
installed `oneharness` — `oneharness config` for the chains it would run, `oneharness
domain show` for the domain's checks, and a real `oneharness run` of every subscription
candidate over a provider that records its environment for what a turn is handed. Only
the provider binary is a stand-in.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, NamedTuple

import pytest
import yaml
from harness_configs import harness_routing
from harness_indirections import established_indirections
from phi_host import render_checkout
from plan_store_credentials import PLAN_STORE_CREDENTIALS
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

INDIRECTION_CALLER = "tests/phi_domain/test_phi_config_e2e.py"
WORKER = "oneharness.toml"
JUDGE = "oneharness.judge.toml"
IDENTITIES = "oneharness.identities.toml"

#: Every role file this host ships that names a chain.
ROLE_CONFIGS = tuple(
    sorted(
        path.name
        for path in REPO_ROOT.glob("oneharness*.toml")
        if "harnesses" in harness_routing(path)
    )
)

#: The API keys no subscription identity may be handed, and the indirections only the
#: twins map them through.
API_KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY")
PHI_KEY_INDIRECTIONS = ("ORCHESTRATOR_PHI_ANTHROPIC_API_KEY", "ORCHESTRATOR_PHI_OPENAI_API_KEY")

#: The roles whose turn reads the plan store, so keeps both of its credentials, and the
#: board-live worker, which keeps the board token alone.
PLAN_STORE_CONFIGS = (
    "oneharness.design-doc.toml",
    "oneharness.design-doc-judge.toml",
    "oneharness.follow-up.toml",
)
BOARD_LIVE = ("oneharness.board-live.toml", "GH_PROJECTS_TOKEN")

#: Item 3c's commands, each granted by the absolute path the path helper exports.
GRANTED_COMMANDS = (
    "GIT",
    "JUST",
    "UV",
    "ONEANONYMIZER",
    "RG",
    "GREP",
    "FIND",
    "LS",
    "CAT",
    "HEAD",
    "TAIL",
    "WC",
    "DIFF",
    "SED",
    "JQ",
)
BASH_RULES = [
    *(f"Bash($ORCHESTRATOR_PHI_BIN_{name}:*)" for name in GRANTED_COMMANDS),
    "Bash($ORCHESTRATOR_ASK_MANAGER:*)",
    "Bash($ORCHESTRATOR_DECLINE_RULING:*)",
    "Bash($ORCHESTRATOR_FOLLOW_UP_DRAFT:*)",
    # Item 4b's quick scan, a sealed worker's own fast check.
    "Bash($PHI_QUICK_SCAN:*)",
]
ITEM_3C = ["Read", "Edit", "Write", "Grep", "Glob", *BASH_RULES]
GRANTED_VARIABLE = re.compile(r"Bash\(\$(?P<name>[A-Z_][A-Z0-9_]*):\*\)")

EXPORT_KINDS = ("branch", "question", "proposal", "reply", "follow-up")
TWINS = {
    "claude-code:api-key": "claude-opus-5-5",
    "claude-code:api-key-sonnet": "claude-sonnet-5",
    "codex:api-key": "gpt-6.1-sol",
}


class Sealed(NamedTuple):
    config: str
    chain: list[str]


SEALED = (
    Sealed(WORKER, ["claude-code:api-key", "codex:api-key"]),
    Sealed(JUDGE, ["codex:api-key", "claude-code:api-key-sonnet"]),
)


def _resolved(oneharness_bin: str, config: str, *, domain: str | None = None) -> Any:
    env = {key: value for key, value in os.environ.items() if not key.startswith("ONEHARNESS_")}
    if domain is not None:
        env["ONEHARNESS_DOMAIN"] = domain
    shown = subprocess.run(
        [oneharness_bin, "config", "--config", str(REPO_ROOT / config), "--format", "json"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=e2e_timeout(60),
        check=False,
    )
    assert shown.returncode == 0, shown.stderr
    return json.loads(shown.stdout)


def _variant(resolved: Any, identity: str) -> Any:
    harness, _, variant = identity.partition(":")
    return resolved["harness"][harness]["variant"][variant]


def _model(resolved: Any, identity: str) -> str:
    harness, _, _ = identity.partition(":")
    model = _variant(resolved, identity)["model"]["value"]
    return str(model or resolved["harness"][harness]["model"]["value"])


@pytest.mark.parametrize("sealed", SEALED, ids=[sealed.config for sealed in SEALED])
def test_a_sealed_role_runs_only_on_the_twins_of_its_own_harnesses_and_models(
    oneharness_bin: str, sealed: Sealed
) -> None:
    unsealed = _resolved(oneharness_bin, sealed.config)
    resolved = _resolved(oneharness_bin, sealed.config, domain="phi")

    assert resolved["domain"]["value"] == "phi"
    assert resolved["harnesses"]["value"] == sealed.chain
    assert {identity: _model(resolved, identity) for identity in sealed.chain} == {
        identity: TWINS[identity] for identity in sealed.chain
    }
    originals = unsealed["harnesses"]["value"]
    replaced = {row["original"]: row["resolved"] for row in resolved["domain_replacements"]}
    assert set(replaced) == set(originals)
    for original, twin in replaced.items():
        assert twin.partition(":")[0] == original.partition(":")[0], (original, twin)
        assert _model(resolved, twin) == _model(unsealed, original), (original, twin)

    assert unsealed["domain"]["value"] is None
    assert unsealed["domain_replacements"] == []
    assert len(originals) == 7
    assert not set(originals) & set(TWINS)


def test_no_role_file_of_its_own_serves_the_domain() -> None:
    assert sorted(REPO_ROOT.glob("oneharness.phi*.toml")) == []


def test_each_twin_grants_item_3c_and_the_quick_scan_and_the_judge_its_bash_rules_alone(
    oneharness_bin: str,
) -> None:
    """The worker's twins carry the five file tools; the read-only judge's carry none.

    A sealed `read-only` run grants only `Bash(<absolute path>)` rules and refuses the whole
    run for any other, so the supervisor's role restates its two twins without the file
    tools, which reading under `read-only` does not need (manager ruling c205.0).
    """
    worker = _resolved(oneharness_bin, WORKER)
    judge = _resolved(oneharness_bin, JUDGE)

    for identity in TWINS:
        assert _variant(worker, identity)["allowed_tools"]["value"] == ITEM_3C, identity
    for identity in ("codex:api-key", "claude-code:api-key-sonnet"):
        assert _variant(judge, identity)["allowed_tools"]["value"] == BASH_RULES, identity


def test_every_granted_command_resolves_to_an_absolute_path() -> None:
    """Each `$X` a twin grants is exported, absolute, by the helpers a dispatch sources."""
    names = [GRANTED_VARIABLE.fullmatch(rule) for rule in BASH_RULES]
    script = (
        ". scripts/phi-sealed-env.sh && export_phi_sealed_environment phi-config-test && "
        ". scripts/decline-ruling-env.sh && export_decline_ruling phi-config-test && "
        ". scripts/ask-manager-env.sh && export_ask_manager phi-config-test && "
        + " && ".join(
            f'printf "%s=%s\\n" {found["name"]} "${{{found["name"]}-}}"'
            for found in names
            if found is not None
        )
    )
    shown = subprocess.run(
        ["bash", "-c", script],
        cwd=REPO_ROOT,
        env={key: value for key, value in os.environ.items() if not key.startswith("ORCHESTRATOR_")}
        | {
            # What `scripts/onepipeline.sh` exports for every launch, as it spells it.
            "ORCHESTRATOR_FOLLOW_UP_DRAFT": str(REPO_ROOT / "scripts" / "follow-up-draft.sh"),
        },
        capture_output=True,
        text=True,
        timeout=e2e_timeout(30),
        check=False,
    )
    assert shown.returncode == 0, shown.stderr
    values = dict(line.partition("=")[::2] for line in shown.stdout.splitlines())
    assert len(values) == len(BASH_RULES)
    assert all(Path(value).is_absolute() for value in values.values()), values
    assert values["PHI_QUICK_SCAN"] == str(REPO_ROOT / "scripts" / "phi-quick-scan.sh")


PHI_GRAPH = "graphs/phi-node-scope.yaml"


def test_the_phi_node_graph_validates_with_the_reviewer_and_the_scan_as_its_judges(
    oneagentgraph_bin: str,
) -> None:
    """`graphs/phi-node-scope.yaml` is `node-scope`'s worker sealed in `phi`, judged by the
    supervisor's harness config and the `phi-scan` command judge, and nothing else."""
    validated = subprocess.run(
        [oneagentgraph_bin, "validate", str(REPO_ROOT / PHI_GRAPH)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=e2e_timeout(60),
        check=False,
    )
    assert validated.returncode == 0, validated.stderr
    graph = yaml.safe_load((REPO_ROOT / PHI_GRAPH).read_text(encoding="utf-8"))
    plain = yaml.safe_load((REPO_ROOT / "graphs/node-scope.yaml").read_text(encoding="utf-8"))
    worker = graph["members"]["worker"]

    assert list(graph["members"]) == ["worker"]
    assert worker["domain"] == "phi"
    assert worker["judge"] == [
        {"oneharness_config": "../oneharness.judge.toml"},
        {"command": ["../scripts/phi-scan.sh"], "label": "phi-scan"},
    ]
    assert (REPO_ROOT / "graphs" / worker["judge"][1]["command"][0]).resolve() == (
        REPO_ROOT / "scripts" / "phi-scan.sh"
    )
    # A sealed worker runs on its twins' allowlist, which `bypass` would override.
    assert worker["mode"] == "default"
    unsealed = {
        key: value for key, value in worker.items() if key not in {"domain", "judge", "mode"}
    }
    assert unsealed == {
        key: value
        for key, value in plain["members"]["worker"].items()
        if key not in {"judge", "mode"}
    }


def test_the_installed_oneagentgraph_seals_the_phi_graphs_worker_in_phi(
    tmp_path: Path, oneagentgraph_bin: str
) -> None:
    """Outside an uninitialized domain, refuse the graph naming its worker's domain.

    A provisioned host can open a sealed live area for an outside caller. Render the
    declaration with fresh root/key paths so this refusal never depends on host setup
    or attempts to open the host's real phi store.
    """
    checkout = render_checkout(
        tmp_path / "checkout", tmp_path / "domain", tmp_path / "phi.key", tmp_path / "skills"
    )
    worktree = tmp_path / "work"
    worktree.mkdir()
    env = {key: value for key, value in os.environ.items() if not key.startswith("ONEHARNESS_")}
    ran = subprocess.run(
        [
            oneagentgraph_bin,
            "run",
            str(checkout / PHI_GRAPH),
            "--task",
            "x",
            "--dir",
            str(worktree),
        ],
        cwd=checkout,
        env=env
        | {
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "ONEAGENTGRAPH_STATE_DIR": str(tmp_path / "graph-state"),
        },
        capture_output=True,
        text=True,
        timeout=e2e_timeout(60),
        check=False,
    )

    assert ran.returncode != 0
    assert re.search(r'member "worker" .*domain "phi"', ran.stderr), ran.stderr
    assert '"member-started"' not in ran.stdout


def test_the_domain_declares_exactly_its_two_blocking_checks_on_every_kind(
    oneharness_bin: str,
) -> None:
    shown = subprocess.run(
        [oneharness_bin, "domain", "show", "phi", "--config", str(REPO_ROOT / IDENTITIES)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=e2e_timeout(60),
        check=False,
    )
    assert shown.returncode == 0, shown.stderr
    declaration = json.loads(shown.stdout)
    assert sorted(declaration["export"]) == sorted(EXPORT_KINDS)
    for kind in EXPORT_KINDS:
        checks = declaration["export"][kind]
        assert [check["name"] for check in checks] == ["deidentify", "export-judge"], kind
        assert all(check["cacheable"] for check in checks), kind
    assert declaration["billing"] == "api-key"


class Candidate(NamedTuple):
    config: str
    identity: str


CANDIDATES = tuple(
    Candidate(config, identity)
    for config in ROLE_CONFIGS
    for identity in harness_routing(REPO_ROOT / config).get("harnesses") or ()
)

RECORDER = """#!/usr/bin/env python3
import json, os, pathlib, sys

if {"--version", "-v"}.intersection(sys.argv[1:]):
    print("0.0.0 (environment recorder)")
    raise SystemExit(0)
pathlib.Path(os.environ["PHI_RECORD_ENVIRONMENT_TO"]).write_text(
    json.dumps(sorted(os.environ)), encoding="utf-8"
)
print("recorded")
"""


@pytest.mark.parametrize(
    "candidate", CANDIDATES, ids=[f"{c.config}-{c.identity}" for c in CANDIDATES]
)
def test_no_subscription_identity_is_handed_an_api_key(
    tmp_path: Path, oneharness_bin: str, candidate: Candidate
) -> None:
    """A real turn of every subscription candidate, each role's own masks applied.

    The parent carries every API key and the twins' indirections, as a dispatch on a host
    whose `.env` holds both keys does; the recorder is the provider binary, and what it was
    handed is read back from the turn itself.
    """
    front = tmp_path / "bin"
    front.mkdir()
    for name in ("claude", "codex"):
        (front / name).write_text(RECORDER, encoding="utf-8")
        (front / name).chmod(0o755)
    indirections = {}
    for name, _ in established_indirections(INDIRECTION_CALLER):
        directory = tmp_path / "indirections" / name
        directory.mkdir(parents=True)
        indirections[name] = str(directory)
    record = tmp_path / "environment.json"
    planted = {name: f"not-a-real-{name.lower()}" for name in (*API_KEYS, *PHI_KEY_INDIRECTIONS)}
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("ONEHARNESS_")},
        **indirections,
        **planted,
        **{name: f"not-a-real-{name.lower()}" for name in PLAN_STORE_CREDENTIALS},
        "PHI_RECORD_ENVIRONMENT_TO": str(record),
        "ONEHARNESS_HARNESSES": candidate.identity,
        "ONEPIPELINE_NODE_SCRATCH_DIR": str(tmp_path / "scratch"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "PATH": f"{front}{os.pathsep}{os.environ['PATH']}",
    }
    (tmp_path / "scratch").mkdir()
    ran = subprocess.run(
        [oneharness_bin, "run", "--config", str(REPO_ROOT / candidate.config), "--prompt", "x"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=e2e_timeout(120),
        check=False,
    )
    assert record.exists(), f"{candidate} never reached the recorder:\n{ran.stderr}"
    handed = set(json.loads(record.read_text(encoding="utf-8")))

    assert not handed & set(planted), f"{candidate} was handed {sorted(handed & set(planted))}"
    if candidate.config in PLAN_STORE_CONFIGS:
        assert set(PLAN_STORE_CREDENTIALS) <= handed, candidate
    elif candidate.config == BOARD_LIVE[0]:
        assert BOARD_LIVE[1] in handed, candidate


@pytest.mark.parametrize(
    ("value", "allowed"),
    [
        ("555-0142", True),
        ("(212) 555-0100", True),
        ("415.555.0199", True),
        ("ann.example@example.org", True),
        ("records@clinic.test", True),
        ("555-0200", False),
        ("312-555-1234", False),
        ("ann.example@examples.com", False),
        ("ann@gmail.com", False),
    ],
)
def test_the_declaration_allows_only_the_reserved_fake_ranges(value: str, allowed: bool) -> None:
    """The template's `public_patterns` allow exactly the fakes the cleaning skill draws
    from: 555-0100 to 555-0199 and RFC 2606's reserved mail names, and nothing beside them."""
    template = yaml.safe_load((REPO_ROOT / "config/phi/privateterms.template.yaml").read_text())
    patterns = [re.compile(pattern) for pattern in template["public_patterns"]]

    assert any(pattern.fullmatch(value) for pattern in patterns) is allowed
