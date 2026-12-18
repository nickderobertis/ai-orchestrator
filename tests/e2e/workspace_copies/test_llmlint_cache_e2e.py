"""E2E proof of what `just lint-llm-diff` and `just gate` hand the judged tier, and what it does.

`just lint-llm-diff` resolves its base, refuses one it cannot judge or one its own origin
ref has moved past, prints the commit, and asks Nx for `workspace:lint-llm-diff` with
`LLMLINT_DIFF_BASE_SHA` naming that commit. Nx is a published CLI, doubled at its binary
like the others (`tests/e2e/nx_workspace.py`), so these journeys read what the real
recipe and the real `scripts/nx.sh` hand it; which change re-runs or replays the target
is Nx's behaviour over the key `tests/tree_scans/test_nx_cache_scope.py` holds. What the
target itself does is proven by running its declared command, read from the copy's
`project.json`, under exactly the environment the recipe handed Nx: the installed
llmlint, which runs the real `oneharness` under the copy's own `oneharness.llmlint.toml`.
Only the paid model is substituted beside Nx: every provider binary on `PATH` is the
`no-paid-provider` guard, which hands the turn to `tests/e2e/fake_codex.py`, and that
stand-in answers llmlint's batch and records each judge call.

llmlint: ignore-file[expensive_tests_stay_behind_their_own_edge] Every journey here
copies the whole tree and drives real git, the installed llmlint and the real oneharness
under the same whole-workspace `reads_docs` key; none is cheaper than the others, so the
placement is the module's rather than any one test's.

llmlint: ignore-file[shell_test_tiers_stay_split] Same placement, same reason. What could
be kept out of this tier was: `tests/e2e/publish_and_landing/test_base_freshness_e2e.py`
drives the same `scripts/base-freshness.sh` with no judge at all.

llmlint: ignore-file[test_tiers_split_by_project_not_by_marker] Same placement, same
reason. `reads_docs` here is not a deselecting tier either: it names the whole-workspace
key this module's own premise — copying the tracked tree, prose included — requires.

llmlint: ignore-file[e2e_not_mocked] Two published boundaries are substituted, each at its
binary: the provider process behind oneharness, which is the paid model, and Nx, which
`tests/AGENTS.md` doubles like every CLI a recipe delegates to. The recipes,
`scripts/nx.sh`, the target's declared command, git, llmlint and oneharness are all real.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import pytest
import short_state
import yaml
from nx_workspace import (
    NxCall,
    NxStandIn,
    copy_working_tree,
    declared_target,
    double_nx,
    share_this_checkouts_install,
)
from project_fixtures import helper
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

pytestmark = [
    pytest.mark.skipif(
        not (REPO_ROOT / ".venv" / "bin" / "llmlint").is_file(),
        reason="the judged tier runs this checkout's own llmlint; run 'just bootstrap'",
    ),
    # Copying the whole tree is this journey's premise, and the tree includes its prose:
    # this belongs to the whole-workspace tier by construction.
    pytest.mark.reads_docs,
]

# llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
FAKE_CODEX = helper("fake_codex.py")
IDENTITY_STAND_IN = helper("identity_stand_in.py")
PAID_PROVIDER_GUARD = helper("no-paid-provider")

#: The origin the copy names, as a checkout of this repository does.
ORIGIN = "https://example.invalid/nickderobertis/ai-orchestrator.git"
#: The two rules the copy's `llmlint.yml` holds, so a reply can answer some of them.
RULES = ("local_rule", "second_rule")
#: The tracked file the copy's change commit edits, and so the one file judged.
CHANGED = "scripts/base-freshness.sh"
#: The Nx target both recipes ask for, as `<project>:<target>`.
TARGET = "workspace:lint-llm-diff"
#: llmlint's one-line summary of a run.
SUMMARY = re.compile(r"^.*\b\d+ passed\b.*$", re.MULTILINE)


def _llmlint_config() -> str:
    """The copy's `llmlint.yml`: two local rules, and this repository's harness routing.

    The repository's own plugins are fetched from the network, so the copy holds two local
    rules in their place; its `oneharness` block is read out of this repository's file, so
    the routing the copy judges under is the one this repository ships. It selects only
    the files the journeys edit, because every other file's ignore directives name this
    repository's rules rather than the copy's two, which `llmlint validate` refuses.
    """
    routed = yaml.safe_load((REPO_ROOT / "llmlint.yml").read_text(encoding="utf-8"))
    return yaml.safe_dump(
        {
            "files": {"include": [CHANGED, "README.md", "llmlint.yml"]},
            "oneharness": routed["oneharness"],
            "rules": [
                {"name": RULES[0], "description": "Every touched shell script stays POSIX-safe."},
                {"name": RULES[1], "description": "Every touched script names its purpose."},
            ],
        },
        sort_keys=False,
    )


@dataclass(frozen=True)
class Workspace:
    """One copy of this checkout, its Nx the recording stand-in, its model recorded."""

    root: Path
    env: dict[str, str]
    judge_log: Path
    nx: NxStandIn

    def lint(self, base: str, **overrides: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["just", "lint-llm-diff", base],
            cwd=self.root,
            env={**self.env, **overrides},
            stdin=subprocess.DEVNULL,
            check=False,
            text=True,
            capture_output=True,
            timeout=e2e_timeout(300),
        )

    def gate(self, remote: str, base: str) -> subprocess.CompletedProcess[str]:
        """Run `just gate` under the lifecycle's comparison base, every Nx call answered green."""
        return subprocess.run(
            ["just", "gate"],
            cwd=self.root,
            env={**self.env, "ONEVCS_COMPARISON_REMOTE": remote, "ONEVCS_COMPARISON_BASE": base},
            stdin=subprocess.DEVNULL,
            check=False,
            text=True,
            capture_output=True,
            timeout=e2e_timeout(300),
        )

    def judged_call(self) -> NxCall:
        """The one call that asked Nx for the judged target, as the recipe made it."""
        asked = [call for call in self.nx.calls() if call.argv[:2] == ("run", TARGET)]
        assert len(asked) == 1, self.nx.argvs()
        return asked[0]

    # llmlint: ignore-block[tests_mirror_real_usage] The operator's entry point, `just lint-llm-diff` / `just gate`, is driven for real through `scripts/nx.sh` up to the Nx stand-in, and `judged_call` reads what it asked; the step past it, Nx running the target, is Nx's own, and Nx is a published CLI doubled at its binary as tests/AGENTS.md permits. So the command runs as `nx.json` declares it, read at test time, under the environment the recipe really handed Nx.  # noqa: E501 - a directive is one line
    def run_target(self, call: NxCall) -> subprocess.CompletedProcess[str]:
        """The target's declared command, under the environment ``call`` handed Nx."""
        project, target = TARGET.split(":")
        assert project == "workspace"
        return declared_target(self.root, "", target).run(
            call.environment, timeout=e2e_timeout(300)
        )

    # llmlint: ignore-end[tests_mirror_real_usage]

    def judge_calls(self) -> int:
        if not self.judge_log.exists():
            return 0
        return len(self.judge_log.read_text(encoding="utf-8").splitlines())

    def edit(self, relative: str, text: str) -> None:
        path = self.root / relative
        path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-c", "user.name=e2e", "-c", "user.email=e2e@invalid", *args],
            cwd=self.root,
            env=self.env,
            check=True,
            text=True,
            capture_output=True,
        ).stdout


