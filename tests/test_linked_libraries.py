"""What the adopted `onepipeline` release *links*, as opposed to what this host installs.

`onepipeline` links `oneagentgraph`, `onevcs`, and `onejudge` as Rust libraries, so a
dispatch runs the copy that release resolved — never the CLI `config/<tool>.version`
pins. That distinction has produced a wrong diagnosis here twice: once for `onevcs`,
where widening a `Cargo.toml` requirement was mistaken for the fix, and once for
`oneagentgraph`, where `config/oneagentgraph.version` read 0.3.3 for a release cycle
while every dispatched run came out with no transcript in it because the engine linked
0.3.0.

Both times the missing thing was a source. There is one, published with the release
and installed alongside it: the npm platform package `bun.lock` installs for this host's
platform — `onepipeline-cli-linux-x64` here — ships a CycloneDX SBOM under its `sboms/`,
declaring one version per linked crate, and the read API's platform package does the
same. Reading it needs no network, no clone of the engine, and no `Cargo.lock` — so the
claims this repository's prose makes about the linked versions are reconciled here
rather than mirrored by hand. Nothing here fetches or generates an SBOM: a platform
package without exactly one is a producer gap, and the failure names the package.
"""

from __future__ import annotations

import importlib.metadata
import json
import re
import urllib.error
import urllib.request
import warnings
from pathlib import Path
from typing import NamedTuple

import pytest
from linked_divergences import DECLARED_DIVERGENCES, ONEFOLLOWUP_PLAN_STORE, Divergence
from llmlint_install import LLMLINT_DISTRIBUTION, host_tool_dir, installed_llmlint

from orchestrator import npm_installs
from orchestrator.root import REPO_ROOT

#: The npm package whose platform package's SBOM answers the question. It is the same
#: package `tests/published_tools.py` pins and `scripts/session-setup.sh` verifies; this
#: module reads what it *contains* rather than which version it is.
ENGINE_DISTRIBUTION = "onepipeline-cli"
#: Where a platform package puts its one SBOM.
SBOM_DIRECTORY = "sboms"
#: Where `bun.lock` installs this checkout's npm packages.
NODE_MODULES = REPO_ROOT / "node_modules"


def platform_package(package: str) -> str:
    """The platform package of `package` npm installs for this host's platform."""
    return npm_installs.platform_binary(package).parent.parent.name


def npm_sbom(package: str, node_modules: Path = NODE_MODULES) -> Path:
    """The one CycloneDX SBOM `package`'s installed platform package ships under `sboms/`.

    A platform package without exactly one is a gap in what the producer published, and
    the failure names the package rather than reading another source in its place.
    """
    installed = platform_package(package)
    directory = node_modules / installed / SBOM_DIRECTORY
    found = sorted(entry.name for entry in directory.iterdir()) if directory.is_dir() else []
    assert len(found) == 1, (
        f"{installed}, the platform package {package} installs here, must ship exactly one "
        f"SBOM under {directory} for what it links to be read from; found {found}. Run "
        "'just bootstrap' if it is not installed, or surface the gap to its producer"
    )
    return directory / found[0]


def npm_installed_version(package: str) -> str:
    """The release of `package` `bun.lock` installed into this checkout."""
    manifest = NODE_MODULES / package / "package.json"
    assert manifest.is_file(), f"{package} is not installed at {manifest}; run 'just bootstrap'"
    return str(json.loads(manifest.read_text(encoding="utf-8"))["version"])


class Release(NamedTuple):
    """One crate release, ordered so a floor can be stated as a comparison.

    A named type rather than a bare tuple because both sides of that comparison are
    read from somewhere else — one from the engine's SBOM, one declared here —
    and a positional triple gives a reader nothing to check the pairing against.
    """

    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, declared: str, source: str = f"{ENGINE_DISTRIBUTION}'s SBOM") -> Release:
        """Read a release from `source`, rejecting anything that is not one.

        `source` is named by the caller because this model is shared: the SBOM is
        where the versions this module orders come from, and a `config/*.version` pin
        is where another gate's come from. A failure that named the wrong one would
        send a reader to a file that is not the one carrying the bad value.
        """
        parts = declared.split(".")
        assert len(parts) == 3 and all(part.isdigit() for part in parts), (
            f"{source} declares the version {declared!r}, which is not one this gate "
            "can order against a floor"
        )
        return cls(*(int(part) for part in parts))

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


#: The oneagentgraph release that added the session-conversation producer: the
#: `session` label on a member's turn envelopes and the `oneharness-session` event
#: carrying the pointer to that turn's retained transcript. Below it the DAG
#: Observatory's transcript route renders and finds nothing behind it — silently, which
#: is why this floor is asserted rather than left to a reader noticing an empty surface.
PRODUCER_FLOOR = Release(0, 3, 3)


#: Full-file binary and Git LFS export: https://github.com/nickderobertis/onevcs/pull/608,
#: commit 31331c902549bd97cc20c1d35df3d8f2901bda20; source symbol
#: `validate_accepted_opaque` in crates/onevcs/src/export.rs at v0.60.0.
FULL_FILE_EXPORT_ONEVCS_FLOOR = Release(0, 60, 0)


#: The oneagentgraph release that stopped publishing an *outline* of a turn and
#: started publishing the turn: the `turn-message` kind, a turn's opening and the
#: instruction it answers, the observation that answered a tool call and the id
#: joining the two, and a `turn-completed` closing one turn on that turn's own
#: account. Beneath it a run records that a turn happened and almost nothing of what
#: was in it — so the Observatory renders a transcript with no tool results in it and
#: reports a cost of "Not reported", both of which read as a quiet run rather than as
#: a missing producer. Asserted for the same reason the floor above is: nothing else
#: on this host would say.
TURN_CONTENT_FLOOR = Release(0, 3, 6)


#: The onevcs release that removed the **gate**: the tier that library ran itself in a
#: publication's own clone, before it would push. Below it a `gate:` on a rule is not
#: only accepted but *executed*, so a host whose rules file has been migrated to schema
#: 3 does not merely lose a deprecation warning — its rules file stops loading at all
#: (`default: missing field `gate``), and a host that has not migrated silently returns
#: to running a verifier beside the real one and throwing its answer away.
#:
#: Asserted as a floor rather than left to the pin reconciliation below, because the two
#: fail differently and only this one is about a *dispatch*. `config/onevcs.version` is
#: the CLI the manager verbs run; what a dispatched node publishes through is this
#: linked copy, and a bump to `config/onepipeline.version` that resolved an older onevcs
#: would put the gate back into every dispatch while every version file on the host
#: still read 0.11.2.
GATE_FREE_FLOOR = Release(0, 11, 0)


#: The onevcs release that let a session open its own change request **as a draft it
#: holds**, describe it after it exists, and lift the draft as a verb —
#: https://github.com/nickderobertis/onevcs/pull/138, cut as 0.21.0. Below it a
#: lifecycle worker granted `templates/dispatch-appendix.md`'s early-publication carve-out
#: has no `onevcs publish "$ONEVCS_SESSION" --draft` to run: the linked copy is what a
#: dispatch publishes through, and a `--draft` it does not know is refused by the verb
#: while every version file on this host reads current. What the floor buys is that the
#: carve-out the appendix grants, the criteria `just check-plan` admits under it, and the
#: drafter that finishes a worker's description are all about a verb the worker's own
#: dispatch can reach — and that a bump to `config/onepipeline.version` resolving an
#: older onevcs fails here rather than at a worker's first `publish --draft`.
SESSION_DRAFT_FLOOR = Release(0, 21, 0)
#: The oneharness-core release that runs a controlled codex turn under its candidate's
#: own model — https://github.com/nickderobertis/oneharness/pull/1284, cut as
#: `oneharness-core` 0.13.0 — and refuses one the server would run elsewhere. Below it
#: the control path was handed the run-level model alone, so a side's
#: `[harness.codex].model` reached the record and never `thread/start`, and codex ran
#: the default its own config named: on this host Astra at roughly ten times the weekly
#: quota per token, recorded as Sol throughout. Every codex-first supervisory side here
#: takes `--control`, so what this floor buys is a dispatched codex turn under
#: `--control` running the model its side's config names, the server's own answer
#: recorded beside it as `observed_model`, and a `model_mismatch` refusal — falling
#: through a chain as `model-mismatch`, before any token is spent — in place of a
#: silent substitution.
#:
#: Held on the *linked* core rather than on `config/oneharness.version`, because that
#: pin is the CLI the wrapper scripts and the smoke spawn, and a dispatched member's
#: turn goes through the core its engine links — a bump to `config/onepipeline.version`
#: that resolved an older core would put every supervisory side back on the misrouted
#: path while every version file on the host read current.
CONTROL_MODEL_CORE_FLOOR = Release(0, 13, 0)


