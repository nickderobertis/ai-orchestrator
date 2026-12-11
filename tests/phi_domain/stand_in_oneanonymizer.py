"""A stand-in for the `oneanonymizer` CLI, at its own boundary: anonymizer-core's contract.

`oneanonymizer` is not installed on this host until its first release is adopted, so the
`phi` domain's `deidentify` export check is proven against this. It is put on `PATH` as an
executable wrapper (`write_stand_in`), and does what a journey needs to read back:

* **It records every call** — argv, working directory, `ONEANONYMIZER_PLUGINS_DATA_DIR`,
  and the text of every file the call names (the workflow, the scanned paths, the `--json`
  content, the known values, the ignore file and each `privateterms.levels` declaration) —
  one JSON line apiece to the file `STAND_IN_ONEANONYMIZER_RECORD` names.
* **It validates every `--workflow`** against anonymizer-core's step-graph schema:
  `schema_version` 1, `steps` mapping ids to `uses` with optional `with`, `needs` and
  `policy`, every `needs` id declared, no cycle, no other key. Any other shape — a
  `sequence:` workflow among them — exits 2, as the real CLI's error exit does.
* **It flags marker values.** A scanned string holding any value of the JSON list
  `STAND_IN_ONEANONYMIZER_MARKERS`, any known value, or any blocking term or pattern of a
  `privateterms.levels` declaration is a finding: exit 1, the findings in the requested
  format. `--emit values` prints each finding's value on its own line, and the values of
  `STAND_IN_ONEANONYMIZER_TOUCHED` found in the input are findings for that purpose,
  which is how a journey scripts the values a session "touched".
* ``STAND_IN_ONEANONYMIZER_REJECT`` set to ``1`` makes every scan a finding: the stand-in
  changed in place to one that rejects the content.
* ``STAND_IN_ONEANONYMIZER_ERROR_ON`` naming a workflow's file name makes every scan with
  that workflow exit 2, as a plugin that fails to load does.

It writes nothing anywhere but the record, and reaches no network.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

import yaml

# llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] anonymizer-core's workflow schema, CLI options and private-terms declaration shape are restated here because no oneanonymizer release exists yet to read them from or reconcile against: the host installs none until its first release is adopted, when a journey over the real CLI replaces this stand-in. Until then the task's own statement of the contract is the one source these copy.  # noqa: E501 - a directive is one line
#: The keys a step may carry, by anonymizer-core's step-graph schema.
STEP_KEYS = frozenset({"uses", "with", "needs", "policy"})

#: Global options that take a value, by anonymizer-core's CLI.
GLOBAL_VALUED = frozenset(
    {
        "--ignores-path",
        "--plugins-paths",
        "--plugins-timeout-secs",
        "--plugins-data-dir",
        "--privateterms-fallback-dir",
        "--privateterms-levels",
    }
)

#: `scan` options that take a value.
SCAN_VALUED = frozenset(
    {
        "--workflow",
        "--git-diff",
        "--json",
        "--known-values",
        "--replacement-map",
        "--format",
        "--emit",
    }
)


@dataclass
class ScanOptions:
    """What one `scan` call asked for: its valued options and the paths it names."""

    valued: dict[str, str] = field(default_factory=dict)
    paths: list[str] = field(default_factory=list)


@dataclass
class Inputs:
    """The text of every file one call named, each kept only when the call named it."""

    workflow: str | None = None
    json: str | None = None
    paths: dict[str, str] | None = None
    known_values: str | None = None
    ignores: str | None = None
    privateterms_levels: list[str] | None = None


@dataclass
class CallRecord:
    """One call as a journey reads it back: one JSON line of the record file."""

    argv: list[str]
    cwd: str
    plugins_data_dir: str | None
    inputs: Inputs = field(default_factory=Inputs)
    findings: int | None = None
    error: str | None = None
    status: int = 2

    def line(self) -> str:
        """The record as one JSON line, omitting what the call never reached."""
        record = {
            key: value
            for key, value in asdict(self).items()
            if value is not None or key == "plugins_data_dir"
        }
        record["inputs"] = {
            key: value for key, value in asdict(self.inputs).items() if value is not None
        }
        return json.dumps(record) + "\n"


@dataclass(frozen=True)
class Finding:
    """One value a scan flagged, and the rule that flagged it."""

    value: str
    rule: Literal["stand-in", "privateterms", "rejected"]


class Usage(Exception):
    """A call the real CLI would refuse with its error exit."""


def workflow_problem(document: object) -> str | None:
    """Why a workflow is not anonymizer-core's step-graph shape, or None when it is."""
    if not isinstance(document, dict):
        return "a workflow is a mapping"
    if set(document) != {"schema_version", "steps"}:
        return f"a workflow has exactly schema_version and steps, not {sorted(document)}"
    if document["schema_version"] != 1:
        return "schema_version must be 1"
    steps = document["steps"]
    if not isinstance(steps, dict) or not steps:
        return "steps maps step ids to steps"
    for step_id, step in steps.items():
        if not isinstance(step, dict) or "uses" not in step or not isinstance(step["uses"], str):
            return f"step {step_id} needs a uses string"
        if set(step) - STEP_KEYS:
            return f"step {step_id} carries {sorted(set(step) - STEP_KEYS)}"
        needs = step.get("needs", [])
        if not isinstance(needs, list) or any(need not in steps for need in needs):
            return f"step {step_id} needs an undeclared step"
    visiting: set[str] = set()
    done: set[str] = set()

    def cyclic(step_id: str) -> bool:
        if step_id in done:
            return False
        if step_id in visiting:
            return True
        visiting.add(step_id)
        if any(cyclic(need) for need in steps[step_id].get("needs", [])):
            return True
        visiting.discard(step_id)
        done.add(step_id)
        return False

    if any(cyclic(step_id) for step_id in steps):
        return "the steps' needs form a cycle"
    return None


