"""Copies of this checkout for journeys that mutate its tracked files.

A journey that edits a tracked file, doubles a binary its recipe resolves, or writes
under the tree a recipe treats as its own runs in a copy rather than in this checkout,
which every other worker reads. `copy_working_tree` copies what git would commit, and
`share_this_checkouts_install` is the one way such a copy runs on this checkout's
installed toolchain: through symlinks, never a `node_modules` or `.venv` of its own. The
provisioning journeys alone build a toolchain of their own, through the setup or
bootstrap under test, in an `isolated_python_root`.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

from orchestrator import npm_installs
from orchestrator.npm_installs import ENGINE
from orchestrator.root import REPO_ROOT

#: The environment that keeps a copy's installers off every package index: uv answers
#: from its cache alone, and Bun's registry is an address nothing listens on, so an
#: install that would have to download fails rather than reaching the network. A copy's
#: lockfiles are this checkout's, whose own installs already filled both caches.
OFFLINE_INSTALLS = {"UV_OFFLINE": "1", "BUN_CONFIG_REGISTRY": "http://127.0.0.1:9/"}


def copy_working_tree(destination: Path) -> None:
    """Copy exactly the files Nx would hash: everything git would commit from here.

    A *fresh worktree* journey needs these files without the install: `git worktree
    add` carries committed content only, so the change under test reaches the new tree
    through this, and what the tree must not arrive with is the very toolchain it has to
    provision itself. The destination is expected to be empty of tracked content — a
    worktree added with `--no-checkout` — so that what lands there is this working tree
    exactly, with nothing left over from HEAD.
    """
    listing = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=REPO_ROOT,
        check=True,
        text=True,
        capture_output=True,
    ).stdout
    for relative in filter(None, listing.split("\0")):
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / relative, target, follow_symlinks=False)


def missing_plan_roots(checkout: Path) -> list[str]:
    """Each `local-md` root ``checkout``'s own `onetaskgraph.yaml` configures that is absent.

    Read from the document rather than from a list here, so a source added to it is held
    too, and resolved as the store resolves a relative root: against the document's own
    directory. Every one is gitignored, so `copy_working_tree` carries none, and the store
    refuses every read while any one is missing; so a provisioned checkout leaving one out
    is one whose plan-store budgets error.
    """
    return [root for root in _local_plan_roots(checkout) if not (checkout / root).is_dir()]


def _local_plan_roots(checkout: Path) -> list[str]:
    """Read local source roots from the checkout's own store configuration."""
    document = yaml.safe_load((checkout / "onetaskgraph.yaml").read_text(encoding="utf-8"))
    roots = [
        str(source["config"]["root"])
        for source in document["sources"].values()
        if source.get("plugin") == "local-md"
    ]
    assert roots, "onetaskgraph.yaml configures no local-md source"
    return roots


