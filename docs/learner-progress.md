# Learner progress

Learners mark lessons complete and submit solutions to projects. The dashboard shows how far they
are and which lesson comes next.

## Routes

| Route | Purpose |
|---|---|
| `GET /dashboard` | Show the learner's paths, next lessons and projects. Requires login. |
| `POST /lessons/{slug}/completion` | Set `completed` to `true` or `false`. Requires login. |
| `POST /lessons/{slug}/submission` | Create or replace the learner's solution. Requires login. |
| `GET /lessons/{slug}/solutions` | List shared solutions. Open to everyone. |

HTMX requests receive only the parts of the page that changed. Other requests are redirected back to
the lesson.

## Completion

- Requests name the wanted state instead of switching it, so repeating one changes nothing.
- Progress is completed lessons out of all published lessons. Projects count as lessons, and
  submitting a solution does not complete the lesson.
- Percentages are rounded down, so 100% always means finished.
- Archived lessons do not count, but their completions are kept and count again if they return.

## Project submissions

- Each learner has one solution per project, which they can edit.
- `repo_url` must be a GitHub repository, or a folder inside one. The optional notebook or demo link
  can be on any site.
- All links must use `https`. Links containing login details are refused.
- Solutions are private unless the learner shares them. Shared ones show the username, never the
  email address. Those of disabled accounts are hidden.
- Submissions to retired projects stay on the learner's dashboard.

The learner is always taken from the login session. No route accepts a user or submission ID, so a
request cannot reach someone else's records.
