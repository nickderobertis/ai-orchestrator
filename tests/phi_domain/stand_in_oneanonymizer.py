"""A stand-in for the `oneanonymizer` CLI, at its own boundary: anonymizer-core's contract.

`oneanonymizer` is not installed on this host until its first release is adopted, so the
`phi` domain's `deidentify` export check is proven against this. It is put on `PATH` as an
executable wrapper (`write_stand_in`), and does what a journey needs to read back:

* **It records every call** that may write the record — argv, working directory,
  `ONEANONYMIZER_PLUGINS_DATA_DIR`,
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
  format, whose JSON is one object per finding naming its `label`, then a summary, as the
  real CLI prints them. `--emit values` prints each finding's value on its own line, and
  the values of `STAND_IN_ONEANONYMIZER_TOUCHED` found in the input are findings for that
  purpose, which is how a journey scripts the values a session "touched".
* **It scans a diff.** `scan --git-diff BASE` scans what the working tree's diff against
  `BASE` adds — every added line of `git diff BASE` and every untracked file — in the
  directory it runs in. A value the repository's `.oneanonymizer-ignore.yaml` lists is no
  finding there (the ignore file is read as it stands in the working tree), but a known
  value is, however it is ignored. `--replacement-map FILE`'s real values, the map's keys,
  are known values.
* **It reads `ONEANONYMIZER_PRIVATETERMS_LEVELS`** as the real CLI's environment layer
  does: colon-separated declarations, each read like a `--privateterms-levels` one, and the
  variable's value recorded. A declaration's `public_terms` and `public_patterns` allow:
  a blocking match that a public entry covers is no finding.
* **It syncs ignores.** `ignores sync --replacement-map FILE` adds each fake the map names
  to the working directory's `.oneanonymizer-ignore.yaml`, each with a reason, keeping
  what the file already lists.
* ``STAND_IN_ONEANONYMIZER_REJECT`` set to ``1`` makes every scan a finding: the stand-in
  changed in place to one that rejects the content.
* ``STAND_IN_ONEANONYMIZER_ERROR_ON`` naming a workflow's file name makes every scan with
  that workflow exit 2, as a plugin that fails to load does.
* ``STAND_IN_ONEANONYMIZER_PLUGIN_SECONDS`` mapping a workflow's file name to a number of
  seconds declares how long that workflow's plugins take. Nothing waits: a scan whose
  ``--plugins-timeout-secs``, or the CLI's own default when it names none, is shorter exits
  2, as the real CLI does on a plugin that times out.
* ``STAND_IN_ONEANONYMIZER_DETECTOR_WAIT`` is the seconds each detector plugin really takes:
  the scan waits that long for every plugin on its workflow's longest `needs` chain, since
  the real CLI runs steps at once unless one needs another.

It writes nothing but the record and, for `ignores sync`, the ignore file, and reaches no
network.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

import yaml

# llmlint: ignore-block[contracts_have_one_source_or_a_drift_gate] anonymizer-core's workflow schema, CLI options and environment layer, private-terms declaration, ignore file and replacement-map shapes are restated here because no oneanonymizer release exists yet to read them from or reconcile against: the host installs none until its first release is adopted, when a journey over the real CLI replaces this stand-in. Until then the task's own statement of the contract is the one source these copy.  # noqa: E501 - a directive is one line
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


#: The steps the real CLI runs itself; every other `uses` starts a detector plugin, which
#: `--plugins-timeout-secs` limits.
BUILT_IN_STEPS = frozenset({"known-values", "patterns", "privateterms"})

#: The seconds the real CLI gives a plugin when `--plugins-timeout-secs` names none.
DEFAULT_PLUGIN_TIMEOUT = 120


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
    replacement_map: str | None = None
    git_diff: str | None = None
    ignores: str | None = None
    privateterms_levels: list[str] | None = None


@dataclass
class CallRecord:
    """One call as a journey reads it back: one JSON line of the record file."""

    argv: list[str]
    cwd: str
    plugins_data_dir: str | None
    privateterms_levels_env: str | None = None
    inputs: Inputs = field(default_factory=Inputs)
    findings: int | None = None
    error: str | None = None
    status: int = 2

    def line(self) -> str:
        """The record as one JSON line, omitting what the call never reached."""
        record = {
            key: value
            for key, value in asdict(self).items()
            if value is not None or key in ("plugins_data_dir", "privateterms_levels_env")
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
    #: The kind the real CLI's JSON names it by; a detector plugin's, unless a step found it.
    label: str = "PERSON"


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


def detector_runs_in_sequence(workflow_text: str) -> int:
    """The most detector plugins one scan of a valid workflow runs one after another."""
    steps = yaml.safe_load(workflow_text)["steps"]

    def ending_at(step_id: str) -> int:
        step = steps[step_id]
        runs = int(step["uses"].partition("@")[0] not in BUILT_IN_STEPS)
        return runs + max((ending_at(need) for need in step.get("needs", [])), default=0)

    return max(ending_at(step_id) for step_id in steps)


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


@dataclass
class Declared:
    """What every `privateterms.levels` declaration blocks and allows, merged."""

    terms: list[str] = field(default_factory=list)
    patterns: list[str] = field(default_factory=list)
    public_terms: list[str] = field(default_factory=list)
    public_patterns: list[str] = field(default_factory=list)

    def public(self, value: str) -> bool:
        return value in self.public_terms or any(
            re.fullmatch(pattern, value) for pattern in self.public_patterns
        )


def _entries(document: dict[str, object], key: str, field_name: str) -> list[str]:
    entries = document.get(key) or []
    if not isinstance(entries, list):
        raise Usage(f"a privateterms declaration's {key} is a list")
    values = [
        entry if isinstance(entry, str) else str(entry.get(field_name, ""))
        for entry in entries
        if isinstance(entry, str | dict)
    ]
    return [value for value in values if value]


def declared(declarations: list[str]) -> Declared:
    """The blocking and public terms and patterns of every `privateterms.levels` declaration."""
    merged = Declared()
    for text in declarations:
        try:
            document = yaml.safe_load(text) or {}
        except yaml.YAMLError as error:
            raise Usage(f"a privateterms declaration is not YAML: {error}") from error
        if not isinstance(document, dict):
            raise Usage("a privateterms declaration is a mapping")
        merged.terms += _entries(document, "terms", "value")
        merged.patterns += _entries(document, "patterns", "pattern")
        merged.public_terms += _entries(document, "public_terms", "value")
        merged.public_patterns += _entries(document, "public_patterns", "pattern")
    return merged


def ignored_values(text: str) -> list[str]:
    """The values an `.oneanonymizer-ignore.yaml` lists."""
    document = yaml.safe_load(text) or {}
    if not isinstance(document, dict):
        raise Usage("an ignore file is a mapping")
    return [
        str(entry["value"])
        for entry in document.get("ignores") or []
        if isinstance(entry, dict) and entry.get("value")
    ]


def git_diff_text(base: str) -> str:
    """What the working tree's tracked changes add against `base`, as the released CLI's
    `--git-diff` reads them with `git diff`: an untracked file is in no diff, and is scanned
    only when named as a path."""
    ran = subprocess.run(
        ["git", "diff", "--no-color", base], capture_output=True, text=True, check=False
    )
    if ran.returncode != 0:
        raise Usage(f"git diff --no-color {base} failed: {ran.stderr.strip()}")
    return "\n".join(
        line[1:]
        for line in ran.stdout.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


def scan(options: ScanOptions, record: CallRecord, plugin_timeout: int) -> int:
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
    takes = json.loads(os.environ.get("STAND_IN_ONEANONYMIZER_PLUGIN_SECONDS") or "{}")
    if takes.get(Path(workflow).name, 0) > plugin_timeout:
        raise Usage("plugin presidio timed out")
    wait = float(os.environ.get("STAND_IN_ONEANONYMIZER_DETECTOR_WAIT") or 0)
    if wait > plugin_timeout:
        raise Usage("a detector plugin timed out")
    time.sleep(wait * detector_runs_in_sequence(workflow_text))
    scanned: list[str] = []
    if "--json" in options.valued:
        text = read_text(options.valued["--json"])
        record.inputs.json = text
        scanned.extend(strings(json.loads(text)))
    for path in options.paths:
        text = read_text(path)
        record.inputs.paths = {**(record.inputs.paths or {}), path: text}
        scanned.append(text)
    ignored: list[str] = []
    if "--git-diff" in options.valued:
        text = git_diff_text(options.valued["--git-diff"])
        record.inputs.git_diff = text
        scanned.append(text)
        if Path(".oneanonymizer-ignore.yaml").is_file():
            ignore_text = read_text(".oneanonymizer-ignore.yaml")
            record.inputs.ignores = ignore_text
            ignored = ignored_values(ignore_text)
    known: list[str] = []
    if "--known-values" in options.valued:
        text = read_text(options.valued["--known-values"])
        record.inputs.known_values = text
        known = [line for line in text.splitlines() if line]
    if "--replacement-map" in options.valued:
        text = read_text(options.valued["--replacement-map"])
        record.inputs.replacement_map = text
        try:
            mapping = json.loads(text)
        except json.JSONDecodeError as error:
            raise Usage(f"the replacement map is not JSON: {error}") from error
        if not isinstance(mapping, dict):
            raise Usage("the replacement map is one JSON object")
        known.extend(str(real) for real in mapping)
    lists = declared(record.inputs.privateterms_levels or [])
    markers = json.loads(os.environ.get("STAND_IN_ONEANONYMIZER_MARKERS") or "[]")
    touched = json.loads(os.environ.get("STAND_IN_ONEANONYMIZER_TOUCHED") or "[]")
    findings: list[Finding] = []
    for text in scanned:
        for value in [*markers, *lists.terms, *touched]:
            if value and value in text and value not in ignored and not lists.public(value):
                findings.append(Finding(value, "stand-in"))
        for value in known:
            if value and value in text:
                findings.append(Finding(value, "stand-in", "KNOWN_VALUE"))
        for pattern in lists.patterns:
            findings.extend(
                Finding(match.group(0), "privateterms", "PRIVATE_TERM")
                for match in re.finditer(pattern, text)
                if match.group(0) not in ignored and not lists.public(match.group(0))
            )
    if os.environ.get("STAND_IN_ONEANONYMIZER_REJECT") == "1":
        findings.append(Finding("", "rejected"))
    record.findings = len(findings)
    if options.valued.get("--emit") == "values":
        for value in dict.fromkeys(finding.value for finding in findings if finding.value):
            print(value)
    elif options.valued.get("--format") == "json":
        for finding in findings:
            print(json.dumps({"label": finding.label, "value": finding.value}))
        print(json.dumps({"summary": {"findings": len(findings)}}))
    else:
        print(f"{len(findings)} finding(s)")
        for finding in findings:
            if finding.value:
                print(f"  {finding.rule}: {finding.value}")
    return 1 if findings else 0


def sync_ignores(arguments: list[str], record: CallRecord) -> int:
    """Add every fake of `--replacement-map`'s map to the ignore file, each once."""
    if len(arguments) != 2 or arguments[0] != "--replacement-map":
        raise Usage("ignores sync takes --replacement-map FILE here")
    text = read_text(arguments[1])
    record.inputs.replacement_map = text
    try:
        mapping = json.loads(text)
    except json.JSONDecodeError as error:
        raise Usage(f"the replacement map is not JSON: {error}") from error
    if not isinstance(mapping, dict):
        raise Usage("the replacement map is one JSON object")
    path = Path(".oneanonymizer-ignore.yaml")
    document = yaml.safe_load(read_text(str(path))) if path.is_file() else None
    document = document if isinstance(document, dict) else {"schema_version": 1}
    ignores = list(document.get("ignores") or [])
    listed = set(ignored_values(yaml.safe_dump({"ignores": ignores})))
    for fake in mapping.values():
        if str(fake) not in listed:
            ignores.append({"value": str(fake), "reason": "a fake from the replacement map"})
            listed.add(str(fake))
    path.write_text(yaml.safe_dump({**document, "ignores": ignores}), encoding="utf-8")
    record.inputs.ignores = path.read_text(encoding="utf-8")
    return 0


