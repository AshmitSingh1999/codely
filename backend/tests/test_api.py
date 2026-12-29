import io

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import main
from app.ai import claude
from app.core import db


@pytest.fixture
def api(dbfile):
    with TestClient(main.app) as c:
        yield c


def test_language_is_unset_until_chosen(api):
    assert api.get("/api/settings").json()["language"] is None
    assert api.put("/api/settings", json={"language": "cpp"}).json()["language"] == "cpp"
    assert api.put("/api/settings", json={"language": "java"}).status_code == 422


def test_day_flow(api):
    day = api.post("/api/today/check-in", json={"hours": 7}).json()
    q = next(i for i in day["items"] if i["kind"] == "question")
    assert api.post("/api/items/complete", json={"kind": "question", "ref": q["ref"]}).status_code == 400
    r = api.post(f"/api/questions/{q['ref']}/attempts", json={"minutes": 12, "outcome": "cold"}).json()
    assert r["interval"] == 3
    after = api.get("/api/today").json()
    assert next(i for i in after["items"] if i["ref"] == q["ref"])["done"] == 1
    d = api.get("/api/dashboard").json()
    assert d["solved"] == 1 and d["cold"] == 100


def test_drop_needs_a_call(api):
    api.put("/api/settings", json={"hours": 3})
    p = api.get("/api/plan").json()
    assert p["proposal"] and not p["dropped"]
    after = api.post("/api/plan/drop", json={"ids": [x["id"] for x in p["proposal"]]}).json()
    assert not after["proposal"] and len(after["dropped"]) == len(p["proposal"])


def test_trace_custom_input(api):
    t = api.post("/api/questions/two-sum/trace", json={"approach": 1, "args": [[1, 5, 9], 14]}).json()
    assert t["result"] == [1, 2] and t["steps"]
    assert api.post("/api/questions/two-sum/trace", json={"approach": 1, "args": ["x", 14]}).status_code == 400
    assert api.post("/api/questions/two-sum/trace", json={"approach": 1, "args": [[1]]}).status_code == 400
    assert api.post("/api/questions/..%2f..%2fcurriculum/trace", json={"approach": 1, "args": [[1]]}).status_code in (
        400,
        404,
    )


def test_canvas_round_trip(api):
    u = "/api/canvas/pattern/arrays-hashing-remember-what-you-have-seen"
    c = api.get(u).json()
    assert c["saved"] is None and len(c["groups"][0]["questions"]) == 10
    api.put(u, json={"data": {"nodes": [{"id": "n1"}], "edges": []}})
    assert api.get(u).json()["saved"]["nodes"][0]["id"] == "n1"
    api.delete(u)
    assert api.get(u).json()["saved"] is None
    assert len(api.get("/api/canvas/topic/graphs").json()["groups"]) == 12


def test_tier_change_rebuilds_queue(api):
    pid = "graphs-minimum-spanning-tree"
    assert api.put(f"/api/patterns/{pid}/tier", json={"tier": "B"}).json()["tier"] == "B"
    with db.session() as con:
        assert db.one(con, "SELECT 1 x FROM queue WHERE ref='min-cost-to-connect-all-points'")
    api.put(f"/api/patterns/{pid}/tier", json={"tier": "C"})
    with db.session() as con:
        assert (
            db.one(con, "SELECT priority p FROM queue WHERE ref='min-cost-to-connect-all-points'")["p"] == 4
        )  # after the month


def test_foreign_pages_are_refused(api):
    assert api.get("/api/settings", headers={"origin": "https://evil.example"}).status_code == 403
    assert api.get("/api/settings", headers={"host": "evil.example"}).status_code == 403


def test_export_neutralises_formulas(api):
    api.put("/api/notes/question/two-sum", json={"body": "=1+1"})
    wb = openpyxl.load_workbook(io.BytesIO(api.get("/api/export.xlsx").content))
    assert wb["Questions"].max_row == 351
    assert any(r[2] == "'=1+1" for r in wb["Notes"].iter_rows(values_only=True))


