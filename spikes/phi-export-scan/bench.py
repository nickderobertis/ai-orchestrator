"""PHI export-scan spike: the one command (throwaway; nothing here lands).

    python3 spikes/phi-export-scan/bench.py --work DIR [--reuse-envs] > report.json

1. Generates the synthetic exports twice (``tune`` RNG seed 1, ``holdout`` seed 2) with
   ``generate.py``: 300/1,500/6,000 changed lines over 5/25/100 files, clean and seeded,
   and the 40 touched values.
2. Installs each candidate into its own throwaway environment under ``DIR/envs`` with uv
   and an empty uv cache, timing the install and measuring its size: ``presidio-sm``
   (presidio-analyzer + en_core_web_sm), ``presidio-lg`` (+ en_core_web_lg),
   ``presidio-pattern`` (presidio-analyzer, no model). ``touched`` runs on the standard
   library under the system Python with ``-I`` and installs nothing.
3. Per candidate and size: cold wall clock (a fresh process scanning the clean export once,
   median of 3), its peak RSS (the process's own ``VmHWM``), warm scan time (median of
   in-process repeats 2..5), and — from separate untimed runs — the findings, scored against
   the seeds: recall on the seeded identifiers and false positives on the clean diffs, by
   identifier type and by entity.
4. Scores each Presidio candidate three ways: raw (every entity, every score); under a
   threshold fitted on the ``tune`` set only (per entity the lowest score above every clean
   finding, the entity dropped where none clears) and scored on ``holdout``; and under the
   fixed ``policy.CONFIG_R``, alone and joined with the touched-value match, on both sets.
   ``recommended`` is that last configuration run as one process, timed like the others.

Prints one JSON document on stdout; progress goes to stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import policy  # noqa: E402

HERE = Path(__file__).resolve().parent
SIZES = ["300", "1500", "6000"]
PY = "3.12"
PRESIDIO = "presidio-analyzer==2.2.366"
MODELS = {
    "presidio-sm": "en_core_web_sm @ https://github.com/explosion/spacy-models/releases/download/"
                   "en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl",
    "presidio-lg": "en_core_web_lg @ https://github.com/explosion/spacy-models/releases/download/"
                   "en_core_web_lg-3.8.0/en_core_web_lg-3.8.0-py3-none-any.whl",
    "presidio-pattern": None,
}
CANDIDATES = ["presidio-sm", "presidio-lg", "presidio-pattern", "touched", "recommended"]
PRESIDIO_CANDIDATES = CANDIDATES[:3]
ENTITY_TYPE = {"PERSON": "PERSON", "DATE_TIME": "DOB", "MEDICAL_RECORD_NUMBER": "MRN", "PHONE_NUMBER": "PHONE",
               "EMAIL_ADDRESS": "EMAIL", "US_STREET_ADDRESS": "ADDRESS", "LOCATION": "ADDRESS", "US_SSN": "SSN",
               "PERSON_NAME_CONTEXT": "PERSON"}
# Each loosens policy.CONFIG_R for one identifier type, to price what catching more of it costs.
LOOSENINGS = {
    "PERSON by key context (two capitalized words beside patient/name)": ("PERSON", {"PERSON_NAME_CONTEXT": {"min": 0.4}}),
    "PERSON by spaCy NER": ("PERSON", {"PERSON": {"min": 0.0}}),
    "DOB as any date, no birth word": ("DOB", {"DATE_TIME": {"min": 0.6, "recognizers": ["DateRecognizer", "LongDateRecognizer"]}}),
    "MRN as any 7-10 digit number": ("MRN", {"MEDICAL_RECORD_NUMBER": {"min": 0.05}}),
    "SSN only dashed/spaced or with context (the unloosened rule)": ("SSN", {"US_SSN": {"min": 0.4}}),
    "PHONE by phonenumbers, no context": ("PHONE", {"PHONE_NUMBER": {"min": 0.4}}),
    "ADDRESS by spaCy NER LOCATION": ("ADDRESS", {"LOCATION": {"min": 0.0}}),
}
TYPES = ["PERSON", "DOB", "MRN", "PHONE", "EMAIL", "ADDRESS", "SSN"]


def log(*a) -> None:
    print(*a, file=sys.stderr, flush=True)


def install(work: Path, cand: str, reuse: bool) -> dict:
    env = work / "envs" / cand
    if reuse and (env / "bin" / "python").exists():
        info = json.loads((env / "install.json").read_text())
        return info
    shutil.rmtree(env, ignore_errors=True)
    cache = work / "uv-cache" / cand
    shutil.rmtree(cache, ignore_errors=True)
    e = dict(os.environ, UV_CACHE_DIR=str(cache), UV_PYTHON_DOWNLOADS="never")
    t = time.perf_counter()
    subprocess.run(["uv", "venv", "-q", "--python", PY, str(env)], check=True, env=e)
    pkgs = [PRESIDIO] + ([MODELS[cand]] if MODELS[cand] else [])
    subprocess.run(["uv", "pip", "install", "-q", "--python", str(env / "bin" / "python"), *pkgs], check=True, env=e)
    secs = time.perf_counter() - t
    size = int(subprocess.run(["du", "-sb", str(env)], capture_output=True, text=True).stdout.split()[0])
    freeze = subprocess.run(["uv", "pip", "freeze", "--python", str(env / "bin" / "python")],
                            capture_output=True, text=True, env=e).stdout.split("\n")
    keep = [p for p in freeze if p.split("==")[0].split(" @")[0].lower() in
            ("presidio-analyzer", "spacy", "en-core-web-sm", "en-core-web-lg", "en_core_web_sm", "en_core_web_lg",
             "phonenumbers", "numpy", "thinc")]
    shutil.rmtree(cache, ignore_errors=True)
    info = {"install_seconds": round(secs, 1), "install_bytes": size, "packages": keep, "python": PY}
    (env / "install.json").write_text(json.dumps(info))
    return info


def run(cmd: list[str]) -> tuple[float, int, dict]:
    """Run one scanner process: its wall clock, its own peak RSS in KiB, and parsed report."""
    t = time.perf_counter()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out_chunks = []
    # Read before waiting so a large report cannot fill the pipe and stall the child.
    out = p.stdout.read()
    out_chunks.append(out)
    err = p.stderr.read()
    _, status, _ = os.wait4(p.pid, 0)
    wall = time.perf_counter() - t
    p.returncode = os.waitstatus_to_exitcode(status)
    if p.returncode:
        raise SystemExit(f"{cmd} failed: {err.decode()[-3000:]}")
    report = json.loads(b"".join(out_chunks))
    return wall, report["peak_rss_kib"], report


def scan_cmd(work: Path, cand: str, exports: list[Path], repeat: int, experiments: bool = False) -> list[str]:
    env = "presidio-pattern" if cand == "recommended" else cand
    py = ["python3.12", "-I"] if cand == "touched" else [str(work / "envs" / env / "bin" / "python"), "-I"]
    return [*py, str(HERE / "scan.py"), "--candidate", cand, "--touched", str(work / "exports" / "touched.json"),
            "--repeat", str(repeat), *(["--experiments"] if experiments else []), *map(str, exports)]


def overlaps(f: dict, s: dict) -> bool:
    return f["file"] == s["file"] and f["line"] == s["line"] and f["col"] < s["col"] + len(s["text"]) \
        and s["col"] < f["col"] + f["len"]


keep = policy.keep


def score(clean_findings, seeded_findings, seeds, config=None) -> dict:
    cf = [f for f in clean_findings if keep(f, config)]
    sf = [f for f in seeded_findings if keep(f, config)]
    caught = [any(overlaps(f, s) for f in sf) for s in seeds]
    by_type = {}
    for t in TYPES:
        idx = [i for i, s in enumerate(seeds) if s["type"] == t]
        by_type[t] = {"caught": sum(caught[i] for i in idx), "seeded": len(idx),
                      "fp_clean": sum(1 for f in cf if ENTITY_TYPE.get(f["entity"]) == t)}
    fp_entity: dict[str, int] = {}
    for f in cf:
        fp_entity[f["entity"]] = fp_entity.get(f["entity"], 0) + 1
    split = {}
    for key in ("touched", "context", "reformatted"):
        for val in (True, False):
            idx = [i for i, s in enumerate(seeds) if s[key] == val]
            split[f"{key}={val}"] = f"{sum(caught[i] for i in idx)}/{len(idx)}"
    missed = [{"type": s["type"], "text": s["text"], "touched": s["touched"], "context": s["context"]}
              for s, c in zip(seeds, caught) if not c]
    return {"recall": f"{sum(caught)}/{len(seeds)}", "recall_fraction": round(sum(caught) / len(seeds), 3),
            "fp_clean": len(cf), "fp_clean_files": len({f["file"] for f in cf}), "by_type": by_type,
            "fp_by_entity": fp_entity, "recall_split": split, "missed": missed}


def tune(clean_by_size: dict, seeded_by_size: dict) -> dict:
    """Per entity, the lowest observed score strictly above every clean finding's score."""
    clean = [f for fs in clean_by_size.values() for f in fs]
    seeded = [f for fs in seeded_by_size.values() for f in fs]
    entities = {f["entity"] for f in clean + seeded}
    config = {}
    for e in sorted(entities):
        worst = max((f["score"] for f in clean if f["entity"] == e), default=-1.0)
        above = sorted({f["score"] for f in seeded if f["entity"] == e and f["score"] > worst})
        if above:
            config[e] = {"min": above[0]}
    return config


