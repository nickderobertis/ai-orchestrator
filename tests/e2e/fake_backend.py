#!/usr/bin/env python3
"""A deterministic stand-in for the paid model, at the seam a dispatch reaches it.

`ONEAGENTGRAPH_ONEHARNESS_BIN` points at this file, so every harness turn a launched
run reaches by *spawning a CLI* — the monitor that watches it, its supervisor, each
dispatched worker, and each worker's supervisor — arrives here as one `oneharness
run` invocation. Everything above it stays real: the real
`just` recipe, the real `onepipeline` driver and engine verbs, the real
`oneagentgraph` graph configs in `graphs/`, and the real onejudge conversation
those two compose.

**A single-sided `kind: oneharness` member does not reach here, and since
oneagentgraph 0.2.18 it cannot.** That member runs oneharness *in process* —
`member-started` reports `runner: library` — so no oneharness binary is spawned for
this file to be, and the variable above cannot redirect it. The members here of that
shape are `graphs/pr-author.yaml`'s change-request drafter and its siblings.
Nothing here is wrong about them; they simply never arrive, and a journey that
assumed otherwise would spend real provider quota rather than fail. The seam that
still covers those members is one layer lower, at the provider binary:
`ONEHARNESS_BIN_CODEX` pointed at `fake_codex.py`, which
`tests/e2e/launch_monitor_observer/test_orchestrate_launch_e2e.py` sets for exactly this reason. The
classification below keeps its single-sided branch because a graph run through an
*older* pinned oneagentgraph still lands one here.

It stands in for the paid model and **only** the paid model: each invocation is
delegated to the real `oneharness` CLI with `--mock-harness`, so the real
argument validation, the real fallback chain, the real history record, and the
real report all run, with a scripted answer substituted for the provider's.
`MOCK_STDOUT` is how the shipped mock responder is told what to answer.

The harness invocation is the only seam the side that does the work can be faked
at: a graph member's agent side is an oneharness config, because
`oneagentgraph`'s graph schema has no command agent, so onejudge's own
`command` provider never serves an agent turn.

Which side an invocation is depends on how `oneagentgraph` pinned it, and it is read
here by the config's NAME:

* `--config .../oneharness.judge.toml` — a two-party member's supervisor. It
  answers the two JSON shapes onejudge asks it for: the supervisor verdict, and
  the `done_when` evaluation.
* `--config .../oneharness.toml` with NO judge config beside it — a single-sided
  `kind: oneharness` member, or the monitor, whose judge side is a command rather than
  a harness config. `oneagentgraph` writes both
  configs into a two-party member's scratch and only the one into a single-sided
  member's, so the sibling is what tells those two apart.
* anything else — the agent side of a two-party member. Since onepipeline 0.3.1 that
  arrives carrying `--config .../oneharness.toml`; before it, the config was implicit
  and discovered from the member's scratch, so no `--config` appeared at all. Both
  shapes land here, which is why neither the presence of a config nor its absence is
  what this reads.

Every agent turn here reports without changing anything, and that is the whole
script. It used to be conditional: a turn whose system prompt carried the
orchestrator's drive role was answered by really running the round verbs, because a
launched plan only settled if something drove it. The engine drives its own DAG
continuously to settlement now — there is no verb that advances a run, and
`personas/orchestrator.yaml` says in as many words that nothing there starts,
advances, or ends one. So the branch that drove is gone rather than kept as a
no-op: left in place it would have gone on claiming that a launch needs a
driver, and the round verbs it called are not in the adopted CLI's surface at all —
`tests/e2e/launch_monitor_observer/test_orchestrate_launch_e2e.py` reads that surface and holds it.
"""

# llmlint: ignore-file[boundary_inputs_validated] this deterministic test backend
# consumes one command line written by oneagentgraph and validates every field it
# reads from it below; an invocation it cannot classify fails closed.

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import NamedTuple, NotRequired, TypedDict

#: The real CLI every invocation is delegated to. Named rather than discovered:
#: this file *is* `oneharness` as far as the run is concerned, so resolving the
#: name again would re-enter this script.
REAL_BINARY_ENV = "REAL_ONEHARNESS_BIN"

#: Verbs that reach no provider, so there is no model for this file to stand in for and
#: the real CLI answers them unchanged. `interrupt` is the cancel lever: the engine's
#: linked `oneagentgraph` spawns `interrupt --session … --cwd … --format json --compact
#: --input …` through the same binary variable as every turn, and refusing it here made
#: the lever read as *failed* rather than as the real control socket's own answer.
#: `session` is the read the linked `oneagentgraph` makes of a paused member's stored
#: conversation before deciding whether to compact it — `session context --session …
#: --cwd … --format json` for the monitor's `idle_compact` in graphs/dag-scope.yaml — and
#: refusing it here published every hold as an `unread` compaction rather than as the real
#: CLI's answer about the stand-in's own conversation. `config` is the read a plan-review bar
#: makes: from oneagentgraph 0.20.0 `--bar-fingerprint` asks `config --format json --config …`
#: for each harness judge's `answer_settings`, through the same binary variable, so refusing
#: it here would leave no plan review with a bar to record. `--version` is what a judge asks
#: before a turn it attaches images to, refusing a release too old to label them.
PASSED_THROUGH_VERBS = frozenset({"--version", "config", "interrupt", "session"})

#: The one identity every delegated turn is pinned to, and mocked at.
#:
#: Both flags, and neither is optional. `--mock-harness ID` replaces the provider
#: process of **that exact identity** and no other — not `ID:variant`, and not the
#: rest of a `run_mode = "fallback"` chain — so mocking one candidate of a chain
#: that names six leaves the other five free to reach a paid subscription for
#: real. `--harness` is what makes the mock total, by leaving exactly one
#: candidate.
MOCK_HARNESS = "codex"

#: The candidate `--harness` leaves wherever the turn's chain names it, rather than the
#: bare id `MOCK_HARNESS` mocks it by: a bare id carries no variant, so a variant's
#: `env_from` indirections would go unresolved here where a real turn resolves them. A
#: chain naming only the bare id keeps it, since `--harness` must name a candidate the
#: chain holds.
PINNED_IDENTITY = "codex:primary"


