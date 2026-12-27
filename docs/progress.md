# Engineering progress

## Completed

- **Architecture plan.** Two repositories: this application and `ds-curriculum`.
- **Platform foundation.** Validated settings, asynchronous PostgreSQL access, health endpoints,
  Docker Compose, and unit and integration tests.

## Next

1. Database models and the initial Alembic migration
2. Curriculum manifest, synchronization and signed webhook
3. Authentication
4. Lesson delivery
5. Learner progress and project submissions
6. Curriculum repository and publishing workflow
7. End-to-end checks
8. Full documentation

## Decisions

| Decision | Reason |
|---|---|
| Modular monolith | One deployable application is enough for the expected scope. |
| Application factory | Importing the code needs no configuration, and tests can build isolated applications. |
| Separate `/health` and `/health/ready` | A database outage should stop traffic, not restart the process. |
| Explicit commits | Services decide transaction boundaries. Uncommitted work is rolled back. |
| Custom authentication with database sessions (planned) | Sessions can be revoked, and FastAPI-Users is in maintenance mode. |
| Permanent `key` for each curriculum item (planned) | Renaming or reordering must not affect learner progress. |
| Archive removed curriculum (planned) | Completions and submissions must survive content changes. |
| MIT for code, CC BY-SA 4.0 for curriculum | Open reuse of the application, with share-alike lessons. |

## Known issues

- GitHub OAuth, webhook, storage and Redis settings are validated but not used yet.
- There is no continuous integration workflow for this repository yet.
