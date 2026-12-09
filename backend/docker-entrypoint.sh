#!/bin/sh
# serve: run migrations (under a Postgres advisory lock), then one uvicorn process.
#
# Hosts without a pre-deploy step (Render free) need migrations here. If they fail, the
# script exits non-zero before uvicorn starts, so the new deploy never becomes healthy and
# the host keeps the previous one. uvicorn is exec'd so it receives SIGTERM directly.
set -eu

case "${1:-serve}" in
  serve)
    if [ "${RUN_MIGRATIONS_ON_START:-true}" = "true" ]; then
      echo "entrypoint: alembic upgrade head" >&2
      if ! alembic upgrade head; then
        echo "entrypoint: migrations failed; not starting the API" >&2
        exit 1
      fi
      # New settings arrive with each deploy: add the missing ones (never changes a value).
      # A failure only warns; /readyz then lists the missing keys (Phase 4B, 0.5).
      python -m app.cli seed --settings-only || echo "entrypoint: settings seed failed" >&2
    fi
    # One worker (the 512 MB budget). On SIGTERM uvicorn stops accepting connections and
    # gives in-flight requests 10 s; the lifespan then gives running jobs 15 s
    # (JOBS_SHUTDOWN_GRACEFUL_SECONDS): within the host's 30 s shutdown window.
    exec uvicorn app.main:create_app --factory \
      --host 0.0.0.0 --port "${PORT:-8000}" --workers 1 \
      --timeout-graceful-shutdown 10 \
      --proxy-headers --forwarded-allow-ips='*' --no-server-header
    ;;
  *)
    exec "$@"
    ;;
esac
