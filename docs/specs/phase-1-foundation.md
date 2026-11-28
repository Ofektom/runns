# Phase 1 spec · Foundation

Status: Draft, awaiting founder approval
Phase prompt: 2026-11-28 (self-contained version, recorded in `prompts/phase-1-foundation.md`)

**Revisions against the prompt:** none. No earlier spec or code existed. The folder was not a git repository, so `main`, `dev` and `feat/phase-1-foundation` were created locally (starter kit as the first commit). The Step 0 docs commit (`docs: free-tier hosting, Runns rename, brand wordmark`) is already on `feat/phase-1-foundation`.

## 1. Goal

Stand up the Runns repository so every later phase only adds domain code. That means:

- a FastAPI API with an in-process Postgres job worker;
- a Next.js web app with working admin sign-in (email, password, TOTP) and an empty admin shell showing the new wordmark;
- a local Docker stack, CI/CD, nightly backups to R2, and a staging deployment on the free tiers (Northflank Sandbox + Supabase Free + Cloudflare R2).

It works when the PHASES.md "done when" holds: `make setup && make up` works on a clean machine, CI is green on the PR, staging `/healthz` answers against Supabase, an owner admin signs in with TOTP, and `make seed` loads settings, fee rules, markets and zones.

## 2. Scope

In scope:
- `backend/`: app factory, config, DB, logging, errors, health, procrastinate worker, first migration, admin auth with roles and audit log, seed, CLI.
- `web/`: Next.js app with route groups, theme tokens, `<Wordmark />` and `<LogoTile />`, admin sign-in, empty admin shell, PWA manifest and service-worker stub.
- Local: `docker-compose.yml` (PostGIS, MinIO, api with worker, web), Dockerfiles, Makefile, `.env.example`, pre-commit.
- Deploy: `deploy/northflank/` (definitions + README), `deploy/README.md`, `deploy/vps/README.md`, `scripts/backup_to_r2.sh`, `scripts/restore_from_r2.sh`, `scripts/keepalive.sh`.
- GitHub: `ci-api`, `ci-web`, `docker-publish`, `pr-target-check`, `deploy` workflows; `README.md`, `CONTRIBUTING.md`, `.gitignore`.

Out of scope (deferred):
- WhatsApp, parsing, catalog price index, pricing engine, orders, payments, ledger, escrow, agents, dispatch, tracking, disputes, growth. These come in Phases 2–5.
- Any admin screen beyond sign-in and the empty shell. This includes a settings editor: settings are seeded and read, not edited in the UI.
- Reconciliation in the nightly cron (no ledger yet). Phase 3 adds that step to the same job.
- Sentry/OpenTelemetry (Phase 5).
- The map library (Phase 4).

## 3. Design

### 3.1 Backend layout (Phase 1 parts only)

```
backend/
  pyproject.toml, uv.lock, alembic.ini, Dockerfile, .env.example
  app/
    main.py            create_app(): middleware, routers, lifespan (DB engine, job worker)
    cli.py             python -m app.cli seed | admin reset-totp | cleanup | db-size | r2 put/get/prune
    core/
      config.py        Settings (pydantic-settings); every value from env
      db.py            async engine + session factory (asyncpg), sized for Supabase Free
      ids.py           uuid7()
      logging.py       structlog JSON, request-id contextvar, masking helpers (phone/email last 4)
      errors.py        RFC 9457 problem+json handlers
      security.py      argon2 hashing, JWT encode/decode, Fernet field encryption
      health.py        /healthz, /readyz
    auth/              admin login, TOTP enrolment/verification, refresh, logout, deps (current_admin, require_roles)
    admin/             admin users router, audit_log writer, models (AdminUser, AuditLog)
    catalog/           models only: Market, Zone, Setting, FeeRule + seed data
    jobs/
      app.py           procrastinate App (PsycopgConnector), mode switch
      tasks.py         heartbeat (every minute), db_size_check (hourly)
      defer.py         defer_in_tx(session, task, **args): defers inside the caller's SQLAlchemy transaction
      worker.py        python -m app.jobs.worker (separate-process mode, for a VPS later)
  migrations/          Alembic (async env), 0001_foundation
  tests/
```

Empty packages for the later domains (`channels/`, `orders/`, …) are **not** created now; each phase adds its own.

### 3.2 Configuration (env, all in `.env.example` with comments)

