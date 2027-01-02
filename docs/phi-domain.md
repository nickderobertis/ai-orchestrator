# The `phi` confidentiality domain

A node that works on protected health information runs **sealed** in the `phi` domain
that `oneharness.identities.toml` declares (`[domains.phi]`). The domain is the parent
every role file reaches, so no role has a PHI file of its own. A sealed node:

- **bills only by API key.** Each role keeps its own harnesses and models. oneharness
  swaps each subscription identity for its API-key twin on the same harness and model:
  - `claude-code:api-key` (Opus);
  - `claude-code:api-key-sonnet` (Sonnet);
  - `codex:api-key`.
- **runs with only the allowed tools.** Each twin may run only the listed commands, and
  each command is an absolute path that `scripts/phi-sealed-env.sh` resolves.
- **reads and writes only under the domain root.** That covers its transcript, config
  directory, `TMPDIR` and working tree, all kept encrypted except while a dispatch runs.
- **gets exactly three skills:** `sealed-domain`, `phi-cleaning-loop` and
  `phi-export-review`.
- **cleans its branch with `oneanonymizer`.** It writes its real-to-fake map under its
  `TMPDIR`, prints it once as a `PHI-REPLACEMENT-MAP <JSON>` line, and syncs its fakes
  into the committed `.oneanonymizer-ignore.yaml`.

Nothing a sealed node produces leaves the domain unless **both** blocking export checks
pass. This covers its branch, a question, a proposal, a reply and a follow-up. The two
checks are:

- **`deidentify`** ([`scripts/phi-export-check.sh`](../scripts/phi-export-check.sh)).
  It reads back every session the export names. It extracts the values those sessions
  touched with `config/phi/touched.yaml`, less the fakes their maps name. Then it scans
  the export with `config/phi/export.yaml`, passing as known values every real value of
  every replacement map and every touched value, which no ignore can silence. It scans
  every string of most kinds. A branch is scanned as the content its node wrote, plus
  the ignore file as it stands at the branch tip:
  - every added line of every changed file, one file at a time;
  - every field but the diff and its base;
  - its file names, against the known values and the domain's list
    (`config/phi/paths.yaml`).

  A binary file, or a rename or mode change that also edits the file, holds the export.
- **The export judge** ([`scripts/phi-export-judge.sh`](../scripts/phi-export-judge.sh)).
  This is one sealed, read-only turn on the supervisor's role file, which runs on its
  API-key twins. It is handed the export's complete content and must answer exactly
  `NO`. Any other answer fails the export, and so do an error and a timeout. A judge that
  holds an export answers `YES` or `UNSURE` with one category of value, such as
  `health-detail`. The check prints that as one `{"decision", "category"}` line of fixed
  words, never the judge's own text.

A pass is cached. It is checked again whenever anything the checks read changes: the
workflows, the scripts, the installed `oneanonymizer` and its plugins, the judge's role
file and skill, or the domain's private-terms declaration.

## Selecting a PHI node

A plan seals a node by graph. **A node that names `graphs/phi-node-scope.yaml` as its
`agent_graph`** runs `graphs/node-scope.yaml`'s one worker sealed in `phi`, with two
judges on every worker turn: the API-key reviewer and the `phi-scan` command judge
([`scripts/phi-scan.sh`](../scripts/phi-scan.sh)). Its worker's `mode` is `default`,
not node-scope's `bypass`. That keeps it on its twins' own allowlist; a sealed turn
stamped `bypass` fails before it starts.

**The bare `onepipeline.sets` entry `members.worker.domain=phi`** still seals a node on
`node-scope`, with the reviewer alone. It runs sealed and exports through the checks
above, but without the cleaning loop.

## The cleaning loop

A `phi` node's worker and its reviewer follow the
[`phi-cleaning-loop`](../skills/phi-cleaning-loop/SKILL.md) skill. It says how fixtures
are built from source records, how the replacement map is kept, and how the reviewer
compares each fixture with its record. This host adds the following around it:

- **The map stays in the domain.** The worker writes `$TMPDIR/phi-replacement-map.json`
  in its live area, never on the branch, and prints it once as its `PHI-REPLACEMENT-MAP`
  line. The reviewer and `deidentify` read it from the transcript.
- **The ignore file is synced, not kept by hand.** `oneanonymizer ignores sync` writes
  the map's fakes into the committed `.oneanonymizer-ignore.yaml`. A finding the worker
  judges harmless or synthetic gets its own entry with a reason.
