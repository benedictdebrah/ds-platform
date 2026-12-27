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
- **Authentication.** Registration, login, logout, GitHub login and protected routes. GitHub login is
  tested against a simulated GitHub only. See [authentication.md](authentication.md).

## Next

1. Lesson delivery, including S3-compatible storage
2. Learner progress and project submissions
3. Curriculum repository and publishing workflow
4. End-to-end checks
5. Full documentation

## Decisions

| Decision | Reason |
|---|---|
| Modular monolith | One deployable application is enough for the expected scope. |
| Application factory | Importing the code needs no configuration, and tests can build isolated applications. |
| Separate `/health` and `/health/ready` | A database outage should stop traffic, not restart the process. |
| Explicit commits | Services decide transaction boundaries. Uncommitted work is rolled back. |
| Custom authentication with database sessions | Sessions can be revoked, and FastAPI-Users is in maintenance mode. |
| Permanent `key` for each curriculum item | Renaming or reordering must not affect learner progress. |
| Archive removed curriculum, and restrict deletion in the database | Completions and submissions must survive content changes and mistakes. |
| Platform-wide lesson slugs | A lesson keeps its URL when it moves to another section. |
| Sign one checksum that covers every published file | A small webhook payload can authenticate a whole revision. |
| Apply revisions during the webhook request | The publishing workflow learns the result, and no job queue is needed. |
| Refuse cross-site requests by browser headers instead of form tokens | It covers every form and HTMX request, including login, and cannot be forgotten. |
| Never join accounts by matching email | Registration does not verify addresses, so joining could give away an account. |
| Relationships never load implicitly | Asynchronous sessions cannot do it, so queries state what they need. |
| MIT for code, CC BY-SA 4.0 for curriculum | Open reuse of the application, with share-alike lessons. |

## Known issues

- Login attempts are not limited, and there is no email verification or password reset. See
  [authentication.md](authentication.md#before-a-public-launch).
- Pages have no styling yet. Tailwind CSS arrives with lesson delivery.
- Redis settings are validated but not used yet.
- S3-compatible storage is not supported yet. The application refuses to start when it is configured.
- Rendered lessons are listed with checksums, but those files are not read or checked until lessons
  are delivered.
- Published revisions are never deleted from storage.
- There is no continuous integration workflow for this repository yet.