| Var | Default (dev) | Purpose |
| --- | --- | --- |
| `APP_ENV` | `dev` | `dev` / `test` / `staging` / `production` |
| `GIT_SHA` | `dev` | Build version, returned by `/healthz` so deploys can wait for the new version |
| `DATABASE_URL` | `postgresql+asyncpg://runns:runns@db:5432/runns` | SQLAlchemy (asyncpg) |
| `JOBS_DATABASE_URL` | same DB, `postgresql://…` | procrastinate (psycopg). Must be a direct or **session-mode** connection |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `5` / `2` | SQLAlchemy pool |
| `JOBS_POOL_MAX` | `3` | procrastinate psycopg pool (plus 1 LISTEN connection) |
| `JOBS_MODE` | `inprocess` | `inprocess` (lifespan starts the worker), `external` (run `app.jobs.worker` separately), `off` (tests) |
| `JOBS_CONCURRENCY` | `2` | Worker concurrency |
| `JOBS_HEARTBEAT_MAX_AGE_SECONDS` | `180` | `/readyz` fails if no heartbeat job succeeded within this |
| `RUN_MIGRATIONS_ON_START` | `false` (dev), `true` (Northflank) | api entrypoint runs `alembic upgrade head` under an advisory lock |
| `WEB_ORIGIN` | `http://localhost:3000` | CORS allow-origin (credentials on) |
| `RUNNS_WEB_DOMAIN` / `RUNNS_API_DOMAIN` | `runns.kopkad.ng` / `api.runns.kopkad.ng` | Production hosts |
| `JWT_SECRET` | dev value | HS256 signing key |
| `ACCESS_TOKEN_TTL_SECONDS` / `REFRESH_TOKEN_TTL_SECONDS` | `900` / `604800` | 15 min / 7 days |
| `FIELD_ENCRYPTION_KEYS` | dev key | Comma-separated Fernet keys (first encrypts, all decrypt: rotation) |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_SECONDS` | `5` / `900` | Admin lockout (security, not business) |
| `OWNER_EMAIL` / `OWNER_PASSWORD` / `OWNER_NAME` | – | Used by `make seed` to create the owner admin |
| `S3_ENDPOINT_URL` / `S3_BUCKET_MEDIA` / `S3_BUCKET_BACKUPS` / `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` / `S3_REGION` | MinIO in dev, R2 in prod | Object storage (R2 via the S3 API) |
| `BACKUP_RETENTION_DAYS` | `14` | Backup pruning |
| `DB_SIZE_WARN_MB` | `400` | `db_size_check` logs a warning above this (VPS trigger) |
| `LOG_LEVEL` | `INFO` | |

Infrastructure and security knobs live in env. **Business numbers live in `settings`/`fee_rules`** (rule 13).

### 3.3 Data model (migration `0001_foundation`)

All ids are UUIDv7 (generated in the app). Timestamps are `timestamptz` in UTC. Money is `BIGINT` kobo, percentages are integer basis points.

- **`admin_users`**: `id`, `email` (unique on `lower(email)`), `name`, `password_hash` (argon2id), `role` (enum: owner, ops, finance, support, marketing), `totp_secret_enc` (Fernet), `totp_enabled_at`, `totp_last_step` (blocks code replay), `session_version` (int, in every refresh token; incrementing it revokes all sessions), `is_active`, `failed_logins`, `locked_until`, `last_login_at`, `created_at`, `updated_at`.
- **`audit_log`**: `id`, `actor_admin_id` (null for system), `actor_label` (`system:seed`, `system:cli`), `action`, `entity_type`, `entity_id`, `before` JSONB, `after` JSONB (secrets stripped), `ip`, `user_agent`, `request_id`, `created_at`. A trigger rejects UPDATE and DELETE (append-only).
- **`settings`**: `key` (PK), `value` JSONB, `description`, `updated_at`, `updated_by`.
- **`fee_rules`**: `id`, `code`, `version`, `zone_id` (nullable FK = all zones), `rule` JSONB (validated per code by a Pydantic model), `effective_from`, `effective_to` (nullable), `created_by`, `created_at`. Unique `(code, zone_id, version)`. Versioned with effective dates, as in system design §6.
- **`markets`**: `id`, `slug` (unique), `name`, `geofence` `geometry(Polygon, 4326)` + GiST index, `opening_hours` JSONB, `is_active`, `notes`, timestamps.
- **`zones`**: `id`, `slug`, `name`, `area` `geometry(MultiPolygon, 4326)` + GiST index, `is_active`, timestamps.
- **procrastinate's schema**: applied from the pinned procrastinate version's schema SQL inside the same migration; downgrade drops it. Future procrastinate upgrades add their migration SQL as new Alembic revisions.
- `CREATE EXTENSION IF NOT EXISTS postgis`. This is a no-op on Supabase, where PostGIS is enabled from the dashboard into the `extensions` schema, already on the default search path. Downgrade does not drop the extension.

### 3.4 API

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/healthz` | public | Process up; returns `{status, version}` |
| GET | `/readyz` | public | DB `select 1` + a heartbeat job succeeded within the max age (skipped when `JOBS_MODE=off`); 503 problem+json otherwise |
| POST | `/v1/admin/auth/login` | public | Email + password → `{challenge_token, next: "totp" \| "enrol", otpauth_uri?}`. `enrol` only when TOTP is not yet enabled |
| POST | `/v1/admin/auth/totp` | challenge token | Verify the 6-digit code (±1 step, no replay); the first success enables TOTP. Returns the access token in the body and sets the refresh cookie |
| POST | `/v1/admin/auth/refresh` | refresh cookie + `X-Requested-With` | Rotates the refresh cookie and returns a new access token |
| POST | `/v1/admin/auth/logout` | admin | Bumps `session_version` and clears the cookie |
| GET | `/v1/admin/me` | any admin role | Current admin |
| GET | `/v1/admin/users` | owner | List admins (cursor pagination) |
| POST | `/v1/admin/users` | owner | Create an admin (email, name, role, initial password). They enrol TOTP at first sign-in |
| PATCH | `/v1/admin/users/{id}` | owner | Change role, deactivate, reset TOTP |

