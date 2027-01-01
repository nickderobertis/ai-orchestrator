"""Every consumer of llmlint in this repository runs the checkout's own `.venv/bin/llmlint`.

Another repository's session start, or an eval, may install its own `llmlint` into the
`~/.local/bin` every repository on a host shares, at whatever release it pins. This
journey puts exactly that in the way: `HOME` is a directory of its own whose `.local/bin`
holds a **decoy** `llmlint` that records every call, and that directory is first on `PATH`.
Then it drives each place this repository runs llmlint, through its real entry point, in a
copy of this checkout:

* `just lint-llm` and `just lint-llm-validate`, presence checks included;
* the `workspace:lint-llm-diff` target's command and its `llmlint fingerprint` runtime
  input, each as `project.json` and `nx.json` declare it, under the environment
  `just lint-llm-diff` hands Nx, with the decoy still first on `PATH`;
* the `just plan` recipe's `llmlint rules` call;
* the real pinned `oneagentgraph` planner-graph judge run, whose `plan-checklist` judge is
  llmlint: through `scripts/review-plan-item.sh`, and through the `--bar-fingerprint` read
  of `just review-plan-records` and of `scripts/plan-attestation-check.sh`, each started with
  the `PATH` a launch leaves it, the decoy first;
* and `.githooks/pre-push`'s presence check, in a copy the hook provisions itself.

For each, the decoy's call log stays empty and the decoy is unchanged, and what the
consumer produced is what `.venv/bin/llmlint`, at the release `config/llmlint.version`
pins, produces for the same question. With the checkout's own llmlint missing, the
recipes refuse naming `just bootstrap` and still never reach the decoy.

llmlint itself is never doubled here: which llmlint runs is the subject, and the decoy
stands in for another repository's install, not for llmlint. `oneagentgraph` runs as the
real pinned release, because the `PATH` it spawns its llmlint judge from is the subject
too. Only the paid model is doubled, where this suite always doubles it: every provider
binary is `tests/e2e/fake_codex.py` behind the `no-paid-provider` guard, and
`oneagentgraph`'s harness turns go to `tests/e2e/fake_backend.py`, which hands them to the
real `oneharness` with a mock answer. Nx is not run: `just lint-llm-diff` hands the
recording Nx stand-in its environment, and the target's declared command and runtime input
are run under it, so the declared strings are what is proven. The plan recipe's
`onetaskgraph project create` — the step after the call under test, which would launch a
planning flow — records its arguments and stops.

llmlint: ignore-file[e2e_not_mocked] Only the paid provider processes, Nx and the plan
store's one project-creating call after the subject are substituted, each at its binary;
llmlint, oneagentgraph, oneharness, the recipes, the hook and the scripts are all real.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import plan_root_variable
import pytest
import short_state
import yaml
from harness_indirections import established_indirections
from nx_workspace import (
    NxStandIn,
    copy_working_tree,
    declared_target,
    double_nx,
    share_this_checkouts_install,
)
from offline_installs import NO_NETWORK
from project_fixtures import helper
from waits import timeout as e2e_timeout

from orchestrator.root import REPO_ROOT

pytestmark = pytest.mark.xdist_group("llmlint-resolution")

FAKE_CODEX = helper("fake_codex.py")
FAKE_BACKEND = helper("fake_backend.py")
IDENTITY_STAND_IN = helper("identity_stand_in.py")
PAID_PROVIDER_GUARD = helper("no-paid-provider")

#: The release this checkout pins, which every consumer must run.
PINNED = (REPO_ROOT / "config" / "llmlint.version").read_text(encoding="utf-8").strip()
#: Where a checkout's own llmlint is, relative to its root.
VENV_LLMLINT = Path(".venv") / "bin" / "llmlint"
#: The refusal every recipe gives when the checkout's own llmlint is missing.
NOT_INSTALLED = "llmlint is not installed in this checkout's .venv — run 'just bootstrap'"
#: The origin the copy names, as a checkout of this repository does.
ORIGIN = "https://example.invalid/nickderobertis/ai-orchestrator.git"
#: The one tracked file the copy's change edits, and so the one file the diff judges.
CHANGED = "scripts/base-freshness.sh"
TARGET = "lint-llm-diff"
#: The plan the planner-graph legs judge and attest, in the copy's own authoring root.
NATIVE = "llmlint-resolution"
PLAN = f"authoring:{NATIVE}"
#: The planner graph's bar, read as every consumer reads it.
BAR_READ = (
    "run",
    "graphs/planner.yaml",
    "--judge-only",
    "--member",
    "worker",
    "--persona",
    "graphs/../personas/planner.yaml",
    "--bar-fingerprint",
)
#: What the plan store's project-creating call writes its arguments to, when asked to.
RECORD_CREATE_ENV = "LLMLINT_RESOLUTION_RECORD_CREATE"
#: A config the real `llmlint validate` refuses, which ends the pre-push gate there.
UNREADABLE_CONFIG = "rules: 7\n"
UNREADABLE_REFUSAL = "expected sequence start"


def _local_llmlint_config() -> str:
    """Two local rules, under this repository's own harness routing.

    The repository's own plugins are fetched from the network, so the copy holds two
    local rules in their place, selecting only files the journeys read, as
    `tests/e2e/workspace_copies/test_llmlint_cache_e2e.py` does.
    """
    routed = yaml.safe_load((REPO_ROOT / "llmlint.yml").read_text(encoding="utf-8"))
    return yaml.safe_dump(
        {
            "files": {"include": [CHANGED, "llmlint.yml"]},
            "oneharness": routed["oneharness"],
            "rules": [
                {"name": "local_rule", "description": "Every touched shell script stays POSIX."},
                {"name": "second_rule", "description": "Every touched script names its purpose."},
            ],
        },
        sort_keys=False,
    )


def _decoy(home: Path, calls: Path) -> Path:
    """Another repository's `llmlint` in ``home``'s `.local/bin`, recording each call.

    It answers as an older release would and exits 0, so a consumer that reached it would
    go on to a different result rather than fail at the call.
    """
    decoy = home / ".local" / "bin" / "llmlint"
    decoy.parent.mkdir(parents=True)
    decoy.write_text(
        f'#!/bin/sh\nprintf \'%s\\n\' "$*" >>"{calls}"\necho "llmlint 0.0.1-decoy"\n',
        encoding="utf-8",
    )
    decoy.chmod(0o755)
    return decoy


def _host_directory(*command: str) -> str:
    """A directory this host's own tool answers, asked under the suite's real environment."""
    return subprocess.run(command, check=True, text=True, capture_output=True).stdout.strip()


@dataclass(frozen=True)
class FileSnapshot:
    """What a file must still be afterwards: its bytes, mode and modification time."""

    content: bytes
    mode: int
    mtime: float

    @classmethod
    def of(cls, path: Path) -> FileSnapshot:
        held = path.stat()
        return cls(path.read_bytes(), held.st_mode, held.st_mtime)


@dataclass(frozen=True)
class Host:
    """The decoy's home, and the environment every consumer is started in."""

    home: Path
    decoy: Path
    calls: Path
    held: FileSnapshot
    env: dict[str, str]
    judge_log: Path

    def untouched(self) -> None:
        """The decoy was never run and is byte for byte what the journey wrote."""
        assert not self.calls.exists(), self.calls.read_text(encoding="utf-8")
        assert FileSnapshot.of(self.decoy) == self.held

    def judge_calls(self) -> int:
        if not self.judge_log.exists():
            return 0
        return len(self.judge_log.read_text(encoding="utf-8").splitlines())


