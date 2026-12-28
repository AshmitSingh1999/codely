"""Read-side helpers shared by the API and the pipeline."""
import json

from . import db

ORDER = "CASE q.section WHEN 'Basics' THEN 0 WHEN 'Core' THEN 1 WHEN 'Depth' THEN 2 WHEN 'Optional' THEN 3 ELSE 4 END"


def related(con, pattern_id, limit=10):
    """Must-dos first, then the rest of the pattern in sheet priority order."""
    return db.rows(con, f"""SELECT q.*,k.role FROM questions q LEFT JOIN picks k ON k.question_id=q.id AND k.pattern_id=q.pattern_id
        WHERE q.pattern_id=? ORDER BY k.role IS NULL, k.pos, {ORDER}, q.row LIMIT ?""", pattern_id, limit)


def load(kind, ref):
    p = (db.CONTENT / kind / f"{ref}.json").resolve()
    if p.parent != (db.CONTENT / kind).resolve() or not p.exists():
        return None
    return json.loads(p.read_text())