def _pinned_identity(real: str, argv: list[str]) -> str:
    """The codex candidate to pin this turn to: the variant, unless its chain names none.

    The chain is the one the real CLI resolves for this turn — `oneharness config` over the
    turn's own `--config` layers, or discovered from its `--cwd` when it names none — so
    its `extends` layering is the tool's own and never restated here.
    """
    layers = [value for flag, value in zip(argv, argv[1:], strict=False) if flag == CONFIG_FLAG]
    where = (
        [part for layer in layers for part in (CONFIG_FLAG, layer)]
        if layers
        else [CWD_FLAG, _flag(argv, CWD_FLAG) or os.getcwd()]
    )
    resolved = subprocess.run(
        [real, "config", *where, "--format", "json"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=True,
    )
    chain = json.loads(resolved.stdout)["harnesses"]["value"] or []
    return PINNED_IDENTITY if PINNED_IDENTITY in chain else MOCK_HARNESS


#: How the shipped mock responder is told what to answer.
MOCK_STDOUT_ENV = "MOCK_STDOUT"

#: The judge side's config file name, written by `oneagentgraph` into the
#: member's scratch. The agent side's is `oneharness.toml`, and it is not named on
#: the command line at all.
JUDGE_CONFIG_NAME = "oneharness.judge.toml"

#: A harness judge's config in a member whose judge side is a panel: `oneagentgraph` writes
#: each one to `judge-<label>.toml` in the member's scratch rather than to the name above,
#: so a panel's harness judge — `graphs/planner.yaml`'s `reviewer` — is that side too.
PANEL_JUDGE_CONFIG = re.compile(r"judge-[A-Za-z0-9_-]+\.toml")


def _judges(config: str | None) -> bool:
    """Whether a turn carrying ``config`` is a two-party member's judge side."""
    if config is None:
        return False
    name = Path(config).name
    return name == JUDGE_CONFIG_NAME or PANEL_JUDGE_CONFIG.fullmatch(name) is not None


def _judged(config: str) -> bool:
    """Whether the member ``config`` belongs to has a harness judge beside it."""
    beside = Path(config).parent
    return beside.is_dir() and any(_judges(str(path)) for path in beside.iterdir())


#: What this stand-in answers for a member with no judge config beside it — the
#: monitor, whose judge side is a command, when nothing scripts its answer. Named rather
#: than inlined because a journey relaying that answer onto the planner's queue has to
#: recognise it, and two copies of the sentence would let that assertion pass against a
#: report nothing produced.
UNJUDGED_REPORT = "the stand-in reported"

#: The task `onepipeline` composes for the dag-scope graph. Since onepipeline 0.2.0 it
#: says what the run *is* — its id and its goal — and no longer what to do with it;
#: before that it opened `Drive run <RUN> to settlement`, and every member that took a
#: task was handed that instruction whether or not driving was its job.
RUN_TASK = re.compile(r"onepipeline run `([^`]+)`")

#: Where a turn's harness config arrives, which is what says which member — and
#: which side of it — this invocation serves. Repeatable since oneharness 0.18.0, each
#: later file folding over the ones before it, and onejudge 0.16.0 puts its own
#: judge-side defaults first on every evaluator call — so the member's config is the
#: *last* one passed (see `_last_flag`).
CONFIG_FLAG = "--config"

#: Where onejudge puts the composed system prompt on the harness command line.
SYSTEM_FLAG = "--system"

#: Where the directory a turn is to be served in arrives. It is what `oneharness`
#: hands the provider as its working directory, so it — and not this process's own
#: `cwd`, which is the member's scratch — is where a dispatched agent starts.
CWD_FLAG = "--cwd"

#: The fragment onejudge's `done_when` evaluation prompt ends with. The supervisor
#: turn and the evaluation turn reach the same config, and they want different
#: JSON, so the prompt is what tells them apart.
EVALUATION_MARKER = '{"value": true or false'

#: Optional test-owned transcript sink for assertions about how a turn was pinned:
#: its config, its directory, its prompt, its composed system prompt, and whichever
#: of its environment variables the journey asked for.
PROMPT_LOG_ENV = "FAKE_BACKEND_PROMPT_LOG"

#: Which environment variables the record above carries, comma-separated.
#:
#: Opt-in and named rather than the whole environment, because the whole environment
#: is this host's — credentials, config directory indirections, the enclosing
#: dispatch's own identity — and a journey's evidence file is not the place for it.
#: What a turn was *given* is otherwise unobservable from outside: a variable reaches
#: a dispatch by inheritance through `onepipeline`, `oneagentgraph`, and `oneharness`,
#: and none of them reports what it passed on. A name that is unset is recorded absent,
#: which is the whole point: what a launch establishes is exactly what its dispatches
#: have, and measurement is the only thing that says which launch shape establishes
#: what. Both `ONEPIPELINE_RUN_ID` and `ORCHESTRATOR_ASK_MANAGER` are read this way by
#: `tests/ask_seam/launch/test_launch_ask_seam_e2e.py`, whose journeys own the current
#: answers.
ENVIRONMENT_KEYS_ENV = "FAKE_BACKEND_ENVIRONMENT_KEYS"

#: The seam a dispatched agent reaches its manager through, run by the branch below
#: exactly as `personas/planner.yaml` tells an agent to run it.
ASK_MANAGER_ENV = "ORCHESTRATOR_ASK_MANAGER"

#: The question one dispatched agent turn puts to its manager, and where what came
#: back is written. Both, or neither: an ask is a blocking round trip through the
#: run's own channel, so it happens only for a journey that is also playing the
#: manager. Asking is otherwise unobservable for the same reason the environment is —
#: a real agent runs that command inside its own turn, and nothing above the turn
#: reports that it did.
ASK_QUESTION_ENV = "FAKE_BACKEND_ASK_QUESTION"
ASK_RECORD_ENV = "FAKE_BACKEND_ASK_RECORD"
#: The reply window that ask waits, passed as the verb's own `--timeout` when a journey
#: names one; unset, the ask waits the window the run's launch record carries.
ASK_TIMEOUT_ENV = "FAKE_BACKEND_ASK_TIMEOUT"

#: The seam a dispatch declines a manager's ruling through, run by the branch below as a
#: dispatched worker, or its read-only judge granted that one command, runs it.
DECLINE_RULING_ENV = "ORCHESTRATOR_DECLINE_RULING"

#: The reason one dispatched member declines a manager's ruling with, and where what came
#: back is written. Both, or neither, as for the ask above: the decline is a command an
#: agent runs inside its own turn, so nothing above the turn reports that it ran, and the
#: record is how a journey reads that it did — and which side ran it.
DECLINE_REASON_ENV = "FAKE_BACKEND_DECLINE_REASON"
DECLINE_RECORD_ENV = "FAKE_BACKEND_DECLINE_RECORD"

#: Which side of the dispatched member declines: `worker`, the default, or `judge`.
DECLINE_SIDE_ENV = "FAKE_BACKEND_DECLINE_SIDE"
JUDGE_SIDE = "judge"

#: The attribution the engine renders beside a manager's ruling, naming the reference a
#: dispatch declines it by — `onepipeline`'s `ruling::attribution`. Read off the
#: turn's own prompt, so the reference is the one the dispatch was really handed.
MANAGER_RULING = re.compile(r"Ruling from the manager \(ruling reference `(?P<reference>[^`]+)`\)")

#: The `graphs/node-scope.yaml` member a dispatched plan node runs as, which is what
#: makes the branch below about a *dispatch*: `oneagentgraph` names every member's
#: scratch after it and pins that member's configs inside it, so the recorded
#: `--config` is what says whose turn this is. The dag-scope monitor reaches the same
#: agent branch and must never be the one that asks.
DISPATCHED_MEMBER = "worker"
MEMBER_OF_CONFIG = re.compile(r"/members/([^/]+)/")

#: Optionally answer THAT member's agent turn with this text instead of the default.
#:
#: Opt-in and unset everywhere else, so every other journey reads the same monitor turn
#: it always did. It exists for one thing a fixed answer cannot reach: the monitor's
#: reply is what its judge side is handed, and a reply carrying no finding is the turn
#: that used to KILL the member. Proving it no longer does means a real launch whose
#: monitor really takes one, and the monitor's words are the paid model's, which is the
#: one thing doubled here.
OBSERVER_ANSWER_ENV = "FAKE_BACKEND_OBSERVER_ANSWER"
OBSERVER_MEMBER_ENV = "FAKE_BACKEND_OBSERVER_MEMBER"

#: Optionally have THAT member's every agent turn LOST instead of answered.
#:
#: A lost turn is the provider failing, so what is scripted is the provider process
#: exiting non-zero under oneharness's own mock responder (`MOCK_EXIT`): the real
#: oneharness reports the candidate failed, and the real onejudge reports the turn to its
#: judge side as `turn.outcome: lost`, naming the cause and harness it read off that
#: report. Nothing here writes what a lost turn looks like.
OBSERVER_LOSES_ENV = "FAKE_BACKEND_OBSERVER_LOSES"
MOCK_EXIT_ENV = "MOCK_EXIT"

#: Optionally have THAT member answer a turn whose prompt carries this text — the
#: `progress-report` note `graphs/dag-scope.yaml` schedules, as onejudge hands it into the
#: turn — by raising the progress report the way `personas/orchestrator.yaml` tells it to:
#: one `onepipeline surface --kind check-in "$ONEPIPELINE_RUN_ID"`, its text on stdin. A
#: real model runs that heredoc inside its turn; the stand-in runs the same verb with the
#: same bytes, once per such turn, and nothing below the model is substituted.
OBSERVER_REPORTS_ON_ENV = "FAKE_BACKEND_OBSERVER_REPORTS_ON"
#: The report it raises, named so a journey can count exactly these on the run's queue.
PROGRESS_REPORT = "the stand-in monitor's progress report: the run is under way and on track"
#: The surface kind the report is raised as, the kind the manager reads a report under.
PROGRESS_REPORT_KIND = "check-in"

#: Optionally answer only THAT member's first this-many agent turns, and hold every turn
#: after them open, unanswered, until whatever is running it stops it.
#:
#: What it gives a journey is a turn still in flight when its run settles, so the run's
#: own end is what cancels it — the timing a whole real run reaches about one time in two
#: on its own. The model's answer is the one thing withheld; the cancellation, and what
#: onejudge then tells the judge side, are the real ones. A turn's number is counted in
#: `OBSERVER_TURNS_ENV`'s directory, one file per turn, because each turn is a fresh
#: process of this stand-in.
OBSERVER_HOLD_AFTER_ENV = "FAKE_BACKEND_OBSERVER_HOLD_AFTER_TURNS"
OBSERVER_TURNS_ENV = "FAKE_BACKEND_OBSERVER_TURNS_DIR"
#: How long a held turn waits before giving up, so a journey whose run never stopped its
#: observer ends instead of leaving a turn parked for ever.
OBSERVER_HOLD_CEILING_SECONDS = 600
#: How many turns on the shared app-server a lost member fails: more than any one turn
#: retries, so every one of them is lost.
LOST_TURN_ATTEMPTS = 1_000_000

#: Optionally have the dispatched agent turn WRITE the files a real one would.
#:
#: A planner's whole deliverable is a plan it authors as records in a local Markdown
#: store, which the planning run's later steps then read.
#: A stand-in that only reports leaves nothing for the closeout to find, so a journey
#: about the closeout would be measuring an empty diff. This names a JSON file mapping
#: each destination path to its content, written once, by the dispatched member alone —
#: the one action a planner takes that anything downstream of the turn can observe.
AUTHOR_PLAN_ENV = "FAKE_BACKEND_AUTHOR_PLAN"

#: Optionally have a dispatched agent turn RUN commands, chosen by a marker its own task
#: carries.
#:
#: What a dispatched agent *does* is run programs in its own working directory, so this
#: substitutes the model's decision — which commands this turn runs — and nothing below
#: it: the programs are the real ones, they run where the dispatch runs, and every record
#: they leave is theirs. That is the difference between a journey that proves a dispatch
#: produced something and one that proves this file can write a path.
#:
#: `AUTHOR_PLAN_ENV` above is the other seam and answers a different question: a planner's
#: deliverable is prose, and no program turns a model's prose into a plan. Where one
#: exists — the store's own command line, for a document — the turn runs it.
#:
#: The marker is how a run with two dispatched nodes says which of them acts: both run as
#: `worker`, so the member cannot tell them apart and the composed task is the only thing
#: that can. This names a JSON file mapping a marker to the argument vectors a turn whose
#: prompt carries that marker runs, in order.
#:
#: Unclaimed, unlike the one above: a supervisor sends a dispatch back for more, so this
#: branch is reached repeatedly. A command named here is one a real turn could repeat —
#: which is what a claim would otherwise be hiding — and what a claim would cost is a
#: second node's commands being swallowed by the first node's having consumed the file.
RUN_ON_MARKER_ENV = "FAKE_BACKEND_RUN_ON_MARKER"

#: Optionally have the dag-scope MONITOR's agent turn run the stream read its own
#: effective prompt spells, carrying the cursor from one turn to the next.
#:
#: What a monitor does on a turn is run `onepipeline monitor` from the resume line its
#: previous turn's read ended with. A real provider keeps that line in the held
#: conversation; the prompt a turn arrives with here does not carry it, because the graph
#: hands each turn only its new message and the provider session holds the rest. So this
#: names a JSONL file standing in for that conversation and for nothing else: each turn
#: appends what it said, and the next turn of the same session reads its resume line back
#: out of it. The command is the `sh` block of the member's own `--system` prompt, run
#: where the turn runs — `--cwd`, which is the launch directory — through whichever
#: `onepipeline` the member's PATH resolves. So a prompt that wrote a file, or spelled a
#: read the verb refuses, is exactly what a journey reading this sees.
MONITOR_READS_ENV = "FAKE_BACKEND_MONITOR_READS"
#: Which of those turns, counted from 1 per session and comma-separated, are handed a
#: cursor the verb refuses in place of the carried one. The model's choice of cursor is
#: the decision substituted; the refusal, and the fallback it takes, are the real ones.
MONITOR_REFUSED_TURNS_ENV = "FAKE_BACKEND_MONITOR_REFUSED_TURNS"
REFUSED_CURSOR = "1:not-the-watched-run:0"
MONITOR_MEMBER = "monitor"
#: Where a turn's conversation handle arrives, which is what says two turns are one
#: conversation.
SESSION_FLAG = "--session"
#: What asks oneharness to open the turn-control socket, addressed by that handle.
CONTROL_FLAG = "--control"
#: A fenced shell block of the composed system prompt, the one assignment in it this
#: stand-in fills in with the cursor it carries, and the resume line a read ends with.
SHELL_BLOCK = re.compile(r"^```sh\n(?P<body>.*?)^```", re.MULTILINE | re.DOTALL)
CURSOR_ASSIGNMENT = re.compile(r"^CURSOR='[^'\n]*'$", re.MULTILINE)
RESUME_LINE = re.compile(r"^-- cursor (\S+)$", re.MULTILINE)
#: What a carried cursor has to be spelled as before it is handed to the shell; anything
#: else is carried as no cursor, which the prompt's own read refuses and falls back from.
CURSOR_SPELLING = re.compile(r"1:[A-Za-z0-9_.-]+:[0-9]+")
#: What the monitor says above what its read rendered: words, so the turn is a quiet one.
MONITOR_READ_PREAMBLE = "read the detailed stream since my cursor; nothing needed raising"
#: The environment a read turn records, which is what a later turn of the same member
#: has to be given to be that member — `XDG_STATE_HOME` among it, because the member's
#: session store, and the `--control` socket in it, live under that directory.
MONITOR_ENVIRONMENT_KEYS = ("ONEPIPELINE_RUN_ID", "ONEPIPELINE_RUNS_DIR", "PATH", "XDG_STATE_HOME")


class MonitorRead(TypedDict):
    """One monitor turn's read, as `MONITOR_READS_ENV` records it."""

    session: str
    turn: int
    cursor: str
    cwd: str | None
    onepipeline: str | None
    status: int | None
    output: str
    answer: str
    argv: list[str]
    environment: dict[str, str | None]


def monitor_reads(log: Path) -> list[MonitorRead]:
    """Every read turn recorded so far, oldest first; `[]` before the first."""
    if not log.is_file():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]


