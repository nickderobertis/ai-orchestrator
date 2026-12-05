"""Detector-comparison spike: the one command (throwaway; nothing here lands).

    python3 spikes/phi-export-scan/compare.py --work DIR > report.json
    python3 spikes/phi-export-scan/compare.py --summarize report.json   # the tables the report quotes

1. Generates the exports with ``generate_hc.py`` (every data type at 300 / 1,500 / 6,000 changed
   lines, and ``mixed/1500``, the realistic export of 1,500 changed lines across 25 files).
2. Installs each detector into its own environment under ``DIR/envs`` with uv and an empty
   cache, every request through ``netlog.py`` (a logging proxy) and under ``strace`` so a
   connection that bypasses the proxy is seen too, then downloads what it needs at run time
   the same way: ``presidio`` (presidio-analyzer, Python 3.12; the tldextract suffix list),
   ``philter`` (philter-ucsf with nltk, Python 3.10, which its regular expressions need; the
   nltk tagger), ``stanford`` (torch CPU and transformers, Python 3.12; the
   StanfordAIMI/stanford-deidentifier-base weights).
3. Per data type and size, per detector: a cold run (a fresh process scanning the clean export
   once: wall clock, load, peak RSS; median of 3 on ``mixed/1500``) and a findings run (one
   process over clean then seeded: the seeded scan's in-process time is the warm figure).
4. Per clinical model X: ``presidio+X`` in parallel (both cold processes launched together on
   the clean export: wall clock of the slower, the two peak RSS summed; findings the union),
   ``presidio>X`` in sequence (Presidio, then its findings masked with ``*`` at the same
   offsets, then X on what is left, run end to end; findings the union) and the reverse,
   ``X>presidio``, scored for accuracy only.
5. Scores recall per identifier type on the seeded exports (a seed is caught when a finding
   overlaps it; a medical detail only when its name and its date are both covered) and every
   finding on a clean export as a false positive.
6. Runs each detector once more under ``strace`` with the proxy variables pointing at a closed
   local port, recording every connection the scan attempts.

Prints one JSON document on stdout; progress goes to stderr. Nothing real is read: every value
is generated.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import statistics
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import generate_hc  # noqa: E402
import healthcare  # noqa: E402

DETECTORS = {
    "presidio": {"python": "3.12", "steps": [["presidio-analyzer==2.2.366"]]},
    "philter": {"python": "3.10", "steps": [["philter-ucsf==1.0.3", "nltk==3.10.4", "chardet==7.7.0", "numpy==2.2.6"]]},
    "stanford": {"python": "3.12", "steps": [["--index-url", "https://download.pytorch.org/whl/cpu", "torch==2.15.0"],
                                             ["transformers==5.26.0"]]},
}
CLINICAL = ["philter", "stanford"]
STANFORD_MODEL = "StanfordAIMI/stanford-deidentifier-base"
STANFORD_REVISION = "main"
BUDGET_CELL = "mixed/1500"


def log(*a) -> None:
    print(time.strftime("%H:%M:%S"), *a, file=sys.stderr, flush=True)


# ---- network measurement ----

class Proxy:
    """netlog.py, started by this process and stopped by its own PID."""

    def __init__(self, path: Path):
        self.path = path
        path.write_text("")
        self.p = subprocess.Popen([sys.executable, "-I", str(HERE / "netlog.py"), "--log", str(path)],
                                  stdout=subprocess.PIPE, text=True)
        self.port = int(self.p.stdout.readline())

    def mark(self) -> int:
        return len(self.path.read_text().splitlines())

    def since(self, mark: int) -> dict:
        time.sleep(0.5)  # a connection's line is written when it closes
        recs = [json.loads(x) for x in self.path.read_text().splitlines()[mark:]]
        hosts: dict[str, dict] = {}
        for r in recs:
            h = hosts.setdefault(r.get("host", "?"), {"connections": 0, "bytes_down": 0, "bytes_up": 0})
            h["connections"] += 1
            h["bytes_down"] += r["down"]
            h["bytes_up"] += r["up"]
        return {"bytes_down": sum(r["down"] for r in recs), "bytes_up": sum(r["up"] for r in recs),
                "connections": len(recs), "hosts": hosts, "errors": [r["error"] for r in recs if "error" in r][:5]}

    def stop(self) -> None:
        self.p.terminate()
        self.p.wait()


def closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens here afterwards: a connection to it is refused
    return port


def proxy_env(port: int) -> dict:
    url = f"http://127.0.0.1:{port}"
    return {k: url for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")}


CONNECT = re.compile(r'connect\(\d+, \{sa_family=(AF_INET6?|AF_UNIX)(.*?)\}')


def connects(trace: Path) -> list[str]:
    """Every inet connection a traced process tree attempted, as ``addr:port``."""
    out = []
    for line in trace.read_text().splitlines():
        m = CONNECT.search(line)
        if not m or m[1] == "AF_UNIX":
            continue
        port = re.search(r"htons\((\d+)\)", m[2])
        addr = re.search(r'inet_addr\("([^"]+)"\)|inet_pton\(AF_INET6, "([^"]+)"', m[2])
        out.append(f"{(addr[1] or addr[2]) if addr else '?'}:{port[1] if port else '?'}")
    return out


def traced(cmd: list[str], trace: Path) -> list[str]:
    return ["strace", "-f", "--seccomp-bpf", "-qq", "-e", "trace=connect", "-o", str(trace), *cmd]


# ---- environments ----

def env_dir(work: Path, cand: str) -> Path:
    return work / "envs" / cand


def runtime_env(work: Path, cand: str) -> dict:
    e = env_dir(work, cand)
    return {"NLTK_DATA": str(e / "nltk_data"), "TLDEXTRACT_CACHE": str(e / "tldextract"), "HF_HOME": str(e / "hf"),
            "TRANSFORMERS_VERBOSITY": "error", "HF_HUB_DISABLE_XET": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
            "TOKENIZERS_PARALLELISM": "false"}


def install(work: Path, cand: str, proxy: Proxy, reuse: bool) -> dict:
    env = env_dir(work, cand)
    info_path = env / "install.json"
    if reuse and info_path.exists():
        return json.loads(info_path.read_text())
    shutil.rmtree(env, ignore_errors=True)
    cache = work / "uv-cache" / cand
    shutil.rmtree(cache, ignore_errors=True)
    spec = DETECTORS[cand]
    base = dict(os.environ, UV_CACHE_DIR=str(cache), UV_PYTHON_DOWNLOADS="never", **proxy_env(proxy.port))
    py = str(env / "bin" / "python")
    trace = work / f"strace-install-{cand}.txt"
    mark = proxy.mark()
    t = time.perf_counter()
    subprocess.run(["uv", "venv", "-q", "--python", spec["python"], str(env)], check=True, env=base)
    for i, step in enumerate(spec["steps"]):
        subprocess.run(traced(["uv", "pip", "install", "-q", "--python", py, *step], Path(f"{trace}.{i}")),
                       check=True, env=base)
    install_s = time.perf_counter() - t
    inst_net = proxy.since(mark)
    direct = [c for i in range(len(spec["steps"])) for c in connects(Path(f"{trace}.{i}"))
              if c != f"127.0.0.1:{proxy.port}" and not c.endswith(":0")]
    # What the detector fetches at run time, fetched now so the scans need nothing.
    mark = proxy.mark()
    # nltk refuses a fetch through a proxy unless told the proxy is trusted; this one is ours.
    renv = dict(base, **runtime_env(work, cand), NLTK_ALLOW_PROXIED_URLOPEN="1")
    t = time.perf_counter()
    dl_cmd = {
        "presidio": [py, "-I", "-c", "import tldextract; tldextract.extract('a.example.com')"],
        "philter": [py, "-I", "-c", f"import nltk; assert nltk.download('averaged_perceptron_tagger_eng', "
                                    f"download_dir={str(env / 'nltk_data')!r}, quiet=True)"],
        "stanford": [py, "-I", "-c", f"from huggingface_hub import snapshot_download; snapshot_download("
                                     f"{STANFORD_MODEL!r}, revision={STANFORD_REVISION!r}, local_dir={str(env / 'model')!r}, "
                                     f"allow_patterns=['*.json', '*.txt', 'pytorch_model.bin'])"],
    }[cand]
    subprocess.run(traced(dl_cmd, Path(f"{trace}.dl")), check=True, env=renv, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    dl_s = time.perf_counter() - t
    dl_net = proxy.since(mark)
    # Port 0 is glibc getaddrinfo's address-sorting probe (a UDP connect that sends nothing).
    direct_dl = [c for c in connects(Path(f"{trace}.dl")) if c != f"127.0.0.1:{proxy.port}" and not c.endswith(":0")]
    size = int(subprocess.run(["du", "-sb", str(env)], capture_output=True, text=True).stdout.split()[0])
    model = env / "model"
    freeze = subprocess.run(["uv", "pip", "freeze", "--python", py], capture_output=True, text=True, env=base).stdout.split()
    shutil.rmtree(cache, ignore_errors=True)
    info = {"python": spec["python"], "install_seconds": round(install_s, 1), "download_seconds": round(dl_s, 1),
            "env_bytes": size, "model_bytes": int(subprocess.run(["du", "-sb", str(model)], capture_output=True, text=True)
                                                    .stdout.split()[0]) if model.exists() else 0,
            "packages": freeze, "network_install": inst_net, "network_download": dl_net,
            "direct_connects_install": sorted(set(direct)), "direct_connects_download": sorted(set(direct_dl))}
    info_path.write_text(json.dumps(info))
    return info


# ---- running scanners ----

def scan_cmd(work: Path, cand: str, exports: list[Path]) -> list[str]:
    cmd = [str(env_dir(work, cand) / "bin" / "python"), "-I", "-W", "ignore", str(HERE / "scan.py"), "--candidate", cand]
    if cand == "stanford":
        cmd += ["--model-dir", str(env_dir(work, cand) / "model")]
    return cmd + [str(e) for e in exports]


class Runner:
    def __init__(self, work: Path):
        self.work = work
        self.closed = closed_port()

    def env(self, cand: str) -> dict:
        return dict(os.environ, **runtime_env(self.work, cand), **proxy_env(self.closed))

    def start(self, cand: str, exports: list[Path], wrap=None) -> tuple[subprocess.Popen, float, Path]:
        out = self.work / "tmp" / f"{cand}-{time.monotonic_ns()}.json"
        out.parent.mkdir(exist_ok=True)
        cmd = scan_cmd(self.work, cand, exports)
        if wrap:
            cmd = wrap(cmd)
        t = time.perf_counter()
        p = subprocess.Popen(cmd, stdout=open(out, "w"), stderr=open(f"{out}.err", "w"), env=self.env(cand))
        return p, t, out

    @staticmethod
    def finish(p: subprocess.Popen, t: float, out: Path) -> tuple[float, dict]:
        p.wait()
        wall = time.perf_counter() - t
        err = Path(f"{out}.err")
        if p.returncode:
            raise SystemExit(f"scanner failed: {err.read_text()[-3000:]}")
        rep = json.loads(out.read_text())
        out.unlink()
        err.unlink()
        return wall, rep

    def run(self, cand: str, exports: list[Path], wrap=None) -> tuple[float, dict]:
        return self.finish(*self.start(cand, exports, wrap))


# ---- scoring ----

def starts_of(export: dict) -> list[list[int]]:
    res = []
    for f in export["files"]:
        s = [0]
        for line in f["lines"]:
            s.append(s[-1] + len(line) + 1)
        res.append(s)
    return res


def absolute(findings: list[dict], starts) -> list[tuple]:
    return [(f["file"], starts[f["file"]][f["line"]] + f["col"], starts[f["file"]][f["line"]] + f["col"] + f["len"],
             f["entity"], f["text"]) for f in findings]


def score(clean_f: list[tuple], seeded_f: list[tuple], seeded: dict) -> dict:
    st = starts_of(seeded)
    by_file: dict[int, list[tuple[int, int]]] = {}
    for fi, a, b, *_ in seeded_f:
        by_file.setdefault(fi, []).append((a, b))
    caught = []
    for s in seeded["seeds"]:
        spans = [(st[s["file"]][sp["line"]] + sp["col"], sp["len"]) for sp in s["spans"]]
        hits = by_file.get(s["file"], [])
        caught.append(all(any(a < c + n and c < b for a, b in hits) for c, n in spans))
    by_type = {}
    for t in healthcare.TYPES:
        idx = [i for i, s in enumerate(seeded["seeds"]) if s["type"] == t]
        if idx:
            by_type[t] = [sum(caught[i] for i in idx), len(idx)]
    missed = Counter((s["type"], s["text"][:60]) for s, c in zip(seeded["seeds"], caught) if not c)
    fp_entity = Counter(f[3] for f in clean_f)
    fp_text = Counter(f[4] for f in clean_f)
    n = len(seeded["seeds"])
    return {"recall": [sum(caught), n], "recall_fraction": round(sum(caught) / n, 4) if n else None, "by_type": by_type,
            "fp_clean": len(clean_f), "fp_clean_files": len({f[0] for f in clean_f}),
            "fp_by_entity": dict(fp_entity.most_common()), "fp_top_texts": fp_text.most_common(12),
            "missed_samples": [list(k) for k, _ in missed.most_common(6)]}


def mask(export: dict, findings: list[dict]) -> dict:
    """The export with every finding's characters replaced by ``*``: offsets unchanged."""
    files = [list(f["lines"]) for f in export["files"]]
    for f in findings:
        line = files[f["file"]][f["line"]]
        a, b = f["col"], min(len(line), f["col"] + f["len"])
        files[f["file"]][f["line"]] = line[:a] + "*" * (b - a) + line[b:]
        rest = f["len"] - (b - a) - 1  # a finding running past the end of its line continues on the next
        ln = f["line"] + 1
        while rest > 0 and ln < len(files[f["file"]]):
            nxt = files[f["file"]][ln]
            k = min(rest, len(nxt))
            files[f["file"]][ln] = "*" * k + nxt[k:]
            rest -= k + 1
            ln += 1
    return {**export, "files": [dict(f, lines=lines) for f, lines in zip(export["files"], files)]}