Auth details:

- The challenge token is a 5-minute JWT with purpose `totp`. The access token is a 15-minute JWT that carries `role`; it is not stored by the web app beyond memory.
- The refresh cookie is `HttpOnly; Secure; SameSite=Strict; Path=/v1/admin/auth`. Web and API share the site `kopkad.ng`, so Strict works.
- Login responses are identical for a wrong email and a wrong password. Lockout applies after `LOGIN_MAX_FAILURES`.
- Audit log: every admin write (user create/update, TOTP enrol/reset) and every sign-in success, failure and logout is written to `audit_log`.

Errors are RFC 9457 problem+json throughout, including 422 validation errors, which are reshaped from FastAPI's default.

### 3.5 Jobs (procrastinate, Postgres only)

- **In-process mode.** The FastAPI lifespan opens the procrastinate app and starts `run_worker_async()` as a background task; it is cancelled gracefully on shutdown. With `JOBS_MODE=external` the same app runs from `python -m app.jobs.worker` (VPS later).
- **Tasks:**
  - `heartbeat`: periodic, every minute. A no-op that proves the worker is executing jobs; `/readyz` reads its last success.
  - `db_size_check`: periodic, hourly. Logs `pg_database_size()` and warns above `DB_SIZE_WARN_MB`.
- **`defer_in_tx(session, task, **kwargs)`**: defers a job using procrastinate's defer SQL function on the caller's SQLAlchemy connection, so the job commits or rolls back with the business write (rule 4). procrastinate's own connector stays psycopg for the worker and LISTEN/NOTIFY.
- **Pruning.** `python -m app.cli cleanup` deletes finished jobs older than 7 days. It is run by the daily cron and is the place later phases add their pruning (webhook payloads, rider positions).

### 3.6 Seed (`make seed` → `python -m app.cli seed`, idempotent)

**Settings**: keys are written only if missing, so admin changes are never overwritten. Every value is from system design §2 and the PRD fee section.

| Key | Value |
| --- | --- |
| `pricing.target_margin_kobo` | 20000 (₦200) |
| `pricing.service_fee_rounding_kobo` | 1000 (₦10) |
| `pricing.commission_bp` | 1500 (15% of shopping + delivery fees) |
| `pricing.customer_messages_per_order` | 6 |
| `pricing.message_cost_kobo` | 1400 (₦14) |
| `pricing.include_message_cost_in_free_tier` | true |
| `pricing.ai_cost_kobo` | 3000 (₦30) |
| `pricing.payout_share_kobo` | 1000 (₦10) |
| `orders.min_basket_kobo` | 500000 (₦5,000) |
| `escrow.tranche_cap_kobo` | `{T0: 1000000, T1: 2500000, T2: 6000000}` |
| `escrow.dispatch_cap_multiplier` | 2 |

