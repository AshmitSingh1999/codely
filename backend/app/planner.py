"""Builds each day, forecasts the month, and proposes (never performs) drops when work does not fit."""
import json
from datetime import date, datetime, timedelta

from . import db, importer

START, END = date(2026, 12, 29), date(2027, 1, 27)
LATER_DAYS = 1500  # safety stop for the forecast after the target date
REVIEW_MIN = 10  # recall the approach and re-code the key part, not a full re-solve
MOCK_MIN = 150
DEFAULT_HOURS = 7.0
MINUTES = {"hld_block": 45, "hld_design": 75, "lld_lesson": 45, "lld_problem": 75, "story": 15}


def dates(con):
    return (date.fromisoformat(db.get_setting(con, "start", START.isoformat())),
            date.fromisoformat(db.get_setting(con, "end", END.isoformat())))


def set_dates(con, start, end):
    """Move the plan. Stories open two weeks in, or halfway through a shorter plan."""
    db.set_setting(con, "start", start.isoformat())
    db.set_setting(con, "end", end.isoformat())
    opens = start + timedelta(days=min(14, (end - start).days // 2))
    con.execute("UPDATE queue SET not_before=? WHERE kind='story'", (opens.isoformat(),))


def day_number(d, start):
    return (d - start).days + 1


def is_light(d, start):
    return day_number(d, start) % 7 == 0


def dsa_share(d, start):
    """Weeks 1-2: 5.5h of 7h. After that: 3h of 7h."""
    return 5.5 / 7 if day_number(d, start) <= 14 else 3 / 7


def seed_design(con):
    cur = json.loads((db.CONTENT / "curriculum.json").read_text())
    start, _ = dates(con)
    week3 = (start + timedelta(days=14)).isoformat()
    lanes = {"hld": [("hld_block", *x) for x in cur["hld_block"]] + [("hld_design", *x) for x in cur["hld_design"]],
             "lld": [("lld_lesson", *x) for x in cur["lld_lesson"]] + [("lld_problem", *x) for x in cur["lld_problem"]]}
    # Alternate the two lanes by accumulated minutes so neither starves.
    used, order = {"hld": 0, "lld": 0}, []
    while any(lanes.values()):
        lane = min((k for k in lanes if lanes[k]), key=lambda k: (used[k], k))
        kind, ref, title = lanes[lane].pop(0)
        used[lane] += MINUTES[kind]
        order.append((lane, kind, ref, title, None))
    order += [("behavioral", "story", r, t, week3) for r, t in cur["story"]]
    for i, (track, kind, ref, title, nb) in enumerate(order, 1):
        # Stories jump ahead of remaining design work once week 3 opens.
        seq = 5000 + i if kind != "story" else 4000 + i
        con.execute("INSERT OR IGNORE INTO queue(track,kind,ref,title,minutes,priority,seq,not_before) VALUES(?,?,?,?,?,?,?,?)",
                    (track, kind, ref, title, MINUTES[kind], 1, seq, nb))


def _todo(con, dsa):
    op = "=" if dsa else "!="
    return db.rows(con, f"SELECT * FROM queue WHERE status='todo' AND track{op}'dsa' ORDER BY seq")


def _take(queue, budget, d):
    """Take from the front in order until the next item no longer fits."""
    out = []
    while True:
        i = next((i for i, q in enumerate(queue) if not q["not_before"] or q["not_before"] <= d.isoformat()), None)
        if i is None or queue[i]["minutes"] > budget:
            return out, budget
        budget -= queue[i]["minutes"]
        out.append(queue.pop(i))


def build_day(d, hours, start, due, dsa_q, design_q):
    """Pure: returns (items, reviews carried to tomorrow). Mutates the two queues."""
    total = hours * 60
    light = is_light(d, start)
    items = []
    if light and total >= MOCK_MIN:
        items.append(dict(track="mock", kind="mock", ref=d.isoformat(), title="Weekly mock interview", minutes=MOCK_MIN, id=None))
        total -= MOCK_MIN
    dsa = total if light else total * dsa_share(d, start)
    design = 0 if light else total - dsa
    # On short days a design session may never fit its share, so every third day it goes first (and may fill the day).
    big = next((q["minutes"] for q in design_q if not q["not_before"] or q["not_before"] <= d.isoformat()), 0)
    if not light and big > design and total > 0 and day_number(d, start) % 3 == 0:
        dsa, design = max(0, total - big), big
    # Reviews first, but they may not swallow the whole day.
    n = int(dsa * (1 if light else 0.5) // REVIEW_MIN)
    now, later = due[:n], due[n:]
    items += [dict(track="dsa", kind="review", ref=r["question_id"], title=r["title"], minutes=REVIEW_MIN, id=None) for r in now]
    dsa -= REVIEW_MIN * len(now)
    if light:
        # Catch-up time: only half is filled, the rest is slack.
        dsa = min(dsa, total / 2)
    got, left = _take(dsa_q, dsa, d)
    items += got
    if not light:
        got, left = _take(design_q, design + left, d)
        items += got
        # Whatever design cannot use goes back to DSA.
        got, _ = _take(dsa_q, left, d)
        items += got
    return items, later


def _due(con, d):
    return db.rows(con, """SELECT r.question_id,q.title,r.due FROM reviews r JOIN questions q ON q.id=r.question_id
                           WHERE r.due<=? ORDER BY r.due,r.question_id""", d.isoformat())


def check_in(con, d, hours):
    """Create or rebuild the day. Finished items stay; unfinished ones return to the queue."""
    start, _ = dates(con)
    con.execute("DELETE FROM day_items WHERE date=? AND done=0", (d.isoformat(),))
    con.execute("INSERT INTO day VALUES(?,?,?) ON CONFLICT(date) DO UPDATE SET hours=excluded.hours",
                (d.isoformat(), hours, datetime.now().isoformat(timespec="seconds")))
    done = db.rows(con, "SELECT kind,ref,minutes FROM day_items WHERE date=? AND done=1", d.isoformat())
    remaining = max(0, hours - sum(x["minutes"] for x in done) / 60)
    items, _ = build_day(d, remaining, start, _due(con, d), _todo(con, True), _todo(con, False))
    have = {(x["kind"], x["ref"]) for x in done}
    for i, it in enumerate(items, len(done)):
        if (it["kind"], it["ref"]) not in have:
            con.execute("INSERT INTO day_items(date,pos,track,kind,ref,title,minutes,queue_id) VALUES(?,?,?,?,?,?,?,?)",
                        (d.isoformat(), i, it["track"], it["kind"], it["ref"], it["title"], it["minutes"], it["id"]))
    return get_day(con, d)


def get_day(con, d):
    start, end = dates(con)
    day = db.one(con, "SELECT * FROM day WHERE date=?", d.isoformat())
    return {"date": d.isoformat(), "number": day_number(d, start), "total": day_number(end, start), "light": is_light(d, start),
            "hours": day["hours"] if day else None,
            "items": db.rows(con, "SELECT * FROM day_items WHERE date=? ORDER BY pos", d.isoformat()) if day else []}


def forecast(con, today):
    """Simulate every remaining day at default hours, assuming each new question comes back at +3 and +10 days."""
    start, end = dates(con)
    hours = float(db.get_setting(con, "hours", DEFAULT_HOURS))
    dsa_q, design_q = _todo(con, True), _todo(con, False)
    due = {}
    for r in db.rows(con, "SELECT r.question_id,q.title,r.due FROM reviews r JOIN questions q ON q.id=r.question_id"):
        due.setdefault(max(date.fromisoformat(r["due"]), today), []).append(r)
    checked = db.one(con, "SELECT hours FROM day WHERE date=?", today.isoformat())
    cal, later, carry, d, unfit = [], [], [], max(start, today), None
    while d <= end or (dsa_q or design_q) and d <= end + timedelta(days=LATER_DAYS):
        if d > end and unfit is None:
            unfit = _month(dsa_q + design_q) if today <= end else []
        h = checked["hours"] if checked and d == today else hours
        if checked and d == today:
            h -= sum(x["minutes"] for x in db.rows(con, "SELECT minutes FROM day_items WHERE date=? AND done=1", d.isoformat())) / 60
        items, carry = build_day(d, max(h, 0), start, carry + due.pop(d, []), dsa_q, design_q)
        for it in items:
            if it["kind"] == "question":
                for gap in (3, 10):
                    due.setdefault(d + timedelta(days=gap), []).append({"question_id": it["ref"], "title": it["title"]})
        (cal if d <= end else later).append({"date": d.isoformat(), "number": day_number(d, start), "light": is_light(d, start),
                    "minutes": sum(i["minutes"] for i in items),
                    "items": [{k: i[k] for k in ("track", "kind", "ref", "title", "minutes")} for i in items]})
        d += timedelta(days=1)
    if unfit is None:
        unfit = _month(dsa_q + design_q) if today <= end else []
    return {"calendar": cal, "later": later, "unplanned": len(dsa_q) + len(design_q), "unfit": unfit, "unfit_minutes": sum(q["minutes"] for q in unfit)}


def _month(items):
    """Only what was meant for the month. Priority 4 was always for afterwards."""
    return [q for q in items if q["priority"] != importer.LATER]


def drop_proposal(con, today):
    """Lowest tier first, latest first. Verified by re-running the forecast; nothing is changed."""
    unfit = forecast(con, today)["unfit"]
    if not unfit:
        return []
    out = []
    for dsa in (True, False):
        need = sum(q["minutes"] for q in unfit if (q["track"] == "dsa") == dsa)
        for q in sorted(_month(_todo(con, dsa)), key=lambda q: (q["priority"] == 9, -q["priority"], -q["seq"])):
            if need <= 0:
                break
            out.append(q)
            need -= q["minutes"]
    return out


def drop(con, ids):
    for i in ids:
        con.execute("UPDATE queue SET status='dropped' WHERE id=? AND status='todo'", (i,))
        con.execute("DELETE FROM day_items WHERE queue_id=? AND done=0", (i,))


def restore(con, ids):
    for i in ids:
        con.execute("UPDATE queue SET status='todo' WHERE id=? AND status='dropped'", (i,))


def pace(con, today):
    """The month only. Hours of plan done against hours that should be done by the end of yesterday."""
    start, end = dates(con)
    r = db.one(con, """SELECT COALESCE(SUM(CASE WHEN status='done' THEN minutes END),0) done,
                       COALESCE(SUM(minutes),0) total FROM queue WHERE status!='dropped' AND priority!=4""")
    span = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    work = [d for d in span if not is_light(d, start)]
    expected = r["total"] * sum(d < today for d in work) / len(work)
    return {"done_hours": round(r["done"] / 60, 1), "total_hours": round(r["total"] / 60, 1),
            "delta_hours": round((r["done"] - expected) / 60, 1), "days_left": max(0, (end - today).days + 1), "end": end.isoformat()}


def complete(con, kind, ref, d):
    con.execute("UPDATE queue SET status='done', done_on=? WHERE kind=? AND ref=?", (d.isoformat(), kind, ref))
    con.execute("UPDATE day_items SET done=1 WHERE date=? AND kind=? AND ref=?", (d.isoformat(), kind, ref))


def uncomplete(con, kind, ref, d):
    con.execute("UPDATE queue SET status='todo', done_on=NULL WHERE kind=? AND ref=? AND status='done'", (kind, ref))
    con.execute("UPDATE day_items SET done=0 WHERE date=? AND kind=? AND ref=?", (d.isoformat(), kind, ref))
