# Deploying Runns (free tiers until traction)

| Piece | Where | Notes |
| --- | --- | --- |
| API + job worker | Render free web service, Frankfurt (`render.yaml`) | Docker from `backend/Dockerfile`; procrastinate runs in-process; nightly backup and daily maintenance are periodic tasks (no platform cron). Custom domain `api.runns.kopkad.ng` |
| Keep-awake | cron-job.org | `GET https://api.runns.kopkad.ng/healthz` every 5 min, 24/7 (free services sleep after 15 min idle) |
| Web | Vercel (Hobby now, Pro before public launch) | Next.js from `web/`; `/api/*` is rewritten to `https://api.runns.kopkad.ng` |
| Database | Supabase Free, eu-central-1 | **Session** pooler (port 5432) for SQLAlchemy and procrastinate |
| Files + backups | Cloudflare R2 | Private buckets |
| DNS | Cloudflare | `runns.kopkad.ng` → Vercel, `api.runns.kopkad.ng` → Render (both DNS-only) |

`main` is production: Render and Vercel deploy it on every push. `dev` gets Vercel preview deployments only. Portability rule (CLAUDE.md): nothing Render-only beyond env vars and `render.yaml`; see `docs/runbooks/move-to-vps.md`.

## One-time setup, in order

1. **Supabase** (project `runns`, region eu-central-1 Frankfurt)
   - Database → Extensions: enable **postgis**.
   - Note the Postgres major version (Settings → Infrastructure). Local/CI use `postgis/postgis:17-3.5` and the API image installs `postgresql-client-17`; if Supabase reports another major version, change `PG_MAJOR` in `backend/Dockerfile` and the image tags in `docker-compose.yml` and `.github/workflows/ci-api.yml`.
   - Connect → **Session pooler** URI (`postgres.<ref>@aws-0-eu-central-1.pooler.supabase.com:5432`). Use it for `DATABASE_URL` (as `postgresql+asyncpg://…`) and `JOBS_DATABASE_URL` (as `postgresql://…`). Never the direct host (IPv6-only) or the transaction pooler (6543, breaks LISTEN/NOTIFY): staging and production refuse to start with either.
   - Pool size: keep at least 10 (the API uses at most 5 + 3 + 1 for the backup).

2. **Cloudflare R2**
   - Buckets `runns-media` and `runns-backups`, both private.
   - An API token with Object Read & Write on those two buckets. Note the Access Key ID, Secret and the endpoint `https://<account-id>.r2.cloudflarestorage.com`.

3. **GitHub** (`Ofektom/runns`)
   - Default branch `dev` (done). Protect `main`: require a pull request, require the `ci-api`, `ci-web` and `pr-target-check` checks, no direct pushes. Protect `dev`: require `ci-api` and `ci-web`.
   - Actions variable (Settings → Secrets and variables → Actions → Variables): `API_PUBLIC_URL` = `https://api.runns.kopkad.ng` (the post-deploy check in `deploy.yml` uses it; that is also its default).

4. **Render**: see [`render/README.md`](render/README.md) (blueprint, secrets, custom domain).

5. **Vercel**: see [`vercel/README.md`](vercel/README.md).

6. **Cloudflare DNS**, both **DNS only** (grey cloud) so each platform issues its certificate:
   - `runns.kopkad.ng` CNAME → `cname.vercel-dns.com`
   - `api.runns.kopkad.ng` CNAME → the Render service's `onrender.com` host

7. **cron-job.org**: a job `GET https://api.runns.kopkad.ng/healthz` every 5 minutes, all day, every day; notify the founder on failure.

8. **First deploy**
   - Merge `dev` into `main` (pull request). Render builds the API (migrations run on start), Vercel builds the web app, and `deploy.yml` waits for `/healthz` to report the new commit, then calls `/readyz`.
   - Seed staging from a laptop with the staging env (owner email and password in it):
     ```
     cd backend && set -a && source .env.staging && set +a && uv run python -m app.cli seed
     ```
     Add the printed enrolment URI to an authenticator app, then sign in at `https://runns.kopkad.ng/admin/sign-in`.
   - Check `https://api.runns.kopkad.ng/readyz`: `db` and `worker` are `ok`.

9. **Backup drill** (once now, then monthly)
   - Trigger a backup: `scripts/backup_to_r2.sh` with the staging env loaded (or wait for 01:00 UTC). `/readyz` then shows `last_backup_at`.
   - Restore it into a scratch database: `docker compose up -d db`, `createdb -h localhost -p 5433 -U runns scratch`, then
     ```
     scripts/restore_from_r2.sh --target-url postgresql://runns:runns@localhost:5433/scratch --yes
     ```

## Restoring production

1. Suspend the Render service (stops the worker and webhook processing).
2. `scripts/restore_from_r2.sh [key] --target-url <session-pooler URL> --yes` with the R2 env loaded. Without a key the newest backup is used.
3. Resume the service; check `/readyz`.

## When to move to a VPS

Any one of: database over 400 MB (the daily maintenance log warns), API over 70% CPU for a week, or about 35 orders a day. Follow [`docs/runbooks/move-to-vps.md`](../docs/runbooks/move-to-vps.md).
