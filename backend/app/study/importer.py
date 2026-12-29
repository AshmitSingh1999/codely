"""One-time import of the tracker workbook. Safe to re-run: progress tables are never touched."""

import re
from pathlib import Path

import openpyxl

from ..core import db
from . import curation

NON_TOPIC = {"Dashboard", "Plan", "Patterns", "Helper", "All Problems"}
SETS = ("Basics", "Core", "Depth", "Optional")
EXPECT = {
    "planned": 350,
    "all": 753,
    "patterns": 113,
    "topics": 18,
    "Basics": 80,
    "Core": 140,
    "Depth": 80,
    "Optional": 50,
}
LATER = 4  # queue priority of questions beyond the month's must-dos
MINUTES = {"Easy": 20, "Medium": 35, "Hard": 50}


class ImportMismatch(Exception):
    pass


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def question_id(url, title):
    m = re.search(r"leetcode\.com/problems/([^/?#]+)", url or "")
    return m.group(1) if m else slugify(title)


def parse(path):
    wb = openpyxl.load_workbook(path)
    planned, topics = [], []
    for ws in wb:
        if ws.title in NON_TOPIC:
            continue
        topics.append(ws.title)
        section = None
        for r in ws.iter_rows(min_row=3):
            v = [c.value for c in r]
            if not v[1]:
                if v[0] in SETS:
                    section = v[0]
                continue
            planned.append(
                dict(
                    lc=str(v[0]),
                    title=v[1],
                    difficulty=v[2],
                    pattern=v[3],
                    topic=ws.title,
                    section=section,
                    note=v[13],
                    url=r[1].hyperlink.target,
                )
            )
    patterns = [
        dict(topic=r[0], name=r[1], spot=r[2], action=r[3], cost=r[4])
        for r in wb["Patterns"].iter_rows(min_row=3, values_only=True)
        if r[1]
    ]
    allq = []
    ws = wb["All Problems"]
    header = next(i for i, r in enumerate(ws.iter_rows(values_only=True), 1) if r[0] == "LC #")
    for r in ws.iter_rows(min_row=header + 1):
        v = [c.value for c in r]
        if v[1]:
            link = next((c.hyperlink.target for c in r if c.hyperlink), None)
            allq.append(
                dict(lc=str(v[0]), title=v[1], topic=v[2], pattern=v[3], difficulty=v[4], section=v[5], url=link)
            )
    got = {
        "planned": len(planned),
        "all": len(allq),
        "patterns": len(patterns),
        "topics": len(topics),
        **{s: sum(q["section"] == s for q in planned) for s in SETS},
    }
    if got != EXPECT:
        raise ImportMismatch(f"expected {EXPECT}, got {got}")
    return planned, patterns, allq


def run(con, path):
    con.executescript(db.SCHEMA)
    planned, patterns, allq = parse(path)
    pid = lambda t, p: slugify(f"{t} {p}")
    curated = {(t, p): i for i, (t, p, *_) in enumerate(curation.TIER_A + curation.TIER_B)}
    tier_a = {(t, p) for t, p, *_ in curation.TIER_A}
    for i, p in enumerate(patterns):
        k = (p["topic"], p["name"])
        tier = "A" if k in tier_a else "B" if k in curated else "C"
        con.execute(
            "INSERT OR IGNORE INTO patterns VALUES(?,?,?,?,?,?,?,?,1)",
            (pid(*k), *k, p["spot"], p["action"], p["cost"], tier, curated.get(k, 1000 + i)),
        )
    unknown = set(curated) - {(p["topic"], p["name"]) for p in patterns}
    if unknown:
        raise ImportMismatch(f"curated patterns missing from the sheet: {unknown}")
    notes = {(q["topic"], q["title"]): q["note"] for q in planned}
    for i, q in enumerate(allq):
        k = (q["topic"], q["pattern"])
        con.execute(
            "INSERT OR IGNORE INTO patterns(id,topic,name,tier,seq,in_sheet) VALUES(?,?,?,'C',?,0)",
            (pid(*k), *k, 2000 + i),
        )
        note = notes.get((q["topic"], q["title"]))
        con.execute(
            "INSERT OR IGNORE INTO questions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                question_id(q["url"], q["title"]),
                q["lc"],
                q["title"],
                q["url"],
                q["topic"],
                pid(*k),
                q["difficulty"],
                q["section"],
                note,
                int("LeetCode Premium" in (note or "")),
                i,
            ),
        )
    n = con.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    if n != EXPECT["all"]:
        raise ImportMismatch(f"question ids collide: {n} of {EXPECT['all']} stored")
    if not con.execute("SELECT 1 FROM picks LIMIT 1").fetchone():
        for t, p, basics, *hard in curation.TIER_A + curation.TIER_B:
            nums = [(x, "basic") for x in basics] + [(x, "hard") for x in hard if x]
            for pos, (num, role) in enumerate(nums):
                col = "title" if isinstance(num, str) else "lc"
                q = db.one(
                    con,
                    f"SELECT id,difficulty,pattern_id FROM questions WHERE {col}=? AND section!='Not in plan'",
                    str(num),
                )
                if not q or q["pattern_id"] != pid(t, p):
                    raise ImportMismatch(f"pick {num} is not a planned question of {t} / {p}")
                if role == "hard" and q["difficulty"] != "Hard":
                    role = "stretch"
                con.execute("INSERT INTO picks VALUES(?,?,?,?)", (pid(t, p), q["id"], role, pos))
    build_dsa_queue(con)


