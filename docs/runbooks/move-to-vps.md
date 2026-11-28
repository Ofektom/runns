# Runbook: move the Runns API to a VPS

Render is production until traction. The planned next home is a managed VPS such as **Vultr** (Frankfurt or the nearest region to Supabase).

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
api.runns.kopkad.ng {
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

Everything else (`JWT_SECRET`, `FIELD_ENCRYPTION_KEYS`, `S3_*` (backups), `CLOUDINARY_*` and `MEDIA_*` (media), `BACKUP_ENABLED`, `API_PUBLIC_URL=https://api.runns.kopkad.ng`, `REFRESH_COOKIE_PATH`, `WEB_ORIGIN`) stays the same. Reusing the same `JWT_SECRET` and `FIELD_ENCRYPTION_KEYS` keeps admins signed in and TOTP secrets readable.

## 3. Cut over

1. `docker compose up -d --build` on the VPS. Caddy can't get a certificate until DNS points at it, so first test with `curl -k --resolve api.runns.kopkad.ng:443:<vps-ip> https://api.runns.kopkad.ng/healthz`.
2. Suspend the Render service (Render → Settings → Suspend) so only one worker runs the nightly backup and periodic jobs. Jobs it had running are retried by the VPS worker (every job is idempotent).
3. **DNS switch** in Vercel DNS (Vercel → Domains → `kopkad.ng` → DNS records): replace the `api.runns` CNAME to the `onrender.com` host with an **A record** → the VPS IP, low TTL. Remove the custom domain from Render afterwards.
4. Wait for Caddy's certificate, then check `https://api.runns.kopkad.ng/healthz` (version) and `/readyz` (db, worker).
5. Nothing else changes: webhooks, cron-job.org (can be turned off: a VPS does not sleep), Vercel's `API_PROXY_TARGET` and GitHub's `API_PUBLIC_URL` all use the domain.

## 4. After the move

- `deploy.yml` still works: it only polls `/healthz` for the pushed commit. Deploy on the VPS with a small script (`git pull && GIT_SHA=$(git rev-parse HEAD) docker compose up -d --build`) or a CI SSH step.
- Backups keep streaming to R2 from the in-process task; restore drills use `scripts/restore_from_r2.sh` unchanged.
- Live tracking can switch from 10 s polling to Server-Sent Events (fed from Postgres LISTEN/NOTIFY).
- Roll back by reversing step 3 and resuming the Render service.
