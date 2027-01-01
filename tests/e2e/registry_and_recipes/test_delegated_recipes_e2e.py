"""Every delegated recipe reaches the published CLI it promises, as it promises.

This repository is a configuration layer over four published CLIs, and the `just`
recipes are the seam an operator and a planner actually touch: the names and
argument shapes are what every habit and every doc reference here depends on, and
they are meant to outlive the implementation behind them. What a wrapper owes is
exactly one thing — that the verb it names is reached, with the arguments the
recipe promised — and that is what these journeys hold it to.

They run the real `just` recipes and the real wrapper scripts. Only the published
CLI itself is doubled, at the boundary below the seam under test: each engine is
proven in its own repository, and running a real `onepipeline start` here would
launch agents.

llmlint: ignore-file[shell_test_tiers_stay_split] Every delegated recipe's journey is one
row of this module's table, as `tests/AGENTS.md` states, so that a recipe which starts naming
a different verb fails in one place rather than in an operator's terminal; a project per
recipe would split that table. The table lives in the `registry-and-recipes` project, keyed
on the recipes and scripts its rows drive rather than on the offline unit tier's tree.

llmlint: ignore-file[e2e_not_mocked,tests_mirror_real_usage] The published CLIs are
the boundary these wrappers delegate *to*, so a double there is what makes the
delegation observable; the recipes, the wrapper scripts, and the shell they run in are
all real. The recorded argv is the whole subject here rather than a private detail —
what a recipe *promises* is the verb it reaches and the arguments it reaches it with,
and no user-visible result can distinguish `oneagentgraph sweep --min-age-hours 4`
from `oneagentgraph sweep` on a host where both find nothing. What each verb then does
with those arguments is proven against the real verb in the journeys that own it, and
for this recipe that is `tests/e2e/publish_and_landing/test_sweep_e2e.py`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
from delegation_checkout import (
    CHECKOUT,
    DEFAULTS,
    ENGINE,
    ENGINE_REPORTS_ENV,
    ENGINE_VERSION,
    PINNED_ENGINE,
    READ_API,
    ROOT,
    TEMPLATE_ROOT_TRACE_ENV,
    WRITEBACK_KEYS_ENV,
)
from delegation_checkout import at as _at
from delegation_checkout import delegation_checkout as _checkout
from delegation_checkout import run_recipe as _run
from waits import timeout as e2e_timeout

#: Where the tail's composed answers file is named on a trace line: a scratch file whose
#: name is the system's to choose, so a row states it as this placeholder.
ANSWERS = "--answers <answers>"


def _answers_named(line: str) -> str:
    """``line`` with the scratch answers file it names stated as :data:`ANSWERS`."""
    return re.sub(r"--answers \S+", ANSWERS, line)


class Delegation(NamedTuple):
    """One promise this repository makes: a recipe an operator types, and where it lands.

    The two sides are named because they are different things — the operating
    surface, which is meant to outlive the implementation, and the published command
    line behind it today. A row read as `[0]` and `[1]` invites a third element that
    has to be positioned rather than named.
    """

    recipe: str
    #: What an operator types after the recipe name.
    arguments: tuple[str, ...]
    #: The one command line that invocation must produce, whole.
    published: str
    #: The further command lines a recipe that composes several verbs must produce,
    #: in order, after the one above. Empty for every recipe that reaches exactly one.
    then: tuple[str, ...] = ()
    #: The command lines a recipe reads *before* the one it delegates to, in order.
    #: Separate from `then` so that a read which started landing something would show
    #: up as the ordering it is rather than as a second delegation.
    before: tuple[str, ...] = ()

    @property
    def invocation(self) -> tuple[str, ...]:
        """The `just` invocation, as it is typed."""
        return (self.recipe, *self.arguments)


#: The graph defaults a launch the caller named none of carries, after what was typed, in
#: the order `scripts/orchestrate.sh` adds them.
DAG_GRAPH = " --dag-graph graphs/dag-scope.yaml"
REVIEW_REPLY = " --review-reply-graph graphs/review-reply.yaml"
#: A release a proof installed by hand in place of the pin.
HAND_INSTALLED_ENGINE = "0.37.0"


#: The whole delegation table, as `just` invocation → the command lines it must
#: produce, in order: one for nearly every recipe, and the sequence a recipe that
#: composes several verbs owes. This is the mapping this repository promises, in one
#: place: a recipe that starts naming a different verb, dropping an argument on the
#: way, or reaching only the first of the verbs it composes, fails here rather than in
#: an operator's terminal.
DELEGATIONS = (
    # The two graph flags and the run's kind are the recipe's own addition: both graphs
    # ship defaulted to nothing, so a bare launch runs with no agent watching it and
    # answers no reviewer. Every other launch setting — the run-end hooks, the drafting
    # graph, the bus configuration, the dispatch-env hook, the maintenance schedule, the
    # launch check and the plan-edit hook — is the launch config's, which the wrapper names
    # and nothing here renders as a flag.
    Delegation(
        "orchestrate",
        ("authoring:probe",),
        f"{ENGINE} start {DEFAULTS} authoring:probe{DAG_GRAPH}{REVIEW_REPLY} --label kind=main",
    ),
    Delegation(
        "orchestrate",
        ("authoring:probe", "--detach"),
        f"{ENGINE} start {DEFAULTS} authoring:probe --detach{DAG_GRAPH}{REVIEW_REPLY}"
        " --label kind=main",
    ),
    # A caller who names one keeps it: the flags refuse to be given twice, so adding
    # a default over an explicit one would break the launch outright. Per flag, so
    # naming one leaves the other's default in place.
    Delegation(
        "orchestrate",
        ("authoring:probe", "--dag-graph", "off"),
        f"{ENGINE} start {DEFAULTS} authoring:probe --dag-graph off{REVIEW_REPLY}"
        " --label kind=main",
    ),
    Delegation(
        "orchestrate",
        ("authoring:probe", "--dag-graph=graphs/other.yaml"),
        f"{ENGINE} start {DEFAULTS} authoring:probe --dag-graph=graphs/other.yaml{REVIEW_REPLY}"
        " --label kind=main",
    ),
    Delegation(
        "orchestrate",
        ("authoring:probe", "--review-reply-graph", "graphs/other.yaml"),
        f"{ENGINE} start {DEFAULTS} authoring:probe --review-reply-graph graphs/other.yaml"
        f"{DAG_GRAPH} --label kind=main",
    ),
    Delegation(
        "orchestrate",
        ("authoring:probe", "--review-reply-graph="),
        f"{ENGINE} start {DEFAULTS} authoring:probe --review-reply-graph={DAG_GRAPH}"
        " --label kind=main",
    ),
    # A setting the launch config carries, named by the caller in either spelling and
    # including a blank value, is passed through untouched for the engine to put above the
    # document's key, and adds nothing beside it.
    Delegation(
        "orchestrate",
        ("authoring:probe", "--success-hook", "/elsewhere/on-success", "--pr-author-graph="),
        f"{ENGINE} start {DEFAULTS} authoring:probe"
        " --success-hook /elsewhere/on-success --pr-author-graph="
        f"{DAG_GRAPH}{REVIEW_REPLY} --label kind=main",
    ),
    Delegation(
        "orchestrate",
        ("authoring:probe", "--dispatch-env-hook=", "--maintenance-config", "/elsewhere/s.yaml"),
        f"{ENGINE} start {DEFAULTS} authoring:probe"
        " --dispatch-env-hook= --maintenance-config /elsewhere/s.yaml"
        f"{DAG_GRAPH}{REVIEW_REPLY} --label kind=main",
    ),
    # A caller naming a launch config of their own keeps theirs, and the wrapper names none.
    Delegation(
        "orchestrate",
        ("authoring:probe", "--launch-config=/elsewhere/launch.yaml"),
        f"{ENGINE} start authoring:probe --launch-config=/elsewhere/launch.yaml"
        f"{DAG_GRAPH}{REVIEW_REPLY} --label kind=main",
    ),
    # The run's kind is a label the recipe adds as `kind=main`, and a caller's own `kind`
    # label keeps it in either spelling, because the engine refuses a key given twice; a
    # label of another key leaves the default in place beside it.
    Delegation(
        "orchestrate",
        ("authoring:probe", "--label", "kind=hotfix"),
        f"{ENGINE} start {DEFAULTS} authoring:probe --label kind=hotfix{DAG_GRAPH}{REVIEW_REPLY}",
    ),
    Delegation(
        "orchestrate",
        ("authoring:probe", "--label=kind=hotfix"),
        f"{ENGINE} start {DEFAULTS} authoring:probe --label=kind=hotfix{DAG_GRAPH}{REVIEW_REPLY}",
    ),
    Delegation(
        "orchestrate",
        ("authoring:probe", "--label", "team=listing"),
        f"{ENGINE} start {DEFAULTS} authoring:probe --label team=listing{DAG_GRAPH}{REVIEW_REPLY}"
        " --label kind=main",
    ),
    # Adoption attaches a fresh driver to an intact ledger, which already records the
    # graphs, hooks and dispatch-env hook its launch chose, so no default is added to it.
    Delegation("orchestrate", ("--adopt", "run-1"), f"{ENGINE} adopt run-1"),
    # The planning recipe that reaches one engine verb, through the launch wrapper: the
    # engine's own plan load, whose linked onevcs holds release waits to this host's
    # installs, then the same load verifying the plan's quotes and given only the user-words
    # check, both authoring's, so the first keeps the
    # bare form the wrapper reads a spikes project's rendered-only answer from. `just plan`,
    # `just finish-plan`, `just review-plan` and `just copy-plan` compose several library
    # verbs and are driven whole by `tests/e2e/planning/`.
    Delegation(
        "check-plan",
        ("authoring:probe",),
        f"{ENGINE} plan check authoring:probe",
        then=(
            f"{ENGINE} plan check authoring:probe --require-rendered false"
            " --verify-user-words --check scripts/plan-user-words-check.sh",
        ),
    ),
    Delegation("channel-next", ("run-1",), f"{ENGINE} next run-1"),
    # The read profile is the CLI's own default, so the recipes name no filter and
    # pass one through untouched when the caller does.
    Delegation(
        "channel-next",
        ("run-1", "--filter", "detailed"),
        f"{ENGINE} next run-1 --filter detailed",
    ),
    Delegation("channel-next", ("run-1", "--all"), f"{ENGINE} next run-1 --all"),
    Delegation(
        "monitor",
        ("run-1", "--filter", "detailed"),
        f"{ENGINE} monitor run-1 --filter detailed",
    ),
    Delegation("monitor", ("run-1", "--all"), f"{ENGINE} monitor run-1 --all"),
    # An envelope named as a file is handed to the engine's own `reply` as the caller
    # named it; the table's runner writes the envelope a row names. Every other shape goes
    # the same way, which the `test_the_reply_recipe_*` journeys below state.
    Delegation(
        "channel-reply",
        ("run-1", "reply.json"),
        f"{ENGINE} reply run-1 reply.json",
    ),
    # The text is handed over on the verb's stdin rather than as `--message`, so no
    # prose this recipe was given is ever a command-line word — the hazard the two
    # supervisory members are told about at length.
    Delegation(
        "channel-surface",
        ("run-1", "a status update"),
        f"{ENGINE} surface --kind check-in run-1",
        then=("stdin a status update",),
    ),
    Delegation("stop", ("run-1", "--force"), f"{ENGINE} stop run-1 --force"),
    # The soft shutdown, in each of its three scopes. Forwarded untouched through the
    # same wrapper as `stop`, because `--mine` is an ownership comparison and a caller
    # the wrapper did not identify would match no run at all.
    Delegation("shutdown", ("run-1",), f"{ENGINE} shutdown run-1"),
    Delegation("shutdown", ("--mine",), f"{ENGINE} shutdown --mine"),
    Delegation(
        "shutdown",
        ("--host", "--grace", "120"),
        f"{ENGINE} shutdown --host --grace 120",
    ),
    Delegation("shutdown", ("--host", "--force"), f"{ENGINE} shutdown --host --force"),
    Delegation("runs", ("--mine",), f"{ENGINE} runs --mine"),
    Delegation("status", ("run-1",), f"{ENGINE} status run-1"),
    Delegation(
        "unwatched",
        ("--session", "manager-1"),
        f"{ENGINE} unwatched --session manager-1",
    ),
    Delegation("host", (), f"{ENGINE} host"),
    Delegation("monitor", ("run-1",), f"{ENGINE} monitor run-1"),
    # The watch recipe is the engine's own verb with every argument forwarded and
    # nothing asked first: the verb writes both forms unconditionally — the operator's
    # lines on standard error, the machine-readable one on standard output — so there is
    # nothing to ask for.
    Delegation(
        "watch",
        ("run-1", "--timeout", "600", "--tick-interval", "60", "--until", "node=a"),
        f"{ENGINE} watch run-1 --timeout 600 --tick-interval 60 --until node=a",
    ),
    Delegation("results", ("run-1",), f"{ENGINE} results run-1"),
    Delegation("transcript", ("run-1",), f"{ENGINE} transcript run-1"),
    # The optional node operand, which is what turns a whole run's transcript into one
    # dispatch's. `tests/e2e/registry_and_recipes/test_transcript_recipe_e2e.py` proves the
    # narrowing against a recorded run; this row is what proves the recipe passes the
    # operand at all.
    Delegation(
        "transcript",
        ("run-1", "node-a"),
        f"{ENGINE} transcript run-1 node-a",
    ),
    Delegation("goals", (), f"{ENGINE} goals"),
    Delegation("telemetry", ("run-1", "--breakdown"), f"{ENGINE} telemetry run-1 --breakdown"),
    Delegation("history", (), "uv run oneagentgraph history"),
    Delegation("history-show", ("oh:abc123",), "uv run oneagentgraph history show oh:abc123"),
    # The one recipe here that reaches two verbs, `onevcs sweep` first. Both are named
    # because a sweep that silently dropped one would report a clean host while a family
    # filled the disk, and both carry the options, because an age floor that meant one
    # thing to one family and another to the next would be worse than no floor. The floor
    # is on every row the caller names none on: both verbs default to 24 hours, which on
    # this host reclaimed nothing at all, so the recipe passes its own 4 and each verb has
    # to be told. Moving that default is a deliberate edit to these rows.
    Delegation(
        "sweep",
        ("--dry-run",),
        "uv run onevcs sweep --dry-run --min-age-hours 4",
        then=("uv run oneagentgraph sweep --dry-run --min-age-hours 4",),
    ),
    Delegation(
        "sweep",
        ("--min-age-hours", "0"),
        "uv run onevcs sweep --min-age-hours 0",
        then=("uv run oneagentgraph sweep --min-age-hours 0",),
    ),
    Delegation(
        "sweep",
        (),
        "uv run onevcs sweep --min-age-hours 4",
        then=("uv run oneagentgraph sweep --min-age-hours 4",),
    ),
    Delegation("validate-personas", (), "uv run oneagentgraph persona validate personas"),
    Delegation("register-repo", ("/checkout",), "uv run onevcs register /checkout"),
    Delegation("repos", (), "uv run onevcs repos"),
    Delegation(
        "repo-policy",
        ("/checkout",),
        "uv run onevcs rules check /checkout",
    ),
    # The published flag is spelled differently; the recipe keeps the spelling the
    # planner doctrine names and the wrapper absorbs the difference.
    Delegation("repos", ("--audit-gate-coverage",), "uv run onevcs repos --audit-gates"),
    # Both landing recipes reach the engine's own landing verbs, which draft the body
    # through the graph the recipe names first — ahead of the caller's arguments, so a
    # caller ending its options with `--` does not push it behind the marker — and hand
    # every other argument to the linked onevcs verb unchanged, so every caller argument,
    # the two drafting escapes included, reaches the engine whole and in order.
    Delegation(
        "repo-recover",
        ("claude/work", "--repo", "/checkout"),
        f"{ENGINE} repo-recover --pr-author-graph graphs/pr-author.yaml "
        "claude/work --repo /checkout",
    ),
    # The third landing verb, and the one that closes the gap the other two left: a
    # complete branch no session holds had neither an incomplete marker for `recover`
    # nor a local merge train for `integrate`, so landing one meant raw `git`/`gh`.
    Delegation(
        "publish-branch",
        ("claude/work", "--repo", "/checkout"),
        f"{ENGINE} publish-branch --pr-author-graph graphs/pr-author.yaml "
        "claude/work --repo /checkout",
    ),
    # Both optional flags reach the verb. That they arrive as the *words* they were
    # typed as is a separate claim this trace cannot make — it joins argv with spaces —
    # so `test_the_publish_branch_recipe_forwards_a_title_as_one_word` makes it.
    Delegation(
        "publish-branch",
        (
            "claude/work",
            "--repo",
            "/checkout",
            "--title",
            "Add the thing",
            "--policy",
            "change-open",
        ),
        f"{ENGINE} publish-branch --pr-author-graph graphs/pr-author.yaml "
        "claude/work --repo /checkout --title Add the thing --policy change-open",
    ),
    # The two escapes from drafting reach the engine verb that honours them.
    Delegation(
        "publish-branch",
        ("claude/work", "--repo", "/checkout", "--no-draft"),
        f"{ENGINE} publish-branch --pr-author-graph graphs/pr-author.yaml "
        "claude/work --repo /checkout --no-draft",
    ),
    Delegation(
        "repo-recover",
        ("claude/work", "--repo", "/checkout", "--body-file", "/tmp/body.md"),
        f"{ENGINE} repo-recover --pr-author-graph graphs/pr-author.yaml "
        "claude/work --repo /checkout --body-file /tmp/body.md",
    ),
    # The two review recipes reach the engine's own verbs over the run they name, with
    # nothing added: the reply drafter is the one the run's launch recorded.
    Delegation("review-comments", ("run-1",), f"{ENGINE} review run-1"),
    Delegation("review-comments", ("run-1", "--json"), f"{ENGINE} review run-1 --json"),
    Delegation("readjust-stack", ("run-1",), f"{ENGINE} readjust run-1"),
    Delegation("recoverable", (), "uv run onevcs recoverable"),
    # Scoped to one identity from wherever it runs. The wrapper reads its arguments only
    # for `--json`, so `--repo` has to arrive at the verb whole, beside its value.
    Delegation(
        "recoverable",
        ("--repo", "/checkout"),
        "uv run onevcs recoverable --repo /checkout",
    ),
    # The two reads that close the gap the landing verbs left. `status` is the only
    # way to ask what became of a piece of work — a run's own row dates its answer to
    # the settlement — and `import` is the only way to make work a landing verb cannot
    # see reachable. The recipe names differ from the published verbs because `just
    # status` is already `onepipeline status` and a bare `just import` says nothing
    # about what is imported; both forward their arguments untouched.
    Delegation(
        "work-status",
        ("https://github.com/o/r/pull/1",),
        "uv run onevcs status https://github.com/o/r/pull/1",
    ),
    Delegation("work-status", ("claude/work", "--json"), "uv run onevcs status claude/work --json"),
    Delegation(
        "import-branch",
        ("claude/work", "--repo", "/checkout"),
        "uv run onevcs import claude/work --repo /checkout",
    ),
    Delegation(
        "import-branch",
        ("claude/work", "--repo", "/checkout", "--from", "/run/clone", "--as", "claude/work-2"),
        "uv run onevcs import claude/work --repo /checkout --from /run/clone --as claude/work-2",
    ),
    # llmlint: ignore[expensive_tests_stay_behind_their_own_edge] Which Nx project owns this table is the tree's and unchanged; this row only follows the recipe to the engine verb it now reaches.  # noqa: E501 - a directive is one line
    Delegation(
        "integrate",
        ("claude/a", "claude/b", "--push"),
        f"{ENGINE} integrate claude/a claude/b --push",
    ),
    Delegation("sync", ("main",), "uv run onevcs sync main"),
    # The line `just unpublished` prints for a superseded branch; every argument, the
    # refusal and its exit status are the published verb's.
    Delegation(
        "reclaim-branch",
        ("claude/first-try", "--repo", "/checkout", "--dry-run"),
        "uv run onevcs reclaim claude/first-try --repo /checkout --dry-run",
    ),
)


STARTS = f"{ENGINE} start "
ADOPTS = f"{ENGINE} adopt "


def _gated(published: str) -> tuple[str, ...]:
    """What a launch owes before its own line, and nothing for one that launches nothing.

    The wrapper's question to the engine about which release it is, which a launch and an
    adoption both ask. The launch check `just orchestrate`'s launch config registers is the
    engine's to run, after this line, so it leaves no line of its own here.
    """
    if published.startswith((ADOPTS, STARTS)):
        return (ENGINE_VERSION,)
    return ()


#: The envelope a row naming a reply file hands the recipe: a verdict, which the engine's
#: `reply` reads from the file the row names.
REPLY_ENVELOPE = '{"version":3,"completion":true,"message":"main"}'


@pytest.mark.parametrize("delegation", DELEGATIONS, ids=lambda row: " ".join(row.invocation))
def test_a_delegated_recipe_reaches_its_published_verb(
    tmp_path: Path, delegation: Delegation
) -> None:
    checkout, trace = _checkout(tmp_path)
    # A row naming an envelope file names one a manager wrote, so the file exists for the
    # verb the row reaches to read.
    for argument in delegation.arguments:
        if argument.endswith(".json"):
            (checkout / argument).write_text(REPLY_ENVELOPE, encoding="utf-8")

    result = _run(checkout, trace, *delegation.invocation)

    assert result.returncode == 0, result.stderr
    expected = [
        *delegation.before,
        *_gated(delegation.published),
        delegation.published,
        *delegation.then,
    ]
    assert [_answers_named(line) for line in trace.read_text().splitlines()] == [
        line.replace(CHECKOUT, str(checkout.resolve())) for line in expected
    ]


def _traced_at(checkout: Path, trace: Path) -> list[str]:
    """The trace's lines with this checkout's path spelled as the rows spell it."""
    return trace.read_text().replace(str(checkout.resolve()), CHECKOUT).splitlines()


#: Every row whose published verb is `onepipeline`, reached through `scripts/onepipeline.sh`
#: — the launcher `bun.lock` installs into the checkout. `channel-surface` is
#: the one such recipe with a wrapper of its own, `scripts/planner-surface.sh`, which
#: raises a surface and resolves no template.
ENGINE_DELEGATIONS = tuple(
    row
    for row in DELEGATIONS
    if row.published.startswith(f"{ENGINE} ") and row.recipe != "channel-surface"
)


@pytest.mark.parametrize("delegation", ENGINE_DELEGATIONS, ids=lambda row: " ".join(row.invocation))
def test_every_engine_call_the_wrapper_makes_names_this_checkouts_template_root(
    tmp_path: Path, delegation: Delegation
) -> None:
    """A launch, an adoption and a read-only view all resolve templates against one root.

    Read off what each doubled engine was handed, and against a root some other shell had
    exported, because the wrapper names this checkout's own `templates/` over it: a
    dispatch reading another checkout's registration would render every task against a
    layout this host never wrote.
    """
    checkout, trace = _checkout(tmp_path)
    for argument in delegation.arguments:
        if argument.endswith(".json"):
            (checkout / argument).write_text(REPLY_ENVELOPE, encoding="utf-8")
    roots = tmp_path / "template-roots"

    result = _run(
        checkout,
        trace,
        *delegation.invocation,
        env={
            TEMPLATE_ROOT_TRACE_ENV: str(roots),
            "ONEPIPELINE_TEMPLATE_ROOT": str(tmp_path / "somebody-elses-templates"),
        },
    )

    assert result.returncode == 0, result.stderr
    engine = _at(checkout, ENGINE)
    calls = [
        line
        for line in roots.read_text(encoding="utf-8").splitlines()
        if f" {engine} " in f"{line} "
    ]
    assert calls, f"{delegation.recipe} reached no onepipeline call:\n{trace.read_text()}"
    expected = f"{checkout.resolve() / 'templates'} "
    wrong = [line for line in calls if not line.startswith(expected)]
    assert not wrong, f"these engine calls were not handed {expected.strip()}: {wrong}"


def test_a_checkout_without_its_template_registration_is_refused_before_the_engine(
    tmp_path: Path,
) -> None:
    """No verb reaches the engine resolving templates against a root that registers none."""
    checkout, trace = _checkout(tmp_path)
    (checkout / "templates" / "templates.yaml").unlink()

    result = _run(checkout, trace, "status", "run-1")

    assert result.returncode == 2, result.stdout + result.stderr
    assert "carries no readable templates.yaml" in result.stderr, result.stderr
    assert not trace.exists() or trace.read_text() == "", trace.read_text()


#: The one line a launch prints on stderr naming the engine it requests and the one it is
#: about to run: `requested` is the pin, `running` what the binary reports.
ENGINE_PAIR = re.compile(
    r"^onepipeline: engine requested (?P<requested>\S+) \(config/onepipeline\.version\), "
    r"about to run (?P<running>\S+) \((?P<binary>[^)]+)\)$",
    re.MULTILINE,
)


@pytest.mark.parametrize(
    ("invocation", "reaches"),
    [
        (("orchestrate", "authoring:probe"), STARTS),
        (("orchestrate", "--adopt", "run-1"), ADOPTS),
    ],
    ids=["start", "adopt"],
)
def test_a_launch_names_the_engine_it_requests_and_the_one_it_runs_and_refuses_neither(
    tmp_path: Path, invocation: tuple[str, ...], reaches: str
) -> None:
    """A proof against a hand-installed engine can read which engine it really ran on.

    Two nominal proofs against an older engine passed on the pinned one, because the
    install had not survived to the launch (ai-orchestrator#1217). So a launch says which
    release it requests and which one it is about to run, on stderr — stdout is what
    `monitor` and an attached launch stream — and goes on: which pair is the expected one
    is the manager's call, so a mismatch is printed and never refused.
    """
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, *invocation, env={ENGINE_REPORTS_ENV: HAND_INSTALLED_ENGINE})

    assert result.returncode == 0, result.stdout + result.stderr
    pairs = list(ENGINE_PAIR.finditer(result.stderr))
    assert len(pairs) == 1, f"a launch owes exactly one engine line on stderr:\n{result.stderr}"
    (pair,) = pairs
    assert pair["requested"] == PINNED_ENGINE, pair.group(0)
    assert pair["running"] == HAND_INSTALLED_ENGINE, pair.group(0)
    assert pair["binary"] == _at(checkout, ENGINE), pair.group(0)
    assert "engine requested" not in result.stdout, result.stdout
    traced = trace.read_text().splitlines()
    assert traced[-1].startswith(_at(checkout, reaches)), (
        f"a launch whose engine is not the pin must still reach it:\n{traced}"
    )


def test_an_engine_that_cannot_be_run_is_explained_rather_than_left_to_the_shell(
    tmp_path: Path,
) -> None:
    """An executable engine the kernel refuses is reported with what to do about it.

    An `adopt`, because it runs no gate and asks the engine nothing that would refuse
    first: the version it cannot report is printed as unknown, and the launch then says
    the engine could not be run.
    """
    checkout, trace = _checkout(tmp_path)
    engine = Path(_at(checkout, ENGINE))
    engine.write_text("#!/nonexistent/interpreter\n", encoding="utf-8")
    engine.chmod(0o755)

    result = _run(checkout, trace, "orchestrate", "--adopt", "run-1")

    assert result.returncode != 0, result.stdout + result.stderr
    assert "about to run unknown (it did not answer --version)" in result.stderr, result.stderr
    assert "is executable but could not be run" in result.stderr, result.stderr
    assert "just bootstrap" in result.stderr, result.stderr


def test_a_read_only_view_asks_the_engine_for_no_version(tmp_path: Path) -> None:
    """Only a launch prints the pair: a view's stderr and its delegation are unchanged."""
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, "channel-next", "run-1")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "engine requested" not in result.stderr + result.stdout
    assert _traced_at(checkout, trace) == [f"{ENGINE} next run-1"]