def _read_the_stream(
    original: list[str], config: str | None, system: str, cwd: str | None
) -> str | None:
    """Run the monitor's own stream read for this turn and return what the turn says.

    `None` when this turn is not a monitor read turn at all, so the caller answers it the
    way it answers every other turn.
    """
    log = os.environ.get(MONITOR_READS_ENV)
    named = MEMBER_OF_CONFIG.search(config or "")
    if not log or named is None or named.group(1) != MONITOR_MEMBER:
        return None
    session = _flag(original, SESSION_FLAG) or config or ""
    earlier = [read for read in monitor_reads(Path(log)) if read["session"] == session]
    turn = len(earlier) + 1
    carried = RESUME_LINE.findall(earlier[-1]["answer"]) if earlier else []
    cursor = carried[-1] if carried and CURSOR_SPELLING.fullmatch(carried[-1]) else ""
    if str(turn) in os.environ.get(MONITOR_REFUSED_TURNS_ENV, "").split(","):
        cursor = REFUSED_CURSOR
    spelled = [
        block.group("body")
        for block in SHELL_BLOCK.finditer(system)
        if "onepipeline monitor" in block.group("body")
        and CURSOR_ASSIGNMENT.search(block.group("body"))
    ]
    status: int | None = None
    if len(spelled) != 1:
        output = (
            f"fake_backend: the monitor's system prompt spells {len(spelled)} cursor reads "
            "(a `sh` block running `onepipeline monitor` with one `CURSOR='…'` line), not one"
        )
    else:
        assigned = f"CURSOR={shlex.quote(cursor)}"
        script = CURSOR_ASSIGNMENT.sub(lambda _: assigned, spelled[0], count=1)
        # llmlint: ignore[no_injection_from_untrusted_input] Running the shell the member's
        # own system prompt spells is the model's action this stand-in substitutes for, so
        # the prompt is the program by design; the one value spliced in is shell-quoted.
        ran = subprocess.run(  # noqa: S603 - the prompt's own command, where the turn runs
            ["bash", "-c", script],
            cwd=cwd or None,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            check=False,
        )
        status, output = ran.returncode, ran.stdout
    answer = f"{MONITOR_READ_PREAMBLE}\n\n{output}"
    resolved = shutil.which("onepipeline")
    read: MonitorRead = {
        "session": session,
        "turn": turn,
        "cursor": cursor,
        "cwd": cwd,
        "onepipeline": str(Path(resolved).resolve()) if resolved else None,
        "status": status,
        "output": output,
        "answer": answer,
        "argv": original,
        "environment": {key: os.environ.get(key) for key in MONITOR_ENVIRONMENT_KEYS},
    }
    with Path(log).open("a", encoding="utf-8") as recorded:
        recorded.write(json.dumps(read) + "\n")
    return answer


