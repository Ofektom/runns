# Phase 1 spec · Foundation

Status: Draft v2, awaiting founder approval
Phase prompt: 2026-11-28 (`prompts/phase-1-foundation.md`), corrected the same day (`prompts/phase-1-spec-correction.md`)

## Changes in v2 (from the spec correction prompt)

1. **Hosting.** Northflank is out everywhere:
   - API + in-process worker on one Koyeb free instance (Frankfurt, 512 MB, 0.1 vCPU, 2 GB ephemeral disk), kept awake by cron-job.org pinging `/healthz` every 5 minutes;
   - web on Vercel (Hobby now, Pro before public launch);
   - Supabase Free in eu-central-1 through the session-mode pooler;
   - Cloudflare R2 and DNS.
   The docs commit `51c4fed` brings CLAUDE.md (layout, rules 20 and 21), PHASES.md and system-design.md in line.
2. **No platform cron.** `nightly_backup` (01:00 UTC) and `daily_maintenance` (04:00 UTC) are procrastinate periodic tasks inside the API.
   - The backup streams `pg_dump -Fc | gzip` straight to R2 with no temp file.
   - `scripts/keepalive.sh` is dropped.
   - The hourly `db_size_check` task is folded into `daily_maintenance`.
   - `/readyz` reports the last successful backup (warn only).
3. **Resources.** The whole API process is budgeted at ≤ 400 MB with 0.1 vCPU as the norm (§3.9). Argon2 parameters are tuned for that CPU (new: §3.4).
4. **Web on Vercel.** The web Dockerfile, the `app/healthz` route and `NODE_OPTIONS` are removed; `output: "standalone"` stays.
   - Two cookie paths are designed: custom API domain, or a Vercel rewrite `/api/:path*` → Koyeb.
   - **Default: the rewrite**, because Koyeb's pricing FAQ says custom domains are not on the free plan. I confirm this at account setup.
5. **Deploy and CI.**
   - `deploy/northflank/` is replaced by `deploy/koyeb/`; `deploy/vercel/README.md` is added; `deploy/README.md` gains the cron-job.org step.
   - `docker-publish.yml` and GHCR are dropped (Koyeb builds from the repo).
   - `ci-api.yml` builds `backend/Dockerfile`.
   - `deploy.yml` is now a post-deploy health check only.
6. **Dependencies.** `sse-starlette` is removed; tracking will poll every 10 s on the free tier.
7. **Seed.** The transfer fee is Paystack's tiered schedule (₦10 / ₦25 / ₦50), no longer a flat ₦25.
8. **Answered questions.** Questions 1–15 from v1 are answered and moved into the design. Section 6 now holds only what is still open.

## 1. Goal

Stand up the Runns repository so every later phase only adds domain code. That means:

- a FastAPI API with an in-process Postgres job worker and periodic tasks;
- a Next.js web app with working admin sign-in (email, password, TOTP) and an empty admin shell showing the new wordmark;
- a local Docker stack, CI, streamed nightly backups to R2, and a staging deployment: API on Koyeb, web on Vercel, database on Supabase.

It works when the PHASES.md "done when" holds:

- `make setup && make up` works on a clean machine;
- CI is green on the PR;
- the staging API on Koyeb answers `/healthz` and `/readyz` against Supabase;
- the web app on Vercel serves sign-in and an owner admin signs in with TOTP;
- `make seed` loads settings, fee rules, markets and zones.

## 2. Scope

In scope:
- **`backend/`**:
  - app factory, config, DB, logging, errors, health;
  - procrastinate worker and periodic tasks (heartbeat, nightly backup, daily maintenance);
  - first migration, admin auth with roles and audit log;
  - seed and CLI;
  - `Dockerfile` (built by Koyeb).
- **`web/`**: Next.js app with route groups, theme tokens, `<Wordmark />` and `<LogoTile />`, admin sign-in, empty admin shell, PWA manifest and service-worker stub. Built by Vercel, so there is no Dockerfile.
- **Local**: `docker-compose.yml` (PostGIS, MinIO, api with worker, web), Makefile, `.env.example`, pre-commit.
- **Deploy**: `deploy/README.md`, `deploy/koyeb/README.md` (+ `koyeb.yaml` only if the free plan accepts it), `deploy/vercel/README.md`, `deploy/vps/README.md` (outline), `scripts/backup_to_r2.sh`, `scripts/restore_from_r2.sh`.
- **GitHub**: `ci-api`, `ci-web`, `pr-target-check`, `deploy` (post-deploy check) workflows; `README.md`, `CONTRIBUTING.md`, `.gitignore`.

