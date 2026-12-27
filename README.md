# ds-platform

An open-source, self-paced data science learning platform. This repository holds the web
application. Lessons live in a separate `ds-curriculum` repository.

The project is at an early stage. Learners can create accounts, follow lessons, track their
progress and submit projects.

- [Progress](docs/progress.md): what works and what comes next
- [Database](docs/database.md): schema and migrations
- [Authentication](docs/authentication.md): accounts, protected routes and GitHub login
- [Learner progress](docs/learner-progress.md): completion, progress and project submissions
- [Curriculum publishing](docs/curriculum-publishing.md): manifest format and signed webhook

## Requirements

- [uv](https://docs.astral.sh/uv/), which also installs Python 3.12
- Docker with Compose

## Run locally

1. Copy `.env.example` to `.env` and replace every `change-me`. The password in `DATABASE_URL`
   must match `POSTGRES_PASSWORD`.
2. Start PostgreSQL, apply database migrations, build the styles and start the application:

   ```sh
   docker compose up --build
   ```

3. Open <http://localhost:8000>. It stays empty until a curriculum is
   [published](docs/curriculum-publishing.md).
   <http://localhost:8000/health/ready> reports whether the database is reachable.

Changes under `app/` reload automatically, including styles. To build styles without Compose, run
`uv run python scripts/build_assets.py`. It downloads fixed versions of Tailwind CSS, HTMX, KaTeX and
Plotly, and checks each download against a known checksum. Node.js is not needed.

Add `--profile redis` before `up` to start Redis too.

On Windows with Docker installed inside WSL, run Docker commands from the WSL shell and keep the
`docker compose up` terminal open.

## Test

```sh
uv sync
uv run pytest tests/unit
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

Integration tests need PostgreSQL. Compose creates a `ds_platform_test` database the first time
it starts. Set `TEST_DATABASE_URL` to the same value as `DATABASE_URL`, but ending in
`/ds_platform_test`, then run `uv run pytest`. Without it, integration tests are skipped.

Schema tests create temporary databases on that server and drop them afterwards, so the account
needs permission to create databases. The Compose account has it.

The end-to-end test in `tests/e2e` runs the commands of the curriculum's publishing workflow, then
follows a learner through the lessons. It needs Quarto and a copy of `ds-curriculum`, and takes a few
minutes. Set `CURRICULUM_DIR` to that copy as well, then run `uv run pytest tests/e2e`.

## License

[MIT](LICENSE)
