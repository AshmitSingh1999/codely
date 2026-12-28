"""HTTP API. Listens on 127.0.0.1 only (see start.sh and docker/run.sh)."""
import io
import json
import re
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import agent, catalog, db, importer, judge, planner, reviews, syntax, tracer

MISTAKES = {"PATTERN": "Did not see the pattern", "MISFIRE": "Picked the wrong pattern", "TRANSLATE": "Knew it, could not code it",
            "EDGE": "Missed an edge case", "COMPLEXITY": "Too slow or too much memory"}


@asynccontextmanager
async def lifespan(_):
    with db.session() as con:
        con.executescript(db.SCHEMA)
        if not db.one(con, "SELECT 1 x FROM questions LIMIT 1"):
            importer.run(con, db.CONTENT / "tracker.xlsx")
            if date.today() > planner.START:  # installed later: a 30-day plan from today
                planner.set_dates(con, date.today(), date.today() + timedelta(days=29))
        planner.retire_other_tracks(con)
        importer.build_dsa_queue(con)  # picks up queue changes from newer versions; keeps progress
    agent.recover()
    yield


ZONE = ContextVar("zone", default=None)  # the browser's time zone; in Docker the server's own clock is UTC


app = FastAPI(title="Codely", lifespan=lifespan)


@app.middleware("http")
async def local_only(req: Request, call_next):
    """Refuse other sites' pages talking to this server through the browser."""
    host = (req.headers.get("host") or "").split(":")[0]
    origin = req.headers.get("origin")
    if host not in ("127.0.0.1", "localhost", "testserver") or (origin and not re.fullmatch(r"http://(127\.0\.0\.1|localhost)(:\d+)?", origin)):
        return JSONResponse({"detail": "This app only answers its own pages."}, 403)
    try:
        ZONE.set(ZoneInfo(req.headers.get("x-timezone") or ""))
    except (ValueError, OSError, LookupError):
        ZONE.set(None)
    return await call_next(req)


def today():
    return datetime.now(ZONE.get()).date()


def missing(what):
    raise HTTPException(404, f"{what} not found")


# ---------- setup and settings ----------
class Settings(BaseModel):
    language: Literal["python", "cpp"] | None = None
    hours: float | None = Field(None, ge=1, le=14)
    start: date | None = None
    end: date | None = None


@app.get("/api/settings")
def settings():
    with db.session() as con:
        s, e = planner.dates(con)
        return {"language": db.get_setting(con, "language"), "hours": float(db.get_setting(con, "hours", planner.DEFAULT_HOURS)),
                "start": s.isoformat(), "end": e.isoformat(), "mistakes": MISTAKES}


@app.put("/api/settings")
def save_settings(s: Settings):
    with db.session() as con:
        if s.start or s.end:
            a, b = planner.dates(con)
            a, b = s.start or a, s.end or b
            if not 6 <= (b - a).days <= 365:
                raise HTTPException(400, "The plan must be between 7 days and a year long.")
            planner.set_dates(con, a, b)
        for k, v in s.model_dump(exclude_none=True, exclude={"start", "end"}).items():
            db.set_setting(con, k, v)
    return settings()


# ---------- planning ----------
class CheckIn(BaseModel):
    hours: float = Field(ge=0.5, le=14)


class Ids(BaseModel):
    ids: list[int]


class Item(BaseModel):
    kind: str
    ref: str
    done: bool = True


@app.get("/api/today")
def get_today():
    with db.session() as con:
        d = today()
        start, _ = planner.dates(con)
        first = max(d, start)
        out = planner.get_day(con, first)
        for i in out["items"]:
            if i["kind"] == "question" or i["kind"] == "review":
                q = db.one(con, "SELECT difficulty,topic,url FROM questions WHERE id=?", i["ref"])
                i.update(q or {})
        out.update(starts_in=max(0, (start - d).days), pace=planner.pace(con, d),
                   due=len(planner._due(con, first)), proposal=planner.drop_proposal(con, first))
        if out["hours"] is None:
            cal = planner.forecast(con, first)
            out["preview"] = next((x["items"] for x in cal["calendar"] + cal["later"]), [])
        return out


@app.post("/api/today/check-in")
def check_in(c: CheckIn):
    with db.session() as con:
        start, _ = planner.dates(con)
        planner.check_in(con, max(today(), start), c.hours)
    return get_today()


