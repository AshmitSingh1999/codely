import io
import time

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import agent, db, main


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
    p = api.get("/api/plan").json()
    assert p["proposal"] and not p["dropped"]
    after = api.post("/api/plan/drop", json={"ids": [x["id"] for x in p["proposal"]]}).json()
    assert not after["proposal"] and len(after["dropped"]) == len(p["proposal"])


def test_trace_custom_input(api):
    t = api.post("/api/questions/two-sum/trace", json={"approach": 1, "args": [[1, 5, 9], 14]}).json()
    assert t["result"] == [1, 2] and t["steps"]
    assert api.post("/api/questions/two-sum/trace", json={"approach": 1, "args": ["x", 14]}).status_code == 400
    assert api.post("/api/questions/two-sum/trace", json={"approach": 1, "args": [[1]]}).status_code == 400
    assert api.post("/api/questions/..%2f..%2fcurriculum/trace", json={"approach": 1, "args": [[1]]}).status_code in (400, 404)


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
        assert not db.one(con, "SELECT 1 x FROM queue WHERE ref='min-cost-to-connect-all-points'")


def test_foreign_pages_are_refused(api):
    assert api.get("/api/settings", headers={"origin": "https://evil.example"}).status_code == 403
    assert api.get("/api/settings", headers={"host": "evil.example"}).status_code == 403


def test_export_neutralises_formulas(api):
    api.put("/api/notes/question/two-sum", json={"body": "=1+1"})
    wb = openpyxl.load_workbook(io.BytesIO(api.get("/api/export.xlsx").content))
    assert wb["Questions"].max_row == 351
    assert any(r[2] == "'=1+1" for r in wb["Notes"].iter_rows(values_only=True))


def test_research_findings_can_join_the_plan(api, monkeypatch):
    res = {"summary": "s", "findings": [
        {"title": "Two Sum again", "why": "w", "kind": "dsa", "leetcode_url": "https://leetcode.com/problems/two-sum/", "sources": [{"title": "t", "url": "https://x.y"}]},
        {"title": "Design a thing", "why": "w", "kind": "hld", "sources": [{"title": "t", "url": "https://x.y"}]}]}
    monkeypatch.setattr(agent, "ask", lambda *a, **k: res)
    jid = api.post("/api/research", json={"mode": "design"}).json()["id"]
    for _ in range(100):
        j = api.get("/api/research").json()[0]
        if j["status"] != "running":
            break
    assert j["status"] == "done"
    assert api.post("/api/research/add", json={"job": jid, "index": 0}).json() == {"kind": "question", "ref": "two-sum"}
    r = api.post("/api/research/add", json={"job": jid, "index": 1}).json()
    assert api.get(f"/api/found/{r['ref']}").json()["title"] == "Design a thing"
    items = api.post("/api/today/check-in", json={"hours": 7}).json()["items"]
    assert ("found", r["ref"]) in [(i["kind"], i["ref"]) for i in items]


def test_mock_feedback(api, monkeypatch):
    seen = {}
    monkeypatch.setattr(agent, "ask", lambda prompt, *a, **k: seen.setdefault("p", prompt) and {"overall": "ok"})
    m = api.post("/api/mocks").json()
    assert m["q1"] != m["q2"] and api.post("/api/mocks").status_code == 409
    assert api.post(f"/api/mocks/{m['id']}/feedback").status_code == 400
    api.put(f"/api/mocks/{m['id']}", json={"answers": {"q1": "def f(): pass"}, "finish": True})
    assert api.post(f"/api/mocks/{m['id']}/feedback").status_code == 200
    for _ in range(200):
        if api.get("/api/mocks").json()[0]["job"]["status"] == "done":
            break
        time.sleep(0.01)
    assert api.get("/api/mocks").json()[0]["job"]["result"] == {"overall": "ok"}
    assert "def f(): pass" in seen["p"]
