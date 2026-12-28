"""Checks pattern lessons and runs every LLD program."""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app import catalog, db  # noqa: E402

bad = []


def pattern(con, p):
    d = json.loads(p.read_text())
    if d["id"] != p.stem or not db.one(con, "SELECT 1 x FROM patterns WHERE id=?", d["id"]):
        return "unknown pattern id"
    for k in ("idea", "signals", "not_when", "template", "template_notes", "pitfalls", "base", "relations"):
        if k not in d:
            return f"missing {k}"
    ids = {q["id"] for q in catalog.related(con, d["id"])}
    seen = {d["base"]}
    todo = list(d["relations"])
    while todo:
        ready = [r for r in todo if r["from"] in seen]
        if not ready:
            return f"relations not connected to base: {todo}"
        for r in ready:
            if r["to"] in seen:
                return f"{r['to']} appears twice"
            if len(r["change"].split()) > 8:
                return f"label too long: {r['change']}"
            seen.add(r["to"])
            todo.remove(r)
    if seen != ids:
        return f"missing {ids - seen}, unknown {seen - ids}"
    compile(d["template"]["python"], "template", "exec")


def markdown(p):
    t = p.read_text()
    if not t.startswith("# ") or "\n## Rubric\n" not in t or "\n## Sources\n" not in t:
        return "needs a title, ## Rubric and ## Sources"
    if p.parent.name != "lld":
        return None
    blocks = re.findall(r"^```(python|cpp)\n(.*?)^```", t, re.S | re.M)
    if not blocks or [b[0] for b in blocks] != ["python", "cpp"] * (len(blocks) // 2):
        return "code must come in python/cpp pairs"
    for i, (lang, code) in enumerate(blocks):
        if "assert" not in code:
            return f"block {i + 1} ({lang}) has no asserts"
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / ("a.py" if lang == "python" else "a.cpp")
            f.write_text(code)
            if lang == "cpp":
                c = subprocess.run(["clang++", "-std=c++17", "-pthread", "-I", str(ROOT / "pipeline/compat"), "-fsanitize=address,undefined",
                                    str(f), "-o", f"{tmp}/a"], capture_output=True, text=True)
                if c.returncode:
                    return f"block {i + 1} does not compile: {c.stderr[:400]}"
            r = subprocess.run([sys.executable, str(f)] if lang == "python" else [f"{tmp}/a"], capture_output=True, text=True, timeout=30)
            if r.returncode:
                return f"block {i + 1} ({lang}) failed: {r.stderr[-400:]}"


con = db.connect()
files = [*(ROOT / "content/patterns").glob("*.json"), *(ROOT / "content/hld").glob("*.md"), *(ROOT / "content/lld").glob("*.md")]
if sys.argv[1:]:
    files = [f for f in files if f.stem in sys.argv[1:]]
for f in sorted(files):
    try:
        why = pattern(con, f) if f.suffix == ".json" else markdown(f)
    except Exception as e:
        why = f"{type(e).__name__}: {e}"
    if why:
        bad.append(f)
        print(f"FAIL {f.relative_to(ROOT)}\n     {why}")
print(f"{len(files) - len(bad)} of {len(files)} lessons pass")
sys.exit(bool(bad))
