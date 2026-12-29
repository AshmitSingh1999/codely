"""The code editor: saving, running, checking and asking Claude. ARCHITECTURE.md follows one keystroke through these."""

import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..ai import claude
from ..ai import coach as tutor
from ..core import content, db
from ..engine import edits, judge, syntax
from ..engine.examples import examples
from ..engine.sandbox import Problem
from ..study import workspace
from .common import Lang, known

router = APIRouter()


class Draft(BaseModel):
    language: Lang
    code: str = Field(max_length=40_000)
    warm: bool = False


class Save(Draft):
    tab: str = Field("", max_length=40)  # which page is writing
    seen: str = Field("", max_length=100)  # the version it started from
    force: bool = False


class Live(Draft):
    args: list


class Coach(Draft):
    want: Literal["auto", "hint", "ask"]
    question: str = Field("", max_length=1000)
    said: list[str] = Field([], max_length=12)
    result: str = Field("", max_length=1500)  # what the last run or test showed
    minutes: int = 0


class Paste(BaseModel):
    text: str = Field(max_length=20_000)


@router.put("/api/questions/{qid}/draft")
def save_draft(qid: str, d: Save):
    """Refuses to write over newer code from another tab."""
    known(qid)
    with db.session() as con:
        try:
            workspace.save_draft(con, qid, d.language, d.code, judge.starters(qid)[d.language], d.tab, d.seen, d.force)
        except workspace.Conflict:
            raise HTTPException(409, "This code was changed in another tab.") from None
    return {"ok": True}


@router.post("/api/questions/{qid}/live")
def run_live(qid: str, x: Live):
    known(qid)
    if len(json.dumps(x.args)) > 4000:
        raise HTTPException(400, "That input is too long to follow step by step. Keep it small.")
    g = content.guide(qid)
    if g and len(x.args) != len(g["sample"]):
        raise HTTPException(
            400,
            f"This question takes {len(g['sample'])} input{'s' if len(g['sample']) > 1 else ''}, one per line, but got {len(x.args)}.",
        )
    try:
        return judge.live(qid, x.code, x.language, x.args)
    except Problem as e:
        return {
            "steps": [],
            "result": None,
            "truncated": False,
            "error": str(e),
            "line": e.lines[0]["line"] if e.lines else None,
            "problems": e.lines,
            "printed": "",
            "view": {},
        }


@router.post("/api/questions/{qid}/test")
def run_tests(qid: str, x: Draft):
    known(qid)
    with db.session() as con:
        mine = workspace.cases(con, qid)
    try:
        return judge.test(qid, x.code, x.language, mine)
    except Problem as e:
        return {
            "passed": 0,
            "total": 0,
            "cases": [],
            "fail": None,
            "error": str(e),
            "line": e.lines[0]["line"] if e.lines else None,
            "problems": e.lines,
            "printed": "",
        }


@router.post("/api/check")
def check(x: Draft):
    """Also gets Claude ready, so that a comment comes quickly; that costs nothing."""
    if x.warm:
        claude.warm()
    try:
        return syntax.check(x.code, x.language)
    except Problem:
        return []


class Broken(Draft):
    line: int = Field(ge=1)
    message: str = Field(max_length=500)


@router.post("/api/fix")
def fix(x: Broken):
    """For errors the compiler has no fix for. The suggestion is tried first and thrown away if it does not help."""
    ls = x.code.split("\n")
    try:
        r = tutor.fix_line(
            {
                "language": "C++" if x.language == "cpp" else "Python",
                "error": f"line {x.line}: {x.message}",
                "code": "\n".join(f"{i}: {s}" for i, s in enumerate(ls, 1)),
            }
        )
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from None
    n, text = r["line"], r["text"].rstrip()
    good = (
        1 <= n <= len(ls) and text != ls[n - 1] and text.count("\n") <= 2 and syntax.better(x.code, x.language, n, text)
    )
    return {"why": r["why"], "fix": {"line": n, "old": ls[n - 1], "text": text} if good else None}


@router.post("/api/questions/{qid}/tests")
def add_tests(qid: str, p: Paste):
    """Examples you copied from the question page. They are stored in your own database only."""
    known(qid)
    try:
        found = examples(p.text)
    except Problem as e:
        raise HTTPException(400, str(e)) from None
    g = content.guide(qid)
    if g and any(len(args) != len(g["sample"]) for args, _ in found):
        raise HTTPException(
            400, f"This question takes {len(g['sample'])} inputs here, in this shape: {json.dumps(g['sample'])}"
        )
    with db.session() as con:
        workspace.add_tests(con, qid, found)
        return workspace.tests(con, qid)


@router.delete("/api/questions/{qid}/tests/{tid}")
def remove_test(qid: str, tid: int):
    with db.session() as con:
        workspace.remove_test(con, qid, tid)
        return workspace.tests(con, qid)


@router.post("/api/questions/{qid}/coach")
def coach(qid: str, c: Coach):
    q = known(qid)
    g = content.guide(qid)
    facts = {
        "question": q["title"],
        "difficulty": q["difficulty"],
        "language": "C++" if c.language == "cpp" else "Python",
        "minutes": c.minutes,
        "their_code": "\n".join(f"{i}: {x}" for i, x in enumerate(c.code.split("\n"), 1)),
        "last_run": c.result,
        "already_said": c.said[:3],
        "their_question": c.question,
    }
    if g:
        a = g["approaches"][-1]
        facts |= {"what_it_asks": g["summary"], "tested_solution": a[c.language]}
    else:
        facts["note"] = (
            "There is no written guide. If you do not know this exact question well, coach only on the code itself."
        )
    try:
        r = tutor.comment({k: v for k, v in facts.items() if v}, c.want)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from None
    return {"mood": r["mood"], "say": r["say"], "line": r["line"], "fixes": edits.usable(c.code, r["edits"])}


class Change(BaseModel):
    line: int = Field(ge=1)
    text: str = Field(max_length=2000)


class Proof(Draft):
    fixes: list[Change] = Field(min_length=1, max_length=4)
    beat: int = Field(ge=0)


@router.post("/api/questions/{qid}/prove")
def prove(qid: str, x: Proof):
    """Runs the tests with a suggested correction in place. The editor offers it only if more of them pass."""
    known(qid)
    with db.session() as con:
        mine = workspace.cases(con, qid)
    try:
        r = judge.test(qid, edits.apply(x.code, [f.model_dump() for f in x.fixes]), x.language, mine)
    except Problem:
        return {"ok": False, "passed": 0, "total": 0}
    return {"ok": r["passed"] > x.beat, "passed": r["passed"], "total": r["total"]}
