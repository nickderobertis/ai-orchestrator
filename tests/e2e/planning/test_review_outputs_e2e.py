"""Real registered-output review, plan binding, regeneration, copy and launch checks.

The planning bench doubles only paid models; the engine, hook and store run unmocked.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shlex
import struct
import subprocess
import zlib
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import design_approval
import pytest
import yaml
from drafting import (
    DESIGN_MARKER,
    SPIKE_MARKER,
    STORE,
    brief,
    design_commands,
    drafting,
    fixed_words_commands,
    plan_commands,
    png,
    spike_work_commands,
    words_record,
)
from judging_codex import REFUSES_ENV, JudgeInput, ReceivedImage
from planning_bench import (
    BOARD,
    Bench,
    bench,
    code,
    judge_inputs,
    just,
    mark,
    run,
    runs_of,
    store_json,
)
from scratch_identity import seeded

pytestmark = pytest.mark.usefixtures("module_tmpdir")
RULE = "plan_describes_only_its_current_version"
OLD = "Superseded layout from the earlier plan version."
#: Codex shows an image unscaled up to this many pixels an edge, so a taller one is cut.
CODEX_EDGE = 6000
#: The images the illustrated report embeds, by the name its body links each with: `page.png`
#: a full-page capture taller than Codex shows unscaled.
IMAGES = {
    "home.png": png(1),
    "page.png": png(2, height=CODEX_EDGE + 1000),
    "badge.png": png(3),
    "menu.png": png(4),
    "form.png": png(5),
    "footer.png": png(6),
}
#: The report's before/after pairs: twelve links, `home.png` and `page.png` reused four times.
PAIRS = [
    ("home.png", "page.png"),
    ("home.png", "page.png"),
    ("home.png", "badge.png"),
    ("home.png", "menu.png"),
    ("form.png", "page.png"),
    ("footer.png", "page.png"),
]
#: The label a part of a cut image carries after the image's path: the region it shows.
PART = re.compile(r" \(part (\d+) of (\d+): x (\d+)-(\d+), y (\d+)-(\d+) of (\d+)x(\d+) px\)")
#: The framing of every registered output after the plan-review bar's own, whole.
OUTPUT_FRAMING = (
    "This is one registered output of the plan: its design document, spike brief or a spike "
    "report. Judge it for describing the plan as it now stands under the plan-review bar, never "
    "against a task's bar. The other artifacts are the open tasks under tasks/, delivered tasks "
    "under delivered/, the description under projects/ and graph.json, whose edges run from "
    "dependency to dependent. Its subject is the registered output {output}, titled '{title}', "
    "laid out as {path} under the review directory, its front matter's id naming it: that file "
    "alone is the subject of this verdict, and every artifact named beside it is context, whose "
    "defects and merits are not this subject's. These directories, also named beside it as "
    "artifacts, are the current code of the repositories this plan changes, each at its "
    "publication checkout; open them under the plan-review bar, to find what that code already "
    "provides, or could provide more simply or by reuse, for anything the plan builds or adds: "
    "{checkout}."
)


def sh(host: Bench, script: str) -> str:
    done = run(host, "bash", "-c", "set -euo pipefail\n" + script)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def gate(host: Bench, plan: str) -> list[str]:
    config = yaml.safe_load((host.checkout / "config/onepipeline.launch.yaml").read_text())
    done = run(
        host,
        "scripts/onepipeline.sh",
        "plan",
        "check",
        plan,
        "--json",
        *[arg for (check,) in config["checks"] for arg in ("--check", check)],
    )
    answer = json.loads(done.stdout)
    assert answer["unrunnable"] == [], done.stdout + done.stderr
    return [entry["reason"] for entry in answer["refusals"]]


def review(host: Bench, plan: str) -> list[JudgeInput]:
    before = len(judge_inputs(host))
    done = just(host, "review-plan", plan, BOARD)
    assert done.returncode == 0, done.stdout + done.stderr
    return judge_inputs(host)[before:]


def document_turns(turns: list[JudgeInput]) -> list[JudgeInput]:
    return [
        turn
        for turn in turns
        if not turn["llmlint"] and "Its subject is the registered output" in str(turn["prompt"])
    ]


def document_commands(native: str) -> list[str]:
    plan = f"authoring:{native}"
    resolve = "scripts/onepipeline.sh template resolve"
    return [
        f"{resolve} spike-brief --json | {STORE} document create authoring --project {plan} "
        f"--id {native}_brief --title 'Spike brief' --template-loader - "
        "--var overview=Measure --var 'spikes=[]' --no-interactive",
        f"{resolve} spike-report --json | {STORE} document create authoring --project {plan} "
        f"--id {native}-report --title 'Spike report' --template-loader - "
        "--var spike=spike-health --var branch=measurement --var harness=run "
        "--var method=Measure --var 'candidates=[]' --var 'findings=[]' --no-interactive",
    ]


def illustrated_report_commands(host: Bench, native: str) -> list[str]:
    """The visual spike's report command, storing ``IMAGES`` with the report."""
    root = host.tmp / f"images-{native}"
    root.mkdir()
    for name, content in IMAGES.items():
        (root / name).write_bytes(content)
    given = " ".join(f"--asset {shlex.quote(str(root / name))}" for name in IMAGES)
    changes = [
        {
            "name": f"Change {number}",
            "description": f"View {number} is restyled.",
            "before": before,
            "after": after,
        }
        for number, (before, after) in enumerate(PAIRS, 1)
    ]
    return [
        f"scripts/onepipeline.sh template resolve spike-report --json | {STORE} document create "
        f"authoring --project authoring:{native} --id {native}-spike-visual-report "
        "--title 'Visual report' --template-loader - --var spike=spike-visual "
        "--var branch=captures --var harness=run --var method=Capture --var 'candidates=[]' "
        f"--var 'findings=[]' --var {shlex.quote('visual_changes=' + json.dumps(changes))} "
        f"{given} --no-interactive"
    ]


