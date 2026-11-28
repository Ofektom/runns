#!/usr/bin/env bash
# Restore a backup from R2 into a target database (a restore drill or a recovery).
#
#   scripts/restore_from_r2.sh [object-key] --target-url postgresql://... --yes
#
# Without an object key the newest backup under backups/ is used. The R2 settings
# (S3_*) come from the environment, as for the API. The target gets PostGIS enabled,
# then pg_restore --clean --if-exists replaces the app schema's objects. The archive is
# staged in a temp directory (run this from a laptop or VPS, not the Render service).
set -euo pipefail

usage() { echo "usage: $0 [object-key] --target-url URL --yes" >&2; exit 2; }

KEY=""
TARGET=""
CONFIRMED=false
while [ $# -gt 0 ]; do
  case "$1" in
    --target-url) TARGET="${2:-}"; shift 2 ;;
    --yes) CONFIRMED=true; shift ;;
    -h|--help) usage ;;
    *) KEY="$1"; shift ;;
  esac
done
[ -n "$TARGET" ] || usage
if [ "$CONFIRMED" != true ]; then
  echo "Refusing to restore without --yes: this replaces data in the target database." >&2
  exit 2
fi
if [ -n "${JOBS_DATABASE_URL:-}" ] && [ "$TARGET" = "$JOBS_DATABASE_URL" ]; then
  echo "WARNING: the target is the configured application database ($TARGET)." >&2
  echo "Restoring over live data. Ctrl-C within 10 seconds to stop." >&2
  sleep 10
fi

if python -c "import app.cli" >/dev/null 2>&1; then
  CLI=(python -m app.cli)
else
  cd "$(dirname "$0")/../backend"
  CLI=(uv run python -m app.cli)
fi

if [ -z "$KEY" ]; then
  KEY="$("${CLI[@]}" r2 latest)"
fi
echo "Restoring $KEY into the target database..." >&2

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
"${CLI[@]}" r2 get "$KEY" - | gunzip > "$WORK/runns.dump"

# The dump is scoped to the public schema, so it carries CREATE SCHEMA public.
# Skip those entries: the target already has the schema, and PostGIS depends on it,
# so --clean must not try to drop it.
pg_restore -l "$WORK/runns.dump" | grep -vE ' SCHEMA - public | COMMENT - SCHEMA public ' > "$WORK/toc.list"

psql "$TARGET" -v ON_ERROR_STOP=1 -qc "CREATE EXTENSION IF NOT EXISTS postgis" >&2
pg_restore --clean --if-exists --no-owner --no-privileges --exit-on-error \
  -L "$WORK/toc.list" -d "$TARGET" "$WORK/runns.dump"
echo "Restore finished: $KEY" >&2