@app.post("/api/items/complete")
def complete(i: Item):
    if i.kind in ("question", "review"):
        raise HTTPException(400, "Log an attempt to complete this.")
    with db.session() as con:
        start, _ = planner.dates(con)
        (planner.complete if i.done else planner.uncomplete)(con, i.kind, i.ref, max(today(), start))
    return {"ok": True}


@app.get("/api/plan")
def plan():
    with db.session() as con:
        start, _ = planner.dates(con)
        d = max(today(), start)
        f = planner.forecast(con, d)
        return {**f, "today": d.isoformat(), "proposal": planner.drop_proposal(con, d), "pace": planner.pace(con, today()),
                "dropped": db.rows(con, "SELECT * FROM queue WHERE status='dropped' ORDER BY seq")}


@app.post("/api/plan/drop")
def drop(x: Ids):
    with db.session() as con:
        planner.drop(con, x.ids)
    return plan()


@app.post("/api/plan/restore")
def restore(x: Ids):
    with db.session() as con:
        planner.restore(con, x.ids)
    return plan()


# ---------- patterns and questions ----------
STATUS = """CASE WHEN r.question_id IS NULL THEN 'new' WHEN r.streak>=2 THEN 'solid' WHEN r.streak=1 THEN 'learning' ELSE 'shaky' END"""


@app.get("/api/patterns")
def patterns():
    with db.session() as con:
        ps = db.rows(con, """SELECT p.id,p.topic,p.name,p.spot,p.tier,p.seq,
              (SELECT COUNT(*) FROM questions q WHERE q.pattern_id=p.id AND q.section!='Not in plan') planned,
              (SELECT COUNT(*) FROM questions q JOIN reviews r ON r.question_id=q.id WHERE q.pattern_id=p.id) solved,
              (SELECT COUNT(*) FROM picks k WHERE k.pattern_id=p.id) picks,
              (SELECT COUNT(*) FROM picks k JOIN reviews r ON r.question_id=k.question_id WHERE k.pattern_id=p.id) picks_done
              FROM patterns p WHERE p.in_sheet=1 ORDER BY p.tier,p.seq""")
        for p in ps:
            p["has_lesson"] = (db.CONTENT / "patterns" / f"{p['id']}.json").exists()
        return ps


def _with_status(con, qs):
    for q in qs:
        r = db.one(con, f"SELECT {STATUS} s, r.due FROM questions q LEFT JOIN reviews r ON r.question_id=q.id WHERE q.id=?", q["id"])
        g = catalog.load("dsa", q["id"])
        q.update(status=r["s"], due=r["due"], guide="ready" if g and g["verified"] else "flagged" if g else "none")
    return qs


@app.get("/api/patterns/{pid}")
def pattern(pid: str):
    with db.session() as con:
        p = db.one(con, "SELECT * FROM patterns WHERE id=?", pid) or missing("Pattern")
        return {**p, "lesson": catalog.load("patterns", pid), "cards": catalog.load("cards", pid) or {}, "questions": _with_status(con, catalog.related(con, pid)),
                "note": note_body(con, "pattern", pid),
                "done": bool(db.one(con, "SELECT 1 x FROM queue WHERE kind='lesson' AND ref=? AND status='done'", pid))}


class Tier(BaseModel):
    tier: Literal["A", "B", "C"]


@app.put("/api/patterns/{pid}/tier")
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


@app.get("/api/questions")
def questions(q: str = ""):
    with db.session() as con:
        like = f"%{q.strip()}%"
        return _with_status(con, db.rows(con, f"""SELECT q.id,q.lc,q.title,q.topic,q.difficulty,q.section,q.pattern_id,p.name pattern
            FROM questions q JOIN patterns p ON p.id=q.pattern_id WHERE q.title LIKE ? OR q.lc=? OR q.topic LIKE ? OR p.name LIKE ?
            ORDER BY {catalog.ORDER},q.row LIMIT 60""", like, q.strip(), like, like))