@dataclass(frozen=True)
class Copy:
    """The copy, holding a base commit and a change on it."""

    workspace: Workspace
    base: str


@pytest.fixture
def copy(tmp_path: Path) -> Copy:
    judge_log = tmp_path / "judge-calls.jsonl"
    identities = tmp_path / "identities"
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(
            ("ONEHARNESS_", "LLMLINT_", "FAKE_CODEX_", "NX_", "ONEVCS_", "ORCHESTRATOR_")
        )
        # The session's own Claude Code and Codex variables name its provider binary and
        # identity, which no journey here may reach.
        and not name.startswith(("CLAUDE", "CODEX"))
        and name not in {"UV_PROJECT_ENVIRONMENT", "CI", "AI_AGENT"}
    }
    environment |= {
        "PATH": os.pathsep.join([str(PAID_PROVIDER_GUARD), environment["PATH"]]),
        # Every provider is named by absolute path: a target run as Nx runs it has
        # `node_modules/.bin` and Node's own bin directory, where a host's npm-installed
        # `codex` and `claude` live, ahead of the caller's `PATH`, so a `PATH` guard alone
        # would be shadowed there. Codex answers; every Claude candidate refuses, so no
        # turn reaches a paid one.
        # llmlint: ignore[e2e_not_mocked] Only the paid provider processes are substituted.
        "ONEHARNESS_BIN_CODEX": str(FAKE_CODEX),
        "ONEHARNESS_BIN_CLAUDE_CODE": str(IDENTITY_STAND_IN),
        "FAKE_CODEX_LLMLINT_PROMPT_LOG": str(judge_log),
        # The Nx and plugin caches `scripts/nx.sh` roots here, neither the developer's.
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "XDG_STATE_HOME": str(short_state.state_home(tmp_path)),
        "LLMLINT_HISTORY_DIR": str(tmp_path / "llmlint-history"),
        "ONEHARNESS_HISTORY": "false",
        "ORCHESTRATOR_CODEX_ALT_HOME": str(identities / "codex-alt"),
        **{
            variable: str(identities / variable)
            for variable in (
                "ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR",
                "ORCHESTRATOR_CLAUDE_ALT2_CONFIG_DIR",
                "ORCHESTRATOR_CLAUDE_ALT3_CONFIG_DIR",
                "ORCHESTRATOR_CLAUDE_ALT4_CONFIG_DIR",
                "ORCHESTRATOR_CLAUDE_PRIMARY_BACKUP_CONFIG_DIR",
                "ORCHESTRATOR_CLAUDE_PRIMARY_CONFIG_DIR",
            )
        },
    }

    root = tmp_path / "copy"
    copy_working_tree(root)
    (root / "llmlint.yml").write_text(_llmlint_config(), encoding="utf-8")
    environment |= share_this_checkouts_install(root)
    nx = double_nx(root, tmp_path / "nx")
    workspace = Workspace(root, environment, judge_log, nx)
    workspace.git("init", "-q", "-b", "main")
    # `.gitignore` names `node_modules/`, which matches a directory and not the links
    # `share_this_checkouts_install` puts there.
    (root / ".git" / "info" / "exclude").write_text("/node_modules\n/.venv\n", encoding="utf-8")
    workspace.git("remote", "add", "origin", ORIGIN)
    base = workspace.commit("base")
    workspace.edit(CHANGED, "# changed under test\n")
    workspace.commit("change")
    return Copy(workspace, base)


