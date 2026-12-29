"""Builds each day, forecasts the month, and proposes (never performs) drops when work does not fit."""

from datetime import date, datetime, timedelta

from ..core import db
from . import importer

START, END = date(2026, 12, 29), date(2027, 1, 27)
LATER_DAYS = 1500  # safety stop for the forecast after the target date
REVIEW_MIN = 10  # recall the approach and re-code the key part, not a full re-solve
DEFAULT_HOURS = 7.0


def dates(con):
    return (
        date.fromisoformat(db.get_setting(con, "start", START.isoformat())),
        date.fromisoformat(db.get_setting(con, "end", END.isoformat())),
    )


def set_dates(con, start, end):
    db.set_setting(con, "start", start.isoformat())
    db.set_setting(con, "end", end.isoformat())


def day_number(d, start):
    return (d - start).days + 1


def is_light(d, start):
    return day_number(d, start) % 7 == 0


def retire_other_tracks(con):
    """Earlier versions also planned system design, mocks and stories. Unfinished ones leave the plan; anything you did or wrote stays."""
    con.execute("DELETE FROM day_items WHERE done=0 AND track!='dsa'")
    con.execute("DELETE FROM queue WHERE track!='dsa' AND status!='done'")


def _todo(con):
    return db.rows(con, "SELECT * FROM queue WHERE status='todo' AND track='dsa' ORDER BY seq")


def _take(queue, budget):
    """Take from the front in order until the next item no longer fits."""
    out = []
    while queue and queue[0]["minutes"] <= budget:
        budget -= queue[0]["minutes"]
        out.append(queue.pop(0))
    return out