#: The four sibling releases carrying the root-causes plan's linked-library work, each
#: established by reading that library's own source at the release rather than by the
#: number: the change request, the commit it landed as, and the symbol the source
#: carries from that release on. A floor is what holds the adoption from regressing
#: while every pin still reads current — the reading is what put the floor here.
#:
#: onevcs https://github.com/nickderobertis/onevcs/pull/136 (`8cb92450`), first cut as
#: 0.20.0: `store::VERSION` is 6 and `INFERRED_KEYS` drops `workflow` and `repo_type`,
#: `integrate::run` refuses on the resolved `MergePolicy` rather than on either, and
#: `host::RemoteHost::required_checks_on` reads an identity's required checks off the
#: host for `repos --audit-gates`.
POLICY_GATED_ONEVCS_FLOOR = Release(0, 20, 0)
#: oneagentgraph https://github.com/nickderobertis/oneagentgraph/pull/95 (`ba636b5b`),
#: first cut as 0.3.16: `event::Origin` — `task`, `supervisor`, `delivered` — and
#: `judge::opening_origin`, which stamps a worker turn's opening with it.
TURN_PROVENANCE_FLOOR = Release(0, 3, 16)
#: onejudge https://github.com/nickderobertis/onejudge/pull/74 (`464abaed`), first cut
#: as 0.8.0: `provider::SUPERVISOR_REASK_LIMIT` and `SupervisorOutcome::Unparseable`,
#: which re-ask a supervisor whose answer nothing could act on instead of failing the
#: member on it.
SUPERVISOR_REASK_FLOOR = Release(0, 8, 0)
#: onejudge https://github.com/nickderobertis/onejudge/pull/80 (`eacb4cf9`), first cut as
#: 0.9.0, and https://github.com/nickderobertis/onejudge/pull/82 (`12ed44a5`), cut as
#: 0.10.0: `JudgePanel` behind `judges:`, with `judge:` its one-element shorthand;
#: `LlmlintProvider` behind a judge entry's `kind: llmlint`; and `JudgedTurn` /
#: `JudgeDecision` on the report's `judge_decisions`.
JUDGE_PANEL_FLOOR = Release(0, 10, 0)
#: oneharness https://github.com/nickderobertis/oneharness/pull/1286 (`66e868f5`), cut
#: as `oneharness-core` 0.13.1 and `oneharness-cli` 0.12.1: `fallback.rs` decides what
#: an unclassified failure stops and `report::FallbackReport::stopped_without_work`
#: attributes it, so a chain that stopped on a candidate with nothing to show for
#: itself is told apart from one that stopped after work.
CHAIN_CLASSIFICATION_CORE_FLOOR = Release(0, 13, 1)
#: oneharness https://github.com/nickderobertis/oneharness/issues/1290, first linked by
#: onepipeline in #314 and driven through its real dispatch graph in #319: a Claude
#: `Not logged in` refusal is an authentication failure, not a rate limit. This is the
#: operator-facing distinction between authenticating the named configuration directory
#: and waiting for quota that was never exhausted. The installed-engine journey in
#: `tests/e2e/launch_monitor_observer/test_claude_identity_routing_e2e.py` drives the linked
#: classifier through a single-sided node graph and holds the host-visible verdict to that
#: distinction.
CLAUDE_LOGIN_CLASSIFICATION_CORE_FLOOR = Release(0, 13, 2)
#: The accepted-follow-ups plan's linked onevcs work, read at the tag of each release:
#: https://github.com/nickderobertis/onevcs/pull/292 (`c2747424`), first cut as 0.40.0,
#: adds `session::Holding::PublicationRunning`, the `held_by` a running out-of-band
#: publication puts on its branch with no session token;
#: https://github.com/nickderobertis/onevcs/pull/294 (`98ff92c`), cut as 0.40.1, has
#: `sweep` release a finished publication's workspace and stop its processes; and
#: https://github.com/nickderobertis/onevcs/pull/296 (`7409671`), cut as 0.40.2, resumes
#: an already verified open change at its hosted checks (`home::verified_dir`).
HELD_PUBLICATION_ONEVCS_FLOOR = Release(0, 40, 2)
#: oneharness https://github.com/nickderobertis/oneharness/pull/1412 (`4882062e`), first
#: cut as `oneharness-core` 0.24.1 and `oneharness-cli` 0.21.2: a Claude tool result
#: marked an error normalizes to `ToolCallStatus::Failed`, and the text stream draws one
#: `✗ <tool>  failed` line for it.
FAILED_TOOL_CALL_CORE_FLOOR = Release(0, 24, 1)
#: oneharness#1457 first shipped in core 0.26.0 (CLI 0.23.0): Codex launches with
#: plugins off unless the configuration opts in. Both the engine's linked core and the
#: CLI wheel's core need this floor to cover both launch roads; their recorded argv is
#: proved in `tests/e2e/launch_monitor_observer/test_codex_plugins_off_e2e.py`.
PLUGINS_OFF_CORE_FLOOR = Release(0, 26, 0)
#: oneharness https://github.com/nickderobertis/oneharness/pull/1467 (`e3d8cc3`), first cut
#: as `oneharness-core` 0.28.0 (CLI 0.25.3): concurrent Codex dispatches of one
#: configuration share one pooled app-server, each thread carrying its own dispatch's
#: environment, and Codex launches reuse oneharness's shared model catalog with
#: analytics off. Below it every Codex dispatch starts a server of its own. Held on the
#: engine's linked core and the CLI wheel's core alike, because those are the two launch
#: roads; `tests/e2e/launch_monitor_observer/test_codex_shared_app_server_e2e.py` drives
#: the CLI road under this repository's worker config.
SHARED_APP_SERVER_CORE_FLOOR = Release(0, 28, 0)
#: onevcs https://github.com/nickderobertis/onevcs/pull/579 (`c350858`), first cut as
#: 0.57.4 and linked by onepipeline https://github.com/nickderobertis/onepipeline/pull/1301
#: (`f07b3a2`), first cut as 0.96.0 and adopted here as 0.96.1: the publication screen,
#: `crates/onevcs/src/boundary/screen.rs`, no longer reads a commit's removal side, so a
#: removed line, a deleted path and a merge's removal against either parent never refuse,
#: while every addition — text a branch adds and later removes included — still does.
#: Below it a branch that merged a base which had scrubbed a private name is refused as "a
#: removal its public destination does not already carry".
#: `tests/e2e/publish_and_landing/test_publish_boundary_removals_e2e.py` drives it through
#: `just publish-branch`. Held on the linked copy because every dispatched publication,
#: and every manager landing verb, publishes through it.
REMOVALS_PASS_ONEVCS_FLOOR = Release(0, 57, 4)
#: oneagentgraph https://github.com/nickderobertis/oneagentgraph/pull/259 (`3ce1da7`), first
#: cut as 0.10.0, with https://github.com/nickderobertis/oneagentgraph/pull/266 (`908120c`),
#: cut as 0.11.1, delivering a scheduled supervisor note exactly once: `run::Request::follow_events`
#: and `config::OnejudgeMember::scheduled_notes` (`config::FIRST_SCHEDULED_NOTE_VERSION`
#: is 11), so a two-party member takes a note on a clock whose `reset_on` reads the run's
#: journal. Held at 0.11.3, for
#: https://github.com/nickderobertis/oneagentgraph/pull/272 (`2e5f9c3`): `resets::Restart::announce`
#: publishes `cron-reset` before the clock restarts, so a manager's read holds the next
#: report off for a whole interval — below it a reset could fire the note early. Held on
#: the linked copy because graphs/dag-scope.yaml's `progress-report` note runs through it
#: rather than through `config/oneagentgraph.version`; onepipeline
#: https://github.com/nickderobertis/onepipeline/pull/1514 (`a049b2b4`), cut as 0.106.3,
#: is the engine that links it.
SCHEDULED_NOTES_ONEAGENTGRAPH_FLOOR = Release(0, 11, 3)
#: onepipeline https://github.com/nickderobertis/onepipeline/pull/1483 (`97c0242d`), first
#: cut as 0.106.0: `agentgraph::Launch::follow_events`, which passes the run's own journal
#: to every observer launch, restart and adoption as `--follow-events`, so a `reset_on`
#: naming `planner-surfaced` restarts its clock when the planner reads a surface; the same
#: release drops `start`'s `--heartbeat-interval`.
JOURNAL_FOLLOWING_ENGINE_FLOOR = Release(0, 106, 0)
#: onepipeline https://github.com/nickderobertis/onepipeline/pull/1521 (`5f577094`), first
#: cut as 0.108.0 and adopted here as 0.109.0: the engine's built-in clock reset is gone.
#: `agentgraph::reset_resettable` and `agentgraph::reset_timer` are deleted, so `next`
#: journals `planner-surfaced` and signals no observer member, and the release links
#: oneagentgraph 0.13.0 (https://github.com/nickderobertis/oneagentgraph/pull/280,
#: `047d084a`), which removes `config::Schedule::resettable`, `run::Signal::Reset` and the
#: `reset-timer` verb, so a graph declaring `resettable` is refused by that library's
#: schema at launch. Its `docs/contract-divergences.md` records the removal as entry 155.
#: Below it the engine still restarted the clock of any observer member a graph declared
#: `resettable` on every surface read; from it on, a graph's own `reset_on` is the only
#: reset, which for this host is graphs/dag-scope.yaml's `progress-report` note.
BUILT_IN_RESET_REMOVED_ENGINE_FLOOR = Release(0, 108, 0)
#: onepipeline https://github.com/nickderobertis/onepipeline/pull/1529 (`627635f0`), cut
#: as 0.110.0: every ruling records whose words it carries, `manager` or `user`, and every
#: ruling text a dispatch reads names that party, a manager's beside an opaque ruling
#: reference; `decline-ruling` raises a non-blocking `declined-ruling` surface against a
#: manager's ruling and refuses a user's. Below it `scripts/decline-ruling.sh` execs a verb
#: the engine does not have, and the authority `config/onejudge.base.yaml` states names a
#: party no ruling a dispatch reads is attributed to.
RULING_PROVENANCE_ENGINE_FLOOR = Release(0, 110, 0)

#: onevcs https://github.com/nickderobertis/onevcs/pull/667 (`28e0fe84`), first cut as
#: 0.65.2 and linked by onepipeline 0.110.0 and onepipeline-api 0.81.1: `decisions::load`
#: in crates/onevcs/src/decisions.rs keys each recorded recovery decision on its branch
#: *and* the checkout holding it, so a warm host-wide recovery read reuses the decision
#: for a branch whose worktree directory was pruned or whose checkouts hold it at
#: different tips, rather than deriving every branch again. Below it `onepipeline
#: unpublished --host` — the read `just unpublished` and the stop guard make — took 17-29 s
#: on this host however little had changed. Held on the linked copy in both packages,
#: because the engine's stop guard and the read API's views answer through the onevcs
#: each links rather than through `config/onevcs.version`.
WARM_HOST_READS_ONEVCS_FLOOR = Release(0, 65, 2)

#: onevcs https://github.com/nickderobertis/onevcs/pull/680 (`56544dc0`), first cut as
#: 0.67.1 and linked, at 0.67.2, by onepipeline 0.113.3 and onepipeline-api 0.83.3:
#: crates/onevcs/src/cleanliness.rs files each worktree's cleanliness under
#: `$ONEVCS_HOME/cache/cleanliness/`, rechecks an active worktree when its inputs change and
#: answers an idle pool slot from its record until the slot is next opened or claimed, never
#: reusing an answer by age, and the host-wide read walks checkouts concurrently. Below it
#: `onepipeline unpublished --host` took about 5 s warm on this host. Held on both packages'
#: linked copies for the reason the floor above is.
SUB_SECOND_HOST_READS_ONEVCS_FLOOR = Release(0, 67, 1)


#: The three sibling releases carrying https://github.com/nickderobertis/ai-orchestrator/issues/1004's
#: linked-library fixes, which the engine linked in
#: https://github.com/nickderobertis/onepipeline/pull/283 (`ed6e188`), first cut as 0.29.3.
#:
#: onevcs https://github.com/nickderobertis/onevcs/pull/143 (`f7f9a98`), first cut as
#: 0.22.0: `host::Check::no_verdict`, which reads a required check the host completed
#: `cancelled` or `stale` as no verdict rather than as red, so a publication over one
#: settles `checks-unsettled`; and `ReleaseSource::Acknowledged`, the answer a
#: `release acknowledge` on an automated landing with no baseline records.
NO_VERDICT_ONEVCS_FLOOR = Release(0, 22, 0)
#: onejudge https://github.com/nickderobertis/onejudge/pull/86 (`3420b44`), first cut as
#: 0.11.0: `SimulatedUser::artifacts` behind `user.artifacts`, and `provider::artifacts_prompt`,
#: which names each resolved path in every judge-side prompt.
NAMED_ARTIFACTS_ONEJUDGE_FLOOR = Release(0, 11, 0)

#: The onevcs release carrying the **worktree pool** a dispatched session is placed on:
#: https://github.com/nickderobertis/onevcs/pull/167 (`96eabf9d`), first cut as 0.26.0,
#: reads `$ONEVCS_HOME/workspaces.yml` and places a `session open` on a warm slot,
#: returned rather than removed on `close`; and
#: https://github.com/nickderobertis/onevcs/pull/169 (`f52d6431`), first cut as 0.27.0,
#: adds `pool_maintain`, the verb the engine's idle branch sweeps every registered
#: identity through on the schedule `config/onepipeline.maintenance.yaml` names. Held on
#: the *linked* copy because placement happens in the copy a dispatch opens its session
#: through: `config/onevcs.version` at 0.27.0 over an engine linking 0.25.0 would read
#: as a pool in force while every dispatch still cut and deleted a fresh worktree.
POOL_ONEVCS_FLOOR = Release(0, 27, 0)
#: The onevcs release carrying the **preserving push** a soft shutdown ends with:
#: https://github.com/nickderobertis/onevcs/pull/186 (`0b85fc51`), first cut as 0.29.0,
#: adds `onevcs::preserve`, which puts an unpublished branch on its identity's origin
#: under its own name without the merge path, the hook, a change request or a base.
#: `onepipeline shutdown` pushes every branch its runs name through the copy the engine
#: *links*, so `AGENTS.md`'s account of `just shutdown` — and its carve-out to the
#: pre-push claim — is about that copy: `config/onevcs.version` past this floor over an
#: engine linking an older onevcs would describe a push no shutdown can make.
PRESERVE_ONEVCS_FLOOR = Release(0, 29, 0)
#: The onevcs release carrying what the approved-budgets plan measures with:
#: https://github.com/nickderobertis/onevcs/pull/311 (`9b06ed4`), first cut as 0.41.0,
#: adds `RetireMode::Discard`, which deletes a branch kept on purpose that never landed;
#: and https://github.com/nickderobertis/onevcs/pull/313 (`da0b1d9`), first cut as 0.42.0,
#: adds the `gate-run` event kind and the `landed_at` a publication's landing record
#: carries. Held on the *linked* copy because the gate runs and landings
#: `onepipeline telemetry RUN --changes` reads are the records a dispatch's publication
#: writes through it: a CLI pin past this floor over an engine linking an older onevcs
#: would read every change's `gate` as not measured.
DISCARD_AND_GATE_RUN_ONEVCS_FLOOR = Release(0, 42, 0)
#: oneagentgraph https://github.com/nickderobertis/oneagentgraph/pull/111 (`18daa25`), first
#: cut as 0.4.1: the release linking that onejudge, which is what lets a `kind: onejudge`
#: member's `user.artifacts` reach its judge.
ARTIFACTS_ONEAGENTGRAPH_FLOOR = Release(0, 4, 1)


