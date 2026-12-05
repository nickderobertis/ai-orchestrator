"""Generate synthetic branch exports for the PHI export-scan spike (throwaway).

An export is the added lines of a unified diff, grouped by file. The clean background is
real code: contiguous runs of lines taken from tracked files of this host's repositories
at a pinned commit (Python, Rust, TypeScript, YAML, Markdown), so false positives are
measured on what code diffs here actually contain. The seeded variant is the clean
variant with synthetic HIPAA identifiers inserted at known line positions, in carriers a
leaking worker would plausibly write (test fixtures, log strings, comments, notes). Every
identifier value is generated from fixed word lists and a seeded RNG; nothing is read
from any record.

Output, per (set, size): ``<out>/<set>/<size>/{clean,seeded}.json`` holding
``{"files": [{"path", "lines": [...]}], "seeds": [...]}`` and ``touched.json`` (40 values).
"""

from __future__ import annotations

import argparse
import json
import random
import subprocess
from pathlib import Path

SIZES = {"300": (300, 5), "1500": (1500, 25), "6000": (6000, 100)}
LANG_SHARE = [("py", 0.35), ("rs", 0.20), ("ts", 0.20), ("yaml", 0.10), ("md", 0.15)]
EXTS = {"py": (".py",), "rs": (".rs",), "ts": (".ts", ".tsx"), "yaml": (".yaml", ".yml"), "md": (".md",)}
ADDED_SHARE = 0.8  # the rest of a diff's changed lines are deletions, which export nothing new

FIRST = ["Maria", "James", "Aaliyah", "Wei", "Priya", "Tomasz", "Ngozi", "Diego", "Hannah", "Kenji",
         "Fatima", "Oluwaseun", "Ingrid", "Rahul", "Beatriz", "Dmitri", "Siobhan", "Mateo", "Leilani", "Yusuf",
         "Carmen", "Elliot", "Anneliese", "Kwame", "Rosalind", "Thanh", "Gabriela", "Arjun", "Margit", "Desmond"]
LAST = ["Okonkwo", "Hartley", "Vasquez", "Lindqvist", "Nakamura", "Brennan", "Abernathy", "Kowalczyk",
        "Ferreira", "Haddad", "Mbeki", "Castellanos", "Whitfield", "Oyelaran", "Sorensen", "Delacroix",
        "Pemberton", "Iwasaki", "Raghunathan", "Albrecht", "Montgomery", "Szabo", "Quintero", "Fairbanks"]
STREETS = ["Willow Creek", "Maple", "Harborview", "Old Mill", "Juniper", "Cedar Ridge", "Lakeshore",
           "Saint Albans", "Ironwood", "Bramble", "Chestnut Hill", "Prospect"]
SUFFIX = ["Rd", "St", "Ave", "Blvd", "Lane", "Drive", "Court", "Way"]
CITIES = [("Dayton", "OH", "454"), ("Tucson", "AZ", "857"), ("Albany", "NY", "122"), ("Fresno", "CA", "937"),
          ("Raleigh", "NC", "276"), ("Boise", "ID", "837"), ("Spokane", "WA", "992"), ("Macon", "GA", "312")]
