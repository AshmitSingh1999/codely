# API

Used by the interface only, and answered only on this computer. All bodies and answers are JSON. While the app runs through `./start.sh`, FastAPI also shows every
field at http://localhost:8321/docs.

**Every request** may send `X-Timezone` (such as `Europe/Paris`); it decides which day "today" is. Errors are `{"detail": "a sentence to show"}`:
400 or 422 for input that is not accepted, 403 for other sites, 404 for unknown ids, 409 when another tab saved newer code, 503 when Claude cannot answer.

`language` is `python` or `cpp`. `args` is a list with one value per parameter.

## Settings and plan

| Endpoint | Does | Body |
|---|---|---|
| `GET /api/settings` | Language, hours, dates and the kinds of mistakes | |
| `PUT /api/settings` | Changes any of them | `language`, `hours`, `start`, `end`, all optional |
| `GET /api/today` | Today's list and whether you are on pace | |
| `POST /api/today/check-in` | Builds or rebuilds today; finished items stay | `hours` |
| `POST /api/items/complete` | Marks an item done or not done | `kind`, `ref`, `done` |
| `GET /api/plan` | The days ahead, what does not fit, and what could be dropped | |
| `POST /api/plan/drop` | Drops items you agreed to | `ids` |
| `POST /api/plan/restore` | Brings them back | `ids` |

## Patterns, questions and maps

| Endpoint | Does | Body |
|---|---|---|
| `GET /api/patterns` | All patterns with progress | |
| `GET /api/patterns/{pid}` | Lesson, questions and your note | |
| `PUT /api/patterns/{pid}/tier` | Moves it to another tier and rebuilds the queue | `tier`: `A`, `B` or `C` |
| `GET /api/questions` | Up to 60 questions whose title, topic or pattern contains `?q=`, or with that number | |
| `GET /api/questions/{qid}` | Guide, starters, your code, tests, attempts and note | |
| `POST /api/questions/{qid}/attempts` | Logs an attempt and sets the next review | `minutes`, `outcome` (`cold`, `hint`, `failed`), `hint_level`, `mistake`, `trigger_note`, `note` |
| `POST /api/questions/{qid}/trace` | Dry run of a stored solution on your input | `approach`, `args` |
| `GET /api/notes/{kind}` | All notes of one kind | |
| `PUT /api/notes/{kind}/{ref}` | Saves a note; `kind` is `question` or `pattern` | `body` |
| `GET /api/canvas/{scope}/{ref}` | A map: the generated part and your changes; `scope` is `pattern` or `topic` | |
| `PUT /api/canvas/{scope}/{ref}` | Saves your version | The map |
| `DELETE /api/canvas/{scope}/{ref}` | Back to the generated map | |

## Editor

Requests that carry code send `language` and `code` (at most 40,000 characters). Code that does not run is a normal answer with `error` and `line`, not an HTTP error.

| Endpoint | Does | Also sends | Answers |
|---|---|---|---|
| `PUT /api/questions/{qid}/draft` | Saves your code | `tab`, `seen` (the version you started from), `force` | `ok`, or 409 |
| `POST /api/questions/{qid}/live` | Runs once and records each step | `args` | `steps`, `result`, `error`, `line`, `printed`, `truncated`, `view`; with a guide also `want` and `ok` |
| `POST /api/questions/{qid}/test` | Runs all tests | | `passed`, `total`, `cases`, `fail`, `error`, `line`, `printed` |
| `POST /api/check` | Syntax and type errors | `warm`: get a Claude process ready | `[{line, message, fix, calm}]` |
| `POST /api/fix` | Claude repairs one line that does not compile | `line`, `message` | `why`, `fix` or null if it did not help |
| `POST /api/questions/{qid}/coach` | One comment from Claude | `want` (`auto`, `hint`, `ask`), `question`, `result`, `said`, `minutes` | `mood`, `say`, `line`, `fixes` |
| `POST /api/questions/{qid}/prove` | Tests your code with the suggested changes; stores nothing | `fixes`, `beat` (tests passing now) | `ok`, `passed`, `total` |
| `POST /api/questions/{qid}/tests` | Adds examples pasted from a question page | `text` | Your tests |
| `DELETE /api/questions/{qid}/tests/{tid}` | Removes one | | Your tests |

A fix is `{line, old, text}`: line `line` now reads `old` and should read `text`. `calm` marks something that is only unfinished, not wrong.

## Progress and research

| Endpoint | Does | Body |
|---|---|---|
| `GET /api/dashboard` | The numbers on the Progress page | |
| `GET /api/export.xlsx` | Everything you did, as an Excel file | |
| `GET /api/research` | Research runs and their results | |
| `POST /api/research` | Starts one in the background | `mode` (`dsa`, `experiences`, `company`), `company` |
| `POST /api/research/add` | Puts a finding on your plan | `job`, `index` |
| `GET /api/found/{ref}` | One added finding | |