def test_research_findings_can_join_the_plan(api, monkeypatch):
    res = {
        "summary": "s",
        "findings": [
            {
                "title": "Two Sum again",
                "why": "w",
                "kind": "dsa",
                "leetcode_url": "https://leetcode.com/problems/two-sum/",
                "sources": [{"title": "t", "url": "https://x.y"}],
            },
            {"title": "Read a thing", "why": "w", "kind": "article", "sources": [{"title": "t", "url": "https://x.y"}]},
        ],
    }
    monkeypatch.setattr(claude, "ask", lambda *a, **k: res)
    jid = api.post("/api/research", json={"mode": "dsa"}).json()["id"]
    for _ in range(100):
        j = api.get("/api/research").json()[0]
        if j["status"] != "running":
            break
    assert j["status"] == "done"
    assert api.post("/api/research/add", json={"job": jid, "index": 0}).json() == {"kind": "question", "ref": "two-sum"}
    r = api.post("/api/research/add", json={"job": jid, "index": 1}).json()
    assert api.get(f"/api/found/{r['ref']}").json()["title"] == "Read a thing"
    items = api.post("/api/today/check-in", json={"hours": 7}).json()["items"]
    assert ("found", r["ref"]) in [(i["kind"], i["ref"]) for i in items]


def test_plan_dates_can_be_chosen(api):
    s = api.put("/api/settings", json={"start": "2027-03-01", "end": "2027-03-20"}).json()
    assert (s["start"], s["end"]) == ("2027-03-01", "2027-03-20")
    p = api.get("/api/plan").json()
    assert p["calendar"][0]["date"] == "2027-03-01" and len(p["calendar"]) == 20
    assert api.put("/api/settings", json={"end": "2027-03-02"}).status_code == 400
    assert api.get("/api/settings").json()["end"] == "2027-03-20"


def test_today_follows_the_browser_time_zone(api):
    seen = {
        api.get("/api/export.xlsx", headers={"x-timezone": z}).headers["content-disposition"]
        for z in ("Etc/GMT+12", "Pacific/Kiritimati")
    }
    assert len(seen) == 2  # 26 hours apart, so never the same date
    assert api.get("/api/today", headers={"x-timezone": "../etc/passwd"}).status_code == 200


def test_export_survives_control_characters(api):
    api.put("/api/notes/question/two-sum", json={"body": "pasted\x0bfrom a pdf"})
    assert api.get("/api/export.xlsx").status_code == 200


def test_drafts_and_starting_code(api):
    q = api.get("/api/questions/two-sum").json()
    assert "twoSum" in q["starters"]["cpp"] and "seen" not in q["starters"]["cpp"] and q["drafts"] == {}
    api.put("/api/questions/two-sum/draft", json={"language": "cpp", "code": "// mine"})
    assert api.get("/api/questions/two-sum").json()["drafts"]["cpp"]["code"] == "// mine"
    api.put(
        "/api/questions/two-sum/draft", json={"language": "cpp", "code": q["starters"]["cpp"]}
    )  # back to the start: nothing to keep
    assert api.get("/api/questions/two-sum").json()["drafts"] == {}


def test_live_view_and_tests_over_http(api):
    u, code = "/api/questions/two-sum", "def twoSum(nums, target):\n    return [0, 1]\n"
    r = api.post(f"{u}/live", json={"language": "python", "code": code, "args": [[2, 7], 9]}).json()
    assert r["result"] == [0, 1] and r["steps"] and r["error"] is None
    assert api.post(f"{u}/live", json={"language": "python", "code": code, "args": [[2, 7]]}).status_code == 400
    r = api.post(f"{u}/live", json={"language": "python", "code": "def twoSum(:", "args": [[2, 7], 9]}).json()
    assert r["line"] == 1 and r["problems"]
    t = api.post(f"{u}/test", json={"language": "python", "code": code}).json()
    assert 0 < t["passed"] < t["total"] and t["fail"]["got"] == [0, 1]