#: A commands-only envelope, the shape a manager sends all run long: no verdict to bind.
LIVE_EDIT = (
    '{"version":3,"author":"planner","commands":[{"op":"cancel","id":"api","reason":"park"}]}'
)

#: A verdict, the shape that answers a question or closes a settled run.
VERDICT = '{"version":3,"completion":true,"message":"main"}'


@pytest.mark.parametrize("envelope", [LIVE_EDIT, VERDICT], ids=("commands", "verdict"))
@pytest.mark.parametrize(
    "bound", [(), ("--correlation", "c-1"), ("--correlation=c-1",)], ids=("free", "bound", "joined")
)
def test_the_reply_recipe_hands_every_envelope_to_the_engine_unchanged(
    tmp_path: Path, envelope: str, bound: tuple[str, ...]
) -> None:
    """Every envelope, piped or named as a file, bound or not, is the engine's `reply`.

    The recipe chooses nothing: the engine routes an envelope by its halves, binds a
    verdict to the question `--correlation` names, and refuses a correlation on an
    envelope with no verdict half. So whatever the envelope carries, the recipe's whole
    product is the engine's verb with the caller's arguments in the caller's order and
    the envelope's bytes on its stdin — or the file named, which the engine reads.
    """
    checkout, trace = _checkout(tmp_path)

    piped = _run(checkout, trace, "channel-reply", "run-1", *bound, stdin=f"{envelope}\n")

    assert piped.returncode == 0, piped.stderr
    assert _traced_at(checkout, trace) == [
        " ".join((f"{ENGINE} reply run-1", *bound)),
        f"stdin {envelope}",
    ]

    trace.unlink()
    (checkout / "reply.json").write_text(envelope, encoding="utf-8")
    named = _run(checkout, trace, "channel-reply", "run-1", "reply.json", *bound)

    assert named.returncode == 0, named.stderr
    assert _traced_at(checkout, trace) == [
        " ".join((f"{ENGINE} reply run-1 reply.json", *bound)),
    ]