def read_a_plan_graph(checkout: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """The plan-store read a gate budget makes, by ``checkout``'s own locked store CLI.

    `project graph` over a tracked example project, which is the read the
    design-document graph's budgets make and the one a missing configured root fails for
    the whole configuration, naming that root — where a listing answers regardless.
    """
    return subprocess.run(
        [str(checkout / "node_modules" / ".bin" / "onetaskgraph"), "project", "graph"]
        + ["examples:health-endpoint", "--format", "json"],
        cwd=checkout,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def share_this_checkouts_install(copy: Path) -> dict[str, str]:
    """Let a copy of this checkout run its recipes on this checkout's install, unwritten.

    `copy/node_modules` is an overlay: one symlink per entry of this checkout's, but for
    `.bin`, which is a real directory of one symlink per command, so a test doubling
    the engine replaces that link and
    never writes this checkout's install. `copy/.venv` is an overlay:
    `pyvenv.cfg`, `lib/` (and `lib64/`, `include/` where present) symlink into this
    checkout's `.venv`, and `bin/` is a real directory of one symlink per entry of this
    checkout's `.venv/bin`, so a test doubling one binary replaces that link and never
    writes this checkout's environment. The interpreter reports the copy's `.venv` as
    `sys.prefix`, so the copy passes `scripts/require-provisioned.sh` on its own.

    The copy also holds the plan-store folders the tracked `onetaskgraph.yaml` declares
    private, which session setup creates in every checkout it provisions
    (`scripts/session-setup.sh`'s `create_plan_root`): the store walks each private source
    on every dependency read, and an absent root fails that read.

    The returned variables go into every command run in the copy: `PYTHONPATH=<copy>`
    precedes the editable install's `.pth`, which names this checkout, so `orchestrator`
    — and the `REPO_ROOT` it resolves — is the copy's; `UV_NO_SYNC=1` keeps a `uv run`
    there from syncing the overlay, which would write through its links.
    """
    source = REPO_ROOT / ".venv"
    share_this_checkouts_node_modules(copy)
    overlay = copy / ".venv"
    (overlay / "bin").mkdir(parents=True)
    for name in ("pyvenv.cfg", "lib", "lib64", "include"):
        if (source / name).exists():
            (overlay / name).symlink_to(source / name)
    for entry in (source / "bin").iterdir():
        (overlay / "bin" / entry.name).symlink_to(entry)
    if (copy / "onetaskgraph.yaml").is_file():
        for root in _local_plan_roots(copy):
            for records in ("tasks", "projects"):
                (copy / root / records).mkdir(parents=True, exist_ok=True)
    return {"PYTHONPATH": str(copy), "UV_NO_SYNC": "1"}


def double_the_engine(copy: Path, stand_in: Path) -> None:
    """Replace a shared copy's engine with a wrapper running ``stand_in``.

    The engine is the installed command every caller runs
    (`orchestrator.npm_installs.ENGINE`), whose link in the copy
    `share_this_checkouts_install` made, so the double replaces the link and this checkout's
    install stays unwritten. The wrapper hands every call to the stand-in on its second
    line, followed by the real binary's bytes, which bash never reads: `just check-plan`
    reads the roles a persona name resolves to out of the installed engine's own bytes.
    """
    engine = npm_installs.installed_command(node_modules=copy / "node_modules")
    engine.unlink()
    # llmlint: ignore[e2e_not_mocked] The engine is the published CLI this suite doubles at its binary and nowhere above it, as tests/AGENTS.md permits: a real `start` dispatches the paid model, and each stand-in hands every verb it does not double to the real binary, so the recipe, wrappers and store around it run unchanged.  # noqa: E501 - a directive is one line
    engine.write_bytes(
        f"#!/usr/bin/env bash\nexec {shlex.quote(sys.executable)} "
        f'{shlex.quote(str(stand_in))} "$@"\n'.encode()
        + npm_installs.platform_binary().read_bytes()
    )
    engine.chmod(0o755)


#: The engine binary a stand-in hands every verb it does not double to: this checkout's,
#: which no copy doubles. Never a copy's command, which would reach the
#: stand-in again and recurse.
REAL_ENGINE = ENGINE


def isolated_python_root(destination: Path) -> Path:
    """A copy of this checkout, as a repository, with no toolchain at all.

    For a provisioning journey, whose subject is what writes the toolchain: the copy is
    a repository (`git init`, no history), because the scripts under test resolve their
    checkout through git, and it holds no `node_modules` or `.venv`, so whatever the
    journey provisions there is its own and never this checkout's.
    """
    copy_working_tree(destination)
    subprocess.run(["git", "init", "-q"], cwd=destination, check=True, capture_output=True)
    return destination


def answering_this_checkouts_origin(destination: Path) -> None:
    """Give a copied tree the one thing of `.git` a review reads: this checkout's `origin`.

    `copy_working_tree` copies what git would commit and no `.git`, so a copy answers
    `git remote get-url origin` with nothing — and a plan check reads this host's own
    repository off that remote to decide which nodes of a plan are its own. A copy that
    could not answer would have that check decide nothing, so a plan check run in it
    would pass a node the same check refuses in this checkout. So the copy is made a
    repository with no history at all and exactly this checkout's remote: what it then
    answers is what this checkout answers, and nothing else of git is there to read.
    """
    url = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=REPO_ROOT,
        check=True,
        text=True,
        capture_output=True,
    ).stdout.strip()
    subprocess.run(["git", "init", "-q"], cwd=destination, check=True, capture_output=True)
    subprocess.run(
        ["git", "remote", "add", "origin", url], cwd=destination, check=True, capture_output=True
    )


#: The environment an Nx call is read for: everything `scripts/nx.sh` decides about Nx is
#: an `NX_*` variable or one of these.
NX_ENVIRONMENT = ("UV_NO_SYNC", "NODE_COMPILE_CACHE")

#: The stand-in's program. It records its call and answers what the test configured for
#: that call's arguments, or its default answer; it runs no target, selects no project,
#: and caches and orders nothing, because all of that is Nx's own behaviour, proven in
#: Nx's repository. An answer may hold until a file the test creates exists, so a test can
#: read a recipe while it waits on Nx, and may print more once released.
_NX_STAND_IN_PROGRAM = """\
import json, os, sys, time
recording, answers, trace = sys.argv[1], sys.argv[2], sys.argv[3]
argv = sys.argv[4:]
call = {"argv": argv, "cwd": os.getcwd(), "environment": dict(os.environ)}
descriptor = os.open(recording, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
with os.fdopen(descriptor, "a", encoding="utf-8") as calls:
    calls.write(json.dumps(call) + "\\n")
if trace:
    with open(trace, "a", encoding="utf-8") as traced:
        traced.write(" ".join(["nx", *argv]) + "\\n")
configured = {}
if os.path.exists(answers):
    with open(answers, encoding="utf-8") as answered:
        configured = json.load(answered)
answer = configured.get("calls", {}).get(" ".join(argv), configured.get("default", {}))
sys.stdout.write(answer.get("output", ""))
sys.stdout.flush()
if answer.get("hold_until"):
    while not os.path.exists(answer["hold_until"]):
        time.sleep(0.05)
sys.stdout.write(answer.get("output_after", ""))
sys.exit(answer.get("status", 0))
"""


@dataclass(frozen=True)
class NxAnswer:
    """What the stand-in answers a call with; :data:`_NX_STAND_IN_PROGRAM` reads these fields.

    ``output`` is printed first; with ``hold_until``, the answer then holds until that file
    exists; ``output_after`` is printed once it does, and the call exits ``status``.
    """

    status: int = 0
    output: str = ""
    hold_until: str | None = None
    output_after: str = ""


@dataclass(frozen=True)
class NxCall:
    """One invocation the Nx stand-in received."""

    argv: tuple[str, ...]
    cwd: Path
    #: The whole environment it was handed, so a journey can run a target's declared
    #: command under exactly what the recipe gave Nx.
    environment: dict[str, str]

    @property
    def nx_environment(self) -> dict[str, str]:
        """The `NX_*` variables and :data:`NX_ENVIRONMENT` this call received."""
        return {
            name: value
            for name, value in self.environment.items()
            if name.startswith("NX_") or name in NX_ENVIRONMENT
        }


@dataclass(frozen=True)
class NxStandIn:
    """A recording Nx, installed at a workspace's `node_modules/.bin/nx`.

    Nx is a published CLI a recipe delegates to, so it is doubled at its binary as
    `tests/AGENTS.md` sanctions for every such CLI; the recipe, `scripts/nx.sh` and the
    shell around it still run unmodified. ``entry_point`` is the executable to install:
    a two-line wrapper handing every call to the program beside it.
    """

    entry_point: Path
    recording: Path
    answers: Path

    def install(self, workspace: Path) -> None:
        """Put the stand-in at ``workspace``'s `node_modules/.bin/nx`, replacing a link there.

        A link is unlinked rather than written through, so a copy sharing this checkout's
        install through `share_this_checkouts_install` leaves that install unwritten.
        """
        shim = workspace / "node_modules" / ".bin" / "nx"
        shim.parent.mkdir(parents=True, exist_ok=True)
        if shim.is_symlink() or shim.exists():
            shim.unlink()
        shutil.copy2(self.entry_point, shim)

    def answer(
        self,
        *,
        status: int = 0,
        output: str = "",
        argv: Sequence[str] | None = None,
        hold_until: Path | None = None,
        output_after: str = "",
    ) -> None:
        """Make later calls print ``output`` and exit ``status``.

        With ``argv``, only calls with exactly those arguments answer so, and every other
        call keeps the default answer; without it, this is the default. ``hold_until``
        holds the answer after ``output`` until that file exists, and ``output_after`` is
        printed once it does.
        """
        configured = json.loads(self.answers.read_text("utf-8")) if self.answers.exists() else {}
        answer = asdict(
            NxAnswer(
                status=status,
                output=output,
                hold_until=None if hold_until is None else str(hold_until),
                output_after=output_after,
            )
        )
        if argv is None:
            configured["default"] = answer
        else:
            configured.setdefault("calls", {})[" ".join(argv)] = answer
        self.answers.write_text(json.dumps(configured), "utf-8")

    def calls(self) -> list[NxCall]:
        if not self.recording.exists():
            return []
        return [
            NxCall(tuple(entry["argv"]), Path(entry["cwd"]), entry["environment"])
            for entry in map(json.loads, self.recording.read_text("utf-8").splitlines())
        ]

    def argvs(self) -> list[list[str]]:
        return [list(call.argv) for call in self.calls()]


def nx_stand_in(records: Path, trace: Path | None = None) -> NxStandIn:
    """A recording Nx whose program, recording and answer live under ``records``.

    ``records`` sits outside every workspace the stand-in is installed in, so nothing it
    writes is part of a tree a recipe diffs or commits. With ``trace``, each call also
    appends `nx <arguments>` to that file, for a journey reading Nx's calls in order
    beside the other doubles that write there.
    """
    records.mkdir(parents=True, exist_ok=True)
    program = records / "nx-stand-in.py"
    program.write_text(_NX_STAND_IN_PROGRAM, encoding="utf-8")
    recording, answers = records / "nx-calls.jsonl", records / "nx-answer.json"
    entry_point = records / "nx"
    # llmlint: ignore[e2e_not_mocked] Nx is a published CLI the recipes delegate to, doubled at its binary and nowhere above it as tests/AGENTS.md permits; Nx's own selection, caching and ordering are proven in its repository.  # noqa: E501 - a directive is one line
    entry_point.write_text(
        "#!/usr/bin/env bash\n"
        f"exec {shlex.quote(sys.executable)} -I {shlex.quote(str(program))} "
        f"{shlex.quote(str(recording))} {shlex.quote(str(answers))} "
        f'{shlex.quote(str(trace or ""))} "$@"\n',
        encoding="utf-8",
    )
    entry_point.chmod(0o755)
    return existing_nx_stand_in(records)


def existing_nx_stand_in(records: Path) -> NxStandIn:
    """The stand-in `nx_stand_in` already made under ``records``, as it was made."""
    entry_point = records / "nx"
    assert entry_point.is_file(), f"no Nx stand-in was made under {records}"
    return NxStandIn(
        entry_point=entry_point,
        recording=records / "nx-calls.jsonl",
        answers=records / "nx-answer.json",
    )


def double_nx(workspace: Path, records: Path) -> NxStandIn:
    """Install a recording Nx at ``workspace``'s `node_modules/.bin/nx`; see `NxStandIn`."""
    stand_in = nx_stand_in(records)
    stand_in.install(workspace)
    return stand_in


def bun_installing_the_nx_stand_in(bin_dir: Path, stand_in: NxStandIn) -> Path:
    """A `bun` on ``bin_dir`` that runs the real one, then swaps the Nx it installed.

    For a recipe whose own installer writes `node_modules/.bin/nx` mid-run, as `just
    bootstrap`'s does: the published installer is what is doubled, never the recipe. Each
    install that leaves Bun's own shim behind records where that shim resolved — the
    evidence the pinned Nx was installed — before the stand-in replaces it. Returns that
    record's path.
    """
    real = shutil.which("bun")
    assert real is not None, "no bun on PATH to install with"
    installed = bin_dir.parent / "bun-installed-nx"
    bin_dir.mkdir(parents=True, exist_ok=True)
    bun = bin_dir / "bun"
    bun.write_text(
        f"""#!/usr/bin/env bash
status=0
{shlex.quote(real)} "$@" || status=$?
shim="$PWD/node_modules/.bin/nx"
if [[ -e "$shim" ]] && ! cmp -s "$shim" {shlex.quote(str(stand_in.entry_point))}; then
  readlink -f "$shim" >{shlex.quote(str(installed))}
  rm -f "$shim" && cp {shlex.quote(str(stand_in.entry_point))} "$shim"
fi
exit "$status"
""",
        encoding="utf-8",
    )
    bun.chmod(0o755)
    return installed


def pinned_nx_installation_problems(root: Path, shim_target: Path | None = None) -> list[str]:
    """What is wrong with ``root``'s install of the Nx its `package.json` pins, if anything.

    Read without running Nx: `node_modules/nx/package.json` names the pinned release, and
    `node_modules/.bin/nx` is an executable shim resolving into that package. Where a
    journey's installer double has since swapped the shim, ``shim_target`` is where the
    one Bun wrote resolved.
    """
    manifest = json.loads((root / "package.json").read_text(encoding="utf-8"))
    pinned = str(manifest["devDependencies"]["nx"])
    package = root / "node_modules" / "nx" / "package.json"
    problems = []
    if not package.is_file():
        return [f"{package} is missing, so no Nx is installed"]
    installed = json.loads(package.read_text(encoding="utf-8"))["version"]
    if installed != pinned:
        problems.append(f"node_modules/nx is {installed}, where package.json pins {pinned}")
    target = shim_target or (root / "node_modules" / ".bin" / "nx").resolve()
    if not (target.is_file() and os.access(target, os.X_OK)):
        problems.append(f"the node_modules/.bin/nx shim resolves to {target}, not an executable")
    elif not target.is_relative_to((root / "node_modules" / "nx").resolve()):
        problems.append(f"the node_modules/.bin/nx shim resolves outside node_modules/nx: {target}")
    return problems


@dataclass(frozen=True)
class DeclaredTarget:
    """A target's command as its declarations state it, ready to run as Nx would."""

    command: str
    cwd: Path
    environment: dict[str, str]

    def run(
        self, environment: dict[str, str], timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run the command through the shell, as Nx's run-commands does, in its `cwd`."""
        return subprocess.run(
            ["/bin/sh", "-c", self.command],
            cwd=self.cwd,
            env={**environment, **self.environment},
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout,
        )


# llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] The source is Nx's own
# target resolution, and the only drift gate against it would run Nx, which this task's
# journeys exist not to do. So the subset restated here, these constants and the reader
# below, is the narrowest the journeys need; the reader refuses every declaration outside
# it instead of guessing; its journeys in tests/e2e/budget_gate/test_budget_target_e2e.py
# prove each refusal; and the change that introduced it reconciled its four resolved
# targets against Nx 23.1.3's `nx show project --json` once, command, cwd and env alike.
#: The one executor whose resolution `declared_target` models: a shell command.
RUN_COMMANDS = "nx:run-commands"
#: The only `options` it models. Any other — `commands`, `args`, `parallel`, `envFile`, … —
#: changes what Nx runs in a way this reader does not restate, so it is refused.
MODELLED_OPTIONS = frozenset({"command", "cwd", "env"})
#: The only interpolation tokens it resolves; any other left in a command is refused.
MODELLED_TOKENS = ("{projectRoot}", "{workspaceRoot}", "{projectName}")
#: The files Nx loads into a task's environment when they exist, which this reader does not.
ENV_FILES = (".env", ".local.env", ".env.local")


def declared_target(workspace: Path, project_root: str, target: str) -> DeclaredTarget:
    """The command ``target`` of the project at ``project_root`` runs, read at test time.

    The project's own `project.json` entry, which a target needs in order to exist at all,
    merged over ``workspace``'s `nx.json` `targetDefaults` entry for it — `options` key by
    key, as Nx merges them — with the :data:`MODELLED_TOKENS` resolved. A journey whose
    subject is what a target's command does runs this, so a command renamed or removed in
    the declarations is a failure here rather than a stale copy in a test.

    It models one small subset of how Nx resolves a target — a `nx:run-commands` string
    command with `cwd` and `env`, and no environment file — and refuses every declaration
    outside it, so where Nx would run something else this raises rather than running a
    different command.
    """
    defaults = json.loads((workspace / "nx.json").read_text(encoding="utf-8"))["targetDefaults"]
    project = json.loads((workspace / project_root / "project.json").read_text(encoding="utf-8"))
    task = f"{project['name']}:{target}"
    declared = project.get("targets", {})
    if target not in declared:
        raise LookupError(f"{project['name']} declares no {target!r} target")
    default, own = defaults.get(target, {}), declared[target]
    for entry in (default, own):
        if entry.get("executor", RUN_COMMANDS) != RUN_COMMANDS:
            raise LookupError(f"{task} runs the executor {entry['executor']}, not a command")
        unmodelled = set(entry.get("options", {})) - MODELLED_OPTIONS
        if unmodelled:
            raise LookupError(f"{task} declares options this reader does not model: {unmodelled}")
    loaded = [
        name
        for name in ENV_FILES
        for root in {workspace, workspace / project_root}
        if (root / name).exists()
    ]
    if loaded:
        raise LookupError(f"Nx would load {loaded} into {task}'s environment, which this does not")
    options = {**default.get("options", {}), **own.get("options", {})}
    command = own.get("command", default.get("command")) or options.get("command")
    if not isinstance(command, str):
        raise LookupError(f"{task} declares no command to run")

    def resolved(text: str) -> str:
        for token, value in zip(
            MODELLED_TOKENS, (project_root or ".", str(workspace), project["name"]), strict=True
        ):
            text = text.replace(token, value)
        unresolved = re.findall(r"\{[A-Za-z][\w.]*\}", text)
        if unresolved:
            raise LookupError(f"{task} interpolates {unresolved}, which this reader does not model")
        return text

    return DeclaredTarget(
        command=resolved(command),
        cwd=workspace / resolved(options.get("cwd", project_root or ".")),
        environment={name: resolved(str(value)) for name, value in options.get("env", {}).items()},
    )


# llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate]


def share_this_checkouts_node_modules(copy: Path) -> None:
    """The `node_modules` half of `share_this_checkouts_install`, for a scratch workspace.

    One symlink per entry of this checkout's, but for `.bin`, a real directory of one
    symlink per command, so a double replaces its link and never this checkout's install.
    """
    modules = REPO_ROOT / "node_modules"
    (copy / "node_modules" / ".bin").mkdir(parents=True)
    for entry in modules.iterdir():
        if entry.name != ".bin":
            (copy / "node_modules" / entry.name).symlink_to(entry)
    for entry in (modules / ".bin").iterdir():
        (copy / "node_modules" / ".bin" / entry.name).symlink_to(entry)
