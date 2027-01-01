"""What of this host serves planning, held to the list `AGENTS.md` states.

This host's planning is configuration: `templates/planning/`'s plan graphs, the judged rules
of `config/plan-checklist.llmlint.yml`, and the launch config's check and plan-edit hook. The
host code left serving it is a short named list — two residue files computing something
no library holds, and thin wrappers composing library verbs — stated once under
`AGENTS.md`'s **What of this host serves planning.** This gate reconciles that list with
the tree:

* **Retired means gone.** No tracked file names a module, script or recipe the cutover
  deleted (`RETIRED_MODULES`, `RETIRED_SCRIPTS`, `RETIRED_FILES`, `RETIRED_RECIPES`),
  outside recorded fixtures. Spike staleness went with `scripts/spike-records.sh`: no
  tracked script, recipe or template reads or writes a spike attestation
  (`RETIRED_ATTESTATIONS`) or waits on a run by polling its status or watch in a loop.
* **Only the named files speak planning.** Every tracked file under `orchestrator/` or
  `scripts/` that invokes a planning verb of the engine, store or graph runner
  (`PLANNING_VERB`) or reads or writes task, project or document records (`RECORD_VERB`),
  outside its comments and docstrings, is residue, a thin wrapper, or a shared module
  `SHARED` lists with the purpose that is not planning.
* **A wrapper composes and decides nothing.** Each thin wrapper's commands are library
  verbs and the shell's own plumbing; it runs no program `FOREIGN` names and sources no
  helper outside `SHARED`. The planning recipes likewise run only library verbs and named wrappers.
* **Nothing reached hides a rule.** Walking everything the planning road reaches — each
  planning recipe's body, every command a planning template's command step or a launch
  config names, then every script those exec or source and every module they import —
  finds only residue, wrappers and `SHARED` files, and no `SHARED` file invokes a planning
  verb except where its entry says why.
* **The review hook reads its plan from the engine.** `scripts/review-plan-item.sh`, the
  plan-edit hook `onepipeline plan review` drives, invokes the plan store for nothing but the
  board-copy amendment's `task show` and a registered output's images, by `document show`,
  and the engine for nothing at all: every store and engine invocation it makes, however the
  binary is spelled — by path, by name, through a variable or a wrapper naming it — is found
  and held to that, so its plan context is the hook document's alone. Of `onevcs` it calls
  `resolve` alone, which answers the checkout of each repository the document names, so a
  judge reads that code. And no tracked script or recipe parses a judge's `failed its bar`
  stderr, filters documents on the design-doc template with jq, or renders the brief template
  to validate an answer: the judge's `judge-verdict` envelope, `document list --metadata` and
  `template validate` are those.
* **`AGENTS.md` says so.** It names each residue file with what it computes and each
  wrapper with the verbs it calls, every verb named being one its file calls, and it no
  longer says a correction to a node a review cleared is checked deterministically only.

It reads every tracked file, so every test here is `reads_docs`, the `tree-scans` project's
whole-workspace tier.
"""

from __future__ import annotations

import ast
import io
import re
import subprocess
import tokenize
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import NamedTuple

import pytest

from orchestrator.root import REPO_ROOT

pytestmark = pytest.mark.reads_docs

