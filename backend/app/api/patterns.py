"""Patterns and their must-do questions."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from ..core import content, db
from ..study import catalog, importer
from .common import missing, note_body

router = APIRouter()


@router.get("/api/patterns")
def patterns():
    with db.session() as con:
        ps = db.rows(
            con,
            """SELECT p.id,p.topic,p.name,p.spot,p.tier,p.seq,
              (SELECT COUNT(*) FROM questions q WHERE q.pattern_id=p.id AND q.section!='Not in plan') planned,
              (SELECT COUNT(*) FROM questions q JOIN reviews r ON r.question_id=q.id WHERE q.pattern_id=p.id) solved,
              (SELECT COUNT(*) FROM picks k WHERE k.pattern_id=p.id) picks,
              (SELECT COUNT(*) FROM picks k JOIN reviews r ON r.question_id=k.question_id WHERE k.pattern_id=p.id) picks_done
              FROM patterns p WHERE p.in_sheet=1 ORDER BY p.tier,p.seq""",
        )
        for p in ps:
            p["has_lesson"] = (db.CONTENT / "patterns" / f"{p['id']}.json").exists()
        return ps


@router.get("/api/patterns/{pid}")
def pattern(pid: str):
    with db.session() as con:
        p = db.one(con, "SELECT * FROM patterns WHERE id=?", pid) or missing("Pattern")
        return {
            **p,
            "lesson": content.load("patterns", pid),
            "cards": content.load("cards", pid) or {},
            "questions": catalog.with_status(con, catalog.related(con, pid)),
            "note": note_body(con, "pattern", pid),
            "done": bool(db.one(con, "SELECT 1 x FROM queue WHERE kind='lesson' AND ref=? AND status='done'", pid)),
        }


class Tier(BaseModel):
    tier: Literal["A", "B", "C"]


@router.put("/api/patterns/{pid}/tier")
def set_tier(pid: str, t: Tier):
    """Changing tier rebuilds the DSA queue. New must-dos come from the sheet's own order."""
    with db.session() as con:
        p = db.one(con, "SELECT * FROM patterns WHERE id=? AND in_sheet=1", pid) or missing("Pattern")
        con.execute("UPDATE patterns SET tier=? WHERE id=?", (t.tier, pid))
        want = {"A": 3, "B": 1, "C": 0}[t.tier]
        have = db.rows(con, "SELECT question_id FROM picks WHERE pattern_id=?", pid)
        if len(have) < want:
            for q in catalog.related(con, pid, 50):
                if q["role"] is None and q["section"] != "Not in plan" and len(have) < want:
                    role = "basic" if len(have) < 2 else "hard" if q["difficulty"] == "Hard" else "stretch"
                    con.execute("INSERT INTO picks VALUES(?,?,?,?)", (pid, q["id"], role, len(have)))
                    have.append(q)
        importer.build_dsa_queue(con)
        assert p
    return pattern(pid)
