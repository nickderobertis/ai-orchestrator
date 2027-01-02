# DAG Observatory

The live and historical view of orchestrated DAG execution — which also
**supervises** it, stopping runs, acting on human items, and shutting down
the host, each behind the engine's own authority and the acting session the server runs as — is
[`onepipeline-ui`](https://github.com/nickderobertis/onepipeline-ui). It is not
built in this repository, and since `onepipeline-api serve --ui` it is not even
composed here: the design record, the component choices, the schema validation, and
the browser tier that photographs it all live there, beside the code they describe,
and one published binary serves the view and its data together. This page is the
operational half — how that binary is started here, and what each of the two recipes
around it does.

It is not a read-only view, and that changes what starting it means rather than
only what it shows: the API wraps the post-launch verbs a person acts through, and the
browser performs each one as **one acting session**. It drives no run: driving a run is
the engine CLI's, and the binary has no control, in the browser or as a hidden CLI verb,
that takes one over. [Supervising from the browser](#supervising-from-the-browser) is
that half; start there before acting from a tab, because it is about *whose* run each
action is taken on.

## The one published binary

**The view and its data come out of one process.** The `onepipeline-api-cli` npm
package, installed by session setup from npmjs.com through `bun.lock` at the release `config/onepipeline-ui.version` declares,
provides one command, `onepipeline-api serve`. It wraps the onepipeline SDK and serves
the `/api/v2/...` contract plus `/healthz`; with **`--ui`** it also serves the DAG
Observatory **built into that same binary** — the view of its own release — at `/`,
answering every path the API does not own with the bundle's `index.html` so a deep link
opens. That is what makes the arrangement a browser requires its own rather than this
repository's: the bundle asks for `/api/v2/...` relative to wherever it was served from
and declares no API host, and the reader sends no CORS headers, so the two have to
share an origin. They do, inside the binary.

Which flags it takes is the command's own to say — `onepipeline-api serve --help`, and
nothing here restates it; the three this host supplies a default for are under [Run
it](#run-it) below, because those defaults are this repository's.

**The `onepipeline-ui` npm package is still installed, and deliberately so.** It is the
same built bundle published as a package, pinned to the same release in `package.json`
and installed by `scripts/workspace-install.sh`. Nothing serves it — that is the point,
and it is why a reader arriving later should not take it for cruft. It is a test-time
reference and nothing else: `tests/dag_ui/test_dag_ui_serving_e2e.py` holds what the
binary serves — the `index.html` and the script asset it loads — byte for byte to that
installed package, having first held the package's own version to
`config/onepipeline-ui.version`. It is an artifact of the release rather than a copy
of what was served, which is what makes it an independent reference at all.

That comparison is older than this arrangement but only now means anything. Through the
proxy the journey compared what was served against the very directory the proxy served
it out of, which no server could fail; the binary carries its own copy of the view, so
the same comparison is now a cross-check between two artifacts of one release and fails
if they are not. The asset half of it is new — it used to assert only that the script
was longer than a thousand bytes.

## Run it

```sh
just bootstrap
just dag-ui             # the view and its data, on one origin
```

Open the address it prints. The server names the runs root it is serving and the
address it bound on its first line.

`just telemetry-server` is the same command without `--ui`, for the read API alone.
Every flag either recipe takes is the published verb's own, forwarded untouched; what
`scripts/telemetry-server.sh` supplies is three defaults, each from the one source this
host keeps it in:

* **`--runs-root`** — the runs directory `just runs` and `just status` read
  (`ONEPIPELINE_RUNS_DIR`, or `runs`), so the view serves the runs the planner is
  already looking at.
* **`--bind`** — the address `config/read-api.address` holds, which is the one source
  both recipes bind from. Leaving the published CLI's own default to stand there would
  restate the address in a second place.
* **`--session`** — who the browser acts as, covered below.

A caller who spells any of the three owns it whole and keeps it:
`just dag-ui --runs-root /elsewhere --bind 0.0.0.0:9000` serves that root on that
address.

## Supervising from the browser

**The navigation is project-centric.** The sidebar is one list, the projects
`GET /api/v2/projects` serves, newest activity first, each expanding into its runs.
Planning, spikes, main and follow-up runs are all listed under the project they serve, its
one row. That is the run's **effective group**, which the engine resolves: the `--group` its
launch named, else the origin of the board copy it was launched from, else its own
project, as any label overlay `onepipeline label` wrote leaves it. A launch from a public copy
that records no origin is listed under the project it was copied from, where that project is in
a local private source. Every launch path here passes the engine's `--label kind=<kind>` —
`main`, `planning`, `spikes` or `follow-ups` — and the view's kind filter, built from the kinds
the runs carry, tells a project's runs apart; which launch names which project is
[A run's kind, and the project it is listed
under](orchestration.md#a-runs-kind-and-the-project-it-is-listed-under). Grooming runs look
over the whole follow-ups board, so they keep a project of their own. How a run grouped into another project is kept from relabelling that project's row
is onepipeline-ui's own `docs/contract.md`'s to state. A run with no group sits under **Other runs**.

**A project's page lists the plan's registered outputs** — its design document and spike
reports, with their review and approval states — from
`GET /api/v2/projects/{project}/outputs`, the engine's `plan outputs` served. That route
resolves the template registration from `ONEPIPELINE_TEMPLATE_ROOT` and the plan store from
the directory the server started in, and answers `outputs: []` with no template root
(`tests/test_ui_api_contract.py` holds each of those to the adopted contract), so
`scripts/telemetry-server.sh` starts the server with this checkout's `templates`, from this
checkout's root, with the board credential `scripts/plan-store.sh` establishes: the same
registration and store `scripts/onepipeline.sh plan outputs`, the review and the launch gate
read.

**Each run's launching session sits at the top of the sidebar, over the runs it
launched.** A sidebar row carries the run's `session`, the manager session that launched
it where oneharness's history holds that session (recorded by the `[[sync.hooks]]` in
`oneharness.toml`), and its `parent`, the run its `parent=<run id>` label names or, with no
such label, the run the engine recorded as having started it. Sessions
come first, by newest activity, and the projects of runs with no recorded session after
them; a child run nests under its parent. A planning run's spikes run nests by the engine's
record, with nothing passed for it. A follow-ups run nests under the run it verifies, by the
label `just follow-ups` passes, because a person also runs that recipe by hand, outside any
run. A `just orchestrate` or `just plan` launch typed outside any run has no parent. A step that launched a run shows it on its graph card and in its own view, each
opening that run, whose page leads back with **Launched by**; a run placed by its label alone
is claimed by no step.
Choosing a session opens its conversation in the standard conversation view — what the
person typed, each question-tool answer and action-item answer, and the tool calls
between — read from the conversation route `GET /api/v2/runs/{run}/conversations/{id}`
under the reserved id `launching-session`, which answers `404
launching_session_not_recorded` for a run whose session recorded no history.

**The post-launch verbs a person acts through are routes, and the view offers them.**
A run has two tabs — **Graph** and **Overall** — under a header carrying
its status and liveness, its **Run details**, and a per-run **Stop**, which is `stop`
as the acting session behind a confirm. A run's channel is not the browser's:
onepipeline-ui 0.83.5 removed the view's **Channel** tab and 0.84.0 removed the read
API's channel and attest routes, which answer `404 removed_route`, so a channel is
answered, and a ready human action attested, from a terminal with `just channel-next`
and `just channel-reply`. The rendered reads (`status`, `results`, `goals`,
`transcript`, `telemetry`, `host`) are routes whose information the view shows across
**Run details**, **Overall**, a node's **Task** and **Remote** tabs, the conversation
and **Host**, rather than in a tab of their own. **Host** is a page of its own: the
host's resources, provider health, dispatches and runs, the acting session's report
from the unwatched route, and the one **host-wide shutdown**
([below](#shutting-the-host-down-from-the-browser)). **Action items** is another page
of its own: the host-wide queue of human tasks and questions from
`/api/human-items`, where an item is raised, answered, completed or dismissed, and a
resolved one reopened or noted. A question offering choices is answered with one press on
a choice, in the person's own words, or both, and several answered questions are sent as
one batch (`POST /api/human-items/answers`), which reaches every live run of its items' project
as one surface the ordinary `just watch` wakes on, or the next run of the project to start
([who hears what a person did](orchestration.md#who-hears-what-a-person-did)). It is the
same live store `just human-items` reads and writes — one journal beneath the runs root,
so the page and the CLI show and act on the same items; there is no sample mode. A host
whose effective `human_items` configuration (`just human-items config`) does not enable
it answers every one of those routes `503 human_items_unavailable` and the page shows no
items. Each item shows its **source** — the plan and run it came from, the manager session
for a question raised outside a run, or the host — and whether it blocks work, as
"blocks N steps in <plan>", "blocks all of <plan>" or "blocks all work on this host";
the scope behind that is the engine's internal record, never a filter or a column.
A planning run's `approve-design` question names the `design-approval` approval adapter, so
its **Approve** runs that adapter — which records the design approval the launch reads on the
board copy, or refuses a copy that changed since the question was raised — before the step is
attested, and an answer in a person's own words alone asks for revision and records nothing.
That one press is the whole approval: the launch accepts the plan with no manager step after
it, and a manager relaying an approval the user gave in chat answers the same item with `just
human-items answer --as user`.
**Reopen** puts a resolved item back; each item says whether it can be reopened and, where
it cannot, why. Reopening an answered design question withdraws its approval through the
adapter's `undo`, its step attested or not, so the launch refuses the plan until the next
**Approve** on that item records it again. A note is a completed
item's comment or a dismissed item's reason. A write here records actor
`browser:session:<id>` when the server has an acting session, or `browser` when it has
none, with `on_behalf_of: null`, which tells a press in the browser from a manager's
`session:<id>` over the same journal. Any server session, including one owning
no items, or no session can list every open item, read any owner's detail, and answer,
complete or dismiss any owner's item. Resolution preserves ownership and delivers the
result to that owner. This is the accepted approval authority: access to this host's
server permits completing a design review through the same approval authority as a
manager's relayed answer, the same approval adapter; no additional browser authentication is
imposed here.
Raising an item still requires an acting session and assigns that session ownership;
other supervisory ownership rules below remain unchanged. The CLI report default
remains scoped to its session; `onepipeline human-items report --all` requests the
host-wide queue. A manager completing on a user's behalf does so from the CLI. When a run
settles, ends or is stopped, the engine dismisses its still-open items that hold that
run's work or plan with the reason "the run ended", so neither view keeps an item
nothing can act on.

**Those controls are the whole of what the view acts through.** A run is acted on by
its per-run **Stop**, a sealed node by its unseal with its domain's key, a human
item by its raise, answer, batch of answers, completion and dismissal, its reopen and its note, and the host by its one host-wide
shutdown, and the budget history by its look for newer results; every other route the
view calls reads. The unseal is
`POST /api/v2/runs/{run}/nodes/{node}/unsealed`, whose body alone carries the domain's
key, read with `xxd -p -c 32` from the key file [docs/phi-domain.md](phi-domain.md) names;
the page keeps it in the browser's password field for as long as `onepipeline-api serve
--domain-key-ttl-days` says, and the domain audits every read. Every
read lives in the project sidebar, the run's two tabs, **Run details**, **Host**,
**Action items** and **Budgets**.
**Watching, adopting and shutting down one run or one session's runs are not the
browser's**: onepipeline-ui 0.45.0 removed them, because a person at a tab cannot tell how
they would affect another manager already watching or driving the run, and each removed
route answers `404 removed_route`.
What the browser never does is launch: a plan is authored and launched from a terminal, and
everything here is *post*-launch. A planning run and its spikes run are ordinary runs
with ordinary channels, so one is answered from a terminal like any other, whatever the
run is planning.

**Who it acts as is one session, and this host names it.**
`scripts/telemetry-server.sh` loads this checkout's `.env` through
`scripts/credentials-env.sh`, preserving every name already defined in the environment,
so design-review completion has the board credentials needed to record approval.
It also sources `scripts/launcher-session.sh` — the same
ladder every `onepipeline` recipe uses — and passes the result as `--session`, so
the browser's stop is the stop of the manager who started the server. Three
consequences to hold:

* **A run another session owns is refused**, `409 not_owner`, naming the owner as
  the engine names it to a stranger (`[codex:160c290a]`, never the raw session).
  That is the ownership doctrine in `AGENTS.md` reaching the browser rather than a
  second rule, and a forced stop sits behind it as a deliberate second step.
* **An unattributed server owns nothing.** Started where this host can name no
  session it is refused *every* stop it does not force, and `GET /api/v2/unwatched`
  reports no run — which reads from a tab as a quiet host rather than as a server
  that cannot say who it is. The recipe passes a session whenever one resolves and
  omits it rather than inventing one when none does.
* **A tab is not a watch.** The browser holds no watch on any run, so a launch owes
  an armed `just watch` that outlives the turn that started it whatever tab is open.

`tests/dag_ui/test_dag_ui_serving_e2e.py` drives the grouping and both halves of
the identity rule on the served origin — the stranger's refusal naming the owner, and
the same stop reaching past ownership when the server acts as the run's own recorded
launcher — because the refusal on its own is equally satisfied by a server with no
session at all. Each of those is a `POST` to the same origin the view was served from,
which is the arrangement an operator acts through.

**The browser adopts nothing, so no dispatch runs under the engine the reader links.**
The binary drives no run, hidden CLI verbs included, so `config/onepipeline-ui.version`
governs nothing a dispatch does;
`tests/e2e/launch_monitor_observer/test_extends_chain_dispatch_e2e.py` holds that a run
offered to it stays undriven. The suite still holds the two pins to linking one engine,
for read compatibility — see [Which release is answering](#which-release-is-answering)
for the gate and for the one question it leaves to `/healthz`.

### Shutting the host down from the browser

The view can shut down the host it serves, through **the same verb `just shutdown
--host` runs and with the same authority**: the API calls the engine's own shutdown
seam as the acting session above, and nothing about the interrupt, the wait, the kill or
the push exists in the view or in this repository.
<!-- llmlint: ignore[no_redundant_instruction_pointers] The task that added this section requires pointing a reader at the supervision guidance for what a soft shutdown does rather than restating it here, and this page is not auto-loaded: a reader who opened it for the browser control has not read that guidance. -->
What a soft shutdown does is `AGENTS.md`'s supervision guidance under `just shutdown`.

**Shut down the entire host** is the one shutdown the view has, on the **Host** page,
and is `POST /api/v2/shutdown` with `scope` `host`; every other scope — the run and the
acting session's own, which onepipeline-ui 0.45.0 removed — is refused
`400 removed_shutdown_scope`, naming it. A single run is stopped from its own page
instead, with the per-run Stop above, so `just shutdown <run>` and `just shutdown
--mine` are the terminal's alone.

It opens a **confirm dialog, and nothing is sent until it is confirmed**. Before
anything is sent the dialog names every listed run and its recorded launcher, reading
the listing to its end before it enables confirmation, and it says plainly that the
shutdown acts on runs **other sessions own**, over their owners. **Host** still reads
the acting session's own report from `GET /api/v2/unwatched`, its `session_key`
among it.

The dialog offers the **grace**, defaulting to the engine's ten minutes, and a
**force** option that is never the default and says what it gives up: it skips the
interrupt and the wait, so whatever a worker had not committed is lost.

**The report it shows is the product, so read it.** A shutdown waits out its grace
with the request open and the control showing its progress; its answer is the
engine's own report — per run, each dispatch and how it ended, the teardown, each
branch and where it went, and the host's other unpublished branches it did not push.
One the engine says was not complete answers `200` with that report and reads
**Shutdown incomplete**, never as a success; a request that lost its answer reads as
lost, since the engine may still be carrying it out.
`tests/dag_ui/test_dag_ui_serving_e2e.py` holds that the reader the two recipes serve
refuses every scope but the host's and answers the removed per-run route as removed,
without shutting anything down. That the *view* carries these controls and draws this dialog is
`onepipeline-ui`'s own tier, which renders them in a browser this repository does not
provision; what every promise above is held to here is that repository's published
`docs/contract.md`, reconciled at the pinned tag by `tests/test_ui_api_contract.py`.

## Budget changes and their history

The view shows what each node's change did to its repository's budgets, and the history
those figures sit in. Every figure and every word for one (worse, better, normal, learning)
is [onebudgetspec](https://github.com/nickderobertis/onebudgetspec)'s own; what the view
adds is which node made which change.

| Where | What it shows | Read from |
| --- | --- | --- |
| A node's card on the **Graph** | one line: how many budgets it made worse or better, or why there is no figure yet | `GET /api/v2/runs/{run}/budgets` |
| **Overall** | the run's **Budgets** tile, and its largest changes, each drawn against its baseline and naming its node | the same answer |
| A node's **Budgets** tab | every budget its change measured, largest change first, against the baseline before it and its expected range; searchable | `GET /api/v2/runs/{run}/nodes/{node}/budgets` |
| The **Budgets** page, `/budgets` | every covered repository's history: what is still worse, the largest changes, each budget over time, and the commits suspected of a change, linked to GitHub and to the node here that landed them. A chart's points open their commits, and the expected range's percentage can be changed there | `/api/v2/budgets/units`, `/api/v2/budgets/list`, `/api/v2/budgets/tree`, `/api/v2/budgets/budget`, `/api/v2/budgets/shifts`, `/api/v2/budgets/change` and `GET /api/v2/commit-nodes` |

A node with a change on GitHub shows **Budgets come with CI** until its checks end, and
**Not measured** when they ended with no saved result for that exact head. A node with no
change, or whose repository never saved a result, shows nothing.

**Newer results are looked for, never polled.** `POST /api/v2/budgets/refresh` is the one
budget route that is not a read: it asks GitHub for newer results and stores them in the
cache below, and it changes nothing in any repository or run. The view sends it when a page
showing budgets opens, when you come back to one after ten minutes, when a node's
publication or checks move, and when you press **Look for newer budget results**.

**The server needs a GitHub token.** Set `GITHUB_TOKEN` or `GH_TOKEN` in its environment or
in this checkout's `.env`, to a token with `actions: read`, `contents: read` and
`pull-requests: read` on every repository covered, then restart it. A logged-in `gh` is not
enough. What the cache holds answers without one. A covered repository that is neither
cached nor readable with the token refuses the whole **Budgets** page, and the refusal names
it; the rest of the view is unaffected.

**Which repositories it covers.** Every GitHub repository that a run under the served runs
root changed, with nothing to configure, plus those onebudgetspec's configuration names. To
add one, list it in the user file, `~/.config/onebudgetspec/config.yaml`:

```yaml
repositories:
  - repository: github.com/owner/name
    base_ref: main # the default
```

The file is read again on each request, so an addition needs no restart. `repositories` is
taken whole from the highest layer that states it, so an `onebudgetspec.yaml` at this
checkout's root, or an `ONEBUDGETSPEC_REPOSITORIES` variable, would replace that list rather
than extend it; this repository tracks neither.

**Where the cache lives.** `~/.cache/onebudgetspec`, or `onebudgetspec` under
`XDG_CACHE_HOME`, or the directory `ONEBUDGETSPEC_CACHE_DIR` names. Every onebudgetspec
program this user runs shares it, so a result one of them fetched is not fetched again.
Losing it costs only fetching again.

**What counts as a change is each repository's own to say.** A repository's history is
judged by the `analysis` settings saved with its newest base result, and a node's change by
those saved with its own result. On this host an `ONEBUDGETSPEC_ANALYSIS__` variable
overrides them for every repository at once, while `analysis` in the user file decides only
what a repository's saved settings leave unstated. **Settings**, beside a run's or a node's
budgets, shows each value in force and the layer it came from.

**This repository's own budgets are not recorded here.** Its gate measures them on a branch
commit that its squash replaces, so no commit of `main` ever carries them, and this host is
rarely quiet enough to wait for and measure `main` itself. `ai-orchestrator` therefore
appears on the **Budgets** page with no budgets, and its nodes show none.

`tests/test_ui_api_contract.py` holds the routes and views named here to the pinned release.

## The files an agent changed

**Each change an agent makes to its files is an event of its own**, in the step's timeline, in
the conversation and in the run's **Overall**: the lines added and removed, and as many file
names as fit. Choosing it opens the whole diff, highlighted. A change made by a shell command,
a script or a formatter is seen as one made by an edit tool is, and `just monitor`, `just watch`,
`just status` and `just transcript` print the same line. The diff itself is served only by
`GET /api/v2/runs/{run}/file-changes/{id}`.

**They are kept in the conversation history, file content included**, by the adopted
`oneharness`, whose own [file changes
page](https://github.com/nickderobertis/oneharness/blob/main/docs/file-changes.md) states all of this:

- **How much.** One event holds at most 256 KiB of diff and one conversation at most 16 MiB.
  A file past either limit, or a binary one, loses its content and keeps its name. An event
  lists at most 200 files, of which the view shows 20, and counts them all. Nothing limits all
  conversations together.
- **How long.** As long as the conversation itself: until a person deletes it with
  `oneharness history clear`.
- **Credentials.** Values oneharness recognises as credentials are masked first. One it cannot
  recognise, such as a secret copied from an ignored file under an ordinary name, is stored as
  it is.
- **Sealed runs.** The change goes only into the domain's encrypted store; outside it the view
  shows its kind and size.

**To turn it off**, set `history_file_changes = false` in a oneharness config, or
`ONEHARNESS_HISTORY_FILE_CHANGES=false` in the environment. This host sets neither, so changes
are recorded.

**What is not recorded:**

- files git ignores, and files outside the agent's working directory;
- a change undone before the next snapshot, which is taken as each tool call ends;
- a change made before the turn's first snapshot has read the file, or by a background process
  after the turn has ended;
- edits inside a submodule or a nested repository, though a commit inside a submodule shows as a
  one-line change of its id;
- a commit, checkout or stash that leaves the files as they were;
- a directory outside git holding more than 1,000 files or 10 MB, and every later change of a
  turn in which one snapshot took over 10 seconds. The event then says why.

**A change is not proof of who made it.** Anything else writing in the same directory during the
turn is recorded too, and a change seen while several tool calls were open names them all.

## What llmlint decided, and each rule's history

**A session one of llmlint's judges had opens on its llmlint run**, above the transcript:
how many rules failed and on what diff, every outcome, the failures with their reasons and
lines, and the rule set it judged by. It is read from
`GET /api/v2/runs/{run}/llmlint` when the panel opens. **Results not recorded** means that
neither tool has a record of that session, and **Results unavailable** that the history
could not be read; each says why.

**The Rules page**, `/rules` in the sidebar, is llmlint's own page over everything recorded
on this machine: every rule with a link to its definition, in a shared rule set's
repository where it comes from one; when it was judged, on which diffs, and when it passed
and failed; every run with its diff and conversations; and llmlint-test's cases and suite
runs. A run that a node here made names that node. The page looks for new runs when it is
opened, returned to or refreshed, and it removes nothing.

**Which runs it covers.** This machine's, in every repository, orchestrated or not, with
llmlint's own runs and those llmlint-test made for a case told apart; and those of any
discovery plugin registered with either tool, each under its plugin's name. None is
registered here yet; one for the runs made in CI is to follow. A plugin is registered under
`history.discovery` in `~/.llmlint.yml` or `~/.llmlint-test.yaml`, and never in a
repository's own config. A conversation is there only where oneharness's history was on,
which [host setup sees to](host-setup.md#conversations).

`scripts/telemetry-server.sh` puts this checkout's `.venv/bin` first on the server's `PATH`,
so the `onevcs` that makes the links, the `llmlint-test` that answers for the cases and the
`oneharness` it opens a case's conversation with are the pinned ones.

**The same page without the DAG view** is llmlint's standalone app, which needs nothing
installed first and prints the address to open:

```sh
uvx --from llmlint-ui-cli llmlint-ui serve
```

Everything either page shows, `llmlint history` and `llmlint-test history` answer too.

### The space each history takes

Every run is kept until somebody removes it: neither `llmlint.yml` nor
`config/plan-checklist.llmlint.yml` sets a limit. See what each tool's history takes, by
repository, with its `usage`, and reduce it with its `prune`, which only says what it would
remove until it is given `--yes`:

```sh
.venv/bin/llmlint history usage
.venv/bin/llmlint history prune --before 2026-01-01
.venv/bin/llmlint history prune --keep 500 --repository github.com/owner/name --yes
.venv/bin/llmlint-test history usage
.venv/bin/llmlint-test history prune --keep 20 --yes
```

`--keep` counts each repository's newest. The standalone app's **Storage** page does the
same. `history.max_runs` in `~/.llmlint.yml`, or `history.max_suites` in
`~/.llmlint-test.yaml`, removes the oldest as new ones are made. The conversations are in
oneharness's store and not in either of these, so pruning frees none of that space; only a
person clears that store.

## Which release is answering

Moving `config/onepipeline-ui.version` installs a release; it does not put one in
front of an operator. The binary is loaded once, at start: a `just dag-ui` left
running from before a bump goes on serving the reader and the view it loaded, so
**an adoption reaches a browser only after it is restarted**. The two halves can no
longer be apart from each other — one binary carries both — so what is left to ask is
which binary is answering.

`/healthz` is what answers the question without guessing. The read API reports its
own liveness *and* the `onepipeline` release it links:

```sh
curl -s http://127.0.0.1:8765/healthz
{"status":"ok","onepipeline_version":"<the onepipeline release this reader links>"}
```

That release is the reader's own, and it is a **different adoption** from
`config/onepipeline.version` — this host pins the engine CLI and this reader
separately, and the reader links whatever its release was built against. What the
field is for is being able to say which engine is answering rather than assuming it.

**The two are kept level, and the reason is read compatibility.** The reader parses every
run's journal, launch record and label overlay with the engine it links, and those
records are written by the engine `config/onepipeline.version` pins; a reader linking an
older engine than the writer is how a newer record schema has rendered as nothing here
before. The reader drives no run, so its pin governs no dispatch — what it decides is
whether the dispatching engine's records can be read — and the two are held level **not
by an operator remembering to check**:
`tests/test_linked_libraries.py::test_the_ui_api_links_the_pinned_engine`
reads the engine out of the bill of materials the adopted read API's npm platform
package ships under its `sboms/`, and fails
when it is not the release `config/onepipeline.version` names, so a bump that moves one
alone fails on this host rather than in what the browser then reads.

One record holds a pair apart, `DECLARED_UI_ENGINE_DIVERGENCE` beside that gate, which
admits exactly the linked and pinned engines it names with its reason and what retires
it. It names one pair now: the adopted read API links engine 0.144.2 while engine 0.145.1
dispatches, which changes no events schema. When a pair is declared, unequal events schema versions pass only for additive
changes within the same major version, naming the same event schemas and preserving
every known definition without removing, retyping or tightening a known shape or
requiring a new property; a new event kind is not additive, and waits for a read API
release. The takeover launch journey also proves the installed API serves the newer
takeover records. The browser drives no run and writes no driver claim. A read API
release linking the pinned engine retires a declared gap; a change failing either proof
waits for that release.
What `/healthz` is for from
here is the question that gate cannot answer — which release is answering **on this
port right now**, since both pieces load once at start and a server left running from
before a bump goes on serving what it loaded.

The pair has been apart before, and that history is worth keeping because it says what
the old freedom cost. The reader has been moved with the engine because a reader linking
an older onejudge than the one writing a run's reports refuses a newer report schema and
renders no transcript. Through an earlier adoption the reader linked onepipeline 0.19.0
while the CLI a dispatch ran was nine minor releases ahead. It was the reverse for two
adoptions — the engine pin was held at 0.18.4 for a settlement write-back defect that had
nothing to do with reading runs, and the Observatory was adopted anyway because the
reader carries its own engine. What ended that freedom is that a reader parsing records
a newer engine wrote has to understand them, and nothing here has loosened the gate
since.

`tests/dag_ui/test_dag_ui_serving_e2e.py` holds a freshly started server to the
adopted release from that same served surface: the view handed back is byte-for-byte
the npm bundle installed at `config/onepipeline-ui.version`, and the reader answering
links the engine the adopted wheel links. So a bump that installs one release and
serves another fails there instead of being noticed by a person.

### What the adopted view renders, and what it has nothing to render

**`onepipeline-ui` 0.106.0**, the release `config/onepipeline-ui.version` pins, carries
what makes this a supervising surface: the project sidebar grouped by each run's
effective group with its kind filter, a project's page listing the plan's registered
outputs, each launching session above the runs it launched
with their child runs nested under them, question cards answered by choice or in a
person's own words, the per-run **Stop** with the owner-naming refusal, and the
**Host** page with the one host-wide shutdown. It reads every turn whole from the
oneharness history file its record points at, through the engine's transcript
resolver, and a reference whose file this host no longer holds reads as **transcript
unavailable** rather than as an empty turn. A conversation draws each turn and tool call at the
time it ran, where a record says. A node's timeline always finishes loading,
and every list of events — a node's, **Overall**'s, a conversation's turns — reads oldest
first by each record's own time, so another record falling inside a dispatch splits its card,
which goes on below as **continued**. A running node and a live run's **Overall** open at
their newest event and follow new ones; scrolled up, **Jump to latest** goes back. A lost
connection to the server, and its return, are each a toast that leaves by itself or is
dismissed, never a message in the page, while **Offline** and the last update's time stand
beside the update setting for as long as the server is away. A channel message opens in a
drawer that reads as a letter: who sent what about which step, whether it still waits or how
it was answered, the message once, its answer, and every recorded field under a closed
**Record**. A node's **Task** tab
lists each skill its plan task requires, each linked to the `SKILL.md` at the commit its
worker received, from the links the engine's `skills-linked` record carries. It also shows
[the files each turn changed](#the-files-an-agent-changed),
[what each node did to budgets](#budget-changes-and-their-history) and
[what llmlint decided](#what-llmlint-decided-and-each-rules-history). The whole of the
supervising half is [Supervising from the browser](#supervising-from-the-browser) above; what belongs
here is what the view has to *render* and may find nothing behind.

It still carries what 0.6.3 added: it shows which release carried each landed node,
alongside every release event.
Opening a node whose dependency was adopted `published` shows what it waited on and
the versions that arrived; opening one held shows what it is held on, whether that is
an automated probe or a person's release step.

**On this host it has so far rendered none of that, and that is not a defect in the
view.** No run recorded here yet holds a release event: `ai-orchestrator` declares no
release target, and no plan launched from here has yet awaited one. The tracked
override `config/onevcs.releases.yml`, which `just repos-apply` installs as
`$ONEVCS_HOME/releases.yml`, gives this repository the `published` rung and each
producer this host installs a default target, so a node here that depends on a
producer's node waits for that producer's wheel — and the first run that does is the
first this view has a release row for. The consequence worth internalising is that this
surface fails *silently* in the direction of looking absent: an operator sees no
release row whether the release is unadopted or the target is undeclared, and the two
are indistinguishable from the browser. `ai-orchestrator` still declares no target of
its own — that would be a `release-targets.toml` at its root, which nothing here
writes — so a plan of this repository earns a release row only as a consumer.

What 0.6.3's *reader* answered differently is one number — `timeline_schema_version`,
which it serves at 7 where 0.6.2 served 6, with every other byte of the timeline and
conversation responses identical on the runs compared. 0.6.5 — the release between
that one and 0.7.0 — leaves the timeline route exactly there and repairs
the **conversation** route: a two-party
dispatch's transcript is the agent's turns, where every release before it read the
supervisor's relayed side as rows of its own and served the conversation at twice its
length. Measured by serving one runs root from a 0.6.4 and a 0.6.5 reader at once,
`report-shape`'s worker conversation is 8 turns on 0.6.4 and 4 on 0.6.5. Each of the
four extra rows 0.6.4 served carried the *previous* turn's reply as its `user`, an empty
`assistant`, a null `model` and no usage at all, so an operator saw the agent's answer
again on the user side and the transcript ran at twice its length; 0.6.5 serves the
agent's side as the transcript and gives each of the four turns its own `model` —
`claude-opus-5` on that conversation, where 0.6.4 served null on every turn of it. The
accounting does not move, because the duplicate rows carried no usage: the per-turn
`costUsd` figures sum to the same total on both. 0.6.5 also
moved the reader's own linked `onepipeline`, which is what `/healthz` reports: 0.6.4
answered `0.7.3` and 0.6.5 answers `0.18.3`, still not
`config/onepipeline.version` and still not expected to be.
`tests/dag_ui/test_dag_ui_serving_e2e.py` holds this on the served origin as an
operator's browser reads it — over HTTP — including that no span the read API serves for
a real recorded run carries a release. It renders nothing, and it needs no browser to
run: that a bundle draws what the reader serves is `onepipeline-ui`'s own tier to hold,
and a browser in a check tier here would be a browser on every publication's merge path,
which nothing on this host provisions. The
runs behind all of it are checked-in fixtures and cannot grow a release event, so what
fails the day a repository here declares a target is
`tests/e2e/publish_and_landing/test_release_adoption_in_force_e2e.py`, which asks every registered
identity — and that is when this page comes due.

### Which release *writes* what it reads

Those two pins say which reader answers. Neither says whether there is anything to
answer *with*, and that is a third pin: a run's turn transcripts are written by the
`oneagentgraph` **`onepipeline` links**, not by the one
`config/oneagentgraph.version` installs. onepipeline links it as a Rust library, so
the version in force is whatever that release's own build resolved — and the
installed engine says which that is, without a network or a clone: the npm platform
package `onepipeline-cli` installs ships a CycloneDX SBOM under its `sboms/`, declaring
one version per linked crate; on the adopted release that is **oneagentgraph 0.23.0**.

The session-conversation producer landed in oneagentgraph 0.3.3, so what put it in
force here was moving **`config/onepipeline.version`**, and installing a new
`oneagentgraph` alone had changed nothing:

```sh
grep -c oneharness-session runs/<run-id>/events.jsonl   # 0, for a whole release cycle
```

That is the failure this section exists to make cheap to recognise, because it
shows up as a route that renders and finds nothing behind it rather than as an
error. `tests/test_linked_libraries.py` now reads that SBOM on every gate run and
refuses a linked `oneagentgraph` below the producer release, so the silent version
of this cannot come back. It holds a **second** floor beside it, for the same class
of silence one layer in: 0.3.6 publishes the whole of a turn rather than an outline
— the tool result that answered a call, the live turn text, and the turn's own usage
— and under an older one this view renders a transcript with the tool results
missing from it and a cost of "Not reported", neither of which looks like a missing
producer. When a transcript surface is empty for a **new** run,
check the engine pin before the reader pins, and read the answer out of the run's
own journal: a member turn carries `labels.session` as `<stream>.<member>` —
`node-scope-….worker` — and an `oneharness-session` event carries the pointer and
its one artifact reference. `labels.session` is **not** `onevcs`'s session token,
which shares the key name and is spelled `s-<hex>`.

### What this host's own runs root costs to serve, and what it leaves out

Everything above is about which release answers. This is about serving **this host's
own** runs root — 454 recorded run roots — rather than a fixture tree, and it is
written down because the numbers are large enough to change how the view is used and
because the repair for them is in no published release yet.

**Which roots are served.** The reader serves every run root the adopted engine wrote
and none of the ones this repository's own pre-adoption implementation wrote. Measured
against that root: `onepipeline runs` surveys 385 run roots and names 70 more it
skipped, each with its reason; `GET /api/v2/runs?include_settled=true` answers 245, and
the 141 in the survey and not in that answer are exactly the 141 whose `launch.json` is
the pre-adoption shape — a `schema_version: 3` record with `channel_id`, `goal` and
`plan_name`, which the reader refuses with a `404 run_not_found` by id. **It reports
none of that**: those 141, and the 69 roots holding no `launch.json` at all, are absent
from the listing rather than named in it with a reason, so a run an operator cannot see
is indistinguishable from one the reader lost. `tests/e2e/publish_and_landing/test_legacy_runs_root_e2e.py`
is where that family's reader behaviour is held, and it holds the older shape — the one
with no `launch.json` — rather than this one.

**What that repaired, and it is the reason this host stopped serving a stand-in.** A
run launched from a plan-store project carries `"project": "<source>:<project>"` in its
`launch.json`, and `onepipeline-api` 0.6.4 refused that record outright: served from
one runs root at once, 0.6.4 answers `404 no recorded run` for `landed-claim`,
`aio-adopt-writeback` and `otg-tag-boundary` where 0.6.5 answers 200 with their
timelines and every conversation on them. That refusal is what a curated stand-in runs
root of rewritten launch records was standing in for on this host, and adopting 0.6.5
is what retired it.

**What a wait costs, and why the previous release made the view barely usable here.**
Through `onepipeline-api` 0.6.5 the reader surveyed the whole root on every request:
over this host's own root a first page of the run list answered in 17 to 40 seconds
*warm*, a run detail or a run-scoped timeline in about 20, and a browser — one page
load, one `/api/v2/events` subscription, one run list, then the selected run's detail
and timeline — sat on `Loading execution history…` for over a minute and a half before
showing anything. **0.7.0 bounds that** — and the adopted 0.12.1 keeps it for the run
list, which is why the numbers below are read off that route — and it is the difference
between a view an operator opens and one they avoid: on the same root the same request
answers in **0.03-0.45 s** warm on the adopted release, against 76 s on the first cold
one, measured over this host's root at 634 run roots; the figures 0.7.0 was first read
at were **0.09-0.17 s** warm against 41 s cold, a run detail in **0.01-0.32 s**, and a
live run's run-scoped timeline in **0.14 s**. 0.7.0's `telemetry_schema_version` was 15
where 0.6.5 served 14. What has *not* changed is the page size: `limit` is capped at 50,
so a several-hundred-run answer is still cursor-paged.

**The grouped listing is not bounded, and it is the view's landing page.** This is the
one reading to take away before opening a tab against this host's own root.
`GET /api/v2/projects` answered in **21 to 45 seconds on every request** — 44.5 s, then
21.2 s, then 36.1 s on three consecutive reads of one warm server — over the same 634
run roots, which it grouped into 164 groups carrying 526 runs, while
`GET /api/v2/runs` on the same server answered in 0.45 s. So the route the app now opens
on costs what the whole view cost through 0.6.5, and for the same reason: it surveys the
store rather than a page of it, and `limit` does not reach it. Two consequences. Serving
**this host's own root** to a browser, expect the landing view to sit there and the flat
run list (`?list=runs`) to be the fast way in; serving a fixture or a small root, the
difference does not arise. And nothing here can fix it — the repair is
`onepipeline-ui`'s, the way the flat list's was — so read a slow landing page as this
paragraph rather than as a dead server, and read `/healthz`, which answers instantly,
to tell the two apart.

**What an idle tab costs, and this is the one that was sharp.** Through 0.6.5, with
**one** idle `EventSource` connected — a browser tab left open, nothing clicked — the
reader held **98% of one core** over a 60-second measurement on this root, against 0%
with no subscriber and 0% on a one-run root: the survey ran on the stream's own interval
rather than on anything the tab asked for, so an operator who left the Observatory open
spent a core of this host on it. On 0.7.0 the same measurement over the same root reads
**0.00% of one core**, subscribed or not.

Both halves arrived together, in
[onepipeline-ui#46](https://github.com/nickderobertis/onepipeline-ui/pull/46), which is
also what moved the reader's own linked engine: `/healthz` answers `0.19.0` where 0.6.5
answered `0.18.3`. That was **past** the 0.18.4 `config/onepipeline.version` held the
engine CLI at then, and it is the reason the Observatory could be adopted while that pin
stayed put — the reader carries its own copy of the engine and reads runs with it,
whatever the CLI a dispatch runs is. That independence is what still holds now the pin
has moved past the reader's own engine instead. **What that release did
not touch is which roots are served** — the paragraph above still holds, and the 141
pre-adoption roots are still absent from the listing with no reason given.

## Photograph it

In `onepipeline-ui`, with the `dag-ui-screens` recipe of that repository — there, not
here: no recipe of this justfile photographs anything. The gallery is a development
tool of the repository that builds the view: it has the per-surface waits and the
fixture server this repository cannot reach, and this repository does not iterate on
the view. What is here instead is `just dag-ui` against a real runs root, which is the
surface an operator reads and the one these pages document.