#: Records argv one word per line rather than as one joined string. The shared trace
#: above joins with spaces, which cannot tell `--title "Add the thing"` from three
#: separate words — and that is exactly the difference a quoting bug in a wrapper makes.
ARGV_RECORDING_ENGINE = """#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$@" >>"$TRACE_FILE"
"""


def test_the_publish_branch_recipe_forwards_a_title_as_one_word(tmp_path: Path) -> None:
    """A change request's title is prose, so it reaches the verb as one argument.

    `--title` is the one argument here that will routinely carry spaces, and a recipe
    that let the shell re-split it would not fail — `onevcs` would take the first word
    as the title and then refuse `the` as an unexpected argument, or, worse, accept a
    truncated title. The shared delegation trace joins argv back into one string and so
    cannot see the difference; this one records a word per line.
    """
    checkout, trace = _checkout(tmp_path)
    Path(_at(checkout, ENGINE)).write_text(ARGV_RECORDING_ENGINE)
    title = "Add the thing"

    result = _run(
        checkout,
        trace,
        "publish-branch",
        "claude/work",
        "--repo",
        "/checkout",
        "--title",
        title,
    )

    assert result.returncode == 0, result.stderr
    assert trace.read_text().splitlines() == [
        "publish-branch",
        "--pr-author-graph",
        "graphs/pr-author.yaml",
        "claude/work",
        "--repo",
        "/checkout",
        "--title",
        title,
    ]


#: The engine, recording each call's argument vector, the environment it was handed and whether
#: it had a terminal, as one JSON line apiece: an environment is on no command line, so the
#: shared trace cannot say what a drafting turn below the verb would be handed.
ENVIRONMENT_RECORDING_ENGINE = """#!/usr/bin/env python3
import json, os, sys

try:
    open("/dev/tty").close()
    terminal = True
except OSError:
    terminal = False
with open(os.environ["TRACE_FILE"], "a", encoding="utf-8") as trace:
    trace.write(json.dumps({
        "argv": sys.argv[1:],
        "cwd": os.getcwd(),
        "env": dict(os.environ),
        "stdin_is_a_terminal": os.isatty(0),
        "stdin": sys.stdin.read(),
        "terminal": terminal,
    }) + "\\n")
"""

#: A credential this checkout supplies from its own `.env`, and the value planted for it.
#: Not a real one: what is asserted is that the name reached the verb.
REVIEW_CREDENTIAL = "REVIEW_PROBE_CREDENTIAL"
REVIEW_CREDENTIAL_VALUE = "not-a-real-credential-planted-by-this-journey"

#: Each identity indirection a drafting turn's `env_from` reads, and the directory under
#: `HOME` the one helper that establishes it defaults to.
IDENTITY_DIRECTORIES = {
    "ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR": ".claude-alt",
    "ORCHESTRATOR_CLAUDE_ALT2_CONFIG_DIR": ".claude-alt2",
    "ORCHESTRATOR_CLAUDE_ALT3_CONFIG_DIR": ".claude-alt3",
    "ORCHESTRATOR_CLAUDE_ALT4_CONFIG_DIR": ".claude-alt4",
    "ORCHESTRATOR_CLAUDE_PRIMARY_BACKUP_CONFIG_DIR": ".claude-primary-backup",
    "ORCHESTRATOR_CLAUDE_PRIMARY_CONFIG_DIR": ".claude",
    "ORCHESTRATOR_CODEX_ALT_HOME": ".codex-alt",
}


class RecordedCall(NamedTuple):
    """One call the recording `uv` traced."""

    argv: list[str]
    cwd: str
    env: dict[str, str]
    stdin_is_a_terminal: bool
    stdin: str
    terminal: bool


@pytest.mark.parametrize(
    ("recipe", "verb"),
    [("review-comments", "review"), ("readjust-stack", "readjust")],
    ids=["review-comments", "readjust-stack"],
)
def test_a_review_recipe_runs_its_verb_unattended_with_a_drafting_turns_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recipe: str, verb: str
) -> None:
    """`onepipeline review` and `readjust` get the run, no terminal, and a drafter's environment.

    Both verbs can spend a drafting turn or dispatch a draft's worker in this process when
    nothing drives the run — a reply drafting under `oneharness.review-reply.toml`, a
    restack's conflict — so they need what a drafting turn's `env_from` and the store read:
    this checkout's `.env` credentials, every Claude identity's config directory and the
    alternate Codex home, as `just publish-branch` is handed them. And a manager runs them
    from a watch or a script, so nothing they start may wait on a terminal: the recipe is
    run detached from one with standard input closed, and the verb must see neither.
    """
    # The indirections this suite inherits from the dispatch running it would otherwise be
    # what the verb saw; the helpers derive each from `HOME` when it is unset.
    for name in IDENTITY_DIRECTORIES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv(REVIEW_CREDENTIAL, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    checkout, trace = _checkout(tmp_path)
    Path(_at(checkout, ENGINE)).write_text(ENVIRONMENT_RECORDING_ENGINE)
    (checkout / ".env").write_text(
        f"{REVIEW_CREDENTIAL}={REVIEW_CREDENTIAL_VALUE}\n", encoding="utf-8"
    )

    result = _run(
        checkout,
        trace,
        recipe,
        "review-run",
        env={"HOME": str(home), "XDG_CONFIG_HOME": str(tmp_path / "config")},
        detached=True,
    )

    assert result.returncode == 0, result.stderr
    calls = [RecordedCall(**json.loads(line)) for line in trace.read_text().splitlines()]
    assert [call.argv for call in calls] == [[verb, "review-run"]], (
        f"`just {recipe} review-run` reached {[call.argv for call in calls]}"
    )
    (call,) = calls
    assert (call.terminal, call.stdin_is_a_terminal, call.stdin) == (False, False, ""), (
        f"`onepipeline {verb}` was started with a terminal or something on standard input, "
        "so a step below it could stop and wait on a person"
    )
    assert call.env.get(REVIEW_CREDENTIAL) == REVIEW_CREDENTIAL_VALUE, (
        f"`onepipeline {verb}` was not handed {REVIEW_CREDENTIAL} from this checkout's .env"
    )
    assert {name: call.env.get(name) for name in IDENTITY_DIRECTORIES} == {
        name: str(home / directory) for name, directory in IDENTITY_DIRECTORIES.items()
    }, f"`onepipeline {verb}` was not handed every identity a drafting turn's chain reads"


def test_lint_llm_validate_reaches_the_validator(tmp_path: Path) -> None:
    """The validation-only recipe reaches this checkout's own llmlint, in its `.venv`, without
    entering a judging path."""
    checkout, trace = _checkout(tmp_path)
    llmlint = checkout / ".venv" / "bin" / "llmlint"
    llmlint.write_text(
        '#!/usr/bin/env bash\nset -euo pipefail\nprintf \'llmlint %s\\n\' "$*" >>"$TRACE_FILE"\n'
    )
    llmlint.chmod(0o755)

    result = _run(checkout, trace, "lint-llm-validate", "docs/guide.md")

    assert result.returncode == 0, result.stderr
    assert trace.read_text().splitlines() == ["llmlint validate docs/guide.md"]


@pytest.mark.parametrize(
    ("invocation", "envelope"),
    [
        (("channel-approve", "run-1"), '{"version":3,"completion":true,"reason":"approved"}'),
        (
            ("channel-reject", "run-1", "the gate never ran"),
            '{"version":3,"completion":false,"reason":"the gate never ran",'
            '"message":"the gate never ran"}',
        ),
        (
            ("channel-continue", "run-1", "split the api node"),
            '{"version":3,"completion":false,"reason":"split the api node",'
            '"message":"split the api node"}',
        ),
    ],
    ids=("approve", "reject", "continue"),
)
def test_a_verdict_recipe_sends_its_envelope_through_the_reply_recipe(
    tmp_path: Path, invocation: tuple[str, ...], envelope: str
) -> None:
    """The three verdicts are spellings of one envelope, and `channel-reply` sends it.

    So a verdict reaches the channel by the one route every reply takes — the engine's
    `onepipeline reply` over the run's own channel, under the bus configuration its launch
    recorded — rather than by a second path beside it.
    """
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, *invocation)

    assert result.returncode == 0, result.stderr
    assert _traced_at(checkout, trace) == [
        f"{ENGINE} reply run-1",
        f"stdin {envelope}",
    ]


def test_a_verdict_message_reaches_the_envelope_as_json_rather_than_as_text(
    tmp_path: Path,
) -> None:
    """A rejection is prose the planner typed, and prose contains quotes and newlines.

    Interpolated into a template, either one produces an envelope the CLI refuses —
    or, worse, one it accepts with the reason truncated at the first quote.
    """
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, "channel-reject", "run-1", 'it said "no"; try\nagain')

    assert result.returncode == 0, result.stderr
    assert _traced_at(checkout, trace) == [
        f"{ENGINE} reply run-1",
        'stdin {"version":3,"completion":false,"reason":"it said \\"no\\"; try\\nagain",'
        '"message":"it said \\"no\\"; try\\nagain"}',
    ]


@pytest.mark.parametrize(
    ("invocation", "reason"),
    [
        (("channel-approve", "run-1", "an extra message"), "approve does not accept a message"),
        (("channel-reject", "run-1"), "reject requires a message"),
        (("channel-continue", "run-1"), "continue requires a message"),
    ],
    ids=("approve-with-message", "reject-without", "continue-without"),
)
def test_a_verdict_recipe_refuses_a_shape_the_verdict_does_not_have(
    tmp_path: Path, invocation: tuple[str, ...], reason: str
) -> None:
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, *invocation)

    assert result.returncode == 2, result.stdout
    assert reason in result.stderr
    assert not trace.exists(), "a refused verdict must not reach the channel at all"


def test_the_telemetry_server_recipe_supplies_the_runs_root_the_other_views_read(
    tmp_path: Path,
) -> None:
    """The published verb requires a runs root, and an operator should not have to type one.

    So the wrapper defaults it to the same directory `just runs` and `just status`
    read, which is what keeps the API serving the runs the planner is looking at.
    The address is supplied on this path too, from `config/read-api.address`: leaving
    the published CLI's own default to stand there would restate the address in a
    second place, to be edited apart from the file every reader resolves it through.
    """
    checkout, trace = _checkout(tmp_path)
    address = (ROOT / "config/read-api.address").read_text(encoding="utf-8").strip()

    assert _run(checkout, trace, "telemetry-server").returncode == 0
    assert _traced_at(checkout, trace) == [
        f"{READ_API} serve --runs-root runs --bind {address}",
    ]


