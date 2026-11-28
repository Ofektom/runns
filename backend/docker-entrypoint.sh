#!/bin/sh
# serve: optionally migrate (under an advisory lock), then run one uvicorn process.
set -eu

# Koyeb exposes the deployed commit as KOYEB_GIT_SHA; prefer it when GIT_SHA is unset.
if [ "${GIT_SHA:-unknown}" = "unknown" ] && [ -n "${KOYEB_GIT_SHA:-}" ]; then
  GIT_SHA="$KOYEB_GIT_SHA"
  export GIT_SHA
fi

case "${1:-serve}" in
  serve)
    if [ "${RUN_MIGRATIONS_ON_START:-false}" = "true" ]; then
      alembic upgrade head
    fi
    exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port "${PORT:-8000}" \
      --proxy-headers --forwarded-allow-ips='*' --no-server-header
    ;;
  *)
    exec "$@"
    ;;
esac
