# Deploying Runns (free tiers until traction)

| Piece | Where | Notes |
| --- | --- | --- |
| API + job worker | Render free web service, Frankfurt (`render.yaml`) | Docker from `backend/Dockerfile`; procrastinate runs in-process; nightly backup and daily maintenance are periodic tasks (no platform cron). URL `https://runns.onrender.com` (no custom domain until Runns has its own) |
| Keep-awake | cron-job.org | `GET https://runns.onrender.com/healthz` every 5 min, 24/7 (free services sleep after 15 min idle) |
| Web | Vercel (Hobby for the pilot) | Next.js from `web/` at `https://runns.kopkad.ng`; `/api/*` is rewritten to `https://runns.onrender.com` (Production environment only) |
| Database | Supabase Free, eu-west-1 | **Session** pooler (port 5432) for SQLAlchemy and procrastinate |
| Media (photos, voice notes) | Cloudinary | Signed server-side uploads; private kinds `authenticated`, signed URLs ≤ 15 min |
| Database backups | Cloudflare R2 | One private bucket, `runns-backups` |
| DNS | none yet | Runns has no domain of its own. When it does, follow [`docs/runbooks/switch-domain.md`](../docs/runbooks/switch-domain.md) |

`main` is production: Render and Vercel deploy it on every push. Render **is** production (there is no staging) until traction justifies a VPS such as Vultr. `dev` gets Vercel preview deployments only. Domains live only in env and config (`render.yaml`, `backend/.env.example`, Vercel env, the GitHub variable `API_PUBLIC_URL`), never in app code. Portability rule (CLAUDE.md): nothing Render-only beyond env vars and `render.yaml`; see `docs/runbooks/move-to-vps.md`.

## One-time setup, in order

1. **Supabase** (project `runns`, region eu-west-1 Ireland)
   - Database → Extensions: enable **postgis**.
   - Note the Postgres major version (Settings → Infrastructure). Local/CI use `postgis/postgis:17-3.5` and the API image installs `postgresql-client-17`; if Supabase reports another major version, change `PG_MAJOR` in `backend/Dockerfile` and the image tags in `docker-compose.yml` and `.github/workflows/ci-api.yml`.
   - Connect → **Session pooler** URI (`postgres.<ref>@aws-0-eu-west-1.pooler.supabase.com:5432`). Paste it as-is into both `DATABASE_URL` and `JOBS_DATABASE_URL` (the app adds the `+asyncpg` driver itself). Supabase never shows the password: the URL has `[YOUR-PASSWORD]`. Use the database password you set (or reset it under Project Settings → Database) and URL-encode any `@ # / : %` in it. Never the direct host (IPv6-only) or the transaction pooler (6543, breaks LISTEN/NOTIFY): staging and production refuse to start with either.
   - Pool size: keep at least 10 (the API uses at most 5 + 3 + 1 for the backup).

2. **Cloudflare R2** (database backups only)
   - Bucket `runns-backups`, private.
   - An API token with Object Read & Write on that bucket. Note the Access Key ID, Secret and the endpoint `https://<account-id>.r2.cloudflarestorage.com`.

3. **GitHub** (`Ofektom/runns`)
   - Default branch `dev` (done). Protect `main`: require a pull request, require the `ci-api`, `ci-web` and `pr-target-check` checks, no direct pushes. Protect `dev`: require `ci-api` and `ci-web`.
   - Actions variable (Settings → Secrets and variables → Actions → Variables): `API_PUBLIC_URL` = `https://runns.onrender.com` (the post-deploy check in `deploy.yml` uses it; that is also its default).

4. **Render**: see [`render/README.md`](render/README.md) (blueprint, secrets).

5. **Vercel**: see [`vercel/README.md`](vercel/README.md).

6. **Cloudinary** (media)
   - Cloud `dlyqa4ei4`. Put `CLOUDINARY_API_KEY` and `CLOUDINARY_API_SECRET` into Render's secrets (`CLOUDINARY_CLOUD_NAME` is in `render.yaml`). A single `CLOUDINARY_URL` also works instead of the three.
   - Uploads are signed server-side by the API; do not create unsigned upload presets.
   - Media lands under `runns/public/...` (product and item images) and `runns/private/...` (receipts, proof of delivery, KYC, voice notes, all `authenticated`). This Cloudinary environment holds **production media only**: never put its credentials in a local `.env`; local development runs without Cloudinary credentials (or with a separate Cloudinary environment).

7. **AI on free providers** (optional; without it lists are matched by rules alone). No paid AI and nothing that needs a card or deposit (founder, 10 Dec 2026).
   - **Groq** (main): sign up at console.groq.com (no card), create an API key, put `GROQ_API_KEY` on Render.
   - **Cloudflare Workers AI** (backup): in the Cloudflare account (Workers Free plan), create an API token with the Workers AI permission; put `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN` on Render.
   - **Gemini** (optional): in Google AI Studio, create a new project and key. If Google asks for a card, billing or a deposit at any step, stop and skip Gemini; nothing depends on it. Put `GEMINI_API_KEY` on Render.
   - Set `PARSER_PROVIDER=chain` and `SPEECH_PROVIDER=chain`. The chains (`AI_TEXT_CHAIN`, `AI_VISION_CHAIN`, `AI_SPEECH_CHAIN`) try providers in order and skip any without a key; the API refuses to start with `chain` and no provider set up.
   - Admin → **AI usage** shows calls per provider, 429s and fallbacks: when the free limits start refusing calls every day, that is the signal to consider a paid tier.

8. **No DNS step** until Runns has its own domain. The API is `https://runns.onrender.com` and the web app `https://runns.kopkad.ng`. There is no proxy in front of Render, so the API trusts exactly one proxy hop: `TRUSTED_PROXY_HOPS=1`. Admin requests come through the Vercel rewrite, so the audit log and lockout see Vercel's IP until API and web share a site (`docs/runbooks/switch-domain.md`).

9. **cron-job.org**: a job `GET https://runns.onrender.com/healthz` every 5 minutes, all day, every day; notify the founder on failure.

10. **First deploy**
   - Merge `dev` into `main` (pull request). Render builds the API (migrations run on start), Vercel builds the web app, and `deploy.yml` waits for `/healthz` to report the new commit, then calls `/readyz`.
   - Seed production from a laptop with the production env (owner email and password in it):
     ```
     cd backend && set -a && source .env.production && set +a && uv run python -m app.cli seed
     ```
     Add the printed enrolment URI to an authenticator app, then sign in at `https://runns.kopkad.ng/admin/sign-in`.
   - Check `https://runns.onrender.com/readyz`: `db` and `worker` are `ok`.

11. **Backup drill** (once now, then monthly)
   - Trigger a backup: `scripts/backup_to_r2.sh` with the production env loaded (or wait for 01:00 UTC). `/readyz` then shows `last_backup_at`.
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