def _host(tmp: Path) -> Host:
    home = tmp / "home"
    calls = tmp / "decoy-llmlint.calls"
    decoy = _decoy(home, calls)
    held = FileSnapshot.of(decoy)
    judge_log = tmp / "judge-calls.jsonl"
    inherited = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(
            ("ONEHARNESS_", "LLMLINT_", "FAKE_", "NX_", "ONEVCS_", "ORCHESTRATOR_", "ONEPIPELINE_")
        )
        and not name.startswith(("CLAUDE", "CODEX"))
        and name not in {"UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "CI", "AI_AGENT"}
    }
    for directory in ("state", "config", "runs", "llmlint-history", "oneagentgraph-state", "tmp"):
        (tmp / directory).mkdir()
    env = {
        **inherited,
        "HOME": str(home),
        # The decoy first, then the guard every paid provider binary resolves to, then the
        # suite's own search path.
        "PATH": os.pathsep.join([str(decoy.parent), str(PAID_PROVIDER_GUARD), inherited["PATH"]]),
        # The caches a tool reads under `HOME`, stated as this host's so that a home of the
        # journey's own changes nothing but where a host-wide `llmlint` would be found.
        "XDG_CACHE_HOME": inherited.get("XDG_CACHE_HOME", str(Path.home() / ".cache")),
        "UV_CACHE_DIR": _host_directory("uv", "cache", "dir"),
        "UV_PYTHON_INSTALL_DIR": _host_directory("uv", "python", "dir"),
        "XDG_STATE_HOME": str(short_state.state_home(tmp / "state")),
        "XDG_CONFIG_HOME": str(tmp / "config"),
        # The journey's own scratch root, removed with it: the pre-push journey's `bun
        # install` runs Nx's postinstall, and Bun leaves the `.<id>.node-gyp` shim it
        # writes for a lifecycle script in TMPDIR, which would otherwise be the gate's.
        "TMPDIR": str(tmp / "tmp"),
        "ONEPIPELINE_RUNS_DIR": str(tmp / "runs"),
        "ONEAGENTGRAPH_STATE_DIR": str(tmp / "oneagentgraph-state"),
        # The paid model, doubled where this suite always doubles it.
        # llmlint: ignore[e2e_not_mocked] Only the paid provider processes are substituted.
        "ONEHARNESS_BIN_CODEX": str(FAKE_CODEX),
        "ONEHARNESS_BIN_CLAUDE_CODE": str(IDENTITY_STAND_IN),
        "FAKE_CODEX_LLMLINT_PROMPT_LOG": str(judge_log),
        # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
        "ONEAGENTGRAPH_ONEHARNESS_BIN": str(FAKE_BACKEND),
        "REAL_ONEHARNESS_BIN": str(REPO_ROOT / ".venv" / "bin" / "oneharness"),
        "LLMLINT_HISTORY_DIR": str(tmp / "llmlint-history"),
        "ONEHARNESS_HISTORY": "false",
        # The session `just plan` names as whose words a brief quotes.
        "CLAUDE_CODE_SESSION_ID": "e2e-llmlint-resolution",
        **dict(established_indirections("tests/e2e/llmlint_resolution")),
    }
    return Host(home, decoy, calls, held, env, judge_log)


