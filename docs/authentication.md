# Authentication

People log in with an email and password, with GitHub, or with either once both are connected.

## Pages

| Route | Purpose |
|---|---|
| `GET`, `POST /register` | Create an account and log in |
| `GET`, `POST /login` | Log in |
| `POST /logout` | End the current session |
| `GET /account` | Show the account. Requires login. |
| `GET`, `POST /password-reset` | Ask for a link to choose a new password |
| `GET`, `POST /password-reset/new` | Choose the new password |
| `GET`, `POST /verify-email` | Confirm an email address. Requires login. |
| `POST /account/verification` | Send another confirmation link |
| `POST /account/email` | Correct an address that is not confirmed yet |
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

**Emailed links** work once, for one hour (password reset) or one day (verification). The database
holds only a hash of each, and the access log hides them. Each account gets at most three of each
kind per hour. Opening a verification link only shows a button, because mail programs open links to
check them.

**Password reset** gives the same answer whether or not the account exists. A new password ends every
login. If the address was not verified before, it also disconnects GitHub, because someone else may
have registered the address and connected their own GitHub account.

**Email verification** is not required to learn. The account page shows the state, and an address can
be corrected there until it is confirmed. GitHub has already verified the addresses it reports.

**GitHub** login uses state and PKCE, tied to the browser that started it. It accepts only a primary
email address that GitHub has verified. Access tokens are not stored.

An existing account with the same email is never joined automatically. People can use an account before
verifying its address, so someone could otherwise register another person's address in advance and gain
access to their account. The person logs in with their password and connects GitHub instead.

## Setting up GitHub login

1. In GitHub, open **Settings → Developer settings → OAuth Apps** and create an application.
2. Set the callback URL to `APP_URL` followed by `/auth/github/callback`. For local development, this
   is `http://localhost:8000/auth/github/callback`.
3. Put the client ID and secret in `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`, then restart.

The GitHub buttons are hidden until both are set. Open the site at the same address as `APP_URL`:
login fails if you start at `127.0.0.1` and return to `localhost`.

## Setting up email

1. Create an account with an email provider that offers SMTP, and verify your domain there.
2. Set `SMTP_HOST`, `SMTP_USERNAME`, `SMTP_PASSWORD` and `EMAIL_FROM`, then restart. See
   [configuration.md](configuration.md) for the port and encryption.
3. Register an account and open the link you receive.

Until email is set up, these pages are hidden and answer 404. An email that cannot be sent is logged,
without the address.

## Before a public launch

- Limit how often one address can use the account forms, for example in the reverse proxy.
- Set up email. Without it, a forgotten password cannot be recovered.