Out of scope (deferred):
- WhatsApp, parsing, price index, pricing engine, orders, payments, ledger, escrow, agents, dispatch, tracking, disputes, growth. These come in Phases 2–5.
- Any admin screen beyond sign-in and the empty shell, including a settings editor.
- Reconciliation, which Phase 3 adds as its own periodic task.
- Sentry/OpenTelemetry (Phase 5).
- The map library (Phase 4).
- Server-Sent Events (tracking polls on the free tier).

## 3. Design

### 3.1 Backend layout (Phase 1 parts only)

```
backend/
  pyproject.toml, uv.lock, alembic.ini, Dockerfile, .env.example
  app/
    main.py            create_app(): middleware, routers, lifespan (DB engine, job worker)
    cli.py             python -m app.cli seed | admin reset-totp | backup | cleanup | r2 get/prune
    core/
      config.py        Settings (pydantic-settings); every value from env
      db.py            async engine + session factory (asyncpg), sized for Supabase Free
      ids.py           uuid7()
      logging.py       structlog JSON, request-id contextvar, masking helpers (phone/email last 4)
      errors.py        RFC 9457 problem+json handlers
      security.py      argon2 hashing, JWT encode/decode, Fernet field encryption
      health.py        /healthz, /readyz
      storage.py       R2/S3 client (boto3 imported lazily)
    auth/              admin login, TOTP enrolment/verification, refresh, logout, deps (current_admin, require_roles)
    admin/             admin users router, audit_log writer, models (AdminUser, AuditLog)
    catalog/           models only: Market, Zone, Setting, FeeRule + seed data
    ops/
      backup.py        stream pg_dump -Fc | gzip → R2; prune by age
      maintenance.py   DB size log/warn + cleanup (finished jobs; later phases add their pruning)
    jobs/
      app.py           procrastinate App (PsycopgConnector), mode switch
      tasks.py         heartbeat (every minute), nightly_backup (01:00 UTC), daily_maintenance (04:00 UTC)
      defer.py         defer_in_tx(session, task, **args): defers inside the caller's SQLAlchemy transaction
      worker.py        python -m app.jobs.worker (separate-process mode, for a VPS later)
  migrations/          Alembic (async env), 0001_foundation
  tests/
```

Empty packages for later domains are not created now.

### 3.2 Configuration (env, all in `.env.example` with comments)

| Var | Default (dev) | Purpose |
| --- | --- | --- |
| `APP_ENV` | `dev` | `dev` / `test` / `staging` / `production` |
| `GIT_SHA` | `dev` | Build version returned by `/healthz`. On Koyeb it is set from the platform's git SHA variable, or a build arg if that is not exposed (§6, Q3) |
| `DATABASE_URL` | `postgresql+asyncpg://runns:runns@db:5432/runns` | SQLAlchemy (asyncpg) |
| `JOBS_DATABASE_URL` | same DB, `postgresql://…` | procrastinate (psycopg) and `pg_dump`. Session-mode pooler on Supabase |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `5` / `2` | SQLAlchemy pool |
| `JOBS_POOL_MAX` | `3` | procrastinate psycopg pool (plus 1 LISTEN connection) |
| `JOBS_MODE` | `inprocess` | `inprocess` / `external` / `off` (tests) |
| `JOBS_CONCURRENCY` | `2` | So the heartbeat never waits behind a running backup |
| `JOBS_HEARTBEAT_MAX_AGE_SECONDS` | `180` | `/readyz` fails if no heartbeat succeeded within this |
| `BACKUP_ENABLED` | `false` (dev), `true` (Koyeb) | Registers `nightly_backup` |
| `BACKUP_STALE_HOURS` | `26` | `/readyz` adds a `backup_stale` warning past this (still 200) |
| `BACKUP_RETENTION_DAYS` | `14` | Prune backups older than this |
| `DB_SIZE_WARN_MB` | `400` | `daily_maintenance` logs a warning above this (VPS trigger) |
| `RUN_MIGRATIONS_ON_START` | `false` (dev), `true` (Koyeb) | Entrypoint runs `alembic upgrade head` under a Postgres advisory lock |
| `WEB_ORIGIN` | `http://localhost:3000` | CORS allow-origin (credentials on). Unused in rewrite mode, harmless |
| `API_PUBLIC_URL` | `http://localhost:8000` | Where webhooks and the keep-awake ping go (Koyeb URL, or `https://api.runns.kopkad.ng`) |
| `REFRESH_COOKIE_PATH` | `/v1/admin/auth` | `/api/v1/admin/auth` in rewrite mode, because the browser sees the `/api` prefix |
| `TRUSTED_PROXY_HOPS` | `0` (dev), `1`–`2` (staging) | How many `X-Forwarded-For` hops to trust for the client IP in audit and lockout (Koyeb, plus Vercel in rewrite mode) |
| `JWT_SECRET` | dev value | HS256 signing key |
| `ACCESS_TOKEN_TTL_SECONDS` / `REFRESH_TOKEN_TTL_SECONDS` | `900` / `604800` | 15 min / 7 days |
| `FIELD_ENCRYPTION_KEYS` | dev key | Comma-separated Fernet keys (first encrypts, all decrypt) |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_SECONDS` | `5` / `900` | Admin lockout |
| `OWNER_EMAIL` / `OWNER_PASSWORD` / `OWNER_NAME` | – | `make seed` creates the owner admin |
| `S3_ENDPOINT_URL` / `S3_REGION` / `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` / `S3_BUCKET_MEDIA` / `S3_BUCKET_BACKUPS` | MinIO in dev, R2 in prod | Object storage |
| `LOG_LEVEL` | `INFO` | |

Web (Vercel env):

| Var | Purpose |
| --- | --- |
| `NEXT_PUBLIC_API_BASE` | `/api` (rewrite mode) or `https://api.runns.kopkad.ng` |
| `API_PROXY_TARGET` | The Koyeb URL, used by the `/api/:path*` rewrite in `next.config.ts`. When unset, no rewrite is added |