- **The worker checks itself.** `$PHI_QUICK_SCAN`
  ([`scripts/phi-quick-scan.sh`](../scripts/phi-quick-scan.sh)) scans the diff against
  its comparison base with `config/phi/quick.yaml`: pattern-only Presidio, the domain's
  list, and the map's real values. It exits 0 when clean, 1 with findings and 2 when it
  cannot scan. Every API-key twin grants it as `Bash($PHI_QUICK_SCAN:*)`.
- **The judge is the gate.** After every worker turn, `phi-scan` scans the same diff with
  `config/phi/export.yaml`, the full workflow. A clean scan completes the turn, and a
  flagged one sends the findings back as the worker's next message. A scan that cannot
  run fails the turn as a judge error: no `oneanonymizer`, no domain list, or a scan
  error. No turn passes unscanned.
- **Both scans read the same inputs.** Each reads the plugin directory that
  `scripts/phi-sealed-env.sh` names, without writing there. Each takes the domain's live
  `privateterms.yaml` as `ONEANONYMIZER_PRIVATETERMS_LEVELS`, and the map as
  `--replacement-map` when it exists.
- **Every scan waits for a slow detector, and none passes without it.** Each scan, the
  export check's included, gives a detector plugin the limit
  `scripts/phi-sealed-env.sh` states as `PHI_PLUGIN_TIMEOUT_SECS`. A plugin that outlasts
  it is a scan error. The export check's own deadline covers every detector it runs in
  sequence, plus an allowance for its other steps; `oneharness.identities.toml` states the
  sum. An export that reaches the deadline is held.

The map, the ignore file and the reserved ranges only silence scan findings. The
reviewer reads all three as context it is told can be incomplete, so a real value left in
a fixture still fails the turn.

## What a sealed node shows

Outside the domain, a sealed node shows only its **activity**. The run's journal,
`just status`, `just monitor`, `just transcript` and `just agents` show:

- its domain;
- its turns, and its tool calls by kind and count;
- each judge's decision.

They never show its prose, tool arguments, tool output, or a path under the root.

Only two things leave the domain, and each only after the export checks pass:

- its branch, which publishes like any other;
- its clean question, which reaches the manager as an ordinary planner question.

**Follow-up drafts.** A sealed worker drafts with `$ORCHESTRATOR_FOLLOW_UP_DRAFT`, as any
worker does. Inside the sandbox the draft is spooled to the engine's relay. The relay runs
this host's [`scripts/follow-up-draft.sh`](../scripts/follow-up-draft.sh) outside the
sandbox, as `ONEPIPELINE_RELAY_FOLLOW_UP_DRAFT`. That run:

1. takes only the draft's own content;
2. attributes the draft to the node from the dispatch record;
3. has onefollowup screen every field through the domain's `follow-up` export, with the
   live area's history, before anything is filed.

Two readers see the node in full: the DAG view given the key, and an API-key session
reading the node's history from inside the domain, through `domain exec`. Every such read
is audited with its reader. The same read from outside the domain is refused before
anything is decrypted.

## Host setup

These are one-time steps, run from the canonical checkout's root outside the domain.
`domain init` creates the domains directory itself. The first two use
`sudo`; the oneanonymizer plugins need none:

```sh
sudo apt install bubblewrap socat                       # the sealed Claude worker's sandbox
sudo install -d -o "$USER" -m 700 /var/lib/oneharness   # domain root, key, skills link
install -d -m 700 /var/lib/oneharness/keys              # init refuses a missing key directory
oneharness domain init phi --config oneharness.identities.toml   # key file mode 600, root 700
ln -sfn "$PWD/skills" /var/lib/oneharness/skills
oneharness domain put phi privateterms.yaml --from config/phi/privateterms.template.yaml --config oneharness.identities.toml
```

**A sealed Claude Code worker refuses to start without `bubblewrap` and `socat`.** Its
sandbox is required (`sandbox.failIfUnavailable`), so a host missing either fails every
sealed Claude turn before its first model request, as `provider-failure`, and
`tests/phi_domain/test_phi_node_sealed_e2e.py` fails with it.

The paths are literal because no oneharness load may depend on an exported variable:

- the domain root is `/var/lib/oneharness/domains/phi`;
- its key is `/var/lib/oneharness/keys/phi.key`;
- the skills come from `/var/lib/oneharness/skills/<skill>`.

**Provisioning installs the anonymizer and its plugins.** `oneanonymizer` is a pinned
wheel (`oneanonymizer-cli`, at the release `config/oneanonymizer.version` names), which
`just bootstrap` syncs into the checkout's `.venv` like every other pinned tool. Its last
step, `just phi-plugins` ([`scripts/phi-plugins.sh`](../scripts/phi-plugins.sh)), runs
`oneanonymizer plugins install presidio stanford`. It installs both plugins into the one
plugin directory, which is `anonymizer-core`'s `plugins.data_dir`.
`scripts/phi-sealed-env.sh` names that directory as `ONEANONYMIZER_PLUGINS_DATA_DIR`:

