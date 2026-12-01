# Render: the Runns API (FastAPI + in-process worker)

One free web service in a Render workspace used only for Runns, defined by the blueprint `render.yaml` at the repo root. No Render Postgres, Key Value or disks: the database is Supabase, media is on Cloudinary, and database backups are in R2.

## Create it

1. Render → new workspace `Runns` → connect GitHub (`Ofektom/runns`).
2. New → **Blueprint** → pick the repo. Render reads `render.yaml`: service `runns-api`, Docker from `backend/Dockerfile`, plan free, region Frankfurt, branch `main`, auto-deploy on commit, health check `/healthz`. No custom domain: Render's free plan takes none, so the service is `https://runns.onrender.com`.
3. Fill in the secret values (marked `sync: false`):

   | Variable | Value |
   | --- | --- |
   | `DATABASE_URL` | the **session** pooler URI exactly as Supabase shows it (`postgresql://postgres.<ref>:[YOUR-PASSWORD]@…pooler.supabase.com:5432/postgres`), with the database password filled in. The app adds the `+asyncpg` driver itself |
   | `JOBS_DATABASE_URL` | the same URL, unchanged |
   | `JWT_SECRET` | `openssl rand -base64 48` |
   | `FIELD_ENCRYPTION_KEYS` | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
   | `S3_ENDPOINT_URL` | `https://<account-id>.r2.cloudflarestorage.com` |
   | `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` | the R2 token (backups bucket only) |
   | `CLOUDINARY_API_KEY` / `CLOUDINARY_API_SECRET` | Cloudinary → API Keys (`CLOUDINARY_CLOUD_NAME=dlyqa4ei4` comes from `render.yaml`) |

   The other variables come from `render.yaml`. `PORT`, `RENDER_GIT_COMMIT` and `RENDER_EXTERNAL_URL` are set by Render. `API_PUBLIC_URL` is left unset: webhook URLs and links fall back to `RENDER_EXTERNAL_URL`.
4. Point every external caller at `https://runns.onrender.com` for now: cron-job.org, Vercel's `API_PROXY_TARGET` (Production only), GitHub's `API_PUBLIC_URL`, and later the Paystack and Meta webhooks (Phases 2–3). When Runns has its own domain, `docs/runbooks/switch-domain.md` moves them all.

## How it runs

- **Start**: the entrypoint runs `alembic upgrade head` under a Postgres advisory lock (the free plan has no pre-deploy command or shell). A failure exits non-zero, so the deploy never turns healthy and Render keeps the previous one. Then `uvicorn` binds `0.0.0.0:$PORT` with 1 worker.
- **Health**: `/healthz` (no DB call) returns `{status, version}` with `version` = `RENDER_GIT_COMMIT`. `/readyz` checks the database, the worker heartbeat and the last backup; use it by hand and in CI.
- **Sleep**: free services sleep after 15 minutes without traffic. cron-job.org calls `GET https://runns.onrender.com/healthz` every 5 minutes, 24/7.
- **Restarts** can happen at any time. On SIGTERM uvicorn drains in-flight requests (10 s), then the worker stops (running jobs get 15 s): inside Render's 30 s window. Jobs a killed instance left running are retried on the next start and every minute, which is safe because every job is idempotent.
- **Disk**: ephemeral. Nothing is written except `/tmp` scratch; the nightly backup streams `pg_dump | gzip` straight to R2.
- **Database connections**: API pool ≤ 5, procrastinate ≤ 3 (enforced by settings), plus 1 for `pg_dump` at 01:00 UTC.
- **Free instance hours** are shared across a workspace's free services; keep this the only free service in the Runns workspace so it can run all month.

## Budget

512 MB RAM. The API is budgeted at ≤ 400 MB (measured locally: ~110 MiB idle, ~180 MiB peak during a backup). The free plan's Metrics tab shows bandwidth only, so the API logs its own memory and CPU: search Render → Logs for `api_started`, `process_stats` (04:00 UTC, idle) and `backup_finished` (`peak_rss_mb`, `children_peak_rss_mb`, `cpu_seconds_used`, `seconds`).

## Downtime

A backup missed while the service is down or asleep is queued by the worker's heartbeat once it is back (last success older than `BACKUP_STALE_HOURS`, at most one attempt per `BACKUP_CATCHUP_RETRY_MINUTES`). Keep the cron-job.org job from disabling itself after a few failures, or add a second pinger (for example UptimeRobot, 5-minute checks), so a Render outage doesn't leave the service asleep afterwards.