@app.get("/api/questions/{qid}")
def question(qid: str):
    with db.session() as con:
        q = db.one(con, """SELECT q.*,p.name pattern,p.spot,p.action,p.cost FROM questions q JOIN patterns p ON p.id=q.pattern_id
                           WHERE q.id=?""", qid) or missing("Question")
        g = catalog.load("dsa", qid)
        if g:
            for k in ("gen", "check", "py_driver", "cpp_driver"):
                g.pop(k, None)
        drafts = {r["language"]: {"code": r["code"], "seen": r["updated"]} for r in db.rows(con, "SELECT language,code,updated FROM drafts WHERE question_id=?", qid)}
        return {**_with_status(con, [q])[0], "content": g, "card": (catalog.load("cards", q["pattern_id"]) or {}).get(qid), "note_mine": note_body(con, "question", qid),
                "starters": judge.starters(qid), "drafts": drafts, "tests": my_tests(con, qid),
                "review": db.one(con, "SELECT * FROM reviews WHERE question_id=?", qid),
                "attempts": db.rows(con, "SELECT * FROM attempts WHERE question_id=? ORDER BY id DESC", qid)}


class Attempt(BaseModel):
    minutes: float = Field(gt=0, le=600)
    outcome: Literal["cold", "hint", "failed"]
    hint_level: int = Field(0, ge=0, le=4)
    mistake: Literal["PATTERN", "MISFIRE", "TRANSLATE", "EDGE", "COMPLEXITY"] | None = None
    trigger_note: str = ""
    note: str = ""


@app.post("/api/questions/{qid}/attempts")
def log_attempt(qid: str, a: Attempt):
    with db.session() as con:
        q = db.one(con, "SELECT * FROM questions WHERE id=?", qid) or missing("Question")
        start, end = planner.dates(con)
        seen = db.one(con, "SELECT 1 x FROM reviews WHERE question_id=?", qid)
        con.execute("""INSERT INTO attempts(question_id,date,minutes,outcome,hint_level,mistake,trigger_note,note,is_review)
                       VALUES(?,?,?,?,?,?,?,?,?)""", (qid, today().isoformat(), a.minutes, a.outcome, a.hint_level, a.mistake,
                                                       a.trigger_note, a.note, int(bool(seen))))
        r = reviews.record(con, qid, q["difficulty"], a.outcome, a.minutes, today(), end)
        d = max(today(), start)
        planner.complete(con, "question", qid, d)
        planner.complete(con, "review", qid, d)
        return r


class TraceIn(BaseModel):
    approach: int = Field(ge=0)
    args: list


@app.post("/api/questions/{qid}/trace")
def trace(qid: str, t: TraceIn):
    g = catalog.load("dsa", qid) or missing("Guide")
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


# ---------- the editor ----------
Lang = Literal["python", "cpp"]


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


def my_tests(con, qid):
    return [{"id": r["id"], "args": json.loads(r["args"]), "want": json.loads(r["want"])} for r in db.rows(con, "SELECT * FROM mytests WHERE question_id=? ORDER BY id", qid)]


def known(qid):
    with db.session() as con:
        return db.one(con, "SELECT q.*,p.name pattern FROM questions q JOIN patterns p ON p.id=q.pattern_id WHERE q.id=?", qid) or missing("Question")


@app.put("/api/questions/{qid}/draft")
def save_draft(qid: str, d: Save):
    """Refuses to write over newer code from another tab."""
    known(qid)
    with db.session() as con:
        old = db.one(con, "SELECT code,updated FROM drafts WHERE question_id=? AND language=?", qid, d.language)
        if old and d.tab and not d.force and old["updated"] != d.seen and old["updated"].partition("|")[2] != d.tab and old["code"] != d.code:
            raise HTTPException(409, "This code was changed in another tab.")
        if d.code.strip() in ("", judge.starters(qid)[d.language].strip()):
            con.execute("DELETE FROM drafts WHERE question_id=? AND language=?", (qid, d.language))
        else:
            con.execute("INSERT INTO drafts VALUES(?,?,?,?) ON CONFLICT(question_id,language) DO UPDATE SET code=excluded.code,updated=excluded.updated",
                        (qid, d.language, d.code, f"{datetime.now().isoformat()}|{d.tab}"))
    return {"ok": True}


@app.post("/api/questions/{qid}/live")
def run_live(qid: str, x: Live):
    known(qid)
    if len(json.dumps(x.args)) > 4000:
        raise HTTPException(400, "That input is too long to follow step by step. Keep it small.")
    g = catalog.load("dsa", qid)
    if g and g["verified"] and len(x.args) != len(g["sample"]):
        raise HTTPException(400, f"This question takes {len(g['sample'])} input{'s' if len(g['sample']) > 1 else ''}, one per line, but got {len(x.args)}.")
    try:
        return judge.live(qid, x.code, x.language, x.args)
    except judge.Problem as e:
        return {"steps": [], "result": None, "truncated": False, "error": str(e), "line": e.lines[0]["line"] if e.lines else None, "problems": e.lines, "printed": "", "view": {}}