def _summary(result: subprocess.CompletedProcess[str]) -> str:
    found = SUMMARY.findall(result.stdout + result.stderr)
    assert found, result.stdout + result.stderr
    return found[-1].strip()


def _asked_to_judge(
    workspace: Workspace, result: subprocess.CompletedProcess[str], base: str
) -> NxCall:
    """The recipe said which commit it judges against and asked Nx for exactly that."""
    report = result.stdout + result.stderr
    assert f"lint-llm-diff: judging this diff against base {base}" in report, report
    call = workspace.judged_call()
    assert call.environment["LLMLINT_DIFF_BASE_SHA"] == base, call.environment
    # Nx collects a run-commands task's output on `close` only when it does not run the
    # command directly, and `scripts/nx.sh` shows that output only when asked.
    assert call.environment["NX_RUN_COMMANDS_DIRECTLY"] == "false", call.nx_environment
    assert call.environment["AI_ORCHESTRATOR_NX_SHOW_OUTPUT"] == "1", call.environment
    return call


def test_the_recipe_hands_nx_the_judged_target_its_base_and_shows_what_the_target_said(
    copy: Copy,
) -> None:
    """The base's commit reaches the target, and the judge's report reaches the caller."""
    workspace = copy.workspace
    workspace.nx.answer(output="the judged target's report\n")

    result = workspace.lint(copy.base)

    assert result.returncode == 0, result.stdout + result.stderr
    _asked_to_judge(workspace, result, copy.base)
    assert "the judged target's report" in result.stdout, result.stdout
    assert workspace.judge_calls() == 0, "the recipe judged outside its Nx target"


def test_the_judge_s_temporary_directory_is_its_own_and_is_removed(
    copy: Copy, tmp_path: Path
) -> None:
    """What the judge's harness leaves in its temporary directory goes when the target exits.

    The stand-in leaves a sandbox mount-target directory in whatever temporary directory
    its turn was handed, as the real codex does on every turn; that directory sat inside
    the caller's, and the caller's is empty once the target returns.
    """
    workspace = copy.workspace
    caller_tmp = short_state.state_home(tmp_path / "caller-tmp")
    left_log = tmp_path / "left-behind.txt"
    asked = workspace.lint(
        copy.base, TMPDIR=str(caller_tmp), FAKE_CODEX_LLMLINT_LEAVE_TEMPORARY=str(left_log)
    )
    assert asked.returncode == 0, asked.stdout + asked.stderr
    call = _asked_to_judge(workspace, asked, copy.base)

    result = workspace.run_target(call)

    report = result.stdout + result.stderr
    assert result.returncode == 0, report
    assert workspace.judge_calls() > 0, report
    left = [Path(line) for line in left_log.read_text(encoding="utf-8").splitlines()]
    assert left, report
    for path in left:
        assert path.name.startswith("codex-bwrap-synthetic-mount-targets-"), left
        assert path.parent.parent == caller_tmp, left
    assert list(caller_tmp.iterdir()) == [], report


