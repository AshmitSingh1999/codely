"""What Claude is asked while you write: one short comment, or the repair of one broken line."""

import json

from . import claude

COACH = {
    "type": "object",
    "required": ["mood", "say", "line"],
    "properties": {
        "mood": {"type": "string", "enum": ["good", "think", "bug"]},
        "say": {"type": "string"},
        "line": {"type": "integer", "description": "The line of their code this is about, or 0"},
    },
}


WANTS = {
    "auto": "They are in the middle of writing and did not ask anything. Share the one thought that helps most right now: what is going well, a question that "
    "opens the next step, or a bug you can see. Unfinished code is normal, so never complain that it is incomplete.",
    "hint": "They pressed “Give me a hint”. Give the smallest hint that gets them moving again, one step beyond any hint already given.",
    "ask": "They typed a question, in `their_question`. Answer it directly and briefly. If it asks for the answer itself, you may explain the approach in words.",
}


def comment(facts, want):
    """One short comment on the code being written, with a small correction when a finished attempt gives wrong answers."""
    prompt = (
        WANTS[want]
        + """
Reply as {"mood": "good" | "think" | "bug", "say": string, "line": the line of their code it is about or 0, "edits": [{"line": int, "text": string}]}.
- `say`: at most two short plain sentences (four for a typed question), naming their variable or line. No code, and do not name the final technique unless they use it already or asked.
- Say only what is true of the code shown; trace it before calling something a bug. State an expected answer only if `last_run` gives it. `tested_solution` is only for you: never reveal it. Another correct approach is fine. Do not repeat `already_said`.
- `edits`: only when `last_run` shows a wrong answer, a crash or a time-out AND their code is a complete attempt: the smallest correction of their own approach, at most 4 lines. `text` replaces that whole line, indentation included, and may contain line breaks. Then `say` explains the mistake and why the change is right.
- If the code is unfinished, or its approach has to be replaced, `edits` is [] and `say` asks the question that leads to the next step.
- `mood`: bug only for a real mistake.
"""
        + json.dumps(facts, ensure_ascii=False)
    )
    r = claude.ask(prompt, COACH, False, timeout=60, quick=True)
    return {**r, "edits": r.get("edits") or []}


FIX = {"type": "object", "required": ["line", "text", "why"]}


def fix_line(facts):
    """Repairs one line that does not parse or compile. Never improves the logic."""
    return claude.ask(
        """This code does not parse or compile. Correct the one line causing the first error, changing as little as possible: syntax or type only, never the logic.
If a value or condition has not been written yet, do not guess it: return the line unchanged and say in `why` what is missing.
Reply as {"line": the line number to replace, "text": the whole corrected line, "why": one short plain sentence}.
"""
        + json.dumps(facts, ensure_ascii=False),
        FIX,
        False,
        timeout=60,
        quick=True,
    )