Infrastructure and security knobs live in env. Business numbers live in `settings`/`fee_rules` (rule 13).

### 3.3 Data model (migration `0001_foundation`)

All ids are UUIDv7 (generated in the app). Timestamps are `timestamptz` in UTC. Money is `BIGINT` kobo, percentages are integer basis points.

- **`admin_users`**: `id`, `email` (unique on `lower(email)`), `name`, `password_hash` (argon2id), `role` (enum: owner, ops, finance, support, marketing), `totp_secret_enc` (Fernet), `totp_enabled_at`, `totp_last_step` (blocks code replay), `session_version` (approved), `is_active`, `failed_logins`, `locked_until`, `last_login_at`, `created_at`, `updated_at`.
- **`audit_log`**: `id`, `actor_admin_id` (null for system), `actor_label`, `action`, `entity_type`, `entity_id`, `before`/`after` JSONB (secrets stripped), `ip`, `user_agent`, `request_id`, `created_at`. A trigger rejects UPDATE/DELETE.
- **`settings`**: `key` (PK), `value` JSONB, `description`, `updated_at`, `updated_by`.
- **`fee_rules`**: `id`, `code`, `version`, `zone_id` (nullable), `rule` JSONB (validated per code by a Pydantic model), `effective_from`, `effective_to`, `created_by`, `created_at`. Unique `(code, zone_id, version)`.
- **`markets`**: `id`, `slug`, `name`, `geofence geometry(Polygon,4326)` + GiST, `opening_hours` JSONB, `is_active`, `notes`, timestamps.
- **`zones`**: `id`, `slug`, `name`, `area geometry(MultiPolygon,4326)` + GiST, `is_active`, timestamps.
- **procrastinate schema**: from the pinned procrastinate version's SQL, in the same migration; downgrade drops it.
- `CREATE EXTENSION IF NOT EXISTS postgis`. This is a no-op on Supabase, where it is enabled in the dashboard. Downgrade keeps the extension.

### 3.4 API and auth

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/healthz` | public | Process up; `{status, version}`. The cron-job.org ping hits this |
| GET | `/readyz` | public | 503 if the DB `select 1` fails or no heartbeat succeeded within the max age. Otherwise 200 with `{db, worker, last_backup_at, warnings[]}`. A `backup_stale` warning does not fail the check |
| POST | `/v1/admin/auth/login` | public | Email + password → `{challenge_token, next: "totp" \| "enrol", otpauth_uri?}` |
| POST | `/v1/admin/auth/totp` | challenge token | Verify the code (±1 step, no replay); the first success enables TOTP. Returns the access token and sets the refresh cookie |
| POST | `/v1/admin/auth/refresh` | refresh cookie + `X-Requested-With` | Rotate the refresh token; return a new access token |
| POST | `/v1/admin/auth/logout` | admin | Bump `session_version`; clear the cookie |
| GET | `/v1/admin/me` | any admin role | Current admin |
| GET / POST | `/v1/admin/users` | owner | List (cursor) / create an admin, who enrols TOTP at first sign-in |
| PATCH | `/v1/admin/users/{id}` | owner | Change role, deactivate, reset TOTP |

- **Tokens**:
  - challenge token: 5-minute JWT;
  - access token: 15-minute JWT carrying `role`, held in memory by the web app;
  - refresh cookie: `HttpOnly; Secure; SameSite=Strict; Path=$REFRESH_COOKIE_PATH`.
- **Cookie path A (custom domain)**: the browser calls `https://api.runns.kopkad.ng` with CORS and credentials. This works because web and API share the site `kopkad.ng`.
- **Cookie path B (Vercel rewrite, default)**: the browser calls `/api/...` on `runns.kopkad.ng`; Vercel proxies to the Koyeb URL. The cookie is first-party on the web host. No CORS is needed.
- **Webhooks and the keep-awake ping** always use `API_PUBLIC_URL` directly.
- **Argon2 at 0.1 vCPU**: argon2id with `memory_cost=19 MiB, time_cost=2, parallelism=1` (OWASP minimum). The library default (64 MiB, t=3, p=4) would take seconds and 64 MB per login on this instance. The parameters are stored in the hash, so they can be raised on a VPS with rehash-on-login.
- Login responses are identical for a wrong email and a wrong password. Lockout applies after `LOGIN_MAX_FAILURES`.
- Every admin write and every sign-in success, failure and logout is written to `audit_log`.
- Errors are RFC 9457 problem+json throughout (422 reshaped).

