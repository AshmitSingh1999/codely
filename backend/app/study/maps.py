"""Builds the generated part of a map: which questions belong together and how each one follows from another."""

from ..core import content, db
from .catalog import related, with_status
from .importer import slugify


def tree_for(con, pid):
    """Generated relations. Without a written lesson, every question hangs off the first must-do."""
    qs = with_status(con, related(con, pid))
    les = content.load("patterns", pid)
    if les:
        return qs, les["base"], les["relations"]
    return qs, qs[0]["id"], [{"from": qs[0]["id"], "to": q["id"], "change": ""} for q in qs[1:]]


def best(qid):
    """Cost of the final approach and how much its guide was tested."""
    g = content.load("dsa", qid)
    if not g or not g["verified"]:
        return {}
    a = g["approaches"][-1]
    return {"time": a["time"], "space": a["space"], "tested": sum((g.get("tested") or {}).values())}


def build(con, scope, ref):
    """(title, groups) for one pattern or a whole topic. The title is None if there is no such thing."""
    if scope == "pattern":
        p = db.one(con, "SELECT * FROM patterns WHERE id=?", ref)
        title, groups = (p["name"], [p]) if p else (None, [])
    else:
        groups = [
            p
            for p in db.rows(con, "SELECT * FROM patterns WHERE in_sheet=1 ORDER BY tier,seq")
            if slugify(p["topic"]) == ref
        ]
        title = groups[0]["topic"] if groups else None
    gen = []
    for p in groups:
        cards = content.load("cards", p["id"]) or {}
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
        gen.append(
            {
                "id": p["id"],
                "name": p["name"],
                "tier": p["tier"],
                "spot": p["spot"],
                "base": base,
                "relations": rel,
                "questions": [
                    {
                        **{k: q[k] for k in ("id", "lc", "title", "difficulty", "section", "role", "status", "guide")},
                        "card": cards.get(q["id"]),
                        **best(q["id"]),
                    }
                    for q in qs
                ],
            }
        )
    return title, gen