#: onevcs 0.48.0 adds `BaseMerge` and an armed `checks-unsettled` ending:
#: https://github.com/nickderobertis/onevcs/pull/372. Both must reach dispatches,
#: whose publications use the engine's linked library rather than the host CLI.
BASE_MERGE_AND_ARMED_WAIT_ONEVCS_FLOOR = Release(0, 48, 0)


#: onevcs 0.52.0, the release this host's declared-maintenance adoption names: it runs, in
#: a repository's idle slots, the command that repository declares in its own tracked
#: `onevcs.toml` (https://github.com/nickderobertis/onevcs/pull/400, first cut as 0.50.0)
#: and carries onevcs's own declaration (https://github.com/nickderobertis/onevcs/pull/419).
#: `config/onevcs.workspaces.yml` names no `maintain` for any repository on the strength of
#: it, so an engine linking a copy without it would maintain nothing at all.
DECLARED_MAINTENANCE_ONEVCS_FLOOR = Release(0, 52, 0)
#: onepipeline 0.74.1, the release this host's scratch adoption names: it removes a
#: successful run's dispatch scratch, reports what any other ending keeps, and adds
#: `onepipeline scratch discard <run-id>`
#: (https://github.com/nickderobertis/onepipeline/pull/910), and its idle maintenance runs
#: each repository's declared command (https://github.com/nickderobertis/onepipeline/pull/911).
#: The lines the documents quote from its views are held to the binary by
#: `tests/release_pins/test_linked_libraries_prose.py`.
SCRATCH_RECLAIM_ENGINE_FLOOR = Release(0, 74, 1)


def _linked_versions() -> dict[str, set[str]]:
    """Every crate the adopted engine's SBOM declares it links, as name → versions.

    A version *set* rather than one version, because a Cargo graph legitimately carries
    two majors of a transitive crate at once. Only the crates this repository makes a
    claim about have to resolve to one, and `_linked_version` is where that is required.
    """
    document = json.loads(npm_sbom(ENGINE_DISTRIBUTION).read_text("utf-8"))
    linked: dict[str, set[str]] = {}
    for component in document["components"]:
        linked.setdefault(component["name"], set()).add(component["version"])
    return linked


def _linked_version(crate: str) -> str:
    """The one version of `crate` the adopted engine links, or a failure naming why not."""
    declared = _linked_versions().get(crate, set())
    assert len(declared) == 1, (
        f"{ENGINE_DISTRIBUTION}'s SBOM declares {crate} at {sorted(declared) or 'no version'}; "
        "this repository's prose claims one linked version, which nothing here can "
        "reconcile against that"
    )
    return declared.pop()


def _linked_by_dependent(crate: str) -> tuple[LinkedCore, ...]:
    """Who brings `crate` into the adopted engine, and at which release each one does.

    The SBOM carries a `dependencies` graph beside its component list, and it is the
    only published thing that answers this: the component list says a crate is linked
    twice and cannot say *why*, which for a crate linked twice is the whole of the
    answer.
    """
    document = json.loads(npm_sbom(ENGINE_DISTRIBUTION).read_text("utf-8"))
    components = {component["bom-ref"]: component for component in document["components"]}
    # The engine's own crate is the document's subject rather than one of its
    # components, and from onepipeline 0.37.0 it depends on the core directly.
    subject = document.get("metadata", {}).get("component", {})
    if "bom-ref" in subject:
        components.setdefault(subject["bom-ref"], {**subject, "name": "onepipeline"})
    brought: list[LinkedCore] = []
    for edge in document.get("dependencies", ()):
        for depended in edge.get("dependsOn", ()):
            if components.get(depended, {}).get("name") != crate:
                continue
            dependent = components.get(edge["ref"])
            assert dependent is not None, (
                f"{ENGINE_DISTRIBUTION}'s SBOM has {edge['ref']} depending on {crate} and "
                "declares no component for it, so nothing here can name what brought it in"
            )
            brought.append(
                LinkedCore(
                    dependent=dependent["name"],
                    dependent_version=dependent["version"],
                    core=components[depended]["version"],
                )
            )
    return tuple(sorted(brought))


#: Per-crate claims about what the adopted engine links, as crate → file → the sentence
#: that file must spell for the *measured* version. Same shape as the pin drift gates in
#: `tests/release_pins/test_onejudge_version.py` and a different source: those hold a sentence to a
#: file this repository writes, this one holds a sentence to a fact the engine publishes.
LINKED_VERSION_CLAIMS: dict[str, dict[str, tuple[str, ...]]] = {
    "oneagentgraph": {
        # Which oneagentgraph reads a persona at dispatch, which is what decides the
        # shape every file in `personas/` has to be written in.
        "personas/README.md": (
            "oneagentgraph `onepipeline` links, which is `{version}` at onepipeline",
            "and the linked reader is {version}",
        ),
        # Why an empty transcript surface is an engine-pin question and not a reader one.
        "docs/dag-ui.md": ("the adopted release that is **oneagentgraph {version}**",),
        # The telemetry record's continuity across the latest onejudge move names what the
        # engine it was re-taken under links.
        "docs/telemetry.md": (
            "and oneagentgraph {version}, read off the SBOM its npm platform package ships",
        ),
    },
    "onejudge": {
        "docs/telemetry.md": ("for itself, onejudge {version} and oneagentgraph",),
    },
    "oneharness-core": {
        "docs/telemetry.md": ("engine links `oneharness-core` {version} for itself",),
    },
    "onevcs": {
        # Which onevcs the lifecycle page's engine-behaviour claims were read at. Every
        # one of them is about the copy a *dispatched* node publishes through, so the
        # linked version is the only one that answers for them — and `DRAIN_SECONDS`
        # becoming `DRAIN` between 0.4.2 and 0.8.0 is what this gate is for: the
        # constant gate below caught the rename, and nothing held the header sentence
        # that had just stopped naming the release the rename happened in.
        "docs/repo-lifecycle.md": (
            "**`onevcs` {version}**, read from the SBOM the installed engine's npm platform "
            "package ships",
            # This site used to be a *denial* — "`onevcs` {version} has none to open" —
            # and onevcs 0.18.0 made it false: a publication can now answer
            # `PublishOutcome::ChangeDraft`, which onepipeline settles a node
            # `complete-but-draft` on. The gated sentence moved with the fact rather than
            # being deleted, because the paragraph's conclusion did not move — a pause
            # still opens nothing — and a reader who was told the reason had gone would
            # otherwise have no way to tell that from the conclusion having gone too.
            "`onevcs` {version} answers `PublishOutcome::ChangeDraft`",
        ),
    },
}


def test_the_engine_sbom_declares_one_version_per_linked_crate() -> None:
    """The SBOM is only a source if it answers for the crates the prose asks about."""
    linked = _linked_versions()

    for crate in LINKED_VERSION_CLAIMS:
        assert linked.get(crate), (
            f"{ENGINE_DISTRIBUTION}'s SBOM declares no {crate}; this repository's prose "
            f"claims a linked {crate} version that nothing here can now reconcile"
        )


@pytest.mark.parametrize("package", [ENGINE_DISTRIBUTION, "onepipeline-api-cli"])
def test_each_npm_platform_package_ships_exactly_one_sbom_and_a_gap_names_it(
    package: str, tmp_path: Path
) -> None:
    """The installed platform package holds one SBOM; none, or two, fails naming it.

    The two failing shapes are a copy of the installed package with its SBOM removed and
    with a second beside it, so the refusal proved is the one a producer gap would meet.
    """
    installed = npm_sbom(package)
    assert installed.parent.parent.name == platform_package(package)
    copy = tmp_path / platform_package(package) / SBOM_DIRECTORY
    copy.mkdir(parents=True)

    for shape in ((), (installed.name, "second.cyclonedx.json")):
        for name in shape:
            (copy / name).write_bytes(installed.read_bytes())
        with pytest.raises(AssertionError) as refused:
            npm_sbom(package, tmp_path)
        assert f"{platform_package(package)}, the platform package {package}" in str(
            refused.value
        ), refused.value


def test_the_linked_oneagentgraph_carries_the_session_conversation_producer() -> None:
    """Below the producer release a run records no transcript, and says nothing about it.

    This is the failure the pin bump to onepipeline 0.8.3 fixed, and it is invisible from
    every other angle: `just check`, `just status`, and the read API are all green over a
    run whose turns were never published, because a missing event looks exactly like a
    turn that did nothing.
    """
    linked = Release.parse(_linked_version("oneagentgraph"))

    assert linked >= PRODUCER_FLOOR, (
        f"the adopted engine links oneagentgraph {linked}, below the {PRODUCER_FLOOR} that "
        "publishes a member's conversation; dispatched runs under it record no "
        "`oneharness-session` event and no `session` label, and the DAG Observatory's "
        "transcript route finds nothing"
    )


def test_the_linked_oneagentgraph_carries_the_whole_turn_it_relays() -> None:
    """Above the outline release a turn's own content reaches the run's record.

    The bump this floor was added for, and it is invisible from exactly the angles
    the last one was: every gate here passes over a run whose turns carry no tool
    results and no per-turn usage, because a producer that publishes less looks
    identical to agents that did less. Only the linked release says which it was.
    """
    linked = Release.parse(_linked_version("oneagentgraph"))

    assert linked >= TURN_CONTENT_FLOOR, (
        f"the adopted engine links oneagentgraph {linked}, below the {TURN_CONTENT_FLOOR} "
        "that publishes tool results, live turn text, and per-turn usage; dispatched runs "
        "under it record an outline of each turn and the Observatory reports their cost "
        "as not reported"
    )


def test_the_linked_oneharness_core_runs_a_controlled_turn_under_its_own_model() -> None:
    """Above the floor, a controlled codex turn runs the model its side's config names.

    The regression this stops is the one that cost this host two Pro identities' weekly
    windows in about a day each, and it is invisible from every pin in `config/`: the
    record says the configured model whether or not the wire carried it, and
    `config/oneharness.version` answers for the CLI the smoke spawns rather than for the
    core a dispatched member's turn goes through. Only the linked release says which
    path a dispatch is on. The property itself is driven for real, offline, by
    `tests/e2e/launch_monitor_observer/test_controlled_turn_model_e2e.py`; this holds the
    engine to a core that can pass it.
    """
    linked = Release.parse(_linked_version(UNRECONCILABLE_PIN.crate))

    assert linked >= CONTROL_MODEL_CORE_FLOOR, (
        f"the adopted engine links {UNRECONCILABLE_PIN.crate} {linked}, below the "
        f"{CONTROL_MODEL_CORE_FLOOR} that runs a controlled codex turn under its "
        "candidate's own model; every codex-first supervisory side dispatched under it "
        "would run the server's own default while its record named the configured one"
    )


def test_the_linked_onevcs_runs_no_gate_of_its_own() -> None:
    """Above the removal, the repository's own merge path is the only verifier.

    The regression this floor stops is silent in the direction that matters. A
    dispatch publishing through an older linked onevcs would resolve the `gate:` a
    version 1 or 2 rules file names and run it — and this host's tracked file is
    version 3, which such a release cannot load at all, so what a dispatch would
    actually meet is a publication refused for a malformed rules file. Neither
    outcome is visible from `config/onevcs.version`, which names the CLI the manager
    verbs run rather than the copy a node publishes through.
    """
    linked = Release.parse(_linked_version("onevcs"))

    assert linked >= GATE_FREE_FLOOR, (
        f"the adopted engine links onevcs {linked}, below the {GATE_FREE_FLOOR} that "
        "removed the gate; a dispatch would publish through a release that still runs "
        "a tier of its own, and cannot read this host's version 3 rules file at all"
    )


