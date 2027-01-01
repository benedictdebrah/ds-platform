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

## Run it on your computer

The website and its lessons are in two repositories. You start the website first, then publish the
lessons to it. Until you do, the website is empty.

### 1. Install the tools

- [Git](https://git-scm.com/downloads)
- [uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs Python
- [Quarto](https://quarto.org/docs/download/) 1.11, which turns the lessons into web pages

Open a new terminal afterwards, and check that `git --version`, `uv --version` and `quarto --version`
all answer. The database is a file, so there is no database server to install.

### 2. Download both repositories

They must be next to each other in the same folder:

```sh
git clone https://github.com/benedictdebrah/ds-platform
git clone https://github.com/benedictdebrah/ds-curriculum
```

### 3. Start the website

```sh
cd ds-platform
cp .env.example .env
uv sync
uv run python scripts/build_assets.py
uv run alembic upgrade head
uv run uvicorn --factory app.main:create_app --reload --reload-dir app
```

In the Windows Command Prompt, write `copy` instead of `cp`.

The new `.env` file works as it is on your own computer. Before anyone else can reach the website,
replace every `change-me` in it.

Open <http://localhost:8000/health/ready>. It should show `{"status":"ok","database":"ok"}`. **Keep this
terminal open**, because closing it stops the website.

### 4. Publish the lessons

Open a **second terminal** in the folder that contains both repositories:

```sh
cd ds-curriculum
cp .env.example .env
uv sync
uv run python -m tools.build
uv run --env-file .env python -m tools.publish
```

The build runs the code in every lesson, which takes a few minutes. Publishing worked if the last line
starts with `The platform now shows revision`. Open <http://localhost:8000> to see the lessons.

### Next time

Your accounts, progress and lessons are kept. To start the website again, run this in `ds-platform`:

```sh
uv run uvicorn --factory app.main:create_app --reload --reload-dir app
```

After changing a lesson, repeat the last two commands of step 4. After downloading a newer version of
`ds-platform` with `git pull`, repeat step 3 without the `cp` line, which would replace your settings.

## If something goes wrong

Both repositories have their own `.env` file. `WEBHOOK_SECRET` and `CURRICULUM_REPOSITORY` must be the
same in both. Restart the website after changing its `.env`, because it is only read at the start.

| Message | What to do |
|---|---|
| `These settings are missing: WEBHOOK_SECRET` | Set it in `ds-curriculum/.env`, and publish with `--env-file .env` as shown in step 4. |
| `The platform answered 401` | Make `WEBHOOK_SECRET` the same in both `.env` files, then restart the website. |
| `The platform answered 403` | Make `CURRICULUM_REPOSITORY` the same in both `.env` files, then restart the website. |
| `The platform answered 503` | Set both values in `ds-platform/.env`, then restart the website. |
| `The platform could not be reached` | Start the website, and leave its terminal open. |
| `incomplete configuration, also set: ...` | Set the named value in `ds-platform/.env`, or leave that whole group empty. |
| `secret_key` or `database_url`: `Field required` | Create `ds-platform/.env` from `.env.example`, and run commands inside `ds-platform`. |
| `database_url ... must be sqlite+aiosqlite:///` | Your `.env` is from an older version. Copy the `DATABASE_URL` line from `.env.example`. |
| `"status":"unavailable"` | Run `uv run alembic upgrade head`. |
| `Styles are missing`, or pages without styles | Run `uv run python scripts/build_assets.py`. It needs the internet the first time. |
| `Quarto is not installed` | Install Quarto, then open a new terminal. |
| `The platform's manifest rules were not found` | Put both repositories next to each other, and keep the folder name `ds-platform`. |
| `Address already in use`, or an error about port 8000 | Close the other program, or use another port as shown below. |
| Forms are refused | Open exactly the address in `APP_URL`. `127.0.0.1` does not count as `localhost`. |

To use port 8001, add `--port 8001` to the `uvicorn` command, and change the address to
`http://localhost:8001` in both `.env` files: `APP_URL` in `ds-platform`, `PLATFORM_URL` in
`ds-curriculum`.

[Configuration](docs/configuration.md) explains every setting.

## Run it with Docker instead

With Docker and Compose installed, this replaces step 3, after creating `.env`:

```sh
docker compose up --build
```

Its database is in a Docker volume, separate from the file in `var/data`. To use another port, set
`APP_PORT` and `APP_URL`. Add `--profile redis` before `up` to start Redis too. On Windows with Docker
installed inside WSL, run Docker commands from the WSL shell.

## Develop

Changes under `app/` reload automatically. Docker also rebuilds styles. Without it, run
`uv run python scripts/build_assets.py --watch` in another terminal. That script downloads fixed versions
of the browser libraries, and checks each one against a known checksum. Node.js is not needed.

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