#: Optionally hold every two-party AGENT turn open this many seconds before answering.
#:
#: A journey about a run that is *live* needs one, and a stand-in that answers at
#: process speed leaves no window to observe: the node is dispatched and settled
#: between two reads. This is the only way to make "while a node is running" a state
#: a test can be in rather than a race it can lose. It delays the answer and nothing
#: else — the same turn, through the same real CLI, with the same scripted reply.
#:
#: Named for the side rather than for the member, because that is what it does: a
#: dispatched worker and a dag-scope monitor reach the same branch below, so a
#: journey wanting only the worker delayed launches with no observer graph.
AGENT_DELAY_ENV = "FAKE_BACKEND_AGENT_DELAY_SECONDS"

#: Optionally hold a dispatched worker's first turn at this boundary — before the turn is
#: recorded or answered — until a journey lets it go. Names a directory: the turn writes
#: `TURN_GATE_REACHED` there and waits for `TURN_GATE_RELEASED`, so a journey can read a run's
#: state at the one moment the engine has dispatched work and no worker has taken a turn.
#:
#: A gate rather than a delay because what it replaces is a race: a delay lets a turn be
#: recorded and then waits, so a journey polling for "no turn yet" can only ever lose. The
#: judge side is never held, and once released the gate stays open for every later turn.
#: Optionally have a dispatched worker's turn work for a while before it answers, when its
#: prompt carries `AGENT_ACTIVITY_MARKER_ENV`'s text: this many tool calls, each reported
#: through the real `oneharness` as the provider's own event line,
#: `AGENT_ACTIVITY_INTERVAL_ENV` milliseconds apart. What it gives a journey is a turn that
#: is visibly busy — its tool calls reaching the run as they happen — and not finished,
#: which is the window a note sent `deliver: "turn-end"` waits in. On the shared Codex
#: app-server the pinned oneharness can interrupt that turn, so a `live` note ends it
#: instead. The pacing is the shipped mock
#: provider's own: `MOCK_STREAM_DELAY_MS` for a turn run as `codex exec`, whose lines cross
#: the real oneharness stream one at a time, and for a controlled turn on the shared Codex
#: app-server — the default road — `MOCK_CODEX_HOLD_UNTIL` and `MOCK_CODEX_TICK_MS`, which
#: hold the turn open with an agent message every interval until the hold file exists,
#: which this process creates once the turn's calls are spent. Keyed on a marker rather than on
#: the turn's number because a later turn of the same conversation opens on its new
#: message alone — a delivered note, say — so a task's marker is on its first turn only.
AGENT_ACTIVITY_ENV = "FAKE_BACKEND_AGENT_ACTIVITY_CALLS"
AGENT_ACTIVITY_INTERVAL_ENV = "FAKE_BACKEND_AGENT_ACTIVITY_INTERVAL_MS"
AGENT_ACTIVITY_MARKER_ENV = "FAKE_BACKEND_AGENT_ACTIVITY_MARKER"
AGENT_ACTIVITY_COMMAND = "the stand-in worker is still working"

#: Optionally make that marked worker turn one **that can be interrupted**, by naming the
#: file the shipped mock provider writes its controlled-turn log to. The turn is then
#: delegated as claude-code's mocked provider in its `--input-format stream-json` control
#: shape (`MOCK_TURN_LOG`), which the real oneharness drives over the child's stdin: the
#: interrupt it serves for a `--control` socket is a `control_request` frame there, and the
#: redirection it commits opens the replacement turn as the next `user` frame. The log is
#: the double's own record — each frame it received, `INTERRUPTED` when a control frame
#: ended a turn, and `TURN_ENDED` after each turn's result — so a journey reads off it that
#: the held turn was aborted and what the replacement turn was handed.
#:
#: `AGENT_CONTROLLED_HOLD_ENV` set holds the turn until an interrupt ends it, so it never
#: completes on its own; unset, the turn ends by itself `AGENT_CONTROLLED_DELAY_ENV`
#: milliseconds after its prompt arrives, which is the window a note that does not
#: interrupt waits in.
AGENT_CONTROLLED_TURN_LOG_ENV = "FAKE_BACKEND_AGENT_CONTROLLED_TURN_LOG"
AGENT_CONTROLLED_HOLD_ENV = "FAKE_BACKEND_AGENT_CONTROLLED_TURN_HOLD"
AGENT_CONTROLLED_DELAY_ENV = "FAKE_BACKEND_AGENT_CONTROLLED_TURN_DELAY_MS"
#: The identity that controlled turn is pinned to and mocked at, for `MOCK_HARNESS`'s
#: reason: its control mechanism, `claude-control-request`, is the one the shipped mock
#: serves a held, interruptible turn for.
CONTROLLED_MOCK_HARNESS = "claude-code"
#: The line the mock provider's controlled-turn log records an interrupted turn with.
CONTROLLED_TURN_INTERRUPTED = "INTERRUPTED"
#: The line it records after every turn's result document, aborted or not.
CONTROLLED_TURN_ENDED = "TURN_ENDED"


class BusyTurn(NamedTuple):
    """How much work a busy worker turn reports before it answers, and how slowly."""

    #: How many tool calls the turn reports.
    calls: int
    #: The milliseconds between one reported line and the next.
    interval_ms: int


class ControlledTurn(NamedTuple):
    """A worker turn the real oneharness can interrupt, and how it ends if nothing does."""

    #: The mock provider's controlled-turn log.
    log: str
    #: Whether the turn waits for an interrupt rather than ending on its own.
    hold: bool
    #: When it does end on its own, the milliseconds after its prompt that it does.
    delay_ms: int


TURN_GATE_ENV = "FAKE_BACKEND_TURN_GATE"
TURN_GATE_REACHED = "reached"
TURN_GATE_RELEASED = "released"
#: How long a held turn waits before giving up, so a journey that failed before releasing
#: the gate ends its run instead of leaving a dispatch parked for ever.
TURN_GATE_CEILING_SECONDS = 600

#: Set to anything non-empty, the stand-in's supervisor sends the worker back **once**
#: before it accepts. It is what gives a journey a conversation of more than one worker
#: turn: the second turn opens on the supervisor's own words, which is the turn
#: `oneagentgraph` stamps `origin: supervisor`, and a supervisor that accepts on the
#: first never produces one. The decision is read off the prompt — how many worker
#: replies the transcript it carries holds — rather than remembered in a file, because
#: one supervisor decision can invoke this process more than once: a judge turn asked
#: under `--control` whose socket address the harness refuses is asked again without
#: it, and a marker written by the refused invocation would make the retry accept.
JUDGE_SEND_BACK_ENV = "FAKE_BACKEND_JUDGE_SENDS_BACK_ONCE"

#: A JSON list of texts: the stand-in's judge side refuses a turn whose prompt and composed
#: system prompt carry **every** one, and accepts every other turn. A reviewer double that
#: refuses by what it read rather than by turn order: a journey names an authored defect
#: together with the bar and framing it must arrive under, so a refusal shows all of them
#: reached the judge in one turn.
JUDGE_REFUSES_ENV = "FAKE_BACKEND_JUDGE_REFUSES"
#: What the refusing judge says, so a journey can tell its refusal from any other.
JUDGE_REFUSAL = "the stand-in reviewer read the authored defect under the plan-review bar"
#: A JSON list of `RefusalCondition`s: the stand-in's judge side also refuses a turn whose
#: prompt and composed system prompt carry every `when` text but not every `unless` text. A
#: reviewer double that refuses material reaching it without the words it must arrive under —
#: an amendment presented as anything but the run's applied record.
JUDGE_REFUSES_UNLESS_ENV = "FAKE_BACKEND_JUDGE_REFUSES_UNLESS"
#: What that judge says, so a journey can tell its refusal from any other.
JUDGE_UNLESS_REFUSAL = "the stand-in reviewer read the material without the words it arrives under"