### 3.5 Jobs and periodic tasks (procrastinate, Postgres only)

**Worker**: started from the FastAPI lifespan (`JOBS_MODE=inprocess`) and cancelled gracefully on shutdown. `python -m app.jobs.worker` runs the same app in `external` mode later.

**Tasks**:

| Task | When | What |
| --- | --- | --- |
| `heartbeat` | every minute | No-op proving jobs execute; `/readyz` reads its last success. It also keeps Supabase active |
| `nightly_backup` | 01:00 UTC (02:00 Lagos) | §3.6. `/readyz` reads its last success |
| `daily_maintenance` | 04:00 UTC | Logs `pg_database_size()` (warns above `DB_SIZE_WARN_MB`), then deletes finished procrastinate jobs older than 7 days. Later phases add their pruning (webhook payloads, rider positions) here |

**Missed runs**: if the instance restarts across the scheduled minute, procrastinate's periodic deferrer still defers a run that is up to 10 minutes late (`max_delay`). A longer outage skips that night, and `/readyz` then shows `backup_stale`.

**`defer_in_tx(session, task, **kwargs)`**: defers through procrastinate's defer SQL function on the caller's SQLAlchemy connection, so a webhook's job commits or rolls back with its payload row (rule 4). procrastinate is pinned to a major version.

### 3.6 Backup and restore (no temp files)

`app.ops.backup.run()` runs in a worker thread (`asyncio.to_thread`) so the event loop stays free:

1. Spawn `nice -n 10 pg_dump --format=custom --no-owner --no-privileges --schema=public $JOBS_DATABASE_URL`, piped into `nice -n 10 gzip -6`. procrastinate's tables live in `public`.
2. Call `boto3 upload_fileobj(gzip.stdout, bucket, "backups/runns-YYYYMMDD-HHMMSS.dump.gz")` with `TransferConfig(multipart_chunksize=8 MB, max_concurrency=1, use_threads=False)`. Peak buffer is about 8–16 MB and nothing touches the 2 GB disk.
3. A wrapper around the stream checks the `pg_dump` and `gzip` exit codes at EOF and raises if either failed. The multipart upload then aborts instead of completing a truncated object, and the job is marked failed and logged.
4. On success, delete objects under `backups/` older than `BACKUP_RETENTION_DAYS` (14), and log size and duration.

Manual runs and restore drills:

- **`scripts/backup_to_r2.sh`** calls `python -m app.cli backup`, the same code path. It runs locally or in a one-off container.
- **`scripts/restore_from_r2.sh [object] --target-url URL --yes`** downloads the object (latest by default), gunzips it and runs `pg_restore --clean --if-exists --no-owner --no-privileges` into the target. It refuses to run without `--yes`, and warns loudly if the target is the configured production URL. Restoring to a local or scratch database is the documented drill.
- **`pg_dump` client version**: the api image installs the PGDG client matching Supabase's major version, or newer (≥ server is required).

### 3.7 Seed (`make seed` → `python -m app.cli seed`, idempotent)

**Settings** (written only if missing):

| Key | Value |
| --- | --- |
| `pricing.target_margin_kobo` | 20000 |
| `pricing.service_fee_rounding_kobo` | 1000 (nearest ₦10, half up) |
| `pricing.commission_bp` | 1500 |
| `pricing.customer_messages_per_order` | 6 |
| `pricing.message_cost_kobo` | 1400 |
| `pricing.include_message_cost_in_free_tier` | true |
| `pricing.ai_cost_kobo` | 3000 |
| `pricing.payout_share_kobo` | 1000 |
| `orders.min_basket_kobo` | 500000 |
| `escrow.tranche_cap_kobo` | `{T0: 1000000, T1: 2500000, T2: 6000000}` |
| `escrow.dispatch_cap_multiplier` | 2 |

**Fee rules** (version 1):

