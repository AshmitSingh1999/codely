import pytest
from test_api import api  # noqa: F401
from test_judge import cpp

from app.ai import claude
from app.engine import syntax


@pytest.mark.parametrize(
    "bad,good",
    [
        ("for i in range(3)", "for i in range(3):"),
        ("if a == 1 && b == 2:", "if a == 1 and b == 2:"),
        ("if a = 1:", "if a == 1:"),
        ("x = max(1, 2", "x = max(1, 2)"),
        ("i++", "i += 1"),
        ("print 'hi'", "print('hi')"),
        ("x = [1 2]", "x = [1, 2]"),
        ("while x < 3 {", "while x < 3:"),
    ],
)
def test_python_fixes(bad, good):
    code = f"def f(a, b, i, x):\n    {bad}" + ("\n        pass" if good.endswith(":") else "")
    p = syntax.check(code, "python")[0]
    assert p["line"] == 2 and p["fix"]["text"].strip() == good


def test_an_unfinished_block_is_not_an_error():
    assert syntax.check("def f():\n    for i in range(3):\n", "python")[0]["calm"]
    assert syntax.check("def f():\n    return 1\n", "python") == []


@pytest.mark.parametrize(
    "bad,good",
    [
        ("        int x = 1\n        return {};", "        int x = 1;"),
        ("        return {num.size()};", "        return {nums.size()};"),
    ],
)
def test_cpp_fixes_come_from_the_compiler(bad, good):
    p = syntax.check(cpp(bad), "cpp")[0]
    assert p["fix"]["text"].replace(" ", "") == good.replace(" ", "")


def test_a_suggested_fix_is_tried_first(api, monkeypatch):  # noqa: F811
    code = "def f(x):\n    return x +\n"
    monkeypatch.setattr(
        claude, "ask", lambda *a, **k: {"line": 2, "text": "    return x + 1", "why": "It ends after the plus."}
    )
    assert (
        api.post("/api/fix", json={"language": "python", "code": code, "line": 2, "message": "invalid syntax"}).json()[
            "fix"
        ]["text"]
        == "    return x + 1"
    )
    monkeypatch.setattr(claude, "ask", lambda *a, **k: {"line": 2, "text": "    return x + +", "why": "No."})
    assert (
        api.post("/api/fix", json={"language": "python", "code": code, "line": 2, "message": "invalid syntax"}).json()[
            "fix"
        ]
        is None
    )


def test_a_missing_colon_on_the_last_line():
    assert syntax.check("def f(n):\n    for i in range(n)", "python")[0]["fix"]["text"] == "    for i in range(n):"


@pytest.mark.parametrize(
    "line,col,message,want",
    [
        (5, 9, "expected ‘,’ or ‘;’ before ‘return’", (4, "        int x = 1;")),
        (4, 18, "expected ‘)’ before ‘;’ token", (4, "        int x = 1)")),
    ],
)
def test_missing_marks_that_gcc_only_names(line, col, message, want):
    ls = ["", "", "", "        int x = 1", "        return x;"]
    assert want in list(syntax._cpp_candidates({"line": line, "col": col, "message": message}, ls))
