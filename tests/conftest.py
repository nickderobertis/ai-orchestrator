"""Shared test fixtures.

What this suite proves is this repository's own configuration layer: the `just`
recipes, the harness wrappers, the llmlint tier, the Nx cache keys, and the
provisioning that installs the published CLIs everything else here delegates to.
The engines themselves are proven in their own repositories.

The environment fixtures below all exist for one reason: every worker verifies
itself by running this suite from *inside* a dispatch, so the suite inherits that
dispatch's environment, and a test's environment is the test's to state.
"""

from __future__ import annotations

import builtins
import functools
import importlib.metadata
import io
import json
import os
import re
import subprocess
import threading
from collections.abc import Callable, Generator, Iterator, Mapping
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, NamedTuple

import follow_up_variables
import onejudge_bundle
import onevcs_state_snapshot
import plan_fixture_source
import plan_root_variable
import plan_store_cache
import plan_store_user_layer
import pytest
import pytest_temp_root
import yaml
from nx_inputs import (
    ASK_SEAM_JOURNEYS,
    CHECKOUT_SCOPED,
    CODE_SCOPED,
    DAG_UI_ROOT,
    DAG_UI_WORKSPACE,
    DRIFT_GATE_PROJECTS,
    E2E_JOURNEYS,
    E2E_ROOT,
    GRACEFUL_CANCEL_ROOT,
    GRACEFUL_CANCEL_WORKSPACE,
    HOST_SWEEP_ROOT,
    HOST_SWEEP_WORKSPACE,
    HOST_VIEWS_ROOT,
    HOST_VIEWS_WORKSPACE,
    JUDGE_BAR_ROOT,
    JUDGE_BAR_SCOPED,
    JUDGE_BAR_WORKSPACE,
    JUDGE_GRANT_ROOT,
    JUDGE_GRANT_WORKSPACE,
    MANAGER_ALLOWLIST_ROOT,
    MANAGER_ALLOWLIST_WORKSPACE,
    MARKER_TIER_ROOT,
    MERGE_POLICY_ROOT,
    MERGE_POLICY_WORKSPACE,
    PHI_DOMAIN_REAL_ROOT,
    PHI_DOMAIN_REAL_WORKSPACE,
    PHI_DOMAIN_ROOT,
    PHI_DOMAIN_WORKSPACE,
    PLAN_STORE_ASSETS_ROOT,
    PLAN_STORE_ASSETS_WORKSPACE,
    PLAN_STORE_DEPENDENCY_READ_ROOT,
    PLAN_STORE_DEPENDENCY_READ_SCOPED,
    PLAN_STORE_DEPENDENCY_READ_WORKSPACE,
    PLAN_TOOLING_PROJECTS,
    POST_CHECKOUT_PROVISIONING_ROOT,
    POST_CHECKOUT_PROVISIONING_WORKSPACE,
    PRE_PUSH_PROVISIONING_ROOT,
    PRE_PUSH_PROVISIONING_WORKSPACE,
    RECIPE_SCOPED,
    RENDER_DIAGRAM_ROOT,
    RENDER_DIAGRAM_WORKSPACE,
    RUN_END_HOOKS_ROOT,
    RUN_END_HOOKS_WORKSPACE,
    SCHEMA_CACHE_ROOT,
    SCHEMA_CACHE_WORKSPACE,
    SESSION_OPEN_CONFLICT_ROOT,
    SESSION_OPEN_CONFLICT_WORKSPACE,
    SESSION_SETUP_PYPI_ROOT,
    SESSION_SETUP_PYPI_SCOPED,
    SESSION_SETUP_PYPI_WORKSPACE,
    SESSION_SETUP_ROOT,
    SESSION_SETUP_WORKSPACE,
    UNFINISHED_ROOT,
    UNFINISHED_WORKSPACE,
    UNIT_WORKSPACE,
    UNPUBLISHED_VIEW_ROOT,
    UNPUBLISHED_VIEW_WORKSPACE,
    UNWATCHED_ROOT,
    UNWATCHED_WORKSPACE,
    WORKSPACE_COPIES_PROJECT,
    WRITEBACK_BUDGET_ROOT,
    WRITEBACK_BUDGET_WORKSPACE,
    covers,
    project_declaration,
    repository_relative,
    target_input_globs,
)
from plan_sources import read_plan_sources
from registered_checkouts import registered_checkout_paths
from short_state import (  # noqa: F401 - registered by being named here
    module_node_scratch,
    module_tmpdir,
    release_test_servers,
    short_state_base,
)
from waits import install_default_bounds

from orchestrator.root import REPO_ROOT

# Every blocking call this suite makes gets a finite bound here, at import, and the one
# it gets says what was awaited and where that got to when it expires. `tests/e2e/waits.py`
# holds the policy and the reasoning for the ceiling; this is only where it is switched on.
#
# At import rather than in an autouse fixture, because a fixture of any scope is set up
# after the wider-scoped ones that already spend real launches — a module-scoped fixture
# would run unbounded and a session-scoped one would too, which is most of what there is
# to bound here. A call that states its own `timeout` is untouched, so nothing that
# already chose a bound, or that catches `TimeoutExpired` on purpose, changes behaviour.
install_default_bounds()

# Every read of this host's `onevcs` state root is taken from a copy, for the whole of
# this process and every subprocess it spawns. At import for the same reason the bounds
# above are, and for a sharper one: the adopted `onevcs` rewrites a registry on first
# contact and an older release cannot read what it writes, so the first `onevcs resolve`
# or `onepipeline runs` any fixture ran against the real root would flip the host for
# every process still on the older release. The copy exported registers none of the
# host's identities, because a launched driver or a sweep walks every identity it names
# against that identity's real origin. `tests/onevcs_state_snapshot.py` is the
# measurement and the rule.
onevcs_state_snapshot.snapshot()

# Every plan-store read and write this process and its children make resolves no user
# layer of the invoking user's, which the store reads beneath every project document from
# the configuration home and would otherwise decide what a fixture's write does; nor do
# `just repos-apply` and `just repos-bootstrap` find the host's own checkout list or rules
# overlay there. At import for the reason the snapshot above is.
# `tests/plan_store_user_layer.py` is the rule.
plan_store_user_layer.isolate()

# Every verb that loads `config/onemessagebus.yaml` resolves its schema link first, and the
# link names a bundle onejudge publishes on GitHub. So this process and every subprocess it
# spawns resolve it from a cache warmed here, offline, with the bundle derived from the
# installed onejudge — at import for the reason the snapshot above is: a fixture of any
# scope is set up after launches that already load the file. `tests/onejudge_bundle.py`
# is how, and why nothing leaves the host.
onejudge_bundle.seed_process_cache()


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    """Take this session's temporary root out of the one every session on the host prunes.

    First, because pytest's own temporary-path factory reads `--basetemp` when it is
    configured. `tests/pytest_temp_root.py` is the rule and why.
    """
    pytest_temp_root.claim(config)


