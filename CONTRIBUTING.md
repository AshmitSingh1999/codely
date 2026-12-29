# Working on Codely

Read [ARCHITECTURE.md](ARCHITECTURE.md) first; it says which part does what.

## Set up

Python 3.12+, Node 20.9+, and `clang++` or `g++`. The `claude` command is optional.

```
git clone https://github.com/AshmitSingh1999/codely.git
cd codely
./start.sh
```

This installs everything and opens http://localhost:3210. The interface reloads when you save a file. The API does not: stop with Ctrl+C and start again.

To try things without touching your own progress, use another database: `PREP_DB=/tmp/try.db ./start.sh`.

## Check your change

```
./check.sh             # formatting, lint, types, tests: about a minute
./check.sh --content   # also every guide, lesson and card: some minutes more, needs clang++
./check.sh --fix       # formats the code and corrects simple lint problems first
```

| Tests | Cover |
|---|---|
| `test_architecture.py` | The layers, and that every endpoint is in `docs/API.md` |
| `test_api.py` | Endpoints, with Claude replaced by a stand-in |
| `test_core.py` | Import, plan, reviews |
| `test_judge.py` | Wrong, unfinished and runaway code in both languages |
| `test_syntax.py`, `test_tracer.py` | Error fixes and recorded steps |

There are no automated browser tests, so open the page you changed, also at phone width.

## Rules

- **Imports follow the layers.** `api` uses `study`, `engine` and `ai`; those use only `core`.
- **Endpoints hold no logic.** They check input, call a function and choose the status code.
- **Only `ai/claude.py` starts Claude**, and only `engine/sandbox.py` and `engine/tracer.py` start code.
- **Components use `call()` or `useApi()`** from `lib/api.ts`, never `fetch`.
- **Comments say why**, not what the next line does. Every module starts with one sentence on its job.
- **Text in the app is short and plain**, and an error says what to do next.
- **Do not copy question statements or tests from LeetCode** or similar sites.
- **Never commit `data/`**; it holds your own progress.

`frontend/AGENTS.md` is written by Next.js. Read the guide it names before using a Next.js feature for the first time.

## Send a change

Make a branch, run `./check.sh`, and open a pull request that says what changes for the person using the app, why, and what you checked. If you made a decision that
others will wonder about, add a line to the table in `ARCHITECTURE.md`.
