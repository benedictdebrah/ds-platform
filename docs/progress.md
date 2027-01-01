# Engineering progress

## Completed

- **Architecture plan.** Two repositories: this application and `ds-curriculum`.
- **Platform foundation.** Validated settings, asynchronous SQLite access, health endpoints,
  Docker Compose, and unit and integration tests.
- **Database schema.** Models, constraints and the initial migration, with tests that apply and
  reverse it, compare it with the models, and check that learner history is protected. See
  [database.md](database.md).
- **Curriculum synchronization.** Manifest validation, a signed webhook, and all-or-nothing updates
  that are safe to repeat and keep learner history. See
  [curriculum-publishing.md](curriculum-publishing.md).
- **Authentication.** Registration, login, logout, GitHub login and protected routes. GitHub login is
  tested against a simulated GitHub only. See [authentication.md](authentication.md).
- **Account email.** Password reset and email verification through any SMTP provider. Tested against a
  simulated mail server only. See [authentication.md](authentication.md#setting-up-email).
- **Financial support.** An optional page that leads to a donation service, with a mention on the
  dashboard after a learner finishes a course. Its text is in `app/templates/support.html`.
- **Lesson delivery.** Path, course and lesson pages, local and S3-compatible storage, an in-memory
  cache, and equations and interactive charts. S3 is tested against a simulated server only. See
  [curriculum-publishing.md](curriculum-publishing.md#what-lessons-can-contain).
- **Learner progress.** Lesson completion, course and path progress, a dashboard, and project
  submissions that can be shared. See [learner-progress.md](learner-progress.md).
- **Curriculum repository.** `ds-curriculum` holds 38 lessons and 5 projects in Python, from first
  steps to statistical inference, with build and publishing tools and a GitHub Actions workflow. Lesson pages link to their source on GitHub. The workflow builds
  lessons on GitHub. Publishing is tested locally only, because the platform is not hosted yet.
- **End-to-end checks.** One test covers everything from a lesson's source file to saved progress,
  including later changes and failed publications. GitHub itself is not covered, and storage is
  simulated.
- **Runnable code.** Learners can edit and run the Python code in lessons, as in a notebook. It runs in
  their browser. See [architecture.md](architecture.md#running-code-in-a-lesson).
- **About page.** Written in `ds-curriculum` as `about.qmd`, and published with the lessons.
- **Documentation and review.** Guides for developers, authors and operators. The review fixed a crash
  on malformed addresses and completed the webhook's API description.

## Decisions

| Decision | Reason |
|---|---|
| Modular monolith | One deployable application is enough for the expected scope. |
| Application factory | Importing the code needs no configuration, and tests can build isolated applications. |
| Separate `/health` and `/health/ready` | A database outage should stop traffic, not restart the process. |
| SQLite instead of a database server | Nothing to install or operate. The application then has to run on one server. |
| Take the write lock at the start of requests that change something | Simultaneous changes wait for each other instead of failing halfway. |
| Explicit commits | Services decide transaction boundaries. Uncommitted work is rolled back. |
| Custom authentication with database sessions | Sessions can be revoked, and FastAPI-Users is in maintenance mode. |
| Permanent `key` for each curriculum item | Renaming or reordering must not affect learner progress. |
| Archive removed curriculum, and restrict deletion in the database | Completions and submissions must survive content changes and mistakes. |
| Platform-wide lesson slugs | A lesson keeps its URL when it moves to another section. |
| Sign one checksum that covers every published file | A small webhook payload can authenticate a whole revision. |
| Apply revisions during the webhook request | The publishing workflow learns the result, and no job queue is needed. |
| Refuse cross-site requests by browser headers instead of form tokens | It covers every form and HTMX request, including login, and cannot be forgotten. |
| Never join accounts by matching email | Accounts work before their address is verified, so joining could give away an account. |
| Verifying an email address is optional | Learners can start at once, and a mail problem locks nobody out. |
| Donations happen at an external service | The platform never handles payments, and any service can be used. |
| Send email over SMTP | Every provider supports it, so changing provider only changes settings. |
| Relationships never load implicitly | Asynchronous sessions cannot do it, so queries state what they need. |
| Lessons cannot run scripts, and charts are data | A mistake in a lesson cannot affect a learner's account. |
| Run learners' code in their browser, in a restricted worker | It needs no servers, and code cannot reach accounts. |
| Keep the About page in the curriculum repository | It can be edited on GitHub like a lesson, without deploying the application. |
| Self-hosted libraries with fixed checksums | Pages need no third-party servers, and builds need no Node.js. |
| Cache lessons in memory without expiry | Published files never change, so a cached copy is never out of date. |
| Requests state the wanted completion instead of switching it | Repeated clicks and retries cannot undo progress. |
| The curriculum repository imports this repository's manifest rules | A manifest that passes there is accepted here. |
| Lessons use Python only | One language keeps lessons, builds and contributions simple. |
| No interactive API page in production | It runs scripts from another site, which could act as a logged-in learner. |
| MIT for code, CC BY-SA 4.0 for curriculum | Open reuse of the application, with share-alike lessons. |

## Known issues

- Login attempts are not limited by the application. See
  [authentication.md](authentication.md#before-a-public-launch).
- An email that cannot be sent is logged but not retried. The learner can ask for another.
- A verified email address cannot be changed by the learner.
- Learners can make a submission private but not delete it, and shared links are not moderated.
- Code that learners write in a lesson is lost when they leave the page.
- Submitting a project needs JavaScript. Marking lessons complete does not.
- Redis settings are validated but not used. Each process has its own cache.
- Lessons are checked against their published checksums, but images and data files are not.
- The publishing workflow reads the manifest rules from this repository's `main` branch, so they must
  be merged there first.
- Published revisions are never deleted from storage.
- There is no continuous integration workflow for this repository yet.
