"""A live edit the plan reviewer refuses is refused in one line, its findings whole on stderr.

One bench (`planning_bench`) launches a plan holding one waiting approval through the
installed engine, under a launch config that is this host's own with its launch checks left
out, so the engine's `plan_edit_hook` is `scripts/review-plan-item.sh` exactly as configured.
Then, through `just channel-reply` exactly as a manager sends them, three `add`s:

* one whose task carries a criterion naming a procedure and a criterion that proves nothing,
  so the plan checklist and the plan reviewer each refuse it with a finding of their own;
* one sent while the judge cannot answer; and
* one passing, which the engine applies.

The plan also holds a task waiting behind the approval that names one scratch-registered
repository, and the passing `add` names another: its judge is named, beside the plan, the
`publication_checkout` `onevcs resolve` answers for each, and told that they are the current
code of the repositories the plan changes, to open.

Everything is real — the recipes, the engine, the hook and the `oneagentgraph` and
`llmlint` it judges through, which state their verdict as the `judge-verdict` envelope. Only
the paid model is doubled: the checklist's batches by `judging_codex.py`, the reviewer's turn
by `fake_backend.py`. The refusal reaches the manager as the engine's one-line summary naming
the node, its title and the first finding's text, with every finding in the reason the
engine records and prints, and nothing of the judge run's event rendering on either; an edit
the judge cannot judge is refused as unjudged, and nothing of either is committed.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import pytest
import yaml
from fake_backend import JUDGE_REFUSAL, JUDGE_REFUSES_ENV
from judging_codex import DOWN_ENV, REFUSES_ENV, JudgeInput
from planning_bench import REVIEW_FRAMING, Bench, Code, bench, code, judge_inputs, run, runs_of

pytestmark = [
    pytest.mark.usefixtures("module_tmpdir"),
    pytest.mark.xdist_group("plan-edit-hook-output"),
]

#: The criterion the doubled checklist refuses, and the rule it refuses it under.
REFUSED_TEXT = "Run the exact command `just gate` before reporting."
REFUSED_RULE = "plan_criteria_state_properties"
#: A criterion the doubled reviewer refuses when it reads it under the plan-review bar.
DEFECT = "DEFECT-CRITERION: the docs mention that a health route exists."
BAR = "You are a principal engineer reviewing a plan before anyone builds from it."
#: What a judge run's event rendering carries, which no stream of a refusal may.
EVENT_RENDERING = ("graph-started", "member-started", "turn-started", "judge-verdict", BAR)
#: The waiting approval every added node follows.
APPROVAL = "approve"
#: The task waiting behind it that names a repository of its own, and that repository's name.
SIBLING = "sibling"
#: The repository the passing `add` names.
EDITED = "edited"
#: What the hook tells a judge of the checkouts it is named.
CODE_FRAMING = "are the current code of the repositories this plan changes"
#: `just channel-reply`'s exit status for a reply refused with nothing appended.
REFUSED = 2

STORE = "node_modules/.bin/onetaskgraph"


def _task(*criteria: str) -> str:
    listed = "".join(f"- {one}\n" for one in criteria)
    return (
        "## What\n\nProbe the health route.\n\n## Why\n\nOperators need it.\n\n"
        f"## Acceptance criteria\n\n{listed}"
    )


class Sent(NamedTuple):
    """One `add` sent, what the reply said, and the run's journal records it added."""

    done: subprocess.CompletedProcess[str]
    #: `Any`: journal records, read by key and never typed.
    records: list[dict[str, Any]]
    #: Each turn the doubled judge provider was handed while it was judged.
    turns: list[JudgeInput]


class Journey(NamedTuple):
    refused: Sent
    unjudged: Sent
    passed: Sent
    code: Code


def _journal(bench_: Bench, run_id: str) -> list[dict[str, Any]]:
    journal = bench_.runs / run_id / "events.jsonl"
    return [json.loads(line) for line in journal.read_text("utf-8").splitlines() if line.strip()]


