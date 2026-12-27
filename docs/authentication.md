# Authentication

People log in with an email and password, with GitHub, or with either once both are connected.

## Pages

| Route | Purpose |
|---|---|
| `GET`, `POST /register` | Create an account and log in |
| `GET`, `POST /login` | Log in |
| `POST /logout` | End the current session |
| `GET /account` | Show the account. Requires login. |
| `POST /auth/github` | Log in with GitHub, or connect it when already logged in |
| `GET /auth/github/callback` | Return from GitHub |

## Protecting a route

Declare the current user as a parameter:

```python
from app.core.auth import CurrentUserDep, OptionalUserDep


@router.get("/progress")
async def progress(user: CurrentUserDep) -> Response: ...
```

Anonymous visitors are sent to the login page and returned afterwards, also when an HTMX request finds
that their session has ended. Other requests get status 401. Use `OptionalUserDep` for pages that
everyone can see.

Always take the user from this dependency, never from a form field or URL. Pages that show the
current user must be rendered with `render`, which prevents caching.

## How it works

**Passwords** are hashed with Argon2id. At most four are processed at once in each process, because
each uses 64 MiB of memory. Older hashes are upgraded at login.

**Sessions** last 30 days. The browser holds a random token in a cookie, and the database holds only
its hash. Logging out deletes the session, and disabling an account blocks its sessions at once.

**Cookies** cannot be read by scripts and are not sent with cross-site form posts. When `APP_URL`
uses `https`, they also require HTTPS and are limited to the exact host.

**Cross-site requests** that could change something are refused, based on the `Sec-Fetch-Site`
header, or on `Origin` when it is absent. Forms need no hidden token. Scripts and other clients must
send an `Origin` header equal to the site's own. Routes under `/webhooks/` are exempt because they
verify signatures.

**GitHub** login uses state and PKCE, tied to the browser that started it. It accepts only a primary
email address that GitHub has verified. Access tokens are not stored.

An existing account with the same email is never joined automatically. Registration does not verify
email addresses, so someone could otherwise register another person's address in advance and gain
access to their account. The person logs in with their password and connects GitHub instead.

## Setting up GitHub login

1. In GitHub, open **Settings → Developer settings → OAuth Apps** and create an application.
2. Set the callback URL to `APP_URL` followed by `/auth/github/callback`. For local development, this
   is `http://localhost:8000/auth/github/callback`.
3. Put the client ID and secret in `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`, then restart.

The GitHub buttons are hidden until both are set. Open the site at the same address as `APP_URL`:
login fails if you start at `127.0.0.1` and return to `localhost`.

## Before a public launch

- Limit how often one address can try to log in or register, for example in the reverse proxy.
- Add email verification and password reset, which need an email provider. Until then, a forgotten
  password cannot be recovered, and people can register addresses they do not own.
