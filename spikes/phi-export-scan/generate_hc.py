"""Generate the detector-comparison exports (throwaway; nothing here lands).

Per data type and size: ``<out>/<type>/<size>/{clean,seeded}.json``, each
``{"files": [{"path", "lang", "lines"}], "seeds": [{"type", "text", "file", "spans": [{"line", "col", "len"}]}]}``.

Data types: ``code`` (the earlier spike's code diffs, real lines from this host's repositories,
with every identifier type of ``healthcare.TYPES`` inserted in string literals and comments),
and the healthcare formats of ``healthcare.FORMATS``: ``yaml`` patient fixtures, ``fhir``
bundles (Patient, Encounter, Observation), ``hl7`` v2 (ADT^A01, ORU^R01), ``ccda`` XML,
``x12`` (837P, 835), ``csv`` extracts, ``lab`` result reports, and ``notes`` (free-text
clinical notes in YAML and JSON fixtures). Sizes are the earlier spike's: 300 / 1,500 / 6,000
changed lines over 5 / 25 / 100 files, 80% of them added lines. ``mixed/1500`` is the
realistic branch export: 1,500 changed lines across 25 files, 40% of files code and the
rest spread over the eight healthcare formats.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # run with -I, which leaves the script's directory off the path
import generate as g  # noqa: E402
import healthcare as h  # noqa: E402

SIZES = g.SIZES
HC_TYPES = list(h.FORMATS)
DATA_TYPES = ["code", *HC_TYPES]

KEY = {**g.KEY, "MEMBER_ID": ["member_id", "memberId", "insurance_member"], "SUBSCRIBER_ID": ["subscriber_id", "subscriber"],
       "INSURANCE_ID": ["policy_number", "insurance_id", "policy_no"], "HPBN": ["mbi", "medicare_id", "beneficiary_id"],
       "DEVICE_SERIAL": ["device_serial", "serial_number", "pacemaker_sn"], "MEDICAL_DETAIL": ["note", "summary", "comment"]}


def code_seed(kind: str, rng: random.Random) -> tuple[str, list[tuple[int, int]]]:
    """An identifier's text for a code carrier and, for a medical detail, the name and date spans inside it."""
    if kind != "MEDICAL_DETAIL":
        v = h.new_value(kind, rng)
        style = 0 if rng.random() < 0.5 else rng.randint(1, 2)
        t = h.text_of(kind, v, style)
        return t, [(0, len(t))]
    name = h.text_of("PERSON", h.new_value("PERSON", rng), rng.choice([0, 1]))
    date = h.text_of("DOB", {"y": rng.randint(2019, 2026), "m": rng.randint(1, 12), "d": rng.randint(1, 28)}, rng.choice([0, 1]))
    dx, med = rng.choice(h.ICD10), rng.choice(h.MEDS)
    form = rng.choice(["{n} seen {d} for {x} ({c})", "{n} started {m} on {d}", "{d}: {n} dx {c}, on {m}"])
    t = form.format(n=name, d=date, x=dx[1].lower(), c=dx[0], m=med[1])
    return t, [(t.index(name), len(name)), (t.index(date), len(date))]


def carrier(lang: str, kind: str, text: str, context: bool, rng: random.Random) -> str:
    key = rng.choice(KEY[kind]) if context else rng.choice(g.NEUTRAL_KEY)
    words = key.replace("_", " ")
    esc = text.replace('"', '\\"')
    shapes = {
        "py": [f'    "{key}": "{esc}",', f'{key} = "{esc}"', f'    # {words}: {text}', f'    logger.info("{key} %s", "{esc}")'],
        "rs": [f'        {key}: "{esc}".to_string(),', f'    let {key} = "{esc}";', f'    // {words}: {text}',
               f'    assert_eq!(row.{key}, "{esc}");'],
        "ts": [f'  {key}: "{esc}",', f'const {key} = "{esc}";', f'  // {words}: {text}', f'  expect(row.{key}).toBe("{esc}");'],
        "yaml": [f'  {key}: "{esc}"', f'    - {key}: {text}', f'# {words}: {text}'],
        "md": [f'- {words}: {text}', f'The {words} is {text}.', f'| {key} | {text} |'],
    }
    return rng.choice(shapes[lang])


def code_file(pool, count: int, rng: random.Random, used: set) -> dict:
    lang = rng.choices([lang for lang, _ in g.LANG_SHARE], [w for _, w in g.LANG_SHARE])[0]
    lines: list[str] = []
    path = None
    while len(lines) < count:
        p, src = rng.choice(pool[lang])
        start = rng.randint(0, max(0, len(src) - 2))
        take = min(count - len(lines), rng.randint(5, 60), len(src) - start)
        path = path or p
        lines.extend(src[start:start + take])
    base, n = path, 2
    while path in used:
        path = f"{base}.{n}"
        n += 1
    used.add(path)
    return {"path": path, "lang": lang, "lines": lines[:count]}


