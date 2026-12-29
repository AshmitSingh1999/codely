"""Numbers for the Progress page and the Excel export."""

import io

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from ..core import db
from . import planner

MISTAKES = {
    "PATTERN": "Did not see the pattern",
    "MISFIRE": "Picked the wrong pattern",
    "TRANSLATE": "Knew it, could not code it",
    "EDGE": "Missed an edge case",
    "COMPLEXITY": "Too slow or too much memory",
}


def summary(con, today):
    t = db.one(
        con,
        """SELECT COUNT(DISTINCT question_id) solved, AVG(minutes) avg_minutes,
                       AVG(outcome='cold')*100.0 cold FROM attempts""",
    )
    d = today.isoformat()
    return {
        **t,
        "due": db.one(con, "SELECT COUNT(*) n FROM reviews WHERE due<=?", d)["n"],
        "scheduled": db.one(
            con, "SELECT COUNT(*) n FROM queue WHERE kind='question' AND status!='dropped' AND priority!=4"
        )["n"],
        "pace": planner.pace(con, today),
        "mistakes": {m: db.one(con, "SELECT COUNT(*) n FROM attempts WHERE mistake=?", m)["n"] for m in MISTAKES},
        "topics": db.rows(
            con,
            """SELECT q.topic,COUNT(DISTINCT q.id) planned,COUNT(DISTINCT a.question_id) solved,
                COUNT(a.id) attempts,COALESCE(SUM(a.outcome='cold'),0) cold FROM questions q
                JOIN queue k ON k.kind='question' AND k.ref=q.id AND k.status!='dropped' AND k.priority!=4
                LEFT JOIN attempts a ON a.question_id=q.id GROUP BY q.topic ORDER BY planned DESC""",
        ),
        "upcoming": db.rows(
            con,
            "SELECT q.id,q.title,q.topic,r.due FROM reviews r JOIN questions q ON q.id=r.question_id ORDER BY r.due LIMIT 10",
        ),
        "patterns": db.rows(
            con,
            """SELECT p.id,p.topic,p.name,p.tier,COUNT(k.question_id) picks,COUNT(r.question_id) tried,
                MIN(COALESCE(r.streak,-1)) low,EXISTS(SELECT 1 FROM queue l WHERE l.kind='lesson' AND l.ref=p.id AND l.status='done') read
                FROM patterns p LEFT JOIN picks k ON k.pattern_id=p.id LEFT JOIN reviews r ON r.question_id=k.question_id
                WHERE p.in_sheet=1 GROUP BY p.id ORDER BY p.tier,p.seq""",
        ),
        "daily": db.rows(con, "SELECT date,COUNT(*) n,SUM(minutes) minutes FROM attempts GROUP BY date ORDER BY date"),
    }


def workbook():
    """Everything you did, as the bytes of an Excel file."""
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
            "My code": "SELECT q.title Problem,d.language Language,d.code Code,substr(d.updated,1,19) Updated FROM drafts d JOIN questions q ON q.id=d.question_id ORDER BY q.row",
        }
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
    return buf.getvalue()
