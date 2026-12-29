"""Finding a question, its guide, dry runs and logged attempts."""

import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..core import content, db
from ..core.clock import today
from ..engine import judge, tracer
from ..study import catalog, planner, reviews, workspace
from .common import missing, note_body

router = APIRouter()


@router.get("/api/questions")
def questions(q: str = ""):
    with db.session() as con:
        like = f"%{q.strip()}%"
        return catalog.with_status(
            con,
            db.rows(
                con,
                f"""SELECT q.id,q.lc,q.title,q.topic,q.difficulty,q.section,q.pattern_id,p.name pattern
            FROM questions q JOIN patterns p ON p.id=q.pattern_id WHERE q.title LIKE ? OR q.lc=? OR q.topic LIKE ? OR p.name LIKE ?
            ORDER BY {catalog.ORDER},q.row LIMIT 60""",
                like,
                q.strip(),
                like,
                like,
            ),
        )


@router.get("/api/questions/{qid}")
def question(qid: str):
    with db.session() as con:
        q = catalog.question(con, qid) or missing("Question")
        g = content.load("dsa", qid)
        if g:
            for k in ("gen", "check", "py_driver", "cpp_driver"):
                g.pop(k, None)
        return {
            **catalog.with_status(con, [q])[0],
            "content": g,
            "card": (content.load("cards", q["pattern_id"]) or {}).get(qid),
            "note_mine": note_body(con, "question", qid),
            "starters": judge.starters(qid),
            "drafts": workspace.drafts(con, qid),
            "tests": workspace.tests(con, qid),
            "review": db.one(con, "SELECT * FROM reviews WHERE question_id=?", qid),
            "attempts": db.rows(con, "SELECT * FROM attempts WHERE question_id=? ORDER BY id DESC", qid),
        }


class Attempt(BaseModel):
    minutes: float = Field(gt=0, le=600)
    outcome: Literal["cold", "hint", "failed"]
    hint_level: int = Field(0, ge=0, le=4)
    mistake: Literal["PATTERN", "MISFIRE", "TRANSLATE", "EDGE", "COMPLEXITY"] | None = None
    trigger_note: str = ""
    note: str = ""


@router.post("/api/questions/{qid}/attempts")
def log_attempt(qid: str, a: Attempt):
    with db.session() as con:
        q = db.one(con, "SELECT * FROM questions WHERE id=?", qid) or missing("Question")
        start, end = planner.dates(con)
        seen = db.one(con, "SELECT 1 x FROM reviews WHERE question_id=?", qid)
        con.execute(
            """INSERT INTO attempts(question_id,date,minutes,outcome,hint_level,mistake,trigger_note,note,is_review)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                qid,
                today().isoformat(),
                a.minutes,
                a.outcome,
                a.hint_level,
                a.mistake,
                a.trigger_note,
                a.note,
                int(bool(seen)),
            ),
        )
        r = reviews.record(con, qid, q["difficulty"], a.outcome, a.minutes, today(), end)
        d = max(today(), start)
        planner.complete(con, "question", qid, d)
        planner.complete(con, "review", qid, d)
        return r


class TraceIn(BaseModel):
    approach: int = Field(ge=0)
    args: list


@router.post("/api/questions/{qid}/trace")
def trace(qid: str, t: TraceIn):
    g = content.load("dsa", qid) or missing("Guide")
    if not g["verified"] or t.approach >= len(g["approaches"]):
        raise HTTPException(400, "This guide has no verified solution to run.")
    if len(t.args) != len(g["sample"]):
        raise HTTPException(400, f"This question takes {len(g['sample'])} inputs, but got {len(t.args)}.")
    for i, (got, ex) in enumerate(zip(t.args, g["sample"])):
        kind = lambda v: "number" if isinstance(v, (int, float)) and not isinstance(v, bool) else type(v).__name__
        if kind(got) != kind(ex) and not (g.get("types") and i < len(g["types"]) and g["types"][i] == "list"):
            raise HTTPException(400, f"Input {i + 1} should look like {json.dumps(ex)}")
    if len(json.dumps(t.args)) > 2000:
        raise HTTPException(400, "That input is too long to follow step by step. Keep it small.")
    try:
        return tracer.trace(g, g["approaches"][t.approach], t.args)
    except tracer.RunError as e:
        raise HTTPException(400, f"The solution could not run on that input. {e}") from None
