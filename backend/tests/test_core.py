from datetime import timedelta

import pytest

from app.core import db
from app.study import importer, planner, reviews

D1, END = planner.START, planner.END


def test_import_is_idempotent_and_keeps_progress(con):
    con.execute("UPDATE queue SET status='done' WHERE id=2")
    before = db.one(con, "SELECT COUNT(*) n FROM queue")["n"]
    importer.run(con, db.CONTENT / "tracker.xlsx")
    assert db.one(con, "SELECT COUNT(*) n FROM queue")["n"] == before
    assert db.one(con, "SELECT status FROM queue WHERE id=2")["status"] == "done"
    assert db.one(con, "SELECT COUNT(*) n FROM questions")["n"] == 753


def test_tiers_and_picks(con):
    assert {
        r["tier"]: r["n"] for r in db.rows(con, "SELECT tier,COUNT(*) n FROM patterns WHERE in_sheet=1 GROUP BY 1")
    } == {"A": 45, "B": 40, "C": 28}
    assert (
        db.one(
            con,
            "SELECT COUNT(*) n FROM picks k JOIN questions q ON q.id=k.question_id WHERE k.role='hard' AND q.difficulty!='Hard'",
        )["n"]
        == 0
    )


def test_month_stays_inside_the_hour_budget(con):
    f = planner.forecast(con, D1)
    assert len(f["calendar"]) == 30
    assert all(day["minutes"] <= 7 * 60 for day in f["calendar"])
    assert [d["number"] for d in f["calendar"] if d["light"]] == [7, 14, 21, 28]
    placed = [(i["kind"], i["ref"]) for d in f["calendar"] for i in d["items"] if i["kind"] not in ("review",)]
    assert len(placed) == len(set(placed))
    must = {
        (q["kind"], q["ref"]) for q in db.rows(con, "SELECT kind,ref FROM queue WHERE status='todo' AND priority!=4")
    }
    assert must <= set(placed) and f["unfit"] == []  # at 7 hours a day every must-do fits


def test_everything_is_scheduled_after_the_month(con):
    db.set_setting(con, "hours", 5)
    f = planner.forecast(con, D1)
    placed = [
        (i["kind"], i["ref"]) for d in f["calendar"] + f["later"] for i in d["items"] if i["kind"] not in ("review",)
    ]
    todo = {(q["kind"], q["ref"]) for q in db.rows(con, "SELECT * FROM queue WHERE status='todo'")}
    assert len(placed) == len(set(placed)) and set(placed) == todo
    assert db.one(con, "SELECT COUNT(*) n FROM queue WHERE kind='question'")["n"] == 350
    assert f["later"][0]["date"] == (END + timedelta(days=1)).isoformat()
    assert all(d["minutes"] <= 5 * 60 for d in f["later"])


def test_after_the_target_date_the_plan_continues(con):
    after = END + timedelta(days=5)
    assert planner.forecast(con, after)["calendar"] == [] and planner.drop_proposal(con, after) == []
    assert planner.check_in(con, after, 7)["items"]


def test_items_you_added_are_never_offered_for_dropping_first(con):
    db.set_setting(con, "hours", 3)
    con.execute("UPDATE queue SET priority=9, seq=0 WHERE ref='two-sum'")
    importer.build_dsa_queue(con)
    assert db.one(con, "SELECT priority p FROM queue WHERE ref='two-sum'")["p"] == 9
    assert "two-sum" not in [q["ref"] for q in planner.drop_proposal(con, D1)]


def test_drops_are_only_proposed(con):
    db.set_setting(con, "hours", 3)
    p = planner.drop_proposal(con, D1)
    assert p and db.one(con, "SELECT COUNT(*) n FROM queue WHERE status='dropped'")["n"] == 0
    assert [q["priority"] for q in p] == sorted((q["priority"] for q in p), reverse=True)
    before = planner.forecast(con, D1)["unfit_minutes"]
    planner.drop(con, [q["id"] for q in p])
    assert planner.forecast(con, D1)["unfit_minutes"] <= max(60, before * 0.1)
    planner.restore(con, [q["id"] for q in p])
    assert db.one(con, "SELECT COUNT(*) n FROM queue WHERE status='dropped'")["n"] == 0