@app.post("/api/questions/{qid}/test")
def run_tests(qid: str, x: Draft):
    known(qid)
    with db.session() as con:
        mine = [(t["args"], t["want"]) for t in my_tests(con, qid)]
    try:
        return judge.test(qid, x.code, x.language, mine)
    except judge.Problem as e:
        return {"passed": 0, "total": 0, "cases": [], "fail": None, "error": str(e), "line": e.lines[0]["line"] if e.lines else None, "problems": e.lines, "printed": ""}


@app.post("/api/check")
def check(x: Draft):
    """Also gets Claude ready, so that a comment comes quickly; that costs nothing."""
    if x.warm:
        agent.warm()
    try:
        return syntax.check(x.code, x.language)
    except judge.Problem:
        return []


class Broken(Draft):
    line: int = Field(ge=1)
    message: str = Field(max_length=500)


@app.post("/api/fix")
def fix(x: Broken):
    """For errors the compiler has no fix for. The suggestion is tried first and thrown away if it does not help."""
    ls = x.code.split("\n")
    try:
        r = agent.fix_line({"language": "C++" if x.language == "cpp" else "Python", "error": f"line {x.line}: {x.message}",
                            "code": "\n".join(f"{i}: {s}" for i, s in enumerate(ls, 1))})
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from None
    n, text = r["line"], r["text"].rstrip()
    good = 1 <= n <= len(ls) and text != ls[n - 1] and text.count("\n") <= 2 and syntax.better(x.code, x.language, n, text)
    return {"why": r["why"], "fix": {"line": n, "old": ls[n - 1], "text": text} if good else None}


@app.post("/api/questions/{qid}/tests")
def add_tests(qid: str, p: Paste):
    """Examples you copied from the question page. They are stored in your own database only."""
    known(qid)
    try:
        got = judge.examples(p.text)
    except judge.Problem as e:
        raise HTTPException(400, str(e)) from None
    g = catalog.load("dsa", qid)
    if g and g["verified"] and any(len(a) != len(g["sample"]) for a, _ in got):
        raise HTTPException(400, f"This question takes {len(g['sample'])} inputs here, in this shape: {json.dumps(g['sample'])}")
    with db.session() as con:
        have = [(t["args"], t["want"]) for t in my_tests(con, qid)]
        for a, w in got:
            if (a, w) not in have and len(have) < 50:
                con.execute("INSERT INTO mytests(question_id,args,want) VALUES(?,?,?)", (qid, json.dumps(a), json.dumps(w)))
                have.append((a, w))
        return my_tests(con, qid)


@app.delete("/api/questions/{qid}/tests/{tid}")
def remove_test(qid: str, tid: int):
    with db.session() as con:
        con.execute("DELETE FROM mytests WHERE id=? AND question_id=?", (tid, qid))
        return my_tests(con, qid)


@app.post("/api/questions/{qid}/coach")
def coach(qid: str, c: Coach):
    q = known(qid)
    g = catalog.load("dsa", qid)
    g = g if g and g["verified"] else None
    facts = {"question": q["title"], "difficulty": q["difficulty"], "language": "C++" if c.language == "cpp" else "Python", "minutes": c.minutes,
             "their_code": "\n".join(f"{i}: {x}" for i, x in enumerate(c.code.split("\n"), 1)), "last_run": c.result, "already_said": c.said[:3], "their_question": c.question}
    if g:
        a = g["approaches"][-1]
        facts |= {"what_it_asks": g["summary"], "tested_solution": a[c.language]}
    else:
        facts["note"] = "There is no written guide. If you do not know this exact question well, coach only on the code itself."
    try:
        r = agent.coach({k: v for k, v in facts.items() if v}, c.want)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from None
    ls, fixes = c.code.split("\n"), {}
    for e in r["edits"]:
        n, text = (e.get("line"), e.get("text")) if isinstance(e, dict) else (None, None)
        if isinstance(n, int) and isinstance(text, str) and 1 <= n <= len(ls) and text.rstrip() != ls[n - 1].rstrip():
            fixes[n] = {"line": n, "old": ls[n - 1], "text": text.rstrip()}
    return {"mood": r["mood"], "say": r["say"], "line": r["line"], "fixes": list(fixes.values()) if len(fixes) <= 4 else []}