def build_dsa_queue(con):
    """Lesson then picks, tier by tier, then every other planned question (priority 4: after the month).
    Rebuildable: keeps the status of existing rows, and the place of anything you added (priority 9)."""
    seq, keep, rows = 0, [], []
    tried = {r["question_id"] for r in db.rows(con, "SELECT question_id FROM reviews")}  # already in the review cycle
    pats = db.rows(con, "SELECT * FROM patterns WHERE in_sheet=1 ORDER BY tier, seq")
    for p in pats:
        prio = "ABC".index(p["tier"]) + 1
        items = [("lesson", p["id"], f"{p['topic']}: {p['name']}", 10, prio)]
        limit = {"A": 9, "B": 1, "C": 0}[p["tier"]]
        for q in db.rows(
            con,
            """SELECT k.role,q.* FROM picks k JOIN questions q ON q.id=k.question_id
                                 WHERE k.pattern_id=? ORDER BY k.pos LIMIT ?""",
            p["id"],
            limit,
        ):
            items.append(("question", q["id"], q["title"], MINUTES[q["difficulty"]], prio))
        rows += items
    chosen = {r[1] for r in rows if r[0] == "question"}
    for p in pats:
        for q in db.rows(
            con, "SELECT * FROM questions WHERE pattern_id=? AND section!='Not in plan' ORDER BY row", p["id"]
        ):
            if q["id"] not in chosen:
                rows.append(("question", q["id"], q["title"], MINUTES[q["difficulty"]], LATER))
    for kind, ref, title, mins, pr in rows:
        seq += 1
        keep.append((kind, ref))
        con.execute(
            """INSERT INTO queue(track,kind,ref,title,minutes,priority,seq,status) VALUES('dsa',?,?,?,?,?,?,?)
                       ON CONFLICT(kind,ref) DO UPDATE SET priority=excluded.priority, seq=excluded.seq WHERE priority!=9""",
            (kind, ref, title, mins, pr, seq, "done" if kind == "question" and ref in tried else "todo"),
        )
    for r in db.rows(con, "SELECT id,kind,ref FROM queue WHERE track='dsa' AND status='todo' AND priority<9"):
        if (r["kind"], r["ref"]) not in keep:
            con.execute("DELETE FROM queue WHERE id=?", (r["id"],))


if __name__ == "__main__":
    with db.session() as c:
        run(c, Path(db.CONTENT / "tracker.xlsx"))
        print(db.rows(c, "SELECT tier,COUNT(*) n FROM patterns WHERE in_sheet=1 GROUP BY tier"))
        print(db.rows(c, "SELECT kind,priority,COUNT(*) n,SUM(minutes)/60.0 h FROM queue GROUP BY 1,2"))
        print(db.rows(c, "SELECT role,COUNT(*) n FROM picks GROUP BY 1"))
