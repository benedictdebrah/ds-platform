FROM ghcr.io/astral-sh/uv:0.12 AS uv

# Builds styles and scripts. Docker Compose also uses it to rebuild them during development.
FROM python:3.12-slim AS assets

WORKDIR /srv

COPY scripts/build_assets.py ./scripts/
COPY app/frontend ./app/frontend
COPY app/templates ./app/templates
RUN python scripts/build_assets.py

FROM python:3.12-slim

COPY --from=uv /uv /usr/local/bin/uv

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /srv

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-cache

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY --from=assets /srv/var/static ./var/static

# The database. Mount a volume here, or it disappears with the container.
RUN useradd --system --no-create-home platform \
    && mkdir -p var/data \
    && chown platform var/data
USER platform

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"]

CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
