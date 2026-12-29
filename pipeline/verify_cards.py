"""Checks the question cards shown on the maps: complete, short, and not copied from one question to another."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.core import db
from app.study import catalog  # noqa: E402


def check(con, pid):
    p = ROOT / "content/cards" / f"{pid}.json"
    if not p.exists():
        return "not written"
    d, ids = json.loads(p.read_text()), {q["id"] for q in catalog.related(con, pid)}
    if set(d) != ids:
        return f"missing {sorted(ids - set(d))}, unknown {sorted(set(d) - ids)}"
    seen = {}
    for qid, c in d.items():
        if set(c) != {"relates", "tests", "trap"}:
            return f"{qid}: needs exactly relates, tests and trap"
        for k, v in c.items():
            if not 6 <= len(v.split()) <= 28:
                return f"{qid}.{k}: {len(v.split())} words, want 6 to 28"
            if v in seen:
                return f"{qid}.{k} repeats {seen[v]}"
            seen[v] = f"{qid}.{k}"


if __name__ == "__main__":
    con = db.connect()
    ids = sys.argv[1:] or [r["id"] for r in db.rows(con, "SELECT id FROM patterns WHERE in_sheet=1 ORDER BY seq")]
    bad = [(i, e) for i in ids if (e := check(con, i))]
    for i, e in bad:
        print("FAIL", i, e)
    print(f"{len(ids) - len(bad)} of {len(ids)} card sets pass")
    sys.exit(bool(bad))