#: The `orchestrator/` modules the cutover deleted.
RETIRED_MODULES = (
    "accepted_opaque",
    "adoption_guard",
    "criteria_guard",
    "design_approval",
    "design_chain",
    "design_review",
    "envelope_review",
    "plan_budgets",
    "plan_check",
    "plan_checklist_budgets",
    "plan_copy",
    "plan_locations",
    "plan_records",
    "plan_review",
    "plan_units",
    "planned_tasks",
    "publication_guard",
    "spike_branches",
    "spike_brief",
    "spike_brief_budgets",
    "spike_brief_flow",
    "spike_flow",
    "spike_plan",
    "structural_guard",
    "task_body",
)
#: The `scripts/` files the cutover deleted, by stem.
RETIRED_SCRIPTS = (
    "envelope-review",
    "envelope-review-bar",
    "finish-plan",
    "launch-flow",
    "plan",
    "plan-brief",
    "plan-check",
    "plan-checklist",
    "plan-root-env",
    "review-plan",
    "spike-brief-ready",
    "spike-evidence-check",
    "spike-records",
)
#: The planning recipes the cutover deleted, as `just <name>` invokes them: `approve-design`
#: since a design approval is the planning run's own question, recorded by its adapter.
RETIRED_RECIPES = ("spike-unaffected", "approve-design")
#: The attestation kinds spike staleness kept, which nothing reads or writes since the engine's
#: redo of changed work carries it; records already in a store stay as inert metadata.
RETIRED_ATTESTATIONS = ("spike-definition", "spike-evidence")
#: Other files the cutover deleted, by path.
RETIRED_FILES = (
    "config/budgets-migration.yaml",
    "config/plan-review-verdict.schema.json",
    "docs/plan-review-refusals.json",
    "docs/plan-review-refusals.md",
)
#: Tracked trees that are recorded data rather than prose or code: a run's journal, a
#: model's transcript, a store snapshot, quoting what was true when it was recorded.
RECORDED = ("tests/fixtures/",)

#: The residue: host code computing something no library holds.
RESIDUE = (
    "scripts/render-diagram.sh",
    "scripts/budget-design-doc-summary.sh",
)
#: The thin wrappers, as `AGENTS.md` names them.
WRAPPERS = (
    "scripts/review-plan-item.sh",
    "scripts/plan-attestation-check.sh",
    "scripts/plan-user-words-check.sh",
    "scripts/design-approval.sh",
    "scripts/run-ended.sh",
    "justfile",
)
#: The planning recipes.
RECIPES = (
    "plan",
    "refresh-plan",
    "finish-plan",
    "refresh-design",
    "spikes",
    "check-plan",
    "review-plan",
    "review-plan-records",
    "copy-plan",
)


#: Shared host modules the planning road reaches, each with the purpose it serves that is
#: not planning. A module here holds no planning rule; where one matches `PLANNING_VERB` or
#: `RECORD_VERB` anyway, its entry says why.
class Shared(NamedTuple):
    """A shared module the planning road reaches: the purpose it serves that is not planning,
    and, where it matches a planning pattern anyway, why."""

    purpose: str
    matches: str | None = None


SHARED: dict[str, Shared] = {
    "scripts/onepipeline.sh": Shared(
        "the engine wrapper every verb goes through: the pinned binary, the template root, "
        "the acting session and the launch config",
        matches=(
            "it gives `plan check` the `--require-rendered` answer its project launches "
            "under — `false` for a spikes project, `true` for every other — the engine's own "
            "rendered-only check, which a `start` reads from the launch config instead"
        ),
    ),
    "scripts/orchestrate.sh": Shared("the orchestrate recipe's launch defaults and labels"),
    "scripts/plan-store.sh": Shared(
        "establishes the board credential, then runs the store verb given"
    ),
    "scripts/credentials-env.sh": Shared("loads the credentials every launch and board verb uses"),
    "scripts/require-provisioned.sh": Shared("refuses a checkout whose locked tools are absent"),
    "scripts/template-env.sh": Shared("exports this checkout's template root to the engine"),
    "scripts/launcher-session.sh": Shared("names the acting manager session"),
    "scripts/ask-manager-env.sh": Shared("exports the ask-manager seam every launch carries"),
    "scripts/decline-ruling-env.sh": Shared(
        "exports the decline-ruling seam the judge config's run-level grant names"
    ),
    "scripts/follow-up-draft.sh": Shared("drafts one follow-up into the drafts source"),
    "scripts/dispatch-env-hook.sh": Shared(
        "the engine's dispatch-env hook: each dispatch's environment"
    ),
    "scripts/dispatch-env.sh": Shared("composes each dispatch's environment"),
    "scripts/lock-timeout.sh": Shared("exports the publication lock timeout"),
    "scripts/nx.sh": Shared("runs Nx for the checks a dispatch's gate measures"),
    "scripts/preserved-log.sh": Shared("keeps a stage's redacted log"),
    "orchestrator/host_installs.py": Shared(
        "the table of what this host installs, which the release-pin tests and "
        "`config/onevcs.releases.yml`'s `installs` are held to"
    ),
    "orchestrator/record_shapes.py": Shared(
        "a plan node's id type and the normalized-origin parser"
    ),
    "orchestrator/run_reading.py": Shared("reads a run's settlement, as the engine publishes it"),
    "orchestrator/npm_installs.py": Shared("the engine's npm install, every verb's binary"),
    "orchestrator/gate_impact.py": Shared("measures what the gate leaves on the host"),
    "orchestrator/redaction.py": Shared("the redaction rule every kept log is written under"),
    "orchestrator/root.py": Shared("this checkout's root"),
}