- `.oneanonymizer-plugins` in the canonical checkout, on every platform: the publication
  checkout `onevcs resolve` names for the checkout's `origin`, whichever worktree, clone
  or sealed run asks;
- a value the host already exported, which wins.

Where onevcs cannot resolve the canonical checkout and nothing is exported, the helper
exits 2 naming the variable. Only `sudo` could create the directory's old home:
it moved from `/var/lib/oneanonymizer` and `/Library/Application Support/oneanonymizer`.

`phi` is optional: if the canonical directory cannot be resolved or created, or its
initial plugin installation fails, bootstrap reports the host not ready for `phi`,
naming the missing plugins and directory (or why it cannot be resolved), and continues.
An invalid explicit directory or a failed repair of an existing installation still
fails provisioning. Scans and exports continue to refuse missing prerequisites.

Provisioning creates the directory, owned by you, with no `sudo`, and installs into it
once for every worktree, clone and sealed run; a bootstrap run in a worktree installs
into the canonical checkout, never a copy of its own. A second bootstrap installs nothing
where `oneanonymizer plugins check` reports both plugins healthy. The directory is
gitignored, an input of no Nx project, and left alone by `just sweep` and onevcs's
worktree pruning. Sealed runs reach it through the `path_from =
"ONEANONYMIZER_PLUGINS_DATA_DIR"` grants in `oneharness.identities.toml`. Every scan and
export check only reads the plugins there and writes nothing there. A sealed
scan's `HOME` and XDG directories are routed into its live area, and it writes only under
that live area's `TMPDIR`. Run `oneanonymizer plugins check` to see that both plugins are
healthy.

**PHI exports and in-node scans fail closed only on a host where these are absent.**
`deidentify` holds every export, and `phi-scan` fails the worker's turn, in four cases:
`oneanonymizer` is missing, the plugin directory is missing or cannot be resolved, a
workflow step's plugin is missing, or the scan errors.
Nodes still run sealed there, but nothing they produce leaves the domain until `just
bootstrap` has installed them.

Put the API keys in the gitignored root `.env`:

```sh
ANTHROPIC_API_KEY=...   # the Claude Code twins'
OPENAI_API_KEY=...      # the Codex twin's
```

`scripts/phi-sealed-env.sh` hands them on as `ORCHESTRATOR_PHI_ANTHROPIC_API_KEY` and
`ORCHESTRATOR_PHI_OPENAI_API_KEY`, and an exported value of either name wins. Only the
API-key twins map them back to the names their harness reads. Every subscription
identity masks all of them, so an API key never bills a subscription run.

A sealed run refuses to start unless its billing check passes. For Claude Code, the key
source it reports must be `ANTHROPIC_API_KEY`. For Codex, `CODEX_HOME` must be in API-key
mode. In both cases the provider's key check must answer.

### The key is a file, not an OS keyring entry

oneharness can keep a domain's key in the OS keyring. This host uses a key **file**
instead: `/var/lib/oneharness/keys/phi.key`, mode 600, owned by the host user.

That is because a dispatch runs headless. A keyring lookup from a background process
either prompts for a password nobody can answer or fails outright. A file under a
directory only the host user can read gives the same isolation, and dispatches can open
it.

To unseal a node in the DAG view, read the key with `xxd -p -c 32
/var/lib/oneharness/keys/phi.key`. Back the file up the way you
back up any credential: losing it loses every record the domain holds.

### Setting the domain key once in the DAG view's browser

Unseal any `phi` node in the DAG view and paste the key that `xxd` printed into its
password field. The page remembers it in the browser's own password storage for as long
as `onepipeline-api serve --domain-key-ttl-days` says, which is a month by default. A
password manager can fill the field, because it is a standard password field. Every later
unseal in that browser then uses the remembered key, and the domain audits each read.

### What is refused outside `phi`, and what is not