class RefusalCondition(TypedDict):
    """One entry of `JUDGE_REFUSES_UNLESS_ENV`: the texts that make a turn refusable, and the
    texts whose all being present spares it."""

    when: list[str]
    unless: list[str]


def _refusal_conditions() -> list[RefusalCondition]:
    """`JUDGE_REFUSES_UNLESS_ENV` decoded, each entry held to `RefusalCondition`'s shape."""
    decoded = json.loads(os.environ.get(JUDGE_REFUSES_UNLESS_ENV) or "[]")
    conditions: list[RefusalCondition] = []
    for entry in decoded:
        texts = {key: entry.get(key) for key in ("when", "unless")}
        if not all(
            isinstance(value, list) and all(isinstance(one, str) for one in value)
            for value in texts.values()
        ):
            raise SystemExit(f"{JUDGE_REFUSES_UNLESS_ENV} holds an entry not of when/unless texts")
        conditions.append(RefusalCondition(when=texts["when"], unless=texts["unless"]))
    return conditions


#: Set to anything non-empty, a dispatch supervisor's turn — a member's `oneharness.judge.toml`
#: side — is answered one layer lower: by the real CLI over that config with its Codex identity
#: pinned and no harness mocked, so oneharness spawns the Codex binary `ONEHARNESS_BIN_CODEX`
#: names with the argv the shipped config builds, and that binary gives this file's answer
#: (`FAKE_CODEX_ANSWERS`) over `codex app-server`, which `FAKE_CODEX_SERVES_APP_SERVER` asks it
#: to serve. It exists because `--mock-harness` never checks argv, so a flag the real
#: `codex app-server` rejects passed here while it killed every supervisor turn on the host.
#: A turn here with no `ONEHARNESS_BIN_CODEX` fails rather than reaching a real provider.
SUPERVISOR_AT_PROVIDER_ENV = "FAKE_BACKEND_SUPERVISOR_AT_PROVIDER"
#: The variable naming the Codex provider binary that supervisor's turn is answered by.
CODEX_BINARY_ENV = "ONEHARNESS_BIN_CODEX"
#: What has that binary serve `codex app-server` rather than answer it as an `exec` turn.
CODEX_SERVES_APP_SERVER_ENV = "FAKE_CODEX_SERVES_APP_SERVER"
#: What a turn answered by that binary answers, one entry per launch, the last repeating.
CODEX_ANSWERS_ENV = "FAKE_CODEX_ANSWERS"
#: Set, a panel harness judge's turn — `graphs/planner.yaml`'s `reviewer` — is answered one
#: layer lower: by the real CLI over its own config, its chain unpinned and no harness mocked,
#: so the Codex provider binary `ONEHARNESS_BIN_CODEX` names is what oneharness spawns, in the
#: directory the turn names, and that binary gives this file's answer (`FAKE_CODEX_ANSWERS`).
#: It exists because a mocked harness never starts a provider, so a directory the provider
#: refuses would pass here while the real chain fell through to Claude on every review. A
#: turn here with no `ONEHARNESS_BIN_CODEX` fails rather than reaching a real provider. Unlike
#: a supervisor's turn it is an `exec` turn, so `FAKE_CODEX_SERVES_APP_SERVER` is not set.
PANEL_JUDGE_AT_PROVIDER_ENV = "FAKE_BACKEND_PANEL_JUDGE_AT_PROVIDER"
#: What the stand-in worker says on every turn, and what the supervisor counts.
WORKER_REPLY = "the stand-in worker reported without changing anything"


class RecordedTurn(TypedDict):
    """One turn this backend records when `PROMPT_LOG_ENV` names a sink.

    Declared here, beside the only thing that writes it, so a reader imports this rather
    than restating it: the fields below and the `json.dumps` that persists them are one
    declaration, and adding a field cannot leave a reader describing the old shape.
    """

    config: str | None
    cwd: str | None
    prompt: str
    system: str | None
    environment: dict[str, str | None]
    scripted_answer: str | None
    #: The session name this invocation was asked to open a turn-control socket for, or
    #: `None` when it was asked for no socket at all. It is what tells a controlled turn
    #: from the *same* turn re-taken after oneharness refused the socket's address: the
    #: caller asks again with everything the same but this, so one turn recorded both ways
    #: is a refusal, and a turn only ever recorded with a name is one whose socket opened.
    control: str | None


def _flag(argv: list[str], name: str) -> str | None:
    """The value this invocation passed for `name`, if it passed one at all."""
    for index, argument in enumerate(argv):
        if argument == name and index + 1 < len(argv):
            return argv[index + 1]
    return None


def _last_flag(argv: list[str], name: str) -> str | None:
    """The last value this invocation passed for a repeatable `name`, if any.

    For `--config` that is the most specific layer: onejudge layers its judge-side
    defaults (`judge-defaults-v1.toml`) under the member's own config, and the member's
    config is what says which member and side this turn is.
    """
    values = [argv[index + 1] for index, argument in enumerate(argv[:-1]) if argument == name]
    return values[-1] if values else None


class Prompt(NamedTuple):
    """One invocation's prompt, as the delegated run is to be handed it."""

    #: An argv the real CLI can still be given.
    argv: list[str]
    #: The prompt's text.
    text: str
    #: The file the prompt was spilled to, if it was.
    spilled: Path | None


def _prompt(argv: list[str]) -> Prompt:
    """This invocation's prompt, an argv the real CLI can still be given, and the file
    the prompt was spilled to, if it was.

    onejudge writes the prompt to `--prompt-file -`, this process's standard
    input, which can only be read once. So a piped prompt is read here and spilled
    to a file the delegated run is pointed at instead; anything else is left
    exactly as it arrived.
    """
    for index, argument in enumerate(argv):
        if argument == "--prompt" and index + 1 < len(argv):
            return Prompt(argv, argv[index + 1], None)
        if argument == "--prompt-file" and index + 1 < len(argv):
            named = argv[index + 1]
            if named != "-":
                return Prompt(argv, Path(named).read_text(encoding="utf-8"), None)
            text = sys.stdin.read()
            # `delete=False`: the delegated `oneharness` is a child process that
            # opens this path after the block closes it, so the file has to outlive
            # the handle. `main` removes it once that run has returned. Spilled into the
            # dispatch's own scratch where the engine gave this turn one, which goes with
            # its run, so a turn killed outright by a stop leaves nothing in the
            # temporary directory either.
            scratch = os.environ.get("ONEPIPELINE_NODE_SCRATCH_DIR", "")
            with tempfile.NamedTemporaryFile(
                "w",
                suffix=".prompt",
                delete=False,
                encoding="utf-8",
                dir=scratch if os.path.isdir(scratch) else None,
            ) as spilled:
                spilled.write(text)
            replaced = list(argv)
            replaced[index + 1] = spilled.name
            return Prompt(replaced, text, Path(spilled.name))
    return Prompt(argv, "", None)


