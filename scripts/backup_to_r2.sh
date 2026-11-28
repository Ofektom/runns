#!/usr/bin/env bash
# Stream a backup of the database to R2 now: pg_dump -Fc | gzip -> R2, no temp file.
# Same code as the nightly_backup task (01:00 UTC). Uses the env of the API
# (JOBS_DATABASE_URL, S3_*), so run it with the staging/production env loaded:
#
#   set -a; source backend/.env.staging; set +a; scripts/backup_to_r2.sh
#
# Needs pg_dump >= the server's major version (the API image has it).
set -euo pipefail

if python -c "import app.cli" >/dev/null 2>&1; then
  exec python -m app.cli backup                       # inside the API container
fi
cd "$(dirname "$0")/../backend"
exec uv run python -m app.cli backup                  # from a checkout