def test_the_linked_onevcs_merges_bases_on_conflict_and_arms_elapsed_check_waits() -> None:
    """Dispatches carry both settings and leave timed-out changes able to land."""
    linked = Release.parse(_linked_version("onevcs"))
    assert linked >= BASE_MERGE_AND_ARMED_WAIT_ONEVCS_FLOOR, (
        f"the adopted engine links onevcs {linked}, below "
        f"{BASE_MERGE_AND_ARMED_WAIT_ONEVCS_FLOOR}; dispatches would merge every moved "
        "base and strand drafts when their check wait elapses instead of arming the merge"
    )


@pytest.mark.parametrize("distribution", [ENGINE_DISTRIBUTION, "onepipeline-api-cli"])
def test_the_linked_onevcs_answers_a_warm_host_wide_read_without_rederiving(
    distribution: str,
) -> None:
    """Both packages carrying an engine link the onevcs whose warm host reads are reused."""
    document = json.loads(npm_sbom(distribution).read_text("utf-8"))
    declared = {c["version"] for c in document["components"] if c["name"] == "onevcs"}
    assert len(declared) == 1, f"{distribution}'s SBOM declares onevcs at {sorted(declared)}"
    linked = Release.parse(declared.pop(), f"{distribution}'s SBOM")
    assert linked >= WARM_HOST_READS_ONEVCS_FLOOR, (
        f"{distribution} links onevcs {linked}, below the {WARM_HOST_READS_ONEVCS_FLOOR} "
        "that reuses a recovery decision per branch and checkout; every host-wide "
        "unpublished read would derive every branch again"
    )
    assert linked >= SUB_SECOND_HOST_READS_ONEVCS_FLOOR, (
        f"{distribution} links onevcs {linked}, below the "
        f"{SUB_SECOND_HOST_READS_ONEVCS_FLOOR} that answers an idle worktree's cleanliness "
        "from its record; every warm host-wide unpublished read would walk every worktree"
    )


def test_the_linked_onevcs_lets_a_session_open_its_own_draft() -> None:
    """Above the floor, the carve-out a task grants names a verb the dispatch can run.

    Asserted as a floor on the *linked* onevcs rather than on `config/onevcs.version`,
    which is the CLI the manager verbs run and the one a worker types in its session
    worktree: the closeout that reads a worker's draft back and finishes its description
    runs through the copy the engine links, and a `publish --draft` the linked copy
    refused would leave a granted worker with a carve-out it cannot use and a closeout
    that never sees a draft to finish.
    """
    linked = Release.parse(_linked_version("onevcs"))

    assert linked >= SESSION_DRAFT_FLOOR, (
        f"the adopted engine links onevcs {linked}, below the {SESSION_DRAFT_FLOOR} that "
        "lets a session open its change request as a draft it holds; a worker granted the "
        "appendix's early-publication carve-out would have no verb to publish its draft "
        "through, and the closeout no draft to finish"
    )


def test_the_linked_onevcs_places_a_session_on_a_pooled_slot_it_can_maintain() -> None:
    """Above the floor, the workspaces file this host installs governs where a dispatch works.

    `config/onevcs.workspaces.yml` sizes a pool per identity and names the command that
    maintains its idle slots, and both halves are read by the `onevcs` a session is
    opened through — the linked copy for a dispatch, the CLI pin for the manager verbs.
    `tests/e2e/publish_and_landing/test_worktree_pool_e2e.py` drives the CLI pin through a
    pooled scratch identity; this holds the other half, since a dispatch is placed by the
    copy the engine links and nothing the CLI pin says reaches it.
    """
    linked = Release.parse(_linked_version("onevcs"))

    assert linked >= POOL_ONEVCS_FLOOR, (
        f"the adopted engine links onevcs {linked}, below the {POOL_ONEVCS_FLOOR} that "
        "places a session on a pooled worktree slot and maintains idle slots; the "
        "workspaces file this host installs governs no dispatch, and the maintenance "
        "schedule the launch names sweeps through a verb the linked copy lacks"
    )


def test_the_linked_onevcs_preserves_the_branches_a_shutdown_leaves() -> None:
    """Above the floor, the branches a host shutdown names reach their origin, and nothing
    else happens to them.

    What `just shutdown` promises about a branch — pushed under its own name, no change
    request, no merge path, no base — is `onevcs::preserve`'s, reached through the copy
    the engine links rather than the CLI `config/onevcs.version` pins. Below this floor
    the engine linking it has no such verb, so this holds the engine to a onevcs that can
    keep the promise the manager's document makes.
    """
    linked = Release.parse(_linked_version("onevcs"))

    assert linked >= PRESERVE_ONEVCS_FLOOR, (
        f"the adopted engine links onevcs {linked}, below the {PRESERVE_ONEVCS_FLOOR} that "
        "preserves an unpublished branch on its origin without publishing it; a host "
        "shutdown under it cannot push the branches its report names"
    )


def test_the_linked_onevcs_records_gate_runs_and_discards_a_kept_branch() -> None:
    """Above the floor, a change's gate runs and landing reach the per-change view, and a
    preserved branch can be discarded by name.

    `publish: "preserve"` keeps a branch nothing will land, and `reclaim --discard` is the
    one verb that deletes one; the per-change telemetry view reads its gate segment off
    the `gate-run` records the linked copy writes. Below this floor a dispatch publishes
    through a onevcs that writes neither, so every change would read `gate` as not
    measured however its merge path ran.
    """
    linked = Release.parse(_linked_version("onevcs"))

    assert linked >= DISCARD_AND_GATE_RUN_ONEVCS_FLOOR, (
        f"the adopted engine links onevcs {linked}, below the "
        f"{DISCARD_AND_GATE_RUN_ONEVCS_FLOOR} that records each gate run and landing time "
        "and discards a deliberately kept branch; the per-change telemetry view over it "
        "measures no gate"
    )


def _engine_release() -> Release:
    """The adopted engine's own release, read as the subject of its SBOM."""
    document = json.loads(npm_sbom(ENGINE_DISTRIBUTION).read_text("utf-8"))
    subject = document.get("metadata", {}).get("component", {})
    assert subject.get("name") == "onepipeline", (
        f"{ENGINE_DISTRIBUTION}'s SBOM names {subject.get('name')!r} as its subject, not the "
        "engine, so nothing here can read which engine release the package carries"
    )
    return Release.parse(subject["version"])


def test_the_engine_reclaims_scratch_and_links_onevcs_running_declared_maintenance() -> None:
    """Above both floors, the disk reclamation this host relies on is the engine's own.

    `config/onevcs.workspaces.yml` declares no maintenance for any repository, because
    each repository declares its own in `onevcs.toml`, and the engine's idle maintenance
    runs that through the copy it links rather than the CLI `config/onevcs.version` pins.
    The documents here also tell a manager that a successful run's scratch is removed and
    that `onepipeline scratch discard` clears an ended run's. Below either floor the
    warm pool and run scratch grow with nothing reclaiming them, while every pin reads
    current.
    """
    engine = _engine_release()
    linked = Release.parse(_linked_version("onevcs"))

    assert engine >= SCRATCH_RECLAIM_ENGINE_FLOOR, (
        f"the adopted engine is onepipeline {engine}, below the {SCRATCH_RECLAIM_ENGINE_FLOOR} "
        "that removes a successful run's scratch, reports what other endings keep and adds "
        "'onepipeline scratch discard'"
    )
    assert linked >= DECLARED_MAINTENANCE_ONEVCS_FLOOR, (
        f"the adopted engine links onevcs {linked}, below the "
        f"{DECLARED_MAINTENANCE_ONEVCS_FLOOR} that runs each repository's declared pool "
        "maintenance; with no host maintain rule, idle slots would be maintained by nothing"
    )


def test_the_linked_onejudge_lets_a_workers_judge_side_be_a_list() -> None:
    """Above the floor, a graph naming `judges:` reaches a onejudge that can run it.

    What the floor buys is three things a dispatched member's own onejudge has to carry:
    a judge side that can be a list, its judges run concurrently with the failing ones'
    messages combined and attributed; an `llmlint` judge kind; and per-judge decisions on
    the report. Held on the *linked* copy because that is what a dispatch settles on — a
    bump to `config/onepipeline.version` that resolved an older onejudge would leave every
    pin on this host reading current, and would fail only when a graph first named
    `judges:`, as a config error on a member.
    `tests/e2e/launch_monitor_observer/test_judge_panel_e2e.py` drives the property itself
    through the pinned CLI; this holds the engine to a onejudge that has it.
    """
    linked = Release.parse(_linked_version("onejudge"))

    assert linked >= JUDGE_PANEL_FLOOR, (
        f"the adopted engine links onejudge {linked}, below the {JUDGE_PANEL_FLOOR} that "
        "lets a judge side be a list, adds the `llmlint` judge kind, and records per-judge "
        "decisions on the report; a graph naming `judges:` would be refused at dispatch"
    )


#: Every crate the adopted engine links that this repository also pins a CLI for,
#: as crate → the version file beside it. The pin and the linked copy answer
#: different questions — one is what this host's own verbs run, the other is what a
#: dispatched node runs — and the point of naming them together is that they should
#: nonetheless resolve to the *same release*, so a manager reading either is reading
#: one number. See `AGENTS.md`'s "Which pin governs a dispatch".
RECONCILED_PINS = {
    "oneagentgraph": "oneagentgraph.version",
    "onevcs": "onevcs.version",
    "onejudge": "onejudge.version",
    # The `onemessagebus-cli` wheel and the `onemessagebus` crate share one workspace
    # version, so the engine's SBOM names the release of the bus CLI the host installs.
    "onemessagebus": "onemessagebus.version",
}


#: A pin whose release no crate of its own name carries, but a family of crates released
#: beside it at one workspace version does: pin → the crate prefix. `onetaskgraph` is one
#: Cargo workspace whose `[workspace.package] version` is every crate's and the CLI's, so
#: the `onetaskgraph-cli` release `config/onetaskgraph.version` names is the release of
#: every `onetaskgraph-*` crate the engine links — from onepipeline 0.50.0, which reads
#: and projects plans through them rather than through the spawned CLI alone. Held as a
#: family rather than one crate, because a build resolving two releases of it has no one
#: release for the pin to be.
RECONCILED_FAMILIES = {"onetaskgraph": "onetaskgraph-"}


class UnreconcilablePin(NamedTuple):
    """A CLI pin here whose adopted release no linked crate can be compared against.

    Such a pin can never join `RECONCILED_PINS`, because the thing it names is not a
    thing the engine links. Both spellings are named because they differ, and that
    near-miss is exactly why this crate went ungated while its three siblings did not:
    `_linked_versions()` is keyed on `oneharness-core` and nothing was looking for a
    file called `oneharness-core.version`.
    """

    #: The stem of `config/<pin>.version`, which is a CLI release.
    pin: str
    #: The crate the engine links beside it, which is a different artifact.
    crate: str


class LinkedCore(NamedTuple):
    """One dependent of that crate, and the release of it that dependent brings in.

    A dependent's own version is part of the identity rather than context: a build
    where `oneagentgraph` moved but still resolved 0.10.1 is a different build, and
    a declaration that could not tell the two apart would go stale silently.
    """

    #: The crate that depends on it, as the SBOM names it.
    dependent: str
    #: That dependent's own release.
    dependent_version: str
    #: The core release it resolves.
    core: str