# ---- the run ----

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path)
    ap.add_argument("--reuse-envs", action="store_true")
    ap.add_argument("--types", default=",".join(generate_hc.DATA_TYPES))
    ap.add_argument("--sizes", default="300,1500,6000")
    ap.add_argument("--budget-runs", type=int, default=3)
    ap.add_argument("--pool", action="append", help="as generate.py; default: this repo, onepipeline, onepipeline-ui")
    ap.add_argument("--summarize", type=Path, help="print the summary tables of an earlier report and exit")
    args = ap.parse_args()
    if args.summarize:
        summarize(json.loads(args.summarize.read_text()))
        return
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    root = HERE.parent.parent
    projects = Path.home() / "projects"
    pools = args.pool or [f"{root}=py,yaml,md", f"{projects / 'onepipeline'}=rs", f"{projects / 'onepipeline-ui'}=ts"]
    ex = work / "exports"
    shutil.rmtree(ex, ignore_errors=True)
    log("generate")
    meta = json.loads(subprocess.run([sys.executable, "-I", str(HERE / "generate_hc.py"), "--out", str(ex),
                                      *sum((["--pool", p] for p in pools), [])],
                                     capture_output=True, text=True, check=True, cwd=HERE).stdout)
    cells = [f"{t}/{s}" for t in args.types.split(",") for s in args.sizes.split(",")]
    if BUDGET_CELL not in cells:
        cells.append(BUDGET_CELL)
    report = {"host": {"nproc": os.cpu_count(), "machine": os.uname().machine, "kernel": os.uname().release},
              "exports": {c: meta["exports"][c] for c in cells}, "pool_revisions": meta["pool_revisions"],
              "install": {}, "scan_network": {}, "results": {}}
    proxy = Proxy(work / "net.log")
    try:
        for cand in DETECTORS:
            log(f"install {cand}")
            report["install"][cand] = install(work, cand, proxy, args.reuse_envs)
    finally:
        proxy.stop()
    runner = Runner(work)
    for cand in DETECTORS:  # does a scan reach for the network once everything is installed?
        trace = work / f"strace-scan-{cand}.txt"
        wall, rep = runner.run(cand, [ex / BUDGET_CELL / "clean.json"], wrap=lambda c, tr=trace: traced(c, tr))
        attempts = connects(trace)
        report["scan_network"][cand] = {"proxy_port_closed": runner.closed, "scan_succeeded": True,
                                        "inet_connects_attempted": len(attempts), "targets": sorted(set(attempts)),
                                        "wall_seconds_under_strace": round(wall, 2)}
    res = report["results"]
    saved: dict = {}
    combos = [f"presidio+{x}|parallel" for x in CLINICAL] + [f"presidio>{x}|sequence" for x in CLINICAL] + \
             [f"{x}>presidio|sequence" for x in CLINICAL]
    for name in [*DETECTORS, *combos]:
        res[name] = {}
    for cell in cells:
        d = ex / cell
        clean, seeded = json.loads((d / "clean.json").read_text()), json.loads((d / "seeded.json").read_text())
        cs, ss = starts_of(clean), starts_of(seeded)
        n_cold = args.budget_runs if cell == BUDGET_CELL else 1
        base = {}
        for cand in DETECTORS:
            log(f"{cell} {cand}")
            colds = [runner.run(cand, [d / "clean.json"]) for _ in range(n_cold)]
            wall, rep = runner.run(cand, [d / "clean.json", d / "seeded.json"])
            cf, sf = rep["scans"][0]["findings"], rep["scans"][1]["findings"]
            base[cand] = {"cf": cf, "sf": sf, "cold": colds, "warm": rep["scans"][1]["seconds"][0], "rep": rep}
            res[cand][cell] = {
                "cold_wall_seconds": round(statistics.median(c[0] for c in colds), 3),
                "cold_wall_seconds_all": [round(c[0], 3) for c in colds],
                "load_seconds": round(statistics.median(c[1]["load_seconds"] for c in colds), 3),
                "cold_scan_seconds": round(statistics.median(c[1]["scans"][0]["seconds"][0] for c in colds), 3),
                "warm_scan_seconds": round(base[cand]["warm"], 3),
                "peak_rss_mib": round(max(c[1]["peak_rss_kib"] for c in colds) / 1024, 1),
                "peak_rss_mib_findings_run": round(rep["peak_rss_kib"] / 1024, 1),
                **score(absolute(cf, cs), absolute(sf, ss), seeded)}
            if cand == "stanford":  # the patient-identifier labels alone, the others being staff, sites and vendors
                keep = {"ST_PATIENT", "ST_DATE", "ST_ID", "ST_PHONE"}
                res[cand][cell]["patient_labels_only"] = score(
                    absolute([f for f in cf if f["entity"] in keep], cs), absolute([f for f in sf if f["entity"] in keep], ss), seeded)
                for th in (0.9, 0.99):  # what a score threshold buys against what it costs
                    res[cand][cell][f"score_at_least_{th}"] = score(
                        absolute([f for f in cf if f["score"] >= th], cs), absolute([f for f in sf if f["score"] >= th], ss), seeded)
            saved.setdefault(cell, {})[cand] = {"clean": cf, "seeded": sf}
        p = base["presidio"]
        for x in CLINICAL:
            b = base[x]
            log(f"{cell} presidio+{x} parallel")
            runs = []
            for _ in range(n_cold):
                pa, pb = runner.start("presidio", [d / "clean.json"]), runner.start(x, [d / "clean.json"])
                (wa, ra), (wb, rb) = runner.finish(*pa), runner.finish(*pb)
                runs.append((max(wa, wb), ra["peak_rss_kib"] + rb["peak_rss_kib"]))
            res[f"presidio+{x}|parallel"][cell] = {
                "cold_wall_seconds": round(statistics.median(r[0] for r in runs), 3),
                "cold_wall_seconds_all": [round(r[0], 3) for r in runs],
                "warm_scan_seconds": round(max(p["warm"], b["warm"]), 3), "warm_is": "max of the two warm scans (derived)",
                "peak_rss_mib": round(max(r[1] for r in runs) / 1024, 1), "peak_rss_is": "sum of the two processes",
                **score(absolute(p["cf"] + b["cf"], cs), absolute(p["sf"] + b["sf"], ss), seeded)}
            log(f"{cell} presidio>{x} sequence")
            runs = []
            for _ in range(n_cold):  # end to end: Presidio, mask its findings, the clinical model on the rest
                t = time.perf_counter()
                wa, ra = runner.run("presidio", [d / "clean.json"])
                mc = mask(clean, ra["scans"][0]["findings"])
                mpath = work / "tmp" / f"masked-{x}-clean.json"
                mpath.write_text(json.dumps(mc))
                wb, rb = runner.run(x, [mpath])
                runs.append((time.perf_counter() - t, max(ra["peak_rss_kib"], rb["peak_rss_kib"]), rb["scans"][0]["findings"]))
            ms = mask(seeded, p["sf"])
            spath = work / "tmp" / f"masked-{x}-seeded.json"
            spath.write_text(json.dumps(ms))
            _, rs = runner.run(x, [spath])
            res[f"presidio>{x}|sequence"][cell] = {
                "cold_wall_seconds": round(statistics.median(r[0] for r in runs), 3),
                "cold_wall_seconds_all": [round(r[0], 3) for r in runs],
                "warm_scan_seconds": round(p["warm"] + rs["scans"][0]["seconds"][0], 3),
                "warm_is": "Presidio's warm scan plus the clinical model's scan of the masked seeded export",
                "peak_rss_mib": round(max(r[1] for r in runs) / 1024, 1), "peak_rss_is": "max of the two processes",
                **score(absolute(p["cf"] + runs[0][2], cs), absolute(p["sf"] + rs["scans"][0]["findings"], ss), seeded)}
            log(f"{cell} {x}>presidio sequence (accuracy)")
            mc2, ms2 = mask(clean, b["cf"]), mask(seeded, b["sf"])
            c2, s2 = work / "tmp" / "rev-clean.json", work / "tmp" / "rev-seeded.json"
            c2.write_text(json.dumps(mc2))
            s2.write_text(json.dumps(ms2))
            _, rr = runner.run("presidio", [c2, s2])
            res[f"{x}>presidio|sequence"][cell] = score(absolute(b["cf"] + rr["scans"][0]["findings"], cs),
                                                         absolute(b["sf"] + rr["scans"][1]["findings"], ss), seeded)
    shutil.rmtree(work / "tmp", ignore_errors=True)
    (work / "findings.json").write_text(json.dumps(saved))  # every detector's raw findings, for reading rather than guessing
    json.dump(report, sys.stdout, indent=1)