def union_score(a_clean, a_seeded, b_clean, b_seeded, seeds, a_cfg) -> dict:
    return score([f for f in a_clean if keep(f, a_cfg)] + b_clean, [f for f in a_seeded if keep(f, a_cfg)] + b_seeded, seeds)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--reuse-envs", action="store_true")
    ap.add_argument("--cold-runs", type=int, default=3)
    ap.add_argument("--warm-repeat", type=int, default=5)
    ap.add_argument("--pool", action="append", help="as generate.py; default: this repo, onepipeline, onepipeline-ui")
    args = ap.parse_args()
    work = args.work.resolve()
    root = HERE.parent.parent
    projects = Path.home() / "projects"
    pools = args.pool or [f"{root}=py,yaml,md", f"{projects / 'onepipeline'}=rs", f"{projects / 'onepipeline-ui'}=ts"]
    ex = work / "exports"
    shutil.rmtree(ex, ignore_errors=True)
    meta = {}
    for name, seed in (("tune", 1), ("holdout", 2)):
        out = subprocess.run([sys.executable, str(HERE / "generate.py"), "--out", str(ex), "--seed", str(seed),
                              "--set-name", name, *sum((["--pool", p] for p in pools), [])],
                             capture_output=True, text=True, check=True).stdout
        meta[name] = json.loads(out)
    report = {"host": {"nproc": os.cpu_count(), "machine": os.uname().machine, "kernel": os.uname().release},
              "exports": meta, "install": {}, "timing": {}, "accuracy_raw": {}, "tuned_config": {},
              "accuracy_tuned_holdout": {}, "accuracy_config_r": {}, "config_r_with_touched": {}}
    for cand in CANDIDATES:
        if cand == "touched":
            report["install"][cand] = {"install_seconds": 0, "install_bytes": 0, "packages": ["stdlib only"]}
        elif cand == "recommended":
            report["install"][cand] = {"same_as": "presidio-pattern"}
        else:
            log(f"install {cand}")
            report["install"][cand] = install(work, cand, args.reuse_envs)
    findings: dict = {}
    for cand in CANDIDATES:
        findings[cand] = {"tune": {}, "holdout": {}}
        report["timing"][cand] = {}
        for size in SIZES:
            d = ex / "tune" / size
            log(f"time {cand} {size}")
            colds = [run(scan_cmd(work, cand, [d / "clean.json"], 1)) for _ in range(args.cold_runs)]
            wall, rss, rep = run(scan_cmd(work, cand, [d / "clean.json", d / "seeded.json"], args.warm_repeat))
            warm = [statistics.median(s["seconds"][1:]) for s in rep["scans"]]
            report["timing"][cand][size] = {
                "cold_wall_seconds_median": round(statistics.median(c[0] for c in colds), 3),
                "cold_wall_seconds_all": [round(c[0], 3) for c in colds],
                "cold_load_seconds_median": round(statistics.median(c[2]["load_seconds"] for c in colds), 3),
                "warm_scan_seconds_clean": round(warm[0], 4), "warm_scan_seconds_seeded": round(warm[1], 4),
                "peak_rss_mib_cold": round(max(c[1] for c in colds) / 1024, 1),
                "peak_rss_mib_warm_process": round(rss / 1024, 1)}
            # Findings come from separate untimed runs, which add the name-by-context experiment
            # recognizer to the three Presidio candidates; the timed runs above leave it out.
            for st in ("tune", "holdout"):
                e = ex / st / size
                _, _, arep = run(scan_cmd(work, cand, [e / "clean.json", e / "seeded.json"], 1,
                                          experiments=cand in PRESIDIO_CANDIDATES))
                findings[cand][st][size] = (arep["scans"][0]["findings"], arep["scans"][1]["findings"])
    seeds = {s: {sz: json.loads((ex / s / sz / "seeded.json").read_text())["seeds"] for sz in SIZES}
             for s in ("tune", "holdout")}
    report["config_r"] = policy.CONFIG_R
    for cand in CANDIDATES:
        report["accuracy_raw"][cand] = {st: {sz: score(*findings[cand][st][sz], seeds[st][sz]) for sz in SIZES}
                                        for st in ("tune", "holdout")}
        if cand not in PRESIDIO_CANDIDATES:
            continue
        cfg = tune({sz: findings[cand]["tune"][sz][0] for sz in SIZES}, {sz: findings[cand]["tune"][sz][1] for sz in SIZES})
        report["tuned_config"][cand] = cfg
        report["accuracy_tuned_holdout"][cand] = {
            sz: score(*findings[cand]["holdout"][sz], seeds["holdout"][sz], cfg) for sz in SIZES}
        report["accuracy_config_r"][cand] = {st: {
            sz: score(*findings[cand][st][sz], seeds[st][sz], policy.CONFIG_R) for sz in SIZES} for st in ("tune", "holdout")}
        report["config_r_with_touched"][cand] = {st: {
            sz: union_score(*findings[cand][st][sz], *findings["touched"][st][sz], seeds[st][sz], policy.CONFIG_R)
            for sz in SIZES} for st in ("tune", "holdout")}
    report["loosening"] = {}
    for cand in PRESIDIO_CANDIDATES:
        report["loosening"][cand] = {}
        for label, (typ, extra) in LOOSENINGS.items():
            cfg = {**policy.CONFIG_R, **extra}
            row = {}
            for st in ("tune", "holdout"):
                base = [score(*findings[cand][st][sz], seeds[st][sz], policy.CONFIG_R) for sz in SIZES]
                loose = [score(*findings[cand][st][sz], seeds[st][sz], cfg) for sz in SIZES]
                new_fp = sorted({f["text"] for sz in SIZES for f in findings[cand][st][sz][0]
                                 if keep(f, cfg) and not keep(f, policy.CONFIG_R)})
                row[st] = {"type_recall_before": f"{sum(b['by_type'][typ]['caught'] for b in base)}/"
                                                 f"{sum(b['by_type'][typ]['seeded'] for b in base)}",
                           "type_recall_after": f"{sum(x['by_type'][typ]['caught'] for x in loose)}/"
                                                f"{sum(x['by_type'][typ]['seeded'] for x in loose)}",
                           "clean_fp_added": sum(x["fp_clean"] for x in loose) - sum(b["fp_clean"] for b in base),
                           "clean_fp_samples": new_fp[:8]}
            report["loosening"][cand][label] = row
    # The clean findings themselves, so allow-list candidates can be read rather than guessed.
    report["clean_fp_samples"] = {
        cand: sorted({(f["entity"], f["recognizer"], f["score"], f["text"]) for st in ("tune", "holdout") for sz in SIZES
                      for f in findings[cand][st][sz][0]}, key=lambda x: (-x[2], x[0]))[:40] for cand in CANDIDATES}
    report["clean_fp_samples_config_r"] = {
        cand: sorted({(f["entity"], f["recognizer"], f["score"], f["text"]) for st in ("tune", "holdout") for sz in SIZES
                      for f in findings[cand][st][sz][0] if keep(f, policy.CONFIG_R)}) for cand in PRESIDIO_CANDIDATES}
    (work / "findings.json").write_text(json.dumps(findings))
    json.dump(report, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
