"""Reads examples pasted from a question page."""

import json
import re

from .sandbox import Problem


def examples(text):
    """Turns pasted examples ("Input: nums = [2,7], target = 9  Output: [0,1]") into [(args, expected)]."""
    out, dec = [], json.JSONDecoder()

    def values(s):
        got, i = [], 0
        while m := re.compile(r"[\s,;]*(?:[A-Za-z_]\w*\s*=\s*)?").match(s, i):
            if m.end() >= len(s):
                break
            try:
                v, i = dec.raw_decode(s, m.end())
            except ValueError:
                raise Problem(f"Could not read this part of the input: {s[m.end() : m.end() + 40].strip()}") from None
            got.append(v)
        return got

    for m in re.finditer(
        r"Input:?\s*(.*?)\s*Output:?\s*(.*?)(?=\s*(?:Explanation|Example|Constraints|Note|Input|Follow[- ]up)\b|\Z)",
        text,
        re.S,
    ):
        args, want = values(m[1].replace("\u00a0", " ")), values(m[2].replace("\u00a0", " "))
        if not args or len(want) != 1:
            raise Problem("Each example needs an Input part and one Output value.")
        out.append((args, want[0]))
    if not out:
        raise Problem("No examples found. Copy the text from “Input:” to the end of “Output:” on the question page.")
    return out