def _send(bench_: Bench, run_id: str, node: str, task: str, repo: str | None = None) -> Sent:
    before = len(_journal(bench_, run_id))
    judged = len(judge_inputs(bench_))
    added = {"id": node, "persona": "engineer", "task": task, "deps": [APPROVAL]}
    if repo is not None:
        added["repo"] = repo
    envelope = {"version": 4, "author": "planner", "commands": [{"op": "add", "node": added}]}
    done = run(
        bench_, "just", "channel-reply", run_id, input_text=json.dumps(envelope), seconds=600
    )
    return Sent(done, _journal(bench_, run_id)[before:], judge_inputs(bench_)[judged:])


def _sh(bench_: Bench, script: str) -> str:
    done = run(bench_, "bash", "-c", f"set -euo pipefail; {script}")
    assert done.returncode == 0, f"{script}\n{done.stdout}{done.stderr}"
    return done.stdout


@pytest.fixture(scope="module")
def journey(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Journey]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    tmp = tmp_path_factory.mktemp("plan-edit-hook-output")
    down = tmp / "judge-down"
    plain = bench(
        tmp,
        oneharness_bin,
        "e2e-plan-edit-hook-output",
        **{
            REFUSES_ENV: json.dumps({REFUSED_RULE: REFUSED_TEXT}),
            DOWN_ENV: str(down),
            JUDGE_REFUSES_ENV: json.dumps([DEFECT, BAR]),
        },
    )
    code_ = code(plain, EDITED, SIBLING)
    bench_ = code_.bench
    # This host's launch config, its plan-edit hook as configured, without the launch
    # checks a reviewed and approved plan passes: what is judged here is the live edit.
    launch = yaml.safe_load((bench_.checkout / "config/onepipeline.launch.yaml").read_text())
    launch.pop("checks")
    (bench_.checkout / "config/hooked.launch.yaml").write_text(yaml.safe_dump(launch))

    native = f"hooked-{os.getpid()}"
    project = f"authoring:{native}"
    _sh(
        bench_,
        "printf 'Approve, then probe.\\n' > .step.md; "
        f"{STORE} project create authoring --id {native} --title 'Hooked' "
        "--body-file .step.md --metadata onepipeline.schema_version=3 --no-interactive "
        f">/dev/null; {STORE} task create authoring --project {project} "
        "--title 'Approve the probe' --body-file .step.md "
        f"--metadata 'onepipeline.id=\"{APPROVAL}\"' --metadata 'onepipeline.kind=\"human\"' "
        "--no-interactive --json | jq -r '.items[0].id' > .approve.id; "
        f"printf '## What\\n\\nThe sibling work.\\n\\n## Acceptance criteria\\n\\n- It works.\\n' "
        f"> .step.md; {STORE} task create authoring --project {project} "
        "--title 'feat: the sibling work' --body-file .step.md "
        f"--metadata 'onepipeline.id=\"{SIBLING}\"' --metadata 'onepipeline.persona=\"engineer\"' "
        f"--metadata {shlex.quote('onepipeline.repo=' + json.dumps(code_.names[SIBLING]))} "
        '--depends-on "$(cat .approve.id)" --no-interactive >/dev/null; '
        "rm -f .step.md .approve.id",
    )
    before = set(runs_of(bench_))
    launched = run(
        bench_,
        *("scripts/onepipeline.sh", "start", project),
        *("--launch-config", "config/hooked.launch.yaml", "--dag-graph", "off"),
    )
    started = [one for one in runs_of(bench_) if one not in before and one != "human-items"]
    assert len(started) == 1, (started, launched.stdout[-2000:], launched.stderr[-3000:])
    (run_id,) = started
    try:
        refused = _send(bench_, run_id, "probe-a", _task(REFUSED_TEXT, DEFECT))
        down.write_text("", encoding="utf-8")
        try:
            unjudged = _send(bench_, run_id, "probe-b", _task("The route answers its JSON."))
        finally:
            down.unlink()
        passed = _send(
            bench_, run_id, "probe-c", _task("The route answers its JSON."), code_.names[EDITED]
        )
        yield Journey(refused, unjudged, passed, code_)
    finally:
        run(bench_, "just", "stop", run_id, seconds=120)


