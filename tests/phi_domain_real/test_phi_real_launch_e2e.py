"""A launched plan's sealed PHI node, cleaned by the real scan across two worker turns.

The plan is launched through the real `just orchestrate` (`phi_launch`), its one node naming
the rendered `graphs/phi-node-scope.yaml`, so it runs sealed in the rendered `phi` domain
with the real Claude Code CLI under its sandbox. Only the paid model is doubled: the
scripted endpoint the CLI is pointed at, which answers every party but the worker through
`answer_the_other_parties`. The `phi-scan` command judge is `scripts/phi-scan.sh` over the
installed `oneanonymizer`, both plugins provisioned once by the real `just bootstrap` plugin
step (`real_cli`). The worker writes a fixture naming a synthetic patient only the Stanford
model flags; the scan sends the turn back with that finding; the worker's next turn replaces
the name, the scan passes, and the node lands a branch that never held the name.
"""

# llmlint: ignore-file[e2e_not_mocked] Only the paid model is doubled, as this project's task requires: the sealed node's turns run the real Claude Code CLI against the scripted endpoint, and phi_launch routes every unsealed side's turn to the stand-ins every launch journey uses, which answer for the paid model. The recipe, the engine, onevcs, oneagentgraph, onejudge, oneharness and oneanonymizer with both plugins are the installed releases.  # noqa: E501 - a directive is one line

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from conftest import git
from real_cli import ANONYMIZER, provision_plugins

from phi_launch import (  # isort: skip - importable once real_cli runs
    Launched,
    SealedLaunchWorld,
    answer_the_other_parties,
    sealed_launch_world,
)
from scripted_model import Reply, Request  # isort: skip - importable once real_cli runs
from phi_host import FAKE_ANTHROPIC_KEY  # isort: skip - importable once real_cli runs

pytestmark = [pytest.mark.usefixtures("module_tmpdir"), pytest.mark.xdist_group("phi-real-launch")]

RUN = "phi-real-launch"
NODE = "clean-fixture"
WORKING_DIRECTORY = re.compile(r"Primary working directory: (\S+)")
#: A synthetic patient's name in free text: only the Stanford model flags it.
PATIENT = "Kwame Fairbanks"
SEEDED = f"note: The patient {PATIENT} attended a follow-up appointment.\n"
CLEANED = "note: The patient attended a follow-up appointment.\n"
#: The opening of the message `scripts/phi-scan.sh` sends a flagged turn back with.
FLAGGED = "The PHI scan of your diff against its base flagged these values"


@dataclass(frozen=True)
class Cleaned:
    world: SealedLaunchWorld
    launched: Launched
    #: The prompt each worker turn opened with, in order.
    turns: list[str]


@pytest.fixture(scope="module")
def cleaned(tmp_path_factory: pytest.TempPathFactory, oneharness_bin: str) -> Iterator[Cleaned]:
    provisioned = provision_plugins(tmp_path_factory.getbasetemp().parent / "phi-real-plugins")
    base = tmp_path_factory.mktemp("phi-real-launch")
    holder: list[SealedLaunchWorld] = []

    def respond(request: Request) -> Reply:
        answered = answer_the_other_parties(request)
        if answered is not None:
            return answered
        found = WORKING_DIRECTORY.search(request.shown)
        if found is None:
            return Reply(text="done")
        work = found.group(1)
        if FLAGGED in request.prompt:
            # The scan's finding came back: replace the name the way the skill says.
            if not request.results:
                sed = holder[0].host.env["ORCHESTRATOR_PHI_BIN_SED"]
                return Reply(command=f"{sed} -i 's/ {PATIENT}//' {work}/fixture.yaml")
            return Reply(text="replaced the patient's name in the fixture")
        if not request.results:
            return Reply(write=(f"{work}/fixture.yaml", SEEDED))
        return Reply(text="added the fixture")

    with sealed_launch_world(
        base, oneharness_bin, respond, anonymizer=ANONYMIZER, plugins=provisioned.directory
    ) as world:
        holder.append(world)
        launched = world.launch(RUN, [world.sealed_node(NODE)])
        worker = [
            r
            for r in world.endpoint.requests
            if answer_the_other_parties(r) is None and WORKING_DIRECTORY.search(r.shown)
        ]
        turns = list(dict.fromkeys(request.prompt for request in worker))
        yield Cleaned(world, launched, turns)


def test_the_sealed_node_settles_done_and_lands_the_cleaned_fixture(cleaned: Cleaned) -> None:
    launched = cleaned.launched
    assert launched.launch.returncode == 0, launched.results
    assert "done" in launched.results.split(NODE, 1)[1].splitlines()[0], launched.results
    landed = git("-C", str(cleaned.world.origin), "show", "main:fixture.yaml")
    assert landed == CLEANED, landed
    history = git("-C", str(cleaned.world.origin), "log", "-p", "--all")
    assert PATIENT not in history


def test_the_real_scan_sent_the_seeded_name_back_and_the_next_turn_cleaned_it(
    cleaned: Cleaned,
) -> None:
    """The second worker turn opens with the judge's finding, in the real CLI's own form —
    label, plugin, quoted value — so it was the installed detectors that caught it."""
    flagged = [turn for turn in cleaned.turns if FLAGGED in turn]
    assert len(flagged) == 1, cleaned.turns
    assert cleaned.turns.index(flagged[0]) == 1, cleaned.turns
    assert re.search(rf'PATIENT stanford "{PATIENT}"', flagged[0]), flagged[0]
    assert len(cleaned.turns) == 2, cleaned.turns


def test_every_sealed_turn_used_only_the_api_key_identity(cleaned: Cleaned) -> None:
    # phi_launch routes only sealed invocations to this endpoint; unsealed publication
    # uses the stand-ins. Count turns rather than their individual tool-loop requests.
    endpoint = cleaned.world.endpoint
    assert endpoint.credentials
    for credential in endpoint.credentials:
        assert credential.api_key == FAKE_ANTHROPIC_KEY, credential
        assert credential.authorization is None, credential

    records = [json.loads(line) for line in cleaned.launched.journal.splitlines()]
    sealed = [record for record in records if record["payload"].get("domain")]
    completed = [record for record in sealed if record["kind"] == "turn-completed"]
    served = {
        (
            request.model,
            request.prompt if answer_the_other_parties(request) is None else request.opening,
        )
        for request in endpoint.requests
        # The HTTP double has no process environment: use the same export-check
        # discriminator as answer_the_other_parties. Export checks are not graph turns.
        if "Answer with exactly one line" not in request.shown
    }
    assert len(served) == len(completed) == 4, (served, completed)
    for record in sealed:
        identity = record["payload"].get("identity")
        if identity is not None:
            assert identity in {
                "claude-code:api-key",
                "claude-code:api-key-sonnet",
                "codex:api-key",
            }, record
