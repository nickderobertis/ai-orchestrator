# Host setup

The `onetaskgraph` plan-store CLI is installed from npmjs.com through `bun.lock`, as
`@onetaskgraph/cli` at the release `config/onetaskgraph.version` names.

The one-time, **manual** steps that bring a new machine to a working state — and,
just as importantly, what is **already automated**, so nothing here is redone by
hand. Everything below was reconstructed by reading the scripts on a host that had
just been brought up; this document exists so the next host is something to follow
rather than an investigation to repeat.

Add a subscription to an existing host? Only [The eight harness
logins](#4-the-eight-harness-logins) applies.

## What is already automated

**Do not install these by hand.** `just bootstrap` runs, in order:

1. `scripts/session-setup.sh` (below),
2. `scripts/workspace-install.sh --force` — the locked Bun install, applied to a
   discarded tree rather than reconciled with the one that is there (session setup
   already reconciles),
3. `scripts/nx.sh run-many -t bootstrap` — each project's own setup,
4. `git config core.hooksPath .githooks` — activates the pre-push `just gate` and the
   `commit-msg` subject policy, since the setting names the whole directory,
5. `git config receive.denyCurrentBranch updateInstead` — lets a local-mode
   lifecycle push land in this non-bare checkout,
6. `just github-usage-install` — puts onevcs's `gh` usage shim first on this host's PATH
   ([GitHub usage](#github-usage)),
7. `just oneharness-history` — turns oneharness's history on in this user's own config
   where that says nothing about it ([Conversations](#conversations)),
8. last, `just phi-plugins` — installs `oneanonymizer`'s `presidio` and `stanford` plugins
   into the host's one plugin directory, which every `phi` scan only reads.

`scripts/session-setup.sh` also runs on every Claude Code SessionStart hook, and is
idempotent. It:

- `uv sync`s the exact `onejudge` (`config/onejudge.version`) and `oneharness`
  (`config/oneharness.version`) versions into the worktree's `.venv` and verifies
  each as both a distribution and a CLI;
- brings the published tools this repository configures — `oneagentgraph`, `onevcs`
  and the judged-lint tier's `llmlint` with its `llmlint-test` from PyPI through that same `uv sync`, into
  the worktree's own `.venv` rather than anywhere the host shares, verified the same
  two ways, and the
  engine `onepipeline` (`onepipeline-cli`), the read API `onepipeline-ui`
  (`onepipeline-api-cli`) and the plan store `onetaskgraph` (`@onetaskgraph/cli`) from npmjs.com through `bun.lock`, installed frozen — at the
  releases adopted in `config/<tool>.version` — refusing a checkout whose installed
  binary reports another version than its pin;
- starts the host sweep detached from the hook, at most one at a time and once an hour
  ([The host sweep](#the-host-sweep-detached-one-at-a-time-once-an-hour));
- installs `bun` via npm, and `codex` via npm when it is absent, exposing a stable
  `~/.local/bin/codex`;
<!-- llmlint: ignore-block[no_redundant_instruction_pointers] The task that made session setup the only provisioning requires this page to point at the one statement of that rule rather than restate it, and this page is read on a new host before anything has loaded the root guidance. -->
- installs the worktree's `node_modules` from `bun.lock` through
  `scripts/workspace-install.sh` — the only install a worktree gets, which `AGENTS.md`
  states once under "The checks";
<!-- llmlint: ignore-end[no_redundant_instruction_pointers] -->
- wires allowlister's codex `repo-write` PreToolUse hook — **only if allowlister is
  already installed** (see [step 6](#6-install-allowlister-nothing-automates-this));
- persists the session's `PATH` into Claude Code's
  session env file, creating its parent directory when the config directory is new;
- last, runs `just repos-bootstrap`, which provisions the **registered sibling
  checkouts' gates** and relays its report without letting a sibling's failure
  change this session's exit status;
- times every step into a host-wide record, and names its slowest step on stderr when
  the whole run took 10 s or more ([The timing record](#the-timing-record)).

What automation cannot do is authenticate an account, install allowlister, or rebuild the per-machine repository registry. That is
exactly what the rest of this document is.

### GitHub usage

This host makes most of the account's GitHub requests, so it records each one where it is
made. **What is recorded**: every request a `gh` call makes, through onevcs's shim, and every
request the engine, the plan store and onefollowup send, which their pinned releases record
themselves — each one line in this host's own store under `$ONEVCS_HOME/usage` (where
`ONEVCS_USAGE_DIR` points, when set): its tool and caller, route and repository, outcome, the
fingerprint and type of the credential it used, the manager session it ran under, and the
account's `core` or `graphql` reading GitHub returned on that response. Recording spends no
GitHub request, nothing installed here runs on a schedule, and compaction starts itself from
any recording onevcs process.

**The install** is `just github-usage-install`, a step of `just bootstrap`, and idempotent:
`onevcs usage shim install` writes the shim to `~/.local/share/onevcs/shim/gh`
(`ONEVCS_USAGE_SHIM_DIR` names another directory), and one marked line in `~/.profile` and
one in `~/.bashrc` put that directory first on PATH. That is what reaches all three PATHs a
`gh` runs under here: a login shell, whose `~/.profile` puts `~/.local/bin` — where this
host's real `gh` lives — first, so the line follows it; an interactive shell, through
`~/.bashrc`; and every agent session, whose PATH `scripts/session-setup.sh` rebuilds with
`~/.local/bin` first, so it puts the shim directory ahead of that. **A cron job is not
covered**: cron's default environment is `PATH=/usr/bin:/bin`, which only root can write
to, so a cron job that should be recorded sets `PATH=$HOME/.local/share/onevcs/shim:...`
first on its own line. The shim runs the `onevcs` of the canonical checkout by its absolute
path, so the install refuses one missing or off `config/onevcs.version`; run it from any
checkout, after the canonical one is bootstrapped. Where that binary is later gone, the shim
runs the next `gh` on PATH and records nothing.

**Reading it** is `just github-usage`, which is `onevcs usage report` with the arguments
given:

- `just github-usage --window last-exhausted` — where the last window that ran out went;
  `--window current`, an epoch second it resets at, or `<from>..<to>` name others;
- `--by manager-session` — each manager session's share: its own commands and recipes and
  the runs it launched, which carry the session that launched them;
- `--ci registered` (or `--ci <owner/name>`) — adds the CI jobs' records, each job's kept in
  its own log and workflow artifact;
- `--json` — the versioned object.

The account's total is read from the recorded calls themselves, from the readings GitHub
returned on them, so an hour in which this host made no call has no reading here. Another
machine's records stay on that machine: run the report there.

<!-- llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] The task adopting the usage shim requires this page to state what a report costs, since that cost is what the user asked to keep small. The two bounds `onevcs usage report --help` states at the pin, three lookups per token and 60 requests for `--ci`, are reconciled against the installed onevcs by `tests/e2e/github_usage/test_github_usage_recipes.py`; the retry interval and the per-repository figures are onevcs's design figures, which no command of the pinned release prints. -->
**What a report costs.** A report reading this host's store spends nothing, except that the
first time it meets a token this host recorded it spends one request to learn its account,
trying again at least an hour later only where GitHub refused it for quota or did not
answer, at most 3 times ever for one token. A token the report cannot read stays apart under
its fingerprint, with a range for any remainder it could change, until a report is run once
with that token in `GH_TOKEN`. Beyond that only a report asked with `--ci` spends any: 2 to
3 requests for one repository, about 38 for all registered ones over an ordinary hour, at
most 60, and none for an ended window asked about again, whose listing it keeps.
<!-- llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate] -->

**Bypassing it**: `ONEVCS_USAGE_DISABLE=1` for one command, or the real `gh` by its absolute
path (`~/.local/bin/gh` here). **Removing it**: `just github-usage-uninstall` deletes the
shim (`onevcs usage shim remove`) and exactly the two marked lines, and nothing else; the
records stay in the store.

### Conversations

llmlint and llmlint-test record which conversation reached each verdict, and oneharness
keeps that conversation only where its history is on. This repository's role files turn it
on for orchestrated work; most repositories' own `oneharness.toml` says nothing about it.

So `just oneharness-history`, a step of `just bootstrap`, writes `history = true` into this
user's own oneharness config, `~/.config/oneharness/config.toml` (under `XDG_CONFIG_HOME`
when set, or the file `ONEHARNESS_CONFIG` names), where that file is absent or says nothing
about history. A file that sets it either way, itself or through a file it `extends`, is
left byte for byte, so to keep no conversations set `history = false` there. A repository's
own `oneharness.toml` still wins over it. What llmlint's own records take, and how to reduce
it, is [the DAG view's page](dag-ui.md#the-space-each-history-takes).

### The host sweep: detached, one at a time, once an hour

`just sweep` — `onevcs sweep` then `oneagentgraph sweep` — is the only automatic caller
on this host of the dead publication and recovery workspaces, the session records beside
them, and oneagentgraph's own scratch: the engine's idle maintenance returns pool slots
and retires finished branches, and reaches none of those. It does not reach a
dispatch's scratch, which is the engine's: removed when its run settles with every node
done, and kept by a run that ended any other way or paused, whose `just status` and
`just results` print a `scratch kept:` line naming each directory and its size. Once
such a run has ended, `onepipeline scratch discard <run-id>` removes that scratch and
nothing else of the run. Session setup once ran `just sweep` in the
SessionStart hook's foreground, and when onevcs 0.34's finished-branches pass took
longer than the hook's timeout, every session and every dispatch waited out the timeout
and skipped the steps after the sweep.

So session setup never waits on it. It runs `scripts/host-sweep.sh --detach`, which
starts the recipe as a **job detached from the hook** — the session hook's own job,
started with `setsid` as `just repos-bootstrap --detach`'s are, and not one of the
engines' processes the rule against `nohup` and `setsid` by hand is about — and returns
at once. The recipe's default four-hour floor applies. Three things bound it:

- **One at a time, host-wide.** Every sweep holds one `flock` on
  `${XDG_CACHE_HOME:-$HOME/.cache}/ai-orchestrator/sweep/lock`, a path no checkout or
  worktree decides, so the canonical checkout, the isolated clones and every dispatch's
  worktree share it. A session start that finds it held starts nothing and names the
  holder; `just sweep` run by hand takes the same lock, and while another holder has it
  says so, naming the holder's process and its log, sweeps nothing, and exits non-zero.
- **At most once an hour.** A session start launches a job only when none completed
  within the interval `HOST_SWEEP_INTERVAL_SECONDS` declares in the script — an hour — read
  against the `completed` stamp beside the lock, which a sweep run by hand writes too. A
  `--dry-run` neither reads nor writes it. A record no sweep wrote — a key it never
  writes, a key twice, a malformed value, a status its exit contradicts — is refused by
  name and read as none, so a sweep starts; a stamp up to
  `HOST_SWEEP_CLOCK_STEP_SECONDS` ahead of the clock is the sweep that just ran, since a
  clock corrected by stepping can move back past it.
- **Failures are reported, never swallowed.** The job's output is `sweep.log` beside the
  lock. A sweep that ended non-zero is named with its exit status and log by every session
  start until the next one runs — its log then kept as `sweep.failed.log` — and never
  changes session setup's exit status.

Only `flock`'s contention outcome is read as a held lock: `flock -E` gives it a status of
its own, and any other failure of `flock` is named on the start's or the hand-run's output
— or in the job's log — and ends it non-zero, sweeping nothing. A start never waits on
the job it launches, not even for it to start: a launch that fails — a host without
util-linux's `setsid` — writes its error to `sweep.log` and leaves the job's `job` record
beside the lock, which a finished job removes, so the next start finds it with the lock
free, names that job as never having finished cleanly, with its log, and sweeps again;
a job that swept but could not remove its record says why in that log. To
sweep now, run `just sweep`; to see what it would reclaim, `just sweep --dry-run`.

### The sibling gates: `just repos-bootstrap`

A dispatch publishes through its target repository's own merge path, and for a local
identity that is the target's `pre-push` gate, run on this host with whatever tools this
host has. Provisioning this checkout says nothing about those, so a correct, committed
change once spent three publication attempts discovering, tool by tool, what an
onetaskgraph gate needed — `cargo-deny`, `cargo-machete`, then the pinned `release-plz`.
A Codex dispatch never runs the target's Claude session-start hook, and the engine's
dispatch-env hook runs before a session opens, so the one place that reaches every
dispatch is this repository's own session setup, and its last step is:

```sh
just repos-bootstrap
```

It runs each registered checkout's **own** `just bootstrap` — every target repository
defines one, and each is idempotent by that repository's design — reading the checkouts
from the same list `just repos-apply` registers — this host's own
`${XDG_CONFIG_HOME:-$HOME/.config}/ai-orchestrator/onevcs.checkouts`, refused by name
when missing — through the same reader, and skipping a path this host does not have the same way. Two
kinds of checkout are skipped on purpose: a checkout of this repository, because the
session setup calling it is one of this repository's own and running
`workspace-install.sh --force` in a checkout another manager is working in would
discard that manager's `node_modules` under a live gate; and a call nested inside
another `repos-bootstrap` — a sibling's bootstrap reaching this recipe through a session
setup of its own — which provisions nothing, because the caller above it already is.

What it costs is bounded two ways. It is **memoized per checkout** on that checkout's
`HEAD` plus the bootstrap inputs it can name without executing anything — the justfile
as `just --dump` parses it and every file the `bootstrap` recipe body names — under a
memo root beside the Nx cache and outside every worktree, which the recipe's first line
of output names on every run, so a session start where nothing moved is one read per
checkout; to force one checkout's bootstrap, delete its memo directory under that root
(each records the path of the checkout it is for) and run the recipe again. And it holds a
**per-checkout lock**, so two callers never run one checkout's bootstrap at once.

It runs two ways, and they share the memo, the lock, and each checkout's log and state.

**By hand** — `just repos-bootstrap` — it bootstraps in the foreground: a caller that
finds a checkout locked waits for it, up to half an hour, then reads the memo the holder
recorded against the checkout as it stands when the wait ends.

**At session start** — session setup runs `just repos-bootstrap --detach`, and `just
bootstrap` reaches it the same way — it runs no bootstrap itself. The Claude Code
SessionStart hook carries the timeout `.claude/settings.json` names, and a sibling whose
first bootstrap took longer was once killed there with no memo written, to start again
from nothing at the next session. So for each checkout whose memo does not match and
whose lock is free, it starts that checkout's bootstrap as a **job detached from the
hook**, in a session of its own, hands it the lock, and returns whatever the job is
doing. The job holds the lock until it exits, appends its output to `bootstrap.log` in
the checkout's memo directory, and keeps a `state` file there — `running` with its
process and the `HEAD` it began at, then how it ended — and writes the memo only when
the bootstrap succeeded with `HEAD` where it began. A job killed partway leaves `running`
behind and no memo; one whose checkout's `HEAD` moved under it ends `stale` and writes
no memo either, since what it provisioned is a tree the checkout no longer is. A
checkout whose lock is held is never started a second time; a checkout whose memo
matches is never started at all.

It prints one line per listed checkout, opening with what happened to it, and a summary
counting each outcome; `tests/release_pins/test_repos_bootstrap_docs.py` holds this list to exactly
the outcomes the script reports:

- `ran` — by hand: that sibling's own bootstrap ran and succeeded; the line names the log
  its output was kept in.
- `unchanged` — its memo matches, so nothing ran; after a detached job, the line says
  when it completed.
- `started` — at session start: a job was started for it; the line names the job's
  process and its log.
- `running` — at session start: a job, or a caller by hand, holds its lock and its
  `HEAD` has not moved; the line names the holder's process, and nothing was started
  beside it.
- `stale` — at session start: its `HEAD` moved since the job began — either the job is
  still running, and nothing is started beside it, or it has ended without writing a
  memo and a new job was started.
- `skip` — nothing to run, with the reason: not on this host, a checkout of this
  repository, no justfile, or no `bootstrap` recipe.
- `refused` — it could not get as far as running: a justfile `just` could not read a
  `bootstrap` recipe out of, a directory it could not enter, a memo, log or state it could
  not write, a `HEAD` naming a commit git cannot read, a job that did not start, or, by
  hand, a lock another caller held too long.
- `failed` — by hand, the bootstrap ran and exited non-zero, and the line names the exit
  status and the log. At session start, the last job exited non-zero or was killed
  before it finished; the line says which, names that job's log — kept as
  `bootstrap.failed.log` — and says a new job was started.

A `failed` or `refused` line makes the recipe exit non-zero; session setup logs it and
continues, since a sibling's gate missing a tool is a report for whoever runs that
sibling's bootstrap by hand, never a reason for this session to be without a toolchain.
It runs each sibling's bootstrap **exactly as that repository defines it**: what a
bootstrap does to the host is that repository's decision, and a defect there is that
repository's to fix.

A journey of session setup names its own checkout list in
`ORCHESTRATOR_REPOS_BOOTSTRAP_CHECKOUTS`, so the real script can be driven over
stand-ins the journey registers rather than over this host's siblings.

### The timing record

Every run of `scripts/session-setup.sh` — the SessionStart hook, `--provision-only` from
the pre-push hook, or a hand run — and every host-sweep and sibling-bootstrap job it starts
appends to one file every checkout on the host shares,
`${XDG_CACHE_HOME:-$HOME/.cache}/ai-orchestrator/session-setup/timing.log`, which only
`scripts/setup-record.sh` writes. Every line opens `<UTC time, ms> pid=<writer>
entry=<session-start|provision-only|manual|host-sweep|repos-bootstrap> session=<the hook's
session id, or -> checkout=<path> event=<event>`, then:

- `begin source=<startup|resume|-> load=<1m>,<5m>,<15m> live=<jobs, or ->`, first and
  before any step, so a run the hook's timeout kills still shows it started; `live` lists
  each detached job then alive, as `host-sweep:<pid>` and `repos-bootstrap:<checkout>:<pid>`;
- `step step=<name> started=<time> seconds=<duration> status=<exit status|skipped>`, one per
  top-level step, in the order run;
- `found step=<host_sweep|repos_bootstrap> line=<text>`, each line those two starts
  printed, redacted;
- `end seconds=<total> slowest=<step> slowest_seconds=<s> exit=<the script's exit status>`;
- for a job, `job-start parent=<pid of the setup that started it, or ->` and `job-end
  seconds=<s> exit=<the exit its completed or state file records>`.

It stays at two files: a writer's first line moves a record at or over 4 MiB to
`timing.log.1` under a non-blocking `flock` on `timing.lock`, so overlapping writers rotate
once, and each file holds at most the cap plus the lines of writers already running when it
crossed. A record that cannot be written costs one stderr line, a job's in its own log, and
changes nothing else. A run of 10 s or more prints one `session-setup: slow start:` line
naming its slowest step and this file.

To read a slow start, find the `event=end` with a large `seconds` and read its `slowest`;
read that pid's `begin` for the `load` and the `live` jobs; line up the other pids' `begin`
and `end` times for the runs that overlapped it; and follow the `job-start` and `job-end`
of each pid its `live` named.

## 1. Prerequisites nothing here installs

| Tool | Why this repository needs it |
| --- | --- |
| `git` | every checkout, worktree, clone, and merge in the lifecycle |
| `just` | the whole command surface; the host sweep session setup starts detached is the `just sweep` recipe |
| `uv` | installs the pinned onejudge, oneharness and llmlint into `.venv` |
| `gh` | GitHub publication (PRs, checks) and repository-type inference (`gh api user --jq .login`) |
| `node` / `npm` | how the codex CLI and bun are installed |

One of those fails quietly enough to call out: **`npm`**. `bun` is a required
dependency, so its absence does fail session setup (non-zero exit), while the codex
install merely degrades:

```
session-setup: cannot install required bun: npm is not installed
session-setup: npm not found; cannot install codex (live path can still use claude-code)
```

## 2. Accounts and git identity

```sh
gh auth login
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

The identity is not cosmetic: dispatched lifecycle agents commit on this host, and
git refuses to commit without one.

## 3. Clone both checkouts, then bootstrap

The self-dispatch rule in [`AGENTS.md`](../AGENTS.md) requires **two** checkouts of
this repository: the canonical one, which is only ever fast-forwarded after a merge
lands and is never worked in, and an isolated safety clone that dispatched work is
actually cut from.

```sh
mkdir -p ~/projects
git clone https://github.com/nickderobertis/ai-orchestrator.git ~/projects/ai-orchestrator
git clone https://github.com/nickderobertis/ai-orchestrator.git ~/projects/ai-orchestrator-isolated
cd ~/projects/ai-orchestrator
just bootstrap
```

Bootstrap only the canonical checkout. The safety clone needs to exist and stay
clean: every run clones it again, and the lifecycle points that per-run clone at
`.githooks` itself before adding a worktree.

## 4. The eight harness logins

Every role's chain — worker, judge, orchestrator, llmlint — names the same eight
identities and differs only in their order, so an identity nobody logged into is
quota that role loses once everything ahead of it is exhausted. Log in to all eight:

| Identity | Command |
| --- | --- |
| `claude-code:primary` | once, in the canonical checkout: `CLAUDE_CONFIG_DIR="$HOME/.claude" claude`, then `/login` if it is not logged in — it shares the default `claude` login's credentials ([why once](#how-the-primary-identity-authenticates)) |
| `claude-code:alternate` | `CLAUDE_CONFIG_DIR="$HOME/.claude-alt" claude`, then `/login` |
| `claude-code:alternate2` | `CLAUDE_CONFIG_DIR="$HOME/.claude-alt2" claude`, then `/login` |
| `claude-code:alternate3` | `CLAUDE_CONFIG_DIR="$HOME/.claude-alt3" claude`, then `/login` |
| `claude-code:alternate4` | `CLAUDE_CONFIG_DIR="$HOME/.claude-alt4" claude`, then `/login` |
| `claude-code:primary-backup` | `CLAUDE_CONFIG_DIR="$HOME/.claude-primary-backup" claude`, then `/login` |
| `codex` | `codex login` |
| `codex:alternate` | `CODEX_HOME="$HOME/.codex-alt" codex login` |

Leaving one unauthenticated is safe but not free of consequence — it reports
`auth` and falls through to the next candidate, costing that role the quota rather
than breaking it. Check a Codex login with
`CODEX_HOME="$HOME/.codex-alt" codex login status`; check every identity with the
probe in [step 8](#8-verify-the-host).

### Where each Claude identity's directory lives

Each Claude identity reads its config directory from one variable, which
`scripts/claude-alt-config-dir.sh` derives for every wrapper and hook:

| Identity | Variable | Default |
| --- | --- | --- |
| `claude-code:alternate` | `ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR` | `$HOME/.claude-alt` |
| `claude-code:alternate2` | `ORCHESTRATOR_CLAUDE_ALT2_CONFIG_DIR` | `$HOME/.claude-alt2` |
| `claude-code:alternate3` | `ORCHESTRATOR_CLAUDE_ALT3_CONFIG_DIR` | `$HOME/.claude-alt3` |
| `claude-code:alternate4` | `ORCHESTRATOR_CLAUDE_ALT4_CONFIG_DIR` | `$HOME/.claude-alt4` |
| `claude-code:primary-backup` | `ORCHESTRATOR_CLAUDE_PRIMARY_BACKUP_CONFIG_DIR` | `$HOME/.claude-primary-backup` |
| `claude-code:primary` | `ORCHESTRATOR_CLAUDE_PRIMARY_CONFIG_DIR` | `$HOME/.claude` |

A host whose directories are not the defaults says so in its **identities file**,
`$XDG_CONFIG_HOME/ai-orchestrator/claude-identities.env`, or
`$HOME/.config/ai-orchestrator/claude-identities.env` when `XDG_CONFIG_HOME` is unset,
empty or not an absolute path. It sits outside every checkout, and every entry point
reads it — the wrappers and the launch verbs — so it reaches the hooks that source no
shell profile.

- It admits those six names and nothing else, one `NAME=value` per line, in the same
  dialect as the credentials `.env`.
- For each name, a non-empty value in the environment wins over the file, and the file
  wins over the default.
- Values are literal: nothing is expanded, so write absolute paths rather than `$HOME/…`
  or `~`.
- Any other name, a malformed line, a relative value, or a path that is not a readable
  file stops every wrapper before oneharness starts, naming the line or the variable and
  echoing no value.

It is **not** the credentials `.env` at the checkout root: that file belongs to one
checkout and carries secrets, while this one belongs to the host and carries none.

On the WSL box whose `~/.claude` is logged in as the primary-backup account, because
that is its remote-control identity, the primary account lives in `~/.claude-primary`,
and the file reads:

```sh
ORCHESTRATOR_CLAUDE_PRIMARY_BACKUP_CONFIG_DIR=/home/<user>/.claude
ORCHESTRATOR_CLAUDE_PRIMARY_CONFIG_DIR=/home/<user>/.claude-primary
```

### How the primary identity authenticates

<!-- llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] claude-code's on-disk layout has no source to derive from; step 8's probe, named below, is its check. -->
With nothing exported and no identities file, `claude-code:primary` runs with
`CLAUDE_CONFIG_DIR=$HOME/.claude`, which is where the default `claude` login keeps its
credentials. So the primary identity **authenticates on the default login's
`$HOME/.claude/.credentials.json`**: it is the same account, and a token refresh by
either one is read by the other. Its onboarding state is its own: claude-code with
`CLAUDE_CONFIG_DIR` set keeps that state in `$HOME/.claude/.claude.json`, separate from
the default login's `$HOME/.claude.json`.

Confirm it on a host with a per-identity probe for `claude-code:primary` — `oneharness
run --config oneharness.toml --harness claude-code:primary` under the environment a
launch establishes. It names one candidate,
so a fall-through cannot answer for another account. An operator runs it: the pre-push
hook's `just smoke`, spent when a push touches the harness routing files, runs one turn
on the chain's first candidate that runs and never pins `claude-code:primary`, so it
does not confirm this. A turn that ran authenticated
reports `"ran": "claude-code:primary"` with an empty `fell_through`. That probe is also
what shows either path above has moved: the turn then stops running authenticated as
the primary.

That statement rests on one such turn, traced with `strace -f` on claude-code 2.1.272.
It ran on `claude-code:primary` with no fall-through and billed tokens. It opened
`$HOME/.claude/.credentials.json` only for reading. claude-code wrote its state through
`$HOME/.claude/.claude.json`, and no process of the turn opened `$HOME/.claude.json`.
<!-- llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate] -->

#### The commands

**An existing host that exports nothing.** Log in the primary-backup:

```sh
CLAUDE_CONFIG_DIR="$HOME/.claude-primary-backup" claude   # /login, then exit
```

**The WSL host whose `~/.claude` is the primary-backup login.** In order:

1. Write the identities file. The unquoted heredoc writes the two lines above with
   `$HOME` expanded, and the helper names the file's location:

   ```sh
   cd ~/projects/ai-orchestrator
   file=$(bash -c 'source scripts/claude-alt-config-dir.sh; claude_identities_file_path')
   mkdir -p "$(dirname "$file")"
   cat > "$file" <<EOF
   ORCHESTRATOR_CLAUDE_PRIMARY_BACKUP_CONFIG_DIR=$HOME/.claude
   ORCHESTRATOR_CLAUDE_PRIMARY_CONFIG_DIR=$HOME/.claude-primary
   EOF
   ```

2. Log in the Primary account in its own directory:

   ```sh
   CLAUDE_CONFIG_DIR="$HOME/.claude-primary" claude   # /login, then exit
   ```

## 5. Workspace trust needs no pass

Nothing marks a checkout or a worktree trusted for claude-code, and nothing has to.
Every dispatch runs claude-code in bypass mode (`mode: bypass` in
`graphs/node-scope.yaml`, and the launcher's `--oneharness-mode` default), and in an
untrusted directory that mode runs the turn and the `SessionStart` hook the checkout's
`.claude/settings.json` names, ignoring only `permissions.allow` — which bypass mode
makes moot. `just smoke` re-takes that on every run, driving claude-code as a dispatch
does in a fresh directory nothing has trusted and failing unless its `SessionStart`
hook ran.

<!-- dated-claim: incident the measurement that retired the trust-marking pass, kept as the reason nothing marks trust any more; `just smoke`'s trust probe is what re-takes it on every run -->
**History.** Until 2026-09-21 this host marked every checkout and worktree trusted in
each Claude identity's `.claude.json` — at session setup, and from a `post-checkout`
hook as git created each worktree — because an untrusted directory once blocked a
dispatch on an approval nobody could give. The plan that removed it measured claude-code
2.1.278 on this host first: in a fresh untrusted git directory whose
`.claude/settings.json` carried a `SessionStart` hook and a `permissions.allow` entry,
`claude -p --permission-mode bypassPermissions` ran the turn, fired the hook, and
ignored only `permissions.allow`, with the warning "this workspace has not been
trusted". The marking bought a dispatch nothing, and it is gone.

### Your own sessions record themselves, and Codex needs its hooks feature

The four `[[sync.hooks]]` entries in `oneharness.toml`, committed by `oneharness sync` into
`.claude/settings.json` and `.codex/hooks.json`, record each prompt you type, each
question-tool answer and each tool call of your own Claude Code or Codex session in this
checkout into oneharness's history, which is what the engine checks a brief's, plan's,
reply's or answer's quotes of your words against. Claude Code loads them with no setting.
<!-- llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] Codex's feature flag is Codex's own contract, which no gate here can read on a host that may not install Codex; the task adopting the recording hooks requires this page to say how to enable it, and `codex features list` below is where a reader checks it against the installed Codex. -->
**Codex loads `.codex/hooks.json` only while its `hooks` feature is enabled** in your Codex
config: `codex features list` shows the `hooks` row's effective state, and `codex features
enable hooks` writes `[features]` `hooks = true` into `~/.codex/config.toml` where it is
off. A session that loaded no hooks records nothing, so every brief quoting it is refused.
<!-- llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate] -->

## 6. Install allowlister (nothing automates this)

Session setup wires the hook but never installs the tool; a host without it gets
only a log line:

```
session-setup: allowlister not found — codex bypass mode would be ungated (install: https://github.com/nickderobertis/allowlister)
```

That matters here more than the wording suggests. Everything dispatches in
`--oneharness-mode bypass` — no approvals and no inner sandbox — because codex's own
`workspace-write` sandbox needs unprivileged user namespaces this host disallows,
and the container is the boundary instead. allowlister's `repo-write` PreToolUse
hook is the remaining **per-tool-call** guardrail on codex.

Install it from <https://github.com/nickderobertis/allowlister> per its README, then
confirm it resolves and rerun session setup, which wires the hook for you:

```sh
command -v allowlister
just session-setup
```

The wiring itself is not a step you perform: session setup runs
`allowlister init --harness codex --profile repo-write -y --no-history` on every
session once the binary is on `PATH`, and the log line above stops appearing.

## 7. Rebuild the repository registry

The registry lives under `~/.onevcs` (override the whole state root with
`ONEVCS_HOME`) and is **per-machine and untracked**, so a new host starts with none
of it and no lifecycle dispatch can resolve a repository. What it should hold comes
from three places — the host's own checkout list and rules overlay, each repository's
own declaration, and the tracked rules, release and workspaces files here — and one
recipe applies them:

```sh
just repos-apply
```

- **The host's checkout list**,
  `${XDG_CONFIG_HOME:-$HOME/.config}/ai-orchestrator/onevcs.checkouts`, outside every
  checkout — every checkout this host works in, one `~/path` or absolute path per line,
  `#` comments allowed. Nothing tracked stands in for it: when it is missing, `just
  repos-apply` and `just repos-bootstrap` (session setup's call included) refuse naming
  that path, and `--checkouts FILE` reads another file alone
  (`scripts/registered-checkouts.sh` is the one reader for both). `onevcs register`
  resolves each path's own `origin` to a repository identity, so several checkouts of
  one origin (this repository's publication checkout and its safety clones) share one
  identity and therefore one policy.
- **Each repository's own `onevcs.toml`** — the `[policy]` at its root declares its
  default `publication` and `approvals`, and optionally `base_merge`, `[policy.drafts]`
  and `[policy.checks] wait_seconds`, each spelled as a rule spells it, at
  `schema_version = 2`. `onevcs` reads it from the checkout, so a registration needs no
  edit here; this repository's declares `local-direct` / `none`.
- **`config/onevcs.rules.yml`** — the base rules file, holding no rule: only its
  `trailer_prefix` and the reviewed `default:` (`change-open` / `required`). It is
  installed to `$ONEVCS_HOME/rules.yml` by `onevcs rules apply --base
  config/onevcs.rules.yml`, with the host's overlay
  `${XDG_CONFIG_HOME:-$HOME/.config}/ai-orchestrator/onevcs.rules.yml` laid over it as
  `--overlay` when that file exists. The verb composes, validates and installs
  atomically at the registry's own rules reference. A host rule overrides a declaration
  field by field — first match wins, and a rule may set one field alone — so the overlay
  holds rules only to override a declaration or for a repository that declares
  nothing, every private one among them, declaring its `visibility: private` so the
  host is never asked. The `trailer_prefix` applies to every repository:
  `Orchestrator-` is the prefix every provenance trailer on this host is spelled under,
  and a preserved branch whose marker uses a prefix the rules file does not name is
  reported unrecognized and refused publication — so dropping that key strands every
  branch preserved before the adoption. `just recoverable` is where you would see it.
- **`config/onevcs.releases.yml`** — the release override, installed to
  `$ONEVCS_HOME/releases.yml`. It decides how a node waits on another repository's
  release: this repository's nodes resolve the `published` rung, so one that depends
  on a producer's node waits for the release carrying that work rather than adopting
  its branch. Every other rule names a producer's `default_target`, which is what a
  consumer naming no `consumes` waits for, and is one of two kinds. Each producer this
  host installs — those `pyproject.toml` and `config/*.version` pin, `llmlint` among
  them — names the wheel this host installs. A producer this host installs nothing of — `printobserver`, whose
  default is `github-release` — names the artifact a consumer outside this repository
  waits on, so a `published` node of a `local-direct` repository elsewhere can wait on
  its release; `orchestrator/host_installs.py`'s `CONSUMER_DEFAULTS` lists those. Every rule merges the
  producer's own `release-targets.toml` and restates no target of its own, and the
  file's header says why this repository's rung is `published`. The candidate is
  validated through `onevcs release targets` in a scratch home, so a document `onevcs` cannot load — a rung it does not know, a
  `default_target` naming no target — is refused by name and replaces nothing.
- **`config/onevcs.workspaces.yml`** — the workspaces file, installed to
  `$ONEVCS_HOME/workspaces.yml`. It sizes each identity's pool of warm worktree slots
  and says what a return clears: the shared default pools every identity at one slot
  with unbounded overflow, and this repository's `.logs/` is deleted on every return.
  **It names no pool maintenance for any repository.** Each repository declares its own
  maintenance command in a tracked `onevcs.toml`, in the shape onevcs's own contract
  states, which `onevcs pool declaration <root>` reads back and the engine's idle
  maintenance runs in that repository's idle slots; a host `maintain` in a workspaces file still applies to a
  repository that declares none, and this host uses it for none, so such a repository is
  not maintained.
  <!-- llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] The task adopting declared maintenance requires this page to say how a Rust repository's maintenance is installed, so a maintainer does not reinstall a tool here; each repository's own `onevcs.toml` is the source, read back by the `onevcs pool declaration <root>` named above, and those declarations land in their own repositories, where no gate here can read them yet. -->
  Each Rust repository's declaration runs the released `cargo-prune-superseded` through
  a recipe of its own, installed by that repository's own `just bootstrap`, which `just
  repos-bootstrap` runs, so this host installs nothing for it.
  <!-- llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate] -->
  **A host sets its own pool size in
  `${XDG_CONFIG_HOME:-$HOME/.config}/ai-orchestrator/workspaces.yml`, never by
  editing the tracked file**: that file — beside `claude-identities.env`, outside every
  checkout — has the same schema and version and is partial, its `default` keys
  replacing the tracked `default`'s key by key and each of its `rules` replacing the
  tracked rule with an identical `match` whole or being appended; the recipe composes the
  two (`orchestrator/workspaces_overlay.py` states the rule) and installs the tracked
  file alone when the host file is absent. An identity with several execution
  checkouts spends its pool one slot per lender, so size `pool` per lender you
  alternate — this repository alternates two, so a host that wants both warm gives
  it `pool: 2` there. A host overlay written while the tracked file maintained Rust
  identities with `cargo sweep` copied that `maintain` into each rule it sized, because a
  rule replaces the tracked one whole; retire those once the repositories' own
  declarations have landed by deleting every `maintain:` line from the overlay, deleting a
  rule left with nothing but its `match`, keeping `delete: [".logs/"]` on a rule for this
  repository, and re-running `just repos-apply`. The composed document is what is
  validated through `onevcs pool
  status` in the same scratch home, so a malformed value, a `delete` climbing out of
  the worktree, or a default admitting no session is refused by name and replaces
  nothing, and a host file off the schema is refused by the composer before that.
  Absent, an `onevcs` before the pool reads a byte-identical registry, so it is safe
  beside live runs of an older engine.

The recipe is re-runnable and idempotent — registration is keyed by alias and the
rules file, the override and the workspaces file are each replaced whole, so a second
run leaves the registry a first one did. Run it again after editing the host's list or
either overlay, after a repository's declaration changes, and after cloning a repository
onto the host. A listed path this host does not have is reported as skipped rather than
failing. `--dry-run` reports what would change and
changes nothing; `--rules FILE`, `--releases FILE` and `--workspaces FILE` install a
different candidate in place of the tracked one, which is how a journey seeds a
scratch registry — a journey about run roots installs one pooling nothing.

It finishes by resolving every checkout it registered and printing the policy each
one landed on, with the source that decided its `publication` and its `approvals` — `rule
N`, `declaration` or `default` — and it **fails** naming every checkout and field that fell
to the default, and any checkout whose `onevcs.toml` cannot be read. Coverage is read off
each field's own source, never off whether a declaration exists, because a `[policy]`
left empty or holding only `[policy.checks]` is declared and still decides nothing. That
is not pedantry: the default is the reviewed path — safe, but nobody's configured
policy, and a silent pass there is how a mistyped `owner` or a forgotten declaration
goes unnoticed. Below that table it prints one line per
producer this host installs — `orchestrator/host_installs.py` is the list — naming
the `default target` and `adoption` that producer resolves, read back through
`onevcs release targets` rather than composed from the file, so what an operator
reads is what a consumer will get. A producer this registry does not hold reads
`not registered here`; one whose checkout `onevcs` cannot read a declaration out of
right now — on another manager's branch, or with no fetched base — reads
`unresolved:` with `onevcs`'s own reason, because that is the checkout's momentary
state rather than a fault in the file: `onevcs sync` puts it back.

### Register an existing repository

A host step, done directly by the manager before the brief — never a plan node or a
separate plan:

1. Clone it, and a safety clone where its lifecycle executes in one.
2. Add each checkout's path to the host's checkout list.
3. Run `just repos-apply`, and read its row: both fields should read `(declaration)`.
4. Only when the repository declares nothing, or declares a policy this host must not
   use, add a host rule (below).

### Create a repository a plan needs

`gh repo create <owner>/<name>` first, then register it as above. A new repository
declares nothing until its first change lands an `onevcs.toml`, so either commit one
before registering or give it a host rule until it does.

### Override a declaration

Add a rule to `${XDG_CONFIG_HOME:-$HOME/.config}/ai-orchestrator/onevcs.rules.yml`
naming the repository and setting only the fields to override, then re-run `just
repos-apply`; every other field stays the declaration's:

```yaml
version: 4
rules:
  - match: {host: github.com, owner: someone, name: something}
    publication: change-open
```

### A repository that declares nothing

Every private repository, and any public one with no `onevcs.toml` `[policy]`, gets its
whole policy from a host rule naming both `publication` and `approvals` (and its
`visibility`); without one `just repos-apply` fails naming it. No tracked file names a
private repository.

### Bootstrap a new host, this repository included

The host's checkout list is the host's own, in its own layout, and no host's list is
tracked: write it before the first `just repos-apply`. It names this repository's
canonical checkout and its safety clone from [step 3](#3-clone-both-checkouts-then-bootstrap)
beside every other checkout the host works in:

```text
# ${XDG_CONFIG_HOME:-$HOME/.config}/ai-orchestrator/onevcs.checkouts
~/projects/ai-orchestrator
~/projects/ai-orchestrator-isolated
```

Then copy or write the host's rules overlay for any repository that declares nothing,
run `just repos-apply`, and `just repos-bootstrap`.

### Move a host off the tracked registration

A host that registered through the old tracked `config/onevcs.checkouts` and tracked
rules moves without any repository's policy changing:

1. Record what every identity resolves now, before anything moves — for each alias
   `just repos` lists, `just repo-policy <alias> > <scratch>/before-<alias>`.
2. Sync and bootstrap this checkout (`just sync`, `just bootstrap`).
3. Make sure the host's checkout list names every checkout this host works in, at its
   own paths — the old tracked list's entries included, where this host has them.
4. Fast-forward each publication checkout with `onevcs sync` inside it, so each carries
   its repository's own `onevcs.toml`.
5. Run `just repos-apply`.
6. Compare each identity's `just repo-policy` with its recording. Its resolved
   `publication`, `approvals`, drafts (`drafts`, `green draft`, `early-lift warning`),
   `base merge` and `checks wait` must be identical before and after; restore any
   difference — a checks wait a deleted tracked rule carried, a repository whose
   declaration has not landed — with a host-overlay rule and re-run `just repos-apply`.
   The migration is done only when every identity compares identical.

### `just repos` lists; `just repo-policy` reports the routing

`just repos` prints each identity with its stored `gate` — `onevcs register`'s guess
from the build file it finds in the checkout, which nothing on the publication path
reads — and, under `--audit-gate-coverage`, each checkout's resolved `publication:`
and `approvals:` beside the verifier on its merge path. It used to print two more
stored fields, `workflow` and `repo_type`, derived from whether the origin had a host
and unsettable by any surface; onevcs 0.21.0 removed them, because two verbs *did*
read them — `integrate` and `recover` refused every hosted identity on their strength,
this repository's own `local-direct` one included — and what a change actually does
has to come from the policy resolution alone. So `just repos` answers *which repositories and
checkouts exist*, and this answers what one of them will do:

```sh
just repo-policy ai-orchestrator     # an alias, identity, origin, or path
```

```
repo: ai-orchestrator
identity: github.com/nickderobertis/ai-orchestrator
matched: no rule; the default applies
declaration: declared in ~/projects/ai-orchestrator/onevcs.toml
publication: local-direct (from the repository declaration ~/projects/ai-orchestrator/onevcs.toml)
approvals: none (from the repository declaration ~/projects/ai-orchestrator/onevcs.toml)
```

Change the routing in the repository's `onevcs.toml`, or override it with a host rule,
and re-run `just repos-apply`. Nothing
here runs a gate before the merge path does, so every check a repository requires is
one only its merge path runs and every one of them can refuse a merge: `just repos
--audit-gate-coverage` names them per identity, read off that repository's own branch
protection and rulesets by `onevcs` at the moment you ask. There is no tracked copy of
that list to keep in step — there was one, and every branch here failed a whole gate
whenever a sibling renamed a check.

### Register with the checkout path, never the alias

An alias is what a path registration **produces** — `onevcs` derives it from the
checkout's directory name — and it is not an input you can feed back in to
`register`. Passing an `owner/name` spelling is parsed as exactly that:

| Spec you pass | Identity it resolves to |
| --- | --- |
| `~/ai-orchestrator` | a checkout at that path, alias `ai-orchestrator` |
| `local/ai-orchestrator` | `https://github.com/local/ai-orchestrator.git` — a different repository entirely |

On this host the alias form fails loudly, because that GitHub repository does not
exist — registration looks for a checkout whose origin matches it, finds none, and
tries to clone:

```
git clone https://github.com/local/ai-orchestrator.git ... failed (exit 128): remote: Repository not found.
```

The dangerous case is the one where such an owner and name *do* exist: the alias
would then register a genuinely unrelated repository under the name you wanted.
Always pass the path, which is what the host's checkout list holds.

### What the migration off `repos.json` could not carry

This host ran on a pre-adoption registry at `~/.ai-orchestrator/repos.json` before
`onevcs` owned it. Three things changed shape on the way across, none of them silently:

| Was | Is | Why |
| --- | --- | --- |
| alias `local/ai-orchestrator`, `nickderobertis/crozier` | `ai-orchestrator`, `nickderobertis__crozier` | `onevcs` derives the alias from the checkout's directory name; no surface names one. |
| identity `repo_type` / `workflow` / merge strategy | a rule's `publication` + `approvals` | The registry's own copies were `register`'s derivation and unsettable, and onevcs 0.21.0 removed them; the rules file is what every verb reads. |
| a gate template with `{base}` | nothing — the rules file names no verifier | onevcs 0.11.0 removed the gate concept. What verifies a change is the repository's own merge path, which reads the comparison identity from `$ONEVCS_COMPARISON_REMOTE` / `$ONEVCS_COMPARISON_BASE`. |

### An organization's plan-store sources, declared private first

The tracked `onetaskgraph.yaml` switches the plan store's public write boundary on: every
write to a source not declared private is screened, and one naming a private repository is
refused. **A host doing an organization's work declares that organization's sources
`visibility: private` in its own plan-store user layer,
`${XDG_CONFIG_HOME:-$HOME/.config}/onetaskgraph/config.yaml`, before it adopts that
configuration** — every tracker its routes send the organization's work to, and each private
store of the host's own beside them. `config/onetaskgraph.user-layer.example.yaml` is the
shape, over synthetic names, and nothing tracked names the real ones. A tracker left
undeclared is screened like a public board and refuses every task routed to it, which is why
the declaration comes first. A host without the organization's credential needs nothing
more: it reads those sources as unavailable and every other plan-store command goes on.
`just plans sources list` reads each source's state, and `just plans config show` where each
`visibility` came from.

### A host that runs PHI work: the `phi` domain

A host that dispatches nodes sealed in the `phi` confidentiality domain needs these
steps, some of them under `sudo`:

- install `bubblewrap` and `socat`, which a sealed Claude Code worker's required sandbox
  needs before it will start;
- create `/var/lib/oneharness`;
- `oneharness domain init phi`;
- link the skills;
- store the private-terms declaration;
- install `oneanonymizer` and its plugins, which `just bootstrap` does without `sudo`
  into the canonical checkout's gitignored `.oneanonymizer-plugins`;
- put the two API keys in `.env`.

[docs/phi-domain.md](phi-domain.md) states each step. Until then, every PHI export is
held.

## 8. Verify the host

Spend real agent-harness turns end to end — one on the agent chain, and the trust probe
that holds claude-code to running an untrusted directory's `SessionStart` hook in bypass
mode:

```sh
just smoke
```

Then probe each identity individually, with the environment a launch establishes:

```sh
cd ~/projects/ai-orchestrator
bash -c '. scripts/dispatch-env.sh; export_dispatch_environment probe
  . scripts/node-scratch-dir.sh; ensure_node_scratch_dir probe
  for identity in claude-code:alternate claude-code:alternate2 claude-code:alternate3 claude-code:alternate4 \
    claude-code:primary-backup claude-code:primary codex:primary codex:alternate; do
    oneharness run --config oneharness.toml --harness "$identity" --prompt "Reply with OK"
  done'
```

The two helpers export the indirections the variants name in `env_from` — the six
Claude ones, `ORCHESTRATOR_CLAUDE_ALT_CONFIG_DIR`, `ORCHESTRATOR_CLAUDE_ALT2_CONFIG_DIR`,
`ORCHESTRATOR_CLAUDE_ALT3_CONFIG_DIR`, `ORCHESTRATOR_CLAUDE_ALT4_CONFIG_DIR`,
`ORCHESTRATOR_CLAUDE_PRIMARY_BACKUP_CONFIG_DIR` and
`ORCHESTRATOR_CLAUDE_PRIMARY_CONFIG_DIR`, `ORCHESTRATOR_CODEX_ALT_HOME`, and the
`ONEPIPELINE_NODE_SCRATCH_DIR` a turn's runtime directory is mapped from — and
oneharness refuses to start when one of them is unset in the parent.

A probe that reports

```
"fell_through": [{"harness": "codex:alternate", "reason": "auth"}]
```

is the **not-logged-in** state, not a broken config: finish that identity's login in
[step 4](#4-the-eight-harness-logins).

Finally, prove the checkout itself:

```sh
just gate
```

## Checklist

- [ ] `git`, `just`, `uv`, `gh`, `node`/`npm` on `PATH`
- [ ] `gh auth login`; global git `user.name` and `user.email`
- [ ] canonical checkout **and** isolated safety clone; `just bootstrap` in the canonical one
- [ ] all eight harness identities logged in
- [ ] `which gh` in a new shell names `~/.local/share/onevcs/shim/gh`
- [ ] allowlister installed and its codex hook wired
- [ ] Codex's `hooks` feature enabled (`codex features list`), so your Codex sessions record
      themselves
- [ ] host checkout list written, naming this repository's checkouts and every other
      checkout this host works in; host rules overlay for every repository that declares
      nothing
- [ ] registry rebuilt with `just repos-apply`, every row decided by a rule or a
      declaration; `just repos --audit-gate-coverage` reviewed
- [ ] a host moving off the tracked registration: every identity's `just repo-policy`
      compared identical before and after
- [ ] `just repos-bootstrap` reports every present sibling `ran` or `unchanged`, none
      `failed` or `refused`
- [ ] a host running PHI work: the `phi` domain initialised, its skills linked, its
      declaration stored, `oneanonymizer` and its plugins installed and both API keys in
      `.env` ([phi-domain.md](phi-domain.md))
- [ ] `just smoke`, the per-identity probes, and `just gate` all green