def test_the_dag_ui_recipe_is_that_same_server_with_the_published_ui_flag(
    tmp_path: Path,
) -> None:
    """`just dag-ui` is the read API plus the view built into the same binary.

    Nothing is served, proxied or built here any more, so what the recipe owes is one
    published command carrying `--ui`, on the runs root and the address every other
    view resolves — the same three defaults, from the same one sources. A `dag-ui`
    that grew a launcher of its own would be a second place this host decides where
    the Observatory answers.
    """
    checkout, trace = _checkout(tmp_path)
    address = (ROOT / "config/read-api.address").read_text(encoding="utf-8").strip()

    assert _run(checkout, trace, "dag-ui").returncode == 0
    assert _traced_at(checkout, trace) == [
        f"{READ_API} serve --runs-root runs --bind {address} --ui",
    ]


def test_the_dag_ui_recipe_forwards_what_a_caller_names(tmp_path: Path) -> None:
    """A caller who names a root or an address owns it, and keeps `--ui` beside it.

    This is how `tests/dag_ui/test_dag_ui_serving_e2e.py` drives it — a throwaway runs
    root on a port of its own — so a recipe that dropped either the caller's words or
    its own flag would leave those journeys measuring some other server.
    """
    checkout, trace = _checkout(tmp_path)

    result = _run(
        checkout, trace, "dag-ui", "--runs-root", "/elsewhere", "--bind", "127.0.0.1:19000"
    )

    assert result.returncode == 0, result.stderr
    assert _traced_at(checkout, trace) == [
        f"{READ_API} serve --ui --runs-root /elsewhere --bind 127.0.0.1:19000",
    ]


def test_the_telemetry_server_recipe_binds_the_address_its_one_source_moved_to(
    tmp_path: Path,
) -> None:
    """Move `config/read-api.address` and the no-flag invocation follows it.

    The assertion above would hold against a hardcoded default that happened to
    match; this is the one that fails if the recipe stops reading the file.
    """
    checkout, trace = _checkout(tmp_path)
    (checkout / "config/read-api.address").write_text("0.0.0.0:19000\n", encoding="utf-8")

    assert _run(checkout, trace, "telemetry-server").returncode == 0
    assert _traced_at(checkout, trace) == [
        f"{READ_API} serve --runs-root runs --bind 0.0.0.0:19000",
    ]


def test_the_telemetry_server_recipe_leaves_an_explicit_bind_alone(tmp_path: Path) -> None:
    """A caller spelling the published flag owns the whole address, and gets it."""
    checkout, trace = _checkout(tmp_path)

    assert _run(checkout, trace, "telemetry-server", "--bind", "0.0.0.0:19000").returncode == 0
    assert _traced_at(checkout, trace) == [
        f"{READ_API} serve --runs-root runs --bind 0.0.0.0:19000",
    ]


def test_the_telemetry_server_recipe_hands_the_api_the_session_it_derives(
    tmp_path: Path,
) -> None:
    """The acting session reaches `--session`, derived the way every recipe derives it.

    This is what makes a mutation from the browser attributable: the API performs
    `stop`, `adopt` and `unwatched` as one acting session, so a server started with
    none owns nothing and is refused every stop it does not force. The identity is
    given the way an operator's shell gives it — the harness variable
    `scripts/launcher-session.sh` reads — rather than as
    `ONEPIPELINE_LAUNCHER_SESSION` directly, so what is asserted is the ladder running
    and not a value passed through.
    """
    checkout, trace = _checkout(tmp_path)
    address = (ROOT / "config/read-api.address").read_text(encoding="utf-8").strip()

    result = _run(
        checkout,
        trace,
        "telemetry-server",
        env={"CLAUDE_CODE_SESSION_ID": "a-manager-session"},
    )

    assert result.returncode == 0, result.stderr
    assert _traced_at(checkout, trace) == [
        f"{READ_API} serve --runs-root runs --session a-manager-session --bind {address}",
    ]


@pytest.mark.parametrize(
    "spelling",
    [("--session", "an-explicit-session"), ("--session=an-explicit-session",)],
    ids=("space", "equals"),
)
def test_the_telemetry_server_recipe_leaves_an_explicit_session_alone(
    tmp_path: Path, spelling: tuple[str, ...]
) -> None:
    """A caller spelling `--session` owns the identity, in either spelling.

    Both spellings, because the recipe decides whether to add its own by scanning the
    caller's arguments: a scan that recognised only the separated form would hand the
    CLI two `--session` values and leave which one acts up to the binary, which is the
    one outcome nobody could read off the command line afterwards. The derived session
    is set here too, so what this shows is the caller's winning rather than there
    having been nothing to win against.
    """
    checkout, trace = _checkout(tmp_path)
    address = (ROOT / "config/read-api.address").read_text(encoding="utf-8").strip()

    result = _run(
        checkout,
        trace,
        "telemetry-server",
        *spelling,
        env={"CLAUDE_CODE_SESSION_ID": "the-derived-session"},
    )

    assert result.returncode == 0, result.stderr
    rendered = _traced_at(checkout, trace)
    assert rendered == [
        f"{READ_API} serve --runs-root runs --bind {address} {' '.join(spelling)}",
    ]
    assert rendered[0].count("--session") == 1, (
        f"the recipe rendered {rendered[0]!r}, which names `--session` more than once; "
        "which of the two acts is then the CLI's to decide and unreadable from here"
    )
    assert "the-derived-session" not in rendered[0]


@pytest.mark.parametrize(
    ("spelling", "reason"),
    [
        (("--session", "a session"), "--session must be 1-200 characters"),
        (("--session=a;b",), "--session must be 1-200 characters"),
        (("--session",), "--session needs a session id"),
        (("--session", "--bind", "0.0.0.0:9000"), "--session needs a session id"),
        (("--runs-root", "--session", "a;b"), "--session must be 1-200 characters"),
        (("--bind", "--session", "a;b"), "--session must be 1-200 characters"),
    ],
    ids=("space", "metacharacter", "missing-value", "next-is-a-flag", "after-root", "after-bind"),
)
def test_the_telemetry_server_recipe_refuses_a_caller_session_that_is_not_one(
    tmp_path: Path, spelling: tuple[str, ...], reason: str
) -> None:
    """A typed `--session` is held to the shape a derived one is, before the API sees it.

    It becomes the same ownership credential, so a value `scripts/launcher-session.sh`
    would refuse to derive must not reach `onepipeline-api serve` by being typed instead.

    The last three rows are the ways a scan can be walked past that check. A wrapper
    that skips whatever follows `--runs-root` or `--bind` swallows the `--session`
    itself, leaving its value to reach the CLI validated by nothing and spelled twice —
    once by the caller and once by the ladder, with which one acts the binary's to
    decide. And a `--session` whose next word is an option has been given no identity at
    all, which has to be said rather than read as one.
    """
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, "telemetry-server", *spelling)

    assert result.returncode == 2, result.stdout
    assert reason in result.stderr, result.stderr
    assert not trace.exists(), "a refused session must not reach the API at all"


def test_the_telemetry_server_recipe_names_no_session_when_it_can_resolve_none(
    tmp_path: Path,
) -> None:
    """An unattributable host gets no flag rather than an invented identity.

    A `--session` the engine cannot match against a run's recorded launcher owns
    exactly as little as no session at all, so inventing one would buy nothing and
    would make an unattributed server read as attributed — which is the reading an
    operator would act on. `_checkout` clears every variable the ladder reads, so this
    is the default case rather than one this row arranges.
    """
    checkout, trace = _checkout(tmp_path)
    address = (ROOT / "config/read-api.address").read_text(encoding="utf-8").strip()

    assert _run(checkout, trace, "telemetry-server").returncode == 0
    assert _traced_at(checkout, trace) == [
        f"{READ_API} serve --runs-root runs --bind {address}",
    ]


def test_the_telemetry_server_recipe_keeps_a_malformed_inherited_session_and_says_so(
    tmp_path: Path,
) -> None:
    """An inherited identity of the wrong shape is reported, and still the one acted as.

    `scripts/launcher-session.sh` keeps an exported `ONEPIPELINE_LAUNCHER_SESSION` even
    when it fails the shape check, because the run it names was launched under it by
    the process that exported it: dropping it would leave this server unattributed while
    its parent is attributed. So through a real caller the value reaches `--session`
    unchanged, the harness variable set beside it is *not* what wins, and the finding
    reaches stderr naming who needs repairing rather than passing silently.
    """
    checkout, trace = _checkout(tmp_path)
    address = (ROOT / "config/read-api.address").read_text(encoding="utf-8").strip()

    result = _run(
        checkout,
        trace,
        "telemetry-server",
        env={
            "ONEPIPELINE_LAUNCHER_SESSION": "inherited;session",
            "CLAUDE_CODE_SESSION_ID": "the-derived-session",
        },
    )

    assert result.returncode == 0, result.stderr
    assert "the inherited ONEPIPELINE_LAUNCHER_SESSION is not the shape" in result.stderr
    assert "it is kept" in result.stderr
    assert _traced_at(checkout, trace) == [
        f"{READ_API} serve --runs-root runs --session inherited;session --bind {address}",
    ]


@pytest.mark.parametrize("helper_name", ["launcher-session.sh", "template-env.sh"])
@pytest.mark.parametrize(
    ("helper_text", "refusal"),
    [
        (None, "required helper is not a readable regular file"),
        # Present and readable, and failing as it is sourced — the way a truncated or
        # hand-edited copy fails — which is the other of the two refusals.
        ("return 1\n", "is readable but could not be loaded"),
    ],
    ids=("missing", "unloadable"),
)
def test_a_caller_that_cannot_load_a_helper_refuses_naming_it(
    tmp_path: Path,
    helper_name: str,
    helper_text: str | None,
    refusal: str,
) -> None:
    """The read API's launcher refuses, by name, when the acting-session ladder or the
    template registration's helper cannot load.

    Bash's own diagnostic for a failed `.` names neither the recipe nor a way out, and
    an identity that could not be established must not reach the CLI as none at all —
    that would be an unattributed server or view presented as an ordinary one — nor a
    server that would answer every plan's outputs as none.
    """
    checkout, trace = _checkout(tmp_path)
    helper = checkout / "scripts" / helper_name
    if helper_text is None:
        helper.unlink()
    else:
        helper.write_text(helper_text, encoding="utf-8")

    result = _run(checkout, trace, "telemetry-server")

    assert result.returncode != 0, result.stdout
    assert any(
        line.startswith("telemetry-server: ") and refusal in line
        for line in result.stderr.splitlines()
    ), result.stderr
    assert helper_name in result.stderr
    assert "just bootstrap" in result.stderr
    assert not trace.exists(), "nothing may reach the CLI with its setup undecided"


def test_server_refuses_a_checkout_with_no_template_registration(tmp_path: Path) -> None:
    """A checkout whose `templates/templates.yaml` is gone refuses before the API starts,
    rather than serving every plan's outputs as none."""
    checkout, trace = _checkout(tmp_path)
    (checkout / "templates" / "templates.yaml").unlink()

    result = _run(checkout, trace, "telemetry-server")

    assert result.returncode != 0, result.stdout
    assert any(
        line.startswith("telemetry-server: ") and "no readable templates.yaml" in line
        for line in result.stderr.splitlines()
    ), result.stderr
    assert not trace.exists(), "nothing may reach the CLI without a template registration"


@pytest.mark.parametrize(
    ("invocation", "delegated"),
    [
        (
            ("telemetry-server", "--runs-root", "/elsewhere"),
            f"{READ_API} serve --bind 127.0.0.1:8765 --runs-root /elsewhere",
        ),
        (
            ("telemetry-server", "--runs-root=/elsewhere"),
            f"{READ_API} serve --bind 127.0.0.1:8765 --runs-root=/elsewhere",
        ),
        (
            ("telemetry-server", "--bind", "0.0.0.0:9000"),
            f"{READ_API} serve --runs-root runs --bind 0.0.0.0:9000",
        ),
        (
            ("telemetry-server", "--bind=0.0.0.0:9000"),
            f"{READ_API} serve --runs-root runs --bind=0.0.0.0:9000",
        ),
    ],
    ids=("runs-root", "runs-root-equals", "bind", "bind-equals"),
)
def test_a_default_the_caller_spelled_is_not_supplied_twice(
    tmp_path: Path, invocation: tuple[str, ...], delegated: str
) -> None:
    """A caller who names a default owns it whole, in either of the two spellings.

    Both spellings, because the wrapper decides whether to add its own by scanning the
    caller's words: a scan that recognised only the separated form would hand the CLI
    two `--runs-root` or two `--bind` values and leave which one acts up to the binary,
    which is the one outcome nobody could read off the command line afterwards. The
    other default is still supplied beside it, so what this shows is one flag being
    yielded rather than the wrapper falling silent.
    """
    checkout, trace = _checkout(tmp_path)

    assert _run(checkout, trace, *invocation).returncode == 0
    rendered = _traced_at(checkout, trace)
    assert rendered == [delegated]
    assert rendered[0].count("--runs-root") == 1, rendered
    assert rendered[0].count("--bind") == 1, rendered


