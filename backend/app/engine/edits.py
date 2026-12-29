"""Changes to single lines of code, as suggested by the compiler or by Claude."""


def replace_line(code, line, text):
    ls = code.split("\n")
    ls[line - 1] = text
    return "\n".join(ls)


def usable(code, edits, limit=4):
    """Claude's edits as [{line, old, text}], leaving out lines that do not exist or do not change. Too many edits is a rewrite: none are kept."""
    lines, out = code.split("\n"), {}
    for e in edits:
        n, text = (e.get("line"), e.get("text")) if isinstance(e, dict) else (None, None)
        if (
            isinstance(n, int)
            and isinstance(text, str)
            and 1 <= n <= len(lines)
            and text.rstrip() != lines[n - 1].rstrip()
        ):
            out[n] = {"line": n, "old": lines[n - 1], "text": text.rstrip()}
    return list(out.values()) if len(out) <= limit else []


def apply(code, edits):
    """The code with every edit made. Line numbers all refer to the code as given."""
    lines = code.split("\n")
    for e in edits:
        if e["line"] <= len(lines):
            lines[e["line"] - 1] = e["text"]
    return "\n".join(lines)