def _git(root: Path, env: dict[str, str], *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=e2e", "-c", "user.email=e2e@invalid", *args],
        cwd=root,
        env=env,
        check=True,
        text=True,
        capture_output=True,
    ).stdout


@dataclass(frozen=True)
class Copy:
    """A copy of this checkout on this checkout's install, holding a base and a change."""

    root: Path
    host: Host
    env: dict[str, str]
    nx: NxStandIn
    base: str

    def run(
        self, *argv: str, env: dict[str, str] | None = None, stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - this checkout's own recipes and locked tools
            list(argv),
            cwd=self.root,
            env=env or self.env,
            input=stdin,
            stdin=None if stdin is not None else subprocess.DEVNULL,
            text=True,
            capture_output=True,
            check=False,
            timeout=e2e_timeout(600),
        )

    def own(
        self, *argv: str, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        """The same question asked of this checkout's own llmlint directly."""
        return self.run(str(self.root / VENV_LLMLINT), *argv, env=env)

    def venv_first(self) -> dict[str, str]:
        """The environment with this checkout's `.venv/bin` ahead of the decoy."""
        return {**self.env, "PATH": f"{self.root / '.venv' / 'bin'}{os.pathsep}{self.env['PATH']}"}


@pytest.fixture(scope="module")
def copy(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Copy]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("llmlint-resolution")
    host = _host(tmp)
    root = tmp / "copy"
    copy_working_tree(root)
    (root / "llmlint.yml").write_text(_local_llmlint_config(), encoding="utf-8")
    env = {**host.env, **share_this_checkouts_install(root)}
    env[plan_root_variable.name()] = str(root / ".plans")
    nx = double_nx(root, tmp / "nx")
    _git(root, env, "init", "-q", "-b", "main")
    # `.gitignore` names `node_modules/`, a directory, not the links the shared install holds.
    (root / ".git" / "info" / "exclude").write_text("/node_modules\n/.venv\n", encoding="utf-8")
    _git(root, env, "remote", "add", "origin", ORIGIN)
    _git(root, env, "add", "-A")
    _git(root, env, "commit", "-q", "--no-verify", "-m", "base")
    base = _git(root, env, "rev-parse", "HEAD").strip()
    changed = root / CHANGED
    changed.write_text(changed.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")
    _git(root, env, "commit", "-q", "--no-verify", "-am", "change")
    _record_project_create(root)
    own = subprocess.run(
        [str(root / VENV_LLMLINT), "--version"], text=True, capture_output=True, check=True
    )
    assert own.stdout.strip() == f"llmlint {PINNED}", own.stdout
    yield Copy(root, host, env, nx, base)


def _record_project_create(root: Path) -> None:
    """The copy's `onetaskgraph`: the real one, but for `project create` under the recording
    variable, which writes its arguments there and stops, so `just plan` ends right after the
    call under test instead of launching a planning flow."""
    store = root / "node_modules" / ".bin" / "onetaskgraph"
    real = store.resolve()
    store.unlink()
    store.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        f"record = os.environ.get({RECORD_CREATE_ENV!r})\n"
        "if record and sys.argv[1:3] == ['project', 'create']:\n"
        "    with open(record, 'w', encoding='utf-8') as out:\n"
        "        json.dump(sys.argv[1:], out)\n"
        "    sys.exit(3)\n"
        f"os.execv({str(real)!r}, [{str(real)!r}, *sys.argv[1:]])\n",
        encoding="utf-8",
    )
    store.chmod(0o755)


def test_lint_llm_previews_rules_with_the_checkouts_own_llmlint(copy: Copy) -> None:
    asked = ("rules", "--files", CHANGED, "--format", "json")

    done = copy.run("just", "lint-llm", *asked)

    assert done.returncode == 0, done.stdout + done.stderr
    own = copy.own(*asked)
    assert own.returncode == 0, own.stderr
    assert json.loads(done.stdout) == json.loads(own.stdout)
    assert {rule["name"] for rule in json.loads(done.stdout)["rules"]} == {
        "local_rule",
        "second_rule",
    }
    copy.host.untouched()


def test_lint_llm_validate_validates_with_the_checkouts_own_llmlint(copy: Copy) -> None:
    done = copy.run("just", "lint-llm-validate")

    own = copy.own("validate")
    assert (done.returncode, own.returncode) == (0, 0), done.stdout + done.stderr + own.stderr
    assert done.stdout == own.stdout
    copy.host.untouched()


def test_the_judged_target_and_its_fingerprint_name_the_checkouts_own_llmlint(
    copy: Copy,
) -> None:
    """Run as declared, under what `just lint-llm-diff` hands Nx with the decoy put back first."""
    asked = copy.run("just", "lint-llm-diff", copy.base)
    assert asked.returncode == 0, asked.stdout + asked.stderr
    (call,) = [one for one in copy.nx.calls() if one.argv[:2] == ("run", f"workspace:{TARGET}")]
    handed = dict(call.environment)
    assert handed["LLMLINT_DIFF_BASE_SHA"] == copy.base
    handed["PATH"] = f"{copy.host.decoy.parent}{os.pathsep}{handed['PATH']}"
    before = copy.host.judge_calls()

    # llmlint: ignore-block[tests_mirror_real_usage] `just lint-llm-diff` is driven for real up
    # to Nx, a published CLI doubled at its binary as tests/AGENTS.md permits; the step past
    # it, Nx running the target and hashing its runtime input, is Nx's own, proven in Nx's
    # repository, so the target's command and its runtime input are each read from the copy's
    # own declarations and run as declared, under the environment the recipe handed Nx.
    judged = declared_target(copy.root, "", TARGET).run(handed, timeout=e2e_timeout(600))

    assert judged.returncode == 0, judged.stdout + judged.stderr
    assert copy.host.judge_calls() > before, judged.stdout + judged.stderr
    own = copy.own("--diff", "--diff-base", copy.base, env=handed)
    assert own.returncode == 0, own.stdout + own.stderr
    assert _summary(judged) == _summary(own)

    defaults = json.loads((copy.root / "nx.json").read_text(encoding="utf-8"))["targetDefaults"]
    (runtime,) = [one["runtime"] for one in defaults[TARGET]["inputs"] if "runtime" in one]
    hashed = copy.run("bash", "-c", runtime, env=handed)
    fingerprint = copy.own("fingerprint", env=handed)
    assert hashed.returncode == 0, hashed.stderr
    assert hashed.stdout.strip() and hashed.stdout == fingerprint.stdout
    # llmlint: ignore-end[tests_mirror_real_usage]
    copy.host.untouched()


def _summary(done: subprocess.CompletedProcess[str]) -> list[str]:
    """llmlint's per-rule outcome lines and its one-line tally, which a run of it ends with."""
    said = (done.stdout + done.stderr).splitlines()
    return [line.strip() for line in said if "passed" in line or "local_rule" in line]


def test_the_plan_recipe_lists_the_checklist_with_the_checkouts_own_llmlint(
    copy: Copy, tmp_path: Path
) -> None:
    brief = tmp_path / "brief.yaml"
    brief.write_text(
        yaml.safe_dump(
            {
                "title": "Resolve llmlint in the checkout",
                "plan_project": f"authoring:{NATIVE}-planned",
                "user_words": [{"quote": "make the llmlint setup local not global"}],
                "manager_guidance": "Pin llmlint in the repository.",
            }
        ),
        encoding="utf-8",
    )
    recorded = tmp_path / "created.json"

    done = copy.run("just", "plan", str(brief), env={**copy.env, RECORD_CREATE_ENV: str(recorded)})

    assert done.returncode == 3, done.stdout + done.stderr
    argv = json.loads(recorded.read_text(encoding="utf-8"))
    (checklist,) = [
        value.removeprefix("checklist=")
        for flag, value in zip(argv, argv[1:], strict=False)
        if flag == "--var" and value.startswith("checklist=")
    ]
    own = copy.own(
        *("rules", "-c", "config/plan-checklist.llmlint.yml", "--files"),
        *(f"projects/{NATIVE}-planned.md", f"tasks/{NATIVE}-planned-task.md"),
        *("--format", "markdown"),
    )
    assert own.returncode == 0, own.stderr
    assert checklist and checklist == own.stdout.rstrip("\n")
    copy.host.untouched()


def _hook_document() -> str:
    """The engine's `op: review` document for the plan's own description."""
    project = {
        "id": PLAN,
        "title": "Resolve llmlint in the checkout",
        "body": "## Goal\n\nEvery consumer runs the checkout's pinned llmlint.\n",
        "metadata": {},
    }
    return json.dumps(
        {
            "plan": PLAN,
            "op": "review",
            "task": {"title": project["title"], "body": project["body"]},
            "record": {"kind": "project", "id": PLAN},
            "node": None,
            "context": {"project": project, "tasks": [], "edges": []},
        }
    )


def test_the_plan_edit_hook_judges_with_the_checkouts_own_llmlint(copy: Copy) -> None:
    """The hook, started with the `PATH` a launch leaves its driver, judges the record with the
    planner graph's llmlint judge and passes it."""
    before = copy.host.judge_calls()

    done = copy.run("scripts/review-plan-item.sh", stdin=_hook_document())

    assert done.returncode == 0, done.stdout + done.stderr
    assert copy.host.judge_calls() > before, "the plan-checklist judge judged nothing"
    copy.host.untouched()


def test_the_review_bar_is_read_through_the_checkouts_own_llmlint(copy: Copy) -> None:
    """Both bar reads answer the fingerprint the checkout's own llmlint gives the planner graph.

    The plan's review is attested under that fingerprint first. The launch check then finds
    it valid, which it does only under the same bar; and the review recipe finds nothing to
    judge, which it does only under the same bar too.
    """
    own_bar = copy.run(".venv/bin/oneagentgraph", *BAR_READ, env=copy.venv_first())
    assert own_bar.returncode == 0, own_bar.stderr
    bar = own_bar.stdout.strip()
    body = copy.root / ".plan-body.md"
    body.write_text("Every consumer runs the checkout's pinned llmlint.\n", encoding="utf-8")
    store = ("node_modules/.bin/onetaskgraph",)
    made = copy.run(
        *store,
        *("project", "create", "authoring", "--id", NATIVE, "--title", "Resolve llmlint"),
        *("--body-file", str(body), "--metadata", "onepipeline.schema_version=3"),
        "--no-interactive",
    )
    assert made.returncode == 0, made.stdout + made.stderr
    created = copy.run(
        *store,
        *("task", "create", "authoring", "--project", PLAN, "--title", "Approve the pin"),
        *("--body-file", str(body), "--metadata", 'onepipeline.id="approve"'),
        *("--metadata", 'onepipeline.kind="human"', "--no-interactive", "--json"),
    )
    assert created.returncode == 0, created.stdout + created.stderr
    task = json.loads(created.stdout)["items"][0]["id"]
    body.unlink()
    for kind, record in (("project", PLAN), ("task", task)):
        attested = copy.run(
            *store,
            *(kind, "attest", record, "--kind", "plan-review", "--by", "review-plan"),
            *("--bar", bar, "--no-interactive"),
        )
        assert attested.returncode == 0, attested.stdout + attested.stderr
    before = copy.host.judge_calls()

    checked = copy.run("scripts/plan-attestation-check.sh", stdin=json.dumps({"project": PLAN}))

    assert checked.returncode == 0, checked.stdout + checked.stderr
    refusals = [one["reason"] for one in json.loads(checked.stdout)["refusals"]]
    assert not [reason for reason in refusals if "plan-review" in reason], refusals

    reviewed = copy.run("just", "review-plan-records", PLAN)

    assert reviewed.returncode == 0, reviewed.stdout + reviewed.stderr
    assert copy.host.judge_calls() == before, "a record was judged again under another bar"

    routing = copy.root / "oneharness.judge.toml"
    persona = copy.root / "personas/planner.yaml"
    original_routing = routing.read_text(encoding="utf-8")
    original_persona = persona.read_text(encoding="utf-8")
    try:
        routing.write_text(
            original_routing.replace("unset_env = [", 'unset_env = ["BAR_TEST_CREDENTIAL",', 1),
            encoding="utf-8",
        )
        unchanged = copy.run(
            "scripts/plan-attestation-check.sh", stdin=json.dumps({"project": PLAN})
        )
        assert unchanged.returncode == 0, unchanged.stdout + unchanged.stderr
        assert not [
            item
            for item in json.loads(unchanged.stdout)["refusals"]
            if "plan-review" in item["reason"]
        ]
        prefix, review = original_persona.split("  persona: |", 1)
        word = review.split()[0]
        persona.write_text(
            prefix + "  persona: |" + review.replace(word, word + "changed", 1), encoding="utf-8"
        )
        changed_bar = copy.run(".venv/bin/oneagentgraph", *BAR_READ, env=copy.venv_first())
        assert changed_bar.returncode == 0, changed_bar.stderr
        assert changed_bar.stdout.strip() != bar
        invalidated = copy.run(
            "scripts/plan-attestation-check.sh", stdin=json.dumps({"project": PLAN})
        )
        assert invalidated.returncode == 0, invalidated.stdout + invalidated.stderr
        assert any(
            "plan-review" in refusal["reason"]
            for refusal in json.loads(invalidated.stdout)["refusals"]
        ), invalidated.stdout
    finally:
        routing.write_text(original_routing, encoding="utf-8")
        persona.write_text(original_persona, encoding="utf-8")
    copy.host.untouched()


@pytest.mark.parametrize(
    "recipe",
    [("lint-llm", "rules", "--files", CHANGED), ("lint-llm-validate",), ("lint-llm-diff",)],
)
def test_a_checkout_without_its_own_llmlint_is_refused_and_the_decoy_still_never_runs(
    copy: Copy, recipe: tuple[str, ...]
) -> None:
    own = copy.root / VENV_LLMLINT
    target = own.readlink()
    own.unlink()
    try:
        done = copy.run("just", *recipe)
    finally:
        own.symlink_to(target)

    assert done.returncode != 0, done.stdout + done.stderr
    assert NOT_INSTALLED in done.stdout + done.stderr, done.stdout + done.stderr
    copy.host.untouched()


def _pushed_copy(tmp: Path, env: dict[str, str]) -> tuple[Path, Path]:
    """A copy with no toolchain, committed and pushed to an origin of its own, its llmlint
    config one the real `llmlint validate` refuses."""
    root = tmp / "pushed"
    root.mkdir()
    copy_working_tree(root)
    (root / "llmlint.yml").write_text(UNREADABLE_CONFIG, encoding="utf-8")
    _git(root, env, "init", "-q", "--initial-branch", "main")
    _git(root, env, "add", "-A")
    _git(root, env, "commit", "-q", "--no-verify", "-m", "seed")
    origin = tmp / "origin.git"
    _git(tmp, env, "init", "-q", "--bare", str(origin))
    _git(root, env, "remote", "add", "origin", str(origin))
    _git(root, env, "push", "-q", "--no-verify", "origin", "main")
    _git(root, env, "fetch", "-q", "origin")
    return root, origin


@dataclass(frozen=True)
class Pushed:
    """A copy with no toolchain, pushed to its own origin, and the hook's environment."""

    root: Path
    origin: Path
    host: Host
    env: dict[str, str]


@pytest.fixture(scope="module")
def pushed(tmp_path_factory: pytest.TempPathFactory) -> Pushed:
    tmp = tmp_path_factory.mktemp("llmlint-resolution-pre-push")
    host = _host(tmp)
    env = {
        **host.env,
        **NO_NETWORK,
        "UV_NO_SYNC": "1",
        "BUN_INSTALL_CACHE_DIR": _host_directory("bun", "pm", "cache"),
        "ORCHESTRATOR_COMPARISON_BASE": "main",
        "ORCHESTRATOR_REPOS_BOOTSTRAP_CHECKOUTS": str(tmp / "checkouts"),
        "UV_TOOL_DIR": str(tmp / "uv-tools"),
        "UV_TOOL_BIN_DIR": str(tmp / "uv-tool-bin"),
        "NX_DAEMON": "false",
    }
    (tmp / "checkouts").write_text("", encoding="utf-8")
    root, origin = _pushed_copy(tmp, env)
    return Pushed(root, origin, host, env)


def test_the_pre_push_gate_runs_the_checkouts_own_llmlint(pushed: Pushed) -> None:
    """The hook provisions the copy, finds its own llmlint, and the gate's first step is it.

    Provisioning is offline, from this host's caches, as a publication's worktree is. The
    gate ends at that first step, the copy's own llmlint refusing its unreadable config,
    before any judged turn.
    """
    root, origin, host, env = pushed.root, pushed.origin, pushed.host, pushed.env

    ran = subprocess.run(
        [str(root / ".githooks" / "pre-push"), "origin", str(origin)],
        cwd=root,
        env=env,
        input="",
        text=True,
        capture_output=True,
        check=False,
        timeout=e2e_timeout(1200),
    )

    said = ran.stdout + ran.stderr
    assert ran.returncode != 0, said
    assert "pre-push: llmlint is not installed" not in said, said
    assert "gate: llmlint validate failed" in ran.stderr, said
    assert UNREADABLE_REFUSAL in ran.stderr, said
    own = subprocess.run(
        [str(root / VENV_LLMLINT), "validate"],
        cwd=root,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert own.returncode != 0 and UNREADABLE_REFUSAL in own.stderr, own.stderr
    host.untouched()
