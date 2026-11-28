# Render: the Runns API (FastAPI + in-process worker)

One free web service in a Render workspace used only for Runns, defined by the blueprint `render.yaml` at the repo root. No Render Postgres, Key Value or disks: the database is Supabase, media is on Cloudinary, and database backups are in R2.

## Create it

1. Render → new workspace `Runns` → connect GitHub (`Ofektom/runns`).
2. New → **Blueprint** → pick the repo. Render reads `render.yaml`: service `runns-api`, Docker from `backend/Dockerfile`, plan free, region Frankfurt, branch `main`, auto-deploy on commit, health check `/healthz`, custom domain `api.runns.kopkad.ng`.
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

   The other variables come from `render.yaml`. `PORT` and `RENDER_GIT_COMMIT` are set by Render.
4. Settings → Custom Domains: `api.runns.kopkad.ng` is listed (from the blueprint). In **Vercel DNS** (Vercel → Domains → `kopkad.ng` → DNS records) add a **CNAME** `api.runns` → the service's `runns-api-xxxx.onrender.com` host, then wait until Render shows the certificate as issued (Render issues it; there is no proxy in front).
5. Point every external caller at `https://api.runns.kopkad.ng`, never the `onrender.com` URL: Paystack and Meta webhooks (Phases 2–3), cron-job.org, Vercel's `API_PROXY_TARGET`, GitHub's `API_PUBLIC_URL`.

## How it runs

- **Start**: the entrypoint runs `alembic upgrade head` under a Postgres advisory lock (the free plan has no pre-deploy command or shell). A failure exits non-zero, so the deploy never turns healthy and Render keeps the previous one. Then `uvicorn` binds `0.0.0.0:$PORT` with 1 worker.
- **Health**: `/healthz` (no DB call) returns `{status, version}` with `version` = `RENDER_GIT_COMMIT`. `/readyz` checks the database, the worker heartbeat and the last backup; use it by hand and in CI.
- **Sleep**: free services sleep after 15 minutes without traffic. cron-job.org calls `GET https://api.runns.kopkad.ng/healthz` every 5 minutes, 24/7.
- **Restarts** can happen at any time. On SIGTERM uvicorn drains in-flight requests (10 s), then the worker stops (running jobs get 15 s): inside Render's 30 s window. Jobs a killed instance left running are retried on the next start and every minute, which is safe because every job is idempotent.
- **Disk**: ephemeral. Nothing is written except `/tmp` scratch; the nightly backup streams `pg_dump | gzip` straight to R2.
- **Database connections**: API pool ≤ 5, procrastinate ≤ 3 (enforced by settings), plus 1 for `pg_dump` at 01:00 UTC.
- **Free instance hours** are shared across a workspace's free services; keep this the only free service in the Runns workspace so it can run all month.

## Budget

512 MB RAM. The API is budgeted at ≤ 400 MB (measured locally: ~110 MiB idle, ~180 MiB peak during a backup). Check Metrics after a day and after the first 01:00 UTC backup.
