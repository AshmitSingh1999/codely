"""Checks the pattern lessons."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.core import db
from app.study import catalog  # noqa: E402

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


con = db.connect()
files = list((ROOT / "content/patterns").glob("*.json"))
if sys.argv[1:]:
    files = [f for f in files if f.stem in sys.argv[1:]]
for f in sorted(files):
    try:
        why = pattern(con, f)
    except Exception as e:
        why = f"{type(e).__name__}: {e}"
    if why:
        bad.append(f)
        print(f"FAIL {f.relative_to(ROOT)}\n     {why}")
print(f"{len(files) - len(bad)} of {len(files)} lessons pass")
sys.exit(bool(bad))