**No hook of the domain's inspects a tool call made outside `phi`.** That covers a person's own
sessions, every dispatch and every monitor, on Claude Code and Codex alike. (The allowlister
hook [host setup](host-setup.md#6-install-allowlister-nothing-automates-this) wires for Codex is
a separate tool and knows nothing of the domain.) So oneharness does not
refuse a shell command that:

- names the domain's key or its root;
- looks a key up in the OS keyring;
- steps into the domain, with `oneharness domain exec` or by setting `ONEHARNESS_DOMAIN`.

A file write is not refused for holding any of those words either.

**What still holds outside the domain:**

- **Claude Code's file tools are refused the domain's paths.** oneharness hands each Claude
  Code run `Read` and `Edit` denies for the root, the key file and every browser profile
  `protect` in `[domains.phi]` lists. A person's own session gets the static `denied_tools`
  of `config/manager-allowlist.toml`, which `just sync-allowlist` renders: the key directory,
  the domain's encrypted stores (`history/`, `content/`, `files/`, `audit.jsonl`) and the
  protected profiles, each profile both under `~` and at its absolute path, so the rule binds
  whichever user runs Claude Code. The static rules never cover the root as a whole, because
  a sealed run works in its `live/` area. Claude Code also applies its `Read` denies to a
  shell command it recognises as reading a file, such as `cat`. Codex gets no such refusals,
  except that a run with a run-level grant, such as the dispatch judge's, may not name those
  paths first in common file commands.
- **The records stay encrypted.** `oneharness history show --domain` is refused outside the
  domain before anything is decrypted, and every read made inside it is audited.
- **Everything around a sealed session is unchanged**: API-key billing, its allowlist, its
  sandbox, and both export checks on anything that leaves. A sealed Codex turn is still held
  to its allowlist by a hook of its own.

None of this stops a determined process running as the host user, which can read the key
file itself.

**That holds for every role.** Most roles run the `oneharness` command; the change-request
drafter, the follow-up role and the review-reply role run the same library built into the
engine, and the adopted engine's hands them no hook either. Only a run still driven by an engine
from before 0.145.0 hands those three the old one, and it refuses nothing: it runs the adopted
`oneharness domain guard`, which, outside every domain, prints nothing and exits 0.

`protect` holds this host's browser profile directories as literal absolute paths. Another
host edits that list to name its own browsers. Only agents' tool calls are refused: the
browser reads its own profile directly and still fills in the key.

### The private-terms declaration

`config/phi/privateterms.template.yaml` holds no private value. Its blocking `terms` and
`patterns` are empty, and its `public_patterns` allow the reserved fake ranges:
555-0100 to 555-0199 in any area code, and the RFC 2606 e-mail domains.

The last host step stores the template from outside the domain and reads nothing back.
It never replaces a stored declaration and exits 0 with no output whether or not one
was already stored. The stored declaration exists as plaintext only at
`$ONEHARNESS_DOMAIN_FILES/privateterms.yaml` inside a live area. Every scan reads it as
`privateterms.levels`, and the export judge reads it as context.

Changing the stored declaration, such as adding a blocking term or regex, still requires
a cleared person editing inside
`oneharness domain exec phi`. Use `-- sh -c '$EDITOR "$ONEHARNESS_DOMAIN_FILES/privateterms.yaml"'`
for an interactive edit. The next export, including one the cache had passed, is checked
again against the new declaration.

## Why the judge reads every value

The ignore file, the replacement maps and the private-terms declaration are written by
the node being checked, or by people who could not foresee every value. Each one **can be
incomplete**: a map misses a value the node never noticed, and an ignore entry can cover
more than it should.

So the judge is handed them as context, never as a list of values to skip. Its prompt
holds the export's complete content: for a branch, its title, every added and removed
diff line, the ignore file and every path. The judge reads every value itself, including
values a list already names. The real values a map replaced never reach it.

## Resolving a held export

When either check fails, nothing leaves the domain:

- the export is kept encrypted in the domain store;
- the node waits, settled `export-held`;
- a human item is raised that says which node and kind were held, which check held it and
  the kinds of value it found, such as `held by: export-judge; decision: protected;
  category: health-detail`. A held reply or follow-up draft raises no item: its sender is
  told the same lines instead. A held branch's settlement carries them as `held_by`, and so
  does the run journal's `send-held` event for every other kind. None ever holds the
  content. `unreported` means the check never reached an answer.

**There is no override.** To resolve it, a person cleared for the domain:

1. **Reads what was held.** Either unseal the node in the DAG view with the domain key,
   or read the record inside the domain with `oneharness domain exec phi -- ...`. Every
   read is audited (`oneharness domain audit phi`).
2. **Fixes the cause**, whichever it is:
   - **A real value is still in the content.** Retry the node with a note naming the
     kind of value, never the value. The sealed worker cleans its branch again with
     `oneanonymizer`.
   - **The scan's finding is a harmless value.** Have the node record it in
     `.oneanonymizer-ignore.yaml` with its reason, which the judge then reads.
   - **A value should block every export.** Add it to the private-terms declaration as
     above.
   - **The host was not ready**, for example `oneanonymizer` or a plugin was missing.
     Install it.
3. **Completes or answers the item.** That re-exports the same bundle under the checks
   as they now stand, and publishes it only if both pass.