def pixel_rows(image: bytes) -> list[bytes]:
    """Each pixel row of a non-interlaced 8-bit greyscale or RGB PNG, unfiltered."""
    chunks: dict[bytes, bytes] = {}
    at = 8
    while at < len(image):
        (length,) = struct.unpack_from(">I", image, at)
        kind = image[at + 4 : at + 8]
        chunks[kind] = chunks.get(kind, b"") + image[at + 8 : at + 8 + length]
        at += length + 12
    width, height, depth, colour, _, _, interlaced = struct.unpack(">IIBBBBB", chunks[b"IHDR"])
    assert (depth, interlaced) == (8, 0) and colour in (0, 2), (depth, interlaced, colour)
    step = 3 if colour == 2 else 1
    stride = width * step
    data = zlib.decompress(chunks[b"IDAT"])
    rows: list[bytes] = []
    above = bytes(stride)
    for start in range(0, height * (stride + 1), stride + 1):
        row = bytearray(data[start + 1 : start + 1 + stride])
        for x in range(stride):
            left = row[x - step] if x >= step else 0
            corner = above[x - step] if x >= step else 0
            up = above[x]
            nearest = min((left, up, corner), key=lambda one: abs(left + up - corner - one))
            row[x] = (row[x] + (0, left, up, (left + up) // 2, nearest)[data[start]]) % 256
        above = bytes(row)
        rows.append(above)
    return rows


def assert_received_whole(laid_out: str, stored: bytes, received: list[ReceivedImage]) -> None:
    """The turn was handed ``stored`` labelled with ``laid_out``: its own bytes, or parts
    whose pixels are the stored image's in the region each label names, together all of it."""
    contents = [base64.b64decode(one["content"]) for one in received]
    if [one["label"] for one in received] == [f"Image: {laid_out}"]:
        assert contents == [stored]
        return
    whole = pixel_rows(stored)
    shown: set[int] = set()
    for number, (one, content) in enumerate(zip(received, contents, strict=True), 1):
        region = PART.fullmatch(one["label"].removeprefix(f"Image: {laid_out}"))
        assert region is not None, one["label"]
        part, parts, left, right, top, bottom, width, height = map(int, region.groups())
        assert (part, parts) == (number, len(received))
        assert (left, right, width, height) == (0, len(whole[0]), len(whole[0]), len(whole))
        assert bottom - top <= CODEX_EDGE
        assert pixel_rows(content) == whole[top:bottom], one["label"]
        shown.update(range(top, bottom))
    assert shown == set(range(len(whole)))


def hook(host: Bench, document: str, body: str) -> subprocess.CompletedProcess[str]:
    """The real hook over one registered output, its document in the engine's shape."""
    request = {
        "plan": "authoring:output-review",
        "op": "review",
        "node": None,
        "record": {"kind": "document", "id": document},
        "task": {"title": "One output", "body": body},
        "context": {
            "project": {
                "id": "authoring:output-review",
                "title": "Plan",
                "body": "Current plan",
                "metadata": {},
            },
            "tasks": [],
            "edges": [],
        },
    }
    return run(host, "scripts/review-plan-item.sh", input_text=json.dumps(request))


@contextmanager
def observed_store(host: Bench, answered: str = "cat") -> Iterator[Callable[[], list[str]]]:
    """Record each call the hook makes of the copy's plan store, every one answered by the real
    store; ``answered`` is the shell the hook's answers pass through on their way to it."""
    command = host.checkout / "node_modules/.bin/onetaskgraph"
    real = command.readlink()
    log = host.tmp / "hook-store-calls"
    log.write_text("", encoding="utf-8")
    command.unlink()
    command.write_text(
        "#!/usr/bin/env bash\n"
        'case "$(ps -o args= -p "$PPID")" in *review-plan-item.sh*) ;; '
        f'*) exec {shlex.quote(str(real))} "$@" ;; esac\n'
        f'printf "%s\\n" "$*" >> {shlex.quote(str(log))}\n'
        f'{shlex.quote(str(real))} "$@" | {{ {answered}; }}\n'
        'exit "${PIPESTATUS[0]}"\n',
        encoding="utf-8",
    )
    command.chmod(0o755)
    try:
        yield lambda: log.read_text(encoding="utf-8").splitlines()
    finally:
        command.unlink()
        command.symlink_to(real)


# llmlint: ignore-block[expensive_tests_stay_behind_their_own_edge] These journeys copy the
# checkout and run its recipes, templates, graphs and scripts whole. planning:test keys on
# those whole trees because every one can change the real review or launch verdict.
@pytest.fixture(scope="module")
def host(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Bench:
    return bench(
        tmp_path_factory.mktemp("review-outputs"),
        oneharness_bin,
        "review-outputs",
        **{REFUSES_ENV: json.dumps({RULE: OLD})},
    )


def test_outputs_are_reviewed_bound_to_the_current_plan_and_copied(host: Bench) -> None:
    native = "output-review"
    plan = f"authoring:{native}"
    words = words_record(host, native)
    sh(
        host,
        "\n".join(
            [
                *fixed_words_commands(words, host.environment["CLAUDE_CODE_SESSION_ID"]),
                *plan_commands(native, words),
                *design_commands(native),
                *document_commands(native),
            ]
        ),
    )
    answers = brief(host, native)
    sh(
        host,
        f"scripts/onepipeline.sh template resolve brief --json | {STORE} document create "
        f"authoring --project {plan} --id input --title Input --template-loader - "
        f"--answers {shlex.quote(answers)} --no-interactive",
    )
    done = run(host, "scripts/onepipeline.sh", "plan", "outputs", plan, "--json")
    assert done.returncode == 0, done.stdout + done.stderr
    listed = json.loads(done.stdout)["outputs"]
    assert {entry["template"] for entry in listed} == {"design-doc", "spike-brief", "spike-report"}
    refused = gate(host, plan)
    for entry in listed:
        assert any(
            entry["id"] in reason and "plan-review is absent" in reason for reason in refused
        ), (listed, refused)
    assert any("design-approval is absent" in reason for reason in refused)
    turns = review(host, plan)
    judged = document_turns(turns)
    assert len(judged) == 3
    for entry in listed:
        path = f"documents/{entry['id'].split(':', 1)[1]}.md"
        (turn,) = [one for one in judged if f"laid out as {path}" in str(one["prompt"])]
        prompt = str(turn["prompt"])
        assert f'"id":"{entry["id"]}"' in prompt
        assert f'"title":"{entry["title"]}"' in prompt
        body = store_json(host, "document", "show", entry["id"])["items"][0]["item"]["content"]
        assert body.strip() in prompt
        assert "never against a task's bar" in prompt
        assert any("/tasks/" in name for name in turn["named"])
        assert any(name.endswith("graph.json") for name in turn["named"])
        batches = [
            one
            for one in turns
            if one["llmlint"] and any(name.endswith(path) for name in one["read"])
        ]
        assert batches and any(RULE in str(one["prompt"]) for one in batches)
    assert not document_turns(review(host, plan))
    assert not any("plan-review" in reason for reason in gate(host, plan))
    sh(
        host,
        "scripts/onepipeline.sh template resolve design-doc --json | "
        f"{STORE} document render authoring:{native}-design --template-loader - "
        f"--var {shlex.quote('what=' + OLD)} --no-interactive",
    )
    refused_review = just(host, "review-plan", plan, BOARD)
    assert refused_review.returncode == 1, refused_review.stdout + refused_review.stderr
    assert f"authoring:{native}-design" in refused_review.stdout + refused_review.stderr
    sh(host, "\n".join(design_commands(native)))
    # Restoring the exact previously reviewed content restores its still-recorded pass.
    assert not document_turns(review(host, plan))
    tasks = store_json(host, "task", "list", "--source", "authoring", "--project", plan)["items"]
    docs = next(
        entry["id"] for entry in tasks if entry["item"]["metadata"]["onepipeline.id"] == "docs"
    )
    for change in [
        "scripts/onepipeline.sh template resolve plan-task --json | "
        f"{STORE} task render {docs} --template-loader - "
        "--var 'what=A different layout' --no-interactive\n"
        f"{STORE} task update {docs} --no-depends-on --no-interactive",
        "scripts/onepipeline.sh template resolve plan-description --json | "
        f"{STORE} project render {plan} --template-loader - "
        "--var 'overview=Changed description' --no-interactive",
    ]:
        sh(host, change)
        assert any(
            f"{native}-design" in reason and "plan-changed" in reason for reason in gate(host, plan)
        )
        assert len(document_turns(review(host, plan))) == 3
        assert not any("plan-review" in reason for reason in gate(host, plan))
    copied = just(host, "copy-plan", plan, BOARD)
    assert copied.returncode == 0, copied.stdout + copied.stderr
    board = f"{BOARD}:{native}"
    assert any("design-approval is absent" in reason for reason in gate(host, board))
    assert not any("plan-review" in reason for reason in gate(host, board))
    design_approval.approved_without_a_run(host, board)
    assert gate(host, board) == []
    bad = just(host, "review-plan-records", plan, BOARD, "unknown")
    assert bad.returncode == 2 and "all or records" in bad.stderr


@pytest.mark.parametrize("flow", ["planning", "finishing"])
@pytest.mark.parametrize("refused", [False, True])
def test_outputs_follow_design_and_stop_copy_on_refusal(
    host: Bench, flow: str, refused: bool
) -> None:
    native = f"flow-{flow}-{refused}"
    plan = f"authoring:{native}"
    drafting(host, native)
    if flow == "finishing":
        words = words_record(host, native)
        sh(
            host,
            "\n".join(
                [
                    *fixed_words_commands(words, host.environment["CLAUDE_CODE_SESSION_ID"]),
                    *plan_commands(native, words),
                    *design_commands(native),
                ]
            ),
        )
        sh(
            host,
            f"scripts/onepipeline.sh template resolve design-doc --json | "
            f"{STORE} document render authoring:{native}-design --template-loader - "
            f"--var {shlex.quote('what=' + OLD)} --no-interactive",
        )
    commands = design_commands(native)
    if refused:
        commands += [
            f"scripts/onepipeline.sh template resolve design-doc --json | "
            f"{STORE} document render authoring:{native}-design --template-loader - "
            f"--var {shlex.quote('what=' + OLD)} --no-interactive"
        ]
    mark(host, DESIGN_MARKER, *commands)
    before = set(runs_of(host))
    input_start = len(judge_inputs(host))
    try:
        done = (
            just(host, "plan", brief(host, native), BOARD)
            if flow == "planning"
            else just(host, "finish-plan", plan, BOARD)
        )
        (run_id,) = [one for one in runs_of(host) if one not in before and one.endswith(f"-{flow}")]
        nodes = design_approval.nodes(host, run_id)
        assert nodes["review"] == nodes["design"] == "done", done.stdout + done.stderr
        if refused:
            assert nodes["review-outputs"] == "failed", nodes
            assert nodes["copy"] != "done" and nodes["approve-design"] != "waiting", nodes
            assert design_approval.items(host, run_id) == []
            log = (host.runs / run_id / "commands/review-outputs.log").read_text()
            assert f"Design: {native}" in log
            assert len(document_turns(judge_inputs(host)[input_start:])) == 1
        else:
            assert nodes["review-outputs"] == nodes["copy"] == "done", nodes
            assert nodes["approve-design"] == "waiting", nodes
            assert len(document_turns(judge_inputs(host)[input_start:])) == 1
            assert OLD not in str(document_turns(judge_inputs(host)[input_start:])[0]["prompt"])
            design_approval.approved_by_manager(host, design_approval.standing(host, run_id)["id"])
            assert gate(host, f"{BOARD}:{native}") == []
        records_log = (host.runs / run_id / "commands/review.log").read_text()
        assert "Design:" not in records_log
    finally:
        for run_id in set(runs_of(host)) - before:
            if not run_id.endswith(f"-{flow}"):
                continue
            just(host, "stop", run_id, seconds=120)


def test_spike_outputs_are_written_before_the_planning_flow_reviews_them(host: Bench) -> None:
    identity = seeded(host.tmp / "spike-identity", execution="execution")
    host = host._replace(
        environment=host.environment
        | {
            "ONEVCS_HOME": str(identity.home),
            **identity.environment,
        }
    )
    native = "outputs-with-spikes"
    plan = f"authoring:{native}"
    drafting(host, native, spikes=(str(identity.publication), "execution"))
    report = document_commands(native)[1].replace(
        f"--id {native}-report", f"--id {native}-spike-health-report"
    )
    mark(
        host,
        SPIKE_MARKER,
        *spike_work_commands("spike-health", None),
        f"cd {shlex.quote(str(host.checkout))}",
        report,
    )
    before = set(runs_of(host))
    input_start = len(judge_inputs(host))
    try:
        done = just(host, "plan", brief(host, native), BOARD)
        (run_id,) = [one for one in set(runs_of(host)) - before if one.endswith("-planning")]
        nodes = design_approval.nodes(host, run_id)
        assert all(
            nodes[step] == "done"
            for step in ("spikes", "review", "design", "review-outputs", "copy")
        ), done.stderr
        assert nodes["approve-design"] == "waiting", nodes
        turns = document_turns(judge_inputs(host)[input_start:])
        assert len(turns) == 3
        for title in (f"Design: {native}", f"Spikes: {native}", "Spike report"):
            assert any(f"titled '{title}'" in str(turn["prompt"]) for turn in turns)
        logs = host.runs / run_id / "commands"
        records = (logs / "review.log").read_text()
        reviewed = (logs / "review-outputs.log").read_text()
        assert f"reviewed 3 records of {plan}" in records
        assert "attested authoring:" + native + "-design" not in records
        assert f"reviewed 3 records of {plan}; 3 already held" in reviewed
        approved = design_approval.approved_by_manager(
            host, design_approval.standing(host, run_id)["id"]
        )
        assert approved.returncode == 0, approved.stdout + approved.stderr
        assert gate(host, f"{BOARD}:{native}") == []
    finally:
        for run_id in set(runs_of(host)) - before:
            if run_id.endswith(("-planning", "-spikes")):
                just(host, "stop", run_id, seconds=120)


@pytest.mark.parametrize("native", ["", ".", "..", "../escape", "back\\slash", "null\x00byte"])
def test_document_ids_cannot_leave_the_review_directory(host: Bench, native: str) -> None:
    before = len(judge_inputs(host))
    done = hook(host, f"authoring:{native}", "An output.")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "nothing was judged" in done.stderr
    assert len(judge_inputs(host)) == before


def test_an_outputs_images_reach_its_judge_labelled_as_its_body_links_them(host: Bench) -> None:
    native = "illustrated"
    plan = f"authoring:{native}"
    report = f"{plan}-spike-visual-report"
    coded = code(host, "service")
    host = coded.bench
    words = words_record(host, native)
    sh(
        host,
        "\n".join(
            [
                *fixed_words_commands(words, host.environment["CLAUDE_CODE_SESSION_ID"]),
                *plan_commands(native, words),
                *document_commands(native),
                *illustrated_report_commands(host, native),
            ]
        ),
    )
    tasks = store_json(host, "task", "list", "--source", "authoring", "--project", plan)["items"]
    repo = shlex.quote("onepipeline.repo=" + json.dumps(coded.names["service"]))
    sh(host, f"{STORE} task update {tasks[0]['id']} --metadata {repo} --no-interactive")
    with observed_store(host) as asked:
        turns = review(host, plan)
        lookups = [line for line in asked() if line.startswith("document ")]
    assert lookups == [f"document show {report} --json --no-interactive"]
    judged = document_turns(turns)
    assert len(judged) == 3

    (pictured,) = [one for one in judged if f"the registered output {report}," in one["prompt"]]
    shown = store_json(host, "document", "show", report)
    links = re.findall(r"\]\(\./([^)]+)\)", shown["items"][0]["item"]["content"])
    assert Counter(links) == Counter(name for pair in PAIRS for name in pair)
    (folder,) = {
        (Path(pictured["cwd"]) / target).parent
        for one in turns
        for target in one["read"]
        if target.endswith(f"documents/{report.split(':', 1)[1]}.md")
        and one["cwd"] == pictured["cwd"]
    }
    for name in IMAGES:
        laid_out = str(folder / name)
        assert pictured["digests"][laid_out] == hashlib.sha256(IMAGES[name]).hexdigest()
        assert laid_out in pictured["named"]
    assert pictured["named"][-len(IMAGES) - 1] == coded.checkouts["service"], pictured["named"]

    handed: dict[str, list[ReceivedImage]] = {}
    for image in pictured["images"]:
        handed.setdefault(PART.sub("", image["label"]), []).append(image)
    assert sorted(handed) == sorted(f"Image: {folder / name}" for name in IMAGES)
    for name, stored in IMAGES.items():
        assert_received_whole(str(folder / name), stored, handed[f"Image: {folder / name}"])
    assert len(handed[f"Image: {folder / 'page.png'}"]) > 1
    assert len(pictured["images"]) == len(IMAGES) - 1 + len(handed[f"Image: {folder / 'page.png'}"])

    assert not any(report in why and "plan-review" in why for why in gate(host, plan))

    for output in (f"{plan}_brief", f"{plan}-report"):
        (turn,) = [one for one in judged if f"the registered output {output}," in one["prompt"]]
        path = f"documents/{output.split(':', 1)[1]}.md"
        item = store_json(host, "document", "show", output)["items"][0]["item"]
        front = json.dumps({"id": output, "title": item["title"]}, separators=(",", ":"))
        laid_out_text = {
            text
            for one in turns
            if one["cwd"] == turn["cwd"]
            for target, text in one["read"].items()
            if target.endswith(path)
        }
        assert laid_out_text == {f"---\n{front}\n---\n{item['content'].rstrip()}\n"}
        framing = OUTPUT_FRAMING.format(
            output=output, title=item["title"], path=path, checkout=coded.checkouts["service"]
        )
        assert framing in turn["prompt"], turn["prompt"]
        scratch = Path(turn["cwd"])
        (description,) = [name for name in turn["named"] if "/projects/" in name]
        assert sorted(turn["named"]) == sorted(
            [
                *(name for name in turn["named"] if Path(name).parent == scratch / "tasks"),
                str(scratch / "delivered"),
                description,
                str(scratch / "graph.json"),
                coded.checkouts["service"],
            ]
        )
        assert len(turn["named"]) == len(tasks) + 4
        assert turn["images"] == []


def illustrated_document(host: Bench, native: str) -> tuple[str, str]:
    """A stored document of its own project embedding one image: its id and body."""
    root = host.tmp / native
    root.mkdir()
    (root / "shot.png").write_bytes(png(5))
    body = "The page.\n\n![The page](./shot.png)\n"
    (root / "body.md").write_text(body, encoding="utf-8")
    sh(
        host,
        f"{STORE} project create authoring --id {native} --title Images "
        f"--template {root / 'body.md'} --no-interactive\n"
        f"{STORE} document create authoring --project authoring:{native} --id {native}-report "
        f"--title Report --body-file {root / 'body.md'} --asset {root / 'shot.png'} "
        "--no-interactive",
    )
    return f"authoring:{native}-report", body


def stored_image(host: Bench, document: str) -> Path:
    return Path(store_json(host, "document", "show", document)["assets"][0]["path"])


@pytest.mark.parametrize("when", ["before the store lists it", "once the store has listed it"])
def test_an_image_that_cannot_be_read_is_judged_by_nothing(host: Bench, when: str) -> None:
    document, body = illustrated_document(host, f"unreadable-{when.split()[0]}")
    image = stored_image(host, document)
    before = len(judge_inputs(host))
    if when.startswith("before"):
        image.chmod(0)
        done = hook(host, document, body)
    else:
        with observed_store(host, f"cat; rm -f {shlex.quote(str(image))}"):
            done = hook(host, document, body)
    assert done.returncode == 2, done.stdout + done.stderr
    assert "shot.png" in done.stderr and document in done.stderr, done.stderr
    assert "nothing was judged" in done.stderr
    assert len(judge_inputs(host)) == before


def test_a_document_the_store_does_not_hold_is_judged_by_nothing(host: Bench) -> None:
    before = len(judge_inputs(host))
    done = hook(host, "authoring:never-stored", "![The page](./shot.png)")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "could not show the document authoring:never-stored" in done.stderr
    assert len(judge_inputs(host)) == before


@pytest.mark.parametrize("name", ["../escape.png", "back\\slash.png", "..", ""])
def test_an_image_name_cannot_leave_the_review_directory(host: Bench, name: str) -> None:
    document, body = illustrated_document(host, f"unsafe-{len(name)}")
    before = len(judge_inputs(host))
    # llmlint: ignore[e2e_not_mocked, tests_mirror_real_usage] No real source lists such a name, so the real store's answer is edited to carry one; the hook reading it is the real one.  # noqa: E501 - a directive is one line
    with observed_store(host, f"jq {shlex.quote('.assets[0].name = ' + json.dumps(name))}"):
        done = hook(host, document, body)
    assert done.returncode == 2, done.stdout + done.stderr
    assert json.dumps(name) in done.stderr and document in done.stderr, done.stderr
    assert len(judge_inputs(host)) == before


def test_a_store_answer_of_another_shape_is_judged_by_nothing(host: Bench) -> None:
    document, body = illustrated_document(host, "misshapen")
    before = len(judge_inputs(host))
    # llmlint: ignore[e2e_not_mocked, tests_mirror_real_usage] The pinned store always states a path, so its real answer is edited to lack one; the hook reading it is the real one.  # noqa: E501 - a directive is one line
    with observed_store(host, "jq 'del(.assets[0].path)'"):
        done = hook(host, document, body)
    assert done.returncode == 2, done.stdout + done.stderr
    assert document in done.stderr and "config/onetaskgraph.version" in done.stderr, done.stderr
    assert len(judge_inputs(host)) == before


def test_an_image_served_at_a_url_is_not_laid_out(host: Bench) -> None:
    document, body = illustrated_document(host, "served")
    before = len(judge_inputs(host))
    # llmlint: ignore[e2e_not_mocked, tests_mirror_real_usage] A tracker's source alone answers a null path; the real store's answer is edited to one rather than standing a tracker up, and the hook reading it is the real one.  # noqa: E501 - a directive is one line
    with observed_store(host, "jq '.assets[0].path = null'"):
        done = hook(host, document, body)
    assert done.returncode == 0, done.stdout + done.stderr
    (turn,) = document_turns(judge_inputs(host)[before:])
    assert not any(name.endswith(".png") for name in turn["named"]), turn["named"]


# llmlint: ignore-end[expensive_tests_stay_behind_their_own_edge]