def seed_code(files: list[dict], code_idx: list[int], per_type: int, rng: random.Random) -> tuple[list[dict], list[dict]]:
    """Insert ``per_type`` identifiers of every type into the code files, at recorded positions."""
    seeded = [dict(f, lines=list(f["lines"])) for f in files]
    seeds: list[dict] = []
    for kind in h.TYPES:
        for i in range(per_type):
            text, parts = code_seed(kind, rng)
            context = i % 3 != 2
            fi = rng.choice(code_idx)
            f = seeded[fi]
            line = carrier(f["lang"], kind, text, context, rng)
            at = rng.randint(0, len(f["lines"]))
            f["lines"].insert(at, line)
            for s in seeds:  # keep earlier seeds' recorded positions true after the insert
                if s["file"] == fi:
                    for sp in s["spans"]:
                        if sp["line"] >= at:
                            sp["line"] += 1
            col = line.index(text)  # no generated identifier holds a quote, so escaping never moves it
            seeds.append({"type": kind, "text": text, "file": fi, "context": context,
                          "spans": [{"line": at, "col": col + off, "len": ln} for off, ln in parts]})
    return seeded, seeds


def build(pool, dtype: str, size: str, rng: random.Random) -> tuple[dict, dict]:
    n_changed, n_files = SIZES[size]
    added_total = int(n_changed * g.ADDED_SHARE)
    raw = [rng.paretovariate(1.3) for _ in range(n_files)]
    counts = [max(4, int(added_total * r / sum(raw))) for r in raw]
    counts[counts.index(max(counts))] += added_total - sum(counts)
    if dtype == "mixed":
        types = ["code" if rng.random() < 0.4 else rng.choice(HC_TYPES) for _ in range(n_files)]
    else:
        types = [dtype] * n_files
    clean_files, seeded_files, seeds, used, code_idx = [], [], [], set(), []
    for i, (t, count) in enumerate(zip(types, counts)):
        if t == "code":
            f = code_file(pool, count, rng, used)
            clean_files.append(f)
            seeded_files.append(f)
            code_idx.append(i)
        else:
            c, s = h.build_file(t, count, i, rng.random())
            clean_files.append(c)
            seeded_files.append({k: v for k, v in s.items() if k != "seeds"})
            seeds += [dict(sd, file=i) for sd in s["seeds"]]
    if code_idx:
        per_type = {"300": 3, "1500": 6, "6000": 12}[size] if dtype == "code" else 1
        seeded_code, code_seeds = seed_code(seeded_files, code_idx, per_type, rng)
        seeded_files = seeded_code
        seeds += code_seeds
    return {"files": clean_files, "seeds": []}, {"files": seeded_files, "seeds": seeds}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--pool", action="append", required=True, help="REPO=lang,lang, as generate.py")
    args = ap.parse_args()
    langs = {}
    for spec in args.pool:
        repo, ls = spec.split("=")
        langs[str(Path(repo).resolve())] = ls.split(",")
    pool, revs = {}, {}
    for repo in langs:
        rev, p = g.load_pool(Path(repo), langs)
        revs[repo] = rev
        for lang, items in p.items():
            pool.setdefault(lang, []).extend(items)
    rng = random.Random(args.seed)
    meta = {"pool_revisions": revs, "seed": args.seed, "exports": {}}
    plan = [(t, s) for t in DATA_TYPES for s in SIZES] + [("mixed", "1500")]
    for dtype, size in plan:
        clean, seeded = build(pool, dtype, size, random.Random(rng.random()))
        d = args.out / dtype / size
        d.mkdir(parents=True, exist_ok=True)
        (d / "clean.json").write_text(json.dumps(clean))
        (d / "seeded.json").write_text(json.dumps(seeded))
        counts: dict[str, int] = {}
        for s in seeded["seeds"]:
            counts[s["type"]] = counts.get(s["type"], 0) + 1
        meta["exports"][f"{dtype}/{size}"] = {
            "files": len(clean["files"]), "clean_lines": sum(len(f["lines"]) for f in clean["files"]),
            "seeded_lines": sum(len(f["lines"]) for f in seeded["files"]),
            "clean_chars": sum(len(x) + 1 for f in clean["files"] for x in f["lines"]),
            "file_types": {t: sum(1 for f in clean["files"] if (f["lang"] if f["lang"] in HC_TYPES else "code") == t)
                           for t in DATA_TYPES if any((f["lang"] if f["lang"] in HC_TYPES else "code") == t for f in clean["files"])},
            "seeds": len(seeded["seeds"]), "seeds_by_type": counts}
    (args.out / "meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