**Fee rules**: version 1, effective at seed time.

| Code | Rule |
| --- | --- |
| `collection_fee` | DVA: 100 bp, cap 30000 (1%, max ₦300) |
| `transfer_fee` | Flat 2500 (₦25) per tranche, as the design prices it |
| `stamp_duty` | 5000 (₦50) when the transfer is ≥ 1000000 (₦10,000) |
| `shopping_fee` | Item-count bands: 1–5 → ₦1,000; 6–12 → ₦1,500; 13+ → ₦2,000 (PRD §5) |
| `delivery_fee.bicycle` (Uyo zone) | Distance bands: 0–2 km ₦600; 2–3 km ₦800; 3–4 km ₦1,000 |
| `delivery_fee.motorbike` (Uyo zone) | Distance bands: 0–4 km ₦1,000; 4–7 km ₦1,400; 7 km+ ₦1,800 |

The delivery fee ranges are from the PRD. The distance cut-offs are my placeholders (see §6). These bands reproduce all three sample baskets in §2: ₦1,700, ₦2,300 and ₦3,500 of shopping + delivery fees.

**Geography**:

- Markets `itam` (Itam Market) and `akpan-andem` (Akpan Andem Market), each with a small placeholder square around an approximate centre and `notes = "TODO: real geofence"`.
- One zone, `uyo`, with a placeholder Uyo-metro polygon, also marked TODO.

**Owner admin**: created from `OWNER_*` if no admin with that email exists. Seed prints the `otpauth://` URI and the secret **once**, at creation, and writes `audit_log` (`system:seed`). `python -m app.cli admin reset-totp --email …` is the recovery path.

### 3.7 Web (`web/`)

- **Stack**: Next.js (App Router, `output: "standalone"`), TypeScript strict, pnpm, Tailwind (v4), shadcn/ui, TanStack Query, Zod, react-hook-form, `openapi-typescript` + `openapi-fetch`.
- **Routes**:
  - `(marketing)/page.tsx` → `/`, a placeholder with the 30px wordmark on `#075E54`.
  - `(admin)/admin/sign-in` and `(admin)/admin` (shell).
  - `(agent)/agent`, a placeholder that registers the service worker.
  - `track/[token]`, a placeholder with the 22px header wordmark.
  - `app/healthz/route.ts` for the Northflank health check.
- **Theme tokens**: ground `#F7F6F1`, ink `#17201B`, primary `#075E54`, dark `#054D44`, bright `#25D366` (fills only), tint `#DCF8C6`, warning `#8A4300`/`#FCEBD9`, critical `#9B1C12`/`#FBE3E0`, cream `#FBF8F0`, card radius 12px. These are CSS variables mapped into Tailwind and shadcn.
- **Fonts**: Inter (body), Space Grotesk (headings, numbers) and Gluten 700 (wordmark only), all via `next/font/google`.
- **`<Wordmark size color />`**: one `span role="img" aria-label="Runns"`, with five `aria-hidden` letter spans using the BRAND.md transforms. **`<LogoTile />`**: a rounded square with a single "r" rotated -8deg.
- **Sign-in**: email + password, then a TOTP step. First sign-in shows a QR code (rendered client-side from the `otpauth` URI) plus the code field. The access token lives in memory; on reload the app calls `/refresh`. Guarded `(admin)` layout redirects to sign-in.
- **Empty admin shell**: sidebar as in `overview.png`:
  - logo tile, 24px ink wordmark, "Admin · Uyo";
  - nav items Overview, Live orders, Disputes, Agents & KYC, Finance, Pricing index, Growth, Settings (disabled except Overview, with a "Phase 5" hint);
  - footer with the signed-in admin and role, plus Sign out;
  - main area: an "Overview" heading and an empty state.
- **PWA**: `manifest.webmanifest` (name "Runns", short_name "Runns", theme `#075E54`, background `#F7F6F1`, icons generated from the logo tile, scope `/agent`) and `public/sw.js`, a stub that only installs and activates.
- **Copy guard**: `pnpm check:copy` fails if "escrow" appears in user-facing web source (rule 14). It runs in `ci-web`.

### 3.8 Local development

