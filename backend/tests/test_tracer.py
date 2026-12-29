import sys

import pytest

from app.core import db
from app.engine import tracer

sys.path.insert(0, str(db.ROOT / "pipeline"))
import verify  # noqa: E402

import guides  # noqa: E402

SRC = (db.ROOT / "content/dsa/src/two-sum.guide").read_text()


def ap(code):
    return {"python": code}


def test_time_limit():
    with pytest.raises(tracer.RunError, match="Stopped"):
        tracer.run({"entry": "f"}, ap("def f():\n    while True:\n        pass\n"), [[]], timeout=1)


def test_step_limit():
    t = tracer.trace({"entry": "f"}, ap("def f(n):\n    while n:\n        n += 1\n"), [1])
    assert t["truncated"] and len(t["steps"]) == tracer.STEP_CAP


def test_steps_are_snapshots():
    t = tracer.trace({"entry": "f"}, ap("def f(a):\n    a.append(1)\n    a.append(2)\n    return a\n"), [[]])
    assert [s["v"]["a"] for s in t["steps"]] == [[], [1], [1, 2], [1, 2]]


@pytest.mark.parametrize(
    "old,new,msg",
    [
        ("        seen[x] = i  #@f", "        seen[x] = 0  #@f", "expected|disagrees"),
        ("return {seen[need], i};", "return {i, seen[need]};", "C\\+\\+"),
        ("            seen[nums[i]] = i;  //@f", "            seen[nums[i]] = i;", "no C\\+\\+ line"),
        ("return {};  //@g", "return {}  //@g", "does not compile"),
    ],
)
def test_gate_rejects_bad_guides(old, new, msg):
    assert old in SRC
    with pytest.raises(guides.GuideError, match=msg):
        verify.verify(guides.parse(SRC.replace(old, new), "two-sum"))
