"""Prints the related questions (at most 10) the app shows for a pattern."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.core import db
from app.study import catalog  # noqa: E402

con = db.connect()
for pid in sys.argv[1:]:
    print(pid)
    for q in catalog.related(con, pid):
        print(f"  {q['id']}  LC {q['lc']}  {q['difficulty']}  {q['section']}  role={q['role']}  {q['note'] or ''}")