@pytest.mark.parametrize(
    "invocation",
    [
        ("telemetry-server", "--host", "0.0.0.0"),
        ("telemetry-server", "--port", "9000"),
        ("telemetry-server", "--runs-dir", "/elsewhere"),
    ],
    ids=("host", "port", "runs-dir"),
)
def test_a_retired_flag_spelling_is_forwarded_to_the_published_verb_as_typed(
    tmp_path: Path, invocation: tuple[str, ...]
) -> None:
    """The three spellings this wrapper used to adapt are gone, and nothing renders them.

    They were this recipe's own — `--runs-dir`, `--host`, `--port` — and adapting them
    meant a parser here holding a copy of the published vocabulary, to be edited apart
    from it. What is left is forwarding: a caller typing an old spelling reaches
    `onepipeline-api serve` unchanged and is refused there, by the verb that owns the
    vocabulary and names the argument. So what this asserts is that the wrapper neither
    refuses the word itself nor rewrites it into something the CLI accepts — it arrives
    exactly as typed, which is what the trace shows.
    """
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, *invocation)

    assert result.returncode == 0, result.stderr
    rendered = _traced_at(checkout, trace)
    assert len(rendered) == 1, rendered
    assert rendered[0].endswith(" ".join(invocation[1:])), (
        f"the wrapper rendered {rendered[0]!r} rather than forwarding {invocation[1]!r} as "
        "typed; an adaptation has grown back, and whichever flag the CLI then acts on is a "
        "decision nobody can read off the command line"
    )


@pytest.mark.parametrize(
    "invocation",
    [("channel-surface", "run-1"), ("channel-surface", "run-1", "-")],
    ids=("no-text", "dash"),
)
def test_a_surface_with_no_text_is_read_from_stdin(
    tmp_path: Path, invocation: tuple[str, ...]
) -> None:
    """How an agent pipes a long update in: no text, or `-`, means read it."""
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, *invocation, stdin="a long update\nover two lines\n")

    assert result.returncode == 0, result.stderr
    # The whole update reaches the CLI rather than its first line, and it reaches it on
    # stdin: the trace records the command line, then one `stdin` line per line piped
    # through to the verb.
    assert _traced_at(checkout, trace) == [
        f"{ENGINE} surface --kind check-in run-1",
        "stdin a long update",
        "stdin over two lines",
    ]


def test_a_surface_with_nothing_to_say_is_refused(tmp_path: Path) -> None:
    """An empty update would restart the progress report's clock while saying nothing."""
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, "channel-surface", "run-1", stdin="   \n")

    assert result.returncode == 2, result.stdout
    assert "status update must be a non-empty string" in result.stderr
    assert not trace.exists()


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (None, "could not read"),
        ("8765\n", "must hold one HOST:PORT with a port in 0-65535, not '8765'"),
        ("\n", "must hold one HOST:PORT with a port in 0-65535, not ''"),
        # Five digits and not a port. The shape check alone accepted this, so the
        # published CLI was the first thing to say so — about an address neither this
        # script nor the file it came from was named in.
        ("127.0.0.1:70000\n", "with a port in 0-65535, not '127.0.0.1:70000'"),
    ],
    ids=("unreadable", "no-colon", "empty", "port-out-of-range"),
)
def test_the_telemetry_server_recipe_refuses_an_address_file_that_is_not_one(
    tmp_path: Path, content: str | None, reason: str
) -> None:
    """Split on a colon that is not there, `--bind 8765:8765` is what would be asked for.

    The file is this repository's, not an operator's, so a broken one is a repair to
    name rather than a value to pass on — and only an invocation that needs the
    default ever reads it.
    """
    checkout, trace = _checkout(tmp_path)
    address = checkout / "config/read-api.address"
    if content is None:
        address.unlink()
    else:
        address.write_text(content, encoding="utf-8")

    result = _run(checkout, trace, "telemetry-server")

    assert result.returncode == 2, result.stdout
    assert reason in result.stderr
    assert not trace.exists(), "a refused invocation must not reach the read API at all"


@pytest.mark.parametrize(
    "spelling", ["--persona-dir {dir}", "--persona-dir={dir}"], ids=("space", "equals")
)
def test_the_new_persona_recipe_scaffolds_where_it_is_told_to(
    tmp_path: Path, spelling: str
) -> None:
    """A persona tree elsewhere is what a scratch persona is drafted in."""
    checkout, trace = _checkout(tmp_path)
    elsewhere = tmp_path / "scratch" / "personas"

    result = _run(
        checkout, trace, "new-persona", "draft", *spelling.format(dir=elsewhere).split(" ")
    )

    assert result.returncode == 0, result.stderr
    assert trace.read_text().splitlines() == ["uv run oneagentgraph persona new draft"]
    assert elsewhere.is_dir(), "the named directory is where the CLI has to have run"


@pytest.mark.parametrize(
    ("invocation", "reason"),
    [
        (("new-persona", "--persona-dir"), "--persona-dir needs a directory"),
        (("new-persona",), "usage: new-persona.sh"),
    ],
    ids=("no-directory", "no-name"),
)
def test_the_new_persona_recipe_refuses_an_invocation_it_cannot_act_on(
    tmp_path: Path, invocation: tuple[str, ...], reason: str
) -> None:
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, *invocation)

    assert result.returncode == 2, result.stdout
    assert reason in result.stderr
    assert not trace.exists()


def test_the_new_persona_recipe_scaffolds_into_this_repositorys_persona_tree(
    tmp_path: Path,
) -> None:
    """The published verb writes into the working directory, so the wrapper picks it."""
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, "new-persona", "crozier/corpus")

    assert result.returncode == 0, result.stderr
    assert trace.read_text().splitlines() == ["uv run oneagentgraph persona new crozier/corpus"]
    # The recipe's contract is where the file lands, so the directory the CLI ran in
    # is the thing to assert: the persona tree, not wherever the operator invoked it.
    assert (checkout / "personas").is_dir()


def test_the_replan_recipe_says_where_its_derivation_went(tmp_path: Path) -> None:
    """`replan` has no successor verb, and the recipe says so rather than doing something else.

    The engine reconciles a live desired graph continuously, so there is no
    between-rounds step for a derivation to happen in: a change to the plan is a live
    edit on the running graph. The recipe names the verb that sends one and reaches no
    CLI at all, because there is none to reach.
    """
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, "replan", "authoring:probe", "result.json")

    assert result.returncode == 2
    assert "just channel-reply" in result.stderr
    assert not trace.exists()


#: `uv`, as `just smoke` meets it: every command line traced, `oneagentgraph smoke` answered
#: with the environment it was handed, `python` run for real, and `oneharness run` answered
#: the way the real CLI reports a trust-probe turn — through `fake_probe_oneharness` below,
#: which stands in for the paid claude-code turn and nothing above it.
SMOKE_UV = """#!/usr/bin/env python3
import json, os, subprocess, sys

args = sys.argv[1:]
with open(os.environ["TRACE_FILE"], "a", encoding="utf-8") as trace:
    trace.write("uv " + " ".join(args) + "\\n")
    if args[:2] == ["run", "oneagentgraph"]:
        if os.environ.get("FAKE_SMOKE_EXIT"):
            raise SystemExit(int(os.environ["FAKE_SMOKE_EXIT"]))
        for key in ("ONEHARNESS_CONFIG", "ONEHARNESS_HISTORY_DIR", "ONEHARNESS_HISTORY_LABELS",
                    "ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR", "ONEPIPELINE_NODE_SCRATCH_DIR"):
            trace.write(f"{key} {os.environ.get(key, '<unset>')}\\n")
        raise SystemExit(0)
if args[:2] == ["run", "python"]:
    os.execv(sys.executable, [sys.executable, *args[2:]])
if args[:2] == ["run", "oneharness"]:
    os.execv(sys.executable, [sys.executable, os.environ["FAKE_PROBE_ONEHARNESS"], *args[2:]])
raise SystemExit(2)
"""

#: The paid claude-code turn the trust probe spends, doubled at the provider: it reads the
#: probe directory's `.claude/settings.json` and runs its `SessionStart` hooks unless told
#: the start skipped them, then reports which candidate ran the way `oneharness run
#: --format json` does. `FAKE_PROBE_RAN` names that candidate (the first one asked for by
#: default) and `FAKE_PROBE_HOOKS=skip` is a claude-code that no longer runs the hook;
#: `FAKE_PROBE_EXIT` is the status the turn ends with, `FAKE_PROBE_REPORT` replaces the
#: report with text of the journey's own, and `FAKE_PROBE_LOCK` leaves the probe
#: directory unwritable, so the smoke's cleanup cannot remove it.
FAKE_PROBE_ONEHARNESS = """import json, os, subprocess, sys

args = sys.argv[1:]
assert args[0] == "run", args
option = {args[i]: args[i + 1] for i in range(1, len(args) - 1) if args[i].startswith("--")}
cwd = option["--cwd"]
ran = os.environ.get("FAKE_PROBE_RAN") or option["--harness"].split(",")[0]
if os.environ.get("FAKE_PROBE_HOOKS") != "skip":
    with open(os.path.join(cwd, ".claude", "settings.json"), encoding="utf-8") as handle:
        settings = json.load(handle)
    for matcher in settings["hooks"]["SessionStart"]:
        for hook in matcher["hooks"]:
            subprocess.run(hook["command"], shell=True, cwd=cwd, check=True)
if os.environ.get("FAKE_PROBE_LOCK"):
    os.chmod(cwd, 0o500)
print(os.environ.get("FAKE_PROBE_REPORT") or json.dumps({"fallback": {"ran": ran}}))
raise SystemExit(int(os.environ.get("FAKE_PROBE_EXIT", "0")))
"""


#: The agent chain a smoke checkout's `oneharness.toml` names.
SMOKE_CHAIN = ("claude-code:alternate2", "codex:primary", "claude-code:alternate")