| Code | Rule |
| --- | --- |
| `collection_fee` | 100 bp, cap 30000 (DVA 1%, max ₦300) |
| `transfer_fee` | **Paystack tiered**: ≤ 500000 → 1000 (₦10); 500001–5000000 → 2500 (₦25); > 5000000 → 5000 (₦50) |
| `stamp_duty` | 5000 when the transfer is ≥ 1000000 (₦50 at ₦10,000+) |
| `shopping_fee` | Items 1–5 → ₦1,000; 6–12 → ₦1,500; 13+ → ₦2,000 |
| `delivery_fee.bicycle` (Uyo) | 0–2 km ₦600; 2–3 km ₦800; 3–4 km ₦1,000 (approved placeholders) |
| `delivery_fee.motorbike` (Uyo) | 0–4 km ₦1,000; 4–7 km ₦1,400; 7 km+ ₦1,800 (approved placeholders) |

**Geography**: markets `itam` and `akpan-andem` with placeholder squares and `notes = "TODO: real geofence"`; zone `uyo` with a placeholder polygon, also TODO.

**Owner admin**: created from `OWNER_*` if absent. The TOTP URI and secret are printed once, and the seed writes `audit_log` (`system:seed`). `python -m app.cli admin reset-totp --email …` is the recovery path.

### 3.8 Web (`web/`, deployed on Vercel)

- **Stack**: Next.js App Router, `output: "standalone"` (kept for a later VPS), TypeScript strict, pnpm, Tailwind v4, shadcn/ui, TanStack Query, Zod, react-hook-form, `openapi-typescript` + `openapi-fetch` (base URL `NEXT_PUBLIC_API_BASE`).
- **`next.config.ts`**: adds the rewrite `/api/:path*` → `${API_PROXY_TARGET}/:path*` when `API_PROXY_TARGET` is set.
- **Routes**:
  - `(marketing)/page.tsx` → `/`, a placeholder with the 30px cream wordmark on `#075E54`;
  - `(admin)/admin/sign-in` and `(admin)/admin` (shell);
  - `(agent)/agent`, a placeholder that registers the service worker;
  - `track/[token]`, a placeholder with the 22px white header wordmark.
- **Theme tokens**: ground `#F7F6F1`, ink `#17201B`, primary `#075E54`, dark `#054D44`, bright `#25D366` (fills only), tint `#DCF8C6`, warning `#8A4300`/`#FCEBD9`, critical `#9B1C12`/`#FBE3E0`, cream `#FBF8F0`, card radius 12px.
- **Fonts**: Inter, Space Grotesk and Gluten 700 (wordmark only), via `next/font/google`.
- **`<Wordmark size color />`**: one `role="img" aria-label="Runns"` element with five `aria-hidden` letters using the BRAND.md transforms. **`<LogoTile />`**: a rounded square with a single "r" at -8deg.
- **Sign-in**: email + password, then a TOTP step. First sign-in shows a QR code (`qrcode.react`, client-side) plus the code field. The access token lives in memory; on reload the app calls `/refresh`. The guarded `(admin)` layout redirects to sign-in.
- **Empty admin shell**: sidebar from `overview.png` with the logo tile, the 24px ink wordmark and "Admin · Uyo". Nav: Overview, Live orders, Disputes, Agents & KYC, Finance, Pricing index, Growth, Settings, all disabled except Overview ("Phase 5"). Footer shows the admin and role, plus Sign out. The main area has an Overview heading and an empty state.
- **PWA**: `manifest.webmanifest` (name "Runns", theme `#075E54`, background `#F7F6F1`, icons from the logo tile, scope `/agent`) and `public/sw.js` (install/activate stub).
- **Copy guard**: `pnpm check:copy` fails on "escrow" in user-facing web source (rule 14).

### 3.9 Resource budget

**Koyeb free instance** (512 MB RAM, 0.1 vCPU, 2 GB ephemeral disk). Budget: ≤ 400 MB for the whole container.

| Part | Expected memory | How it stays small |
| --- | --- | --- |
| uvicorn + FastAPI + SQLAlchemy + procrastinate (idle) | ~140 MB | One process, no `--workers`; boto3 imported lazily (only by backup and media code) |
| Requests + jobs (normal load) | +20–40 MB | Worker concurrency 2; argon2 at 19 MiB per hash |
| `nightly_backup` (01:00) | +40–60 MB for its duration | `pg_dump` and `gzip` subprocesses + an 8 MB upload buffer, niced |
| **Expected peak** | **~250 MB** | About 150 MB of headroom under the 400 MB budget |

