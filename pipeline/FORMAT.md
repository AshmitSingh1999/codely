# Content formats

## 1. Question guides: `content/dsa/src/<question-id>.guide`

Copy the shape of `two-sum.guide`. Sections start with `=== name`. Check with
`backend/.venv/bin/python pipeline/verify.py <question-id> ...`. The gate runs both languages on your cases plus 200
random ones, compares everything with the first approach, and records the trace.

**meta** (JSON): `entry` (function name) and `sample` (argument list for the dry run) are required. Optional:
- `types`: per-argument conversion: `"list"` (linked list), `"tree"` (level-order with nulls), `"lists"`, or `""`.
  A cyclic list argument is written `{"vals": [3,2,0,-4], "pos": 1}`.
- `ret`: `"list"` or `"tree"` when the function returns one, so an empty result compares as `[]`.
- `inplace`: index of the argument that holds the answer when the function returns nothing (C++ always reports argument 0).
- `compare`: `"exact"` (default), `"sorted"` (outer order free), `"sorted2"` (inner and outer order free).
- `view`: how the player draws pointers. `{"nums": ["i","j"]}` puts index variables i and j under array `nums`.
  For grids and DP tables: `{"dp": [["i","j"]]}` highlights cell (i, j). Use names exactly as in the Python code.

**summary**: one or two sentences in your own words. Never copy the LeetCode statement.
**spot**: how to recognise the pattern in this question.
**hints**: exactly three bullets: (1) restate or observe, (2) name the idea, (3) the algorithm without code.
**mistakes**, **followups**: 2-3 bullets each.
**cases**: 4 or more lines `[args] => expected`, including edge cases. Work out the expected values by hand.
**gen**: python `def gen(rng)` returning one small random valid argument list (brute force must be fast on it).
**check** (optional): python `def check(args, got, want)` when several answers are valid. `want` may come from another approach.
**driver** (optional): python and cpp fences with hidden glue. For class-design questions the traced class goes in the
approach, and the driver defines the entry function, e.g. `run(ops, args)` returning a list of results (null for void). Set
`"cpp_entry": "Driver::run"` and define `class Driver { public: ... run(...) {...} };` in the cpp fence.
Driver lines are not traced. Every value in `args` must have one C++ type (e.g. `vector<vector<int>>`).

**approach | name | time | space**: brute force first, optimal last; a middle one only if it teaches something.
One or two sentences of idea, then a `python` fence and a `cpp` fence.
- Write both with the same structure. End each executable Python line with `#@a`, `#@b`, ... and the matching C++ line(s) with
  `//@a`. Several C++ lines may share a mark, and one line may carry several: `//@a,b`. Every Python line that executes needs a
  match, including inner `def` lines and `nonlocal`-free helpers; `def` of the entry function itself does not.
- Python: LeetCode-style free function (or class for design questions). `deque`, `defaultdict`, `Counter`, `heapq`, `inf`,
  `ListNode`, `TreeNode` and similar are already available. Clear variable names: they are shown in the dry run. No comprehensions
  that hide the key step.
- C++: `class Solution { public: ... };` with LeetCode's signature. C++17 features only. Use int unless overflow is possible.
- Undefined behaviour and out-of-bounds access are caught by sanitizers and fail the guide.

**sample**: small enough to follow, large enough to show the idea. Aim for 15-80 steps in the optimal approach.

Never weaken a test to make a guide pass. If the gate disagrees with you, find out which side is wrong.

## 2. Pattern lessons: `content/patterns/<pattern-id>.json`

```
{"id": "...", "idea": "2-4 sentences: the core insight, plain words",
 "signals": ["3-5 phrases or shapes in a question that point here"],
 "not_when": ["1-3 look-alikes and what to use instead"],
 "template": {"python": "...", "cpp": "..."},
 "template_notes": "what varies between questions, and what never does",
 "pitfalls": ["2-4"],
 "base": "<question-id: simplest form>",
 "relations": [{"from": "<question-id>", "to": "<question-id>", "change": "at most 8 words: what changes"}]}
```
`relations` is a tree rooted at `base` covering every question that `backend/.venv/bin/python pipeline/related.py <pattern-id>`
lists. Each question appears exactly once as `to` (except the base). Hang a question off the one it most directly modifies.
Check with `backend/.venv/bin/python pipeline/verify_lessons.py`.

## 2b. Question cards for the map: `content/cards/<pattern-id>.json`

```
{"<question-id>": {"relates": "...", "tests": "...", "trap": "..."}}
```
One entry for every question that `pipeline/related.py <pattern-id>` lists. Each value is one plain sentence of 6 to 28 words.
- `relates`: how its solution builds on its parent in the lesson's `relations`: what is kept and what is different, naming the parent question.
  For the base question: why it is the plainest form of the pattern.
- `tests`: what an interviewer learns from it, meaning the specific skill or insight it separates people on. Never claim how often or where it is asked.
- `trap`: the concrete mistake people make on this question, with the input or line where it bites.
All three must be specific to that question: a sentence that would also fit its neighbour is not good enough.
Check with `backend/.venv/bin/python pipeline/verify_cards.py [pattern-id ...]`.

## 3. Design content: `content/hld/<id>.md`, `content/lld/<id>.md`

Markdown. First line `# Title`. Diagrams as ```mermaid fences. Every file ends with `## Rubric` (5-8 `- ` bullets, each a thing an
interviewer would tick) and `## Sources` (links you actually opened or found by search).

- HLD building blocks: the problem, options with a comparison table, how to choose, numbers worth knowing (say when approximate),
  failure modes, what a senior candidate says about it, 3 practice prompts. 700-1100 words.
- HLD designs: Requirements, Estimates, API, Data model, High-level design (diagram), Deep dives (2-3), Trade-offs, Follow-ups.
- LLD: code comes in pairs: a `python` fence immediately followed by a `cpp` fence. Each fence is a complete program that runs on its
  own, contains asserts, and exits 0. `backend/.venv/bin/python pipeline/verify_lessons.py` runs them all.
