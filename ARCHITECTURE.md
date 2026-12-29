# Architecture

How Codely is built, why it is built that way, and where to change things. For setting up and running the checks see
[CONTRIBUTING.md](CONTRIBUTING.md); for every endpoint see [docs/API.md](docs/API.md).

- [The whole picture](#the-whole-picture)
- [Backend layers](#backend-layers)
- [Frontend](#frontend)
- [What happens when you type](#what-happens-when-you-type)
- [Running code](#running-code)
- [Claude](#claude)
- [Planning and reviews](#planning-and-reviews)
- [Data](#data)
- [Content and its checks](#content-and-its-checks)
- [Security](#security)
- [Decisions and their reasons](#decisions-and-their-reasons)
- [Where to change what](#where-to-change-what)
- [Known limits](#known-limits)

## The whole picture

Codely is for one person on one computer. There is no account, no cloud service and no build step for content.

```mermaid
flowchart LR
  B["Browser<br/>localhost:3210"] --> W["Next.js<br/>pages, editor, drawings"]
  W -- "/api/* is passed on" --> A["FastAPI<br/>127.0.0.1:8321"]
  A --> D[("SQLite<br/>data/prep.db")]
  A --> C["content/*.json<br/>checked guides"]
  A --> R["Your code<br/>as a separate, limited process"]
  A --> L["claude command<br/>your own login"]
```

| Part | Job |
|---|---|
| Next.js (`frontend/`) | Everything you see. In the browser it keeps only the running stopwatch and the on/off switch for comments. |
| FastAPI (`backend/`) | Data, planning, running and checking code, asking Claude |
| SQLite (`data/prep.db`) | Your progress, code, notes, maps and settings. The only thing worth backing up. |
| `content/` | Guides, lessons and map cards. Read-only for the app, produced and checked by `pipeline/`. |

`start.sh` starts both servers for local use. `docker/run.sh` does the same inside the container, where only port 3210 is published.

## Backend layers

```mermaid
flowchart TD
  main["main.py<br/>startup, localhost rule"] --> api
  api["api/<br/>endpoints"] --> study["study/<br/>plan and progress"]
  api --> engine["engine/<br/>runs code"]
  api --> ai["ai/<br/>asks Claude"]
  study --> core["core/<br/>database, content, date"]
  engine --> core
  ai --> core
```

**The rule:** a package imports only from packages below it, never sideways or upwards. `study`, `engine` and `ai` do not know about each other. When a
feature needs two of them, the endpoint in `api/` connects them. Only `main.py` may use everything, because it starts the app.
`backend/tests/test_architecture.py` fails if this is broken.

| Package | Contains | Does not contain |
|---|---|---|
| `core/` | `db` (schema, connections), `content` (reads the JSON), `clock` (today in your time zone) | Anything about planning or code |
| `study/` | `importer` (tracker to database), `curation` (pattern tiers and picks), `planner`, `reviews`, `catalog` (questions with your progress), `maps`, `progress` (numbers and Excel), `workspace` (your code and tests) | HTTP, processes |
| `engine/` | `judge` (the two entry points: `test` and `live`), `sandbox` (limits), `python_code`, `cpp_code`, `cpptrace` (follows C++), `runner` and `tracer` (follow Python), `syntax` (errors and fixes), `compare`, `edits`, `examples` | The user's progress; it gets everything as arguments |
| `ai/` | `claude` (the only module that starts the `claude` command), `coach` (what is asked while you write), `research` (background web research) | Decisions about when to ask; the editor makes those |
| `api/` | One module per area: `settings`, `plan`, `patterns`, `questions`, `editor`, `notes`, `progress`, `research` | Logic. It checks input, calls the packages above and picks status codes. |

`engine/runner.py` is special: it is not imported but started as its own Python process, so it uses only the standard library.

## Frontend

| Path | Contains |
|---|---|
| `app/` | One folder per page. Pages load data and arrange components. |
| `components/shell.tsx`, `ui.tsx` | Navigation and small shared pieces |
| `components/player.tsx` | Draws recorded steps (arrays, trees, lists, grids, the call stack). Used for stored dry runs and for your own code. |
| `components/board.tsx` | The editable maps |
| `components/workbench/` | The editor and everything around it |
| `lib/api.ts` | `call()`, `useApi()` and the types of every answer. **Components do not call `fetch` themselves.** |
| `proxy.ts` | Refuses requests that do not come to `localhost` |

The workbench is one hook per concern and one component per panel. `workbench.tsx` only connects them.

```mermaid
flowchart LR
  code(["your code"]) --> useDraft --> save[("saved")]
  code --> useLive --> PicturePanel
  code --> useSyntax --> useCoach
  useLive -- "it gives an answer" --> useTests --> TestsPanel
  useLive --> useCoach
  useTests --> useCoach
  useCoach --> CoachPanel
  useCoach -- "notes between the lines" --> Editor
```

## What happens when you type

Everything starts from a pause in typing. Local work comes first; Claude comes last and often not at all.

| After | Hook | Request | Result |
|---|---|---|---|
| 150 ms | `useSyntax` | `POST /api/check` | Errors under the line, with a fix if a tried one works. Also gets a Claude process ready, which uses nothing. |
| 350 ms | `useLive` | `POST /api/questions/{id}/live` | The picture |
| 600 ms | `useDraft` | `PUT /api/questions/{id}/draft` | Saved |
| As soon as the code gives an answer | `useTests` | `POST /api/questions/{id}/test` | All tests, without asking |

`useCoach` then decides whether Claude is worth asking:

```mermaid
flowchart TD
  P["pause"] --> S{"does it parse<br/>and compile?"}
  S -- "no, and we have a fix" --> N1["show the fix, no Claude"]
  S -- "no, and no fix" --> F["POST /api/fix<br/>Claude repairs one line"] --> T1{"does the first error go away<br/>or move further down?"}
  T1 -- yes --> N2["show it"]
  T1 -- no --> N3["show only the explanation"]
  S -- yes --> Q{"tests"}
  Q -- "all pass" --> N4["nothing to say, no Claude"]
  Q -- "one fails" --> C["POST …/coach<br/>with the failing case"] --> V["POST …/prove<br/>runs the tests with the change"] --> V2{"more tests pass?"}
  V2 -- yes --> N5["comment and a fix you accept with Tab"]
  V2 -- no --> N6["comment only"]
  Q -- "not finished yet" --> H["POST …/coach<br/>one short thought"]
```

The pause and the least time between requests are in `TIMING` in `use-coach.ts`. Three rules hold everywhere:

1. **A result counts only for the code it was made from.** Each result carries that code, and late answers to older code are dropped.
2. **A fix is shown only after it was tried.** Syntax fixes are parsed or compiled, logic fixes are run against the tests.
3. **Suggestions never enter your code by themselves.** Only Tab, *Fix it* or *Keep* do that.

**Two tabs.** Each page has an id, and each save names the version it started from. If another tab has saved something newer, the server answers 409 and the
editor asks which one to keep.

## Running code

`engine/judge.py` has two entry points. `test` runs all cases and compares the answers. `live` runs one input and records every step.

**A recorded step** is `{l: line, f: function, d: depth, v: variables, r: returned value}`. Both languages produce the same form, so one player draws both.

- **Python** is followed with `sys.settrace` inside `runner.py`, in its own process.
- **C++** has no such hook, so `cpptrace.py` parses the code with tree-sitter and adds a recorder call before each statement (`cpp/trace.hpp`). Calls are
  added on the same line, so line numbers in messages stay the ones you see. Macros that hide a loop, such as `rep(i, n)`, are written out first.

**Tests** are the guide's hand-written cases, then yours, then 60 random ones answered by the guide's tested solution. C++ tests are built with the address and
undefined-behaviour sanitizers, and `cpp_code.crash` turns their report into one plain sentence.

**Speed.** Reading the C++ standard library is most of a compile, so `cpp_code.ready_header` compiles it once for each set of flags.

**Limits**, all in `sandbox.py`: 5 seconds, 1536 MB of memory, a limit on file size and output, four runs at once, and the whole process group is ended afterwards.

## Claude

`ai/claude.py` runs the `claude` command you are already signed in to. There is no API key in this project.

- **In the editor** (`quick=True`) a process that has already started is waiting for the question, which roughly halves the wait. It ends after ten unused minutes.
- **For research** a new process runs with web search, in the background. The result is stored in `jobs`.
- **It has no tools for files or commands**, and web tools only for research. Its answers are JSON with known fields; anything else is an error.
- **Your code and web pages are given as information, not instructions.**
- **What it may say** is in the prompts in `coach.py`: correct your approach, do not finish your code, never reveal the stored solution.

**Keeping usage low:** Sonnet at low effort, a short system prompt, only the last three comments as history, and no request when local checks are enough.

## Planning and reviews

- `curation.py` holds three tiers of patterns and the questions picked for each. The importer turns them into `queue`.
- Every morning's check-in (`planner.check_in`) builds a day from the front of the queue: reviews that are due first, then new work that fits your hours.
- `planner.forecast` simulates the remaining days. If the plan does not fit, `drop_proposal` suggests what to leave out. Nothing is dropped until you agree.
- `reviews.py` sets when a question comes back: 3 days at first, longer after a quick solve, the same after a hint, 1 day after a failure.

## Data

Tables are defined in `core/db.py`.

| Table | Holds | Can be rebuilt? |
|---|---|---|
| `patterns`, `questions`, `picks` | The tracker | Yes, from `content/tracker.xlsx` (a tier you changed is lost) |
| `queue`, `day`, `day_items` | The plan and each day's list | No |
| `attempts`, `reviews` | What you solved and when it returns | No |
| `drafts`, `mytests` | Your code and the examples you pasted | No |
| `notes`, `canvases` | Your notes and changed maps | No |
| `jobs` | Research results | No |
| `settings` | Language, hours, dates | No |
| `mocks` | Unused; keeps the history of older installs | No |

**Changing the schema.** It is applied at every start with `CREATE TABLE IF NOT EXISTS`. A new table needs nothing else. A new column on an existing table needs
an `ALTER TABLE` step at startup, because people already have databases. Do not drop or rename tables that hold someone's work.

## Content and its checks

```mermaid
flowchart LR
  S["content/dsa/src/*.guide<br/>written by hand"] --> V["pipeline/verify.py"] --> J["content/dsa/*.json<br/>verified: true or false"] --> app["the app"]
```

`verify.py` runs every solution in Python and C++ on the hand-written cases and 200 random ones, compares all of them with the simplest approach, and records the dry
run. A guide that fails is stored with the reason, and the app does not present its code as correct. The checks compare answers with `engine/compare.py`, the same
module the app uses. Formats are described in [pipeline/FORMAT.md](pipeline/FORMAT.md).

## Security

The app has no login, so everything depends on only this computer reaching it.

| Risk | What stops it |
|---|---|
| Others on your network | Both servers listen on 127.0.0.1. Docker publishes the port on 127.0.0.1 only. |
| A website you visit calling the app | `main.local_only` refuses other origins; `proxy.ts` and the same rule refuse other host names (DNS rebinding) |
| Code that runs away | The limits in `sandbox.py` |
| Text on web pages or in code steering Claude | No file or command tools, a fixed answer format, and suggestions only you can accept |

**What it does not protect against:** the code you run has the rights of your user account (or of the container's unprivileged user). The limits stop
accidents, not attacks, so run only code you trust. Another program or page served from `localhost` on this computer can also call the API.

## Decisions and their reasons

The full record, with what was asked and answered, is in [brainstorming/01-decision-log.md](brainstorming/01-decision-log.md). These shape the code most:

| Decision | Reason | Cost |
|---|---|---|
| SQLite and plain SQL, no ORM | One user, one file, easy to back up | Schema changes are written by hand |
| The `claude` command instead of an API key | Uses the login you already have; nothing secret to store | Slower to start, hence the waiting process |
| Follow C++ by adding calls to the source | Works with clang and g++, inside Docker, and half-finished code still shows its steps. A debugger is slow and needs extra rights. | The parser must know each kind of statement |
| Local checks before Claude | Faster, free, and right more often | More code than asking Claude everything |
| Prove a fix before showing it | A confident wrong fix is worse than none | One more test run |
| Checked content in the repository | Works offline; every solution has been run | The repository is larger |
| No LeetCode statements or tests | Its terms forbid copying them | You paste the examples yourself |

## Where to change what

| To | Go to |
|---|---|
| Change when or how often Claude speaks | `TIMING` and `need` in `frontend/components/workbench/use-coach.ts` |
| Change what Claude may say | The prompts in `backend/app/ai/coach.py` |
| Use another model | `_launch` in `backend/app/ai/claude.py` |
| Offer a new automatic syntax fix | `_py_candidates` or `_cpp_candidates` in `backend/app/engine/syntax.py`, with a test in `test_syntax.py` |
| Draw a new kind of value | `snap` in `runner.py`, `cpp/trace.hpp`, then `player.tsx` |
| Explain a crash better | `crash` in `backend/app/engine/cpp_code.py` |
| Change limits on time or memory | `backend/app/engine/sandbox.py` and its callers in `judge.py` |
| Add a question guide | `content/dsa/src/<id>.guide`, then `pipeline/verify.py <id>` |
| Change tiers or picked questions | `backend/app/study/curation.py` |
| Change review gaps | `backend/app/study/reviews.py` |
| Add an endpoint | The module in `backend/app/api/` for its area, a type in `frontend/lib/api.ts`, a line in `docs/API.md` |
| Change colours | The variables at the top of `frontend/app/globals.css` |

## Known limits

- The live picture stops at 1,500 steps, so keep its input small.
- C++ that compiles but uses something the recorder cannot follow shows a message instead of a picture. Tests still run.
- For questions without a guide, your own tests need an exact match, because the app does not know which other answers are valid.
- One person at a time: there are no accounts, and two people sharing one install share one plan.