class Change(BaseModel):
    line: int = Field(ge=1)
    text: str = Field(max_length=2000)


class Proof(Draft):
    fixes: list[Change] = Field(min_length=1, max_length=4)
    beat: int = Field(ge=0)


@app.post("/api/questions/{qid}/prove")
def prove(qid: str, x: Proof):
    """Runs the tests with a suggested correction in place. The editor offers it only if more of them pass."""
    known(qid)
    ls = x.code.split("\n")
    for f in x.fixes:
        if f.line <= len(ls):
            ls[f.line - 1] = f.text
    with db.session() as con:
        mine = [(t["args"], t["want"]) for t in my_tests(con, qid)]
    try:
        r = judge.test(qid, "\n".join(ls), x.language, mine)
    except judge.Problem:
        return {"ok": False, "passed": 0, "total": 0}
    return {"ok": r["passed"] > x.beat, "passed": r["passed"], "total": r["total"]}


# ---------- notes and canvases ----------
class Body(BaseModel):
    body: str = Field(max_length=200_000)


def note_body(con, kind, ref):
    r = db.one(con, "SELECT body FROM notes WHERE kind=? AND ref=?", kind, ref)
    return r["body"] if r else ""


@app.get("/api/notes/{kind}")
def notes(kind: str):
    with db.session() as con:
        return {r["ref"]: r["body"] for r in db.rows(con, "SELECT ref,body FROM notes WHERE kind=?", kind)}


@app.put("/api/notes/{kind}/{ref:path}")
def save_note(kind: Literal["question", "pattern"], ref: str, b: Body):
    with db.session() as con:
        con.execute("""INSERT INTO notes VALUES(?,?,?,?) ON CONFLICT(kind,ref) DO UPDATE SET body=excluded.body,updated=excluded.updated""",
                    (kind, ref, b.body, datetime.now().isoformat(timespec="seconds")))
    return {"ok": True}


def tree_for(con, pid):
    """Generated relations. Without a written lesson, every question hangs off the first must-do."""
    qs = _with_status(con, catalog.related(con, pid))
    les = catalog.load("patterns", pid)
    if les:
        return qs, les["base"], les["relations"]
    return qs, qs[0]["id"], [{"from": qs[0]["id"], "to": q["id"], "change": ""} for q in qs[1:]]


def best(qid):
    """Cost of the final approach and how much its guide was tested."""
    g = catalog.load("dsa", qid)
    if not g or not g["verified"]:
        return {}
    a = g["approaches"][-1]
    return {"time": a["time"], "space": a["space"], "tested": sum((g.get("tested") or {}).values())}


@app.get("/api/canvas/{scope}/{ref}")
def canvas(scope: Literal["pattern", "topic"], ref: str):
    with db.session() as con:
        if scope == "pattern":
            p = db.one(con, "SELECT * FROM patterns WHERE id=?", ref) or missing("Pattern")
            title, groups = p["name"], [p]
        else:
            groups = [p for p in db.rows(con, "SELECT * FROM patterns WHERE in_sheet=1 ORDER BY tier,seq") if importer.slugify(p["topic"]) == ref]
            title = groups[0]["topic"] if groups else missing("Topic")
        gen = []
        for p in groups:
            cards = catalog.load("cards", p["id"]) or {}
            qs, base, rel = tree_for(con, p["id"])
            if scope == "topic":  # keep the topic map readable: planned questions only
                keep = {q["id"] for q in qs if q["section"] != "Not in plan"}
                qs = [q for q in qs if q["id"] in keep]
                up = {r["to"]: r for r in rel}
                fixed = []
                for q in qs:
                    if q["id"] == base or q["id"] not in up:
                        continue
                    r = up[q["id"]]
                    src = r["from"]
                    while src not in keep and src in up:
                        src = up[src]["from"]
                    if src in keep:
                        fixed.append({**r, "from": src})
                rel = fixed
            gen.append({"id": p["id"], "name": p["name"], "tier": p["tier"], "spot": p["spot"], "base": base, "relations": rel,
                        "questions": [{**{k: q[k] for k in ("id", "lc", "title", "difficulty", "section", "role", "status", "guide")},
                                       "card": cards.get(q["id"]), **best(q["id"])} for q in qs]})
        r = db.one(con, "SELECT data FROM canvases WHERE id=?", f"{scope}/{ref}")
        return {"title": title, "groups": gen, "saved": json.loads(r["data"]) if r else None}


