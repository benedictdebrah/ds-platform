# Database

SQLite, in the file that `DATABASE_URL` names. Models are in `app/models/`, migrations in `alembic/versions/`.

## Structure

```text
paths ─< courses ─< sections ─< lessons ─< lesson_completions >─ users ─< sessions, email_links
                                  │   └──< project_submissions >─ users
                                  └─< lesson_prerequisites >─ lessons
curriculum_syncs
```

| Table | Purpose |
|---|---|
| `users` | Accounts. Each needs a password hash, a GitHub ID or both. |
| `sessions` | Revocable logins. Stores a hash of the cookie token, never the token. |
| `email_links` | Links for password reset and email verification that work once. Stores hashes only. |
| `paths`, `courses`, `sections`, `lessons` | Curriculum structure, mirrored from the manifest. |
| `lesson_prerequisites` | Lessons recommended before another lesson. |
| `lesson_completions` | One row per learner and completed lesson. |
| `project_submissions` | One editable solution per learner and project. |
| `curriculum_syncs` | Published curriculum revisions, the result of applying each one, and where its About page is. |

## Rules

**Identity.** The manifest `key` permanently identifies a curriculum item, including after it is
archived. Titles, slugs, positions and parents can change without affecting progress. See
[curriculum-publishing.md](curriculum-publishing.md) for how changes are applied.

**Removal.** Curriculum items are archived by setting `archived_at`. The database refuses to delete
a lesson that has completions or submissions, or a parent that still has children. Deleting an
account removes that learner's sessions, email links, completions and submissions.

**Slugs.** Path and lesson slugs are unique among active items, and course slugs are unique within
their path. Lesson slugs are platform-wide so that a lesson keeps its URL when it moves. Archiving
an item releases its slug.

**Links.** Submission URLs must start with `https://`.

The database does not check that a submission belongs to a project lesson, that positions are
unique, or that prerequisites have no cycles. Application code must enforce these.

**Letter case.** Emails and usernames are unique regardless of letter case. SQLite only knows the case
of the letters A to Z, so addresses that differ in the case of other letters count as different.

**Times.** Stored in UTC, without a time zone. `UtcDateTime` adds it back when reading. Use `utc_now()`
instead of SQL's `now()`.

## Writing

SQLite allows one writer at a time. Requests other than `GET` and `HEAD` therefore take the write lock
when they first use the database, and others wait up to 10 seconds for it. Page views only read, and
never wait. A `GET` route that changes something must call `begin_writing(session)` first.

Keep slow work such as requests to other services outside these transactions.

Foreign keys are only enforced on connections that ask for it. `create_engine` in
`app/core/database.py` does, but other programs that open the file may not.

## Working with migrations

Docker Compose applies pending migrations at startup. To apply them yourself:

```sh
uv run alembic upgrade head
```

After changing a model, apply existing migrations, then create a migration and review it before committing:

```sh
uv run alembic revision --autogenerate -m "describe the change"
```

Autogenerate does not notice changed check constraints or indexes on expressions such as `lower(email)`,
so add those by hand.
`uv run alembic downgrade base` drops every table and all data.
