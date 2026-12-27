# Database

PostgreSQL 16 or newer. Models are in `app/models/`, migrations in `alembic/versions/`.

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

## Working with migrations

Docker Compose applies pending migrations at startup. To apply them yourself:

```sh
uv run alembic upgrade head
```

After changing a model, start Compose, then create a migration and review it before committing:

```sh
uv run alembic revision --autogenerate -m "describe the change"
```

Autogenerate does not notice changed check constraints, so add those by hand.
`uv run alembic downgrade base` drops every table and all data.