def _smoke_checkout(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    """A checkout whose `uv` is `SMOKE_UV`, and the environment that names the probe double."""
    checkout, trace = _checkout(tmp_path)
    (checkout / "bin/uv").write_text(SMOKE_UV)
    # The agent chain the probe reads its claude-code identities from, stated here: the
    # order and the codex identity between them are what the probe has to read through.
    chain = ", ".join(f'"{entry}"' for entry in SMOKE_CHAIN)
    (checkout / "oneharness.toml").write_text(f"harnesses = [{chain}]\n", encoding="utf-8")
    probe = tmp_path / "fake_probe_oneharness.py"
    probe.write_text(FAKE_PROBE_ONEHARNESS)
    return checkout, trace, {"FAKE_PROBE_ONEHARNESS": str(probe)}


def _traced(trace: Path) -> list[str]:
    return trace.read_text().splitlines()


def _handed(trace: Path) -> dict[str, str]:
    """The environment `oneagentgraph smoke` was handed, as `SMOKE_UV` traced it."""
    return dict(line.split(" ", 1) for line in _traced(trace)[1:6])


def _probe_line(trace: Path) -> str:
    return next(line for line in _traced(trace) if line.startswith("uv run oneharness run"))


def test_smoke_spends_its_turn_on_this_repositorys_agent_config(tmp_path: Path) -> None:
    """Plain `oneharness`, under this repository's chain and with its identities resolved.

    `oneagentgraph smoke` runs `oneharness run` in a throwaway directory, where no project
    config is discovered — so the recipe names `oneharness.toml` as the user-level config
    and establishes the identity indirections every variant's `env_from` names, exactly as
    a launch does. Without either, the turn runs somebody else's chain or is refused.
    """
    checkout, trace, env = _smoke_checkout(tmp_path)

    result = _run(checkout, trace, "smoke", env=env)

    assert result.returncode == 0, result.stderr
    traced = _traced(trace)
    assert traced[0] == "uv run oneagentgraph smoke"
    handed = _handed(trace)
    assert handed["ONEHARNESS_CONFIG"] == str(checkout.resolve() / "oneharness.toml")
    assert handed["ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR"] != "<unset>"
    assert "trust probe passed: claude-code:alternate2 ran the SessionStart hook" in result.stderr


def test_smoke_drives_claude_code_as_a_dispatch_does_in_an_untrusted_directory(
    tmp_path: Path,
) -> None:
    """The probe's turn: the agent config, claude-code candidates only, bypass mode, fresh cwd."""
    checkout, trace, env = _smoke_checkout(tmp_path)

    result = _run(checkout, trace, "smoke", env=env)

    assert result.returncode == 0, result.stderr
    probe = _probe_line(trace).split()
    option = {probe[i]: probe[i + 1] for i in range(len(probe) - 1) if probe[i].startswith("--")}
    assert option["--config"] == str(checkout.resolve() / "oneharness.toml")
    assert option["--mode"] == "bypass"
    # The agent chain's own claude-code identities, in its own order, and nothing else.
    assert option["--harness"] == "claude-code:alternate2,claude-code:alternate"
    # Fresh, and under the smoke's own scratch, which the recipe removes on the way out.
    assert Path(option["--cwd"]).parent.parent == checkout / "scratch-root"
    assert not Path(option["--cwd"]).exists()


def test_smoke_fails_when_the_session_start_hook_never_ran(tmp_path: Path) -> None:
    """The property the retired trust marking is replaced by, failing when it stops holding."""
    checkout, trace, env = _smoke_checkout(tmp_path)

    result = _run(checkout, trace, "smoke", env={**env, "FAKE_PROBE_HOOKS": "skip"})

    assert result.returncode == 1, result.stderr
    assert "its SessionStart hook never wrote" in result.stderr
    assert "trust probe passed" not in result.stderr


def test_smoke_never_passes_on_a_probe_no_claude_code_candidate_ran(tmp_path: Path) -> None:
    """A codex turn that ran the hook proves nothing about claude-code, so it is a failure."""
    checkout, trace, env = _smoke_checkout(tmp_path)

    result = _run(checkout, trace, "smoke", env={**env, "FAKE_PROBE_RAN": "codex:primary"})

    assert result.returncode == 1, result.stderr
    assert "no claude-code candidate ran" in result.stderr
    assert "trust probe passed" not in result.stderr


def test_smoke_fails_when_the_claude_code_turn_itself_failed(tmp_path: Path) -> None:
    """A claude-code candidate that ran and failed proves nothing, whatever its hook did."""
    checkout, trace, env = _smoke_checkout(tmp_path)

    result = _run(checkout, trace, "smoke", env={**env, "FAKE_PROBE_EXIT": "1"})

    assert result.returncode == 1, result.stderr
    assert "the claude-code:alternate2 turn exited 1" in result.stderr
    assert "trust probe passed" not in result.stderr


def test_smoke_says_an_unreadable_probe_report_is_one_rather_than_a_fall_through(
    tmp_path: Path,
) -> None:
    """A report the probe cannot read is not a chain that ran no claude-code candidate."""
    checkout, trace, env = _smoke_checkout(tmp_path)

    for report in ("not json", "[]", '{"fallback": "claude-code"}'):
        result = _run(checkout, trace, "smoke", env={**env, "FAKE_PROBE_REPORT": report})

        assert result.returncode == 1, result.stderr
        assert "is not a oneharness report naming which candidate ran" in result.stderr
        assert "no claude-code candidate ran" not in result.stderr


@pytest.mark.parametrize(
    ("config", "said"),
    [
        ('harnesses = ["codex:primary"]\n', "names no claude-code identity"),
        ('harnesses = "claude-code:alternate"\n', "is not a list of harness ids"),
        ("harnesses = [\n", "cannot read"),
    ],
    ids=["no-claude-code", "not-a-list", "not-toml"],
)
def test_smoke_refuses_a_chain_it_cannot_drive_claude_code_from(
    tmp_path: Path, config: str, said: str
) -> None:
    """The probe's identities are the chain's own, so a chain naming none is refused."""
    checkout, trace, env = _smoke_checkout(tmp_path)
    (checkout / "oneharness.toml").write_text(config, encoding="utf-8")

    result = _run(checkout, trace, "smoke", env=env)

    assert result.returncode == 1, result.stderr
    assert said in result.stderr
    assert "could not prepare the trust probe" in result.stderr
    assert not [line for line in _traced(trace) if line.startswith("uv run oneharness")]


def test_smoke_reads_a_ran_that_is_not_a_harness_id_as_an_unreadable_report(
    tmp_path: Path,
) -> None:
    """A `fallback.ran` of the wrong type names no candidate, so it is not a fall-through."""
    checkout, trace, env = _smoke_checkout(tmp_path)

    result = _run(
        checkout, trace, "smoke", env={**env, "FAKE_PROBE_REPORT": '{"fallback": {"ran": 7}}'}
    )

    assert result.returncode == 1, result.stderr
    assert "is not a harness id" in result.stderr
    assert "is not a oneharness report naming which candidate ran" in result.stderr


@pytest.mark.parametrize(
    ("tmpdir", "said"),
    [("relative-tmp", "is relative"), (None, "cannot create a scratch directory under")],
    ids=["relative", "unwritable"],
)
def test_smoke_refuses_a_tmpdir_it_cannot_make_its_scratch_under(
    tmp_path: Path, tmpdir: str | None, said: str
) -> None:
    """Every directory the smoke makes is under TMPDIR, so one it cannot use is refused first."""
    checkout, trace, env = _smoke_checkout(tmp_path)
    if tmpdir is None:
        unwritable = tmp_path / "unwritable"
        unwritable.mkdir(mode=0o500)
        tmpdir = str(unwritable)

    result = _run(checkout, trace, "smoke", env={**env, "TMPDIR": tmpdir})

    assert result.returncode == 1, result.stderr
    assert said in result.stderr
    assert not trace.exists()


def test_the_probe_helper_names_its_usage_when_asked_for_neither_step(tmp_path: Path) -> None:
    """The helper's two steps are its whole interface, and anything else is a usage error."""
    checkout, _, _ = _smoke_checkout(tmp_path)

    result = subprocess.run(
        ["python3", str(checkout / "scripts" / "smoke-probe.py"), "neither"],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 1
    assert "usage: smoke-probe.py prepare" in result.stderr


def test_smoke_fails_when_the_agent_chains_own_turn_did_not_pass(tmp_path: Path) -> None:
    """The first turn's verdict is the smoke's, so the probe is not spent after a failure."""
    checkout, trace, env = _smoke_checkout(tmp_path)

    result = _run(checkout, trace, "smoke", env={**env, "FAKE_SMOKE_EXIT": "1"})

    assert result.returncode == 1, result.stderr
    assert "the agent chain's turn did not pass" in result.stderr
    assert not [line for line in _traced(trace) if line.startswith("uv run oneharness")]


def test_smoke_reports_a_scratch_directory_it_could_not_remove(tmp_path: Path) -> None:
    """Cleanup is not the verdict: a passing smoke says what it left behind and passes."""
    checkout, trace, env = _smoke_checkout(tmp_path)

    result = _run(checkout, trace, "smoke", env={**env, "FAKE_PROBE_LOCK": "1"})

    left = list((checkout / "scratch-root").glob("orchestrator-smoke-*"))
    for directory in left:
        for locked in directory.rglob("*"):
            if locked.is_dir():
                locked.chmod(0o700)
    assert result.returncode == 0, result.stderr
    assert "trust probe passed" in result.stderr
    assert "could not remove" in result.stderr and "remove it by hand" in result.stderr
    assert left, "the smoke's scratch directory was removed despite the lock"


def test_smoke_drives_only_well_formed_claude_code_identities(tmp_path: Path) -> None:
    """A chain entry that would split the `--harness` value is not an identity to drive."""
    checkout, trace, env = _smoke_checkout(tmp_path)
    (checkout / "oneharness.toml").write_text(
        'harnesses = ["claude-code:a,codex:primary", "claude-code:alternate"]\n',
        encoding="utf-8",
    )

    result = _run(checkout, trace, "smoke", env=env)

    assert result.returncode == 0, result.stderr
    probe = _probe_line(trace).split()
    assert probe[probe.index("--harness") + 1] == "claude-code:alternate"


@pytest.mark.parametrize(
    ("ran", "said"),
    [
        ("claude-code:someone-else", "no claude-code candidate ran"),
        ("Claude Code!", "is not a harness id"),
    ],
    ids=["not-a-requested-candidate", "not-an-identity"],
)
def test_smoke_passes_only_on_a_candidate_it_asked_for(tmp_path: Path, ran: str, said: str) -> None:
    """The report's word for who ran is checked against the identities the probe named."""
    checkout, trace, env = _smoke_checkout(tmp_path)

    result = _run(checkout, trace, "smoke", env={**env, "FAKE_PROBE_RAN": ran})

    assert result.returncode == 1, result.stderr
    assert said in result.stderr
    assert "trust probe passed" not in result.stderr


def test_smoke_outside_a_dispatch_makes_the_node_scratch_its_configs_map(tmp_path: Path) -> None:
    """Every agent-config variant maps `XDG_RUNTIME_DIR` from the engine's node scratch.

    oneharness refuses a variant whose `env_from` source is unset, and outside a dispatch
    no engine sets it — so the smoke makes one, absolute, under its own root, and removes
    it with that root.
    """
    checkout, trace, env = _smoke_checkout(tmp_path)

    result = _run(checkout, trace, "smoke", env={**env, "ONEPIPELINE_NODE_SCRATCH_DIR": ""})

    assert result.returncode == 0, result.stderr
    made = Path(_handed(trace)["ONEPIPELINE_NODE_SCRATCH_DIR"])
    assert made.is_absolute()
    assert made.name.startswith("orchestrator-node-scratch-")
    assert made.parent.name.startswith("orchestrator-smoke-")
    assert not made.exists()


def test_smoke_inside_a_dispatch_keeps_the_engines_node_scratch(tmp_path: Path) -> None:
    """The pre-push hook runs the smoke inside a dispatch, whose scratch is the engine's."""
    checkout, trace, env = _smoke_checkout(tmp_path)
    engine_scratch = tmp_path / "engine-scratch"
    engine_scratch.mkdir()

    result = _run(
        checkout, trace, "smoke", env={**env, "ONEPIPELINE_NODE_SCRATCH_DIR": str(engine_scratch)}
    )

    assert result.returncode == 0, result.stderr
    assert _handed(trace)["ONEPIPELINE_NODE_SCRATCH_DIR"] == str(engine_scratch)
    assert engine_scratch.is_dir()


def test_smoke_refuses_a_relative_node_scratch_before_spending_a_turn(tmp_path: Path) -> None:
    """A runtime directory is read from another working directory, so relative is wrong."""
    checkout, trace, env = _smoke_checkout(tmp_path)

    result = _run(
        checkout, trace, "smoke", env={**env, "ONEPIPELINE_NODE_SCRATCH_DIR": "relative/scratch"}
    )

    assert result.returncode == 2, result.stderr
    assert "smoke: ONEPIPELINE_NODE_SCRATCH_DIR must be absolute" in result.stderr
    assert not trace.exists()


def test_smoke_reads_back_a_history_store_nothing_else_is_writing_to(tmp_path: Path) -> None:
    """The smoke judges the record it just wrote, so it must be the only writer.

    `orchestrator-smoke` pointed the turn at its own history directory and stamped it
    with this tier's own labels. Left inheriting the ambient store, the smoke reads
    back whichever dispatch on this host wrote last and judges that instead.
    """
    checkout, trace, env = _smoke_checkout(tmp_path)
    ambient = tmp_path / "ambient-history"
    ambient.mkdir()

    result = _run(
        checkout,
        trace,
        "smoke",
        env={
            **env,
            "ONEHARNESS_HISTORY_DIR": str(ambient),
            "ONEHARNESS_HISTORY_LABELS": "role=agent",
        },
    )

    assert result.returncode == 0, result.stderr
    traced = _handed(trace)
    assert traced["ONEHARNESS_HISTORY_DIR"] != str(ambient)
    assert Path(traced["ONEHARNESS_HISTORY_DIR"]).name == "history"
    assert traced["ONEHARNESS_HISTORY_LABELS"].startswith("role=smoke,")


def test_the_channel_surface_recipe_refuses_an_invocation_it_cannot_act_on(
    tmp_path: Path,
) -> None:
    """A surface with no run id names no channel, so it is a usage error, not an empty call."""
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, "channel-surface")

    assert result.returncode == 2, result.stdout
    assert "usage: planner-surface.sh <run-id> [text]" in result.stderr
    assert not trace.exists()


#: The credential this checkout supplies from its own gitignored `.env`, and what stands
#: in for it below. Not a real token, and never asserted as one — what is asserted is
#: that the name arrived at the command the recipe delegates to.
BOARD_CREDENTIAL = "GH_PROJECTS_TOKEN"
PLANTED_CREDENTIAL = "not-a-real-token-planted-by-this-journey"

#: Records whether the board credential reached the delegated command, which the shared
#: trace cannot say: it records argv, and a credential is not on one. As the plan store it
#: answers a document listing with one design document, which `just copy-plan` reads
#: after it copies, the plan's own record, which `just refresh-plan` reads, and the
#: planner member's bar fingerprint, which `just review-plan-records` hands the engine.
CREDENTIAL_RECORDING_UV = """#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "${GH_PROJECTS_TOKEN-<unset>}" >>"$TRACE_FILE"
case "$*" in
  "plan writeback-keys "*)
    printf '{"task":["onepipeline.settlement"],"project":[]}\n' ;;
  "document list "*)
    printf '{"items":[{"id":"plans:example-design","item":{"metadata":'
    printf '{"onetaskgraph.template":{"template":"onepipeline:design-doc"}}}}]}\n' ;;
  "project show "*)
    printf '{"items":[{"id":"plans:example","item":'
    printf '{"title":"Example","content":"The brief."}}],"errors":[]}\n' ;;
  *"--bar-fingerprint"*)
    printf 'sha256:stand-in-bar\n' ;;
  "template resolve "*)
    printf '{"digest":"sha256:stand-in"}\n' ;;
esac
"""


class BoardRecipe(NamedTuple):
    """One recipe that reads the plan store, and the arguments that make it read."""

    recipe: str
    arguments: tuple[str, ...]


#: Which board recipes read the plan store, and the argument each takes. `just plans` is
#: the reader, the others are the planning road's recipes over the same store.
BOARD_RECIPES = (
    BoardRecipe("plans", ("project", "list")),
    BoardRecipe("check-plan", ("plans:example",)),
    BoardRecipe("refresh-plan", ("authoring:example",)),
    BoardRecipe("review-plan-records", ("plans:example",)),
    BoardRecipe("copy-plan", ("authoring:example",)),
    BoardRecipe("finish-plan", ("plans:example",)),
    BoardRecipe("refresh-design", ("plans:example",)),
)


@pytest.fixture
def without_the_board_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop the credential the enclosing dispatch carries, for the run of one journey.

    Every worker verifies itself by running this suite from inside a dispatch, and a
    launch exports this name into it — so a journey that inherited it would be asserting
    about the host's own credential rather than about the one the checkout under test
    supplies. `scripts/credentials-env.sh` never overrides a name the process already
    defines, deliberately, which is exactly what would make that inheritance invisible.
    """
    monkeypatch.delenv(BOARD_CREDENTIAL, raising=False)


def _board_checkout(tmp_path: Path, credentials: str | None) -> tuple[Path, Path]:
    """A checkout whose board commands are traced for the credential they were handed."""
    checkout, trace = _checkout(tmp_path)
    # Written rather than copied, so the journey's subject is a source it states rather
    # than whatever this repository's own `onetaskgraph.yaml` holds today. What it states
    # here is the shape `scripts/plan-store.sh` reads a credential name out of; that the
    # *real* source still spells it `token_env` and still names this variable is
    # `tests/test_plan_source_roots.py`'s to hold.
    (checkout / "onetaskgraph.yaml").write_text(
        "default_sources: [plans]\n"
        "sources:\n"
        "  plans:\n"
        "    plugin: github-projects\n"
        "    config:\n"
        f"      token_env: {BOARD_CREDENTIAL}\n",
        encoding="utf-8",
    )
    if credentials is not None:
        (checkout / ".env").write_text(credentials, encoding="utf-8")
    (checkout / "bin/uv").write_text(CREDENTIAL_RECORDING_UV, encoding="utf-8")
    (checkout / "bin/uv").chmod(0o755)
    # `just plans` reads the CLI out of this checkout's own environment rather than
    # through `uv`, so the recorder stands there too.
    # So do the plan recipes that reach the engine's plan load and the judge-only review's
    # graph runner, each of which this checkout's own install provides.
    for recorder in (
        checkout / "node_modules" / ".bin" / "onetaskgraph",
        checkout / ".venv" / "bin" / "oneagentgraph",
        Path(_at(checkout, ENGINE)),
    ):
        recorder.parent.mkdir(parents=True, exist_ok=True)
        recorder.write_text(CREDENTIAL_RECORDING_UV, encoding="utf-8")
        recorder.chmod(0o755)
    return checkout, trace


@pytest.mark.parametrize("board", BOARD_RECIPES, ids=[board.recipe for board in BOARD_RECIPES])
@pytest.mark.usefixtures("without_the_board_credential")
def test_a_board_recipe_is_handed_the_credential_this_checkout_supplies(
    tmp_path: Path, board: BoardRecipe
) -> None:
    """The half of the credential seam that was missing, driven through the real recipe.

    `scripts/credentials-env.sh` is the one source of what this checkout supplies, and
    for a long time only the launch verbs called it — so a **dispatch** was handed every
    name in the file and the commands that read the plan store were handed none. Each of
    these refused with onetaskgraph's own `environment variable GH_PROJECTS_TOKEN is
    missing or empty` on a host where that file was configured correctly.
    """
    checkout, trace = _board_checkout(tmp_path, f"{BOARD_CREDENTIAL}={PLANTED_CREDENTIAL}\n")

    result = _run(checkout, trace, board.recipe, *board.arguments)

    assert result.returncode == 0, result.stderr
    assert trace.read_text(encoding="utf-8").splitlines()[-1] == PLANTED_CREDENTIAL, (
        f"`just {board.recipe}` delegated without the board credential this checkout "
        f"supplies; the store it reads would refuse it as missing"
    )


@pytest.mark.usefixtures("without_the_board_credential")
def test_a_board_command_that_fails_without_a_credential_names_the_file_that_supplies_one(
    tmp_path: Path,
) -> None:
    """The refusal an operator could not place, answered where it is answerable.

    The store's own words are `environment variable GH_PROJECTS_TOKEN is missing or
    empty`, and this repository's wrapper used to add a pointer at the *source* — which
    on the host where this happened was configured correctly. What was absent was the
    credential, and the file this checkout would have taken it from is the one thing
    neither of them named.
    """
    checkout, trace = _board_checkout(tmp_path, None)
    (checkout / "node_modules/.bin/onetaskgraph").write_text(
        "#!/usr/bin/env bash\nexit 1\n", encoding="utf-8"
    )
    (checkout / "node_modules/.bin/onetaskgraph").chmod(0o755)

    result = _run(checkout, trace, "copy-plan", "plans:example")

    assert result.returncode != 0
    assert str(checkout / ".env") in result.stderr, (
        f"the refusal named no environment file, so an operator reading it learns only "
        f"that a variable is absent:\n{result.stderr}"
    )
    assert BOARD_CREDENTIAL in result.stderr, result.stderr
    assert PLANTED_CREDENTIAL not in result.stderr, "a credential value reached a diagnostic"


@pytest.mark.usefixtures("without_the_board_credential")
def test_a_board_command_that_fails_with_its_credential_present_gets_no_note_and_its_own_status(
    tmp_path: Path,
) -> None:
    """The wrapper answers one refusal and stays out of every other failure.

    A store that fails for any reason but a missing credential — a bad query, a board
    it cannot reach — has said what it has to say. The wrapper's note exists only for
    the refusal an operator cannot place, so with the credential supplied it must add
    nothing, and the exit status the operator reads must be the command's own rather
    than one the wrapper composed.
    """
    checkout, trace = _board_checkout(tmp_path, f"{BOARD_CREDENTIAL}={PLANTED_CREDENTIAL}\n")
    (checkout / "node_modules/.bin/onetaskgraph").write_text(
        "#!/usr/bin/env bash\nexit 7\n", encoding="utf-8"
    )
    (checkout / "node_modules/.bin/onetaskgraph").chmod(0o755)

    result = _run(checkout, trace, "copy-plan", "plans:example")

    assert result.returncode == 7, (
        f"the command's own status was not passed through: {result.returncode}\n{result.stderr}"
    )
    assert "plan-store:" not in result.stderr, (
        f"the wrapper added a credential note to a failure that was not about one:\n{result.stderr}"
    )
    assert PLANTED_CREDENTIAL not in result.stderr, "a credential value reached a diagnostic"


@pytest.mark.usefixtures("without_the_board_credential")
def test_a_board_refusal_tells_an_existing_env_file_apart_from_a_missing_one(
    tmp_path: Path,
) -> None:
    """The other half of that diagnostic, and the one an operator is likelier to hit.

    A checkout that has an `.env` but no entry for this name is a different repair from a
    checkout that has no `.env` at all — add a line, rather than create a file — and the
    two were one untested branch apart. Naming the wrong one sends somebody to create a
    file that is already there and reads as the pointer being wrong about the checkout.
    """
    checkout, trace = _board_checkout(tmp_path, "SOMETHING_ELSE=unrelated\n")
    (checkout / "node_modules/.bin/onetaskgraph").write_text(
        "#!/usr/bin/env bash\nexit 1\n", encoding="utf-8"
    )
    (checkout / "node_modules/.bin/onetaskgraph").chmod(0o755)

    result = _run(checkout, trace, "copy-plan", "plans:example")

    assert result.returncode != 0
    assert "defines no such name" in result.stderr, (
        f"an `.env` that exists but lacks the name was reported as a missing file, so the "
        f"repair named is to create one that is already there:\n{result.stderr}"
    )
    assert "does not exist" not in result.stderr, result.stderr
    assert str(checkout / ".env") in result.stderr, result.stderr
    assert BOARD_CREDENTIAL in result.stderr, result.stderr


#: A second board source's credential name, beside the one every journey above uses.
#: Not a name this host defines, so nothing inherits it into the checkout under test.
SECOND_BOARD_CREDENTIAL = "PLAN_STORE_SECOND_BOARD_TOKEN"


@pytest.mark.usefixtures("without_the_board_credential")
def test_a_board_refusal_names_each_absent_credential_once_and_no_present_one(
    tmp_path: Path,
) -> None:
    """Every name the store's sources configure, each once, and only the ones missing.

    `onetaskgraph.yaml` can configure several sources, two of them on one credential
    and a third on another, and the wrapper reads every `token_env` out of it rather
    than assuming one. What that has to come to for an operator: one note per name the
    process does not hold, none for a name it does, and no name twice however many
    sources share it.
    """
    checkout, trace = _board_checkout(tmp_path, None)
    (checkout / "onetaskgraph.yaml").write_text(
        "default_sources: [plans]\n"
        "sources:\n"
        "  plans:\n"
        "    plugin: github-projects\n"
        "    config:\n"
        f"      token_env: {BOARD_CREDENTIAL}\n"
        "  archive:\n"
        "    plugin: github-projects\n"
        "    config:\n"
        f"      token_env: {BOARD_CREDENTIAL}\n"
        "  second:\n"
        "    plugin: github-projects\n"
        "    config:\n"
        f"      token_env: {SECOND_BOARD_CREDENTIAL}\n",
        encoding="utf-8",
    )
    (checkout / "node_modules/.bin/onetaskgraph").write_text(
        "#!/usr/bin/env bash\nexit 1\n", encoding="utf-8"
    )
    (checkout / "node_modules/.bin/onetaskgraph").chmod(0o755)

    result = _run(
        checkout,
        trace,
        "copy-plan",
        "plans:example",
        env={SECOND_BOARD_CREDENTIAL: PLANTED_CREDENTIAL},
    )

    assert result.returncode != 0
    notes = [line for line in result.stderr.splitlines() if line.startswith("plan-store:")]
    assert notes == [
        f"plan-store: {BOARD_CREDENTIAL} is not set in this environment, and this checkout "
        f"supplies it from {checkout / '.env'}, which does not exist; create that file with "
        f"'{BOARD_CREDENTIAL}=<value>' in it, then retry"
    ], (
        f"two sources on one absent name and a third on a present one should leave one "
        f"note naming the absent one:\n{result.stderr}"
    )
    assert PLANTED_CREDENTIAL not in result.stderr, "a credential value reached a diagnostic"


#: A Linear source's credential name. Not a name this host defines, for the reason above.
LINEAR_CREDENTIAL = "PLAN_STORE_LINEAR_API_KEY"


@pytest.mark.usefixtures("without_the_board_credential")
def test_a_refusal_names_an_absent_linear_api_key_as_it_names_an_absent_board_token(
    tmp_path: Path,
) -> None:
    """A Linear source's `api_key_env` is a credential name the note reads, beside `token_env`.

    A plan routed to Linear reads the Linear source's key, so a store refusing it as missing
    is the same refusal an operator cannot place as a board token's — and the note has to
    name it, and the file that supplies it, while staying silent about the board token this
    process does hold.
    """
    checkout, trace = _board_checkout(tmp_path, "SOMETHING_ELSE=unrelated\n")
    (checkout / "onetaskgraph.yaml").write_text(
        "default_sources: [plans, linear]\n"
        "sources:\n"
        "  plans:\n"
        "    plugin: github-projects\n"
        "    config:\n"
        f"      token_env: {SECOND_BOARD_CREDENTIAL}\n"
        "  linear:\n"
        "    plugin: linear\n"
        "    config:\n"
        f"      api_key_env: {LINEAR_CREDENTIAL}\n"
        "      team: ENG\n",
        encoding="utf-8",
    )
    (checkout / "node_modules/.bin/onetaskgraph").write_text(
        "#!/usr/bin/env bash\nexit 1\n", encoding="utf-8"
    )
    (checkout / "node_modules/.bin/onetaskgraph").chmod(0o755)

    result = _run(
        checkout,
        trace,
        "copy-plan",
        "plans:example",
        env={SECOND_BOARD_CREDENTIAL: PLANTED_CREDENTIAL},
    )

    assert result.returncode != 0
    notes = [line for line in result.stderr.splitlines() if line.startswith("plan-store:")]
    assert notes == [
        f"plan-store: {LINEAR_CREDENTIAL} is not set in this environment, and "
        f"{checkout / '.env'} — the file this checkout supplies it from — defines no such "
        f"name; add '{LINEAR_CREDENTIAL}=<value>' to that file, then retry"
    ], f"an absent Linear key was not named, or a present token was:\n{result.stderr}"
    assert PLANTED_CREDENTIAL not in result.stderr, "a credential value reached a diagnostic"


@pytest.mark.usefixtures("without_the_board_credential")
def test_a_board_refusal_tells_an_empty_credential_line_apart_from_an_absent_one(
    tmp_path: Path,
) -> None:
    """The third repair, and the one the other two notes would each get wrong.

    `GH_PROJECTS_TOKEN=` is a line the file *has*, so "defines no such name" sends
    somebody to add a second copy of it, and the value is still empty afterwards. What
    is wrong is the value, and that is what the note has to say — without saying what
    the value is, which is nothing here and a credential everywhere else.
    """
    checkout, trace = _board_checkout(tmp_path, f"{BOARD_CREDENTIAL}=\n")
    (checkout / "node_modules/.bin/onetaskgraph").write_text(
        "#!/usr/bin/env bash\nexit 1\n", encoding="utf-8"
    )
    (checkout / "node_modules/.bin/onetaskgraph").chmod(0o755)

    result = _run(checkout, trace, "copy-plan", "plans:example")

    assert result.returncode != 0
    assert "without a value" in result.stderr, (
        f"a credential line with an empty value was reported as a missing line, so the "
        f"repair named is to add one that is already there:\n{result.stderr}"
    )
    assert "defines no such name" not in result.stderr, result.stderr
    assert "does not exist" not in result.stderr, result.stderr
    assert str(checkout / ".env") in result.stderr, result.stderr
    assert BOARD_CREDENTIAL in result.stderr, result.stderr


@pytest.mark.usefixtures("without_the_board_credential")
def test_a_board_refusal_says_an_exported_empty_name_beats_the_files_value(
    tmp_path: Path,
) -> None:
    """The one shape where the file is right and the environment is what is empty.

    `scripts/credentials-env.sh` never overrides a name the process already defines, so
    a name exported empty for one command beats a file that supplies a real value — and
    the store then refuses the same `missing or empty`. The note has to say the value is
    what to fix, where it is set, rather than send somebody to a file that is correct.
    """
    checkout, trace = _board_checkout(tmp_path, f"{BOARD_CREDENTIAL}={PLANTED_CREDENTIAL}\n")
    (checkout / "node_modules/.bin/onetaskgraph").write_text(
        "#!/usr/bin/env bash\nexit 1\n", encoding="utf-8"
    )
    (checkout / "node_modules/.bin/onetaskgraph").chmod(0o755)

    result = _run(checkout, trace, "copy-plan", "plans:example", env={BOARD_CREDENTIAL: ""})

    assert result.returncode != 0
    assert "already exported empty" in result.stderr, (
        f"an exported-empty name over a file that supplies a value was reported as the "
        f"file's fault:\n{result.stderr}"
    )
    assert "defines no such name" not in result.stderr, result.stderr
    assert PLANTED_CREDENTIAL not in result.stderr, "a credential value reached a diagnostic"


#: A recipe line of this repository's justfile: a name at column one, followed by its
#: parameters or its colon. A body line is indented and a comment starts with `#`.
RECIPE_HEADER = re.compile(r"^([A-Za-z0-9_-]+)(?:\s[^:]*)?:")


def _recipes_through_the_plan_store_wrapper() -> frozenset[str]:
    """Every recipe whose body runs `scripts/plan-store.sh`, read off the justfile."""
    recipe = None
    through = set()
    for line in (ROOT / "justfile").read_text(encoding="utf-8").splitlines():
        header = RECIPE_HEADER.match(line)
        if header:
            recipe = header.group(1)
        elif recipe and line.startswith(" ") and "scripts/plan-store.sh" in line:
            through.add(recipe)
    return frozenset(through)


def test_every_recipe_through_the_plan_store_wrapper_is_a_board_recipe_here() -> None:
    """`BOARD_RECIPES` is an inventory, so the justfile is what it is held to.

    A recipe added to go through the wrapper and not added here would delegate with, or
    without, the credential unobserved; one renamed would leave a row driving a recipe
    that no longer exists.
    """
    listed = frozenset(board.recipe for board in BOARD_RECIPES)
    through = _recipes_through_the_plan_store_wrapper()
    assert through, "no recipe goes through scripts/plan-store.sh, so this inventory is stale"
    assert listed == through, (
        f"BOARD_RECIPES names {sorted(listed)} but the justfile routes {sorted(through)} "
        f"through scripts/plan-store.sh"
    )


def test_the_plan_store_wrapper_refuses_to_run_nothing(tmp_path: Path) -> None:
    """Handed no command, it says what it is for rather than exiting 0 having done nothing.

    Every recipe names one, so this is the wrapper called by hand or by a recipe edited
    down to the wrapper alone — and a wrapper that established a credential and then
    returned success would read as the command having run.
    """
    checkout, trace = _board_checkout(tmp_path, f"{BOARD_CREDENTIAL}={PLANTED_CREDENTIAL}\n")

    result = subprocess.run(
        [str(checkout / "scripts" / "plan-store.sh")],
        cwd=checkout,
        env={**os.environ, "TRACE_FILE": str(trace)},
        text=True,
        capture_output=True,
        timeout=e2e_timeout(30),
        check=False,
    )

    assert result.returncode == 2, result.stderr
    assert "expected a plan-store command" in result.stderr, result.stderr
    assert not trace.exists(), "the wrapper ran something it was never handed"


@pytest.mark.parametrize(
    "sabotage",
    ["missing", "unloadable"],
    ids=["helper-missing", "helper-unloadable"],
)
def test_a_board_recipe_refuses_when_the_credentials_helper_cannot_be_loaded(
    tmp_path: Path, sabotage: str
) -> None:
    """The one source of the names is gone or broken, and the command does not run.

    Running it anyway would hand the store whatever this process happened to hold, which
    on a launching session is the host's own credential — the inheritance the wrapper
    exists to replace with the checkout's. So the refusal comes before the command, and
    it names the helper and the repair rather than the store's own `missing or empty`.
    """
    checkout, trace = _board_checkout(tmp_path, f"{BOARD_CREDENTIAL}={PLANTED_CREDENTIAL}\n")
    helper = checkout / "scripts" / "credentials-env.sh"
    match sabotage:
        case "missing":
            helper.unlink()
        case "unloadable":
            # A file `.` fails on rather than one whose function then fails: a syntax
            # error is what an interrupted edit leaves behind.
            helper.write_text("export_host_credentials() {\n", encoding="utf-8")

    result = _run(checkout, trace, "copy-plan", "plans:example")

    assert result.returncode != 0
    assert str(helper) in result.stderr, (
        f"the refusal did not name the helper that could not be loaded:\n{result.stderr}"
    )
    assert "just bootstrap" in result.stderr, result.stderr
    assert not trace.exists(), (
        "the command ran without the checkout's credentials established, so the store "
        "was handed whatever this process held"
    )


@pytest.mark.parametrize("board", BOARD_RECIPES, ids=[board.recipe for board in BOARD_RECIPES])
@pytest.mark.usefixtures("without_the_board_credential")
def test_a_board_recipe_in_an_unprovisioned_checkout_is_refused_naming_session_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, board: BoardRecipe
) -> None:
    """`scripts/plan-store.sh` holds the checkout to being provisioned before it runs anything.

    The check moved out of a `_provisioned` recipe step and into the wrapper every board
    recipe shares, so the wrapper is now the only thing standing between an unprovisioned
    checkout and a `uv run` that would create an empty environment and run whatever `PATH`
    offers. A lockfile makes the checkout a Python project, and its `.venv` holds no
    interpreter, so the refusal must name the recipe that provisions it, and the store
    command must never be reached.
    """
    for provided in ("UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV"):
        monkeypatch.delenv(provided, raising=False)
    checkout, trace = _board_checkout(tmp_path, f"{BOARD_CREDENTIAL}={PLANTED_CREDENTIAL}\n")
    # The check reads only that a lockfile exists, so its content is not this journey's.
    (checkout / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    assert not (checkout / ".venv" / "bin" / "python").exists()

    result = _run(checkout, trace, board.recipe, *board.arguments)

    assert result.returncode != 0, result.stdout
    assert "just session-setup" in result.stderr, (
        f"`just {board.recipe}` in an unprovisioned checkout was not refused naming the "
        f"recipe that provisions it:\n{result.stderr}"
    )
    assert str(checkout / ".venv") in result.stderr, result.stderr
    assert not trace.exists(), (
        f"`just {board.recipe}` reached the store command in an unprovisioned checkout:\n"
        f"{trace.read_text(encoding='utf-8')}"
    )


@pytest.mark.parametrize("recipe", ["dag-ui", "telemetry-server"])
@pytest.mark.parametrize("inherited", [None, "command-token", ""])
def test_server_receives_checkout_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recipe: str, inherited: str | None
) -> None:
    """The served process gets board credentials, respecting even an empty override."""
    monkeypatch.delenv("GH_PROJECTS_TOKEN", raising=False)
    checkout, trace = _checkout(tmp_path)
    Path(_at(checkout, READ_API)).write_text(ENVIRONMENT_RECORDING_ENGINE)
    (checkout / ".env").write_text("GH_PROJECTS_TOKEN=checkout-token\n")
    environment = {} if inherited is None else {"GH_PROJECTS_TOKEN": inherited}

    result = _run(checkout, trace, recipe, env=environment)

    assert result.returncode == 0, result.stderr
    (call,) = [RecordedCall(**json.loads(line)) for line in trace.read_text().splitlines()]
    assert call.argv[0] == "serve"
    assert call.env["GH_PROJECTS_TOKEN"] == ("checkout-token" if inherited is None else inherited)


