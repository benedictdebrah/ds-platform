# The Free Data Science School

An open-source, self-paced data science learning platform. This repository, `ds-platform`, holds the
web application. Lessons and the About page live in the separate `ds-curriculum` repository.

Learners can create accounts, follow lessons, track their progress and submit projects.

| Guide | Contents |
|---|---|
| [Architecture](docs/architecture.md) | How the parts work together, and where the code is |
| [Configuration](docs/configuration.md) | Every setting |
| [Database](docs/database.md) | Tables, rules and migrations |
| [Authentication](docs/authentication.md) | Accounts, protected routes and GitHub login |
| [Learner progress](docs/learner-progress.md) | Completion, progress and project submissions |
| [Curriculum publishing](docs/curriculum-publishing.md) | The manifest, published files and webhook |
| [Routes](docs/api.md) | Every page and API route |
| [Testing](docs/testing.md) | Running and writing tests |
| [Deployment](docs/deployment.md) | Running it for real |
| [Progress](docs/progress.md) | What works, decisions and known issues |

## Requirements

- [uv](https://docs.astral.sh/uv/), which also installs Python 3.12
- Docker with Compose, only if you prefer to run the application in containers

The database is a SQLite file, so there is no database server to install.

## Run locally

Copy `.env.example` to `.env` and replace `change-me`. Then:

```sh
uv sync
uv run python scripts/build_assets.py
uv run alembic upgrade head
uv run uvicorn --factory app.main:create_app --reload --reload-dir app
```

Open <http://localhost:8000>. It stays empty until a curriculum is published. The publishing guide in
`ds-curriculum` explains how to do that locally. <http://localhost:8000/health/ready> reports whether
the database is ready. Add `--watch` to `build_assets.py`, in a second terminal, to rebuild styles
while you change them.

### With Docker

```sh
docker compose up --build
```

This does all of the above in containers. Its database is in a Docker volume, separate from the file
in `var/data`.

Changes under `app/` reload automatically, including styles.

`build_assets.py` downloads fixed versions of Tailwind CSS, HTMX, KaTeX and
Plotly, and checks each download against a known checksum. Node.js is not needed.

Add `--profile redis` before `up` to start Redis too.

On Windows with Docker installed inside WSL, run Docker commands from the WSL shell and keep the
`docker compose up` terminal open.

## Test

```sh
uv sync
uv run pytest
uv run ruff check .
uv run mypy
```

[Testing](docs/testing.md) explains the integration and end-to-end tests.
## License

[MIT](LICENSE)
