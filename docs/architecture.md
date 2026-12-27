# Architecture

Two repositories make up the project:

- **`ds-curriculum`** holds lessons as Quarto files. A workflow runs their code, renders them and
  publishes the result.
- **`ds-platform`**, this one, shows published lessons and keeps learners' accounts and progress.

```text
lesson.qmd ──> GitHub Actions ──> object storage ──────────┐
                     │            (HTML, images, data)     │ read when a lesson is opened
                     │ signed webhook                      ▼
                     └──────────────────────────> FastAPI application ──> learner's browser
                                                           │
                                                           ▼
                                                      PostgreSQL
                                          (structure, accounts, progress)
```

Lessons are plain files that learners cannot change. Learners can edit and run the code in them, but
only in their own browser: the application never runs it.
Publishing does not need a new deployment of the application.

## Where things live

| Folder | Contents |
|---|---|
| `app/routers/` | One module for each group of routes. Reads requests and chooses responses. |
| `app/services/` | The work itself: accounts, progress, synchronization, storage and caching. |
| `app/schemas/` | Validation of forms, the manifest and the webhook. Also used by `ds-curriculum`. |
| `app/models/` | Database tables |
| `app/core/` | Settings, database access, login sessions, security headers and templates |
| `app/templates/` | Pages, and the parts of pages that HTMX replaces |
| `app/frontend/` | Styles, and scripts for lessons, forms and running Python |
| `alembic/` | Database migrations |
| `scripts/` | Builds styles and downloads pinned browser libraries |

Routers call services, and services use models. Services never commit, except that synchronization
manages its own transaction. Routers commit once a request has succeeded.

## Opening a lesson

1. The router finds the lesson and its course outline by slug, and the learner from the session cookie.
2. The content loader returns the HTML from its cache, or reads it from storage and checks it against
   the checksum in the database.
3. The template places the HTML inside the page.
4. In the browser, KaTeX draws equations and Plotly draws charts. HTMX loads the next lesson and saves
   progress without reloading the page.

Cached lessons never expire, because each published revision has its own files.

## Running code in a lesson

`notebook.js` adds buttons to each Python cell, and an empty cell for practice. The first run starts
`python-worker.js`, which loads [Pyodide](https://pyodide.org), a version of Python for browsers, in a
separate worker. Cells share their variables, and running one first runs those above it that have not
run yet. Stopping a cell ends the worker, so Python starts afresh. Edits and results are not saved.

The files come from `/static/vendor/pyodide`. `scripts/build_assets.py` downloads them once and checks
them against fixed checksums. Learners' browsers load NumPy, pandas, Matplotlib, SciPy and Plotly only when
a cell imports them.

## Publishing a lesson

The workflow uploads a complete revision and announces it. The application checks the signature,
reads the manifest and updates its tables in one transaction. Items are matched by a permanent key,
and removed ones are archived, so progress survives any change to the curriculum.
[curriculum-publishing.md](curriculum-publishing.md) describes the format and the rules.

## Trust

| Source | Treatment |
|---|---|
| Lessons | Trusted only when their checksums lead back to a signed notice. Even then, scripts in them do not run. |
| Code run in a lesson | Runs in a worker that can only read static files and published lesson files. The page treats its results as data and never as HTML. |
| Learners' input | Validated, and escaped in every page. Nobody can enter HTML. |
| Requests that change something | Must come from this site's own pages, or carry a valid signature. |
| Identity | Taken from the login session only, never from a form or address. |

The reasons for these choices are listed in [progress.md](progress.md#decisions).