def build_day(d, hours, start, due, queue):
    """Pure: returns (items, reviews carried to tomorrow). Takes from the front of the queue."""
    total, light = hours * 60, is_light(d, start)
    # Reviews first, but on a normal day they may not swallow more than half of it.
    n = int(total * (1 if light else 0.5) // REVIEW_MIN)
    now, later = due[:n], due[n:]
    items = [
        dict(track="dsa", kind="review", ref=r["question_id"], title=r["title"], minutes=REVIEW_MIN, id=None)
        for r in now
    ]
    left = total - REVIEW_MIN * len(now)
    if light:  # catch-up: only half is filled, the rest is slack
        left = min(left, total / 2)
    return items + _take(queue, left), later


def _due(con, d):
    return db.rows(
        con,
        """SELECT r.question_id,q.title,r.due FROM reviews r JOIN questions q ON q.id=r.question_id
                           WHERE r.due<=? ORDER BY r.due,r.question_id""",
        d.isoformat(),
    )


def check_in(con, d, hours):
    """Create or rebuild the day. Finished items stay; unfinished ones return to the queue."""
    start, _ = dates(con)
    con.execute("DELETE FROM day_items WHERE date=? AND done=0", (d.isoformat(),))
    con.execute(
        "INSERT INTO day VALUES(?,?,?) ON CONFLICT(date) DO UPDATE SET hours=excluded.hours",
        (d.isoformat(), hours, datetime.now().isoformat(timespec="seconds")),
    )
    done = db.rows(con, "SELECT kind,ref,minutes FROM day_items WHERE date=? AND done=1", d.isoformat())
    remaining = max(0, hours - sum(x["minutes"] for x in done) / 60)
    items, _ = build_day(d, remaining, start, _due(con, d), _todo(con))
    have = {(x["kind"], x["ref"]) for x in done}
    for i, it in enumerate(items, len(done)):
        if (it["kind"], it["ref"]) not in have:
            con.execute(
                "INSERT INTO day_items(date,pos,track,kind,ref,title,minutes,queue_id) VALUES(?,?,?,?,?,?,?,?)",
                (d.isoformat(), i, it["track"], it["kind"], it["ref"], it["title"], it["minutes"], it["id"]),
            )
    return get_day(con, d)


def get_day(con, d):
    start, end = dates(con)
    day = db.one(con, "SELECT * FROM day WHERE date=?", d.isoformat())
    return {
        "date": d.isoformat(),
        "number": day_number(d, start),
        "total": day_number(end, start),
        "light": is_light(d, start),
        "hours": day["hours"] if day else None,
        "items": db.rows(con, "SELECT * FROM day_items WHERE date=? ORDER BY pos", d.isoformat()) if day else [],
    }


def forecast(con, today):
    """Simulate every remaining day at default hours, assuming each new question comes back at +3 and +10 days."""
    start, end = dates(con)
    hours = float(db.get_setting(con, "hours", DEFAULT_HOURS))
    queue = _todo(con)
    due = {}
    for r in db.rows(con, "SELECT r.question_id,q.title,r.due FROM reviews r JOIN questions q ON q.id=r.question_id"):
        due.setdefault(max(date.fromisoformat(r["due"]), today), []).append(r)
    checked = db.one(con, "SELECT hours FROM day WHERE date=?", today.isoformat())
    cal, later, carry, d, unfit = [], [], [], max(start, today), None
    while d <= end or queue and d <= end + timedelta(days=LATER_DAYS):
        if d > end and unfit is None:
            unfit = _month(queue) if today <= end else []
        h = checked["hours"] if checked and d == today else hours
        if checked and d == today:
            h -= (
                sum(
                    x["minutes"]
                    for x in db.rows(con, "SELECT minutes FROM day_items WHERE date=? AND done=1", d.isoformat())
                )
                / 60
            )
        items, carry = build_day(d, max(h, 0), start, carry + due.pop(d, []), queue)
        for it in items:
            if it["kind"] == "question":
                for gap in (3, 10):
                    due.setdefault(d + timedelta(days=gap), []).append({"question_id": it["ref"], "title": it["title"]})
        (cal if d <= end else later).append(
            {
                "date": d.isoformat(),
                "number": day_number(d, start),
                "light": is_light(d, start),
                "minutes": sum(i["minutes"] for i in items),
                "items": [{k: i[k] for k in ("track", "kind", "ref", "title", "minutes")} for i in items],
            }
        )
        d += timedelta(days=1)
    if unfit is None:
        unfit = _month(queue) if today <= end else []
    return {
        "calendar": cal,
        "later": later,
        "unplanned": len(queue),
        "unfit": unfit,
        "unfit_minutes": sum(q["minutes"] for q in unfit),
    }


def _month(items):
    """Only what was meant for the month. Priority 4 was always for afterwards."""
    return [q for q in items if q["priority"] != importer.LATER]


def drop_proposal(con, today):
    """Lowest tier first, latest first. Verified by re-running the forecast; nothing is changed."""
    unfit = forecast(con, today)["unfit"]
    if not unfit:
        return []
    out, need = [], sum(q["minutes"] for q in unfit)
    for q in sorted(_month(_todo(con)), key=lambda q: (q["priority"] == 9, -q["priority"], -q["seq"])):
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
    r = db.one(
        con,
        """SELECT COALESCE(SUM(CASE WHEN status='done' THEN minutes END),0) done,
                       COALESCE(SUM(minutes),0) total FROM queue WHERE track='dsa' AND status!='dropped' AND priority!=4""",
    )
    span = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    work = [d for d in span if not is_light(d, start)]
    expected = r["total"] * sum(d < today for d in work) / len(work)
    return {
        "done_hours": round(r["done"] / 60, 1),
        "total_hours": round(r["total"] / 60, 1),
        "delta_hours": round((r["done"] - expected) / 60, 1),
        "days_left": max(0, (end - today).days + 1),
        "end": end.isoformat(),
    }


def complete(con, kind, ref, d):
    con.execute("UPDATE queue SET status='done', done_on=? WHERE kind=? AND ref=?", (d.isoformat(), kind, ref))
    con.execute("UPDATE day_items SET done=1 WHERE date=? AND kind=? AND ref=?", (d.isoformat(), kind, ref))


def uncomplete(con, kind, ref, d):
    con.execute("UPDATE queue SET status='todo', done_on=NULL WHERE kind=? AND ref=? AND status='done'", (kind, ref))
    con.execute("UPDATE day_items SET done=0 WHERE date=? AND kind=? AND ref=?", (d.isoformat(), kind, ref))
