# Koyeb: the Runns API (FastAPI + in-process worker)

One free web service in a Koyeb organisation used only for Runns (the free plan allows one free instance per organisation). The README is authoritative; no `koyeb.yaml` is committed because the free plan deploys from the Git integration.

## Service

| Setting | Value |
| --- | --- |
| Source | GitHub `Ofektom/runns`, branch `main`, autodeploy on push |
| Builder | Dockerfile, work directory `backend`, Dockerfile `Dockerfile` |
| Instance | Free, region Frankfurt, 1 instance |
| Port | `8000`, HTTP, path `/` |
| Health check | HTTP `GET /healthz` on port 8000 (grace period 60 s: migrations run on start) |
| Domain | the default `*.koyeb.app` URL (no custom domain on the free plan) |

## Environment

Secrets (Koyeb → Secrets) are marked **secret**; reference them from the service.

| Variable | Value |
| --- | --- |
| `APP_ENV` | `staging` until public launch, then `production` |
| `DATABASE_URL` **secret** | `postgresql+asyncpg://postgres.<ref>:<password>@aws-0-eu-central-1.pooler.supabase.com:5432/postgres` |
| `JOBS_DATABASE_URL` **secret** | same, with `postgresql://` |
| `JWT_SECRET` **secret** | `openssl rand -base64 48` |
| `FIELD_ENCRYPTION_KEYS` **secret** | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `S3_ENDPOINT_URL` | `https://<account-id>.r2.cloudflarestorage.com` |
| `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` **secret** | R2 token |
| `S3_REGION` | `auto` |
| `S3_BUCKET_MEDIA` / `S3_BUCKET_BACKUPS` | `runns-media` / `runns-backups` |
| `JOBS_MODE` | `inprocess` |
| `JOBS_CONCURRENCY` | `2` |
| `BACKUP_ENABLED` | `true` |
| `RUN_MIGRATIONS_ON_START` | `true` |
| `WEB_ORIGIN` | `https://runns.kopkad.ng` |
| `API_PUBLIC_URL` | `https://<service>-<org>.koyeb.app` |
| `REFRESH_COOKIE_PATH` | `/api/v1/admin/auth` (the browser reaches the API through Vercel's `/api` rewrite) |
| `TRUSTED_PROXY_HOPS` | `2` (Vercel + Koyeb) |
| `LOG_LEVEL` | `INFO` |

`OWNER_EMAIL` / `OWNER_PASSWORD` are not needed on Koyeb: `make seed` runs from a laptop against Supabase (see `deploy/README.md`).

## Build version

`/healthz` returns `GIT_SHA`. The entrypoint uses `KOYEB_GIT_SHA` when the platform provides it. After the first deploy, open `/healthz`: if `version` is `unknown`, add a build argument `GIT_SHA` in the service's build settings (or set the `GIT_SHA` variable on each release) so `deploy.yml` can confirm the new commit is live.

## Budget

512 MB RAM, 0.1 vCPU, 2 GB ephemeral disk. The API is budgeted at ≤ 400 MB: one uvicorn process, worker concurrency 2, boto3 loaded only for backups, backups niced and streamed (nothing on disk). Check Metrics after a day, and after the first 01:00 UTC backup.
