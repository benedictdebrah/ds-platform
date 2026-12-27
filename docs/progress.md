# Engineering progress

## Completed

- **Architecture plan.** Two repositories: this application and `ds-curriculum`.
- **Platform foundation.** Validated settings, asynchronous PostgreSQL access, health endpoints,
  Docker Compose, and unit and integration tests.
- **Database schema.** Models, constraints and the initial migration, with tests that apply and
  reverse it, compare it with the models, and check that learner history is protected. See
  [database.md](database.md).

## Next

1. Curriculum manifest, synchronization and signed webhook
2. Authentication
3. Lesson delivery
4. Learner progress and project submissions
5. Curriculum repository and publishing workflow
6. End-to-end checks
7. Full documentation

## Decisions

| Decision | Reason |
|---|---|
| Modular monolith | One deployable application is enough for the expected scope. |
| Application factory | Importing the code needs no configuration, and tests can build isolated applications. |
| Separate `/health` and `/health/ready` | A database outage should stop traffic, not restart the process. |
| Explicit commits | Services decide transaction boundaries. Uncommitted work is rolled back. |
| Custom authentication with database sessions (planned) | Sessions can be revoked, and FastAPI-Users is in maintenance mode. |
| Permanent `key` for each curriculum item | Renaming or reordering must not affect learner progress. |
| Archive removed curriculum, and restrict deletion in the database | Completions and submissions must survive content changes and mistakes. |
| Platform-wide lesson slugs | A lesson keeps its URL when it moves to another section. |
| Relationships never load implicitly | Asynchronous sessions cannot do it, so queries state what they need. |
| MIT for code, CC BY-SA 4.0 for curriculum | Open reuse of the application, with share-alike lessons. |

## Known issues

- Swapping the slugs of two active lessons must be done in two steps during synchronization,
  because slug uniqueness is checked immediately.
- GitHub OAuth, webhook, storage and Redis settings are validated but not used yet.
- There is no continuous integration workflow for this repository yet.