#: A planning verb of the engine, the store or the graph runner.
PLANNING_VERB = re.compile(
    r"\bplan check\b|\bproject (?:create|copy|attest)\b|\battestation check\b"
    r"|\b(?:task|document) attest\b|\bonepipeline(?:\.sh)?\"? attest\b|--judge-only"
)
#: A read or write of task, project or document records, through the CLI or the SDK.
RECORD_VERB = re.compile(
    r"\b(?:task|project|document) (?:list|show|create|update|render|answers|graph|metadata)\b"
    r"|client\(\)\.(?:task|project|document)_"
)
#: A program a thin wrapper may not run: an interpreter or a tool that would hold logic of
#: its own. A wrapper composes library verbs with the shell's own plumbing — `jq`, `sed`,
#: `head`, `cat`, `mktemp` — and nothing else.
FOREIGN = re.compile(
    r"(?:^|[|;&(]|\$\(|\bthen|\bdo|\belse|\bexec)\s*"
    r"(python3?|uv|node|bun|npx|perl|ruby|awk|gawk|gh|curl|git)\b",
    re.MULTILINE,
)
#: Every path a thin wrapper may run, besides the named wrappers and `SHARED` helpers: the
#: locked library CLIs, llmlint among them.
LIBRARY_PATHS = frozenset(
    {
        "node_modules/.bin/onetaskgraph",
        ".venv/bin/oneagentgraph",
        ".venv/bin/onevcs",
        ".venv/bin/llmlint",
    }
)


def _tracked() -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True
    ).stdout
    return [path for path in listed.decode().split("\0") if path]


@cache
def _text(path: str) -> str:
    try:
        return (REPO_ROOT / path).read_text(encoding="utf-8")
    except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
        return ""


@cache
def _code(path: str) -> str:
    """``path``'s text without its comments, and a Python file's without its docstrings."""
    text = _text(path)
    if path.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return text
        lines = text.splitlines()
        documented = set()
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
                value = body[0].value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    documented.update(range(body[0].lineno - 1, body[0].end_lineno or 0))
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                row = token.start[0] - 1
                lines[row] = lines[row][: token.start[1]]
        return "\n".join(line for index, line in enumerate(lines) if index not in documented)
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def _retired_pattern() -> re.Pattern[str]:
    names = "|".join(RETIRED_MODULES)
    stems = "|".join(re.escape(stem) for stem in RETIRED_SCRIPTS)
    files = "|".join(re.escape(path) for path in RETIRED_FILES)
    recipes = "|".join(re.escape(name) for name in RETIRED_RECIPES)
    return re.compile(
        rf"orchestrator[./](?:{names})\b"
        rf"|from orchestrator import [^\n]*\b(?:{names})\b"
        rf"|(?<![\w-])scripts/(?:{stems})\.sh\b"
        rf"|{files}"
        rf"|\bjust (?:{recipes})\b"
    )