#: The pin and the crate are separate artifacts on separate cadences, so no equality
#: between them would mean anything. Re-measured 2026-10-27 on this host's installed
#: packages: `config/oneharness.version` reads 0.26.1 and names the `oneharness-cli`
#: wheel, whose own CycloneDX SBOM declares the `oneharness-core` it is compiled
#: against as 0.29.1 (`tests/test_engine_history_vocabulary.py` re-reads that pairing
#: off the wheel for `docs/telemetry.md`); on the adopted onepipeline 0.105.0 the
#: engine links 0.29.1 for every dependent — while the sibling `oneagentgraph-cli`
#: wheel declares 0.29.1 and `onejudge-cli` 0.29.0, which is the pairing
#: `test_a_siblings_own_cli_wheel_is_not_evidence_about_what_a_dispatch_runs`
#: holds and a different artifact from the `oneharness-cli` this pin names. The pin's
#: number and the crate's **differ on this adoption**, as they have on most adoptions
#: recorded here, and they have also coincided before, which proved nothing: they are
#: independently released artifacts, and an equality gate would read a coincidence as
#: a contract.
UNRECONCILABLE_PIN = UnreconcilablePin(pin="oneharness", crate="oneharness-core")

#: What each dependent resolves that crate at in the adopted engine. The whole
#: mapping rather than a version, and rather than a floor, because the fact worth
#: gating is which dependent brings which — that is what says whether a fix landing
#: in `oneharness` reaches a dispatched member's agent side, its judge side, or
#: neither. A bare "they all agree" would pass a build where every dependent moved
#: together; a floor would pass one that dropped a dependent's core entirely. This
#: fails when any core moves, when a dependent stops bringing its own, or when a
#: third dependent appears — and it is the shape that survived the split collapsing,
#: because it never counted the cores in the first place.
LINKED_HARNESS_CORES = (
    LinkedCore(dependent="oneagentgraph", dependent_version="0.16.0", core="0.36.0"),
    LinkedCore(dependent="onejudge", dependent_version="0.25.0", core="0.36.0"),
    LinkedCore(dependent="onepipeline", dependent_version="0.127.5", core="0.36.0"),
)

#: How a crate names itself in a compiled binary: cargo embeds the registry source
#: path of every dependency, and `<name>-<version>` is the directory component of it.
#: The same expression `AGENTS.md` hands an operator, applied to the bytes directly so
#: a journey needs no binutils to answer a question about a file it already has.
#: `oneharness-core` is in here beside the three reconciled crates and is not one of
#: them: no `config/*.version` here names that crate — `config/oneharness.version`
#: names the CLI, a separate artifact — so it has no pin to reconcile
#: against and is checked binary-against-SBOM only. Sorted longest-first so
#: `oneharness-core` is tried before any prefix of it could swallow the hyphen.
#: privateterms is a linked library with no CLI and therefore no host pin.
LINKED_CRATES = (*sorted(RECONCILED_PINS), UNRECONCILABLE_PIN.crate, "privateterms")
LINKED_IN_BINARY = re.compile(
    rb"\b("
    + b"|".join(crate.encode() for crate in sorted(LINKED_CRATES, key=len, reverse=True))
    + rb")-([0-9]+\.[0-9]+\.[0-9]+)\b"
)


def _pinned_cli(version_file: str) -> str:
    """The release `config/<file>` adopts for a CLI this host runs itself."""
    return (REPO_ROOT / "config" / version_file).read_text(encoding="utf-8").strip()


def test_every_cli_pin_beside_a_linked_crate_is_reconciled_or_declared_unreconcilable() -> None:
    """A `config/<tool>.version` beside a linked crate is held to it, or says why not.

    The hole this closes is the one the module docstring's two incidents came
    through: a `config/<tool>.version` that nothing compares against the engine's own
    resolution reads as authoritative while a dispatch runs something else entirely.

    Asked from the *pin* side rather than the crate side, which is a widening and not
    a restatement. Crate-side, a pin only joined when the crate's name and the file's
    stem matched exactly — so `config/oneharness.version` sat beside a linked
    `oneharness-core` and was found by nothing, which is how the one pin here whose
    crate is linked twice went ungated while its three siblings did not. Matching a
    pin to `<pin>` or `<pin>-*` is what catches that near-miss, and a crate it finds
    has to be reconciled or be the declared unreconcilable one.
    """
    linked = _linked_versions()
    pins = sorted(path.stem for path in (REPO_ROOT / "config").glob("*.version"))
    covered = {
        pin: sorted(crate for crate in linked if crate == pin or crate.startswith(f"{pin}-"))
        for pin in pins
    }

    unreconciled = {
        pin: crates
        for pin, crates in covered.items()
        if crates
        and pin not in RECONCILED_PINS
        and pin not in RECONCILED_FAMILIES
        and pin != UNRECONCILABLE_PIN.pin
    }
    assert not unreconciled, (
        f"{ENGINE_DISTRIBUTION} links {unreconciled} and nothing here holds those pins to "
        "it; reconcile each against the engine's own resolution, or — where the crate is "
        "linked at more than one version — declare it as UNRECONCILABLE_PIN is"
    )
    assert covered.get(UNRECONCILABLE_PIN.pin) == [UNRECONCILABLE_PIN.crate], (
        f"config/{UNRECONCILABLE_PIN.pin}.version was declared unreconcilable because the "
        f"engine links {UNRECONCILABLE_PIN.crate} beside it, and it now sits beside "
        f"{covered.get(UNRECONCILABLE_PIN.pin)}; re-read whether the pin can join "
        "RECONCILED_PINS after all"
    )
    assert {pin: crates[0] for pin, crates in covered.items() if pin in RECONCILED_PINS} == {
        pin: pin for pin in RECONCILED_PINS
    }, (
        f"a pin in RECONCILED_PINS no longer names a crate of its own name: {covered}. "
        "Reconciliation compares one release to one release, so a pin whose crate is "
        "gone or renamed is holding nothing"
    )


@pytest.mark.parametrize(("crate", "version_file"), sorted(RECONCILED_PINS.items()))
def test_the_cli_pin_names_the_release_the_engine_linked(crate: str, version_file: str) -> None:
    """`config/<crate>.version` is the release the adopted engine resolved.

    Not because the two *have* to be one number — they are genuinely different
    adoptions — but because a host on which they differ has two answers to "which
    `onevcs` is in force", and this host has twice acted on the wrong one. Held
    against the engine's own SBOM rather than against a lockfile or a `Cargo.toml`
    requirement, for the reason the module docstring gives.
    """
    linked = _linked_version(crate)
    pinned = _pinned_cli(version_file)
    declared = DECLARED_DIVERGENCES.get(crate)

    if declared is None:
        assert pinned == linked, (
            f"config/{version_file} adopts {crate} {pinned} while the adopted engine "
            f"links {linked}. Move the pin, or — only if {linked} cannot be installed — "
            "declare the divergence in DECLARED_DIVERGENCES with both versions and why"
        )
        return
    assert (declared.linked, declared.pinned) == (linked, pinned), (
        f"the declared {crate} divergence was written against linked {declared.linked} / "
        f"pinned {declared.pinned}, and this host measures {linked} / {pinned}. Re-read "
        f"whether it still holds — {declared.because} — and reconcile the pin or "
        "re-declare it against the pair that is really there"
    )


@pytest.mark.parametrize(("pin", "prefix"), sorted(RECONCILED_FAMILIES.items()))
def test_a_workspace_pin_names_the_one_release_its_linked_family_resolved(
    pin: str, prefix: str
) -> None:
    """`config/<pin>.version` is the one release every linked crate of its family carries.

    The same question the per-crate reconciliation above asks — which release of this
    tool does a dispatch run — asked of a tool the engine links as several crates, so
    that the plan store a dispatch's write-back projects through and the CLI a manager's
    `just plans` spawns are one release rather than two.
    """
    family = {
        crate: sorted(versions)
        for crate, versions in _linked_versions().items()
        if crate.startswith(prefix)
    }
    pinned = _pinned_cli(f"{pin}.version")

    assert family, (
        f"{ENGINE_DISTRIBUTION} links no {prefix}* crate any more; remove {pin} from "
        "RECONCILED_FAMILIES, since the pin now names a separately spawned executable only"
    )
    resolved = {version for versions in family.values() for version in versions}
    declared = DECLARED_DIVERGENCES.get(pin)
    if declared is None:
        assert resolved == {pinned}, (
            f"config/{pin}.version adopts {pinned} while the adopted engine links {family}. "
            f"Move the pin to the one release the family resolves"
        )
        return
    assert (resolved, pinned) == ({declared.linked}, declared.pinned), (
        f"the declared {pin} divergence was written against linked {declared.linked} / "
        f"pinned {declared.pinned}, and this host measures {family} / {pinned}. Re-read "
        f"whether it still holds — {declared.because} — and reconcile the pin or "
        "re-declare it against the pair that is really there"
    )


def test_the_engine_links_the_store_that_maps_statuses_per_item_kind() -> None:
    """A dispatch must use the mapping grammar this host gives its routed source."""
    linked = Release.parse(_linked_version("onetaskgraph-linear"))
    assert linked >= Release(0, 3, 0), (
        f"the engine links onetaskgraph-linear {linked}, below the 0.3.0 that maps "
        "task states and member-project statuses separately"
    )


#: The npm package behind `just telemetry-server` — the Observatory's API, which from the
#: adopted release mutates as well as reads — and the pin that names its release.
#: It links `onepipeline` on its own account the way the engine links its
#: siblings, which is why it is read here rather than beside the recipes.
UI_API_DISTRIBUTION = "onepipeline-api-cli"

#: The read API's engine held apart from `config/onepipeline.version`, the one pair the
#: gate below admits, measured against both numbers so it goes stale the moment either
#: moves. Set to `None` again once the adopted read-API release links the adopted engine.
DECLARED_UI_ENGINE_DIVERGENCE: Divergence | None = Divergence(
    linked="0.124.1",
    pinned="0.127.5",
    because=(
        "no onepipeline-api-cli release links onepipeline 0.125.0 or later yet; between "
        "0.124.1 and 0.127.5 the engine adds the plan-edit hook document's task repository "
        "and names the node a retry replaces in it, links the oneagentgraph and onejudge that "
        "compact a paused member's conversation, carries a retained dispatch's task in a file, "
        "links the oneagentgraph whose cancel takes a mode and the onevcs that reads auto-merge "
        "through GraphQL, ends a cursored watch only on a newly visible surface, links "
        "onetaskgraph 0.18.1 and stops retrying a write-back that keeps overrunning its "
        "deadline, none of which changes a run record the read API parses, and adds a "
        "`hook-migrated` record that only `onepipeline hook migrate` writes, a recovery verb "
        "this host runs nowhere; "
        "an onepipeline-api-cli release linking engine 0.127.5 or later, adopted through "
        "config/onepipeline-ui.version, retires it"
    ),
)


def _ui_api_linked_engine() -> str:
    """The `onepipeline` release the adopted Observatory API was built against."""
    document = json.loads(npm_sbom(UI_API_DISTRIBUTION).read_text("utf-8"))
    declared = {
        str(component["version"])
        for component in document["components"]
        if component["name"] == "onepipeline"
    }
    assert len(declared) == 1, (
        f"{UI_API_DISTRIBUTION}'s SBOM declares onepipeline at "
        f"{sorted(declared) or 'no version'}; this gate compares one release to one release"
    )
    return declared.pop()