@pytest.hookimpl(trylast=True)
def pytest_unconfigure(config: pytest.Config) -> None:
    """Remove the root `pytest_configure` claimed, after everything else has let go of it."""
    pytest_temp_root.release()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item,
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Note a test that failed, so that its temporary files stay to be read."""
    report = yield
    if report.failed:
        item.stash[pytest_temp_root.FAILED] = True
    return report


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item) -> Generator[None]:
    """Release a passed test's temporary files once every fixture using them has torn down."""
    yield
    pytest_temp_root.release_passed(item)


#: The directories under this checkout that git ignores and Nx therefore never hashes.
#: A read of one is toolchain state rather than the tree under judgement, so **no** input
#: declaration could cover it and holding a key to one is a demand nothing can satisfy.
#: `tests/tree_scans/test_nx_cache_scope.py` states the same rule from the other side, in what it
#: will accept as covered at all. Measured rather than anticipated: a session-scoped
#: fixture asking `importlib.metadata` for an installed distribution's version opens that
#: distribution's `METADATA` under `.venv`, and every journey of one project failed for
#: reading a path no key names and none could. `.telemetry` is where a test target records
#: what its journeys measured (`tests/budget_telemetry.py`): that target's own output.
UNHASHED_DIRECTORIES = frozenset({".venv", "node_modules", ".git", ".nx", ".telemetry"})
#: The marker that moves a test from its project's narrow key to that project's
#: whole-workspace one. Its one source is `pyproject.toml`'s marker registration, and the
#: `test` / `test-docs` targets of `orchestrator` and of every directory-owned project with
#: a whole-workspace target select on it. In `orchestrator` it marks a test that reads this
#: repository's prose; in a directory-owned project it marks only a test that copies this
#: checkout or scans every tracked document, and a test there that reads named prose
#: carries no marker, its project's key naming what it reads. It routes between the
#: targets of one project and never between projects: which project owns a test is decided
#: by where the test lives.
READS_DOCS_MARKER = "reads_docs"
DOCUMENTATION_DIRECTORY = "docs"
#: The marker that moves a test into the narrow recipe-scoped key.
READS_RECIPES_MARKER = "reads_recipes"


#: Every directory a project of its own owns, and the key that project's test target is
#: memoized on. Tests there are routed by *path* rather than by marker — the project
#: boundary is the tier — so the guards below ask where a test lives rather than what it
#: declares. `docs_tier` says whether that project has a whole-workspace target for
#: `reads_docs` to route a test into: each plan-tooling subject holding journeys that copy
#: this checkout does, and no ask-seam journey does, so a prose read there is a read outside
#: its only key rather than a routing instruction. Each ask-seam journey is its own
#: project under `tests/ask_seam/`, held to its own key — the one `tests/nx_inputs.py`
#: lists beside it — because a key those journeys shared made every one of them replay,
#: or pay, for a file only one of them read.
class OwnedProject(NamedTuple):
    """One directory-owned test project, in what the read guards need of it."""

    #: Its own named input, which its `project.json` declares.
    key: str
    docs_tier: bool
    #: The target its narrow key belongs to.
    target: str = "test"