#: How a history note says it is one: it names what the planning cutover retired.
HISTORY_NOTE = re.compile(
    r"\bplanning cutover (?:retired|deleted)\b|\b(?:retired|deleted) (?:by|in|with) the planning"
    r" cutover\b"
)


def _paragraphs(text: str) -> Iterator[tuple[int, list[str]]]:
    """Each run of non-blank lines of ``text``, with the number of its first line."""
    block: list[str] = []
    start = 1
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip():
            if not block:
                start = number
            block.append(line)
        elif block:
            yield start, block
            block = []
    if block:
        yield start, block


def test_no_tracked_file_names_a_retired_module_script_or_file() -> None:
    """Outside recorded fixtures and history notes — a paragraph saying what the planning
    cutover retired or deleted, which `HISTORY_NOTE` recognizes."""
    retired = _retired_pattern()
    this = str(Path(__file__).resolve().relative_to(REPO_ROOT))
    found = [
        f"{path}:{start + offset}: {line.strip()[:160]}"
        for path in _tracked()
        if path != this and not path.startswith(RECORDED)
        for start, block in _paragraphs(_text(path))
        if not HISTORY_NOTE.search(re.sub(r"[\s#:]+", " ", " ".join(block)))
        for offset, line in enumerate(block)
        if retired.search(line)
    ]
    assert not found, "these name what the planning cutover deleted:\n" + "\n".join(found)


def test_every_retired_file_is_gone() -> None:
    present = [
        path
        for path in (
            *(f"orchestrator/{name}.py" for name in RETIRED_MODULES),
            *(f"scripts/{stem}.sh" for stem in RETIRED_SCRIPTS),
            *RETIRED_FILES,
        )
        if (REPO_ROOT / path).exists()
    ]
    assert not present, present


def test_every_retired_recipe_is_gone() -> None:
    justfile = _text("justfile")
    present = [
        name
        for name in RETIRED_RECIPES
        if re.search(rf"^{re.escape(name)}(?: [^:]*)?:", justfile, re.MULTILINE)
    ]
    assert not present, f"the justfile still defines {present}"


def _staleness_sources() -> list[str]:
    """Every tracked script, the justfile and every template: what could keep spike staleness."""
    return [
        path
        for path in _tracked()
        if path == "justfile" or path.startswith(("scripts/", "templates/"))
    ]


def test_nothing_reads_or_writes_a_spike_attestation() -> None:
    kinds = re.compile(rf"(?<![\w-])(?:{'|'.join(map(re.escape, RETIRED_ATTESTATIONS))})(?![\w-])")
    found = [
        f"{path}: {hit.group(0)}"
        for path in _staleness_sources()
        if (REPO_ROOT / path).is_file()
        for hit in kinds.finditer(_code(path) if path.endswith((".sh", ".py")) else _text(path))
    ]
    assert not found, "these still name a retired spike attestation:\n" + "\n".join(found)


#: A shell loop whose body reads a run's status or watches it, up to the loop's `done`.
POLLING_LOOP = re.compile(
    r"^\s*(?:while|until)\b(?:(?!^\s*done\b).)*?\bonepipeline(?:\.sh)? (?:status|watch)\b",
    re.MULTILINE | re.DOTALL,
)


def test_nothing_waits_on_a_run_by_polling_its_status_or_watch() -> None:
    found = [
        path
        for path in _staleness_sources()
        if (REPO_ROOT / path).is_file()
        and POLLING_LOOP.search(_code(path) if path.endswith((".sh", ".py")) else _text(path))
    ]
    assert not found, f"these wait on a run in a loop of their own: {found}"


def _speaks_planning(path: str) -> str | None:
    code = _code(path)
    for pattern in (PLANNING_VERB, RECORD_VERB):
        if found := pattern.search(code):
            return found.group(0)
    return None


