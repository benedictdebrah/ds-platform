# Routes

Most routes return pages for people. Three are meant for other programs. Those are described in
`/openapi.json`, and in development at `/docs`.

## For programs

| Route | Purpose |
|---|---|
| `GET /health` | 200 while the process runs. Does not check the database. |
| `GET /health/ready` | 200 when the database answers, otherwise 503 |
| `POST /webhooks/curriculum` | Apply a published curriculum revision. See [curriculum-publishing.md](curriculum-publishing.md#notice). |

A successful webhook answers:

```json
{ "outcome": "applied", "created": 9, "updated": 0, "archived": 0 }
```

Errors are JSON with a `detail` field.

## Pages

| Route | Purpose | Login |
|---|---|---|
| `GET /` | List the learning paths | |
| `GET /about` | Show the page about the project | |
| `GET /support` | Show how to support the project, if a link is configured | |
| `GET /paths/{path}` | Show a path and its courses | |
| `GET /paths/{path}/{course}` | Show a course and its lessons | |
| `GET /lessons/{lesson}` | Show a lesson | |
| `GET /lessons/{lesson}/solutions` | List shared solutions to a project | |
| `GET /content/{revision}/{file}` | Return an image or CSV file, or redirect to the lesson a link points to | |
| `GET /dashboard` | Show the learner's progress and projects | Yes |
| `POST /lessons/{lesson}/completion` | Set `completed` to `true` or `false` | Yes |
| `POST /lessons/{lesson}/submission` | Save `repo_url`, `notebook_or_demo_url` and `is_public` | Yes |
| `GET`, `POST /register` | Create an account | |
| `GET`, `POST /login` | Log in | |
| `POST /logout` | End the session | |
| `GET /account` | Show the account | Yes |
| `POST /account/email` | Correct an email address that is not confirmed yet | Yes |
| `POST /account/verification` | Send another confirmation link | Yes |
| `GET`, `POST /verify-email` | Confirm an email address | Yes |
| `GET`, `POST /password-reset` | Ask for a link to choose a new password | |
| `GET`, `POST /password-reset/new` | Choose the new password | |
| `POST /auth/github`, `GET /auth/github/callback` | Log in with GitHub, or connect it | |
| `GET /static/...` | Styles, scripts and browser libraries | |

Forms are sent as ordinary form data. HTMX requests, which have the header `HX-Request: true`, get only
the parts of the page that changed. Other requests are redirected.

| Status | Meaning |
|---|---|
| 401 | Login is needed, or the email or password is wrong |
| 403 | The request came from another site |
| 404 | The page does not exist, or was retired |
| 409 | The email or username is taken |
| 422 | The form contains mistakes, which the page explains |
| 503 | The lesson's content cannot be read right now |

Rules for accounts are in [authentication.md](authentication.md), and those for progress in
[learner-progress.md](learner-progress.md).
