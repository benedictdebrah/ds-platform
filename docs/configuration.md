# Configuration

Settings come from environment variables, or from a `.env` file in the working directory. Variables
win when both are present. The application refuses to start when a value is missing or unsafe, and
names the setting without showing its value.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `ENVIRONMENT` | | `development` | `development`, `test` or `production` |
| `APP_URL` | In production | `http://localhost:8000` | Address that visitors use. Forms and GitHub login work only at this address. |
| `SECRET_KEY` | Yes | | Protects GitHub login attempts |
| `DATABASE_URL` | Yes | | Must start with `postgresql+asyncpg://` |
| `CURRICULUM_REPOSITORY` | For publishing | | The only `owner/name` that may publish. Also used for the edit links on lessons. |
| `WEBHOOK_SECRET` | For publishing | | Shared with the publishing workflow |
| `STORAGE_ENDPOINT_URL` | For S3 | | Address of the storage service |
| `STORAGE_BUCKET` | For S3 | | Bucket name |
| `STORAGE_ACCESS_KEY_ID` | For S3 | | Needs read access only |
| `STORAGE_SECRET_ACCESS_KEY` | For S3 | | |
| `STORAGE_REGION` | | `auto` | `auto` suits Cloudflare R2 |
| `CONTENT_DIR` | | `var/content` | Folder with published lessons, used when no S3 settings are set |
| `STATIC_DIR` | | `var/static` | Folder with built styles and scripts |
| `GITHUB_CLIENT_ID` | For GitHub login | | See [authentication.md](authentication.md#setting-up-github-login) |
| `GITHUB_CLIENT_SECRET` | For GitHub login | | |
| `REDIS_URL` | | | Reserved. Not used yet. |

Settings that belong together must be set together: the two for publishing, the two for GitHub, and
the first four for storage.

With `ENVIRONMENT=production`, both secrets need at least 32 characters, `APP_URL` must use `https`,
and the interactive API page is switched off. Create a secret with:

```sh
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

`POSTGRES_PASSWORD`, `POSTGRES_PORT`, `APP_PORT` and `REDIS_PORT` are read by Docker Compose, not by
the application. Compose also sets its own `DATABASE_URL` and `CONTENT_DIR` inside the containers.