OWNED_PROJECTS = {
    # llmlint: ignore-block[code_lands_in_the_domain_that_owns_it] This is the repository's one
    # catalog of test projects, where every project has its entry, and
    # `tests/tree_scans/test_nx_cache_scope.py` fails when a project's tests fall outside
    # the tiers it describes; the plan-tooling subjects and drift-gate projects are listed
    # once in `tests/nx_inputs.py` and expanded here beside the others' because the catalog
    # is the domain.
    **{
        subject.root: OwnedProject(
            key=subject.key, docs_tier=subject.docs_tier, target=subject.target
        )
        for subject in (*PLAN_TOOLING_PROJECTS, *DRIFT_GATE_PROJECTS)
    },
    # llmlint: ignore-end[code_lands_in_the_domain_that_owns_it]
    **{
        journey.root: OwnedProject(key=journey.key, docs_tier=False)
        for journey in ASK_SEAM_JOURNEYS
    },
    DAG_UI_ROOT: OwnedProject(key=DAG_UI_WORKSPACE, docs_tier=False),
    UNWATCHED_ROOT: OwnedProject(key=UNWATCHED_WORKSPACE, docs_tier=False),
    MERGE_POLICY_ROOT: OwnedProject(key=MERGE_POLICY_WORKSPACE, docs_tier=False),
    WRITEBACK_BUDGET_ROOT: OwnedProject(key=WRITEBACK_BUDGET_WORKSPACE, docs_tier=False),
    RUN_END_HOOKS_ROOT: OwnedProject(key=RUN_END_HOOKS_WORKSPACE, docs_tier=False),
    HOST_VIEWS_ROOT: OwnedProject(key=HOST_VIEWS_WORKSPACE, docs_tier=False),
    SESSION_SETUP_ROOT: OwnedProject(key=SESSION_SETUP_WORKSPACE, docs_tier=False),
    # llmlint: ignore-block[code_lands_in_the_domain_that_owns_it] The read guard needs
    # every directory-owned project's key before it collects any of them, so this
    # project's row is here beside its siblings' rather than in its own directory.
    PRE_PUSH_PROVISIONING_ROOT: OwnedProject(key=PRE_PUSH_PROVISIONING_WORKSPACE, docs_tier=False),
    POST_CHECKOUT_PROVISIONING_ROOT: OwnedProject(
        key=POST_CHECKOUT_PROVISIONING_WORKSPACE, docs_tier=False
    ),
    # llmlint: ignore-end[code_lands_in_the_domain_that_owns_it]
    # llmlint: ignore-block[code_lands_in_the_domain_that_owns_it] The read guard needs
    # every directory-owned project's key before it collects any of them, so each project's
    # row is here beside its siblings' rather than in its own directory.
    HOST_SWEEP_ROOT: OwnedProject(key=HOST_SWEEP_WORKSPACE, docs_tier=False),
    # llmlint: ignore-end[code_lands_in_the_domain_that_owns_it]
    SESSION_SETUP_PYPI_ROOT: OwnedProject(
        key=SESSION_SETUP_PYPI_WORKSPACE, docs_tier=False, target=SESSION_SETUP_PYPI_SCOPED
    ),
    # llmlint: ignore-block[code_lands_in_the_domain_that_owns_it] This is the repository's one
    # catalog of test projects, which this module partitions the whole suite across, so every
    # project's entry sits here; the judge-bar entry is one row of it.
    JUDGE_BAR_ROOT: OwnedProject(key=JUDGE_BAR_WORKSPACE, docs_tier=False, target=JUDGE_BAR_SCOPED),
    # llmlint: ignore-end[code_lands_in_the_domain_that_owns_it]
    # llmlint: ignore-block[code_lands_in_the_domain_that_owns_it] This is the repository's one
    # catalog of test projects, where every project has its entry, and
    # `tests/tree_scans/test_nx_cache_scope.py` fails when a project's tests fall outside the tiers
    # it describes; the schema-cache entry sits beside the others' because the catalog is the
    # domain.
    SCHEMA_CACHE_ROOT: OwnedProject(key=SCHEMA_CACHE_WORKSPACE, docs_tier=False),
    # llmlint: ignore-end[code_lands_in_the_domain_that_owns_it]
    # llmlint: ignore-block[code_lands_in_the_domain_that_owns_it] This is the repository's one
    # catalog of test projects, where every project has its entry, and
    # `tests/tree_scans/test_nx_cache_scope.py` fails when a project's tests fall outside
    # the tiers it describes; the plan-store-assets, plan-store-dependency-read
    # and render-diagram entries sit beside the others' rather than
    # in a domain of their own because the catalog is the domain.
    PLAN_STORE_ASSETS_ROOT: OwnedProject(key=PLAN_STORE_ASSETS_WORKSPACE, docs_tier=False),
    PLAN_STORE_DEPENDENCY_READ_ROOT: OwnedProject(
        key=PLAN_STORE_DEPENDENCY_READ_WORKSPACE,
        docs_tier=False,
        target=PLAN_STORE_DEPENDENCY_READ_SCOPED,
    ),
    RENDER_DIAGRAM_ROOT: OwnedProject(key=RENDER_DIAGRAM_WORKSPACE, docs_tier=False),
    # llmlint: ignore-end[code_lands_in_the_domain_that_owns_it]
    UNPUBLISHED_VIEW_ROOT: OwnedProject(key=UNPUBLISHED_VIEW_WORKSPACE, docs_tier=False),
    UNFINISHED_ROOT: OwnedProject(key=UNFINISHED_WORKSPACE, docs_tier=False),
    # llmlint: ignore-block[code_lands_in_the_domain_that_owns_it] This is the repository's one
    # catalog of test projects, where every project has its entry, and
    # `tests/tree_scans/test_nx_cache_scope.py` fails when a project's tests fall outside
    # the tiers it describes; the phi-domain entry sits beside the others' because the
    # catalog is the domain.
    PHI_DOMAIN_ROOT: OwnedProject(key=PHI_DOMAIN_WORKSPACE, docs_tier=False),
    PHI_DOMAIN_REAL_ROOT: OwnedProject(key=PHI_DOMAIN_REAL_WORKSPACE, docs_tier=False),
    # llmlint: ignore-end[code_lands_in_the_domain_that_owns_it]
    # llmlint: ignore-block[code_lands_in_the_domain_that_owns_it] This is the repository's one
    # catalog of test projects, where every project has its entry, and
    # `tests/tree_scans/test_nx_cache_scope.py` fails when a project's tests fall outside
    # the tiers it describes; the graceful-cancel entry sits beside the others' because the
    # catalog is the domain.
    GRACEFUL_CANCEL_ROOT: OwnedProject(key=GRACEFUL_CANCEL_WORKSPACE, docs_tier=False),
    # llmlint: ignore-end[code_lands_in_the_domain_that_owns_it]
    # llmlint: ignore-block[code_lands_in_the_domain_that_owns_it] This is the repository's one
    # catalog of test projects, where every project has its entry, and
    # `tests/tree_scans/test_nx_cache_scope.py` fails when a project's tests fall outside
    # the tiers it describes; the manager-allowlist entry sits beside the others' rather
    # than in a domain of its own because the catalog is the domain.
    MANAGER_ALLOWLIST_ROOT: OwnedProject(key=MANAGER_ALLOWLIST_WORKSPACE, docs_tier=False),
    JUDGE_GRANT_ROOT: OwnedProject(key=JUDGE_GRANT_WORKSPACE, docs_tier=False),
    # llmlint: ignore-end[code_lands_in_the_domain_that_owns_it]
    # llmlint: ignore-block[code_lands_in_the_domain_that_owns_it] The read guard needs every
    # directory-owned project's key before it collects any of them, so this project's row is here
    # beside its siblings' rather than in its own directory.
    SESSION_OPEN_CONFLICT_ROOT: OwnedProject(key=SESSION_OPEN_CONFLICT_WORKSPACE, docs_tier=False),
    # llmlint: ignore-end[code_lands_in_the_domain_that_owns_it]
    # Each journey project under `tests/e2e/`. Only the journeys that copy this checkout have
    # a whole-workspace tier, stated here rather than read off every journey's declaration,
    # which every test process would then open outside its key;
    # `tests/tree_scans/test_nx_cache_scope.py` holds it to the declarations.
    **{
        journey.root: OwnedProject(
            key=journey.key, docs_tier=journey.project == WORKSPACE_COPIES_PROJECT
        )
        for journey in E2E_JOURNEYS
    },
}
#: The marker that moves a test out of every memoized tier and into the uncached one.
#: Its subject is another repository — its checkout, or the merge path it publishes
#: through — which lives outside this workspace and so outside every `nx.json` key.
READS_CHECKOUTS_MARKER = "reads_checkouts"

#: Every spelling of the gate-comparison identity `scripts/comparison-base.sh` and
#: `.githooks/pre-push` read. Both are live: `onevcs` exports the `ONEVCS_*` pair on
#: every lifecycle path and the `ORCHESTRATOR_*` pair is the operator's override, so
#: dropping one prefix alone leaves the suite inheriting the other. Restated here
#: rather than imported — the exporting side is a published CLI — and reconciled
#: against those readers by `tests/test_dispatch_environment_contract.py`.
COMPARISON_ENV_PREFIXES = ("ORCHESTRATOR_COMPARISON_", "ONEVCS_COMPARISON_")
#: oneharness's own process-wide harness and model selections, which an enclosing
#: turn's environment can carry into every child it runs, this suite included.
DISPATCH_SELECTION_ENV = (
    "ONEHARNESS_HARNESSES",
    "ONEHARNESS_MODEL",
)
#: Who is acting, and where runs and flows are kept, as an enclosing dispatch exports them:
#: the engine's launcher identity and runs root, the flow and run it is inside, and every
#: harness session id `scripts/launcher-session.sh` derives a launcher from — held to that
#: helper's own source by `tests/test_launcher_session.py`. Inherited,
#: they make a landing a test runs through a recipe the *dispatching manager's*
#: supervised work, registered as a flow in that host's real runs root — which its Stop
#: hook then owes. A test that needs an owner or a runs root names its own.
OWNERSHIP_ENV = (
    "ONEPIPELINE_LAUNCHER",
    "ONEPIPELINE_LAUNCHER_SESSION",
    "ONEPIPELINE_FLOW",
    "ONEPIPELINE_RUN_ID",
    "ONEPIPELINE_RUNS_DIR",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_SESSION_ID",
    "CODEX_THREAD_ID",
    "CODEX_SESSION_ID",
)
#: The namespace of oneharness's history settings — whether a turn is recorded, where,
#: under which labels, and which pointer file indexes it. The engine sets them for every
#: dispatch it runs, so this suite run from inside one inherits them; reconciled against
#: the pinned CLI's own `run --help` by `tests/test_dispatch_environment_contract.py`.
DISPATCH_HISTORY_ENV_PREFIX = "ONEHARNESS_HISTORY"


#: The marker a module declares to keep one of the roots below as this checkout
#: configures it. Registered in `pyproject.toml`, and read only at module level: a
#: journey's launch usually happens in a module-scoped fixture, which pytest sets up
#: before any test's own markers are consulted, so a per-test opt-out would arrive
#: after the launch it was meant to govern.
REAL_PLAN_STORE_ROOTS_MARKER = "real_plan_store_roots"