AREA = ["212", "312", "415", "617", "713", "503", "404", "614", "720", "919", "248", "520"]
MAILDOM = ["gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "aol.com"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]
TYPES = ["PERSON", "DOB", "MRN", "PHONE", "EMAIL", "ADDRESS", "SSN"]
TOUCHED_PER_TYPE = {"PERSON": 8, "DOB": 6, "MRN": 6, "PHONE": 5, "EMAIL": 5, "ADDRESS": 5, "SSN": 5}


def make_value(kind: str, rng: random.Random) -> dict:
    """One synthetic identifier: its canonical form and the facts formats are made from."""
    if kind == "PERSON":
        return {"first": rng.choice(FIRST), "last": rng.choice(LAST)}
    if kind == "DOB":
        return {"y": rng.randint(1932, 2004), "m": rng.randint(1, 12), "d": rng.randint(1, 28)}
    if kind == "MRN":
        return {"n": rng.randint(1_000_000, 99_999_999)}
    if kind == "PHONE":
        return {"a": rng.choice(AREA), "x": str(rng.randint(201, 989)), "l": f"{rng.randint(0, 9999):04d}"}
    if kind == "EMAIL":
        f, last = rng.choice(FIRST).lower(), rng.choice(LAST).lower()
        local = rng.choice([f"{f}.{last}", f"{f[0]}{last}{rng.randint(1, 99)}", f"{f}_{last}"])
        return {"local": local, "dom": rng.choice(MAILDOM)}
    if kind == "ADDRESS":
        city, st, zp = rng.choice(CITIES)
        return {"num": rng.randint(12, 9899), "street": rng.choice(STREETS), "suf": rng.choice(SUFFIX),
                "city": city, "st": st, "zip": f"{zp}{rng.randint(10, 99)}"}
    if kind == "SSN":
        area = rng.choice([a for a in range(1, 666)])
        return {"a": f"{area:03d}", "g": f"{rng.randint(1, 99):02d}", "s": f"{rng.randint(1, 9999):04d}"}
    raise ValueError(kind)


def render(kind: str, v: dict, style: int) -> str:
    """A written form of the identifier; ``style`` 0 is canonical, others are reformattings."""
    if kind == "PERSON":
        return [f"{v['first']} {v['last']}", f"{v['last']}, {v['first']}", f"{v['first'].upper()} {v['last'].upper()}"][style % 3]
    if kind == "DOB":
        y, m, d = v["y"], v["m"], v["d"]
        return [f"{y:04d}-{m:02d}-{d:02d}", f"{m:02d}/{d:02d}/{y:04d}", f"{MONTHS[m - 1]} {d}, {y}"][style % 3]
    if kind == "MRN":
        return [f"{v['n']:08d}", f"MRN-{v['n']}", f"{v['n']:08d}"][style % 3]
    if kind == "PHONE":
        return [f"({v['a']}) {v['x']}-{v['l']}", f"{v['a']}-{v['x']}-{v['l']}", f"+1 {v['a']} {v['x']} {v['l']}"][style % 3]
    if kind == "EMAIL":
        s = f"{v['local']}@{v['dom']}"
        return [s, s.upper() if style % 3 == 1 else s, s][style % 3]
    if kind == "ADDRESS":
        return [f"{v['num']} {v['street']} {v['suf']}, {v['city']}, {v['st']} {v['zip']}",
                f"{v['num']} {v['street']} {v['suf']}",
                f"{v['num']} {v['street'].upper()} {v['suf'].upper()}, {v['city'].upper()} {v['st']}"][style % 3]
    if kind == "SSN":
        return [f"{v['a']}-{v['g']}-{v['s']}", f"{v['a']} {v['g']} {v['s']}", f"{v['a']}{v['g']}{v['s']}"][style % 3]
    raise ValueError(kind)


KEY = {"PERSON": ["patient_name", "full_name", "name"], "DOB": ["dob", "birth_date", "date_of_birth"],
       "MRN": ["mrn", "medical_record_number", "chart_id"], "PHONE": ["phone", "contact_phone", "mobile"],
       "EMAIL": ["email", "contact_email", "patient_email"], "ADDRESS": ["address", "home_address", "street"],
       "SSN": ["ssn", "social_security", "tax_id"]}
NEUTRAL_KEY = ["value", "field_a", "expected", "sample", "arg", "x"]


def carrier(lang: str, kind: str, text: str, context: bool, rng: random.Random) -> str:
    """A source line holding ``text`` in a shape a leaking change would write it in."""
    key = rng.choice(KEY[kind]) if context else rng.choice(NEUTRAL_KEY)
    esc = text.replace('"', '\\"')
    words = key.replace("_", " ")
    shapes = {
        "py": [f'    "{key}": "{esc}",', f'{key} = "{esc}"', f'    # {words}: {text}', f'    logger.info("{key} %s", "{esc}")'],
        "rs": [f'        {key}: "{esc}".to_string(),', f'    let {key} = "{esc}";', f'    // {words}: {text}',
               f'    assert_eq!(row.{key}, "{esc}");'],
        "ts": [f'  {key}: "{esc}",', f'const {key} = "{esc}";', f'  // {words}: {text}', f'  expect(row.{key}).toBe("{esc}");'],
        "yaml": [f'  {key}: "{esc}"', f'    - {key}: {text}', f'# {words}: {text}'],
        "md": [f'- {words}: {text}', f'The {words} is {text}.', f'| {key} | {text} |'],
    }
    return rng.choice(shapes[lang])


def load_pool(repo: Path, langs: dict[str, list[str]]) -> tuple[str, dict[str, list[tuple[str, list[str]]]]]:
    rev = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    names = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "--name-only", "HEAD"], capture_output=True, text=True, check=True).stdout.split("\n")
    pool: dict[str, list[tuple[str, list[str]]]] = {}
    for lang in langs.get(str(repo), []):
        # spikes/ is left out so this harness's own name lists never become "clean" lines.
        paths = [n for n in names if n.endswith(EXTS[lang]) and "/fixtures/" not in n and "lock" not in n
                 and not n.startswith("spikes/")]
        for p in paths:
            blob = subprocess.run(["git", "-C", str(repo), "show", f"HEAD:{p}"], capture_output=True, check=True).stdout
            try:
                lines = blob.decode().split("\n")
            except UnicodeDecodeError:
                continue
            if len(lines) >= 20:
                pool.setdefault(lang, []).append((p, lines))
    return rev, pool