def test_only_the_named_files_invoke_a_planning_verb_or_touch_records() -> None:
    named = {*RESIDUE, *WRAPPERS}
    unnamed = [
        f"{path}: {verb!r}"
        for path in _tracked()
        if path.startswith(("orchestrator/", "scripts/"))
        and path not in named
        and (verb := _speaks_planning(path)) is not None
        and not (path in SHARED and SHARED[path].matches is not None)
    ]
    assert not unnamed, (
        "these files speak planning but are neither residue, a wrapper, nor a shared module "
        "whose `SHARED` entry says why it matches:\n" + "\n".join(unnamed)
    )


def test_every_shared_entry_that_says_why_it_matches_still_does() -> None:
    stale = [
        path
        for path, entry in SHARED.items()
        if entry.matches is not None and _speaks_planning(path) is None
    ]
    assert not stale, f"these no longer match, so their reason is stale: {stale}"


def _recipe(name: str) -> str:
    """The body of the justfile recipe ``name``."""
    lines = _text("justfile").splitlines()
    header = re.compile(rf"^{re.escape(name)}(?: [^:]*)?:")
    body: list[str] = []
    inside = False
    for line in lines:
        if not inside:
            inside = bool(header.match(line))
            continue
        if line and not line[0].isspace():
            break
        body.append(line)
    assert body, f"the justfile has no recipe {name!r}"
    return "\n".join(body)


def _discard_lines() -> str:
    text = _text("scripts/run-ended.sh")
    start = text.index("discard_spike_branches() {")
    return text[start : text.index("\n}\n", start)]


def _wrapper_bodies() -> Iterator[tuple[str, str]]:
    for path in (
        "scripts/review-plan-item.sh",
        "scripts/plan-attestation-check.sh",
        "scripts/plan-user-words-check.sh",
        "scripts/design-approval.sh",
    ):
        yield path, _text(path)
    yield "scripts/run-ended.sh (spike discard)", _discard_lines()
    for recipe in RECIPES:
        yield f"justfile ({recipe})", _recipe(recipe)


@pytest.mark.parametrize(("where", "body"), list(_wrapper_bodies()), ids=lambda one: str(one)[:40])
def test_a_thin_wrapper_composes_only_library_verbs(where: str, body: str) -> None:
    code = "\n".join(line for line in body.splitlines() if not line.lstrip().startswith("#"))
    foreign = sorted({found.group(1) for found in FOREIGN.finditer(code)})
    assert not foreign, f"{where} runs {foreign}, which is neither a library verb nor plumbing"
    assert not re.search(r"-m orchestrator|orchestrator/\w+\.py", code), (
        f"{where} runs host Python, which no planning wrapper does"
    )
    named = {*RESIDUE, *WRAPPERS, *SHARED, *LIBRARY_PATHS}
    paths = set(re.findall(r"(?:(?:\.venv/|node_modules/\.)bin/\w+|scripts/[\w.-]+\.sh)", code))
    paths |= {f"scripts/{one}" for one in re.findall(r"\$script_dir/([\w.-]+\.sh)", code)}
    unnamed = sorted(path for path in paths if path not in named)
    assert not unnamed, f"{where} runs {unnamed}, which is no library verb or named helper"


def _references(path: str) -> set[str]:
    """Every file under `orchestrator/` or `scripts/` that ``path`` execs, sources or imports."""
    code = _code(path)
    found: set[str] = set()
    if path.endswith(".py"):
        try:
            tree = ast.parse(_text(path))
        except SyntaxError:
            tree = None
        for node in ast.walk(tree) if tree else ():
            match node:
                case ast.ImportFrom(module=str(module), names=names) if module.startswith(
                    "orchestrator"
                ):
                    parts = "/".join(module.split("."))
                    found.add(f"{parts}.py")
                    found.update(f"{parts}/{alias.name}.py" for alias in names)
                case ast.Import(names=names):
                    found.update(
                        alias.name.replace(".", "/") + ".py"
                        for alias in names
                        if alias.name.startswith("orchestrator.")
                    )
    for match in re.finditer(r"(?:scripts/|\$script_dir/|\"\$script_dir\"/)([\w.-]+\.sh)", code):
        found.add(f"scripts/{match.group(1)}")
    for match in re.finditer(r"(orchestrator/[\w/]+\.py)|-m (orchestrator(?:\.\w+)+)", code):
        found.add(match.group(1) or match.group(2).replace(".", "/") + ".py")
    return {one for one in found if (REPO_ROOT / one).is_file()}


