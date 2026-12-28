"""Publication gate. Usage: backend/.venv/bin/python pipeline/verify.py [slug ...]

Builds content/dsa/<slug>.json from content/dsa/src/<slug>.guide. The first approach is the reference
(brute force). A guide that fails any check is written with verified=false and the reason, and the
app does not present its code as correct.
"""
import json
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app import tracer  # noqa: E402
import guides  # noqa: E402

SRC, OUT = ROOT / "content" / "dsa" / "src", ROOT / "content" / "dsa"
RANDOM_CASES = 200


def norm(v, mode):
    if mode in ("sorted", "sorted2") and isinstance(v, list):
        if mode == "sorted2":
            v = [sorted(x, key=repr) if isinstance(x, list) else x for x in v]
        return sorted(v, key=lambda x: json.dumps(x))
    return v


def close(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) < 1e-5
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(close, a, b))
    return type(a) is type(b) and a == b


def same(g, args, got, want):
    if g.get("check"):
        ns = {}
        exec(g["check"], ns)
        return ns["check"](args, got, want)
    m = g.get("compare", "exact")
    return close(norm(got, m), norm(want, m))


def run_cpp(g, ap, cases, tmp):
    src, exe = Path(tmp) / "a.cpp", Path(tmp) / "a"
    entry = g.get("cpp_entry", f"Solution::{g['entry']}")
    src.write_text(f'#include "{ROOT}/pipeline/harness.hpp"\n{ap["cpp"]}\n{g.get("cpp_driver") or ""}\n'
                   f"int main() {{ hz::loop(&{entry}, 0); }}\n")
    c = subprocess.run(["clang++", "-std=c++17", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined",
                        "-I", str(ROOT / "pipeline" / "compat"), "-o", str(exe), str(src)], capture_output=True, text=True)
    if c.returncode:
        raise guides.GuideError("C++ does not compile: " + "\n".join(c.stderr.splitlines()[:6]))
    r = subprocess.run([str(exe)], input="\n".join(json.dumps(x) for x in cases), capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise guides.GuideError("C++ crashed: " + r.stderr.strip()[:400])
    return [json.loads(x) for x in r.stdout.splitlines()]


def verify(g):
    ns = {"random": random}
    exec(g["gen"], ns)
    rng = random.Random(7)
    rnd = [json.loads(json.dumps(ns["gen"](rng))) for _ in range(RANDOM_CASES)]
    hand = [c[0] for c in g["cases"]]
    cases = hand + rnd
    ref = None
    for ap in g["approaches"]:
        py = tracer.run(g, ap, cases)
        for (args, want), got in zip(g["cases"], py):
            if not same(g, args, got, want):
                raise guides.GuideError(f"{ap['name']} (Python): {json.dumps(args)[:200]} gave {got}, expected {want}")
        ref = ref or py
        for args, got, want in zip(cases, py, ref):
            if not same(g, args, got, want):
                raise guides.GuideError(f"{ap['name']} (Python) disagrees with brute force on {json.dumps(args)[:200]}: {got} vs {want}")
        with tempfile.TemporaryDirectory() as tmp:
            cpp = run_cpp(g, ap, cases, tmp)
        if len(cpp) != len(cases):
            raise guides.GuideError(f"{ap['name']} (C++) answered {len(cpp)} of {len(cases)} cases")
        for args, got, want in zip(cases, cpp, py):
            if not same(g, args, got, want):
                raise guides.GuideError(f"{ap['name']} (C++) disagrees with Python on {json.dumps(args)[:200]}: {got} vs {want}")
        t = tracer.trace(g, ap, g["sample"])
        want = tracer.run(g, ap, [g["sample"]])[0]
        if not t["steps"] or t["truncated"]:
            raise guides.GuideError(f"{ap['name']}: trace is empty or longer than {tracer.STEP_CAP} steps")
        if not close(t["result"], want):
            raise guides.GuideError(f"{ap['name']}: traced result {t['result']} is not {want}")
        gaps = sorted({s["l"] for s in t["steps"]} - {int(k) for k, v in ap["map"].items() if v})
        if gaps:
            lines = ap["python"].split("\n")
            raise guides.GuideError(f"{ap['name']}: no C++ line mapped for Python " + "; ".join(f"{n}: {lines[n-1].strip()}" for n in gaps))
        ap["trace"] = t
    g["tested"] = {"hand": len(hand), "random": len(rnd)}


def build(path):
    slug = path.stem
    g = {"id": slug}
    try:
        g = guides.parse(path.read_text(), slug)
        verify(g)
        g["verified"], g["problem"] = True, None
    except Exception as e:
        g["verified"], g["problem"] = False, f"{type(e).__name__}: {e}"
    (OUT / f"{slug}.json").write_text(json.dumps(g, separators=(",", ":"), ensure_ascii=False))
    return slug, g["verified"], g["problem"]


if __name__ == "__main__":
    want = sys.argv[1:]
    files = [SRC / f"{s}.guide" for s in want] if want else sorted(SRC.glob("*.guide"))
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(build, files))
    for slug, ok, why in res:
        if not ok:
            print(f"FAIL {slug}\n     {why}")
    print(f"{sum(r[1] for r in res)} of {len(res)} guides verified")
    sys.exit(any(not r[1] for r in res))