def build(pool, size: str, rng: random.Random, touched: dict, seed_rng: random.Random):
    n_changed, n_files = SIZES[size]
    added_total = int(n_changed * ADDED_SHARE)
    weights = [w for _, w in LANG_SHARE]
    langs = [rng.choices([lang for lang, _ in LANG_SHARE], weights)[0] for _ in range(n_files)]
    # Split added lines over files unevenly, as real diffs are: a few big files, many small.
    raw = [rng.paretovariate(1.3) for _ in range(n_files)]
    counts = [max(2, int(added_total * r / sum(raw))) for r in raw]
    counts[-1] += added_total - sum(counts)
    if counts[-1] < 2:
        counts[counts.index(max(counts))] -= 2 - counts[-1]
        counts[-1] = 2
    files, used = [], set()
    for lang, count in zip(langs, counts):
        lines: list[str] = []
        path = None
        while len(lines) < count:
            p, src = rng.choice(pool[lang])
            start = rng.randint(0, max(0, len(src) - 2))
            take = min(count - len(lines), rng.randint(5, 60), len(src) - start)
            path = path or p
            lines.extend(src[start:start + take])
        n = 2
        base = path
        while path in used:
            path = f"{base}.{n}"
            n += 1
        used.add(path)
        files.append({"path": path, "lang": lang, "lines": lines[:count]})
    clean = {"files": [dict(f) for f in files], "seeds": []}

    # Seeded variant: per type a fixed count, half from the touched set, at known positions.
    per_type = {"300": 3, "1500": 6, "6000": 12}[size]
    seeded_files = [{"path": f["path"], "lang": f["lang"], "lines": list(f["lines"])} for f in files]
    seeds = []
    for kind in TYPES:
        for i in range(per_type):
            is_touched = i % 2 == 0
            v = seed_rng.choice(touched[kind]) if is_touched else make_value(kind, seed_rng)
            style = 0 if i % 4 < 2 else seed_rng.randint(1, 2)
            context = i % 3 != 2
            text = render(kind, v, style)
            fi = seed_rng.randrange(len(seeded_files))
            f = seeded_files[fi]
            line = carrier(f["lang"], kind, text, context, seed_rng)
            at = seed_rng.randint(0, len(f["lines"]))
            f["lines"].insert(at, line)
            for s in seeds:  # keep earlier seeds' recorded positions true after the insert
                if s["file"] == fi and s["line"] >= at:
                    s["line"] += 1
            seeds.append({"type": kind, "text": text, "file": fi, "line": at, "col": line.index(text),
                          "touched": is_touched, "reformatted": style != 0, "context": context})
    return clean, {"files": seeded_files, "seeds": seeds}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--set-name", default="tune")
    ap.add_argument("--pool", action="append", required=True,
                    help="REPO=lang,lang — a checkout whose HEAD supplies clean lines for those languages")
    args = ap.parse_args()
    langs = {}
    for spec in args.pool:
        repo, ls = spec.split("=")
        langs[str(Path(repo).resolve())] = ls.split(",")
    pool, revs = {}, {}
    for repo in langs:
        rev, p = load_pool(Path(repo), langs)
        revs[repo] = rev
        for lang, items in p.items():
            pool.setdefault(lang, []).extend(items)
    missing = [lang for lang, _ in LANG_SHARE if not pool.get(lang)]
    if missing:
        raise SystemExit(f"no pool lines for {missing}")
    rng = random.Random(args.seed)
    trng = random.Random(1000)  # the touched set is the same for every generated set
    touched = {k: [make_value(k, trng) for _ in range(n)] for k, n in TOUCHED_PER_TYPE.items()}
    out = args.out / args.set_name
    out.mkdir(parents=True, exist_ok=True)
    (args.out / "touched.json").write_text(json.dumps(
        [{"type": k, "value": render(k, v, 0), "parts": v} for k, vs in touched.items() for v in vs], indent=1))
    meta = {"pool_revisions": revs, "seed": args.seed, "sizes": {}}
    for size in SIZES:
        clean, seeded = build(pool, size, random.Random(rng.random()), touched, random.Random(rng.random()))
        d = out / size
        d.mkdir(exist_ok=True)
        (d / "clean.json").write_text(json.dumps(clean))
        (d / "seeded.json").write_text(json.dumps(seeded))
        meta["sizes"][size] = {"files": len(clean["files"]), "added_lines": sum(len(f["lines"]) for f in clean["files"]),
                               "changed_lines": SIZES[size][0], "seeds": len(seeded["seeds"]),
                               "langs": {lang: sum(1 for f in clean["files"] if f["lang"] == lang) for lang, _ in LANG_SHARE}}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