def test_replanning_moves_unfinished_work_forward(con):
    first = planner.check_in(con, D1, 7)["items"]
    planner.complete(con, first[0]["kind"], first[0]["ref"], D1)
    nxt = planner.check_in(con, D1 + timedelta(days=1), 3)
    assert nxt["items"][0]["ref"] == first[1]["ref"]
    assert sum(i["minutes"] for i in nxt["items"]) <= 180
    again = planner.check_in(con, D1, 2)["items"]
    assert again[0]["done"] == 1 and sum(i["minutes"] for i in again) <= 120


def test_due_reviews_come_first(con):
    reviews.record(con, "two-sum", "Easy", "failed", 30, D1, END)
    items = planner.check_in(con, D1 + timedelta(days=1), 7)["items"]
    assert (items[0]["kind"], items[0]["ref"]) == ("review", "two-sum")


@pytest.mark.parametrize(
    "prev,outcome,mins,want",
    [
        (None, "cold", 20, 3),
        (None, "hint", 20, 3),
        (None, "failed", 20, 1),
        (3, "cold", 20, 8),
        (3, "cold", 50, 4),
        (3, "hint", 20, 3),
        (8, "failed", 20, 1),
        (8, "cold", 20, 14),
        (1, "cold", 20, 2),
    ],
)
def test_intervals(prev, outcome, mins, want):
    assert reviews.next_interval(prev, outcome, mins, "Medium", D1, END) == want


def test_solved_questions_outside_the_old_queue_are_not_new_again(con):
    con.execute("DELETE FROM queue WHERE ref='house-robber-ii'")
    reviews.record(con, "house-robber-ii", "Medium", "cold", 20, D1, END)
    importer.build_dsa_queue(con)
    assert db.one(con, "SELECT status s FROM queue WHERE ref='house-robber-ii'")["s"] == "done"


@pytest.mark.parametrize("hours", [1, 1.5, 2, 3, 5])
def test_nothing_is_lost_on_short_days(con, hours):
    db.set_setting(con, "hours", hours)
    f = planner.forecast(con, D1)
    assert f["unplanned"] == 0
    placed = [
        (i["kind"], i["ref"]) for d in f["calendar"] + f["later"] for i in d["items"] if i["kind"] not in ("review",)
    ]
    assert len(placed) == len(set(placed)) == db.one(con, "SELECT COUNT(*) n FROM queue WHERE status='todo'")["n"]
    # Only a single session longer than the whole day may exceed it.
    assert all(
        d["minutes"] <= hours * 60 or sum(i["kind"] != "review" for i in d["items"]) == 1
        for d in f["calendar"] + f["later"]
    )


def test_design_mocks_and_stories_leave_the_plan_but_history_stays(con):
    add = "INSERT INTO queue(track,kind,ref,title,minutes,priority,seq,status) VALUES(?,?,?,?,60,1,1,?)"
    con.execute(add, ("hld", "hld_design", "a", "Old design", "todo"))
    con.execute(add, ("lld", "lld_lesson", "b", "Finished lesson", "done"))
    con.execute("INSERT INTO notes VALUES('story','s','my words','now')")
    planner.check_in(con, D1, 7)
    con.execute(
        "INSERT INTO day_items(date,pos,track,kind,ref,title,minutes) VALUES(?,99,'hld','hld_design','a','Old design',60)",
        (D1.isoformat(),),
    )
    planner.retire_other_tracks(con)
    assert [r["ref"] for r in db.rows(con, "SELECT ref FROM queue WHERE track!='dsa'")] == ["b"]
    assert all(i["track"] == "dsa" for i in planner.get_day(con, D1)["items"])
    assert db.one(con, "SELECT body FROM notes WHERE kind='story'")["body"] == "my words"
    assert all(i["track"] == "dsa" for d in planner.forecast(con, D1)["calendar"] for i in d["items"])