def test_the_ui_api_links_the_pinned_engine() -> None:
    """The reader's own engine, held level with `config/onepipeline.version`.

    **The reason is read compatibility.** The read API parses every run's journal, launch
    record and label overlay with the engine it links, and those records are written by
    the engine `config/onepipeline.version` pins. A reader linking another engine than
    the one that wrote a run's records is how a newer record schema came to render as
    nothing here before. The browser adopts no run, watches none and drives no dispatch,
    so `config/onepipeline-ui.version` governs nothing a dispatch does; what it decides
    is whether the records the dispatching engine wrote can be read.

    So the prerequisite is enforced here, where nobody has to remember it: the two pins
    name releases that resolve one engine, and a bump that moves either alone fails on
    this host rather than in what the browser then reads. The `/healthz` read stays
    useful as a check on a *running* server — which release is answering on that port
    right now.

    Read off the two packages' own bills of materials for the reason the module docstring
    gives, and `tests/dag_ui/test_dag_ui_serving_e2e.py` holds the served `/healthz` to
    the same number, so this and the surface an operator reads cannot disagree.

    The one escape hatch is `DECLARED_UI_ENGINE_DIVERGENCE`, which admits exactly the pair
    it names: a pair measured apart that it does not name fails, and so does a declaration
    whose pair no longer matches what is measured.
    """
    linked = _ui_api_linked_engine()
    pinned = _pinned_cli("onepipeline.version")
    if DECLARED_UI_ENGINE_DIVERGENCE is not None:
        declared = (DECLARED_UI_ENGINE_DIVERGENCE.linked, DECLARED_UI_ENGINE_DIVERGENCE.pinned)
        assert declared == (linked, pinned), (
            f"DECLARED_UI_ENGINE_DIVERGENCE names {UI_API_DISTRIBUTION} linking onepipeline "
            f"{declared[0]} against the pinned {declared[1]}, while {linked} against {pinned} "
            "is measured: reconcile the pins and set it back to None, or restate it"
        )
        return
    assert linked == pinned, (
        f"the adopted {UI_API_DISTRIBUTION} links onepipeline {linked} while "
        f"config/onepipeline.version adopts {pinned}, so the DAG Observatory would read "
        f"every run with {linked} — this reader's own engine — while every dispatch on this "
        f"host wrote its records with {pinned}. Move `config/onepipeline-ui.version` to a "
        f"release linking {pinned}, "
        "or hold the engine pin until one exists; see AGENTS.md's 'Which pin governs a "
        "dispatch' and docs/dag-ui.md's 'Which release is answering'"
    )


#: The bus crate the agent stack's vocabulary and the note contract used to live in,
#: deleted by onemessagebus 0.9.0: the envelope, `Source` and filter moved to
#: onepipeline's `src/vocabulary.rs`, `Phase` to onevcs, and the note to onejudge.
RETIRED_BUS_AGENT_CRATE = "onemessagebus-agent"


def _sbom_crates(distribution: str) -> set[str]:
    """Every crate name `distribution`'s one CycloneDX SBOM declares it links."""
    document = json.loads(npm_sbom(distribution).read_text("utf-8"))
    return {component["name"] for component in document["components"]}


@pytest.mark.parametrize("distribution", [ENGINE_DISTRIBUTION, UI_API_DISTRIBUTION])
def test_no_linked_engine_uses_the_retired_bus_agent_crate(
    distribution: str,
) -> None:
    """Re-adopting a release that still links `onemessagebus-agent` fails here.

    Both packages carrying an engine — the launcher's, which drives every dispatch, and the
    read API's, which reads what it wrote — are read, because either one linking the
    crate is a build resolving two owners of the agent envelope, and that is what the
    move off the bus existed to end. The bus core it sat over must still be linked,
    so an SBOM that simply stopped listing the bus cannot pass for one that dropped the
    agent crate.
    """
    linked = _sbom_crates(distribution)

    assert "onemessagebus" in linked, (
        f"{distribution}'s SBOM declares no onemessagebus core, so it cannot say what "
        "carries a journal envelope; re-read the adopted release"
    )
    assert RETIRED_BUS_AGENT_CRATE not in linked, (
        f"{distribution}'s SBOM still links {RETIRED_BUS_AGENT_CRATE}, which onemessagebus "
        "0.9.0 deleted; adopt a release that takes the agent vocabulary from onepipeline, "
        "onevcs and onejudge instead"
    )


#: The YAML crates that are, or wrap, a machine translation of libyaml's C into Rust, which
#: nobody maintains: the advisory that retired them names each one. The adopted engine
#: and llmlint read YAML with `serde-saphyr` instead, and a later adoption that brings any
#: of these back — through the engine itself or a sibling it links — is refused here, by
#: the installed package's own bill of materials, rather than found by an audit this host
#: never runs.
BANNED_YAML_CRATES = frozenset(
    {
        "libyml",
        "serde_norway",
        "serde_yaml",
        "serde_yaml_ng",
        "serde_yml",
        "unsafe-libyaml",
        "unsafe-libyaml-norway",
    }
)


def _sbom_path(installed: importlib.metadata.Distribution, subject: str) -> Path:
    """The one CycloneDX SBOM an installed wheel ships under its `dist-info/sboms/`."""
    sboms = [entry for entry in (installed.files or ()) if SBOM_DIRECTORY in Path(entry).parts]
    assert len(sboms) == 1, (
        f"{subject} must ship exactly one SBOM for what it links to be read from; "
        f"found {[str(entry) for entry in sboms]}"
    )
    return Path(str(installed.locate_file(sboms[0])))


def refuse_libyaml_translations(sbom: Path, subject: str) -> None:
    """Fail naming each banned YAML crate `sbom` declares, as `name@version`.

    Every component is read, not only the direct dependencies: a libyaml translation a
    sibling brings in is linked into the same binary as one the subject names itself.
    """
    document = json.loads(sbom.read_text("utf-8"))
    banned = sorted(
        f"{component['name']}@{component['version']}"
        for component in document["components"]
        if component["name"] in BANNED_YAML_CRATES
    )
    assert not banned, (
        f"{subject}'s SBOM ({sbom}) declares {', '.join(banned)}: a libyaml translation is "
        "linked again. Adopt a release that reads YAML without one, or hold the pin"
    )


def _installed_llmlint() -> importlib.metadata.Distribution:
    """The `llmlint-cli` this host's `uv tool` directory holds, or a skip naming where."""
    tool_dir = host_tool_dir()
    installed = installed_llmlint(tool_dir)
    if installed is None:
        pytest.skip(
            f"no {LLMLINT_DISTRIBUTION} is installed under {tool_dir / LLMLINT_DISTRIBUTION}; "
            "run 'just setup-llmlint' to install the release its floor names"
        )
    return installed


def _guarded_sbom(subject: str) -> Path:
    """The installed SBOM the guard reads for `subject`."""
    if subject == LLMLINT_DISTRIBUTION:
        return _sbom_path(_installed_llmlint(), subject)
    return npm_sbom(subject)


def _with_component(sbom: Path, crate: str, copy: Path) -> Path:
    """A copy of `sbom` declaring `crate` as one more component, shaped like its others."""
    document = json.loads(sbom.read_text("utf-8"))
    version = "0.0.1"
    reference = f"registry+https://github.com/rust-lang/crates.io-index#{crate}@{version}"
    document["components"].append(
        {
            **document["components"][0],
            "bom-ref": reference,
            "name": crate,
            "version": version,
            "purl": f"pkg:cargo/{crate}@{version}",
        }
    )
    document.setdefault("dependencies", []).append({"ref": reference, "dependsOn": []})
    copy.write_text(json.dumps(document), encoding="utf-8")
    return copy


def test_the_adopted_engine_links_no_libyaml_translation() -> None:
    """The engine every dispatch runs declares none of the banned YAML crates."""
    refuse_libyaml_translations(_guarded_sbom(ENGINE_DISTRIBUTION), ENGINE_DISTRIBUTION)


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] `reads_checkouts` is this
# repository's tier mechanism rather than a shortcut around one: it routes a test to the
# uncached target `orchestrator:test-checkouts`, which exists because no key over this
# workspace can describe the host's `uv tool` directory the installed llmlint lives in.
# `tests/tree_scans/test_nx_cache_scope.py` holds the selectors to a partition of the suite.
@pytest.mark.reads_checkouts
def test_the_installed_llmlint_links_no_libyaml_translation() -> None:
    """The llmlint `scripts/setup-llmlint.sh` installed declares none of them either."""
    refuse_libyaml_translations(_guarded_sbom(LLMLINT_DISTRIBUTION), LLMLINT_DISTRIBUTION)


@pytest.mark.parametrize(
    "subject",
    [
        ENGINE_DISTRIBUTION,
        pytest.param(LLMLINT_DISTRIBUTION, marks=pytest.mark.reads_checkouts),
    ],
)
@pytest.mark.parametrize("crate", sorted(BANNED_YAML_CRATES))
def test_the_guard_refuses_an_sbom_declaring_a_banned_yaml_crate(
    subject: str, crate: str, tmp_path: Path
) -> None:
    """Each banned crate added to a copy of the installed SBOM is refused by its name.

    The copy is the real document with one component more, so what this proves is that
    the guard above reads the shape these packages actually publish, not a fixture's.
    """
    copy = _with_component(_guarded_sbom(subject), crate, tmp_path / "sbom.cyclonedx.json")

    with pytest.raises(AssertionError) as refused:
        refuse_libyaml_translations(copy, subject)

    message = str(refused.value)
    assert f"{crate}@0.0.1" in message, message
    assert not [other for other in BANNED_YAML_CRATES - {crate} if f"{other}@" in message], (
        f"the refusal names a crate the copy did not add: {message}"
    )


# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]


def test_the_engine_links_one_oneharness_core_for_every_dependent() -> None:
    """Which dependent brings which core — asserted as the mapping, not as a count.

    The turn-running engine is the one crate here that `config/oneharness.version`
    cannot answer for: that pin is a release of the *CLI* the wrapper scripts and the
    smoke spawn, and this is the library a dispatched member's turn runs through.

    Gated as the whole mapping because every cheaper shape is wrong in a way that
    matters. A floor passes a build that dropped a dependent's core entirely. A bare
    "they all agree" passes a build where every dependent moved together. What an
    operator needs to be told is which dependent brings which, because that is what
    says whether a fix landing in `oneharness` reaches a dispatched member's agent
    side, its judge side, or neither — and that question is the same one whether the
    dependents agree on a core or split over two, which is why this half of the gate
    survived the split collapsing untouched.
    """
    brought = _linked_by_dependent(UNRECONCILABLE_PIN.crate)

    assert brought == tuple(sorted(LINKED_HARNESS_CORES)), (
        f"the adopted engine resolves {UNRECONCILABLE_PIN.crate} as {brought}, and this "
        f"repository is written against {LINKED_HARNESS_CORES}. Re-read what a dispatched "
        f"turn runs through — `config/{UNRECONCILABLE_PIN.pin}.version` answers for the CLI "
        "and not for this — and update the pin table's oneharness row in the same change"
    )


def test_the_oneharness_pin_names_an_artifact_the_engine_does_not_link() -> None:
    """Why that pin can never join `RECONCILED_PINS`, asserted rather than asserted-of.

    This replaces a `len(cores) > 1` check that read the *count* of linked cores as
    the reason, and whose failure message told a reader who met one core to retire
    `UNRECONCILABLE_PIN` into `RECONCILED_PINS`. Re-measured 2026-08-25 on this host's
    installed wheels, that instruction is wrong: the engine does link one core now,
    and the pin still cannot be reconciled, because `config/oneharness.version` names
    the `oneharness-cli` wheel and the linked crate is `oneharness-core`. Those are
    separate artifacts on separate cadences — the installed CLI read 0.11.2 and its
    own SBOM declared the core it is compiled against as 0.12.1 — so an equality
    between them would assert that two artifacts carry one number.

    So the property gated is the one that was always the real reason and was only ever
    approximated by the count: nothing named `oneharness` is a crate the engine links,
    so there is no release for that pin to equal. This fails on the day the engine
    starts linking such a crate, which is the one thing that would make reconciliation
    meaningful — and it goes on holding while the CLI and the core happen to carry the
    same number, which they have done before and which proves nothing either way.
    """
    linked = _linked_versions()
    reconcilable = {
        crate: sorted(versions)
        for crate, versions in linked.items()
        if crate == UNRECONCILABLE_PIN.pin
    }

    assert not reconcilable, (
        f"the adopted engine now links {reconcilable}, so config/"
        f"{UNRECONCILABLE_PIN.pin}.version finally has a release of its own artifact to "
        f"be held to. Re-read whether it can join RECONCILED_PINS — note that "
        f"{UNRECONCILABLE_PIN.crate} beside it is still a different artifact and is not "
        "what that pin names"
    )