class Canvas(BaseModel):
    data: dict


@app.put("/api/canvas/{scope}/{ref}")
def save_canvas(scope: Literal["pattern", "topic"], ref: str, c: Canvas):
    blob = json.dumps(c.data)
    if len(blob) > 3_000_000:
        raise HTTPException(400, "This canvas is too large to save.")
    with db.session() as con:
        con.execute("INSERT INTO canvases VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,updated=excluded.updated",
                    (f"{scope}/{ref}", blob, datetime.now().isoformat(timespec="seconds")))
    return {"ok": True}


@app.delete("/api/canvas/{scope}/{ref}")
def reset_canvas(scope: Literal["pattern", "topic"], ref: str):
    with db.session() as con:
        con.execute("DELETE FROM canvases WHERE id=?", (f"{scope}/{ref}",))
    return {"ok": True}


# ---------- dashboard and export ----------
@app.get("/api/dashboard")
def dashboard():
    with db.session() as con:
        t = db.one(con, """SELECT COUNT(DISTINCT question_id) solved, AVG(minutes) avg_minutes,
                           AVG(outcome='cold')*100.0 cold FROM attempts""")
        d = today().isoformat()
        return {**t, "due": db.one(con, "SELECT COUNT(*) n FROM reviews WHERE due<=?", d)["n"],
                "scheduled": db.one(con, "SELECT COUNT(*) n FROM queue WHERE kind='question' AND status!='dropped' AND priority!=4")["n"],
                "pace": planner.pace(con, today()),
                "mistakes": {m: db.one(con, "SELECT COUNT(*) n FROM attempts WHERE mistake=?", m)["n"] for m in MISTAKES},
                "topics": db.rows(con, """SELECT q.topic,COUNT(DISTINCT q.id) planned,COUNT(DISTINCT a.question_id) solved,
                    COUNT(a.id) attempts,COALESCE(SUM(a.outcome='cold'),0) cold FROM questions q
                    JOIN queue k ON k.kind='question' AND k.ref=q.id AND k.status!='dropped' AND k.priority!=4
                    LEFT JOIN attempts a ON a.question_id=q.id GROUP BY q.topic ORDER BY planned DESC"""),
                "upcoming": db.rows(con, "SELECT q.id,q.title,q.topic,r.due FROM reviews r JOIN questions q ON q.id=r.question_id ORDER BY r.due LIMIT 10"),
                "patterns": db.rows(con, """SELECT p.id,p.topic,p.name,p.tier,COUNT(k.question_id) picks,COUNT(r.question_id) tried,
                    MIN(COALESCE(r.streak,-1)) low,EXISTS(SELECT 1 FROM queue l WHERE l.kind='lesson' AND l.ref=p.id AND l.status='done') read
                    FROM patterns p LEFT JOIN picks k ON k.pattern_id=p.id LEFT JOIN reviews r ON r.question_id=k.question_id
                    WHERE p.in_sheet=1 GROUP BY p.id ORDER BY p.tier,p.seq"""),
                "daily": db.rows(con, "SELECT date,COUNT(*) n,SUM(minutes) minutes FROM attempts GROUP BY date ORDER BY date")}


@app.get("/api/export.xlsx")
def export():
    wb = openpyxl.Workbook()

    def safe(v):
        if not isinstance(v, str):
            return v
        v = ILLEGAL_CHARACTERS_RE.sub("", v)  # control characters from pasted text would break the file
        return "'" + v if v[:1] in "=+-@" and len(v) > 1 else v  # user text must not become a formula

    with db.session() as con:
        sheets = {
            "Questions": """SELECT q.lc 'LC #',q.title Problem,q.topic Topic,p.name Pattern,q.difficulty Difficulty,q.section 'Set',
                (SELECT COUNT(*) FROM attempts a WHERE a.question_id=q.id) Attempts,r.due 'Next review',r.interval 'Interval (days)',n.body Notes,q.url Link
                FROM questions q JOIN patterns p ON p.id=q.pattern_id LEFT JOIN reviews r ON r.question_id=q.id
                LEFT JOIN notes n ON n.kind='question' AND n.ref=q.id WHERE q.section!='Not in plan' OR r.question_id IS NOT NULL ORDER BY q.row""",
            "Attempts": """SELECT a.date Date,q.title Problem,a.minutes Minutes,a.outcome Outcome,a.hint_level 'Hints used',a.mistake 'Mistake type',
                a.trigger_note 'Trigger',a.note Notes FROM attempts a JOIN questions q ON q.id=a.question_id ORDER BY a.id""",
            "Notes": "SELECT kind Kind,ref Item,body Note,updated Updated FROM notes WHERE kind!='rubric' ORDER BY kind,ref",
            "My code": "SELECT q.title Problem,d.language Language,d.code Code,substr(d.updated,1,19) Updated FROM drafts d JOIN questions q ON q.id=d.question_id ORDER BY q.row"}
        wb.remove(wb.active)
        for name, sql in sheets.items():
            ws = wb.create_sheet(name)
            cur = con.execute(sql)
            ws.append([c[0] for c in cur.description])
            for r in cur:
                ws.append([safe(v) for v in r])
            ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="codely-{today().isoformat()}.xlsx"'})


