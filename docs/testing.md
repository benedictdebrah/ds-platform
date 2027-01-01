# Testing

| Tests | Cover | Need |
|---|---|---|
| `tests/unit` | Rules, settings, storage and caching | Nothing |
| `tests/integration` | Routes, database, migrations and synchronization | Nothing |
| `tests/e2e` | Lesson source to saved progress, in real processes | Quarto and `ds-curriculum` |

## Run them

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

**Integration tests** create temporary SQLite databases. Your development data is not touched.

**The end-to-end test** runs the commands of the curriculum's publishing workflow, then follows two
learners through the lessons. Set `CURRICULUM_DIR` to a copy of `ds-curriculum`, then run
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