def _reached() -> set[str]:
    seeds: set[str] = set()
    for recipe in RECIPES:
        seeds |= _references_in(_recipe(recipe))
    for template in sorted((REPO_ROOT / "templates" / "planning").glob("*.j2")):
        seeds |= _references_in(_text(str(template.relative_to(REPO_ROOT))))
    for config in (
        "config/onepipeline.launch.yaml",
        "config/onepipeline.workflows.yaml",
        ".onepipeline/config.yaml",
    ):
        seeds |= _references_in(_code(config))
    reached: set[str] = set()
    pending = sorted(seeds)
    while pending:
        one = pending.pop()
        if one in reached:
            continue
        reached.add(one)
        pending.extend(sorted(_references(one) - reached))
    return reached


def _references_in(text: str) -> set[str]:
    found = {f"scripts/{name}" for name in re.findall(r"scripts/([\w.-]+\.sh)", text)}
    found |= set(re.findall(r"orchestrator/[\w/]+\.py", text))
    return {one for one in found if (REPO_ROOT / one).is_file()}


def test_everything_the_planning_road_reaches_is_named() -> None:
    reached = _reached()
    assert "scripts/review-plan-item.sh" in reached and "scripts/run-ended.sh" in reached, reached
    unnamed = sorted(reached - {*RESIDUE, *WRAPPERS, *SHARED})
    assert not unnamed, (
        "the planning road reaches these, which are neither residue, a wrapper, nor a shared "
        "module `SHARED` lists with its purpose:\n" + "\n".join(unnamed)
    )


def test_every_shared_entry_is_a_tracked_file() -> None:
    tracked = set(_tracked())
    assert not [path for path in SHARED if path not in tracked], sorted(set(SHARED) - tracked)


def _ownership_section() -> str:
    text = _text("AGENTS.md")
    start = text.index("**What of this host serves planning.**")
    return text[start : text.index("\n\n", text.index("\n- ", start))]


def _bullets() -> dict[str, str]:
    bullets = {}
    for line in _ownership_section().splitlines():
        if found := re.match(r"- `([^`]+)` — (.+)", line):
            bullets[found.group(1)] = found.group(2)
    return bullets


def test_agents_md_names_each_residue_file_with_what_it_computes() -> None:
    bullets = _bullets()
    for path in RESIDUE:
        assert path in bullets, f"AGENTS.md's ownership list does not name {path}"
        assert len(bullets[path].split()) >= 5, (path, bullets[path])


def test_agents_md_names_each_wrapper_with_verbs_it_calls() -> None:
    bullets = _bullets()
    assert set(bullets) == {*RESIDUE, *WRAPPERS}, sorted(bullets)
    for path in WRAPPERS:
        named = re.findall(
            r"`((?:onetaskgraph|onepipeline|oneagentgraph|onevcs|llmlint|just) [^`]+)`",
            bullets[path],
        )
        assert named, f"AGENTS.md names no verb for {path}"
        code = _code(path) if path != "justfile" else "\n".join(_recipe(one) for one in RECIPES)
        for verb in named:
            words = verb.split()[1:]
            phrase = " ".join(word for word in words if not word.startswith("--"))
            flags = [word for word in words if word.startswith("--")]
            assert phrase in code or not phrase, f"{path} does not call `{verb}`"
            for flag in flags:
                assert flag in code, f"{path} does not pass {flag} (`{verb}`)"
    assert "`tests/tree_scans/test_planning_ownership.py` holds it" in re.sub(
        r"\s+", " ", _text("AGENTS.md")
    )