- **`docker-compose.yml`**, project name `runns`:
  - `db`: `postgis/postgis:16-3.4`, healthcheck, volume;
  - `minio` + a one-shot `minio-init` that creates the buckets;
  - `api`: uvicorn `--reload`, source mounted, worker in-process;
  - `web`: `pnpm dev`, source mounted.
  No Redis.
- **Dockerfiles**:
  - api: `python:3.12-slim-bookworm`, multi-stage with uv. The final image has only the venv, the app and `postgresql-client-17` from PGDG (needed by the backup cron), and runs as a non-root user.
  - web: `node:22-alpine`, multi-stage, standalone output only.
  Target sizes: api ≤ 250 MB, web ≤ 200 MB.
- **Makefile** targets:
  - `setup`: `uv sync`, `pnpm install`, `pre-commit install`;
  - `up` / `down`;
  - `migrate`, `seed` (both run in the api container);
  - `test`: backend pytest against the compose DB + web lint/tsc/Playwright;
  - `lint`: ruff, mypy --strict, eslint, tsc;
  - `types`: dump `backend/openapi.json`, then `pnpm types`.

### 3.9 Deployment (free tiers)

- **Northflank project `runns`** (one region, co-located with Supabase):
  - service **`api`** (image `ghcr.io/ofektom/runns-api`, port 8000, health check `/healthz`, readiness `/readyz`, `RUN_MIGRATIONS_ON_START=true`, 1 instance);
  - service **`web`** (image `ghcr.io/ofektom/runns-web`, port 3000, health check `/healthz`);
  - job **`nightly-backup`** at 01:00 UTC, which is 02:00 Lagos (api image, runs `scripts/backup_to_r2.sh`; Phase 3 appends reconciliation);
  - job **`daily-maintenance`** at 04:00 UTC (api image, runs `scripts/keepalive.sh`: a light query, a DB size log, then `app.cli cleanup`).
  - Secrets are in a Northflank secret group shared by all four.
- **`deploy/northflank/`**: a Northflank template (JSON, config-as-code) if the Sandbox accepts templates; otherwise a precise click-by-click README. Both list the env vars per service.
- **Supabase**: both the api and the cron jobs use the **session-mode pooler** (port 5432 on `*.pooler.supabase.com`). It works over IPv4 and supports LISTEN/NOTIFY; the direct host is IPv6-only on Free.
- **`backup_to_r2.sh`**: `pg_dump --format=custom --no-owner --no-privileges` (public schema + procrastinate) piped through gzip to R2 `backups/runns-YYYYMMDD-HHMM.dump.gz`. It then deletes objects older than `BACKUP_RETENTION_DAYS` (14), and exits non-zero on any failure so Northflank marks the run failed. Uploading and pruning use `python -m app.cli r2 …` (boto3 is already in the image, so no aws-cli is needed).
- **`restore_from_r2.sh [object]`**: takes the latest object by default, needs `--yes`, and runs `pg_restore --clean --if-exists --no-owner` into `$DATABASE_URL`.
- **`deploy/README.md`**: one-time setup in order:
  1. Supabase project + enable PostGIS;
  2. R2 buckets + keys;
  3. GHCR pull credential;
  4. Northflank project, secret group, services, jobs;
  5. Cloudflare DNS (CNAMEs to Northflank, TLS);
  6. first deploy and `make seed` against staging;
  7. restoring a backup;
  8. VPS upgrade triggers.
  `deploy/vps/README.md` is a placeholder outline for later.

### 3.10 GitHub

- **`ci-api.yml`**: uv, ruff, mypy --strict, pytest with a `postgis/postgis:16-3.4` service. It also checks that the committed `openapi.json` matches the app.
- **`ci-web.yml`**: pnpm, eslint, tsc, `check:copy`, build, and Playwright smoke (Chromium) with API calls mocked by route interception.
- **`docker-publish.yml`**: on push to `main` (and `workflow_dispatch`, for the staging build from this branch). Builds and pushes `runns-api` and `runns-web` with `latest` and `sha-<short>` tags, with `GIT_SHA` baked in.
- **`pr-target-check.yml`**: fails any PR into `main` whose head is not `dev`.
- **`deploy.yml`**: runs on successful completion of `docker-publish` on `main` (and `workflow_dispatch` with a tag). It calls the Northflank API to set both services to `sha-<short>`, then polls `https://api…/healthz` and `https://…/healthz` until `version` equals the new SHA (timeout 10 min).
- **Docs**: `README.md` (what Runns is, quick start), `CONTRIBUTING.md` (branches, conventional commits, spec → approval → build → handoff).

