# Runns API: FastAPI + in-process procrastinate worker. Render builds this file; the same
# image runs unchanged on a VPS (docs/runbooks/move-to-vps.md). Stateless: nothing is
# written to the container filesystem except /tmp scratch.
ARG PYTHON_VERSION=3.12
ARG PG_MAJOR=17

FROM python:${PYTHON_VERSION}-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.6 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./

FROM python:${PYTHON_VERSION}-slim-bookworm AS runtime
ARG PG_MAJOR
# pg_dump for the streamed nightly backup; its major version must be >= the server's.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends postgresql-client-${PG_MAJOR} \
 && apt-get purge -y gnupg \
 && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 10001 runns
WORKDIR /app
COPY --from=build --chown=runns:runns /app /app
COPY --chown=runns:runns docker-entrypoint.sh /app/docker-entrypoint.sh
# The version /healthz reports comes from GIT_SHA if set, else Render's RENDER_GIT_COMMIT.
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    RUN_MIGRATIONS_ON_START=true \
    PORT=8000
USER runns
EXPOSE 8000
# uvicorn (PID 1 via exec) drains requests on SIGTERM, then the lifespan stops the worker.
STOPSIGNAL SIGTERM
ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["serve"]