def test_agents_md_no_longer_says_a_cleared_correction_is_checked_deterministically() -> None:
    text = re.sub(r"\s+", " ", _text("AGENTS.md"))
    sentences = re.split(r"(?<=[.!?])\s", text)
    stale = [
        sentence
        for sentence in sentences
        if re.search(r"\bdeterministic", sentence, re.IGNORECASE)
        and re.search(r"\b(?:clear(?:ed|s)?|already reviewed)\b", sentence, re.IGNORECASE)
        and re.search(r"\b(?:correction|amend|retry|requeue|edit)", sentence, re.IGNORECASE)
    ]
    assert not stale, stale
    assert "plan_edit_hook" in text and "scripts/review-plan-item.sh" in text


#: The binaries whose invocations the review hook is held to, by what names each: its
#: installed path or bare name, or a wrapper running it.
HOOK_BINARIES = {
    "onetaskgraph": re.compile(r"(?:.*/)?onetaskgraph"),
    "onepipeline": re.compile(r"(?:.*/)?onepipeline(?:\.sh)?"),
    "oneagentgraph": re.compile(r"(?:.*/)?oneagentgraph"),
    "onevcs": re.compile(r"(?:.*/)?onevcs"),
}
#: The plan-store and engine verbs the hook may no longer call: its context is the document's.
HOOK_FORBIDDEN = frozenset(
    {
        "onetaskgraph task list",
        "onetaskgraph project show",
        "onetaskgraph project graph",
        "onetaskgraph project attestation check",
        "onetaskgraph task attest",
        "onetaskgraph project attest",
        "onepipeline plan writeback-keys",
    }
)
#: The plan-store calls the hook keeps, for what its document does not carry: the board
#: copy's amendment, and a registered output's images.
HOOK_STORE_ADMITTED = frozenset({"onetaskgraph task show", "onetaskgraph document show"})
#: The one `onevcs` call the hook makes: each repository the plan changes, to its checkout.
HOOK_ONEVCS_ADMITTED = frozenset({"onevcs resolve"})
#: A shell word: a quoted string or a run of non-space characters.
_WORD = re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'|[^\s;|&)]+')


def _words(text: str) -> list[str]:
    """``text``'s words, a command substitution's or subshell's opening read as a separator."""
    return [word.strip("\"'") for word in _WORD.findall(re.sub(r"\$\(|[(`]", " ", text))]


def _binary_of(word: str) -> str | None:
    for binary, pattern in HOOK_BINARIES.items():
        if pattern.fullmatch(word):
            return binary
    return None


def _verb(binary: str, words: list[str]) -> str:
    """``binary`` and the subcommand words that follow it, up to its first flag or argument."""
    verb = [binary]
    for word in words[:3]:
        if not re.fullmatch(r"[a-z][a-z-]*", word):
            break
        verb.append(word)
    return " ".join(verb)


class Alias(NamedTuple):
    """A shell variable naming a binary: that binary, and the verb words its value carries."""

    binary: str
    leading: list[str]


def hook_invocations(code: str) -> set[str]:
    """Every plan-store, engine and graph-runner verb ``code`` invokes, by binary and verb.

    A variable or array whose value names a binary is an alias of it, carrying any verb words
    its value holds after the binary; every expansion of it — `$x`, `"$x"`, `${x}`,
    `"${x[@]}"` — is an invocation of that binary with those words, then the words after the
    expansion. A wrapper naming a binary, such as `scripts/onepipeline.sh`, is that binary."""
    aliases: dict[str, Alias] = {}
    for found in re.finditer(r"^\s*(?:local\s+|readonly\s+)?(\w+)=(\(?)(.*)$", code, re.MULTILINE):
        value = found.group(3).rstrip(")")
        words = _words(value)
        for index, word in enumerate(words):
            if (binary := _binary_of(word)) is not None:
                aliases[found.group(1)] = Alias(binary, words[index + 1 :])
                break
    invoked: set[str] = set()
    for line in code.splitlines():
        assigned = re.match(r"^\s*(?:local\s+|readonly\s+)?(\w+)=", line)
        if assigned and assigned.group(1) in aliases:
            continue
        words = _words(re.sub(r"^\s*(?:local\s+|readonly\s+)?\w+=", " ", line))
        for index, word in enumerate(words):
            expanded = re.fullmatch(r"\$\{?(\w+)(?:\[@\])?\}?", word)
            if expanded and expanded.group(1) in aliases:
                alias = aliases[expanded.group(1)]
                invoked.add(_verb(alias.binary, [*alias.leading, *words[index + 1 :]]))
            elif (binary := _binary_of(word)) is not None:
                invoked.add(_verb(binary, words[index + 1 :]))
    return invoked