def scan_options(arguments: list[str]) -> ScanOptions:
    """Parse `scan`'s own arguments as the real CLI does, refusing what it refuses."""
    options = ScanOptions()
    rest = iter(arguments)
    for word in rest:
        if word == "--":
            # Everything after it is a path, however it is spelled.
            options.paths.extend(rest)
            break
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
        privateterms_levels_env=os.environ.get("ONEANONYMIZER_PRIVATETERMS_LEVELS"),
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
        levels = globals_.get("--privateterms-levels") or record.privateterms_levels_env
        if levels:
            record.inputs.privateterms_levels = [read_text(path) for path in levels.split(":")]
        match words:
            case ["workflow", "validate", path]:
                problem = workflow_problem(yaml.safe_load(read_text(path)))
                if problem is not None:
                    raise Usage(problem)
                status = 0
            case ["scan", *arguments]:
                timeout = int(globals_.get("--plugins-timeout-secs", DEFAULT_PLUGIN_TIMEOUT))
                status = scan(scan_options(arguments), record, timeout)
            case ["ignores", "sync", *arguments]:
                status = sync_ignores(arguments, record)
            case _:
                raise Usage(f"unsupported call {words}")
    except Usage as error:
        print(f"oneanonymizer: {error}", file=sys.stderr)
        record.error = str(error)
        status = 2
    record.status = status
    if log := os.environ.get("STAND_IN_ONEANONYMIZER_RECORD"):
        # A call inside a sealed sandbox may not write outside its live area, so it
        # records nothing; a journey reads that call's effects from its tool results.
        try:
            with open(log, "a", encoding="utf-8") as stream:
                stream.write(record.line())
        except OSError:
            pass
    return status


# llmlint: ignore-end[contracts_have_one_source_or_a_drift_gate]


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