def test_a_failing_verdict_fails_with_its_finding(copy: Copy) -> None:
    """No terminal, `CI` and an agent's marker set: the finding still reaches the caller.

    The target's own run fails naming the finding; Nx answering with that run's status
    and output, the recipe fails and shows it.
    """
    workspace = copy.workspace
    failing = {RULES[0]: {"file": CHANGED, "line": 1, "message": "the stand-in's scripted finding"}}
    overrides = {"FAKE_CODEX_LLMLINT_FAIL": json.dumps(failing), "CI": "true", "CLAUDECODE": "1"}
    asked = workspace.lint(copy.base, **overrides)
    call = _asked_to_judge(workspace, asked, copy.base)

    judged = workspace.run_target(call)

    report = judged.stdout + judged.stderr
    assert judged.returncode != 0, report
    assert RULES[0] in report and CHANGED in report, report
    assert "the stand-in's scripted finding" in report, report
    assert workspace.judge_calls() == 1
    workspace.nx.answer(status=1, output=judged.stdout + judged.stderr)

    relayed = workspace.lint(copy.base, **overrides)

    report = relayed.stdout + relayed.stderr
    assert relayed.returncode != 0, report
    assert RULES[0] in report and CHANGED in report, report
    assert "the stand-in's scripted finding" in report, report


def test_a_base_that_does_not_resolve_is_refused_before_nx_is_asked(copy: Copy) -> None:
    result = copy.workspace.lint("no-such-base")

    assert result.returncode != 0
    refusal = "lint-llm-diff: 'no-such-base' does not resolve to a commit"
    assert refusal in result.stderr.splitlines(), result.stderr
    assert copy.workspace.nx.calls() == []


def test_a_base_its_origin_ref_has_moved_past_is_refused_before_nx_is_asked(
    copy: Copy,
) -> None:
    workspace = copy.workspace
    head = workspace.git("rev-parse", "HEAD").strip()
    workspace.git("branch", "stale", copy.base)
    workspace.git("update-ref", "refs/remotes/origin/stale", head)

    result = workspace.lint("stale")

    assert result.returncode != 0
    assert "so judging it would judge commits this branch does not carry" in result.stderr, (
        result.stderr
    )
    assert workspace.nx.calls() == []


def test_the_gate_judges_against_the_comparison_base(copy: Copy) -> None:
    """`ONEVCS_COMPARISON_*` names the base the gate's judged stage asks Nx to judge against."""
    workspace = copy.workspace
    # The branch the gate compares against, as the origin's, at the base commit.
    workspace.git("update-ref", "refs/remotes/origin/release", copy.base)

    gated = workspace.gate("origin", "release")

    said = gated.stdout + gated.stderr
    assert gated.returncode == 0, said
    log = (workspace.root / ".logs" / "gate-llmlint.log").read_text(encoding="utf-8")
    assert f"lint-llm-diff: judging this diff against base {copy.base}" in log, log
    assert workspace.judged_call().environment["LLMLINT_DIFF_BASE_SHA"] == copy.base
    assert workspace.nx.argvs()[0] == ["run", TARGET], workspace.nx.argvs()


class Identity(NamedTuple):
    """One alternate identity, as a host exporting no identity variable resolves it."""

    #: The provider binary its variant spawns.
    provider: str
    #: The indirection its variant maps into that child.
    mapped: str
    #: Its directory under `HOME`, as the shared resolvers derive it.
    leaf: str


#: Each identity, keyed by the variable the shared resolvers export for it.
IDENTITY_DIRECTORIES = {
    "ORCHESTRATOR_CODEX_ALT_HOME": Identity("codex", "CODEX_HOME", ".codex-alt"),
    "ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR": Identity("claude", "CLAUDE_CONFIG_DIR", ".claude-alt"),
    "ORCHESTRATOR_CLAUDE_ALT2_CONFIG_DIR": Identity("claude", "CLAUDE_CONFIG_DIR", ".claude-alt2"),
    "ORCHESTRATOR_CLAUDE_ALT3_CONFIG_DIR": Identity("claude", "CLAUDE_CONFIG_DIR", ".claude-alt3"),
    "ORCHESTRATOR_CLAUDE_ALT4_CONFIG_DIR": Identity("claude", "CLAUDE_CONFIG_DIR", ".claude-alt4"),
    "ORCHESTRATOR_CLAUDE_PRIMARY_BACKUP_CONFIG_DIR": Identity(
        "claude", "CLAUDE_CONFIG_DIR", ".claude-primary-backup"
    ),
    "ORCHESTRATOR_CLAUDE_PRIMARY_CONFIG_DIR": Identity("claude", "CLAUDE_CONFIG_DIR", ".claude"),
}
#: The labels a dispatch's caller hands down, which the judge's history has to keep.
INHERITED_LABELS = {"onepipeline.run_id": "caller-run", "onepipeline.node": "caller-node"}