#: The sibling CLI wheels this host installs beside the engine, each of which links
#: `oneharness-core` on its own account. Named rather than derived because what is being
#: reconciled is a claim about *these* artifacts: the standalone CLI a recipe spawns is
#: published from the same repository as the crate the engine links, and is not evidence
#: about it.
SIBLING_CLI_DISTRIBUTIONS = ("oneagentgraph-cli", "onejudge-cli")


def _sibling_core(distribution: str) -> str:
    """The `oneharness-core` one installed sibling CLI wheel was compiled against."""
    installed = importlib.metadata.distribution(distribution)
    sboms = [entry for entry in (installed.files or ()) if SBOM_DIRECTORY in Path(entry).parts]
    assert len(sboms) == 1, (
        f"{distribution} must ship exactly one SBOM for the core it was built against to "
        f"be read from; found {[str(entry) for entry in sboms]}"
    )
    document = json.loads(Path(str(installed.locate_file(sboms[0]))).read_text("utf-8"))
    declared = {
        str(component["version"])
        for component in document["components"]
        if component["name"] == UNRECONCILABLE_PIN.crate
    }
    assert len(declared) == 1, (
        f"{distribution}'s SBOM declares {UNRECONCILABLE_PIN.crate} at "
        f"{sorted(declared) or 'no version'}; this repository's prose compares one "
        "version of it against the engine's, which nothing here can reconcile against that"
    )
    return declared.pop()


def test_a_siblings_own_cli_wheel_is_not_evidence_about_what_a_dispatch_runs() -> None:
    """Each sibling CLI's own core, against the one the engine resolved for that crate.

    The sentence this backs is the sharpest form of the whole module's subject: the
    `oneagentgraph` and `onejudge` a dispatch runs are compiled *into the engine*,
    and this host also installs each of them as a standalone CLI whose wheel resolved its
    own `oneharness-core`. Those two numbers are free to differ, and have on every
    adoption recorded here but one — so a reader who measured the sibling's own wheel
    would be measuring an artifact no dispatch loads. On this adoption both pairs
    coincide: `onejudge-cli` and `oneagentgraph-cli` each resolved 0.36.0, the core the
    engine links for them — a coincidence and not a contract.

    Written as the pairing rather than as an inequality. An inequality would go green on
    a build where both moved together, which is the reading it exists to deny, and would
    fail the day the two coincide — a coincidence, not a regression. What fails here is
    either number moving, which is the prompt to re-read the paragraph that quotes them.
    """
    engine = {resolved.dependent: resolved.core for resolved in LINKED_HARNESS_CORES}
    measured = {
        distribution: (
            _sibling_core(distribution),
            engine[distribution.removesuffix("-cli")],
        )
        for distribution in SIBLING_CLI_DISTRIBUTIONS
    }

    assert measured == {
        "oneagentgraph-cli": ("0.36.0", "0.36.0"),
        "onejudge-cli": ("0.36.0", "0.36.0"),
    }, (
        f"this host measures (sibling CLI wheel's own core, engine's core) as {measured}, "
        "not the pair this check was written against. Re-read what is installed now and "
        "update the pair in the same change"
    )


@pytest.mark.parametrize(
    ("crate", "floor", "carries"),
    [
        (
            "onevcs",
            POLICY_GATED_ONEVCS_FLOOR,
            "gates the merge train on the resolved policy and reads required checks off the host",
        ),
        ("onevcs", FULL_FILE_EXPORT_ONEVCS_FLOOR, "exports binary and Git LFS files in full"),
        ("oneagentgraph", TURN_PROVENANCE_FLOOR, "stamps every turn with who authored it"),
        (
            "onejudge",
            SUPERVISOR_REASK_FLOOR,
            "re-asks an unparseable supervisor answer instead of failing the member",
        ),
        (
            UNRECONCILABLE_PIN.crate,
            CLAUDE_LOGIN_CLASSIFICATION_CORE_FLOOR,
            "classifies a Claude login refusal as authentication rather than rate limiting",
        ),
        (
            "onevcs",
            HELD_PUBLICATION_ONEVCS_FLOOR,
            "holds a branch for its out-of-band publication, releases its finished "
            "workspace and resumes a verified open change at its hosted checks",
        ),
        (
            UNRECONCILABLE_PIN.crate,
            FAILED_TOOL_CALL_CORE_FLOOR,
            "marks a failed Claude tool call `failed` in its normalized status",
        ),
        (
            UNRECONCILABLE_PIN.crate,
            PLUGINS_OFF_CORE_FLOOR,
            "launches Codex with plugins off unless a config opts in",
        ),
        (
            UNRECONCILABLE_PIN.crate,
            SHARED_APP_SERVER_CORE_FLOOR,
            "shares one pooled Codex app-server across concurrent dispatches",
        ),
        (
            "onevcs",
            REMOVALS_PASS_ONEVCS_FLOOR,
            "never refuses a removal at the public boundary check",
        ),
        (
            "oneagentgraph",
            SCHEDULED_NOTES_ONEAGENTGRAPH_FLOOR,
            "carries `run::Request::follow_events` and `scheduled_notes`, "
            "a reset waiting a whole interval",
        ),
        (
            "onepipeline",
            JOURNAL_FOLLOWING_ENGINE_FLOOR,
            "passes the run's journal to its observer graph",
        ),
        (
            "onepipeline",
            BUILT_IN_RESET_REMOVED_ENGINE_FLOOR,
            "restarts no observer clock on a surface read, leaving `reset_on` the only reset",
        ),
        (
            "onepipeline",
            RULING_PROVENANCE_ENGINE_FLOOR,
            "records and renders whose ruling a dispatch reads, and lets it decline a manager's",
        ),
    ],
    ids=(
        "onevcs",
        "onevcs-full-file-export",
        "oneagentgraph",
        "onejudge",
        UNRECONCILABLE_PIN.crate,
        "onevcs-held-publication",
        f"{UNRECONCILABLE_PIN.crate}-failed-tool-call",
        f"{UNRECONCILABLE_PIN.crate}-plugins-off",
        f"{UNRECONCILABLE_PIN.crate}-shared-app-server",
        "onevcs-removals-pass",
        "oneagentgraph-scheduled-notes",
        "onepipeline-journal-following",
        "onepipeline-built-in-reset-removed",
        "onepipeline-ruling-provenance",
    ),
)
def test_the_linked_sibling_carries_this_plans_change_to_it(
    crate: str, floor: Release, carries: str
) -> None:
    """Each linked sibling is at or past the release whose source carries the change.

    The number is the gate; the reading is the evidence, and it is written beside each
    floor above — the change request, its commit, and the symbols the source carries
    from that release on. Held on the *linked* copy because that is what a dispatch runs:
    an engine that reconciled perfectly against unfixed siblings would leave every pin
    reading current with none of this in force, which is the failure this repository
    has recorded twice. The engine's own row is read as its SBOM's subject, because an
    SBOM declares what a build links and not the build itself.
    """
    linked = _engine_release() if crate == "onepipeline" else Release.parse(_linked_version(crate))

    assert linked >= floor, (
        f"the adopted engine links {crate} {linked}, below the {floor} that {carries}; "
        "the pins reconcile and the change is not in force"
    )


@pytest.mark.parametrize(
    ("crate", "floor", "carries"),
    [
        (
            "onevcs",
            NO_VERDICT_ONEVCS_FLOOR,
            "reads a cancelled required check as no verdict and accepts an acknowledged baseline",
        ),
        (
            "onejudge",
            NAMED_ARTIFACTS_ONEJUDGE_FLOOR,
            "names the `user.artifacts` a judge reads directly",
        ),
        (
            "oneagentgraph",
            ARTIFACTS_ONEAGENTGRAPH_FLOOR,
            "links the onejudge that knows `user.artifacts`",
        ),
    ],
    ids=("onevcs", "onejudge", "oneagentgraph"),
)
def test_the_linked_sibling_carries_the_issue_1004_fix_to_it(
    crate: str, floor: Release, carries: str
) -> None:
    """Each linked sibling is at or past the release carrying that plan's fix to it.

    Held on the *linked* copy for the reason the test above gives: the CLI pins can all
    read current over an engine that resolved the siblings from before these fixes, and a
    dispatch would then spend a publication on a cancelled check and hand a judge no
    artifact while nothing on this host said so.
    """
    linked = Release.parse(_linked_version(crate))

    assert linked >= floor, (
        f"the adopted engine links {crate} {linked}, below the {floor} that {carries}; "
        "the pins reconcile and the fix is not in force"
    )


def test_the_installed_oneharness_cli_is_built_from_a_core_carrying_the_chain_classification() -> (
    None
):
    """The CLI the wrapper scripts and the smoke spawn is held to the same core floor.

    It is a separate artifact from the core the engine links — `config/oneharness.version`
    names the `oneharness-cli` wheel — so the engine's floor says nothing about it, and
    it is read from that wheel's own SBOM the way the sibling CLIs are read below.
    """
    built_from = Release.parse(_sibling_core("oneharness-cli"), "oneharness-cli's SBOM")

    assert built_from >= CHAIN_CLASSIFICATION_CORE_FLOOR, (
        f"the installed oneharness-cli is built from {UNRECONCILABLE_PIN.crate} {built_from}, "
        f"below the {CHAIN_CLASSIFICATION_CORE_FLOOR} that decides and attributes what an "
        "unclassified fallback failure stops; a wrapper-spawned turn's stopped chain would "
        "read as it did before"
    )


def test_the_installed_oneharness_cli_is_built_from_a_core_launching_codex_with_plugins_off() -> (
    None
):
    """The CLI's own core is held to the plugins-off floor the engine's linked core is.

    The engine's linked core answers for a dispatch's in-process turns only; the usage
    probes, the wrapper scripts and onejudge's spawning seam start Codex through the
    `oneharness-cli` wheel this pin names, so that road is held on that wheel's SBOM.
    """
    built_from = Release.parse(_sibling_core("oneharness-cli"), "oneharness-cli's SBOM")

    assert built_from >= PLUGINS_OFF_CORE_FLOOR, (
        f"the installed oneharness-cli is built from {UNRECONCILABLE_PIN.crate} {built_from}, "
        f"below the {PLUGINS_OFF_CORE_FLOOR} that launches Codex with plugins off; every "
        "usage probe and wrapper-spawned Codex turn downloads the plugin catalog on start"
    )


def test_the_installed_oneharness_cli_is_built_from_a_core_sharing_one_codex_app_server() -> None:
    """The CLI's own core is held to the shared app-server floor the engine's linked core is.

    onejudge's spawning seam and the wrapper scripts start Codex through this wheel, so
    below the floor each of those turns would start an app-server of its own while a
    dispatch's in-process turns shared one.
    """
    built_from = Release.parse(_sibling_core("oneharness-cli"), "oneharness-cli's SBOM")

    assert built_from >= SHARED_APP_SERVER_CORE_FLOOR, (
        f"the installed oneharness-cli is built from {UNRECONCILABLE_PIN.crate} {built_from}, "
        f"below the {SHARED_APP_SERVER_CORE_FLOOR} that shares one Codex app-server across "
        "concurrent dispatches; every wrapper-spawned Codex turn would start its own server"
    )


# Everything above is an *internal* consistency check: the pins in `config/` against
# the bill of materials of the engine this host installed. It is silent about the one
# question an adoption starts from — whether that release is the newest the registry
# publishes — so a host a release cycle behind reads exactly like a host that is
# current, on every gate run, for as long as nobody thinks to look.
#
# So the reading is taken and *reported*, never enforced. Adopting a release is a
# manager's decision made between runs, on evidence about what the release changed; a
# gate that failed on the registry moving would fail this repository on somebody else's
# publish, with nothing in this tree to fix. The reading belongs in the uncached tier
# for the same reason `tests/test_credential_dialect_drift.py` does: it reconciles
# against state outside this workspace, and a memo keyed on this tree would replay a
# green across the very registry move it exists to notice.