def _rejected(sent: Sent) -> dict[str, Any]:
    (record,) = [one for one in sent.records if one.get("kind") == "edit-rejected"]
    payload: dict[str, Any] = record["payload"]
    return payload


def _full_reason(sent: Sent) -> str:
    (record,) = [one for one in sent.records if one.get("kind") == "edit-rejected"]
    artifact = str(record["payload"]["full_reason"])
    full = json.loads(Path(artifact).read_text(encoding="utf-8"))
    assert isinstance(full, str), full
    return full


def _committed(sent: Sent) -> int:
    return sum(1 for one in sent.records if one.get("kind") == "edit-committed")


def test_a_refused_edit_is_one_line_naming_the_node_and_the_first_finding(
    journey: Journey,
) -> None:
    sent = journey.refused
    said = sent.done.stdout + sent.done.stderr
    assert sent.done.returncode == REFUSED, said
    summary = str(_rejected(sent)["summary"])
    assert "\n" not in summary, summary
    assert summary.startswith("add of node 'probe-a': the plan reviewer refused '"), summary
    # The finding the summary names, as far as its bound kept it, is the first of those the
    # full reason holds.
    finding = summary.split("': ", 2)[2].removesuffix("…")
    full = " ".join(_full_reason(sent).split())
    # Every finding is a `  - ` bullet of the hook's stderr; the summary's opens them.
    assert finding and full.removeprefix("- ").startswith(finding), (summary, full)
    assert JUDGE_REFUSAL in finding or REFUSED_RULE in finding, summary
    assert "refused node 'probe-a', so none of this reply's edits were applied" in said, said


def test_every_finding_reaches_the_reason_and_no_event_rendering_any_stream(
    journey: Journey,
) -> None:
    sent = journey.refused
    full = _full_reason(sent)
    reason = str(_rejected(sent)["reason"])
    for finding in (REFUSED_RULE, JUDGE_REFUSAL):
        assert finding in full, full
        assert finding in sent.done.stderr, sent.done.stderr
    for rendered in EVENT_RENDERING:
        for text in (sent.done.stdout, sent.done.stderr, reason, full):
            assert rendered not in text, (rendered, text)


def test_an_edit_the_judge_cannot_judge_is_refused_unjudged(journey: Journey) -> None:
    sent = journey.unjudged
    assert sent.done.returncode == REFUSED, sent.done.stdout + sent.done.stderr
    summary = str(_rejected(sent)["summary"])
    assert summary.startswith("add of node 'probe-b': the plan-edit hook could not judge it"), (
        summary
    )
    assert "could not judge" in sent.done.stderr, sent.done.stderr


def test_nothing_refused_is_committed_and_a_passing_edit_is(journey: Journey) -> None:
    assert _committed(journey.refused) == 0
    assert _committed(journey.unjudged) == 0
    passed = journey.passed
    assert passed.done.returncode == 0, passed.done.stdout + passed.done.stderr
    assert _committed(passed) == 1, passed.records


def test_a_live_edits_judge_is_named_the_code_of_every_repository_the_plan_changes(
    journey: Journey,
) -> None:
    """The judge of the passing `add` is named the checkout of the node's own repository and of
    the one the plan's other task names, beside the plan, and told to open them."""
    turns = [
        turn
        for turn in journey.passed.turns
        if not turn["llmlint"] and REVIEW_FRAMING in str(turn["prompt"])
    ]
    assert turns, [str(turn["prompt"])[-400:] for turn in journey.passed.turns]
    expected = {journey.code.checkouts[EDITED], journey.code.checkouts[SIBLING]}
    for turn in turns:
        named = turn["named"]
        assert expected <= set(named), named
        # Beside the plan: the description and the graph are still named.
        assert [path for path in named if Path(path).name == "graph.json"], named
        prompt = str(turn["prompt"])
        assert CODE_FRAMING in prompt and "open them" in prompt, prompt[:2000]
        for checkout in expected:
            assert checkout in prompt.split(CODE_FRAMING, 1)[1], prompt[:2000]