### State machine / flows
None (no orders in Phase 1).

### WhatsApp messages
None. Customer messages per order after this phase: 0 (budget 6).

### Money and ledger impact
None. Phase 1 only stores rates in kobo/basis points for later phases.

### Screens
- `overview.png`: sidebar only. The wireframe shows "Runs" with an "R" tile; per BRAND.md this becomes the "runns" wordmark and an "r" tile.
- No wireframe exists for the sign-in screen. I'll build a simple centred card on ground `#F7F6F1` with the logo tile and wordmark, and flag it in the handoff.

### Dependencies

**Backend runtime**

| Package | Why |
| --- | --- |
| fastapi | API framework |
| uvicorn[standard] | ASGI server (uvloop, httptools) |
| pydantic-settings | Settings from env (rule 9) |
| email-validator | `EmailStr` for admin emails |
| sqlalchemy[asyncio] | ORM / Core, async |
| asyncpg | Async Postgres driver for SQLAlchemy |
| psycopg[binary] | procrastinate's driver (async, LISTEN/NOTIFY) |
| alembic | Migrations |
| geoalchemy2 | PostGIS geometry columns for markets/zones (later rider presence) |
| procrastinate | Postgres job queue, periodic tasks, retries (replaces arq/Redis) |
| httpx | Outbound HTTP (Meta, Paystack, Northflank later); test client |
| structlog | JSON logs with request ids |
| argon2-cffi | Password hashing |
| pyotp | TOTP |
| pyjwt | Access/refresh/challenge tokens |
| cryptography | Fernet column encryption (TOTP secret now; NIN/bank later) |
| python-multipart | Form and upload parsing (photos, voice notes later) |
| boto3 | R2 via the S3 API (media later, backups now) |
| sse-starlette | Server-Sent Events (tracking, Phase 4) |
| orjson | Fast JSON responses and log rendering |
| uuid-utils | **Added, not in the prompt.** UUIDv7 (CLAUDE.md conventions); Python 3.12 has no `uuid7()` |

**Backend dev**: pytest, pytest-asyncio, respx, ruff, mypy, pre-commit, boto3-stubs[s3], types-python-dateutil (if mypy needs it). Other packages ship their own types.

**Web**:

| Package | Why |
| --- | --- |
| next, react, react-dom, typescript | App |
| tailwindcss, @tailwindcss/postcss | Styling |
| shadcn/ui (CLI) + class-variance-authority, clsx, tailwind-merge, lucide-react, radix-ui, tw-animate-css | Component kit |
| input-otp | shadcn InputOTP for the 6-digit TOTP field |
| @tanstack/react-query | Server state |
| zod, react-hook-form, @hookform/resolvers | Forms and validation |
| openapi-typescript | Types from the backend OpenAPI schema |
| openapi-fetch | **Added.** A typed client that uses those types (tiny, no codegen runtime) |
| qrcode.react | **Added.** Renders the TOTP enrolment QR client-side, so the secret never leaves the API response |
| @playwright/test | Smoke tests |
| eslint, eslint-config-next | Lint |

### Expected memory per Northflank service

| Workload | Expected RSS | How it is kept small |
| --- | --- | --- |
| `api` (FastAPI + in-process worker) | ~140 MB idle, ~200 MB peak | One uvicorn process (no `--workers`), worker concurrency 2, boto3 imported lazily, about 10 DB connections |
| `web` (Next.js standalone) | ~90 MB idle, ~150 MB peak | Standalone server only, `NODE_OPTIONS=--max-old-space-size=160` |
| `nightly-backup` (job) | ~60 MB for a few seconds | pg_dump streaming to gzip |
| `daily-maintenance` (job) | ~80 MB for a few seconds | One short Python process |

The design target is ≤ 256 MB per service, so it fits the smallest plan. Real figures go in the handoff.

**Supabase connections** (Free, Nano):

| User | Connections |
| --- | --- |
| api SQLAlchemy | 5 + 2 overflow |
| procrastinate pool | 3 + 1 listener |
| a cron job | 1–2 |

The worst case is about 13, under the default session-pool size of 15 (verify in the dashboard; raise it to 20 if allowed).

### Staying under Supabase's 500 MB

