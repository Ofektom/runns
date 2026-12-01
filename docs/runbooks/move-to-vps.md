# Runbook: move the Runns API to a VPS

Render is production until traction. The planned next home is a managed VPS such as **Vultr**, in the region nearest the database: Supabase is in **eu-west-1 (Ireland)**, so London or Dublin rather than Frankfurt.

Needs a domain: Caddy must have a hostname to get a certificate. If the API still lives at `https://runns.onrender.com`, do [`switch-domain.md`](switch-domain.md) as part of this move; below, `api.<domain>` is the API host it sets up.

When: any one of database over 400 MB, API over 70% CPU for a week, or about 35 orders a day (CLAUDE.md rule 21). The API is stateless and uses nothing Render-only beyond env vars and `render.yaml` (rule 23), so the same image moves unchanged. The database can stay on Supabase at first; move it separately if needed.

## 1. Prepare the VPS

- Ubuntu LTS, Docker Engine + Compose plugin, a firewall allowing 22, 80 and 443 only.
- `/opt/runns` with this `docker-compose.yml`:

```yaml
name: runns
services:
  api:
    build: ./backend          # or image: built in CI from the same backend/Dockerfile
    env_file: .env
    environment:
      PORT: "8000"
      GIT_SHA: ${GIT_SHA:-unknown}   # passed from the deploy shell; /healthz reports it
      JOBS_MODE: inprocess    # or `external` and add the worker service below
    restart: unless-stopped
    stop_grace_period: 30s    # matches the SIGTERM budget (10 s requests + 15 s jobs)
    expose: ["8000"]
  # worker:                   # optional: run procrastinate as its own process
  #   build: ./backend
  #   env_file: .env
  #   command: ["python", "-m", "app.jobs.worker"]
  #   restart: unless-stopped
  caddy:
    image: caddy:2
    ports: ["80:80", "443:443"]
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy-data:/data
    restart: unless-stopped
volumes:
  caddy-data:
```

- `Caddyfile` (Caddy gets and renews the certificate itself):

```
api.<domain> {
    encode gzip
    reverse_proxy api:8000
}
```

## 2. Environment

Copy the Render service's env vars into `/opt/runns/.env` (`chmod 600`), with these changes:

| Variable | On the VPS |
| --- | --- |
| `GIT_SHA` | set it to the deployed commit (Render's `RENDER_GIT_COMMIT` no longer exists), e.g. `GIT_SHA=$(git rev-parse HEAD)` at deploy |
| `TRUSTED_PROXY_HOPS` | `1` (Caddy), the same single hop as on Render |
| `RUN_MIGRATIONS_ON_START` | `true` (unchanged) |
| `DATABASE_URL`, `JOBS_DATABASE_URL` | unchanged while Supabase stays; on a VPS Postgres, a direct connection is fine |
| Pool caps | unchanged unless the database moves off Supabase Free |

Everything else (`JWT_SECRET`, `FIELD_ENCRYPTION_KEYS`, `S3_*` (backups), `CLOUDINARY_*` and `MEDIA_*` (media), `BACKUP_ENABLED`, `BACKUP_RETENTION_DAYS`, `REFRESH_COOKIE_PATH`, `CORS_ALLOWED_ORIGINS`) stays the same. Set `API_PUBLIC_URL=https://api.<domain>`: `RENDER_EXTERNAL_URL` no longer exists, so without it webhook URLs and links would fall back to `http://localhost:8000`. Reusing the same `JWT_SECRET` and `FIELD_ENCRYPTION_KEYS` keeps admins signed in and TOTP secrets readable.

## 3. Cut over

1. `docker compose up -d --build` on the VPS. Caddy can't get a certificate until DNS points at it, so first test with `curl -k --resolve api.<domain>:443:<vps-ip> https://api.<domain>/healthz`.
2. Suspend the Render service (Render → Settings → Suspend) so only one worker runs the nightly backup and periodic jobs. Jobs it had running are retried by the VPS worker (every job is idempotent).
3. **DNS**: point `api.<domain>` at the VPS with an **A record**, low TTL (or, if Render already had the custom domain, replace its CNAME and remove the domain from Render afterwards).
4. Wait for Caddy's certificate, then check `https://api.<domain>/healthz` (version) and `/readyz` (db, worker).
5. Callers: if they already use `api.<domain>`, nothing else changes. If they still use `runns.onrender.com`, move them now as `switch-domain.md` lists (webhooks, Vercel's `API_PROXY_TARGET`, GitHub's `API_PUBLIC_URL`). cron-job.org can be turned off: a VPS does not sleep.

## 4. After the move

- `deploy.yml` still works: it only polls `/healthz` for the pushed commit. Deploy on the VPS with a small script (`git pull && GIT_SHA=$(git rev-parse HEAD) docker compose up -d --build`) or a CI SSH step.
- Backups keep streaming to R2 from the in-process task; restore drills use `scripts/restore_from_r2.sh` unchanged.
- Live tracking can switch from 10 s polling to Server-Sent Events (fed from Postgres LISTEN/NOTIFY).
- Roll back by reversing step 3 and resuming the Render service.
