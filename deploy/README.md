# Deploying Runns (free tiers until traction)

| Piece | Where | Notes |
| --- | --- | --- |
| API + job worker | Koyeb free instance, Frankfurt | One service built from `backend/Dockerfile`; procrastinate runs in-process; nightly backup and daily maintenance are periodic tasks (no platform cron) |
| Keep-awake | cron-job.org | `GET /healthz` every 5 min, 24/7 (Koyeb free scales to zero after 1 h idle) |
| Web | Vercel (Hobby now, Pro before public launch) | Next.js from `web/`; `/api/*` is rewritten to the Koyeb URL |
| Database | Supabase Free, eu-central-1 | Session-mode pooler (port 5432) for SQLAlchemy and procrastinate |
| Files + backups | Cloudflare R2 | Private buckets |
| DNS | Cloudflare | `runns.kopkad.ng` → Vercel. The API stays on its `*.koyeb.app` URL (no custom domain on Koyeb free) |

`main` is production: Koyeb and Vercel deploy it on every push. `dev` gets Vercel preview deployments only.

## One-time setup, in order

1. **Supabase** (project `runns`, region eu-central-1 Frankfurt)
   - Database → Extensions: enable **postgis**.
   - Note the Postgres major version (Settings → Infrastructure). Local/CI use `postgis/postgis:17-3.5` and the API image installs `postgresql-client-17`; if Supabase reports a different major version, change `PG_MAJOR` in `backend/Dockerfile` and the image tags in `docker-compose.yml` and `.github/workflows/ci-api.yml`.
   - Connect → **Session pooler** URI (`postgres.<ref>@aws-0-eu-central-1.pooler.supabase.com:5432`). Use it for both `DATABASE_URL` (as `postgresql+asyncpg://…`) and `JOBS_DATABASE_URL` (as `postgresql://…`). Not the transaction pooler (6543): LISTEN/NOTIFY does not work through it.
   - Database settings → pool size: keep at least 15 (the API uses at most ~12).

2. **Cloudflare R2**
   - Buckets `runns-media` and `runns-backups`, both private.
   - An API token with Object Read & Write on those two buckets. Note the Access Key ID, Secret and the endpoint `https://<account-id>.r2.cloudflarestorage.com`.

3. **GitHub** (`Ofektom/runns`)
   - Default branch `dev` (done). Protect `main`: require a pull request, require the `ci-api`, `ci-web` and `pr-target-check` checks, no direct pushes. Protect `dev`: require `ci-api` and `ci-web`.
   - Actions variables (Settings → Secrets and variables → Actions → Variables): `API_PUBLIC_URL` = the Koyeb URL, `WEB_URL` = `https://runns.kopkad.ng`. They enable the post-deploy check in `deploy.yml`.

4. **Koyeb**: see [`koyeb/README.md`](koyeb/README.md).

5. **Vercel**: see [`vercel/README.md`](vercel/README.md).

6. **Cloudflare DNS**: `runns.kopkad.ng` CNAME → `cname.vercel-dns.com`, **DNS only** (grey cloud), so Vercel issues the certificate. Nothing for the API.

7. **cron-job.org**: a job `GET https://<api>.koyeb.app/healthz` every 5 minutes, all day, every day; notify the founder on failure.

8. **First deploy**
   - Merge `dev` into `main` (pull request). Koyeb builds the API (migrations run on start), Vercel builds the web app, and `deploy.yml` waits for `/healthz` to report the new commit.
   - Seed staging from a laptop with the staging env (owner email and password in it):
     ```
     cd backend && set -a && source .env.staging && set +a && uv run python -m app.cli seed
     ```
     Add the printed enrolment URI to an authenticator app, then sign in at `https://runns.kopkad.ng/admin/sign-in`.
   - Check `https://<api>.koyeb.app/readyz`: `db` and `worker` are `ok`.

9. **Backup drill** (do it once now, then monthly)
   - Trigger a backup: `scripts/backup_to_r2.sh` with the staging env loaded (or wait for 01:00 UTC). `/readyz` shows `last_backup_at`.
   - Restore it into a scratch database: `docker compose up -d db`, then
     ```
     scripts/restore_from_r2.sh --target-url postgresql://runns:runns@localhost:5433/postgres --yes
     ```
     (create a scratch database first if you prefer: `createdb -h localhost -p 5433 -U runns scratch`).

## Restoring production

1. Pause the Koyeb service (stops the worker and webhooks processing).
2. `scripts/restore_from_r2.sh [key] --target-url <session-pooler URL> --yes` with the R2 env loaded. Without a key the newest backup is used.
3. Resume the service; check `/readyz`.

## When to move to a VPS

Any one of: database over 400 MB (the daily maintenance log warns), API over 70% CPU for a week, or about 35 orders a day. See [`vps/README.md`](vps/README.md). The API image runs unchanged there; set `JOBS_MODE=external` to run the worker as its own process if wanted.