#: Where a package's published releases are read from: npmjs.com's registry, which this
#: host installs the engine from, and whose package document names each release as a key
#: of its `versions`.
REGISTRY_URL = "https://registry.npmjs.org/{distribution}"

#: How long this reading waits on the registry. Short deliberately: an unreachable
#: registry is one of this reading's ordinary answers, and a check that reports rather
#: than enforces has no business holding the tier open for a network.
REGISTRY_TIMEOUT_SECONDS = 20

#: The only release spellings this reading orders. A pre-release or a post-release is
#: skipped rather than parsed, because ordering it correctly is `packaging`'s job and
#: getting it wrong here would turn a report into a wrong report.
RELEASE_SPELLING = re.compile(r"^\d+\.\d+\.\d+$")


class RegistryReading(NamedTuple):
    """What the registry says about the engine this host installed.

    ``newest`` is `None` when the registry could not be read at all, which is a third
    answer rather than "not behind": an unreachable registry has said nothing about the
    world, exactly as an unanswered release probe has not said a release is missing.
    """

    distribution: str
    installed: Release
    newest: Release | None
    unread: str | None

    @property
    def behind(self) -> bool:
        """Whether the registry publishes a release later than the installed one."""
        return self.newest is not None and self.newest > self.installed

    def sentence(self) -> str:
        """The reading, as the one line an operator is shown."""
        if self.newest is None:
            return (
                f"{self.distribution} {self.installed} is installed and the registry "
                f"could not be read ({self.unread}), so nothing here says whether a "
                "later release exists"
            )
        if self.behind:
            return (
                f"{self.distribution} {self.installed} is installed and npm publishes "
                f"{self.newest}; the pins in config/ are reconciled against the older "
                "release, so adopting is a decision to make between runs"
            )
        return f"{self.distribution} {self.installed} is installed and is the newest npm publishes"


class RegistryReadingWarning(UserWarning):
    """The category the reading is reported under, whichever of its three answers it is.

    Named for the reading rather than for one of its answers: the same category carries
    "current", "behind", and "the registry could not be read", and a reader filtering on
    a lag-shaped name would miss the two that are not lag.

    A warning rather than a failure or a bare `print`: pytest lists it in its own
    summary, so the reading reaches an operator reading a green tier — where a `print`
    reaches nobody without `-s` and a failure would fail this repository on somebody
    else's publish.
    """


def orderable_releases(distribution: str) -> tuple[tuple[Release, ...], str | None]:
    """The registry's releases this reading can order, and why it could not be read.

    Named for what it returns rather than for the registry's whole answer: a
    pre-release or a post-release is published and is deliberately not here, because
    ordering one correctly is `packaging`'s job and getting it wrong would turn a
    report into a wrong report.
    """
    try:
        with urllib.request.urlopen(  # noqa: S310 - a literal https URL, not caller input
            REGISTRY_URL.format(distribution=distribution), timeout=REGISTRY_TIMEOUT_SECONDS
        ) as answer:
            payload = json.loads(answer.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as unread:
        return (), f"{type(unread).__name__}: {unread}"
    releases = payload.get("versions")
    if not isinstance(releases, dict):
        return (), "the registry answered without a versions object"
    return (
        tuple(
            sorted(
                Release(*(int(part) for part in version.split(".")))
                for version in releases
                if RELEASE_SPELLING.match(version)
            )
        ),
        None,
    )


def registry_reading(
    distribution: str, installed: Release, published: tuple[Release, ...], unread: str | None
) -> RegistryReading:
    """Compose the reading from an installed release and what the registry published.

    Pure, and separate from the read above, so the three answers — current, behind, and
    unreadable — are each provable without a registry that happens to be in that state.
    """
    return RegistryReading(
        distribution=distribution,
        installed=installed,
        newest=published[-1] if published else None,
        unread=unread if published == () else None,
    )


# llmlint: ignore-block[test_tiers_split_by_project_not_by_marker] The marker is this
# repository's tier mechanism rather than a shortcut around one: it runs four tiers over
# one Nx project, keyed on four `nx.json` named inputs, and `reads_checkouts` is the
# selector for the *uncached* target `orchestrator:test-checkouts` — the tier that exists
# precisely because no key over this workspace can describe state outside it. A second Nx
# project would need its own key over the same nothing. `tests/tree_scans/test_nx_cache_scope.py`
# holds the four selectors to a partition of the suite, so a marker that stopped routing
# is a failing check rather than a test nothing runs.
@pytest.mark.reads_checkouts
def test_whether_the_installed_engine_is_behind_the_registry_is_read_and_reported() -> None:
    """Take the reading against the real registry, and report it without enforcing it.

    The gates above hold this host's pins to what the installed engine linked and say
    nothing about whether that release is current — which is the question an adoption
    starts from. This asks it every time the uncached tier runs, and the only thing it
    asserts is that an answer was produced: being behind is news for a manager, not a
    failure of this tree, and an unreachable registry is a third answer rather than
    evidence that nothing newer exists.
    """
    installed = Release.parse(
        npm_installed_version(ENGINE_DISTRIBUTION), f"the installed {ENGINE_DISTRIBUTION}"
    )
    published, unread = orderable_releases(ENGINE_DISTRIBUTION)
    reading = registry_reading(ENGINE_DISTRIBUTION, installed, published, unread)

    warnings.warn(reading.sentence(), RegistryReadingWarning, stacklevel=1)

    assert reading.sentence(), "the registry reading produced no sentence to report"


# llmlint: ignore-end[test_tiers_split_by_project_not_by_marker]


@pytest.mark.parametrize(
    ("published", "unread", "behind", "fragment"),
    (
        (("0.17.5", "0.18.0"), None, True, "npm publishes 0.18.0"),
        (("0.17.5",), None, False, "is the newest npm publishes"),
        ((), "URLError: unreachable", False, "the registry could not be read"),
    ),
)
def test_a_registry_answer_is_reported_in_every_shape_and_fails_nothing(
    published: tuple[str, ...], unread: str | None, behind: bool, fragment: str
) -> None:
    """All three answers produce a reading, and none of them is a failure.

    Driven over a stated registry answer rather than the real one, because the answer
    that matters most — the installed engine being behind — is the one this host is not
    in today and cannot be put into. Reporting is asserted the way an operator meets
    it: the warning is raised and caught here, which is a failure of nothing.
    """
    installed = Release.parse("0.17.5", "this journey")
    reading = registry_reading(
        ENGINE_DISTRIBUTION,
        installed,
        tuple(Release.parse(version, "this journey") for version in published),
        unread,
    )

    assert reading.behind is behind, reading
    assert fragment in reading.sentence(), reading.sentence()

    with warnings.catch_warnings(record=True) as reported:
        warnings.simplefilter("always")
        warnings.warn(reading.sentence(), RegistryReadingWarning, stacklevel=1)

    assert [str(one.message) for one in reported] == [reading.sentence()], (
        "the reading has to reach an operator as a report; a behind-the-registry answer "
        "that failed the tier would fail this repository on somebody else's publish"
    )


#: The wheel this host installs the follow-up loop from, at `config/onefollowup.version`.
#: It links the plan store as the `onetaskgraph-*` crate family rather than spawning a CLI,
#: so every ticket, draft and comment it reads or writes goes through that linked release.
ONEFOLLOWUP_DISTRIBUTION = "onefollowup-cli"


def linked_onetaskgraph(sbom: Path) -> dict[str, str]:
    """Each `onetaskgraph-*` crate the SBOM at ``sbom`` declares, mapped to its release."""
    document = json.loads(sbom.read_text("utf-8"))
    return {
        str(component["name"]): str(component["version"])
        for component in document["components"]
        if str(component["name"]).startswith(RECONCILED_FAMILIES["onetaskgraph"])
    }


def refuse_a_foreign_plan_store(
    sbom: Path, pinned: str, declared: Divergence | None = None
) -> None:
    """Fail unless every `onetaskgraph-*` crate ``sbom`` declares is release ``pinned``, or
    the pair ``declared`` names exactly.

    onefollowup's every store access is a call into its linked plan store, so a
    follow-up batch filed through a release other than the one `config/onetaskgraph.version`
    adopts writes records this host's own `just plans` reads through another release.
    """
    family = linked_onetaskgraph(sbom)
    assert family, (
        f"{ONEFOLLOWUP_DISTRIBUTION}'s SBOM ({sbom}) declares no onetaskgraph-* crate, so "
        "which plan store it writes through cannot be read; surface the gap to its producer"
    )
    if declared is not None:
        assert (set(family.values()), pinned) == ({declared.linked}, declared.pinned), (
            f"the declared {ONEFOLLOWUP_PLAN_STORE} divergence was written against linked "
            f"{declared.linked} / pinned {declared.pinned}, and this host measures {family} / "
            f"{pinned}. Re-read whether it still holds — {declared.because} — and reconcile "
            "the pin or re-declare it against the pair that is really there"
        )
        return
    assert set(family.values()) == {pinned}, (
        f"{ONEFOLLOWUP_DISTRIBUTION} links {family} while config/onetaskgraph.version "
        f"adopts {pinned}. Adopt the onefollowup release linking {pinned}, or move both pins "
        "together"
    )


def _onefollowup_sbom() -> Path:
    """The SBOM the installed `onefollowup-cli` wheel ships."""
    return _sbom_path(
        importlib.metadata.distribution(ONEFOLLOWUP_DISTRIBUTION), ONEFOLLOWUP_DISTRIBUTION
    )


def test_the_installed_onefollowup_is_the_pinned_release() -> None:
    """The lock installs `onefollowup-cli` at the release `config/onefollowup.version` names."""
    assert importlib.metadata.version(ONEFOLLOWUP_DISTRIBUTION) == _pinned_cli(
        "onefollowup.version"
    )


def test_the_installed_onefollowup_links_the_pinned_plan_store() -> None:
    """Every onetaskgraph crate onefollowup links is the release this host pins."""
    refuse_a_foreign_plan_store(
        _onefollowup_sbom(),
        _pinned_cli("onetaskgraph.version"),
        DECLARED_DIVERGENCES.get(ONEFOLLOWUP_PLAN_STORE),
    )


def test_an_onefollowup_linking_another_plan_store_is_refused(tmp_path: Path) -> None:
    """A copy of the real SBOM whose plan store moved one release is refused, naming both."""
    document = json.loads(_onefollowup_sbom().read_text("utf-8"))
    moved = "0.0.1"
    for component in document["components"]:
        if str(component["name"]).startswith(RECONCILED_FAMILIES["onetaskgraph"]):
            component["version"] = moved
    copy = tmp_path / "onefollowup.cyclonedx.json"
    copy.write_text(json.dumps(document), encoding="utf-8")
    pinned = _pinned_cli("onetaskgraph.version")

    with pytest.raises(AssertionError) as refused:
        refuse_a_foreign_plan_store(copy, pinned)

    assert moved in str(refused.value)
    assert f"adopts {pinned}" in str(refused.value)


def test_a_declared_onefollowup_divergence_holds_only_for_the_pair_it_names(
    tmp_path: Path,
) -> None:
    """A declaration written against another linked release is refused, naming both pairs,
    so it cannot outlive the onefollowup release it was declared against."""
    document = json.loads(_onefollowup_sbom().read_text("utf-8"))
    moved = "0.0.1"
    for component in document["components"]:
        if str(component["name"]).startswith(RECONCILED_FAMILIES["onetaskgraph"]):
            component["version"] = moved
    copy = tmp_path / "onefollowup.cyclonedx.json"
    copy.write_text(json.dumps(document), encoding="utf-8")
    pinned = _pinned_cli("onetaskgraph.version")
    stale = Divergence(linked="0.0.0", pinned=pinned, because="a release long gone")

    with pytest.raises(AssertionError) as refused:
        refuse_a_foreign_plan_store(copy, pinned, stale)

    assert "linked 0.0.0" in str(refused.value) and moved in str(refused.value)
    refuse_a_foreign_plan_store(copy, pinned, stale._replace(linked=moved))