def read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError as error:
        raise Usage(f"cannot read {path}: {error}") from error


def strings(value: object) -> list[str]:
    match value:
        case str():
            return [value]
        case dict():
            return [text for item in value.values() for text in strings(item)]
        case list():
            return [text for item in value for text in strings(item)]
        case _:
            return []


def blocking(declarations: list[str]) -> tuple[list[str], list[str]]:
    """The blocking terms and patterns of every `privateterms.levels` declaration."""
    terms: list[str] = []
    patterns: list[str] = []
    for text in declarations:
        document = yaml.safe_load(text) or {}
        if not isinstance(document, dict):
            raise Usage("a privateterms declaration is a mapping")
        for entry in document.get("terms") or []:
            terms.append(entry if isinstance(entry, str) else str(entry.get("value", "")))
        for entry in document.get("patterns") or []:
            patterns.append(entry if isinstance(entry, str) else str(entry.get("pattern", "")))
    return [term for term in terms if term], [pattern for pattern in patterns if pattern]


# llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate]


def scan(options: ScanOptions, record: CallRecord) -> int:
    workflow = options.valued.get("--workflow")
    if workflow is None:
        raise Usage("scan needs --workflow here")
    workflow_text = read_text(workflow)
    record.inputs.workflow = workflow_text
    problem = workflow_problem(yaml.safe_load(workflow_text))
    if problem is not None:
        raise Usage(f"invalid workflow {workflow}: {problem}")
    if os.environ.get("STAND_IN_ONEANONYMIZER_ERROR_ON") == Path(workflow).name:
        raise Usage(f"a plugin of {workflow} failed to load")
    scanned: list[str] = []
    if "--json" in options.valued:
        text = read_text(options.valued["--json"])
        record.inputs.json = text
        scanned.extend(strings(json.loads(text)))
    for path in options.paths:
        text = read_text(path)
        record.inputs.paths = {**(record.inputs.paths or {}), path: text}
        scanned.append(text)
    known: list[str] = []
    if "--known-values" in options.valued:
        text = read_text(options.valued["--known-values"])
        record.inputs.known_values = text
        known = [line for line in text.splitlines() if line]
    terms, patterns = blocking(record.inputs.privateterms_levels or [])
    markers = json.loads(os.environ.get("STAND_IN_ONEANONYMIZER_MARKERS") or "[]")
    touched = json.loads(os.environ.get("STAND_IN_ONEANONYMIZER_TOUCHED") or "[]")
    findings: list[Finding] = []
    for text in scanned:
        for value in [*markers, *known, *terms, *touched]:
            if value and value in text:
                findings.append(Finding(value, "stand-in"))
        for pattern in patterns:
            findings.extend(
                Finding(match.group(0), "privateterms") for match in re.finditer(pattern, text)
            )
    if os.environ.get("STAND_IN_ONEANONYMIZER_REJECT") == "1":
        findings.append(Finding("", "rejected"))
    record.findings = len(findings)
    if options.valued.get("--emit") == "values":
        for value in dict.fromkeys(finding.value for finding in findings if finding.value):
            print(value)
    elif options.valued.get("--format") == "json":
        print(json.dumps({"findings": len(findings)}))
    else:
        print(f"{len(findings)} finding(s)")
    return 1 if findings else 0


def scan_options(arguments: list[str]) -> ScanOptions:
    """Parse `scan`'s own arguments as the real CLI does, refusing what it refuses."""
    options = ScanOptions()
    rest = iter(arguments)
    for word in rest:
        if word in SCAN_VALUED:
            value = next(rest, None)
            if value is None:
                raise Usage(f"{word} needs a value")
            options.valued[word] = value
        elif word.startswith("-"):
            raise Usage(f"unexpected argument {word}")
        else:
            options.paths.append(word)
    return options


def main(argv: list[str]) -> int:
    record = CallRecord(
        argv=argv,
        cwd=os.getcwd(),
        plugins_data_dir=os.environ.get("ONEANONYMIZER_PLUGINS_DATA_DIR"),
    )
    status = 2
    try:
        words = list(argv)
        globals_: dict[str, str] = {}
        while words and words[0] in GLOBAL_VALUED:
            if len(words) < 2:
                raise Usage(f"{words[0]} needs a value")
            globals_[words[0]] = words[1]
            words = words[2:]
        if "--ignores-path" in globals_:
            record.inputs.ignores = read_text(globals_["--ignores-path"])
        if "--privateterms-levels" in globals_:
            record.inputs.privateterms_levels = [
                read_text(path) for path in globals_["--privateterms-levels"].split(":")
            ]
        match words:
            case ["workflow", "validate", path]:
                problem = workflow_problem(yaml.safe_load(read_text(path)))
                if problem is not None:
                    raise Usage(problem)
                status = 0
            case ["scan", *arguments]:
                status = scan(scan_options(arguments), record)
            case _:
                raise Usage(f"unsupported call {words}")
    except Usage as error:
        print(f"oneanonymizer: {error}", file=sys.stderr)
        record.error = str(error)
        status = 2
    record.status = status
    if log := os.environ.get("STAND_IN_ONEANONYMIZER_RECORD"):
        with open(log, "a", encoding="utf-8") as stream:
            stream.write(record.line())
    return status


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