def test_pasted_examples_become_tests(api):
    text = "Example 1:\nInput: head = [1,2,3], k = 2\nOutput: [2,3,1]\nExplanation: turn it.\nExample 2:\nInput: head = [], k = 0\nOutput: []"
    u = "/api/questions/rotate-list"
    assert api.get(u).json()["content"] is None  # no guide, so these are its only tests
    assert (
        api.post(f"{u}/test", json={"language": "python", "code": "x = 1"})
        .json()["error"]
        .startswith("This question has no tests")
    )
    got = api.post(f"{u}/tests", json={"text": text}).json()
    assert [t["args"] for t in got] == [[[1, 2, 3], 2], [[], 0]]
    assert len(api.post(f"{u}/tests", json={"text": text}).json()) == 2  # pasting twice adds nothing
    code = """class Solution:
    def rotateRight(self, head: Optional[ListNode], k: int) -> Optional[ListNode]:
        if not head: return None
        a = []
        while head: a.append(head.val); head = head.next
        k %= len(a)
        out = cur = ListNode()
        for x in a[-k:] + a[:-k]: cur.next = ListNode(x); cur = cur.next
        return out.next
"""
    t = api.post(f"{u}/test", json={"language": "python", "code": code}).json()
    assert (t["passed"], t["total"]) == (2, 2)
    assert api.post(f"{u}/tests", json={"text": "hello"}).status_code == 400
    assert len(api.delete(f"{u}/tests/{got[0]['id']}").json()) == 1


def test_coach_sees_the_code_and_the_tested_solution(api, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        claude,
        "ask",
        lambda prompt, schema, web, **k: (
            seen.update(p=prompt, web=web, **k) or {"mood": "think", "say": "What does seen hold?", "line": 2}
        ),
    )
    r = api.post(
        "/api/questions/two-sum/coach",
        json={
            "language": "python",
            "code": "def twoSum(nums, target):\n    seen = {}",
            "want": "hint",
            "said": ["old hint"],
        },
    )
    assert (
        r.json()["line"] == 2
        and "2:     seen = {}" in seen["p"]
        and "old hint" in seen["p"]
        and "tested_solution" in seen["p"]
    )
    assert seen["web"] is False and seen["quick"]

    def down(*a, **k):
        raise RuntimeError("Not signed in")

    monkeypatch.setattr(claude, "ask", down)
    assert (
        api.post("/api/questions/two-sum/coach", json={"language": "python", "code": "x", "want": "auto"}).status_code
        == 503
    )


def test_a_stale_tab_cannot_overwrite_newer_code(api):
    u, d = "/api/questions/two-sum", {"language": "python"}
    assert api.put(f"{u}/draft", json=d | {"code": "a = 1", "tab": "A"}).status_code == 200
    seen = api.get(u).json()["drafts"]["python"]["seen"]
    assert api.put(f"{u}/draft", json=d | {"code": "a = 2", "tab": "A"}).status_code == 200
    assert api.put(f"{u}/draft", json=d | {"code": "b = 1", "tab": "B", "seen": seen}).status_code == 409
    assert api.get(u).json()["drafts"]["python"]["code"] == "a = 2"
    assert api.put(f"{u}/draft", json=d | {"code": "b = 1", "tab": "B", "seen": seen, "force": True}).status_code == 200


def test_a_logic_fix_is_offered_only_if_more_tests_pass(api, monkeypatch):
    code = "def twoSum(nums, target):\n    seen = {}\n    for i, x in enumerate(nums):\n        if target - x in seen:\n            return [i, i]\n        seen[x] = i\n"
    monkeypatch.setattr(
        claude,
        "ask",
        lambda *a, **k: {
            "mood": "bug",
            "say": "Both are i.",
            "line": 5,
            "edits": [{"line": 5, "text": "            return [seen[target - x], i]"}, {"line": 99, "text": "x"}],
        },
    )
    r = api.post("/api/questions/two-sum/coach", json={"language": "python", "code": code, "want": "auto"}).json()
    assert [f["line"] for f in r["fixes"]] == [5] and r["fixes"][0]["old"] == "            return [i, i]"
    p = {"language": "python", "code": code, "beat": 0}
    assert api.post("/api/questions/two-sum/prove", json=p | {"fixes": r["fixes"]}).json() == {
        "ok": True,
        "passed": 64,
        "total": 64,
    }
    assert not api.post(
        "/api/questions/two-sum/prove", json=p | {"fixes": [{"line": 5, "text": "            return ["}]}
    ).json()["ok"]