@pytest.mark.parametrize("recipe", ["dag-ui", "telemetry-server"])
def test_server_reads_plan_outputs_from_this_checkouts_registration_and_store(
    tmp_path: Path, recipe: str
) -> None:
    """The server answers a plan's outputs from the registration and store the host reads.

    `GET /api/v2/projects/{project}/outputs` resolves the template registration from
    `ONEPIPELINE_TEMPLATE_ROOT` in the server's environment and the plan store from the
    directory it was started in — `tests/test_ui_api_contract.py` holds that resolution to
    the adopted release's contract — so the server is started with this checkout's `templates`
    — whatever root a caller's shell inherited — from this checkout's root, where
    `onetaskgraph.yaml` configures the store, and with the non-interactive store every
    automated plan-store command here runs. Its flags are the ones it always had.
    """
    checkout, trace = _checkout(tmp_path)
    Path(_at(checkout, READ_API)).write_text(ENVIRONMENT_RECORDING_ENGINE)
    address = (ROOT / "config/read-api.address").read_text(encoding="utf-8").strip()

    result = _run(
        checkout, trace, recipe, env={"ONEPIPELINE_TEMPLATE_ROOT": str(tmp_path / "elsewhere")}
    )

    assert result.returncode == 0, result.stderr
    (call,) = [RecordedCall(**json.loads(line)) for line in trace.read_text().splitlines()]
    assert call.env.get("ONEPIPELINE_TEMPLATE_ROOT") == str(checkout / "templates"), call.env
    assert call.env.get("ONETASKGRAPH_INTERACTIVE") == "false", call.env
    assert Path(call.cwd) == checkout
    ui = ["--ui"] if recipe == "dag-ui" else []
    assert call.argv == ["serve", "--runs-root", "runs", "--bind", address, *ui], call.argv


