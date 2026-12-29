"""Everything specific to Python: reading the code, making empty starters, and the job handed to runner.py."""

import ast
import json
import sys

from . import tracer
from .sandbox import Problem, execute


def starter(code, used):
    out = []
    for n in ast.parse(code).body:
        if isinstance(n, ast.FunctionDef) and n.name in used:
            out.append(f"def {n.name}({ast.unparse(n.args)}):\n    pass\n")
        elif isinstance(n, ast.ClassDef):
            ms = [m for m in n.body if isinstance(m, ast.FunctionDef) and (m.name in used or m.name == "__init__")]
            if all(m.name == "__init__" for m in ms):
                out.append(ast.get_source_segment(code, n) + "\n")
            elif n.name in used:
                out.append(
                    f"class {n.name}:\n"
                    + "\n".join(f"    def {m.name}({ast.unparse(m.args)}):\n        pass\n" for m in ms)
                )
    return "\n\n".join(out)


def job(g, code, mode, cases):
    entry = g["entry"] if g else entry_of(code)
    return {
        "mode": mode,
        "code": code,
        "driver": g.get("py_driver") if g else None,
        "entry": entry,
        "user": True,
        "types": g.get("types") if g else types_of(code, entry),
        "ret": g.get("ret") if g else None,
        "inplace": g.get("inplace") if g else inplace_of(code, entry),
        "cases": cases,
        "cap": tracer.STEP_CAP,
        "cpu": 11,
    }


def parse(code):
    try:
        return ast.parse(code)
    except SyntaxError as e:
        raise Problem(f"Line {e.lineno}: {e.msg}", [{"line": e.lineno or 1, "message": e.msg}]) from None
    except (ValueError, RecursionError, MemoryError) as e:
        raise Problem(str(e) or "This code could not be read.") from None


def functions(tree):
    for n in tree.body:
        if isinstance(n, ast.FunctionDef):
            yield n, False
        elif isinstance(n, ast.ClassDef) and n.name == "Solution":
            for m in n.body:
                if isinstance(m, ast.FunctionDef) and not m.name.startswith("__"):
                    yield m, True


def entry_of(code):
    tree = parse(code)
    called = {
        n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
    }
    fs = [f.name for f, _ in functions(tree)]
    if not fs:
        raise Problem("Paste the function from the question page first, then write inside it.")
    return next((f for f in reversed(fs) if f not in called), fs[-1])


def types_of(code, entry):
    """Linked lists and trees are recognised from annotations such as Optional[TreeNode]."""
    f, method = next((f, m) for f, m in functions(parse(code)) if f.name == entry)
    out = []
    for a in f.args.args[1 if method else 0 :]:
        t = ast.unparse(a.annotation) if a.annotation else ""
        out.append("tree" if "TreeNode" in t else "" if "ListNode" not in t else "lists" if "List[" in t else "list")
    return out


def inplace_of(code, entry):
    """A function that never returns a value answers by changing its first argument."""
    f = next(f for f, _ in functions(parse(code)) if f.name == entry)
    return None if any(isinstance(n, ast.Return) and n.value is not None for n in ast.walk(f)) else 0


def run(job, timeout, tmp):
    return execute([sys.executable, "-I", str(tracer.RUNNER)], json.dumps(job), timeout, tmp)


def pointers(tree):
    out = {}
    ident = lambda n: n.id if isinstance(n, ast.Name) else None
    for n in ast.walk(tree):
        if not isinstance(n, ast.Subscript):
            continue
        a, i = n.value, ident(n.slice)
        name, hint = (
            (ident(a), i)
            if isinstance(a, ast.Name)
            else (ident(a.value), [ident(a.slice), i])
            if isinstance(a, ast.Subscript)
            else (None, None)
        )
        if (
            name
            and hint
            and (isinstance(hint, str) or all(hint))
            and hint not in out.setdefault(name, [])
            and len(out[name]) < 6
        ):
            out[name].append(hint)
    return out
