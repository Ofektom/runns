# Later: moving Runns to a VPS

Not used yet. Move when any one is true: database over 400 MB, API over 70% CPU for a week, or about 35 orders a day.

Outline (the Dosebooks pattern), to be written as a phase task when the trigger fires:

- Docker Compose with `api` (the same `backend/Dockerfile`, `JOBS_MODE=external`), `worker` (`python -m app.jobs.worker`), `web` (`node .next/standalone/server.js`), Postgres 17 + PostGIS, Nginx with TLS. Path `/opt/runns`, its own compose project name and ports so it can share a host with Dosebooks.
- `api.runns.kopkad.ng` gets its own domain; the web app can drop the `/api` rewrite and use CORS with the same-site cookie.
- Server-Sent Events for live tracking return (fed from Postgres LISTEN/NOTIFY); the free tier polls every 10 s.
- Nightly backups keep streaming to R2; restore with `scripts/restore_from_r2.sh`.
- Migrate data with `scripts/restore_from_r2.sh` from the latest Supabase backup.
