# Testing

| Tests | Cover | Need |
|---|---|---|
| `tests/unit` | Rules, settings, storage and caching | Nothing |
| `tests/integration` | Routes, database, migrations and synchronization | PostgreSQL |
| `tests/e2e` | Lesson source to saved progress, in real processes | PostgreSQL, Quarto and `ds-curriculum` |

## Run them

```sh
uv sync
uv run pytest tests/unit
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

**Integration tests** use the PostgreSQL server that Compose starts, which has a `ds_platform_test`
database. Set `TEST_DATABASE_URL` to the value of `DATABASE_URL` with `/ds_platform_test` at the end,
then run `uv run pytest`. Without it, these tests are skipped.

They create temporary databases and drop them afterwards, so the account needs permission to do that.
The Compose account has it. Your development data is not touched.

**The end-to-end test** runs the commands of the curriculum's publishing workflow, then follows two
learners through the lessons. Also set `CURRICULUM_DIR` to a copy of `ds-curriculum`, then run
`uv run pytest tests/e2e`. It uses four of the lessons, but still takes several minutes. Without
`CURRICULUM_DIR`, it is skipped.

## Write them

- `client_for` starts the application with any settings and returns a client for it.
- `site` is an application with an empty curriculum. `site.publish(...)` publishes one, and
  `site.log_in_as("ada")` creates an account and logs in.
- `sample_manifest()` returns a small curriculum that a test can change.

GitHub and S3 are simulated, so no test needs an outside service. The scripts in `app/frontend`
have no automated tests: check equations, charts, running code, moving between lessons and forms in a
browser.