# ---- summary tables ----

def frac(x) -> str:
    return f"{x[0]}/{x[1]}"


def summarize(r: dict) -> None:
    res = r["results"]
    print("install (fresh, empty uv cache, through the logging proxy)")
    print(f"  {'detector':<10}{'py':<6}{'install s':>10}{'download s':>11}{'env MB':>9}{'down MB inst':>13}{'down MB dl':>11}  hosts")
    for c, i in r["install"].items():
        hosts = sorted(set(i["network_install"]["hosts"]) | set(i["network_download"]["hosts"]))
        print(f"  {c:<10}{i['python']:<6}{i['install_seconds']:>10}{i['download_seconds']:>11}{i['env_bytes'] / 1e6:>9.1f}"
              f"{i['network_install']['bytes_down'] / 1e6:>13.1f}{i['network_download']['bytes_down'] / 1e6:>11.1f}  {', '.join(hosts)}")
        if i["direct_connects_install"] or i["direct_connects_download"]:
            print(f"    connections bypassing the proxy: install {i['direct_connects_install']} download {i['direct_connects_download']}")
    print("scan with proxies at a closed port (strace connect())")
    for c, n in r["scan_network"].items():
        print(f"  {c:<10} inet connects attempted {n['inet_connects_attempted']} {n['targets']}")
    cells = list(next(iter(res.values())).keys())
    names = [n for n in res if res[n]]
    print("\ntiming: cold wall s / load s / warm scan s / peak RSS MiB")
    for cell in cells:
        print(f"  {cell}")
        for n in names:
            v = res[n].get(cell)
            if not v or "cold_wall_seconds" not in v:
                continue
            print(f"    {n:<28}{v['cold_wall_seconds']:>8.2f} {v.get('load_seconds', '-')!s:>6} {v['warm_scan_seconds']:>8.2f}"
                  f" {v['peak_rss_mib']:>7.0f}" + (f"   cold runs {v['cold_wall_seconds_all']}" if len(v['cold_wall_seconds_all']) > 1 else ""))
    print("\naccuracy: recall (seeded) / clean false positives (files flagged)")
    for cell in cells:
        print(f"  {cell}")
        for n in names:
            v = res[n].get(cell)
            if v:
                print(f"    {n:<28}{frac(v['recall']):>11}  FP {v['fp_clean']:>6} ({v['fp_clean_files']})")
        for view in ("patient_labels_only", "score_at_least_0.9", "score_at_least_0.99"):
            v = res["stanford"].get(cell, {}).get(view)
            if v:
                print(f"    {'stanford ' + view:<28}{frac(v['recall']):>11}  FP {v['fp_clean']:>6} ({v['fp_clean_files']})")
    print("\nrecall by identifier type, all data types and sizes pooled")
    types = healthcare.TYPES
    print("  " + " " * 28 + "".join(f"{t[:9]:>10}" for t in types))
    for n in names:
        tot = {t: [0, 0] for t in types}
        for cell, v in res[n].items():
            if cell == BUDGET_CELL:
                continue  # the mixed export repeats the per-type exports' formats; pooled once
            for t, (a, b) in v["by_type"].items():
                tot[t][0] += a
                tot[t][1] += b
        print(f"  {n:<28}" + "".join(f"{(f'{a / b:.0%}' if b else '-'):>10}" for a, b in tot.values()))
    print("\nrecall / clean FP per data type (sizes pooled)")
    dtypes = sorted({c.split("/")[0] for c in cells}, key=lambda t: (generate_hc.DATA_TYPES + ["mixed"]).index(t))
    print("  " + " " * 28 + "".join(f"{t[:12]:>16}" for t in dtypes))
    for n in names:
        row = []
        for t in dtypes:
            a = b = fp = 0
            for cell, v in res[n].items():
                if cell.split("/")[0] == t:
                    a, b, fp = a + v["recall"][0], b + v["recall"][1], fp + v["fp_clean"]
            row.append(f"{a / b:.0%}/{fp}" if b else "-")
        print(f"  {n:<28}" + "".join(f"{x:>16}" for x in row))


if __name__ == "__main__":
    main()