- **CPU**: 0.1 vCPU is the norm. The heavy moments are startup with migrations (expected 10–30 s, inside Koyeb's health-check grace period), the argon2 hash at sign-in (~0.3–0.6 s), and the nightly dump (seconds now, minutes near 400 MB; niced so requests keep priority). Measured values go in the handoff.
- **Disk**: nothing written except logs to stdout. Media uploads in later phases also stream to R2.
- **Vercel**: Next.js runs on Vercel's serverless/edge runtime, so there is no memory to budget on our side. Build minutes and bandwidth stay well inside Hobby at pilot volume. Vercel Hobby is for non-commercial use, so plan the move to Pro before public launch (founder decision; see §6, Q4 for the cost note).

**Supabase connections** (Free, session pooler): SQLAlchemy 5 + 2, procrastinate 3 + 1 listener, `pg_dump` 1, so at most 12. That is under the default session pool size of 15; verify in the dashboard.

**Staying under 500 MB**:

- **After seed**: about 15 MB (PostGIS `spatial_ref_sys` and catalogs), measured in the handoff.
- **Retention** (each rule lands in `daily_maintenance` with its table):
  - finished jobs: 7 days;
  - raw webhook payloads: 30 days;
  - WhatsApp status callbacks: update `wa_messages`, no raw rows;
  - rider breadcrumbs: sampled about every 60 s, kept 30 days;
  - media: R2 keys only.
- **Estimate at 35 orders a day**: about 60 MB a month of durable growth plus a rolling ~100 MB of 30-day data. That reaches 400 MB after roughly 4–5 months at that volume, about when the 35-orders-a-day VPS trigger fires anyway.

### 3.10 Local development

- **`docker-compose.yml`** (project `runns`):
  - `db`: PostGIS image matching Supabase's major version, `postgis/postgis:17-3.5` if the project runs 17, else `16-3.4`;
  - `minio` + `minio-init` (creates the buckets);
  - `api`: `uvicorn --reload`, source mounted, worker in-process, `BACKUP_ENABLED=false`;
  - `web`: `pnpm dev`, source mounted.
  No Redis.
- **`backend/Dockerfile`**: `python:3.12-slim-bookworm`, multi-stage with uv. The final image has the venv, the app and the PGDG `postgresql-client-<major>`, runs as non-root, and targets ≤ 250 MB. The entrypoint runs migrations when `RUN_MIGRATIONS_ON_START=true`, then uvicorn on `$PORT` (default 8000).
- **Makefile**:
  - `setup`: `uv sync`, `pnpm install`, `pre-commit install`;
  - `up` / `down`;
  - `migrate` / `seed` (in the api container);
  - `test`: pytest + web lint/tsc/Playwright;
  - `lint`: ruff, mypy --strict, eslint, tsc;
  - `types`: dump `backend/openapi.json`, then `pnpm types`.

### 3.11 Deployment

**`deploy/README.md`** gives the one-time setup in order:

1. **Supabase** project in eu-central-1. Enable PostGIS. Note the Postgres major version (it decides the local and CI image). Copy the session-pooler URI.
2. **Cloudflare R2**: buckets `runns-media` and `runns-backups` (private), plus an API token scoped to them.
3. **GitHub**: repo `ofektom/runns` (slug from the founder), `dev` as default branch, `main` protected (PR from `dev` only, CI required).
4. **Koyeb** → `deploy/koyeb/README.md`: new account/organisation for Runns; GitHub app; web service from `backend/Dockerfile`, region Frankfurt, port 8000, health check `/healthz`; env vars and secrets; autodeploy on `main`; custom domain `api.runns.kopkad.ng` only if the free plan allows it.
5. **Vercel** → `deploy/vercel/README.md`: import the repo with root `web/`; env vars (`NEXT_PUBLIC_API_BASE`, `API_PROXY_TARGET`); domain `runns.kopkad.ng`; previews for PRs; Hobby now, Pro before public launch.
6. **Cloudflare DNS**: `runns.kopkad.ng` CNAME → Vercel; `api.runns.kopkad.ng` CNAME → Koyeb if a custom domain is allowed. DNS-only (grey cloud) where the platform issues its own TLS.
7. **cron-job.org**: `GET {API_PUBLIC_URL}/healthz` every 5 minutes, 24/7, with failure email to the founder.
8. **First deploy**: push to `main` (Koyeb + Vercel build), run `make seed` against staging from a laptop with `.env.staging`, then sign in.
9. **Backup drill**: run `scripts/backup_to_r2.sh`, then `scripts/restore_from_r2.sh` into a scratch local database.
10. **VPS upgrade triggers** (database over 400 MB, API over 70% CPU for a week, or about 35 orders a day) and a pointer to `deploy/vps/README.md`.

`deploy/koyeb/koyeb.yaml` (or a `koyeb` CLI script) is added only if it works on the free plan; the README is authoritative either way.

### 3.12 GitHub

- **`ci-api.yml`**: uv, ruff, mypy --strict, pytest with a PostGIS service (same major as Supabase), the `openapi.json` drift check, and `docker build` of `backend/Dockerfile` (no push).
- **`ci-web.yml`**: pnpm, eslint, tsc, `check:copy`, `next build`, and Playwright smoke (Chromium, API mocked).
- **`pr-target-check.yml`**: a PR into `main` must come from `dev`.
- **`deploy.yml`**: post-deploy check only. On push to `main` it polls `{API_PUBLIC_URL}/healthz` until `version` equals the pushed SHA (timeout 10 min), then checks that the Vercel production URL returns 200.
- **Docs**: `README.md` (what Runns is, quick start), `CONTRIBUTING.md` (branches, conventional commits, spec → approval → build → handoff).

### State machine / flows
None in Phase 1.

### WhatsApp messages
None. Customer messages per order after this phase: 0 (budget 6).

### Money and ledger impact
None. Rates are stored in kobo/basis points for later phases.

### Screens
- `overview.png`: sidebar only, with the "runns" wordmark and "r" tile per BRAND.md.
- The sign-in screen has no wireframe. It will be a centred card on ground with the tile and wordmark, flagged in the handoff.

### Dependencies

**Backend runtime**

| Package | Why |
| --- | --- |
| fastapi | API framework |
| uvicorn[standard] | ASGI server |
| pydantic-settings | Settings from env (rule 9) |
| email-validator | `EmailStr` for admin emails |
| sqlalchemy[asyncio] | ORM / Core, async |
| asyncpg | Async Postgres driver for SQLAlchemy |
| psycopg[binary] | procrastinate's driver (LISTEN/NOTIFY) |
| alembic | Migrations |
| geoalchemy2 | PostGIS columns |
| procrastinate | Postgres job queue, periodic tasks, retries |
| httpx | Outbound HTTP; test client |
| structlog | JSON logs with request ids |
| argon2-cffi | Password hashing |
| pyotp | TOTP |
| pyjwt | Tokens |
| cryptography | Fernet column encryption |
| python-multipart | Form/upload parsing |
| boto3 | R2 via the S3 API (backups now, media later) |
| orjson | Fast JSON |
| uuid-utils | UUIDv7 (approved) |

`sse-starlette` is removed in v2.

**Backend dev**: pytest, pytest-asyncio, respx, ruff, mypy, pre-commit, boto3-stubs[s3].

**Web**:

| Package | Why |
| --- | --- |
| next, react, react-dom, typescript | App |
| tailwindcss, @tailwindcss/postcss | Styling |
| shadcn/ui (CLI) + class-variance-authority, clsx, tailwind-merge, lucide-react, radix-ui, tw-animate-css | Component kit |
| input-otp | 6-digit TOTP field |
| @tanstack/react-query | Server state |
| zod, react-hook-form, @hookform/resolvers | Forms |
| openapi-typescript | API types from OpenAPI |
| openapi-fetch | Typed client (approved) |
| qrcode.react | TOTP enrolment QR (approved) |
| @playwright/test | Smoke tests |
| eslint, eslint-config-next | Lint |

## 4. Acceptance criteria

- [ ] `make setup && make up` on a clean machine brings up db, minio, api (with worker) and web; `make migrate && make seed` succeeds.
- [ ] `/healthz` returns 200 with the version. `/readyz`:
  - returns 200 once a heartbeat has run;
  - returns 503 with the DB down or a stale heartbeat;
  - reports `last_backup_at`, with a `backup_stale` warning that does not fail the check.
- [ ] Owner signs in with email, password and TOTP and sees the shell with the 24px "runns" wordmark. Reload keeps the session; sign-out works. This works in both cookie modes: the local default is direct; rewrite mode is exercised in Playwright via `API_PROXY_TARGET`.
- [ ] A new admin enrols TOTP via QR at first sign-in; a non-owner gets 403 on `/v1/admin/users`.
- [ ] Admin writes and sign-in events create `audit_log` rows; `audit_log` rejects UPDATE/DELETE.
- [ ] `make seed` twice gives the same row counts and keeps edited settings. Fee rules include the tiered transfer fee.
- [ ] Alembic up → down → up succeeds.
- [ ] `defer_in_tx` job runs after commit and not after rollback.
- [ ] `nightly_backup` streams a gzip'd custom dump to MinIO/R2 with no file written locally. A failing `pg_dump` aborts the upload (no object left) and fails the job. Objects older than the retention window are pruned.
- [ ] `make lint` clean; `make test` green; CI green on the PR, including the `backend/Dockerfile` build.
- [ ] Wordmark is one accessible element named "Runns" on admin, marketing and tracking placeholders; `check:copy` passes.
- [ ] **Staging on Koyeb**: `/healthz` and `/readyz` green against Supabase. The web app on Vercel serves sign-in, and the owner can sign in.
- [ ] `nightly_backup` (triggered once by hand) produces an object in R2, and `restore_from_r2.sh` restores it into a scratch database.
- [ ] The handoff records:
  - the API's measured memory and CPU on Koyeb;
  - the backup duration;
  - the DB size after seed;
  - the cookie path used (custom domain or Vercel rewrite).

## 5. Test plan

**Backend** (pytest, real PostGIS, no network; S3 via respx or MinIO in the integration tier):

- health: healthz; readyz ok, DB down, stale heartbeat, stale backup (warning only);
- auth:
  - password right/wrong/locked;
  - TOTP right/wrong/replayed/±1;
  - enrolment;
  - refresh rotation; revocation after logout;
  - cookie flags and the configurable path;
  - roles;
  - argon2 parameters;
- audit rows and the append-only trigger;
- problem+json shapes for 401/403/404/422/500;
- config: missing required env fails clearly;
- seed idempotency and settings preservation; the tiered transfer fee rule validates;
- migrations up/down/up;
- procrastinate round-trip (commit and rollback);
- backup:
  - streams to the bucket with no temp file (asserted by running with a read-only temp dir);
  - a failing `pg_dump` aborts the multipart upload;
  - retention pruning;
- `daily_maintenance` deletes old finished jobs and logs the size.

**Web**: Playwright smoke covers:

- placeholders render the wordmark (accessible name "Runns");
- sign-in → TOTP → shell with a mocked API;
- enrolment QR when `next = "enrol"`;
- manifest served.

**Manual**:

- `make up` on a clean clone;
- Koyeb deploy, `/readyz`, and memory/CPU from Koyeb metrics;
- Vercel sign-in against staging;
- backup by hand + restore drill;
- cron-job.org ping history.

## 6. Risks and open questions

Each has the default used if nobody answers.

1. **Koyeb custom domain on the free plan.** Koyeb's pricing FAQ says custom domains are not on the free Hobby plan, though older Koyeb posts say they are.
   - *Default:* **Vercel rewrite** (cookie path B). The API is reached at its `*.koyeb.app` URL for webhooks and the ping, and the web app reaches it at `/api`.
   - I confirm at account setup and switch to path A if a custom domain is allowed. The handoff states which path was used.
2. **Rewrite-mode side effects.**
   - Vercel adds a hop: about 20–50 ms on admin calls (none on webhooks).
   - The client IP arrives via `X-Forwarded-For` through two proxies, so `TRUSTED_PROXY_HOPS` must be right for lockout and audit.
   - *Default:* `2` in rewrite mode, verified on staging by logging the observed chain once.
3. **Build version on Koyeb.** `/healthz` must return the deployed SHA for `deploy.yml`.
   - *Default:* read Koyeb's git SHA env var if the platform exposes one at runtime; otherwise pass it as a Docker build arg from Koyeb's build settings.
   - If neither works on the free plan, `deploy.yml` falls back to waiting until `/healthz` is green and the uptime is under 10 minutes, and I note it in the handoff.
4. **Vercel Pro cost.** The design's fixed costs assume hosting ₦0. Vercel Pro (per-seat monthly fee) before public launch adds a small fixed cost to the ₦210,000 base.
   - *Default:* no change in Phase 1; flagged for claude.ai to fold into section 2.
5. **Pilot on Vercel Hobby.** Hobby is for non-commercial use, and the December concierge pilot takes payments (manually, not through this app).
   - *Default:* founder's decision stands (Hobby for build and pilot); noted only.
6. **Free instance limits.** Koyeb allows one free instance per organisation, git deployments only, and scale-to-zero after 1 hour idle.
   - cron-job.org every 5 minutes prevents the sleep; a missed ping window still self-heals on the next ping.
   - **Cold start**: if the instance ever sleeps, webhooks are retried by Meta and Paystack, so nothing is lost, only delayed.
7. **Postgres major version.** This waits on the Supabase project.
   - *Default:* use `postgis/postgis:17-3.5` locally and in CI, plus the `postgresql-client-17` image, if Supabase runs 17. Otherwise use the 16 images.
   - The build starts with whatever the founder reports. If nothing has been reported, I start on 17, since new Supabase projects are on 17, and adjust if needed.
8. **procrastinate internals.** `defer_in_tx` uses procrastinate's defer SQL function, and `/readyz` reads its job tables.
   - *Default:* pin the major version; tests catch drift on upgrade.
9. **Periodic run missed across a restart** (deploy at 01:00).
   - *Default:* `max_delay` of 10 minutes, then `backup_stale` on `/readyz`; deploys are rare at 01:00 UTC.
10. **GitHub repo slug.**
    - *Default:* `ofektom/runns`, once the founder sends it.

## 7. Estimate

About 3 working days of build, in this order:

1. Backend core.
2. Migration, models, seed.
3. Auth + audit.
4. procrastinate, `defer_in_tx`, periodic tasks, streaming backup.
5. Dockerfile, compose, Makefile.
6. Web: theme, wordmark, sign-in, shell, PWA, rewrite.
7. Playwright.
8. CI workflows.
9. Deploy READMEs.
10. Staging on Koyeb + Vercel with the founder's accounts; measurements; backup drill; handoff.

Small conventional commits on `feat/phase-1-foundation`, PR into `dev`.