@pytest.mark.parametrize(
    ("snippet", "verb"),
    [
        ('"$root/node_modules/.bin/onetaskgraph" task list --project x', "onetaskgraph task list"),
        (
            'st="$root/node_modules/.bin/onetaskgraph"\nx=$("$st" project show "$p")',
            "onetaskgraph project show",
        ),
        (
            'st=node_modules/.bin/onetaskgraph\n"${st}" project graph "$p"',
            "onetaskgraph project graph",
        ),
        (
            'st=onetaskgraph\n$st project attestation check "$p"',
            "onetaskgraph project attestation check",
        ),
        ('j=(onetaskgraph task)\n"${j[@]}" attest "$id"', "onetaskgraph task attest"),
        ('"$script_dir/onepipeline.sh" plan writeback-keys', "onepipeline plan writeback-keys"),
        ('scripts/plan-store.sh onetaskgraph project attest "$p"', "onetaskgraph project attest"),
    ],
)
def test_the_hook_scan_finds_a_call_however_the_binary_is_spelled(snippet: str, verb: str) -> None:
    assert verb in hook_invocations(snippet), hook_invocations(snippet)


def test_the_review_hook_reads_its_plan_from_the_hook_document_alone() -> None:
    invoked = hook_invocations(_code("scripts/review-plan-item.sh"))
    assert {"oneagentgraph run", *HOOK_STORE_ADMITTED} <= invoked, invoked
    assert {one for one in invoked if one.startswith("onevcs")} == HOOK_ONEVCS_ADMITTED, invoked
    named = _bullets()["scripts/review-plan-item.sh"]
    assert all(f"`{verb}" in named for verb in HOOK_ONEVCS_ADMITTED | HOOK_STORE_ADMITTED), named
    forbidden = sorted(invoked & HOOK_FORBIDDEN)
    assert not forbidden, f"scripts/review-plan-item.sh still calls {forbidden}"
    store = sorted(
        one
        for one in invoked
        if one.startswith(("onetaskgraph", "onepipeline")) and one not in HOOK_STORE_ADMITTED
    )
    assert not store, (
        "scripts/review-plan-item.sh calls the plan store or the engine beyond the board copy's "
        f"`task show` and a registered output's `document show`: {store}"
    )


#: What the released verbs replaced: parsing a judge's stderr verdict, filtering documents on
#: the design-doc template with jq, and rendering the brief template to validate an answer.
REPLACED_BY_RELEASES = {
    "parses a judge's `failed its bar` stderr": re.compile(r"failed its bar"),
    "filters documents on the design-doc template with jq": re.compile(
        r"onetaskgraph\.template\"\]\.template\s*==\s*\"onepipeline:design-doc\""
    ),
    "renders the brief template to validate an answer": re.compile(
        r"template render[^\n]*brief\.md\.j2(?:[^\n]*\\\n)*[^\n]*>\s*/dev/null"
    ),
}


def test_no_script_or_recipe_does_what_a_release_now_does() -> None:
    found = [
        f"{path}: {what}"
        for path in _tracked()
        if path == "justfile" or (path.startswith("scripts/") and (REPO_ROOT / path).is_file())
        for what, pattern in REPLACED_BY_RELEASES.items()
        if pattern.search(_code(path))
    ]
    assert not found, "\n".join(found)