def test_every_identity_directory_reaches_its_child_and_the_judge_session_is_labelled(
    copy: Copy, tmp_path: Path
) -> None:
    """The real oneharness walks the whole chain under the identities the recipe exported.

    The host exports no identity variable, so the recipe's shared resolvers derive each
    directory from `HOME` and hand it to Nx, and the target runs under what Nx was handed.
    Every provider refuses as a never-logged-in identity except the primary Claude one,
    which answers. Each child records what it was handed, and the judge session's history
    keeps `role=llmlint` beside the labels its caller set.
    """
    home = tmp_path / "home"
    for identity in IDENTITY_DIRECTORIES.values():
        (home / identity.leaf).mkdir(parents=True, exist_ok=True)
    recordings = tmp_path / "identity-recordings.jsonl"
    pointers = tmp_path / "oneharness-pointers.jsonl"
    environment = {
        name: value
        for name, value in copy.workspace.env.items()
        if not name.startswith("ORCHESTRATOR_")
    }
    environment |= {
        "HOME": str(home),
        # The host's own identities file must not reach the resolvers.
        "XDG_CONFIG_HOME": str(home / ".config"),
        # The recording stand-in is every provider, by the absolute seam every variant of
        # each family reaches.
        "ONEHARNESS_BIN_CODEX": str(IDENTITY_STAND_IN),
        "ONEHARNESS_BIN_CLAUDE_CODE": str(IDENTITY_STAND_IN),
        "IDENTITY_RECORDINGS": str(recordings),
        "IDENTITY_ANSWERING_DIR": str(home / ".claude"),
        "IDENTITY_FAKE_CODEX": str(FAKE_CODEX),
        "ONEHARNESS_HISTORY": "1",
        "ONEHARNESS_HISTORY_POINTER_FILE": str(pointers),
        "ONEHARNESS_HISTORY_LABELS": ",".join(f"{k}={v}" for k, v in INHERITED_LABELS.items()),
    }
    workspace = Workspace(
        copy.workspace.root, environment, copy.workspace.judge_log, copy.workspace.nx
    )
    asked = workspace.lint(copy.base)
    assert asked.returncode == 0, asked.stdout + asked.stderr

    result = workspace.run_target(_asked_to_judge(workspace, asked, copy.base))

    report = result.stdout + result.stderr
    handed = recordings.read_text("utf-8") if recordings.exists() else "no provider was spawned"
    assert result.returncode == 0, f"{report}\nproviders were handed:\n{handed}"
    recorded = [json.loads(line) for line in recordings.read_text("utf-8").splitlines()]
    resolved = {name: str(home / each.leaf) for name, each in IDENTITY_DIRECTORIES.items()}
    for name, identity in IDENTITY_DIRECTORIES.items():
        assert any(
            entry["binary"] == identity.provider
            and entry["environment"].get(identity.mapped) == resolved[name]
            for entry in recorded
        ), f"no {identity.provider} child was handed {identity.mapped}={resolved[name]}: {recorded}"
    for entry in recorded:
        handed = {key: entry["environment"].get(key) for key in resolved}
        assert handed == resolved, entry
    _assert_judge_history_labelled(pointers)


def _assert_judge_history_labelled(pointers: Path) -> None:
    """The judge session's history record carries `role=llmlint` and the caller's labels."""
    answered = []
    for line in pointers.read_text("utf-8").splitlines():
        pointer = json.loads(line)
        history = Path(pointer["history_file"])
        for text in history.read_text("utf-8").splitlines():
            entry = json.loads(text)
            if entry.get("type") == "run" and entry.get("status") == "ok":
                answered.append(entry["labels"])
    assert answered, f"no judge session ran to a verdict: {pointers.read_text('utf-8')}"
    for labels in answered:
        assert labels.get("role") == "llmlint", labels
        assert {key: labels.get(key) for key in INHERITED_LABELS} == INHERITED_LABELS, labels