- **Phase 1** after seed: about 15 MB, mostly PostGIS's `spatial_ref_sys` and catalogs. Measured in the handoff.
- **Rules carried forward** (rule 21), each enforced by `app.cli cleanup` in the phase that adds the table:
  - procrastinate finished jobs: 7 days;
  - raw webhook payloads: 30 days;
  - WhatsApp status callbacks: update `wa_messages` without storing raw payloads;
  - rider breadcrumbs: sampled (one row per ~60 s), 30 days;
  - media is only ever an R2 key, never a blob.
- **Estimate at 35 orders a day** (~1,050/month): about 60 KB of durable rows + indexes per order, so about 60 MB a month of durable growth plus a rolling ~100 MB of 30-day webhook data. That reaches the 400 MB VPS trigger after roughly 4–5 months at that volume, at about the same time as the 35-orders-a-day trigger.
- **Monitoring**: `db_size_check` warns hourly above 400 MB; the daily job logs the size.

## 4. Acceptance criteria

- [ ] `make setup && make up` on a clean machine (Docker, uv, pnpm via corepack) brings up db, minio, api (with worker) and web; `make migrate && make seed` succeeds.
- [ ] `/healthz` returns 200 with the version; `/readyz` returns 200 once a heartbeat job has run, and 503 if the DB is unreachable.
- [ ] Owner admin signs in at `/admin/sign-in` with email, password and TOTP and sees the empty shell with the 24px "runns" wordmark; refresh survives a page reload; sign-out works.
- [ ] A new admin created by the owner enrols TOTP via QR at first sign-in; a non-owner gets 403 on `/v1/admin/users`.
- [ ] Every admin write and sign-in event creates an `audit_log` row; `audit_log` rejects UPDATE/DELETE.
- [ ] `make seed` twice gives the same row counts and leaves edited settings untouched.
- [ ] `alembic upgrade head` → `downgrade base` → `upgrade head` succeeds.
- [ ] A job deferred with `defer_in_tx` runs when the transaction commits, and does not run when it rolls back.
- [ ] `make lint` clean (ruff, mypy --strict, eslint, tsc); `make test` green.
- [ ] Wordmark renders as one accessible element named "Runns" on admin, marketing and tracking placeholders; `check:copy` passes.
- [ ] CI green on the PR; `pr-target-check` blocks a non-dev PR into main.
- [ ] Staging on Northflank: `api` `/healthz` and `/readyz` green against Supabase; `web` serves sign-in; owner can sign in.
- [ ] `nightly-backup` run produces an object in R2; `restore_from_r2.sh` restores it into a scratch database; `daily-maintenance` runs green.
- [ ] Handoff records measured memory/CPU per service and DB size after seed.

## 5. Test plan

**Backend** (pytest, real PostGIS from compose or the CI service, no network):

- health: healthz, readyz OK, readyz with DB down, readyz with stale heartbeat;
- auth:
  - password right/wrong/locked;
  - TOTP right, wrong, replayed, ±1 window;
  - enrolment;
  - refresh rotation and revocation after logout;
  - cookie flags;
  - role checks;
- audit: rows written; append-only trigger;
- errors: problem+json shape for 401/403/404/422/500;
- config: missing required env fails clearly;
- seed idempotency and settings preservation;
- migrations up/down/up;
- procrastinate round-trip (commit and rollback) via `defer_in_tx` + `run_worker_async(wait=False)`;
- the `r2` CLI against a moto-free fake (respx on the S3 endpoint).

**Web**: Playwright smoke covers:

- marketing, agent and track placeholders render the wordmark (accessible name "Runns");
- sign-in → TOTP → shell with mocked API;
- enrolment QR shown when `next = "enrol"`;
- manifest served.

**Manual**:

- `make up` on a clean clone;
- sign-in against the real API locally;
- staging deploy, backup and restore drill;
- memory/CPU read from Northflank metrics.

## 6. Risks and open questions

Each has the default I will use if nobody answers.

1. **GitHub repo and remote.** The folder had no git repo; I created `main`, `dev` and `feat/phase-1-foundation` locally.
   - *Default:* you create `github.com/ofektom/runs` (slug kept as `runs`), set `dev` as default and protect `main`. I add the remote, push all three branches and open the PR. I can create the repo myself with `gh` if you prefer; say so.