def test_server_refuses_malformed_checkout_credentials(tmp_path: Path) -> None:
    """A malformed credentials file refuses launch before the API is started."""
    checkout, trace = _checkout(tmp_path)
    (checkout / ".env").write_text("not an assignment\n")

    result = _run(checkout, trace, "dag-ui")

    assert result.returncode == 2, result.stderr
    assert "credential" in result.stderr
    assert not trace.exists()


@pytest.mark.parametrize("sabotage", ["missing", "unloadable"])
def test_server_explains_unloadable_credentials_helper(tmp_path: Path, sabotage: str) -> None:
    """A broken checkout names the credentials helper and its repair before serving."""
    checkout, trace = _checkout(tmp_path)
    helper = checkout / "scripts" / "credentials-env.sh"
    if sabotage == "missing":
        helper.unlink()
    else:
        helper.write_text("export_host_credentials() {\n")

    result = _run(checkout, trace, "dag-ui")

    assert result.returncode == 2, result.stderr
    assert str(helper) in result.stderr
    assert "just bootstrap" in result.stderr
    assert not trace.exists()


#: Engine answers to `plan writeback-keys --json` that name no usable run-written key:
#: nothing at all, empty lists, a list that is not one, and a list holding an empty name.
UNUSABLE_WRITEBACK_KEYS = {
    "nothing": "",
    "empty lists": '{"task":[],"project":[]}',
    "not a list": '{"task":"onepipeline.settlement","project":[]}',
    "an empty name": '{"task":["onepipeline.settlement",""],"project":[]}',
}


@pytest.mark.parametrize(
    "recipe",
    [("review-plan", "plans:example"), ("refresh-plan", "authoring:example")],
    ids=["review-plan", "refresh-plan"],
)
@pytest.mark.parametrize("answer", sorted(UNUSABLE_WRITEBACK_KEYS))
def test_a_reader_of_the_run_written_keys_refuses_an_engine_answering_none(
    tmp_path: Path, recipe: tuple[str, str], answer: str
) -> None:
    """The run-written keys are the engine's answer, so an unusable answer stops the reader.

    `just refresh-plan`, which `just review-plan` runs first, strips those keys from an
    authoring plan; read as an empty list, the refresh would keep the run's record in the
    plan, and the review after it would judge it. So each exits non-zero, naming the verb it
    asked, before it reads or writes the plan store.
    """
    checkout, trace = _checkout(tmp_path)

    result = _run(
        checkout, trace, *recipe, env={WRITEBACK_KEYS_ENV: UNUSABLE_WRITEBACK_KEYS[answer]}
    )

    assert result.returncode != 0, result.stdout
    assert "plan writeback-keys --json" in result.stderr, result.stderr
    asked = trace.read_text(encoding="utf-8").splitlines()
    assert asked == [f"{_at(checkout, ENGINE)} plan writeback-keys --json"], asked


@pytest.mark.parametrize(
    "recipe",
    [("review-plan", "plans:example"), ("refresh-plan", "authoring:example")],
    ids=["review-plan", "refresh-plan"],
)
def test_a_reader_of_the_run_written_keys_goes_on_to_the_store_on_a_usable_answer(
    tmp_path: Path, recipe: tuple[str, str]
) -> None:
    """The refusal above is about the answer: a usable one lets the reader reach the store."""
    checkout, trace = _checkout(tmp_path)

    result = _run(checkout, trace, *recipe)

    assert "plan writeback-keys" not in result.stderr, result.stderr
    asked = trace.read_text(encoding="utf-8").splitlines()
    assert asked[0] == f"{_at(checkout, ENGINE)} plan writeback-keys --json", asked
