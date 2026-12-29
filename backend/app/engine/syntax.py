"""Finds syntax errors while you type, with a one-line fix where one is certain. A fix is offered only after trying it."""

import ast
import re
import subprocess
import tempfile
from pathlib import Path

from . import cpp_code
from .edits import replace_line
from .sandbox import SLOTS, tool

CLOSE = {"(": ")", "[": "]", "{": "}"}


def _py_error(code):
    try:
        ast.parse(code)
    except SyntaxError as e:
        return e
    except (ValueError, RecursionError, MemoryError):
        pass
    return None


def _py_candidates(e, s):
    """Rewrites of the line `s` worth trying for this error, best first."""
    msg, at = e.msg, max(0, (e.offset or 1) - 1)
    body, mark, note = s.partition("#")
    body, tail = body.rstrip(), "  " + mark + note if mark else ""
    if "expected ':'" in msg:
        yield body + ":" + tail
    if m := re.search(r"'(.)' was never closed", msg):
        yield body[:-1] + CLOSE[m[1]] + ":" + tail if body.endswith(":") else body + CLOSE[m[1]] + tail
        yield body + CLOSE[m[1]] + tail
    if "unterminated string" in msg:
        yield s + s[at]
        for c in ")]:":
            if s.endswith(c):
                yield s[:-1] + s[at] + c
    if "=" in msg or "invalid syntax" in msg:
        yield re.sub(r"(?<![=!<>+\-*/%&|^:])=(?!=)", "==", s, count=1)
    if "print" in msg:
        yield re.sub(r"\bprint\s+(.+)$", r"print(\1)", body) + tail
    if "comma" in msg:
        for k in (e.end_offset, e.offset):
            if k:
                yield s[: k - 1].rstrip() + ", " + s[k - 1 :].lstrip()
        for m in re.finditer(r"(?<=[\w\])}\"'])\s+(?=[\w\[({\"'])", s.strip()):
            k = m.start() + len(s) - len(s.lstrip())
            yield s[:k] + "," + s[k:]
    # Habits from C++ and Java
    t = re.sub(r"\belse\s+if\b", "elif", s)
    t = re.sub(r"\s*&&\s*", " and ", re.sub(r"\s*\|\|\s*", " or ", re.sub(r"!(?!=)\s*", "not ", t)))
    t = re.sub(r"([\w\]\[.]+)\s*(\+\+|--)\s*;?\s*$", lambda m: f"{m[1]} {m[2][0]}= 1", t)
    t = re.sub(r"\s*\{\s*$", ":", t)
    yield t
    if t.strip() and not t.rstrip().endswith(":") and re.match(r"\s*(if|elif|else|for|while|def|class)\b", t):
        yield t.rstrip() + ":"


def _python(code):
    """The first error, and those that show up once it is fixed."""
    out = []
    while len(out) < 5:
        now = _python_first(code)
        out += now
        if not now or "fix" not in now[0]:
            break
        code = replace_line(code, now[0]["fix"]["line"], now[0]["fix"]["text"])
    return [p for i, p in enumerate(out) if i == 0 or not p.get("calm")]


def _python_first(code):
    e = _py_error(code)
    if not e:
        return []
    ls, line = code.split("\n"), min(max(e.lineno or 1, 1), code.count("\n") + 1)
    out = {"line": line, "message": e.msg}
    if e.msg.startswith("expected an indented block"):
        return [{**out, "message": "Write the body of this block next.", "calm": True}]
    for text in _py_candidates(e, ls[line - 1]):
        if text == ls[line - 1]:
            continue
        after = _py_error(replace_line(code, line, text))
        if not after or (after.lineno or 0) > line or after.msg.startswith("expected an indented block"):
            return [{**out, "fix": {"line": line, "old": ls[line - 1], "text": text}}]
    return [out]


def _cpp_candidates(p, ls):
    """g++ often says what is missing without offering the fix. Yields (line, new text)."""
    m = re.search(r"expected (.+?)(?: before| at end| after|$)", p["message"])
    if not m:
        return
    n, col = p["line"], p.get("col", 1)
    for c in [c for c in ";)]}" if f"'{c}'" in re.sub("[‘’]", "'", m[1])][:2]:
        before = next((k for k in range(n - 1, 0, -1) if ls[k - 1].strip()), 0)
        if c == ";" and before and not ls[n - 1].encode()[: col - 1].strip():
            yield before, ls[before - 1].rstrip() + ";"  # reported on the next line, missing on this one
        b = ls[n - 1].encode()
        yield n, (b[: col - 1].rstrip() + c.encode() + b[col - 1 :]).decode(errors="replace")


def _cpp(code):
    out = _cpp_errors(code)
    if out and "fix" not in out[0]:
        ls = code.split("\n")
        for n, text in _cpp_candidates(out[0], ls):
            after = _cpp_errors(replace_line(code, n, text))
            if not after or (after[0]["line"] > out[0]["line"] and len(after) <= len(out)):
                out[0] |= {"line": n, "fix": {"line": n, "old": ls[n - 1], "text": text}}
                break
    return [{k: v for k, v in p.items() if k != "col"} for p in out]


def _cpp_errors(code):
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "solution.cpp").write_text(code + "\n")
        try:
            _, err = tool(
                [
                    cpp_code.compiler(),
                    "-std=c++20",
                    "-w",
                    "-fsyntax-only",
                    "-fdiagnostics-parseable-fixits",
                    *cpp_code.extra(),
                    "-include",
                    str(cpp_code.ready_header("harness.hpp", ()) / "harness.hpp"),
                    "solution.cpp",
                ],
                20,
                tmp,
            )
        except subprocess.TimeoutExpired:
            return []
    ls, out = code.split("\n"), []
    for part in re.split(r"(?m)^(?=solution\.cpp:\d+:\d+: (?:fatal )?error: )", err)[1:]:
        m = re.match(r"solution\.cpp:(\d+):(\d+): (?:fatal )?error: (.+)", part)
        item = {"line": min(int(m[1]), len(ls)), "col": int(m[2]), "message": m[3]}
        edits = [
            (
                int(x[1]),
                int(x[2]),
                int(x[3]),
                int(x[4]),
                re.sub(r"\\(.)", lambda c: {"n": "\n", "t": "\t"}.get(c[1], c[1]), x[5]),
            )
            for x in re.finditer(r'(?m)^fix-it:"solution\.cpp":\{(\d+):(\d+)-(\d+):(\d+)\}:"((?:[^"\\]|\\.)*)"', part)
        ]
        if edits and len({n for a, _, b, _, _ in edits for n in (a, b)}) == 1 and edits[0][0] <= len(ls):
            n = edits[0][0]
            b = ls[n - 1].encode()  # compilers count bytes
            for _, c1, _, c2, new in sorted(edits, reverse=True):
                b = b[: c1 - 1] + new.encode() + b[c2 - 1 :]
            text = b.decode(errors="replace")
            if text != ls[n - 1] and "\n" not in text:
                item["fix"] = {"line": n, "old": ls[n - 1], "text": text}
        out.append(item)
        if len(out) == 5:
            break
    return out


def check(code, lang):
    if lang == "python":
        return _python(code)
    with SLOTS:
        return _cpp(code)


def better(code, lang, line, text):
    """Does replacing this line remove the first error, or at least move it further down?"""
    was, now = check(code, lang), check(replace_line(code, line, text), lang)
    return bool(was) and (
        not now or now[0].get("calm", False) or (now[0]["line"] > was[0]["line"] and len(now) <= len(was))
    )