def _ask_manager(config: str | None) -> None:
    """Put one blocking question to the manager, from a dispatched agent's own turn.

    This is where a stand-in has to *act* rather than record: the seam is a command an
    agent runs, so the only way to prove a dispatch can use it is for the process
    serving that dispatch to run it and report what came back. Everything it needs —
    the wrapper's path, the run to ask on, the reply window — comes from this turn's
    own inherited environment, so a launch that established one of them badly fails
    here exactly as it would for a real agent.

    Exactly one turn asks, claimed by creating the record exclusively: a dispatch
    reaches this repeatedly (the supervisor sends it back for more), and a manager
    playing one answer would leave every later ask waiting on a reply nobody sends.

    A wrapper that is not in the environment is recorded as absent rather than skipped,
    because that absence IS the finding a journey is here to read.
    """
    question = os.environ.get(ASK_QUESTION_ENV)
    record = os.environ.get(ASK_RECORD_ENV)
    if not question or not record:
        return
    named = MEMBER_OF_CONFIG.search(config or "")
    if named is None or named.group(1) != DISPATCHED_MEMBER:
        return
    claimed = Path(record)
    try:
        # The claim is the file's creation and the answer is its content, so a reader
        # waits for the record to be non-empty rather than to exist: between the two is
        # the whole round trip this is here to make.
        claimed.touch(exist_ok=False)
    except FileExistsError:
        return
    wrapper = os.environ.get(ASK_MANAGER_ENV)
    if not wrapper:
        claimed.write_text(
            json.dumps({"wrapper": None, "status": None, "out": "", "err": ""}), encoding="utf-8"
        )
        return
    window = os.environ.get(ASK_TIMEOUT_ENV)
    asked = subprocess.run(  # noqa: S603 - the real wrapper, as a dispatched agent runs it
        [wrapper, *(["--timeout", window] if window else []), question],
        text=True,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    claimed.write_text(
        json.dumps(
            {
                "wrapper": wrapper,
                "status": asked.returncode,
                "out": asked.stdout,
                "err": asked.stderr,
            }
        ),
        encoding="utf-8",
    )


class DeclineRecord(TypedDict):
    """What the branch below writes, declared beside it so its reader imports it.

    `wrapper` is `None` when the turn's environment named no wrapper, and then the last
    four are absent: nothing was run, which is the finding a journey reads. `argv` is what
    was run; `resolved` is the real `oneharness config` over the turn's own `--config`
    layers, which is what the turn's provider invocation runs under.
    """

    wrapper: str | None
    ruling: str
    config: str | None
    argv: NotRequired[list[str]]
    resolved: NotRequired[dict[str, object]]
    status: NotRequired[int]
    out: NotRequired[str]
    err: NotRequired[str]


def _resolved(argv: list[str]) -> dict[str, object]:
    """What the real CLI resolves this turn's own `--config` layers to."""
    layers = [value for flag, value in zip(argv, argv[1:], strict=False) if flag == CONFIG_FLAG]
    shown = subprocess.run(  # noqa: S603 - the real CLI this file delegates every turn to
        [
            os.environ[REAL_BINARY_ENV],
            "config",
            *[part for layer in layers for part in (CONFIG_FLAG, layer)],
            "--format",
            "json",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=True,
    )
    resolved: dict[str, object] = json.loads(shown.stdout)
    return resolved


def _decline_ruling(config: str | None, prompt: str, argv: list[str]) -> None:
    """Decline the manager's ruling a dispatched member reads, from one side's own turn.

    The side `DECLINE_SIDE_ENV` names runs the wrapper itself with `--ruling <ref> --reason
    <reason>`, as `config/onejudge.base.yaml` tells a worker and `templates/dispatch-appendix.md`
    tells a judge: the wrapper, the run and the reference all come from this turn's own
    inherited environment and prompt, so a launch that withheld any of them fails here
    exactly as it would for a real agent. The other side never reaches this.

    Exactly one turn declines, claimed by creating the record exclusively, as the ask is;
    a turn whose prompt names no manager ruling claims nothing, so the decline waits for
    the turn that is handed one. A wrapper missing from the environment is recorded absent.
    """
    reason = os.environ.get(DECLINE_REASON_ENV)
    record = os.environ.get(DECLINE_RECORD_ENV)
    judge_declines = os.environ.get(DECLINE_SIDE_ENV) == JUDGE_SIDE
    if not reason or not record or _judges(config) != judge_declines:
        return
    named = MEMBER_OF_CONFIG.search(config or "")
    if named is None or named.group(1) != DISPATCHED_MEMBER:
        return
    found = MANAGER_RULING.search(prompt)
    if found is None:
        return
    claimed = Path(record)
    try:
        claimed.touch(exist_ok=False)
    except FileExistsError:
        return
    wrapper = os.environ.get(DECLINE_RULING_ENV)
    reference = found.group("reference")
    if not wrapper:
        absent: DeclineRecord = {"wrapper": None, "ruling": reference, "config": config}
        claimed.write_text(json.dumps(absent), encoding="utf-8")
        return
    command = [wrapper, "--ruling", reference, "--reason", reason]
    declined = subprocess.run(  # noqa: S603 - the real wrapper, as a dispatched agent runs it
        command,
        stdin=subprocess.DEVNULL,
        text=True,
        capture_output=True,
        check=False,
    )
    ran: DeclineRecord = {
        "wrapper": wrapper,
        "ruling": reference,
        "config": config,
        "argv": command,
        "resolved": _resolved(argv),
        "status": declined.returncode,
        "out": declined.stdout,
        "err": declined.stderr,
    }
    claimed.write_text(json.dumps(ran), encoding="utf-8")


def _author_plan(config: str | None) -> None:
    """Write the records a dispatched planner would have authored, once.

    Claimed by removing the instruction file, so a dispatch that reaches this branch
    repeatedly — the supervisor sends it back for more — authors the plan exactly once
    rather than rewriting it per turn.
    """
    instruction = os.environ.get(AUTHOR_PLAN_ENV)
    if not instruction:
        return
    named = MEMBER_OF_CONFIG.search(config or "")
    if named is None or named.group(1) != DISPATCHED_MEMBER:
        return
    claimed = Path(instruction)
    try:
        written = json.loads(claimed.read_text(encoding="utf-8"))
        claimed.unlink()
    except (OSError, json.JSONDecodeError):
        return
    for destination, content in written.items():
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def _run_on_marker(config: str | None, prompt: str, cwd: str | None) -> None:
    """Run the commands a dispatched agent whose task carries a marker would have run.

    In the dispatch's own working directory — `--cwd` is what `oneharness` hands the
    provider, and this process's own is the member's scratch — so what a command reads
    there is what a real dispatch would have read: the repository it was given, and the
    configuration that repository tracks.

    A command that fails is reported on stderr and the turn still answers. The turn is
    not what a journey about this reads: what the commands did is, and a store that never
    received the write fails the read that was the point of the journey, naming what is
    missing rather than a harness turn's exit status.
    """
    instruction = os.environ.get(RUN_ON_MARKER_ENV)
    if not instruction:
        return
    named = MEMBER_OF_CONFIG.search(config or "")
    if named is None or named.group(1) != DISPATCHED_MEMBER:
        return
    try:
        keyed = json.loads(Path(instruction).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    for marker, commands in keyed.items():
        if marker not in prompt:
            continue
        for argv in commands:
            ran = subprocess.run(  # noqa: S603 - a real program, where the dispatch runs it
                argv,
                cwd=cwd or None,
                text=True,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                check=False,
            )
            if ran.returncode != 0:
                print(
                    f"fake_backend: {argv} exited {ran.returncode} in {cwd}\n"
                    f"{ran.stdout}{ran.stderr}",
                    file=sys.stderr,
                )


def _answered_at_provider(argv: list[str]) -> bool:
    """Whether this is a dispatch supervisor's turn `SUPERVISOR_AT_PROVIDER_ENV` sends lower."""
    config = _last_flag(argv, CONFIG_FLAG)
    return (
        bool(os.environ.get(SUPERVISOR_AT_PROVIDER_ENV))
        and config is not None
        and Path(config).name == JUDGE_CONFIG_NAME
    )


def _panel_judge_at_provider(argv: list[str]) -> bool:
    """Whether this turn is a panel judge's that `PANEL_JUDGE_AT_PROVIDER_ENV` sends lower."""
    config = _last_flag(argv, CONFIG_FLAG)
    return (
        bool(os.environ.get(PANEL_JUDGE_AT_PROVIDER_ENV))
        and config is not None
        and PANEL_JUDGE_CONFIG.fullmatch(Path(config).name) is not None
    )


#: The variable naming the home Codex keeps its sessions and their index in.
CODEX_HOME_ENV = "CODEX_HOME"


def _codex_home(environment: dict[str, str]) -> Path:
    """The Codex home every delegated turn runs over: the journey's own, never this host's.

    A judge's run-level grant has the real CLI seed its overlay from the home's thread index
    when it holds one. This host's does, and the mock cannot build the seed, so the turn
    would open with the `codex-reindex` line the adopted onejudge refuses.
    """
    home = Path(environment["XDG_STATE_HOME"]) / "stand-in-codex-home"
    home.mkdir(parents=True, exist_ok=True)
    return home


def _answer(
    argv: list[str],
    text: str,
    *,
    lost: bool = False,
    activity: BusyTurn | None = None,
    controlled: ControlledTurn | None = None,
) -> int:
    """Run the real CLI for this turn, with `text` as the provider's answer.

    `lost` has the provider process fail instead, which is how a turn is lost. `activity`
    has the provider report that
    many tool calls before its answer, in codex's own event lines, streamed one at a time,
    or — on the shared app-server — hold the turn open as long, an agent message each
    interval. `controlled` has the provider serve the turn in claude-code's control shape
    instead; the mock answers each of its turns itself.
    """
    real = os.environ.get(REAL_BINARY_ENV)
    if not real:
        print(f"fake_backend: {REAL_BINARY_ENV} is not set", file=sys.stderr)
        return 2
    environment = dict(os.environ)
    environment[CODEX_HOME_ENV] = str(_codex_home(environment))
    if _panel_judge_at_provider(argv) and not (lost or activity or controlled):
        if not environment.get(CODEX_BINARY_ENV):
            print(f"fake_backend: {CODEX_BINARY_ENV} is not set", file=sys.stderr)
            return 2
        environment[CODEX_ANSWERS_ENV] = json.dumps([text])
        # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
        at_provider = subprocess.run(
            [real, *argv], env=environment, stdin=subprocess.DEVNULL, check=False
        )
        return at_provider.returncode
    environment[MOCK_STDOUT_ENV] = json.dumps({"result": text})
    harness = _pinned_identity(real, argv)
    mocked = MOCK_HARNESS
    at_provider = _answered_at_provider(argv) and not (lost or activity or controlled)
    if at_provider:
        if not environment.get(CODEX_BINARY_ENV):
            print(f"fake_backend: {CODEX_BINARY_ENV} is not set", file=sys.stderr)
            return 2
        environment[CODEX_ANSWERS_ENV] = json.dumps([text])
        environment[CODEX_SERVES_APP_SERVER_ENV] = "1"
    if controlled is not None:
        harness = mocked = CONTROLLED_MOCK_HARNESS
        # Nothing ahead of the turn's own frames: the mock writes this before the turn,
        # and the result documents it ends each turn with are its own.
        environment[MOCK_STDOUT_ENV] = ""
        environment["MOCK_TURN_LOG"] = controlled.log
        if controlled.hold:
            environment["MOCK_TURN_HOLD"] = "1"
        else:
            environment["MOCK_TURN_RESULT_DELAY_MS"] = str(controlled.delay_ms)
    if activity is not None:
        lines: list[dict[str, object]] = [
            {"type": "thread.started", "thread_id": "stand-in-thread"}
        ]
        lines += [
            {
                "type": "item.completed",
                "item": {
                    "id": f"call-{call}",
                    "type": "command_execution",
                    "command": AGENT_ACTIVITY_COMMAND,
                    "aggregated_output": f"call {call}",
                },
            }
            for call in range(1, activity.calls + 1)
        ]
        lines += [
            {
                "type": "item.completed",
                "item": {"id": "reply", "type": "agent_message", "text": text},
            },
            {"type": "turn.completed", "usage": {}},
        ]
        environment[MOCK_STDOUT_ENV] = "".join(json.dumps(line) + "\n" for line in lines)
        environment["MOCK_STREAM_DELAY_MS"] = str(activity.interval_ms)
        held = Path(tempfile.mkdtemp(prefix="fake-backend-busy-"))
        _HELD.append(held)
        release = held / "released"
        environment["MOCK_CODEX_HOLD_UNTIL"] = str(release)
        environment["MOCK_CODEX_TICK_MS"] = str(activity.interval_ms)
        released = threading.Timer(activity.calls * activity.interval_ms / 1000, release.touch)
        released.daemon = True
        released.start()
    if lost:
        environment[MOCK_EXIT_ENV] = "1"
        # A controlled turn on the shared app-server never sees a provider exit, so there
        # the turn fails as the server answering it reports a failed one.
        counted = Path(tempfile.mkdtemp(prefix="fake-backend-lost-"))
        _HELD.append(counted)
        environment["MOCK_CODEX_OVERLOAD_ATTEMPTS"] = str(LOST_TURN_ATTEMPTS)
        environment["MOCK_ATTEMPT_FILE"] = str(counted / "attempts")
    # `--mock-harness ID` replaces the selected harness's *provider process* and
    # nothing above it — this repository's one sanctioned fake, under a different
    # name. Proof: under `--mock-harness codex`
    # the run record still reports `harness_id: codex`, `available: true`, and the
    # real codex argv (`exec --dangerously-bypass-approvals-and-sandbox --json
    # <prompt>`) with only the executable substituted, so config resolution,
    # identity selection, the fallback chain, the history record and the report are
    # the real ones. It is the seam `tests/e2e/mock_oneharness.py` and
    # `tests/e2e/launch_monitor_observer/test_quota_fallthrough_e2e.py` already fake at.
    try:
        # Pinned to the one identity either way, so a refused turn ends the turn rather than
        # moving the chain on to an identity this file does not stand in for.
        mocking = [] if at_provider else ["--mock-harness", mocked]
        # llmlint: ignore[e2e_not_mocked] Only the paid provider process is substituted.
        completed = subprocess.run(
            [real, argv[0], "--harness", harness, *mocking, *argv[1:]],
            env=environment,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    finally:
        # The turn has ended, so nothing reads its hold files again.
        for held in _HELD:
            shutil.rmtree(held, ignore_errors=True)
    return completed.returncode


def _await_turn_gate(config: str | None) -> None:
    """Hold a dispatched worker's turn at `TURN_GATE_ENV`'s gate until it is released."""
    gate = os.environ.get(TURN_GATE_ENV)
    member = MEMBER_OF_CONFIG.search(config or "")
    if (
        not gate
        or config is None
        or member is None
        or member.group(1) != DISPATCHED_MEMBER
        or _judges(config)
    ):
        return
    released = Path(gate) / TURN_GATE_RELEASED
    if released.exists():
        return
    (Path(gate) / TURN_GATE_REACHED).touch()
    deadline = time.monotonic() + TURN_GATE_CEILING_SECONDS
    while not released.exists():
        if time.monotonic() > deadline:
            raise SystemExit("fake_backend: the turn gate was never released")
        time.sleep(0.05)


def _hold_past_the_answered_turns() -> None:
    """Hold an observed member's turn past `OBSERVER_HOLD_AFTER_ENV`'s count until stopped."""
    answered = os.environ.get(OBSERVER_HOLD_AFTER_ENV)
    turns = os.environ.get(OBSERVER_TURNS_ENV)
    if not answered or not turns:
        return
    directory = Path(turns)
    directory.mkdir(parents=True, exist_ok=True)
    taken = 1
    while True:
        try:
            (directory / str(taken)).open("x").close()
            break
        except FileExistsError:
            taken += 1
    if taken <= int(answered):
        return
    deadline = time.monotonic() + OBSERVER_HOLD_CEILING_SECONDS
    while time.monotonic() < deadline:
        time.sleep(0.05)
    raise SystemExit("fake_backend: the held observer turn was never stopped")


def _marked_worker_turn(config: str | None, prompt: str) -> bool:
    """Whether this is a dispatched worker turn carrying `AGENT_ACTIVITY_MARKER_ENV`'s text."""
    marker = os.environ.get(AGENT_ACTIVITY_MARKER_ENV)
    member = MEMBER_OF_CONFIG.search(config or "")
    if not marker or member is None or member.group(1) != DISPATCHED_MEMBER:
        return False
    return marker in prompt


def _busy_turn(config: str | None, prompt: str) -> BusyTurn | None:
    """The tool calls `AGENT_ACTIVITY_ENV` asks this dispatched worker turn to report."""
    calls = os.environ.get(AGENT_ACTIVITY_ENV)
    if not calls or not _marked_worker_turn(config, prompt):
        return None
    return BusyTurn(int(calls), int(os.environ.get(AGENT_ACTIVITY_INTERVAL_ENV, "1000")))


def _controlled_turn(config: str | None, prompt: str) -> ControlledTurn | None:
    """The interruptible turn `AGENT_CONTROLLED_TURN_LOG_ENV` asks this worker turn to be."""
    log = os.environ.get(AGENT_CONTROLLED_TURN_LOG_ENV)
    if not log or not _marked_worker_turn(config, prompt):
        return None
    return ControlledTurn(
        log=log,
        hold=bool(os.environ.get(AGENT_CONTROLLED_HOLD_ENV)),
        delay_ms=int(os.environ.get(AGENT_CONTROLLED_DELAY_ENV, "0")),
    )


def _raise_the_progress_report(cwd: str | None) -> None:
    """Raise one progress report on the observed run, as the monitor's persona spells it.

    The run comes from `ONEPIPELINE_RUN_ID`, which the engine exports to an observer
    member, and the verb is the `onepipeline` the member's own `PATH` resolves.
    """
    raised = subprocess.run(  # noqa: S603 - the persona's own verb, where the turn runs
        [
            "onepipeline",
            "surface",
            "--kind",
            PROGRESS_REPORT_KIND,
            os.environ["ONEPIPELINE_RUN_ID"],
        ],  # noqa: S607
        cwd=cwd or None,
        input=PROGRESS_REPORT,
        text=True,
        capture_output=True,
        check=False,
    )
    if raised.returncode != 0:
        print(
            f"fake_backend: raising the progress report exited {raised.returncode}:\n"
            f"{raised.stdout}{raised.stderr}",
            file=sys.stderr,
        )


def _passed_through(argv: list[str]) -> int:
    """Hand a verb that reaches no provider to the real CLI exactly as it arrived."""
    real = os.environ.get(REAL_BINARY_ENV)
    if not real:
        print(f"fake_backend: {REAL_BINARY_ENV} is not set", file=sys.stderr)
        return 2
    passed = subprocess.run([real, *argv], check=False)  # noqa: S603 - the real CLI, unchanged
    return passed.returncode


#: The prompt this turn spilled, for `_stopped` to remove.
_SPILLED: list[Path] = []
#: The directory a busy turn's hold file is made in, for `_stopped` to remove.
_HELD: list[Path] = []


def _stopped(number: int, _frame: object) -> None:
    """Remove the spilled prompt, then end exactly as the signal would have."""
    for spilled in _SPILLED:
        spilled.unlink(missing_ok=True)
    for held in _HELD:
        shutil.rmtree(held, ignore_errors=True)
    signal.signal(number, signal.SIG_DFL)
    os.kill(os.getpid(), number)


def main(argv: list[str]) -> int:
    """Answer one harness turn."""
    if argv and argv[0] in PASSED_THROUGH_VERBS:
        return _passed_through(argv)
    if not argv or argv[0] != "run":
        print(f"fake_backend: unsupported invocation {argv}", file=sys.stderr)
        return 2
    original = list(argv)
    # A turn stopped by its caller — a cancel, a stop, a driver going down — removes the
    # prompt it spilled too, rather than dying with it left behind.
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, _stopped)
    argv, prompt, spilled = _prompt(argv)
    if spilled is not None:
        _SPILLED.append(spilled)
    try:
        return _turn(original, argv, prompt)
    finally:
        # Every delegated run has returned by now, so nothing reads the spilled prompt
        # again; left behind, one per turn piles up in the temporary directory.
        if spilled is not None:
            spilled.unlink(missing_ok=True)


def _turn(original: list[str], argv: list[str], prompt: str) -> int:
    """Answer one harness turn whose prompt has been read."""
    config = _last_flag(argv, CONFIG_FLAG)
    # First, before anything records the turn: that ordering is the gate's whole promise.
    _await_turn_gate(config)
    system = _flag(argv, SYSTEM_FLAG) or ""
    watching = MEMBER_OF_CONFIG.search(config or "")
    scripted = os.environ.get(OBSERVER_ANSWER_ENV)
    observing_member = os.environ.get(OBSERVER_MEMBER_ENV)
    observed = watching is not None and watching.group(1) == observing_member
    scripted_answer = scripted if scripted and observed else None
    loses = observed and bool(os.environ.get(OBSERVER_LOSES_ENV))
    if prompt_log := os.environ.get(PROMPT_LOG_ENV):
        named = [key for key in os.environ.get(ENVIRONMENT_KEYS_ENV, "").split(",") if key]
        with Path(prompt_log).open("a", encoding="utf-8") as recorded:
            turn: RecordedTurn = {
                "config": config,
                "cwd": _flag(argv, CWD_FLAG),
                "prompt": prompt,
                "system": system,
                "environment": {key: os.environ.get(key) for key in named},
                "scripted_answer": scripted_answer,
                "control": _flag(argv, SESSION_FLAG) if CONTROL_FLAG in argv else None,
            }
            recorded.write(json.dumps(turn) + "\n")
    if _judges(config):
        _decline_ruling(config, prompt, argv)
        if EVALUATION_MARKER in prompt:
            return _answer(argv, json.dumps({"value": True, "reason": "the stand-in accepts"}))
        composed = f"{system}\n{prompt}"
        for rule in _refusal_conditions():
            if all(text in composed for text in rule["when"]) and not all(
                text in composed for text in rule["unless"]
            ):
                return _answer(
                    argv,
                    json.dumps(
                        {
                            "completion": False,
                            "message": "Present the material under the words it arrives under.",
                            "reason": JUDGE_UNLESS_REFUSAL,
                        }
                    ),
                )
        refuses = json.loads(os.environ.get(JUDGE_REFUSES_ENV) or "[]")
        if refuses and all(text in composed for text in refuses):
            return _answer(
                argv,
                json.dumps(
                    {
                        "completion": False,
                        "message": "Rewrite the criterion so that meeting it proves the goal.",
                        "reason": JUDGE_REFUSAL,
                    }
                ),
            )
        if os.environ.get(JUDGE_SEND_BACK_ENV) and prompt.count(WORKER_REPLY) < 2:
            return _answer(
                argv,
                # `completion: false` is usable only with the next instruction in
                # `message`; without one the supervisor is asked again and the sending
                # back never happens.
                json.dumps(
                    {
                        "completion": False,
                        "message": "Say what you did in one line, then report again.",
                        "reason": "the stand-in sends the worker back once",
                    }
                ),
            )
        return _answer(
            argv, json.dumps({"completion": True, "reason": "the stand-in accepts the work"})
        )
    # Before the single-sided branch below, and that ordering is the whole of what makes
    # this seam reach the member it names. `graphs/dag-scope.yaml`'s monitor is two-party
    # but its JUDGE side is a `command` — `onemessagebus serve --codec monitor` — so
    # `oneagentgraph` writes no judge harness config beside its agent one, and the "no judge
    # sibling" test below reads that member as single-sided. Answered there, every scripted
    # monitor answer was replaced by the unjudged report while the prompt log went on
    # recording the script, so a journey asserting on the log passed while the model said
    # something else entirely.
    reports_on = os.environ.get(OBSERVER_REPORTS_ON_ENV)
    if observed and reports_on and reports_on in prompt:
        _raise_the_progress_report(_flag(argv, CWD_FLAG))
    if scripted_answer is not None or loses:
        _hold_past_the_answered_turns()
        return _answer(argv, scripted_answer or "", lost=loses)
    # Before the single-sided branch for the same reason as the scripted answer above.
    read = _read_the_stream(original, config, system, _flag(argv, CWD_FLAG))
    if read is not None:
        return _answer(argv, read)
    if config and not _judged(config):
        return _answer(argv, UNJUDGED_REPORT)
    _ask_manager(config)
    _decline_ruling(config, prompt, argv)
    _author_plan(config)
    _run_on_marker(config, prompt, _flag(argv, CWD_FLAG))
    if held := os.environ.get(AGENT_DELAY_ENV):
        time.sleep(float(held))
    return _answer(
        argv,
        WORKER_REPLY,
        activity=_busy_turn(config, prompt),
        controlled=_controlled_turn(config, prompt),
    )


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
