"""Reads questions and patterns together with your progress on them."""

from ..core import content, db

ORDER = "CASE q.section WHEN 'Basics' THEN 0 WHEN 'Core' THEN 1 WHEN 'Depth' THEN 2 WHEN 'Optional' THEN 3 ELSE 4 END"


def related(con, pattern_id, limit=10):
    """Must-dos first, then the rest of the pattern in sheet priority order."""
    return db.rows(
        con,
        f"""SELECT q.*,k.role FROM questions q LEFT JOIN picks k ON k.question_id=q.id AND k.pattern_id=q.pattern_id
        WHERE q.pattern_id=? ORDER BY k.role IS NULL, k.pos, {ORDER}, q.row LIMIT ?""",
        pattern_id,
        limit,
    )


STATUS = """CASE WHEN r.question_id IS NULL THEN 'new' WHEN r.streak>=2 THEN 'solid' WHEN r.streak=1 THEN 'learning' ELSE 'shaky' END"""


def with_status(con, qs):
    for q in qs:
        r = db.one(
            con,
            f"SELECT {STATUS} s, r.due FROM questions q LEFT JOIN reviews r ON r.question_id=q.id WHERE q.id=?",
            q["id"],
        )
        g = content.load("dsa", q["id"])
        q.update(status=r["s"], due=r["due"], guide="ready" if g and g["verified"] else "flagged" if g else "none")
    return qs


def question(con, qid):
    """A question with the name of its pattern, or None."""
    return db.one(
        con,
        "SELECT q.*,p.name pattern,p.spot,p.action,p.cost FROM questions q JOIN patterns p ON p.id=q.pattern_id WHERE q.id=?",
        qid,
    )