@functools.cache
def _plan_store_root_variables() -> Mapping[str, str]:
    """Each writable plan source this suite isolates, and the variable its root is set by.

    Both the source and the variable are read from where they are stated — the plan root's
    out of the launch helper that composes it, and the drafts source out of
    `onefollowup.yaml` — rather than written again here: `tests/test_plan_root_composition.py`
    allows exactly one composition of such a name in this repository's tracked code, and a
    spelling that drifted would leave every test below isolating a source nothing reads.
    """
    return {
        plan_root_variable.source(): plan_root_variable.name(),
        follow_up_variables.source(): follow_up_variables.root_name(),
    }


@pytest.fixture(scope="session", autouse=True)
def _isolated_plan_store_roots(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Give this test process its own root for every writable plan source it stores into.

    `onetaskgraph.yaml` roots both relatively, inside this checkout — `.plans` and
    `.follow-ups` — and they hold a developer's own authored plans and unverified
    follow-up drafts. A launch resolves them once and hands every process below it the
    absolute answer, so a journey that launches without stating roots of its own reaches
    the two directories this checkout configures: `just orchestrate`'s success hook runs
    `just follow-ups <run-id>` there, which *reads* that run's drafts and *writes* a
    project named after it. A test whose run id collided with real work could therefore
    verify, consume or replace records nobody asked it to touch, and its own verdict
    would depend on whatever those directories happened to hold.

    `test-fixtures` is here for a sharper reason still, and it is the whole of that
    source's safety: the records under it are this suite's own, written and *removed* by
    the tests themselves, and a fixed host-wide root made one tier's removal another
    tier's refused walk — `tests/plan_fixture_source.py` has the incident and why a
    reader lock could not cover it.

    So the roots are stated once, here, for every test process — at session scope and by
    mutating the environment, because a function-scoped patch is undone between tests and
    would not be in force while the module- and session-scoped fixtures that spend the
    real launches are being set up. A journey that states roots of its own is unaffected:
    it overrides these the way it overrides an enclosing dispatch's.

    onefollowup keeps each batch's working files in `.onefollowup/` beside the store's
    `onetaskgraph.yaml`, so its store is stated too: `ONEFOLLOWUP_STORE` names a copy of this
    checkout's document under the same base, each relative `local-md` root it names created
    there as session setup creates them in a checkout.
    """
    base = tmp_path_factory.mktemp("plan-store-roots")
    isolated = {
        **_plan_store_root_variables(),
        "follow-up-runs": "ONETASKGRAPH_SOURCES__FOLLOW_UP_RUNS__CONFIG__ROOT",
        # No launch helper composes this one, because nothing outside `tests/` and
        # `onetaskgraph.yaml` names the source at all; it is composed once in
        # `tests/plan_fixture_source.py` and read back from there by every writer.
        plan_fixture_source.SOURCE: plan_fixture_source.ROOT_VARIABLE,
    }
    with pytest.MonkeyPatch.context() as patched:
        for source, variable in isolated.items():
            # Created rather than left to the first write: a `local-md` source
            # canonicalizes its root when it is built, so an absent one is refused as a
            # broken source by every read, not only by the write that would have made it.
            root = base / source
            root.mkdir()
            patched.setenv(variable, str(root))
        store = base / "onefollowup-store"
        store.mkdir()
        document = (REPO_ROOT / "onetaskgraph.yaml").read_text(encoding="utf-8")
        (store / "onetaskgraph.yaml").write_text(document, encoding="utf-8")
        for declared in read_plan_sources(document).values():
            relative = declared.root
            if declared.plugin == "local-md" and relative and not Path(relative).is_absolute():
                (store / relative).mkdir(parents=True, exist_ok=True)
        patched.setenv(follow_up_variables.ONEFOLLOWUP_STORE, str(store))
        yield


@pytest.fixture(scope="session", autouse=True)
def _isolated_plan_store_cache(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Hold every plan-store cache this process and its children reach under pytest's base.

    `tests/plan_store_cache.py` is the rule; this is where it is switched on. Session scope
    and by mutating the environment, for the reason the plan-store roots above give.
    """
    host = plan_store_cache.host_cache_home(os.environ)
    with pytest.MonkeyPatch.context() as patched:
        for variable, directory in plan_store_cache.KEPT.items():
            if host is not None and not os.environ.get(variable):
                patched.setenv(variable, str(host / directory))
        for key in tuple(os.environ):
            if plan_store_cache.CACHE_DIR_VARIABLE.match(key):
                patched.delenv(key)
        patched.setenv(plan_store_cache.CACHE_HOME_ENV, str(tmp_path_factory.mktemp("cache")))
        plan_store_cache.guard(tmp_path_factory.getbasetemp())
        try:
            yield
        finally:
            plan_store_cache.release()


#: The directory under the config home the plan store reads its user layer from.
PLAN_STORE_USER_LAYER = "onetaskgraph"


@pytest.fixture(scope="session", autouse=True)
def _isolated_plan_store_user_layer(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Keep the host's plan-store user layer out of every store this process starts.

    The store reads `${XDG_CONFIG_HOME:-$HOME/.config}/onetaskgraph/config.yaml` beneath
    every project document, so a host that declares sources, routes or a source's
    `visibility` there changes what each journey's fixture store accepts: a host marking
    `authoring` private refused every fixture project write for want of a public boundary
    check. The config home is also where `gh`, uv and this checkout's own host files live,
    so it is moved to a mirror of the host's — each entry linked back — with the store's
    directory alone left out. Session scope and by mutating the environment, for the
    reason the plan-store roots above give; a journey stating its own config home is
    unaffected.
    """
    host = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    mirror = tmp_path_factory.mktemp("config-home")
    if host.is_dir():
        for entry in host.iterdir():
            if entry.name != PLAN_STORE_USER_LAYER:
                (mirror / entry.name).symlink_to(entry)
    with pytest.MonkeyPatch.context() as patched, _empty_remote_sources() as remote:
        patched.setenv("XDG_CONFIG_HOME", str(mirror))
        for variable, value in remote.items():
            patched.setenv(variable, value)
        yield


class _EmptyRemoteSource(BaseHTTPRequestHandler):
    """A GitHub Projects endpoint holding no item, answering the reads a screened copy makes."""

    def do_POST(self) -> None:  # noqa: N802 - stdlib callback name
        request = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        page = {"hasNextPage": False, "endCursor": None}
        data = (
            {"search": {"nodes": [], "pageInfo": page, "issueCount": 0}}
            if "search(query:" in request
            else {
                "owner": {
                    "projectV2": {
                        "id": "PVT_empty",
                        "title": "empty",
                        "fields": {"nodes": [], "pageInfo": {"hasNextPage": False}},
                        "items": {"nodes": [], "pageInfo": page},
                    }
                }
            }
        )
        body = json.dumps({"data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@contextmanager
def _empty_remote_sources() -> Iterator[dict[str, str]]:
    """Point every committed remote source at an empty loopback board, its plugin stated.

    A copy onto a public destination asks each private source what it holds of the item
    written, whether or not a dependency names that source, so without this a journey's
    copy reads a real board. A journey serving its own board overrides this endpoint, and
    naming the plugin is what a launch's inherited source settings are kept by.
    """
    document = yaml.safe_load((REPO_ROOT / "onetaskgraph.yaml").read_text(encoding="utf-8"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), _EmptyRemoteSource)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        environment: dict[str, str] = {}
        for name, source in document["sources"].items():
            if source["plugin"] == "github-projects":
                prefix = f"ONETASKGRAPH_SOURCES__{name.upper().replace('-', '_')}__"
                environment[f"{prefix}PLUGIN"] = "github-projects"
                environment[f"{prefix}CONFIG__ENDPOINT"] = (
                    f"http://127.0.0.1:{server.server_port}/graphql"
                )
                environment[source["config"]["token_env"]] = "fixture-token"
        yield environment
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def _own_plan_store_cache(factory: pytest.TempPathFactory) -> Iterator[None]:
    """A cache home of its own under pytest's base, for as long as the fixture holds."""
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv(plan_store_cache.CACHE_HOME_ENV, str(factory.mktemp("cache")))
        yield


@pytest.fixture(scope="module", autouse=True)
def _module_plan_store_cache(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """A cache home of each module's own, for what its module-scoped fixtures start."""
    yield from _own_plan_store_cache(tmp_path_factory)


@pytest.fixture(autouse=True)
def _test_plan_store_cache(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """A cache home of each test's own.

    The loopback boards repeat their ids and change tokens from one journey to the next, so
    two journeys sharing a cache home could be served each other's entries.
    """
    yield from _own_plan_store_cache(tmp_path_factory)


@pytest.fixture(scope="session", autouse=True)
def _hand_written_fixture_plans() -> Iterator[None]:
    """Load this suite's hand-written fixture plans without `require_rendered`.

    Every launch reads `require_rendered` from its launch config, and every `plan check`
    `scripts/onepipeline.sh` runs names `--require-rendered false` for a spikes project —
    one whose own record carries the store's provenance naming this checkout's
    `templates/planning/spikes.md.j2` — and `--require-rendered true` for every other,
    unless the caller named the flag or exported the engine's own variable beneath it.
    Almost every journey here launches or checks a plan whose tasks it wrote by hand, about
    something other than how a task is rendered. So the variable is exported `false` for the
    session — the one place anything exports it — and the journeys about rendering, and the
    planning journeys that create or check a spikes project, remove it from the environment
    they run in, which is what makes them prove the wrapper's per-project answer rather than
    this. Session scope and by mutating the environment, for the reason the plan-store roots
    above give.
    """
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("ONEPIPELINE_REQUIRE_RENDERED", "false")
        yield


@pytest.fixture(scope="session", autouse=True)
def _isolate_dispatch_history() -> Iterator[None]:
    """Keep an enclosing dispatch's oneharness history settings out of this suite.

    Inherited, every `oneharness run` a journey spends — each with only the provider's
    stand-in behind it — records into the dispatch's own history directory, a host-wide
    one the live dispatches write to, and appends to that dispatch's pointer file. Each
    turn then queues on that directory's index lock: one `just check-plan` journey took
    53 s inheriting them and 3 s without. History is off unless something turns it on,
    so dropping them is the environment a developer's own run of this suite has; a
    journey whose subject is history states its own.

    Session scope and by mutating the environment, for the reason the plan-store roots
    above give: the launches that spend turns are set up in module-scoped fixtures.
    """
    with pytest.MonkeyPatch.context() as patched:
        for key in tuple(os.environ):
            if key.startswith(DISPATCH_HISTORY_ENV_PREFIX):
                patched.delenv(key)
        yield


@pytest.fixture(scope="session", autouse=True)
def _user_words_history(
    _isolate_dispatch_history: None, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[None]:
    """One empty history store for the suite, in place of this host's own.

    The engine checks a plan description's `onepipeline.user_words` claim against the named
    session's user turns in oneharness's history, and with no `ONEHARNESS_HISTORY_DIR` it
    would read this host's own store. So the session exports a store of its own, which
    starts empty: `plan_words.claim` has its words said into it the first time a plan
    claims them, and a journey whose subject is the history names a store of its own.
    Session scope and by mutating the environment, for the reason the plan-store roots
    above give.
    """
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("ONEHARNESS_HISTORY_DIR", str(tmp_path_factory.mktemp("user-words-history")))
        yield


@pytest.fixture(scope="module", autouse=True)
def _real_plan_store_roots(request: pytest.FixtureRequest) -> Iterator[None]:
    """Hand back the roots this checkout configures to a module whose subject they are.

    A journey that asks what *this checkout* resolves a source to — what a launch helper
    composes, what a dispatch is then handed — is measuring the resolution itself, and a
    root already in the environment is kept by those helpers by design. Isolating such a
    module would leave it comparing one stated value against itself, green whether or not
    anything resolved anything.

    The marker names the sources it wants back and says why, because an opt-out with no
    stated reason is indistinguishable from one added to make a failure go away.
    """
    marker = request.node.get_closest_marker(REAL_PLAN_STORE_ROOTS_MARKER)
    if marker is None:
        yield
        return
    variables = _plan_store_root_variables()
    named = [str(source) for source in marker.args]
    unknown = sorted(set(named) - set(variables))
    reason = marker.kwargs.get("reason")
    if not named or unknown or not isinstance(reason, str) or not reason.strip():
        pytest.fail(
            f"@pytest.mark.{REAL_PLAN_STORE_ROOTS_MARKER} names "
            f"{named or 'no source'}{f' (unknown: {unknown})' if unknown else ''} with "
            f"reason={reason!r}; it takes one or more of {sorted(variables)} and a "
            "reason naming what this module exercises that a temporary root would defeat"
        )
    with pytest.MonkeyPatch.context() as patched:
        for source in named:
            patched.delenv(variables[source], raising=False)
        yield


@pytest.fixture(autouse=True)
def _isolate_gate_comparison_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the enclosing dispatch's comparison base out of the suite's own pushes.

    The publication path exports one comparison identity to every process judging a
    change, so this suite run inside a dispatch inherits `ONEVCS_COMPARISON_BASE` from
    the branch it is proving. Git hands a `pre-push` hook the whole environment, so a
    test push that deliberately carries no publication base would silently arrive
    carrying the outer branch's.
    """
    for key in tuple(os.environ):
        if key.startswith(COMPARISON_ENV_PREFIXES):
            monkeypatch.delenv(key)


@pytest.fixture(autouse=True)
def _isolate_checks_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the engine's own checks wait out of the suite, whichever process runs it.

    A dispatch and a publishing push may each export `ONEVCS_CHECKS_TIMEOUT_SECONDS`, and
    `onevcs rules check` reports that value over a rule's own, so a journey reading what a
    tracked rule resolves to would be reading its caller's setting instead.
    """
    monkeypatch.delenv("ONEVCS_CHECKS_TIMEOUT_SECONDS", raising=False)


@pytest.fixture(autouse=True)
def _isolate_dispatch_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep an enclosing dispatch's per-side choice — by any of its names — out of this suite.

    A dispatch launched against a chosen harness or model exports that choice to
    everything it runs, including the worker's own gate, which is this suite. The
    journeys that assert what a side selects would then be reading the outer run's
    choice instead of their own.
    """
    for key in DISPATCH_SELECTION_ENV:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(scope="session", autouse=True)
def _isolate_launcher_ownership_for_the_session() -> Iterator[None]:
    """The same isolation for the whole session, so it reaches every fixture too.

    A module- or session-scoped fixture is set up before any test's own fixtures, so a
    landing one runs — `tests/unfinished/test_unfinished_e2e.py`'s `world` is one — went to
    the enclosing manager's runs root under that manager's session, whatever the
    test-scoped fixture below then removed.
    """
    with pytest.MonkeyPatch.context() as patch:
        for key in OWNERSHIP_ENV:
            patch.delenv(key, raising=False)
        yield


@pytest.fixture(autouse=True)
def _isolate_launcher_ownership(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep an enclosing manager's identity and runs root out of everything a test runs.

    A manager landing — `just publish-branch`, `just repo-recover`, `just integrate` — is
    registered as supervised work of whichever session the environment names, in the runs
    root it names; run from a suite inside a dispatch, that was the dispatching manager's
    session on the host's real runs root.
    """
    for key in OWNERSHIP_ENV:
        monkeypatch.delenv(key, raising=False)


def git(*args: str, cwd: str | Path | None = None, env: Mapping[str, str] | None = None) -> str:
    """Run a real git command in a test, failing loudly; return stdout.

    ``env`` is laid over the process environment rather than replacing it: what a caller
    has to add is one name — the fake `ssh` a hosted scratch identity's origin is served
    through — and a git run with nothing else of the environment would find no `HOME`,
    no `PATH`, and no committer.
    """
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd is not None else None,
        env=None if env is None else {**os.environ, **env},
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr or proc.stdout}")
    return proc.stdout


@pytest.fixture(autouse=True)
def _no_nx_daemon(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a test's own Nx invocations from leaving a background daemon behind.

    Nx's daemon deliberately outlives the command that starts it, so a test shelling
    out to a `just` recipe that reaches Nx leaves one running per session. It buys a
    test nothing — the computation cache is on disk either way — and the developer
    loop that does want one runs outside this process.
    """
    monkeypatch.setenv("NX_DAEMON", "false")


def _outside_the_code_key(file: object, globs: list[str]) -> str | None:
    """Return the repository-relative path ``file`` names when `unitWorkspace` omits it.

    Only this checkout's own content counts. A throwaway copy of the tree — which is
    what every workspace journey reads — lives outside `REPO_ROOT` and is not the
    tree any cache key here describes.
    """
    if not isinstance(file, str | os.PathLike):
        return None
    try:
        named = os.fspath(file)
    except TypeError:
        return None
    if isinstance(named, bytes):
        named = named.decode("utf-8", "replace")
    # Every open in the suite passes through here, so decide on a substring before
    # paying for a syscall. The unit key drops exactly two things: this repository's
    # prose, and the journey modules the projects under `tests/e2e/` own.
    if not (named.endswith(".md") or DOCUMENTATION_DIRECTORY in named or E2E_ROOT in named):
        return None
    relative = repository_relative(named)
    if relative is None or covers(globs, relative):
        return None
    return relative


def _outside_a_key(file: object, globs: list[str]) -> str | None:
    """The repository path ``file`` names when no glob in ``globs`` covers it.

    `None` for anything a cache key has no business describing: a value that is not a
    path at all, one outside this checkout, and one under a directory Nx never hashes.
    """
    if not isinstance(file, str | os.PathLike):
        return None
    try:
        named = os.fspath(file)
    except TypeError:
        return None
    relative = repository_relative(named)
    if relative is None or relative.split("/", 1)[0] in UNHASHED_DIRECTORIES:
        return None
    return None if covers(globs, relative) else relative


@pytest.fixture(autouse=True)
def _code_key_reads_are_declared(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hold a test to the cache key its tier is memoized on.

    `orchestrator:test` is keyed on less than the workspace — without prose or the
    journeys — so that editing what it cannot read stops charging for a suite that would
    return the same verdict. That key is only sound while the tests it
    covers genuinely ignore what it drops, and "genuinely"
    cannot be a reviewer's recollection: a test that quietly starts asserting on
    `AGENTS.md` would replay a green verdict for a tree whose tests would have failed.

    So the declaration is enforced where it is made. An undeclared test that opens
    what the key drops fails here and is told where it belongs instead — a drift gate in
    the subject project under `tests/` whose key names the documents it reads, anything
    else in the whole-workspace tier — which is the direction this decision has to fail
    in. A read from inside
    a child process is out of reach — but a journey that hands a real tool the whole
    tree copies it first, and copying is itself a read.

    `reads_checkouts` moves a test to the *uncached* `test-checkouts` tier instead, so
    there is no memoized verdict for a dropped input to make stale — but that tier still
    declares the tracked files of this checkout its tests read, and the test is held to
    that declaration here rather than to this one. Demanding `reads_docs` beside it
    would put the same test back into a whole-workspace tier that memoizes a verdict
    depending on another repository's checkout — which is the false green the checkout
    guard below exists to prevent. A test reconciling this repository's prose against an
    engine's own source needs exactly one of these markers, and it is that one.
    """
    if request.node.get_closest_marker(READS_DOCS_MARKER) is not None:
        return
    # A test of a directory-owned project is keyed on that project's own input rather
    # than on this one; the guard below this one is what holds it to that key.
    if _owned_project(request) is not None:
        return
    root = MARKER_TIER_ROOT
    if request.node.get_closest_marker(READS_CHECKOUTS_MARKER) is not None:
        _hold_to_target(request, monkeypatch, root, CHECKOUT_SCOPED)
        return
    # Resolved before the wrapper is installed: reading the declaration through the
    # guard that consults it is a loop waiting for its first prose-shaped path.
    globs = target_input_globs(root, CODE_SCOPED)
    # The unit key drops only what the substring test in `_outside_the_code_key` names.
    outside = _outside_the_code_key
    key = UNIT_WORKSPACE
    project = project_declaration(root)["name"]
    opener = builtins.open

    # `Any` throughout because this stands in for `open` itself: its signature is a
    # stack of overloads whose return type is chosen by the `mode` and `buffering`
    # arguments, and every caller in the suite must keep the type it already had.
    # Restating those overloads here would narrow real call sites to satisfy a
    # wrapper that only inspects the first argument and forwards the rest untouched.
    def guarded(file: Any, *args: Any, **kwargs: Any) -> Any:
        uncovered = outside(file, globs)
        if uncovered is not None:
            raise AssertionError(
                f"{request.node.name} reads {uncovered}, which {project}:{CODE_SCOPED}'s "
                "key does not cover; move a drift gate into the subject project under "
                "tests/ whose key names what it reads (tests/nx_inputs.py's "
                f"DRIFT_GATE_PROJECTS), mark anything else @pytest.mark.{READS_DOCS_MARKER} "
                f"so it runs in the whole-workspace tier, or add the path to {key} in "
                f"{root}/project.json when the tier is meant to be keyed on it"
            )
        return opener(file, *args, **kwargs)

    # `pathlib` reaches the same function through the `io` module rather than
    # `builtins`, so a guard on one alone would miss every `Path.read_text`.
    monkeypatch.setattr(builtins, "open", guarded)
    monkeypatch.setattr(io, "open", guarded)


def _owned_directory(request: pytest.FixtureRequest) -> str | None:
    """The directory of the project this test belongs to, or `None` for a marker tier."""
    module = repository_relative(request.node.path)
    if module is None:
        return None
    # The deepest directory holding the module: `tests/e2e/` is a project of its own and the
    # journey families are projects nested inside it.
    owning = [directory for directory in OWNED_PROJECTS if module.startswith(f"{directory}/")]
    return max(owning, key=len, default=None)


def _owned_project(request: pytest.FixtureRequest) -> OwnedProject | None:
    """The directory-owned project this test belongs to, or `None` for a marker tier."""
    directory = _owned_directory(request)
    return None if directory is None else OWNED_PROJECTS[directory]


@pytest.fixture(autouse=True)
def _owned_project_reads_are_declared(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hold a directory-owned project to the key its verdict is memoized on.

    Those projects exist because their journeys cost what a host tool costs — the
    installed engine, the `just` recipes, a real launch, a real `oneharness run` — and
    are answered by a much narrower set of files than the workspace: this repository's
    configuration, personas, scripts and modules, and not its prose. A narrower claim
    needs the same enforcement the recipe tier gets, for the same reason: a read outside
    the key is a file that can change that project's answer without changing its hash.

    The routing is by directory rather than by marker, which is the whole point of the
    project — so a file added there is held to its key by being there, with nothing to
    declare and nothing that can be forgotten. The one exception is a journey that
    builds a **copy** of this checkout: copying is itself a read of everything git
    tracks, so those carry `reads_docs` and are collected by their project's *own*
    whole-workspace target instead, where that is exactly what their verdict depends
    on. The marker moves such a journey between one project's two keys rather than out
    of the project, so its cost stays charged to the code `nx affected` selects it for —
    which is why it is honoured only where that second target exists. Where it does not,
    a prose read is a read outside the project's only key and fails here.
    """
    directory = _owned_directory(request)
    if directory is None:
        return
    owned = OWNED_PROJECTS[directory]
    # llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] A journey that copies this
    # checkout shares its module with tests that do not, so the marker routes it between its own
    # project's two keys — the whole-workspace `test-docs` the copy reads and the narrow `test` —
    # rather than to another project; this is that routing's one enforcement site.
    if owned.docs_tier and request.node.get_closest_marker(READS_DOCS_MARKER):
        return
    # llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]
    # A test reading another repository's checkout runs in its project's `test-checkouts`
    # target where the project declares one. That target is uncached, so there is no
    # memoized verdict for a read outside a key to make stale, but it still declares what
    # its tests read of this checkout, and the test is held to that declaration. Where the
    # project declares none, the test runs in its cached `test` target and is held to that
    # key like any other.
    if (
        request.node.get_closest_marker(READS_CHECKOUTS_MARKER) is not None
        and CHECKOUT_SCOPED in project_declaration(directory)["targets"]
    ):
        _hold_to_target(request, monkeypatch, directory, CHECKOUT_SCOPED)
        return
    # The whole key, through the project graph: the project's own named input and the
    # `testSupport` of every unit it depends on, exactly as Nx hashes the target.
    target = owned.target
    globs = target_input_globs(directory, target)
    opener = builtins.open

    # `Any` for the same reason the two guards around it use it: this stands in for
    # `open` itself, whose return type is chosen by arguments this forwards untouched.
    def guarded(file: Any, *args: Any, **kwargs: Any) -> Any:
        uncovered = _outside_a_key(file, globs)
        if uncovered is not None:
            raise AssertionError(
                f"{request.node.name} reads {uncovered}, which {directory}:{target}'s key "
                "does not "
                f"cover; add the path to {owned.key} in {directory}/project.json, or depend "
                "on the test-support unit that carries it, or this project replays a "
                "verdict recorded before the file it depends on last moved"
            )
        return opener(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded)
    monkeypatch.setattr(io, "open", guarded)


def _hold_to_target(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, root: str, target: str
) -> None:
    """Fail any read of this checkout that ``root``'s ``target`` does not declare.

    For an uncached tier: no memo can go stale, but the declaration is still the one
    record of what the tier reads, so a read outside it is drift the day it is cached.
    """
    globs = target_input_globs(root, target)
    opener = builtins.open

    # `Any` for the reason the guards around it use it: this stands in for `open`, whose
    # return type is chosen by arguments it forwards untouched.
    def guarded(file: Any, *args: Any, **kwargs: Any) -> Any:
        uncovered = _outside_a_key(file, globs)
        if uncovered is not None:
            raise AssertionError(
                f"{request.node.name} reads {uncovered}, which {root}:{target}'s declared "
                f"inputs do not cover; add the path to that target's inputs in "
                f"{root}/project.json, or depend on the test-support unit that carries it"
            )
        return opener(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded)
    monkeypatch.setattr(io, "open", guarded)


@pytest.fixture(autouse=True)
def _recipe_reads_are_declared(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hold the recipe tier to the narrow key its verdict is memoized on.

    `orchestrator:test-recipes` exists because the costliest tests of the unit and
    drift-gate modules drive `just` recipes and shell scripts and read nothing else of
    this repository —
    so a commit that touches neither may replay their verdict instead of paying for
    them again. That is a much narrower claim than the code-only key makes, and a
    narrower claim needs stricter enforcement, not looser: any read outside the
    project's own recipe key, `recipeWorkspace`, is a file that can change this tier's
    answer without changing its hash.

    So the same enforcement `reads_docs` gets, against the same declaration Nx
    hashes rather than a restatement of it — a marked test that opens anything else
    in this checkout fails here, naming the path and the tier it belongs in. The
    test module itself is checked too, because a marked test in an unkeyed file
    would replay a verdict recorded before the test was written.
    """
    if request.node.get_closest_marker(READS_RECIPES_MARKER) is None:
        return
    root = MARKER_TIER_ROOT
    globs = target_input_globs(root, RECIPE_SCOPED)
    key = project_declaration(root)["targets"][RECIPE_SCOPED]["inputs"][0]
    module = repository_relative(request.node.path)
    assert module is not None and covers(globs, module), (
        f"{request.node.name} is declared @pytest.mark.{READS_RECIPES_MARKER} from {module}, "
        f"which {root}/project.json's {key} does not cover; add the module to that key "
        "or the tier replays a verdict recorded before this test existed"
    )
    opener = builtins.open

    # `Any` for the same reason the documentation guard uses it: this stands in for
    # `open` itself, whose return type is chosen by arguments this wrapper forwards
    # untouched.
    def guarded(file: Any, *args: Any, **kwargs: Any) -> Any:
        uncovered = _outside_a_key(file, globs)
        if uncovered is not None:
            raise AssertionError(
                f"{request.node.name} reads {uncovered}, which the recipe test key "
                f"does not cover; drop @pytest.mark.{READS_RECIPES_MARKER} so it runs "
                "in a tier keyed on that path"
            )
        return opener(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded)
    monkeypatch.setattr(io, "open", guarded)


def _registered_checkout_roots() -> tuple[str, ...]:
    """Every directory this host's registry says another repository is checked out in.

    Resolved from the same registry the guards that reconcile against those checkouts
    read, so the tier boundary and the tests it routes cannot disagree about which
    directories are outside this workspace. This checkout is excluded: the registry holds
    `ai-orchestrator` too, and reading *this* tree is what the keys already describe.
    """
    return tuple(
        sorted(
            f"{path}{os.sep}" for path in registered_checkout_paths() if str(path) != str(REPO_ROOT)
        )
    )


#: Resolved once: the guard consults it on every open in the suite.
CHECKOUT_ROOTS = _registered_checkout_roots()


@pytest.fixture(autouse=True)
def _checkout_reads_are_declared(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hold a test that reads another repository's checkout to the uncached tier.

    Every memoized tier here is keyed on this workspace, and a registered checkout is
    not in it — no `nx.json` glob could name one. So a test that reads one and is
    memoized anyway records a verdict about a repository that goes on changing
    afterwards, and replays it as though it still held. That is the same false green
    the two guards above prevent, from the one direction they cannot see: the path is
    outside the repository entirely, so `repository_relative` returns nothing for it.

    The uncached tier is where such a test belongs, and the marker is what puts it
    there — so an undeclared read fails here, naming the checkout and the marker.
    """
    if request.node.get_closest_marker(READS_CHECKOUTS_MARKER) is not None:
        return
    opener = builtins.open

    # `Any` for the reason the guards above use it: this stands in for `open`, whose
    # return type is chosen by arguments it forwards untouched.
    def guarded(file: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(file, str | os.PathLike):
            named = os.fspath(file)
            if isinstance(named, bytes):
                named = named.decode("utf-8", "replace")
            if named.startswith(CHECKOUT_ROOTS):
                raise AssertionError(
                    f"{request.node.name} reads {named}, a registered checkout of another "
                    f"repository; no cache key covers it, so mark the test "
                    f"@pytest.mark.{READS_CHECKOUTS_MARKER} to run it in the uncached tier"
                )
        return opener(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded)
    monkeypatch.setattr(io, "open", guarded)


@pytest.fixture(autouse=True)
def _git_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give git a committer identity via env so test commits never depend on ~/.gitconfig."""
    for key, val in {
        "GIT_AUTHOR_NAME": "ai-orchestrator-test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "ai-orchestrator-test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }.items():
        monkeypatch.setenv(key, val)


@pytest.fixture
def bare_origin(tmp_path: Path) -> Callable[..., Path]:
    """Return a factory that seeds a bare git 'origin' (a real remote, no network).

    The bare repo has one commit on ``main`` plus any extra ``files`` (relpath →
    content). A bare remote accepts pushes to any branch.
    """
    counter = {"n": 0}

    def _make(files: dict[str, str] | None = None, *, branch: str = "main") -> Path:
        counter["n"] += 1
        seed = tmp_path / f"seed-{counter['n']}"
        git("init", "-b", branch, str(seed))
        (seed / "README.md").write_text("seed\n", encoding="utf-8")
        for rel, content in (files or {}).items():
            p = seed / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        git("add", "-A", cwd=seed)
        git("commit", "-m", "init", cwd=seed)
        bare = tmp_path / f"origin-{counter['n']}.git"
        git("clone", "--bare", str(seed), str(bare))
        return bare

    return _make


@pytest.fixture(scope="session")
def adopted_onejudge_version() -> str:
    """Read and validate the repository's exact onejudge version declaration."""
    adopted = (REPO_ROOT / "config" / "onejudge.version").read_text(encoding="utf-8").strip()
    if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", adopted) is None:
        pytest.fail(f"config/onejudge.version must contain one semantic version, got {adopted!r}")
    return adopted


@pytest.fixture(scope="session")
def adopted_oneharness_version() -> str:
    """Read and validate the repository's exact oneharness version declaration."""
    adopted = (REPO_ROOT / "config" / "oneharness.version").read_text(encoding="utf-8").strip()
    if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", adopted) is None:
        pytest.fail(f"config/oneharness.version must contain one semantic version, got {adopted!r}")
    return adopted


@pytest.fixture(scope="session")
def oneharness_bin(adopted_oneharness_version: str) -> str:
    """Resolve the worktree-local oneharness and require the exact adopted release."""
    found = REPO_ROOT / ".venv" / "bin" / "oneharness"
    if not found.is_file():
        pytest.fail(f"worktree-local oneharness missing at {found} — run 'just bootstrap'")
    try:
        distribution_version = importlib.metadata.version("oneharness-cli")
    except importlib.metadata.PackageNotFoundError:
        pytest.fail("oneharness-cli is not installed in the project environment")
    if distribution_version != adopted_oneharness_version:
        pytest.fail(
            "wrong worktree-local oneharness-cli distribution: "
            f"expected {adopted_oneharness_version!r}, got {distribution_version!r}"
        )
    version = subprocess.run([found, "--version"], text=True, capture_output=True, check=False)
    actual_version = version.stdout.strip().removeprefix("oneharness ")
    if version.returncode != 0 or actual_version != adopted_oneharness_version:
        actual = version.stdout.strip() or version.stderr.strip() or "<no version output>"
        pytest.fail(
            f"wrong oneharness on PATH: expected {adopted_oneharness_version!r}, "
            f"got {actual!r} from {found} — run 'just bootstrap'"
        )
    return str(found)


@pytest.fixture(scope="session")
def oneagentgraph_bin() -> str:
    """Resolve the worktree-local oneagentgraph and require the exact adopted release.

    That the pin, `pyproject.toml`, the lockfile, and this binary all agree is
    `tests/release_pins/test_published_tools.py`'s subject; this only refuses to hand a journey the
    wrong binary, the same way `oneharness_bin` does.
    """
    adopted = (REPO_ROOT / "config" / "oneagentgraph.version").read_text(encoding="utf-8").strip()
    found = REPO_ROOT / ".venv" / "bin" / "oneagentgraph"
    if not found.is_file():
        pytest.fail(f"worktree-local oneagentgraph missing at {found} — run 'just bootstrap'")
    version = subprocess.run([found, "--version"], text=True, capture_output=True, check=False)
    reported = version.stdout.strip().removeprefix("oneagentgraph ")
    if version.returncode != 0 or reported != adopted:
        actual = version.stdout.strip() or version.stderr.strip() or "<no version output>"
        pytest.fail(
            f"wrong oneagentgraph on PATH: expected {adopted!r}, got {actual!r} from "
            f"{found} — run 'just bootstrap'"
        )
    return str(found)
