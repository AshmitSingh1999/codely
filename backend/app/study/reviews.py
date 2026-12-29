"""Adaptive review intervals.

First attempt: 3 days (1 if failed). After that a cold, on-time solve stretches the gap, a slow cold
solve stretches it less, a hinted solve repeats it, and a failure resets it to 1 day. Gaps stay at or
under 14 days until the target date, so everything is seen again before interviews start.
"""

from datetime import date, timedelta

TARGET = {"Easy": 20, "Medium": 35, "Hard": 50}


def next_interval(prev, outcome, minutes, difficulty, today, end):
    if outcome == "failed":
        return 1
    if prev is None:
        return 3
    if outcome == "hint":
        new = prev
    else:
        new = round(prev * (2.5 if minutes <= TARGET[difficulty] else 1.5))
        new = max(new, prev + 1)
    return min(new, 14 if today < end else 60)


def record(con, qid, difficulty, outcome, minutes, today: date, end: date):
    r = con.execute("SELECT interval,streak FROM reviews WHERE question_id=?", (qid,)).fetchone()
    iv = next_interval(r[0] if r else None, outcome, minutes, difficulty, today, end)
    streak = (r[1] if r else 0) + 1 if outcome == "cold" else 0
    due = (today + timedelta(days=iv)).isoformat()
    con.execute(
        """INSERT INTO reviews VALUES(?,?,?,?) ON CONFLICT(question_id)
                   DO UPDATE SET interval=excluded.interval,due=excluded.due,streak=excluded.streak""",
        (qid, iv, due, streak),
    )
    return {"interval": iv, "due": due}
