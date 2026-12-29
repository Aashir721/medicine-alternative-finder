"""Speed and memory benchmark of the search engine (main.py). Offline, standard library only, writes no files.

    python benchmark.py                      # all countries, 3 load runs, ~60 names per country
    python benchmark.py --countries IN PK --runs 1 --queries 30

Load time and memory are measured in a fresh process per run (python start-up and `import main` are not counted).
Latency is measured in one process over a fixed, repeatable set of queries: names, first words, typos, generics and
some awkward inputs. Drug information is never looked up (no network, the drug-info cache file is never touched).
"""
import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import main  # noqa: E402  (replaces sys.stdout, so it is imported before anything is printed)

FIXED = ["zzqqxx", "a b c d e f g h", "500mg", "(500", "-", "x" * 100, "tab 500", "\u00dcn\u00efc\u00f8de", "\u00e9",
         "Glycomet SR 500", "Crocin 500", "Novidat 500mg", "Panadol", "Augmentin", "Brufen", "Risek", "Dolo 650",
         "Pan 40", "panadoll", "augmentn", "paracetamol", "metformin"]
NAMED = {"IN": ["Glycomet SR 500", "Crocin 500", "augmentn", "zzqqxx", "Novidat 500mg", "Dolo 650",
                "a b c d e f g h"],
         "PK": ["Novidat 500mg", "Panadol", "augmentn", "zzqqxx"],
         "BD": ["Napa", "augmentn", "zzqqxx"], "US": ["Tylenol", "augmentn", "zzqqxx"],
         "CA": ["Tylenol", "augmentn", "zzqqxx"]}

LOAD_CODE = r"""
import sys, time, json, os, tempfile, gc, ctypes, ctypes.wintypes as w
sys.path.insert(0, os.getcwd())
import main
def working_set_mb():
    gc.collect()
    try:
        class PMC(ctypes.Structure):
            _fields_ = [("cb", w.DWORD), ("PageFaultCount", w.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t), ("a", ctypes.c_size_t), ("b", ctypes.c_size_t),
                        ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]
        k, p = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
        k.GetCurrentProcess.restype = w.HANDLE
        p.GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.POINTER(PMC), w.DWORD]
        p.GetProcessMemoryInfo.restype = w.BOOL
        c = PMC(); c.cb = ctypes.sizeof(c)
        if p.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb):
            return c.WorkingSetSize / 2**20
    except Exception:
        pass
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    except Exception:
        return None
cc = sys.argv[1]
with tempfile.TemporaryDirectory() as tmp:
    t0 = time.perf_counter()
    mf = main.MedicineFinder(cc, online=False, drug_info=main.DrugInfoFetcher(online=False, cache_path=os.path.join(tmp, "c.json")))
    t = time.perf_counter() - t0
    print(json.dumps({"load": t, "rows": len(mf.records), "ws": working_set_mb()}))
"""


def load_runs(cc, runs):
    out = []
    for _ in range(runs):
        proc = subprocess.run([sys.executable, "-c", LOAD_CODE, cc], cwd=HERE, capture_output=True, text=True,
                              timeout=900)
        if proc.returncode != 0:
            raise SystemExit(f"load run for {cc} failed: {proc.stderr[-800:]}")
        out.append(json.loads(proc.stdout.strip().splitlines()[-1]))
    return out


def query_set(mf, count):
    """A deterministic query list for one finder (the same on every run of the same data)."""
    names, gens = mf.all_names, mf.all_generics
    k = max(1, len(names) // count)
    qs = []
    for n in names[::k][:count]:
        words = n.split()
        qs += [n, words[0], " ".join(words[:2])]
        mid = len(n) // 2
        if len(n) > 3:
            qs.append(n[:mid] + n[mid + 1:])                         # one letter missing
            qs.append(n[:mid] + n[mid + 1] + n[mid] + n[mid + 2:])   # two letters swapped
    kg = max(1, len(gens) // count)
    for g in gens[::kg][:count]:
        qs += [g, g[:-1]]
    qs += FIXED
    seen, uniq = set(), []
    for q in qs:
        if q and q not in seen:
            seen.add(q)
            uniq.append(q)
    return uniq


def timed(mf, q):
    t0 = time.perf_counter()
    res = mf.search(q, fetch_info=False)
    if res is None:
        mf.suggestions(q)
    return (time.perf_counter() - t0) * 1000


def pct(sorted_vals, p):
    """Nearest-rank percentile."""
    i = max(1, -(-len(sorted_vals) * p // 100))
    return sorted_vals[int(i) - 1]


def main_cli():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--countries", nargs="+", default=["PK", "IN", "BD", "US", "CA"])
    ap.add_argument("--runs", type=int, default=3, help="load runs per country")
    ap.add_argument("--queries", type=int, default=60, help="names sampled per country for the latency test")
    args = ap.parse_args()
    ccs = [c.upper() for c in args.countries]
    print(f"Python {platform.python_version()} on {platform.platform()}  {datetime.date.today()}")

    print(f"\nLoad (fresh process, import excluded; {args.runs} run(s))")
    print(f"{'country':<8}{'rows':>9}{'median s':>10}{'min s':>8}{'max s':>8}{'working set MB':>16}")
    for cc in ccs:
        r = load_runs(cc, args.runs)
        ts = [x["load"] for x in r]
        ws = [x["ws"] for x in r if x["ws"] is not None]
        print(f"{cc:<8}{r[0]['rows']:>9}{statistics.median(ts):>10.2f}{min(ts):>8.2f}{max(ts):>8.2f}"
              f"{(statistics.median(ws) if ws else float('nan')):>16.0f}")

    named_rows = []
    print("\nQuery latency (search + suggestions when nothing is found; drug info off)")
    print(f"{'country':<8}{'n':>6}{'p50 ms':>9}{'p95 ms':>9}{'max ms':>9}")
    with tempfile.TemporaryDirectory() as tmp:
        for cc in ccs:
            info = main.DrugInfoFetcher(online=False, cache_path=os.path.join(tmp, f"{cc}.json"))
            mf = main.MedicineFinder(cc, online=False, drug_info=info)
            qs = query_set(mf, args.queries)
            ms = sorted(timed(mf, q) for q in qs)
            print(f"{cc:<8}{len(ms):>6}{pct(ms, 50):>9.1f}{pct(ms, 95):>9.1f}{ms[-1]:>9.1f}")
            for q in NAMED.get(cc, []):
                named_rows.append((cc, q, statistics.median(timed(mf, q) for _ in range(5))))

    print("\nNamed queries (median of 5, ms)")
    print(f"{'country':<8}{'query':<22}{'median ms':>10}")
    for cc, q, m in named_rows:
        print(f"{cc:<8}{q:<22}{m:>10.1f}")


if __name__ == "__main__":
    main_cli()