2. **Accounts for staging (blocking for Step 3 only).** I cannot create Supabase, Cloudflare or Northflank accounts.
   - *Default:* I build and test everything locally and in CI. For the staging deploy and the measurements, you create the accounts per `deploy/README.md` and give me a Northflank API token and a Supabase connection string in a local `.env.staging` (git-ignored). Alternatively you run the two deploy commands and I read the results.
3. **Northflank Sandbox limits.** The free plan offers 2 services, 2 jobs and 1 addon, but per-instance CPU/RAM for free projects is not published. Some sources say a card is required at sign-up, and Northflank says the Sandbox is not for production.
   - *Default:* design for ≤ 256 MB per service and measure.
   - *Fallback:* Koyeb or Cloud Run, as in the hosting table.
4. **Config-as-code on the free plan.** It is unknown whether Northflank templates run on the Sandbox.
   - *Default:* commit the template and a click-by-click README; the README is authoritative if templates are not available.
5. **Region.**
   - *Default:* Northflank Europe (London if offered) and Supabase `eu-west-2` London, co-located. That is about 100 ms from Uyo, which is fine for webhooks and admin.
6. **Postgres version.** The prompt says `postgres:16` locally. New Supabase projects may run Postgres 17 (to be checked at creation).
   - *Default:* local/CI stay on PostGIS 16 as written; the image ships the `pg_dump` 17 client, which can dump 16 and 17 servers.
   - *Recommendation:* match Supabase's major version locally once known. Say yes and I'll use 17.
7. **Backup format.** The prompt says pg_dump + gzip.
   - *Default:* custom format (`-Fc`) wrapped in gzip. It restores selectively with `pg_restore`, and gzip keeps the prompt's naming. Say if you want plain SQL.
8. **Two Postgres drivers.** asyncpg (SQLAlchemy) and psycopg (procrastinate) are both installed, as the prompt lists. Using psycopg for SQLAlchemy too would drop asyncpg and save a little memory.
   - *Default:* keep both as written.
   - `defer_in_tx` relies on procrastinate's defer SQL function, so procrastinate is pinned to a major version; the round-trip test catches drift.
9. **Delivery distance cut-offs.** The PRD gives only ranges.
   - *Default:* bicycle 0–2/2–3/3–4 km → ₦600/₦800/₦1,000; motorbike 0–4/4–7/7+ km → ₦1,000/₦1,400/₦1,800.
   - They are placeholders, editable as new `fee_rules` versions.
10. **Transfer fee.** The design prices every tranche at a flat ₦25. Paystack's actual schedule is tiered (₦10 / ₦25 / ₦50 by amount), and a T2 tranche of ₦60,000 would cost ₦50.
    - *Default:* seed the design's flat ₦25. Flagged for Phase 3 and claude.ai.
11. **Rounding in the §2 sample table** (Phase 3 note). The typical basket computes to ₦355.50 before rounding, which is ₦360 by "nearest ₦10", but the table shows ₦350.
    - *Default:* the rule in code is "nearest ₦10, half up". Flagged for claude.ai before the unit-economics test in Phase 3.
12. **Refresh sessions without a table.** Revocation uses `session_version` on `admin_users`: logout signs out every device of that admin. That keeps the first migration to the listed tables.
    - *Default:* accept it; add an `admin_sessions` table later if per-device sign-out is needed.
13. **GHCR images are private** if the repo is private.
    - *Default:* Northflank pulls with a GitHub token (`read:packages`) that you create; this is listed in the manual steps.
14. **Supabase Free pauses after a week of inactivity.** The always-on worker queries Postgres every few seconds, and the daily job is a second guard.
    - *Default:* both, as specified.
15. **System design is exported from Claude Docs.** Step 0 edited the repo copy only.
    - *Default:* the handoff asks claude.ai to apply the same edits to the Claude Docs master so the next export does not undo them.

## 7. Estimate

About 3 focused working days of build, in this order:

1. Backend core: config, db, logging, errors, health.
2. Migration + models + seed.
3. Auth + audit.
4. procrastinate + `defer_in_tx` + tests.
5. Docker/compose/Makefile.
6. Web: theme, wordmark, sign-in, shell, PWA.
7. Playwright.
8. CI workflows.
9. Deploy scripts + Northflank definitions + READMEs.
10. Staging deploy, measurement and handoff (needs your accounts, see Q2).

Small conventional commits on `feat/phase-1-foundation`, PR into `dev`.
