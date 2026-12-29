"""Parses .guide source files. See pipeline/FORMAT.md."""

import json
import re


class GuideError(Exception):
    pass


MARK = re.compile(r"\s*(?:#|//)@([\w,]+)\s*$")


def strip_marks(code):
    lines, marks = [], {}
    for i, ln in enumerate(code.rstrip("\n").split("\n"), 1):
        m = MARK.search(ln)
        if m:
            marks[i] = m.group(1).split(",")
            ln = ln[: m.start()]
        lines.append(ln)
    return "\n".join(lines) + "\n", marks


def fences(text):
    out = {}
    for lang, body in re.findall(r"^```([\w-]+)\n(.*?)^```\s*$", text, re.S | re.M):
        out[lang] = body
    return re.sub(r"^```[\w-]+\n.*?^```\s*$", "", text, flags=re.S | re.M).strip(), out


def parse(text, slug):
    parts = re.split(r"^=== *(.+?) *$", text, flags=re.M)
    if parts[0].strip():
        raise GuideError("text before the first === section")
    g = {"id": slug, "approaches": []}
    bullets = lambda b: [x.strip() for x in re.split(r"^- ", b, flags=re.M) if x.strip()]
    for head, body in zip(parts[1::2], parts[2::2]):
        key, *rest = [x.strip() for x in head.split("|")]
        if key == "meta":
            g.update(json.loads(body))
        elif key in ("hints", "mistakes", "followups"):
            g[key] = bullets(body)
        elif key in ("summary", "spot"):
            g[key] = body.strip()
        elif key == "cases":
            g["cases"] = []
            for ln in filter(str.strip, body.splitlines()):
                a, e = ln.rsplit("=>", 1)
                g["cases"].append([json.loads(a), json.loads(e)])
        elif key in ("gen", "check", "driver"):
            f = fences(body)[1]
            if key == "driver":
                g["py_driver"], g["cpp_driver"] = f.get("python"), f.get("cpp")
            else:
                g[key] = f["python"]
        elif key == "approach":
            idea, f = fences(body)
            py, pm = strip_marks(f["python"])
            cpp, cm = strip_marks(f["cpp"])
            back = {}
            for ln, ms in cm.items():
                for m in ms:
                    back.setdefault(m, []).append(ln)
            g["approaches"].append(
                {
                    "name": rest[0],
                    "time": rest[1],
                    "space": rest[2],
                    "idea": idea,
                    "python": py,
                    "cpp": cpp,
                    "map": {str(ln): sorted({c for m in ms for c in back.get(m, [])}) for ln, ms in pm.items()},
                }
            )
        else:
            raise GuideError(f"unknown section {key!r}")
    for k in ("entry", "summary", "spot", "hints", "mistakes", "followups", "cases", "gen", "sample"):
        if not g.get(k):
            raise GuideError(f"missing {k}")
    if len(g["hints"]) != 3:
        raise GuideError("exactly three hints are required")
    if len(g["approaches"]) < 2:
        raise GuideError("needs a brute-force and an optimal approach")
    return g
