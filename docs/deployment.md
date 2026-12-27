# Deployment

The application is one container. It also needs PostgreSQL 16 or newer, S3-compatible storage for
lessons, and something in front that provides HTTPS. No provider has been tried yet, so expect small
differences.

## First deployment

1. **Create the database.** Change the address your provider gives you to start with
   `postgresql+asyncpg://`. If it contains `sslmode=require`, write `ssl=require` instead.
2. **Create a private storage bucket** and two keys: one that only reads, for the application, and one
   that also writes, for the publishing workflow.
3. **Set the variables** in [configuration.md](configuration.md), with `ENVIRONMENT=production`. Keep
   them in the provider's secret store.
4. **Build the image**, which includes the styles:

   ```sh
   docker build -t ds-platform .
   ```

5. **Apply migrations** with the same image and variables, before starting the application:

   ```sh
   docker run --rm --env-file production.env ds-platform alembic upgrade head
   ```

6. **Start the application.** It listens on port 8000:

   ```sh
   docker run -d --env-file production.env -p 127.0.0.1:8000:8000 ds-platform
   ```

7. **Connect the curriculum** by following the publishing guide in `ds-curriculum`, then publish it.

Do not use `docker-compose.yml` in production. It reloads code and is set up for development.

## In front of the application

- Provide HTTPS, redirect plain HTTP to it, and add a `Strict-Transport-Security` header.
- Serve the site at exactly the address in `APP_URL`. Forms are refused at any other address.
- Limit how often one address can send forms to `/login`, `/register`, `/password-reset`,
  `/password-reset/new` and `/account/email`. The application does not.
- Use `/health` to decide whether to restart a container, and `/health/ready` to decide whether to send
  it visitors.

## Updates

Build the new image, apply migrations, then replace the container. The old version keeps running
during the migration, so a migration must not remove anything the old version still uses. Split such
changes over two releases.

To undo a release, start the previous image. Avoid `alembic downgrade`, which can delete data.

Lessons are published separately and need no deployment.

## Capacity

- Start with 1 GB of memory. Each process uses up to 64 MB for cached lessons, and up to 256 MB while
  four passwords are being checked at once.
- Running code in a lesson downloads up to about 50 MB of static files to a learner's browser once. A
  content delivery network in front of `/static` helps when there are many learners.
- Several containers can run side by side. They share nothing but the database and storage.
- Each process opens up to 15 database connections. Keep the total below your database's limit.

## Backups

The database holds everything about learners, so back it up daily and practice restoring it. Lessons
can be published again from their repository. Keep the files of the current revision: learners cannot
read lessons without them. Older revisions are never deleted, and can be removed by hand.

## Before inviting people

- [Set up email](authentication.md#setting-up-email). Without it, forgotten passwords cannot be
  recovered.
- Decide how to handle shared project links, which nobody checks.
- Publish a privacy notice. The application stores email addresses, usernames, progress and projects.
  Accounts can only be deleted in the database, which also removes the learner's data.
