# Engineering progress

## Completed

- **Architecture plan.** Two repositories: this application and `ds-curriculum`.
- **Platform foundation.** Validated settings, asynchronous PostgreSQL access, health endpoints,
  Docker Compose, and unit and integration tests.
- **Database schema.** Models, constraints and the initial migration, with tests that apply and
  reverse it, compare it with the models, and check that learner history is protected. See
  [database.md](database.md).
- **Curriculum synchronization.** Manifest validation, a signed webhook, and all-or-nothing updates
  that are safe to repeat and keep learner history. See
  [curriculum-publishing.md](curriculum-publishing.md).

## Next

1. Authentication
2. Lesson delivery, including S3-compatible storage
3. Learner progress and project submissions
4. Curriculum repository and publishing workflow
5. End-to-end checks
6. Full documentation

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
| Sign one checksum that covers every published file | A small webhook payload can authenticate a whole revision. |
| Apply revisions during the webhook request | The publishing workflow learns the result, and no job queue is needed. |
| Relationships never load implicitly | Asynchronous sessions cannot do it, so queries state what they need. |
| MIT for code, CC BY-SA 4.0 for curriculum | Open reuse of the application, with share-alike lessons. |

## Known issues

- GitHub OAuth and Redis settings are validated but not used yet.
- S3-compatible storage is not supported yet. The application refuses to start when it is configured.
- Rendered lessons are listed with checksums, but those files are not read or checked until lessons
  are delivered.
- Published revisions are never deleted from storage.
- There is no continuous integration workflow for this repository yet.
