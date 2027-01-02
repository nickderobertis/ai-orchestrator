"""The engine this host pins carries every engine-side fix of the plans that changed it.

Nine of the supervision-window plan's nodes landed in `onepipeline` rather than here, and
five of the root-causes plan's after it, and none of them is in force on this host until
`config/onepipeline.version` names a release whose history contains it. The pin is one
number, and a number says nothing about *which* landings it carries: release-plz cuts a
release from whatever is on the base when it cuts it, so a release published between two
of these landings carries some and not the others, reads as current, and leaves a
supervisor believing repairs are in force that nothing installed here can perform.

So the landings are recorded, one row per node, by the commit each produced — and the
adopted release's own history is asked whether it contains them. History rather than a
release note: a note is written by whoever wrote it, and what decides whether a fix is in
a release is whether the commit is an ancestor of that release's tag.

**A landing the adopted release is known not to carry is declared, not omitted.** A
release is cut from whatever is on the base when release-plz cuts it, so the release
adopted on a day a plan's last landing merged can carry every landing but that one; the
pin then reads current while one repair is not in force. `AWAITING_RELEASE` names each
such landing with the release PR that carries it, and the gate holds it to being
*absent* from the adopted release — so the next bump, which will carry it, fails here
until the row is moved into `LANDINGS`, rather than inheriting a declaration that says a
repair is missing when it is not.

**What this cannot say is whether a row is complete.** Nothing here knows the plan; the
rows are what the run that made them recorded, node by node, and a tenth engine node
nobody added would go unnoticed. That is the same gap `tests/manager_guidance/test_dated_claims.py`
records about the test a paragraph names, and the reviewer reading the plan beside this
table is the judge of it. What it *can* say — and what no reader can hold in their head —
is that this release carries all nine of these rather than five of them.

llmlint: ignore-file[shell_test_tiers_stay_split,test_tiers_split_by_project_not_by_marker] This
module's project, the root `orchestrator`, splits its tiers by pytest marker over the keys of its
four targets. The subject here is a registered checkout of another repository, which lives outside
this workspace and so outside every one of those keys — hence `reads_checkouts`, the uncached tier,
where a memo cannot replay a green across the upgrade this exists to catch. A project of its own
would need a key over the same nothing.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
from published_tools import PUBLISHED_TOOLS
from registered_checkouts import discover_checkouts

pytestmark = pytest.mark.reads_checkouts

#: The engine whose history is asked, and the pin that names the release asked about.
ENGINE = "onepipeline"
ENGINE_VERSION_FILE = "onepipeline.version"


class Landing(NamedTuple):
    """One engine-side node of the plan, and the commit its work landed as."""

    #: The node id, as the plan and the run's journal spell it. Retries appended `-2`
    #: and `-3` to that id and are deliberately not recorded: what landed is one commit
    #: per node whatever it took to get there, and a row per attempt would be a record
    #: of this host's scheduling rather than of the engine's history.
    node: str
    #: The change request it published as, for a reader who wants the discussion.
    change_request: int
    #: The commit on the engine's base branch. This is what is asked of the history:
    #: the squash `onevcs` and GitHub between them left, which is the only object that
    #: exists on the base at all — the branch's own commits do not survive the squash.
    commit: str
    #: What that landing did, so a row is legible without opening the change request.
    did: str


#: The engine landings that make this host's manager wake budget enforceable.
WAKE_BUDGET_LANDINGS = (
    Landing(
        "op-decision-discharge", 591, "a36a02f", "answer a decision when an edit removes its node"
    ),
    Landing("op-guard-wake-budget", 592, "88c1e9d", "hold owed runs to a wake budget until closed"),
    Landing(
        "op-watch-wake", 599, "7d54c35", "wake on every planner surface and summarise a deadline"
    ),
)


#: Every engine-side node of the supervision-window plan, in the order its work landed.
SUPERVISION_WINDOW_LANDINGS = (
    Landing(
        node="op-loader-policy",
        change_request=211,
        commit="6c18f7e",
        did=("refuse at load what a node's publication policy would refuse after the dispatch"),
    ),
    Landing(
        node="op-scheduling",
        change_request=213,
        commit="ab34b1c",
        did="decide a node's dependents from its outcome, not from its status alone",
    ),
    Landing(
        node="op-release-correlation",
        change_request=214,
        commit="a6c2b7d",
        did="record the landing a manager settles from, and latch a hold once satisfied",
    ),
    Landing(
        node="op-state-checkpoint",
        change_request=217,
        commit="4db4e7e",
        did="fold a run's state from a checkpoint instead of replaying its whole journal",
    ),
    Landing(
        node="op-watch-selector",
        change_request=219,
        commit="b685b79",
        did="return on a validated event selector instead of on a clock",
    ),
    Landing(
        node="op-verification-truth",
        change_request=220,
        commit="cae426d",
        did="resolve every platform package before verifying the launcher",
    ),
    Landing(
        node="op-envelope-and-activity",
        change_request=221,
        commit="954f04e",
        did="apply a command envelope whole, and make the records it writes say what they mean",
    ),
    Landing(
        node="op-driver-records",
        change_request=223,
        commit="0d01f56",
        did="guarantee a handed-off edit is applied, and date the surface it hands out",
    ),
    Landing(
        node="engine-5",
        change_request=225,
        commit="4cd9c52",
        did=(
            "serve run listings from the summary document, and report which owned runs "
            "nothing watches"
        ),
    ),
)


#: Every engine-side node of the root-causes plan that the adopted release carries, in the
#: order its work landed. `op-resolve-siblings` settled `no-changes`: the resolutions it
#: was to move had been moved by #235 (`onevcs` 0.21.0 with its testing crate) and #236
#: (`oneagentgraph` 0.3.17 at the time, `onejudge` 0.8.1, `oneharness-core` 0.13.1) before it was
#: dispatched, so its row names the landing that carried the version-control move, which
#: is the one 0.27.2 lacked.
ROOT_CAUSES_LANDINGS = (
    Landing(
        node="op-cross-platform",
        change_request=228,
        commit="6da8d8a",
        did="have a spawned child announce itself instead of waiting on a fixed deadline",
    ),
    Landing(
        node="op-settlement-and-death",
        change_request=229,
        commit="aab7e75",
        did=(
            "clear a park wherever a node settles, and report an empty branch and an "
            "unnamed failure"
        ),
    ),
    Landing(
        node="op-channel-log",
        change_request=227,
        commit="bbee552",
        did="make the surface log the record and the queue a projection of it",
    ),
    Landing(
        node="op-resolve-siblings",
        change_request=235,
        commit="fac6ff7",
        did=(
            "link the onevcs 0.21.0 that gates on the configured policy and reports the "
            "required checks, beside its testing crate"
        ),
    ),
)

#: The engine half of turn provenance: a manager note told from a supervisor turn by the
#: engine, and carried across a publication-failure re-dispatch. Held here because the
#: producer's half — the `origin` stamp
#: `tests/e2e/launch_monitor_observer/test_worker_start_directory_e2e.py` observes on a real
#: dispatch — reads as the whole repair while the engine that acts on it is missing.
NOTE_PROVENANCE_LANDINGS = (
    Landing(
        node="op-note-provenance",
        change_request=231,
        commit="2177b9c",
        did="tell a manager note from a supervisor turn, and carry one across a re-dispatch",
    ),
)

#: The engine half of https://github.com/nickderobertis/ai-orchestrator/issues/855's first
#: fix: the settlement write-back's `project copy` allowed a deadline scaled by the items it
#: writes rather than a fixed minute. `root-causes-539-fixes` settled 18/18 with its board
#: behind it because a 34-item copy outgrew that minute, and a pin naming a release without
#: this landing leaves every larger plan's board to the same end.
#: onepipeline's `the_copy_deadline_is_the_budget_times_the_items_and_never_below_the_floor`
#: holds the behaviour, since the engine reads the plan store in process.
WRITEBACK_BUDGET_LANDINGS = (
    Landing(
        node="op-writeback-budget",
        change_request=248,
        commit="ac35a1b",
        did=("bound the settlement copy per item, and let a launch set the per-item budget"),
    ),
)

#: The engine half of the write-back quota plan: the settlement write-back was what spent
#: this host's GraphQL allowance, retrying a projection the store had refused on a timer
#: and copying every node of the plan to change one. `op-incremental-projection`'s work was
#: delivered by its retry, `op-incremental-projection-2`, on the same branch, and is recorded
#: under the node id for the reason `Landing.node` gives.
#: onepipeline's `tests/e2e/store.rs` holds both, since the engine reads the plan store in
#: process and no host seam can record its calls.
WRITEBACK_QUOTA_LANDINGS = (
    Landing(
        node="op-refusal-not-retried",
        change_request=285,
        commit="1395d4294c3791562f3acc5cf647188a615ae54d",
        did="report a projection the store refused once, and retry it only when the graph changes",
    ),
    Landing(
        node="op-incremental-projection",
        change_request=287,
        commit="fbb7e6c48d181805336952287664a28be6412ed2",
        did="copy only the nodes that changed, and record every attempt on the run",
    ),
)

#: The engine half of the follow-ups lifecycle plan: a launch names a success hook and a
#: failure hook, and the driver runs the one the run's ending reaches, once. `settle-hooks`'s
#: work was delivered by its retry, `settle-hooks-2`, and is recorded under the node id for
#: the reason `Landing.node` gives. `tests/run_end_hooks/test_run_end_hooks_e2e.py` observes the
#: installed engine firing both through `just orchestrate`.
FOLLOW_UPS_LIFECYCLE_LANDINGS = (
    Landing(
        node="settle-hooks",
        change_request=290,
        commit="1818aec75b87d2b0ce9d25f223004de5071705bc",
        did="run a success hook or a failure hook once when a run ends",
    ),
)

#: The four engine-side nodes of the host-fixes plan. Together they make cached test
#: inputs honest, scope hook idempotency to an ending epoch, carry the linked Claude
#: authentication classifier through a real dispatch, and make a manager's stated
#: landing authoritative everywhere this host reads it. The host journeys exercise the
#: two manager-visible changes; the linked-library gate reads the relink from the wheel.
HOST_FIXES_LANDINGS = (
    Landing(
        node="op-test-inputs-r2",
        change_request=310,
        commit="1b54297711ca640a9db31fc191757e811626efcf",
        did="declare the scripts crate tests drive and serve the label-strict store in process",
    ),
    Landing(
        node="op-hook-epoch-r2",
        change_request=311,
        commit="727a2bad025fca5987c0e7a9f9804f28e837491a",
        did="give each ending a hook epoch when an accepted edit makes the run live again",
    ),
    Landing(
        node="op-relink-oneharness-r2",
        change_request=319,
        commit="59019824d1a753a5ff550c42ed3d2d481db2e545",
        did="drive a Claude login refusal through the linked authentication classifier",
    ),
    Landing(
        node="op-stated-landing-r2",
        change_request=318,
        commit="693a91100744973d7789eb0242de43f205a4d1e0",
        did="make a stated landing authoritative in views, write-back and release evidence",
    ),
)

#: The one engine-side node of the board-reuse plan: the write-back keeps one board item
#: for the life of a node's lineage, editing it on a retry and reopening it when a
#: cancelled node is retried or requeued, instead of minting a sibling per attempt.
#: `tests/writeback_budget/test_lineage_item_reuse_e2e.py` drives the installed engine
#: through it, and `tests/test_engine_contracts.py` holds the stored shape to its source.
LINEAGE_ITEM_LANDINGS = (
    Landing(
        node="op-lineage-item",
        change_request=385,
        commit="1835e1aa2d43736b98559a461114404adaa8e698",
        did="reuse one board item for the life of a node's lineage",
    ),
)

#: The three engine-side nodes of the accepted-follow-ups plan that release anything.
#: Together they make a stopped-then-adopted run read by its adopting driver in
#: `status`, `watch` and `unwatched`, label a hook record from a superseded epoch in
#: `results`, show a release-held node as held rather than queued, keep a `published`
#: node held when a dependency cannot be resolved this pass, and relink the `onevcs`
#: whose `local-direct` squash keeps a branch's closing lines, whose `release status`
#: backfills a landing its publication never saw, and whose merge path can name a host
#: prerequisite — which the engine settles once as `infrastructure-failure` instead of
#: re-dispatching onto the same branch. The plan's fourth engine node, `op-test-fixtures`
#: (#389), is test and CI hygiene that releases nothing a host runs, so it earns no row.
#: `op-views` and `op-release-hold` were delivered by their retries, `op-views-3` and
#: `op-release-hold-4`, and are recorded under the node id for the reason
#: `Landing.node` gives. `tests/e2e/launch_monitor_observer/test_adopted_cli_fixes_e2e.py`
#: drives the two of these this host's recipes lean on hardest — the stop-then-adopt read
#: and the closing line a `local-direct` squash keeps.
ACCEPTED_FOLLOW_UPS_LANDINGS = (
    Landing(
        node="op-views",
        change_request=390,
        commit="dcdede84b09495244f35d2e88d461941caf66cde",
        did="read an adopted run as live, label superseded hooks, and report release holds",
    ),
    Landing(
        node="op-release-hold",
        change_request=386,
        commit="a537303244fa462c5ad47b59d90679624c65e85b",
        did="hold a published node whose dependency could not be resolved this pass",
    ),
    Landing(
        node="op-relink-and-route",
        change_request=394,
        commit="03253f06f24f88bdd068774d1ca607fe4e41ee6e",
        did=(
            "relink the onevcs that keeps closing lines and backfills a late landing, and "
            "settle a host-prerequisite refusal without a re-dispatch"
        ),
    ),
)

#: The two engine-side nodes of the worktree-pool plan. Together they let a launch
#: name a persistent maintenance schedule — `--maintenance-config`, which
#: `scripts/onepipeline.sh` hands every `start` as `config/onepipeline.maintenance.yaml`
#: — and hold a queued lifecycle node for its identity's workspace capacity under the
#: `workspace` hold reason, raising `workspace-wait` and requeueing on a `PoolExhausted`
#: refusal rather than settling it `infrastructure-failure`. Both link the `onevcs`
#: 0.27.0 whose pool the file `config/onevcs.workspaces.yml` sizes.
#: `onepipeline-workspace-capacity` was delivered by its retry,
#: `onepipeline-workspace-capacity-5`, and is recorded under the node id for the reason
#: `Landing.node` gives.
WORKTREE_POOL_LANDINGS = (
    Landing(
        node="onepipeline-workspace-capacity",
        change_request=401,
        commit="28fb9884a723226640f89badac1d05ed802bef2f",
        did="hold a node for workspace capacity per identity, and requeue on a pool refusal",
    ),
    Landing(
        node="onepipeline-maintenance-schedule",
        change_request=405,
        commit="759ed787a4cb6007cd796800d1fe253b4d81d960",
        did=(
            "maintain idle pool slots from the idle branch on a persistent every-duration schedule"
        ),
    ),
)

#: The two engine-side nodes of the agent-visibility plan. Together they give every
#: post-launch verb a typed library call — which is what lets `onepipeline-ui` wrap the
#: whole CLI rather than the read surface alone — group a listing by the project its runs
#: were launched from, and stamp every dispatch the engine starts with the
#: `onepipeline.*` history labels and a per-run pointer file, `oneharness-sessions.jsonl`
#: under the run root, which `onepipeline agents` reads back. Without the first, the
#: manager's views here still print one flat list of run ids; without the second, a
#: dispatch's oneharness sessions are in this host's store with nothing naming which run
#: opened them. `tests/dag_ui/test_dag_ui_serving_e2e.py` drives the grouping and the
#: ownership refusal over HTTP, and `tests/test_engine_history_vocabulary.py` holds the
#: label vocabulary this repository's prose names to the engine's own contract text.
AGENT_VISIBILITY_LANDINGS = (
    Landing(
        node="op-sdk-parity",
        change_request=402,
        commit="52e1427b018b50cc18966789d00689a2c449f3cb",
        did="give every post-launch verb a typed library call and group runs by project",
    ),
    Landing(
        node="op-agent-visibility",
        change_request=414,
        commit="0d7b7f2a9fbdcf9e61342697b5f9e009ce3e48f4",
        did=(
            "stamp every dispatch with history labels and a per-run pointer file, and "
            "read the agents it launched"
        ),
    ),
)


#: The four engine-side nodes of the second accepted-follow-ups plan. Together they make
#: the engine own the planner-channel layout and publish it as the document
#: `config/onemessagebus.yaml` links, read an older launch record's bus configuration
#: best-effort, fire the success hook when a settle carries an ended run to a different
#: terminal outcome, count a reused board item once, discard a release-wait surface its
#: hold has outlived, render an amendment as the criteria it replaces, and relink the
#: onevcs, oneagentgraph and onejudge that link the generic bus 0.8.0. `op-run-records`
#: and `op-node-surfaces` were delivered by their retries, `op-run-records-r3` and
#: `op-node-surfaces-r4`, and are recorded under the node id for the reason `Landing.node`
#: gives. `tests/run_end_hooks/test_run_end_hooks_e2e.py` drives the settle that fires the
#: success hook through `just orchestrate`, and
#: `tests/e2e/launch_monitor_observer/test_onemessagebus_cli_e2e.py` drives `just
#: channel-reply` over the linked layout.
CHANNEL_AND_RECORDS_LANDINGS = (
    Landing(
        node="op-own-channel",
        change_request=439,
        commit="f4f4f6f2178d08960e6035f2097876ce4ca9bea6",
        did=(
            "own the planner-channel layout and publish it, and read an older record's bus "
            "configuration best-effort"
        ),
    ),
    Landing(
        node="op-run-records",
        change_request=433,
        commit="17248bea967efb5d41176d0a490693a9ef1f4870",
        did=(
            "fire the success hook after a settle completes an ended run, and count a reused "
            "board item once"
        ),
    ),
    Landing(
        node="op-node-surfaces",
        change_request=434,
        commit="6e46fa8d845434afba23ce580afa95b04db63db8",
        did=(
            "discard a release-wait surface its hold has outlived, and render an amendment "
            "as the criteria it replaces"
        ),
    ),
    Landing(
        node="op-relink",
        change_request=445,
        commit="a265bfebebfc386d0c23591710018318668c7c74",
        did="relink onevcs, oneagentgraph, onejudge and the bus onto the bus 0.8.0",
    ),
)


#: The three engine-side nodes of the scripts-audit plan. Together they make the engine
#: own what this repository composed around it in scripts of its own: a harness-neutral
#: stop guard, free space on `host` and `status`, and an `ask` verb; `publish-branch` and
#: `repo-recover` verbs that draft the body the run path drafts; and a relink onto the
#: onevcs and oneagentgraph releases whose `sweep` verbs report as JSON.
#: `tests/unwatched/test_unwatched_and_stop_hook_e2e.py` drives the guard through the
#: `Stop` hook, `tests/e2e/publish_and_landing/test_publish_branch_e2e.py` lands through
#: `just publish-branch`, and `tests/e2e/publish_and_landing/test_sweep_e2e.py` reads both
#: sweep reports.
SCRIPTS_AUDIT_LANDINGS = (
    Landing(
        node="op-supervision-verbs",
        change_request=437,
        commit="b1bbb4f2edd580a7368fb053be1337bb810e3a3f",
        did="a harness-neutral stop guard, free space on host and status, and an ask verb",
    ),
    Landing(
        node="op-publication-verbs",
        change_request=448,
        commit="b117e4521b146b5daba63b482ef3eaf4bd85845b",
        did="publish-branch and repo-recover verbs that draft the body the run path drafts",
    ),
    Landing(
        node="op-relink-sweepers",
        change_request=452,
        commit="559b63b42192bbed2e51ab1bd383ee263816e33c",
        did="relink the onevcs and oneagentgraph releases carrying the JSON sweep reports",
    ),
)


#: The engine-side node of the unpublished-and-unfinished plan: every session a node opens
#: carries `run`, `node` and `launcher` labels on its `onevcs` session record.
#: `tests/e2e/launch_monitor_observer/test_repositories_field_dispatch_e2e.py` reads them
#: after a real dispatch.
UNPUBLISHED_UNFINISHED_LANDINGS = (
    Landing(
        node="op-session-labels",
        change_request=482,
        commit="a8116795dfe91134542f3cde6d0cf69f9f3d6daa",
        did="label every session a node opens with its run, node and launching session",
    ),
)

#: The engine-side node of the branch-retirement plan: a landed retry records the branches
#: it superseded through `onevcs supersede`, and the driver's idle maintenance runs
#: `onevcs`'s retirement pass. It landed as #543 (`cb8228d`) and then #553, which kept a
#: branch a node names mid-sweep out of the pass and locked the supersession record; the row
#: names the later landing, whose history carries both.
#: `tests/e2e/unpublished_view/test_superseded_branches_e2e.py` drives the host half those
#: records feed.
BRANCH_RETIREMENT_LANDINGS = (
    Landing(
        node="op-supersession-and-retirement-pass",
        change_request=553,
        commit="a6bfb1704e1038b0803bb1bbbe3f1e144b432afe",
        did=(
            "record the branches a landed retry superseded, and retire finished branches "
            "when idle, keeping any a node names mid-sweep"
        ),
    ),
)

#: The two engine-side nodes of the GraphQL write-back quota plan: a landed baseline beside
#: the run, so no attempt copies the whole project and a rate limit is waited out for as
#: long as the store asked; then targeted updates of only the fields that changed, with a
#: copy kept for creating an item. `tests/writeback_budget/test_targeted_writeback_e2e.py`
#: and `tests/writeback_budget/test_lineage_item_reuse_e2e.py` drive the baseline and the
#: targeted updates through a real launch; the rate-limit wait is held in onepipeline's own
#: suite, since a local Markdown destination never rate-limits.
GRAPHQL_WRITEBACK_QUOTA_LANDINGS = (
    Landing(
        node="onepipeline-writeback-baseline",
        change_request=556,
        commit="55df74af14a8b86d9818e72a30ddb6792232fd5c",
        did=(
            "keep a landed baseline so no attempt is whole, and wait out a rate limit for as "
            "long as the store asked"
        ),
    ),
    Landing(
        node="onepipeline-writeback-targeted",
        change_request=559,
        commit="736a50e38ee794c439c51e57beb798e4a9a02ec8",
        did="write changes to existing items through targeted updates",
    ),
)

#: The three engine-side nodes of the plan adopting the live-note, re-dispatch-tip and
#: copy-id fixes. `op-live-note` was delivered by its retry, `op-live-note-r5`, and is
#: recorded under the node id for the reason `Landing.node` gives.
#: `tests/e2e/launch_monitor_observer/test_turn_end_note_leaves_the_run_journalling_e2e.py` and
#: `tests/e2e/publish_and_landing/test_redispatch_names_the_published_tip_e2e.py` drive the
#: first two through `just orchestrate`; the copy the third relinks is onetaskgraph's to
#: prove.
LIVE_NOTE_AND_REDISPATCH_TIP_LANDINGS = (
    Landing(
        node="op-redispatch-tip",
        change_request=569,
        commit="f4bfd253b7986b9a7e0bbef3bbbfd1db667f8a9e",
        did=("name the published tip in a re-dispatch and require commits on top of it"),
    ),
    Landing(
        node="op-live-note",
        change_request=573,
        commit="a72e88e2055d47881d7af3a7e17d639068b77e78",
        did="deliver live manager notes off the run's single writer",
    ),
    Landing(
        node="op-relink-onetaskgraph",
        change_request=580,
        commit="cb2777e7cea01ad3b525b063b65ae1c8bb5b064b",
        did="link the onetaskgraph release that gives copied tasks destination-scoped ids",
    ),
)

#: The follow-up comment flow plan's engine-side node, which relinked the plan store so a
#: dispatch's linked store answers the narrowed comment query `just
#: follow-ups-answer-comments` asks; onefollowup's comment pass now asks it through its own
#: linked store, and the answering journey under `tests/e2e/follow_ups/` drives the recipe.
COMMENT_FLOW_LANDINGS = (
    Landing(
        node="op-relink-onetaskgraph",
        change_request=575,
        commit="97b3e5195d1caf0f3be683e043d4edf126051ac9",
        did="link the onetaskgraph release that filters tasks by comment activity",
    ),
)

#: The engine-side node of the native board queries plan, which relinked the plan store
#: whose `github-projects` source answers text, metadata and origin queries with GitHub's
#: own search and whose copy records and follows `onetaskgraph.copies`. The settlement
#: write-back and a dispatch's store reads go through that linked store;
#: `tests/e2e/launch_monitor_observer/test_onetaskgraph_host_e2e.py` drives the same
#: release's CLI over this checkout's board fixture.
NATIVE_BOARD_QUERIES_LANDINGS = (
    Landing(
        node="op-link-store",
        change_request=598,
        commit="999dd89395532d4da82fd89f1ba75a924c65656b",
        did="link the onetaskgraph release that searches boards natively and follows copy links",
    ),
)

#: The engine-side node of the plan that made the host sweep fast again, which relinked
#: the onevcs whose finished-branches retirement pass records each branch's verdict and
#: reuses it while its inputs are unchanged. The engine's idle maintenance runs that pass
#: through the linked onevcs; `tests/e2e/publish_and_landing/test_sweep_e2e.py` drives the
#: same release's CLI through `just sweep` and reads the reuse off its report.
VERDICT_REUSE_LANDINGS = (
    Landing(
        node="op-link-onevcs-r4",
        change_request=600,
        commit="bae70c28fa932a35f3f948ad04806db9dd6c726d",
        did="link the onevcs release whose retirement pass reuses recorded verdicts",
    ),
)

#: The engine-side node of the history-segments plan, which relinked the harness stack —
#: the onejudge and oneagentgraph releases and the `oneharness-core` 0.24.0 under them —
#: whose history records into dated segments and never reads an index or walks the store
#: to record a run. The engine records history in-process through that core;
#: `tests/e2e/launch_monitor_observer/test_oneharness_history_segments_e2e.py` traces the
#: same core's CLI.
HISTORY_SEGMENTS_LANDINGS = (
    Landing(
        node="op-link-core",
        change_request=613,
        commit="7da30ee09e24c5c74df7e403f5a55c1e3fcbbdb4",
        did="link the harness stack whose history never scans",
    ),
)

#: The engine-side node of the narrow-search-pages plan, which linked the onetaskgraph
#: release whose board searches size their first page to twenty rows and fetch a further
#: page only when one is needed. The engine's write-back reads the board through that
#: store; `tests/e2e/launch_monitor_observer/test_onetaskgraph_host_e2e.py` holds the same
#: release's CLI to the follow-up budget.
NARROW_SEARCH_PAGES_LANDINGS = (
    Landing(
        node="op-link-store",
        change_request=651,
        commit="03d93fe46635552b08eb6957a75eb74bd64d1f6e",
        did="link the onetaskgraph release whose board searches fetch only the pages they need",
    ),
)

#: The engine-side node of the session-open-conflict plan, which dispatches the worker into
#: a session `onevcs` opened with its base's conflicting merge in progress, and raises the
#: blocking `session-conflict` finding only once the node's publication budget is spent on
#: it. `tests/session_open_conflict/test_session_open_conflict_e2e.py` drives both endings
#: on this host.
SESSION_OPEN_CONFLICT_LANDINGS = (
    Landing(
        node="op-dispatch-conflicted",
        change_request=653,
        commit="f3bd37917dd024dae865cbdfbfbaeacbf51fd174",
        did="dispatch the worker into a session that opened with a merge conflict",
    ),
)

#: The engine-side node of the channel-reply-completion plan, which gives a verdict that
#: answers a correlated question to that question as its ruling — on a live run and on a
#: settled one nothing drives — rather than taking it as the run's completion request.
#: `tests/ask_seam/settled_correlated_ruling/test_settled_correlated_ruling_e2e.py` drives
#: it on this host.
CORRELATED_RULING_LANDINGS = (
    Landing(
        node="op-reply-correlated-ruling",
        change_request=667,
        commit="9102e12e77a8154e9f6bf8a36c2985f5de2bf42f",
        did="give a correlated ruling to its question, settled or live",
    ),
)

#: The engine-side nodes of the run-ending-liveness plan: a run's ending read from its
#: run-end hook verdict and printed by `status --json`, which `orchestrator/run_reading.py`
#: decides from; an envelope that does not decode refused rather than discarded; a live, quiet
#: driver read as `PARKED` and driven; a new hook epoch when an adoption finds the graph
#: live; and the `driver-exited` journal record.
#: `tests/e2e/launch_monitor_observer/test_reparent_waiting_human_adopted_e2e.py` drives the
#: reading on this host.
RUN_ENDING_LIVENESS_LANDINGS = (
    Landing(
        node="op-run-ending-reading",
        change_request=694,
        commit="bd3c851f205e51001744a06db188e948cc953f31",
        did="read a run's ending from its hook verdict and print it as JSON",
    ),
    Landing(
        node="op-refuse-undecodable-envelopes",
        change_request=685,
        commit="aeb6acb533b75e1d162f72e293bda479f785b8c9",
        did="refuse an envelope that does not decode instead of discarding it",
    ),
    Landing(
        node="op-parked-liveness",
        change_request=701,
        commit="d83bf636e2b7bc5560ba21977dc73ea4d63be595",
        did="read a live, quiet driver as parked and driven",
    ),
    Landing(
        node="op-hook-epoch-after-adoption",
        change_request=699,
        commit="36740cc8f79df8e47e34a4aab17d649359c52fcf",
        did="start a new hook epoch when an adoption finds the graph live",
    ),
    Landing(
        node="op-driver-exit-record",
        change_request=691,
        commit="1474a2f8dce1e268e5b8a10ff508af933930481c",
        did="record every driver's ending in the journal",
    ),
)

#: The engine-side nodes of the accepted-follow-ups plan that relinked onevcs and the
#: harness core: an out-of-band landing published under its owning node's title rather
#: than the last fix's subject, a live note holding back only the commands naming its
#: node, and the relink onto the onevcs that holds, resumes and releases publications
#: and the `oneharness-core` that marks a failed Claude tool call.
#: `tests/e2e/unpublished_view/test_unpublished_held_publication_e2e.py` drives the
#: onevcs half's `held_by` reading on this host.
TICKET_FIXES_LANDINGS = (
    Landing(
        node="op-616",
        change_request=723,
        commit="4d2ab8dd41bb6eccbbfa2236fe0a205428bf7ee7",
        did="publish an out-of-band landing under its owning node's title",
    ),
    Landing(
        node="op-320",
        change_request=725,
        commit="09ea3f8f4082eabd09fc8c2988b707a44abd0ac9",
        did="hold behind a live note only the commands that name its node",
    ),
    Landing(
        node="op-relink",
        change_request=731,
        commit="4473bd35be3d081327e361be029dd4141aa7d728",
        did="link the onevcs and harness core that hold, resume and release publications",
    ),
)

#: The five engine-side nodes of the accepted-follow-ups plan `accepted-followups-1002`.
#: `op-parked-liveness` is recorded a second time, under this plan's landing #714, because
#: the node id was reused for the published-hold reading after the run-ending-liveness
#: plan's #701. `tests/e2e/launch_monitor_observer/test_parked_run_is_driven_e2e.py` drives
#: the parked reading through the recipes on this host.
ACCEPTED_FOLLOW_UPS_1002_LANDINGS = (
    Landing(
        node="op-payload-schemas",
        change_request=709,
        commit="23a65912ca444439a7ea41a5cc945a1885f28b57",
        did="publish every pipeline payload schema and its registry",
    ),
    Landing(
        node="op-publication-cancellation",
        change_request=717,
        commit="bffe2c72b79057d3c9c770143fb74cc27933e3f9",
        did="let a cancel or retry interrupt a publication watch",
    ),
    Landing(
        node="op-parked-liveness",
        change_request=714,
        commit="17c805a2f6406aa29f5355284546b482dbecc08f",
        did="read a run held only on a published-release wait as parked and still driven",
    ),
    Landing(
        node="op-link-libraries",
        change_request=724,
        commit="082af15c4b559a39bfecbcbb9007946fa71830d7",
        did="link the onevcs and onetaskgraph releases with this plan's fixes",
    ),
    Landing(
        node="op-death-guidance",
        change_request=726,
        commit="a794deed64ac5aa6d80678ff16133e57a40d99db",
        did="name a died dispatch's landing, not its retired branch",
    ),
)

#: The two engine-side nodes of the approved-budgets plan, issue #1508: a lifecycle node
#: kept as a branch on its origin rather than landed, settling `done` as `preserved`, and
#: the per-change telemetry view over a run's dispatches, gate runs and landing.
#: `tests/e2e/launch_monitor_observer/test_budget_capabilities_adopted_e2e.py` drives both
#: through the recipes on this host.
APPROVED_BUDGETS_LANDINGS = (
    Landing(
        node="onepipeline-preserve-2",
        change_request=755,
        commit="e8b21d5cde5b9e385511a3ebf67472b88d6f6dad",
        did="keep a node's branch on its origin instead of landing it with publish: preserve",
    ),
    Landing(
        node="onepipeline-change-telemetry-2",
        change_request=757,
        commit="4ce9bb823ebffe29c3b4aca31e9ff6b362f297a0",
        did="aggregate each change's cycle time from its dispatches, gate runs and landing",
    ),
)

#: The engine-side node of the plan adopting onepipeline issue #668
#: (https://github.com/nickderobertis/onepipeline/issues/668): a manager may `reparent` a
#: waiting, unattested `kind: human` approval, which re-gates it behind its new
#: prerequisites.
#: `tests/e2e/launch_monitor_observer/test_reparent_waiting_human_adopted_e2e.py` drives it
#: through `just channel-reply` and `just status` on this host.
REPARENT_WAITING_HUMAN_LANDINGS = (
    Landing(
        node="op-reparent-waiting-human",
        change_request=777,
        commit="941958c6ba5fd5fc6be38a13e404c2e1a8d82d17",
        did="let a waiting, unattested human approval be reparented and re-gated",
    ),
)

#: The engine-side node of the plan letting a spike build on a shared harness spike's kept
#: branch (https://github.com/nickderobertis/onepipeline/pull/776): a `publish: "preserve"`
#: node may depend on preserve nodes, and its session starts from its base dependency's kept
#: branch. `tests/plan_tooling/check_and_review/test_check_plan_spikes_e2e.py` holds the
#: adopted `plan check` to accepting a harness spike's fan-out and refusing a fan-in no
#: stacking chain resolves.
PRESERVE_ON_PRESERVE_LANDINGS = (
    Landing(
        node="op-preserve-on-preserve",
        change_request=776,
        commit="1a47dc37666998e0230b0c04c1616eee9d0bbba8",
        did="let a preserved node build on a preserved dependency's kept branch",
    ),
)

#: The engine-side node of the plan that cuts a design document's budget sections to a
#: summary, with the plan-level answers in the plan's own description: the engine registers
#: a project template and checks a stored project's rendering, which no project-template
#: verb here uses until that plan's `budget-summary` node does.
PROJECT_ROLE_LANDINGS = (
    Landing(
        node="onepipeline-project-role",
        change_request=778,
        commit="f8af9bb5b461f06455a42959d065ca2f64e260dd",
        did="register project templates and check a stored project's rendering",
    ),
)

#: The engine-side node of the visual-plans plan: the engine links the onetaskgraph release
#: whose documents carry image assets through every copy, which the settlement write-back
#: and a dispatch's store reads go through. `tests/plan_store_assets/test_plan_store_assets_e2e.py`
#: drives the same release's CLI through a create, a copy and a read.
IMAGE_ASSETS_LANDINGS = (
    Landing(
        node="op-relink-assets",
        change_request=806,
        commit="3ae975d2aaa0abe66592a6fe700063603447b3a8",
        did="link the onetaskgraph release that carries image assets",
    ),
)

#: The engine-side nodes of the accepted-follow-ups plan: a cancel no longer waits behind a
#: live note its node never answers, and an adopting driver replays the command envelopes a
#: dead one had claimed exactly once — the second also relinking the onevcs release whose
#: publication watch counts a required context with no run as pending and the onetaskgraph
#: release whose re-copy keeps what only the destination holds.
FOLLOW_UP_FIXES_LANDINGS = (
    Landing(
        node="op-cancel-preempts-note",
        change_request=819,
        commit="edb2dfbe4e5566dff917fa8e61ee043a6bdaae82",
        did="let a cancel preempt the live note its node has not answered",
    ),
    Landing(
        node="op-adopt-replays-claims",
        change_request=827,
        commit="cedaa817527b09ed67c77ad93d56ff3d67524a1e",
        did="replay the commands a dead driver claimed, linking the fixed onevcs and onetaskgraph",
    ),
)

#: The engine landing of the draft-hold plan, linking onevcs's head-activity watch.
DRAFT_HOLD_LANDINGS = (
    Landing(
        node="engine-links-draft-hold",
        change_request=875,
        commit="7681b6ed7b994cdeaa4b8aaee8a346f71e664eec",
        did="link the onevcs release that keeps drafts while head checks are running",
    ),
)

#: The engine landing of the publication-repairs plan, carried by every adopted engine
#: since 0.80.1: it links the onevcs 0.56.3 whose publication keeps one holder record
#: per publication, resumes an unchanged green change at its hosted checks, stops a push
#: its publication cancels, answers an unanswered visibility lookup as unavailable rather than a
#: disclosure, continues past clean base merges, and names a pool's ineligible idle slots —
#: and reads two of those shapes itself, settling a publication held on
#: `boundary::Unavailability::HostVisibility` as that unavailable check and naming
#: `WorkspaceCapacity::ineligible` in a held node's `workspace-wait`. It also classes the
#: linked onetaskgraph's `EngineError::CopyDestinationUncertain` as a refusal, so no
#: write-back timer creates a second item after a malformed create.
PUBLICATION_REPAIRS_LANDINGS = (
    Landing(
        node="op-relink",
        change_request=1027,
        commit="04aa5d290c8d9a4818a107a375debe5322b54bac",
        did="link the onevcs and onetaskgraph releases carrying the publication repairs",
    ),
)

#: The engine landings of the plan that makes manager notes reach live turns: a live note
#: held per receiver, so findings and other nodes' commands never wait behind it; a `live`
#: note interrupting the addressed party's turn, a `turn-end` delivery, a delivery deadline
#: and the `turn` on a delivered note; and the withdrawal of a live note no turn has taken.
#: `tests/ask_seam/channel_reply/test_channel_reply_e2e.py` and
#: `tests/e2e/launch_monitor_observer/test_turn_end_note_leaves_the_run_journalling_e2e.py`
#: drive them through the recipes on this host.
INTERRUPTING_NOTES_LANDINGS = (
    Landing(
        node="op-note-holds",
        change_request=1026,
        commit="c71ceec6b4cafbaf4ce9fde60f7a0ce418def1f0",
        did="hold live notes per receiver and never hold findings behind them",
    ),
    Landing(
        node="op-interrupting-notes",
        change_request=1048,
        commit="b426e011df65ef395a7ae510e2578cb74a5a6898",
        did="interrupt live turns with manager notes and bound or withdraw their delivery",
    ),
    Landing(
        node="op-live-withdraw",
        change_request=1054,
        commit="a50f7fb979d2946b2e8a32d89d5a65b86f797ac1",
        did="withdraw a live manager note while its delivery is awaited",
    ),
)

#: The engine landing of the plan that makes copying a plan onto the board fast: it links
#: the onetaskgraph 0.9.2 store crates, whose copy reads and writes are bounded by the plan
#: rather than by the board and which list a plan's copies with `project list --origin`.
#: `tests/e2e/board_copy_approval/test_board_copy_store_reads_e2e.py` drives the copy, the
#: approval and the plan-location step through the recipes on this host.
COPY_SPEED_LANDINGS = (
    Landing(
        node="op-relink-copy-speed",
        change_request=1070,
        commit="4dc67713f1a4371aa2017424dfae9a837e9e2603",
        did="link the plan store that copies without walking the board",
    ),
)

#: The two high-priority engine landings of the follow-ups plan this host adopts: a live
#: note offered to its receiver past pending turn-end notes, with every pending note's wait
#: in `status`, which also relinks the onejudge whose refused live note is retried; and a
#: public repository's branch name that carries no private task's identities.
#: `orchestrator/run_reading.py` reads the inbox and answered-note fields the first adds.
LIVE_NOTES_AND_PUBLIC_BRANCH_LANDINGS = (
    Landing(
        node="op-public-branch-names",
        change_request=2040,
        commit="2be1d672",
        did="keep a private task's identities out of a public repository's branch name",
    ),
    Landing(
        node="op-live-notes",
        change_request=2046,
        commit="7a0125be05c4ad2e8a489ac3947b2f8fa428bff3",
        did="offer a live note past pending turn-end notes and show each pending note's wait",
    ),
)

#: The engine half of showing a step's child run and an agent's file changes: `just spikes`
#: passes no `parent` because of the first, and `docs/dag-ui.md` describes the second.
CHILD_RUNS_AND_FILE_CHANGES_LANDINGS = (
    Landing(
        node="engine-launched-by",
        change_request=2165,
        commit="c53eb41521f39cac5e6f52abb91a82b8d95b308a",
        did="record on a run which run and node started it",
    ),
    Landing(
        node="engine-file-changes",
        change_request=2187,
        commit="eacc92bab937f58171ead7e01021c28b15f41223",
        did="read and describe the files a worker's turn changed",
    ),
)

#: The engine half of listing every run under the project it serves: a discard that selects a
#: project's branches by a run label, which `scripts/run-ended.sh` discards spikes with, and a
#: person's answer reaching every live run of the item's project, or the next one to start.
ITEMS_BELONG_TO_THE_PROJECT_LANDINGS = (
    Landing(
        node="cleanup-selects-a-label",
        change_request=2179,
        commit="426c255296ba143f50c195b4d7ed1b95a03f59ae",
        did="discard only the preserved branches of runs carrying a named label",
    ),
    Landing(
        node="items-belong-to-the-project",
        change_request=2180,
        commit="3bfd05e438786a991124e255f18be43c811c7e2c",
        did="deliver what a person did to an item to any live run of its project, or the next",
    ),
)

#: Every landing the adopted release is held to carry.
LANDINGS = (
    Landing(
        "link-onetaskgraph",
        2066,
        "99c78edd5bfc9928971b18b6c778c617cf54af82",
        "link onetaskgraph 0.20.0 so plan reviews survive tracker presentation rewrites",
    ),
    Landing(
        "engine-check-visibility",
        1382,
        "c2713197",
        "surface failing checks with their requirement and release holdups",
    ),
    Landing(
        "op-withdrawn-tasks",
        1101,
        "708720aa",
        "leave withdrawn board tasks out and refuse dependencies on them",
    ),
    Landing("op-live-add-images", 1106, "b66f2aea", "carry assets_from for live-added tasks"),
    Landing(
        "op-member-copy-writeback",
        1111,
        "a9b6da87",
        "copy new members without rewriting their board project",
    ),
    Landing("op-adopt-budget", 1122, "5b5c5436", "revise the write-back item budget on adoption"),
    Landing("op-host-view", 861, "61194ef", "bound the host view and publish its JSON reading"),
    Landing(
        node="op-relink-status-by-kind",
        change_request=775,
        commit="1d4f384377f0acc53b655bedb43dc09f237ada0f",
        did="link the onetaskgraph release that maps task and project statuses separately",
    ),
    Landing(
        node="op-template-layers-extend",
        change_request=614,
        commit="8c82674c30cfec4c66e98ee90984846dca5a2d6b",
        did="let a template layer extend the same name in a lower layer",
    ),
    *WAKE_BUDGET_LANDINGS,
    *SUPERVISION_WINDOW_LANDINGS,
    *ROOT_CAUSES_LANDINGS,
    *NOTE_PROVENANCE_LANDINGS,
    *WRITEBACK_BUDGET_LANDINGS,
    *WRITEBACK_QUOTA_LANDINGS,
    *FOLLOW_UPS_LIFECYCLE_LANDINGS,
    *HOST_FIXES_LANDINGS,
    *LINEAGE_ITEM_LANDINGS,
    *ACCEPTED_FOLLOW_UPS_LANDINGS,
    *WORKTREE_POOL_LANDINGS,
    *AGENT_VISIBILITY_LANDINGS,
    *CHANNEL_AND_RECORDS_LANDINGS,
    *SCRIPTS_AUDIT_LANDINGS,
    *UNPUBLISHED_UNFINISHED_LANDINGS,
    *BRANCH_RETIREMENT_LANDINGS,
    *GRAPHQL_WRITEBACK_QUOTA_LANDINGS,
    *LIVE_NOTE_AND_REDISPATCH_TIP_LANDINGS,
    *COMMENT_FLOW_LANDINGS,
    *NATIVE_BOARD_QUERIES_LANDINGS,
    *VERDICT_REUSE_LANDINGS,
    *HISTORY_SEGMENTS_LANDINGS,
    *NARROW_SEARCH_PAGES_LANDINGS,
    *SESSION_OPEN_CONFLICT_LANDINGS,
    *RUN_ENDING_LIVENESS_LANDINGS,
    *CORRELATED_RULING_LANDINGS,
    *TICKET_FIXES_LANDINGS,
    *ACCEPTED_FOLLOW_UPS_1002_LANDINGS,
    *APPROVED_BUDGETS_LANDINGS,
    *REPARENT_WAITING_HUMAN_LANDINGS,
    *PRESERVE_ON_PRESERVE_LANDINGS,
    *PROJECT_ROLE_LANDINGS,
    *IMAGE_ASSETS_LANDINGS,
    *FOLLOW_UP_FIXES_LANDINGS,
    *DRAFT_HOLD_LANDINGS,
    *PUBLICATION_REPAIRS_LANDINGS,
    *INTERRUPTING_NOTES_LANDINGS,
    *COPY_SPEED_LANDINGS,
    *LIVE_NOTES_AND_PUBLIC_BRANCH_LANDINGS,
    *ITEMS_BELONG_TO_THE_PROJECT_LANDINGS,
    *CHILD_RUNS_AND_FILE_CHANGES_LANDINGS,
)


class Awaiting(NamedTuple):
    """One engine-side landing the adopted release is known to leave out."""

    landing: Landing
    #: The release-plz change request that carries it, for whoever moves the pin next.
    release_change_request: int
    #: Why the pin was moved to a release without it.
    because: str


#: The landings the adopted release does not carry, each declared against the release PR
#: waiting on it. Empty, and kept: the declaration shape and the gate that reads it stay
#: so that the next adoption meeting a release cut between two landings can declare the
#: gap without first rebuilding the machinery to declare it in.
AWAITING_RELEASE: tuple[Awaiting, ...] = ()


def _adopted() -> str:
    """The release `config/onepipeline.version` names."""
    tool = next(tool for tool in PUBLISHED_TOOLS if tool.version_file == ENGINE_VERSION_FILE)
    return tool.adopted_version


def _checkout() -> Path:
    """A registered checkout of the engine, or a failure naming how to get one.

    A failure and never a skip, for the reason `tests/test_engine_contracts.py` gives at
    length: a gate that answers "no checkout, nothing to say" is one the whole quality
    tier passes while reconciling nothing.
    """
    for path in discover_checkouts().held.get(f"github.com/nickderobertis/{ENGINE}", []):
        return path
    raise AssertionError(
        f"no registered checkout of {ENGINE} on this host, so nothing here can ask "
        "whether the adopted release carries this plan's engine-side work. Clone it and "
        "register the clone with `onevcs register <path>`"
    )


def _git(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(_checkout()), *arguments],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_the_checkout_knows_the_release_this_host_pins() -> None:
    """The tag has to be there before containment means anything.

    A `git merge-base --is-ancestor` against a ref that does not resolve fails with the
    same status as one that resolves and does not contain the commit, so a stale checkout
    would report every landing missing and send a reader to re-adopt a release that
    already carries them.
    """
    tag = f"v{_adopted()}"

    resolved = _git("rev-parse", "--verify", f"{tag}^{{commit}}")

    assert resolved.returncode == 0, (
        f"the {ENGINE} checkout does not know {tag}, which `config/{ENGINE_VERSION_FILE}` "
        f"names: {resolved.stderr.strip()}. Fetch its tags — the containment below cannot "
        "tell a missing tag from a missing landing"
    )


@pytest.mark.parametrize("landing", LANDINGS, ids=lambda landing: landing.node)
def test_the_adopted_release_contains_the_landing_this_node_produced(landing: Landing) -> None:
    """Each recorded landing is an ancestor of the release this host runs.

    Asked of the history rather than of a release note, and per landing rather than in
    aggregate, so a release cut between two of them names the nodes it left behind
    instead of reporting one number that looks current.
    """
    tag = f"v{_adopted()}"

    known = _git("rev-parse", "--verify", f"{landing.commit}^{{commit}}")
    assert known.returncode == 0, (
        f"the {ENGINE} checkout does not know {landing.commit}, the commit "
        f"{landing.node} landed as (its change request is #{landing.change_request}): "
        f"{known.stderr.strip()}. Fetch that history"
    )

    contained = _git("merge-base", "--is-ancestor", landing.commit, tag)

    assert contained.returncode == 0, (
        f"{ENGINE} {tag} — the release `config/{ENGINE_VERSION_FILE}` names — does not "
        f"contain {landing.commit}, which is where {landing.node} landed "
        f"(#{landing.change_request}: {landing.did}). That work is not in force on this "
        "host, whatever the pin reads: adopt a release cut after it"
    )


@pytest.mark.parametrize("awaiting", AWAITING_RELEASE, ids=lambda awaiting: awaiting.landing.node)
def test_a_landing_declared_as_awaiting_a_release_is_still_absent_from_the_adopted_one(
    awaiting: Awaiting,
) -> None:
    """A declared gap is held to being a gap, so the bump that closes it moves the row.

    The failure this answers is the quiet one: a declaration that a repair is *not* in
    force, inherited across the adoption that put it in force, reads to a supervisor as a
    reason to keep working around a defect the engine no longer has.
    """
    tag = f"v{_adopted()}"
    landing = awaiting.landing

    known = _git("rev-parse", "--verify", f"{landing.commit}^{{commit}}")
    assert known.returncode == 0, (
        f"the {ENGINE} checkout does not know {landing.commit}, the commit "
        f"{landing.node} landed as (#{landing.change_request}): {known.stderr.strip()}. "
        "Fetch that history"
    )

    contained = _git("merge-base", "--is-ancestor", landing.commit, tag)

    assert contained.returncode != 0, (
        f"{ENGINE} {tag} carries {landing.commit} — {landing.node} (#{landing.change_request}: "
        f"{landing.did}) — which AWAITING_RELEASE declares it does not, because "
        f"{awaiting.because}. Move that row into LANDINGS in the same change, and re-read "
        "every sentence that says the engine half of turn provenance is not in force here"
    )