# ---------- research ----------
class Research(BaseModel):
    mode: Literal["dsa", "experiences", "company"]
    company: str = Field("", max_length=80)


def _job(r):
    return {**r, "result": json.loads(r["result"]) if r["result"] else None}


@app.get("/api/research")
def digests():
    with db.session() as con:
        js = [_job(j) for j in db.rows(con, "SELECT * FROM jobs WHERE kind LIKE 'research:%' AND kind!='research:design' ORDER BY id DESC LIMIT 30")]
        added = {r["ref"] for r in db.rows(con, "SELECT ref FROM queue WHERE kind IN ('found','question') AND priority!=4 AND status!='dropped'")}
        for j in js:
            for i, f in enumerate((j["result"] or {}).get("findings", [])):
                f["added"] = found_ref(con, j["id"], i, f)[1] in added
        return js


@app.post("/api/research")
def run_research(r: Research):
    if r.mode == "company" and not r.company.strip():
        raise HTTPException(400, "Type a company name first.")
    with db.session() as con:
        if db.one(con, "SELECT 1 x FROM jobs WHERE status='running' AND kind LIKE 'research:%'"):
            raise HTTPException(409, "A research run is already in progress.")
    return {"id": agent.research(r.mode, r.company.strip(), today().isoformat())}


def found_ref(con, job, i, f):
    m = re.search(r"leetcode\.com/problems/([^/?#]+)", f.get("leetcode_url") or "")
    if m and db.one(con, "SELECT 1 x FROM questions WHERE id=?", m.group(1)):
        return "question", m.group(1)
    return "found", f"{job}-{i}"


class Add(BaseModel):
    job: int
    index: int = Field(ge=0)


@app.post("/api/research/add")
def add_finding(a: Add):
    with db.session() as con:
        j = db.one(con, "SELECT * FROM jobs WHERE id=? AND status='done'", a.job) or missing("Digest")
        fs = json.loads(j["result"]).get("findings", [])
        f = fs[a.index] if a.index < len(fs) else missing("Finding")
        kind, ref = found_ref(con, a.job, a.index, f)
        q = db.one(con, "SELECT * FROM questions WHERE id=?", ref) if kind == "question" else None
        seq = db.one(con, "SELECT MIN(seq) s FROM queue WHERE status='todo'")["s"] or 1
        # Goes to the front, and survives queue rebuilds (priority 9 is skipped by them).
        con.execute("""INSERT INTO queue(track,kind,ref,title,minutes,priority,seq) VALUES(?,?,?,?,?,9,?)
                       ON CONFLICT(kind,ref) DO UPDATE SET status=CASE status WHEN 'done' THEN 'done' ELSE 'todo' END, seq=excluded.seq, priority=9""",
                    ("dsa", kind, ref, q["title"] if q else f["title"],
                     importer.MINUTES[q["difficulty"]] if q else 30, seq - 1))
        return {"kind": kind, "ref": ref}


@app.get("/api/found/{ref}")
def found(ref: str):
    job, _, i = ref.partition("-")
    with db.session() as con:
        j = db.one(con, "SELECT * FROM jobs WHERE id=?", int(job) if job.isdigit() else 0)
        fs = json.loads(j["result"])["findings"] if j and j["result"] else []
        if not i.isdigit() or int(i) >= len(fs):
            missing("Finding")
        return fs[int(i)]
