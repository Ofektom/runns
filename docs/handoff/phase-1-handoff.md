# Phase 1 handoff · Foundation

For: claude.ai (via the founder)
Status: **Partially complete.** Everything is built, tested locally and in CI, including the move of the backend host to Render (spec v3). The staging deployment (Render + Vercel + Supabase + R2) waits on the founder's accounts, as agreed.
PR: https://github.com/Ofektom/runns/pull/1 into `dev`
Spec: `docs/specs/phase-1-foundation.md` (approved 2026-11-28; v3 = Render, with the change list at its top)

## 1. What was built

- **Step 0 docs**
  - Runns rename across CLAUDE.md and docs; `docs/wireframes/BRAND.md`.
  - Hosting settled: Render (API + in-process worker, `render.yaml`, custom domain `api.runns.kopkad.ng`, kept awake by cron-job.org), Vercel (web), Supabase eu-central-1, Cloudflare R2 and DNS.
  - CLAUDE.md rules updated or added: 20 (tracking polls on the free tier), 21 (free-tier hosting and restart safety), 22 (brand), 23 (portability).
  - PHASES.md and system design aligned.
- **API** (`backend/app/`)
  - **`core/`**
    - Settings from env:
      - version from `GIT_SHA`, else Render's `RENDER_GIT_COMMIT`;
      - pool caps enforced (API ≤ 5, procrastinate ≤ 3);
      - staging/production refuse dev secrets, Supabase's direct host and its transaction pooler.
    - Async SQLAlchemy; structlog JSON logs with request ids and redaction; RFC 9457 errors.
    - Client IP behind trusted proxies.
    - `/healthz` (no DB call; `{status, version}`) and `/readyz` (DB, worker heartbeat, last backup as a warning).
  - **`auth/`, `admin/`**
    - argon2id at 19 MiB.
    - TOTP: QR enrolment on first sign-in, ±1 step window, replay protection.
    - Sessions: 15-minute access JWT and a rotating `HttpOnly; SameSite=Strict` refresh cookie; revocation by `session_version`; lockout.
    - Owner-only admin management, with a last-owner guard.
    - Append-only `audit_log` (enforced by a trigger).
  - **`jobs/`**
    - procrastinate on Postgres, started from the FastAPI lifespan.
    - The worker restarts itself with backoff after a failure, and stops gracefully on shutdown (running jobs get 15 s).
    - Jobs a stopped worker left `doing` are retried on start and on every heartbeat (`jobs/recovery.py`); every task documents why it is idempotent.
    - Periodic tasks: `heartbeat` (every minute), `nightly_backup` (01:00 UTC), `daily_maintenance` (04:00 UTC).
    - `defer_in_tx()` enqueues inside the caller's transaction.
  - **`ops/`**
    - Backup: `pg_dump -Fc | gzip` streamed to R2 with no file on disk; a failed dump aborts the upload; 14-day pruning.
    - Maintenance: DB size check (warns above 400 MB) and job pruning.
  - **`catalog/`**: settings, versioned and validated `fee_rules`, markets and zones (PostGIS), idempotent seed.
  - **`cli.py`**: `seed`, `admin reset-totp`, `backup`, `cleanup`, `r2 latest|get`.
  - **Migration `0001_foundation`**: the six foundation tables plus procrastinate's schema; downgrade removes everything.
- **Container** (`backend/Dockerfile`, `docker-entrypoint.sh`)
  - The entrypoint runs `alembic upgrade head` (advisory lock) before uvicorn and exits non-zero if it fails.
  - uvicorn binds `0.0.0.0:$PORT` with 1 worker and drains requests for 10 s on SIGTERM.
  - The image ships `pg_dump` 17.
- **Web** (`web/`, Next.js 16)
  - Route groups `(admin)`, `(agent)`, `(marketing)` and `track/[token]`; theme tokens; Inter, Space Grotesk and Gluten.
  - `<Wordmark />` and `<LogoTile />`.
  - Sign-in (email, password, TOTP and enrolment QR) on the typed `openapi-fetch` client; the access token lives in memory and is restored by the refresh cookie.
  - Empty admin shell with the `overview.png` sidebar.
  - PWA manifest and service-worker stub.
  - `/api/:path*` rewrite to `https://api.runns.kopkad.ng`.
  - `check:copy` guard against the word "escrow".
- **Local**: `docker-compose.yml` (PostGIS 17, SeaweedFS, api with worker and hot reload, web), Makefile, pre-commit, `.env.example`.
- **CI/CD**
  - `ci-api`: ruff, mypy --strict, OpenAPI drift check, pytest on PostGIS 17, image build, and a check that a failed migration exits non-zero without starting uvicorn.
  - `ci-web`: types drift check, eslint, tsc, copy check, build, Playwright.
  - `pr-target-check`: only `dev` into `main`.
  - `deploy`: deploys nothing; after a push to `main` it polls `https://api.runns.kopkad.ng/healthz` until `version` equals the pushed commit (10 min), then calls `/readyz`.
- **Deploy docs**
  - `render.yaml`; `deploy/README.md` (setup order, restore, VPS triggers); `deploy/render/README.md`; `deploy/vercel/README.md`.
  - `docs/runbooks/move-to-vps.md`: Docker Compose + Caddy, env vars, DNS switch.
  - `scripts/backup_to_r2.sh`, `scripts/restore_from_r2.sh`.

## 2. Acceptance criteria

| Criterion (from the spec) | Result | Evidence |
| --- | --- | --- |
| `make setup && make up` on a clean machine; migrate and seed succeed | Partial | `db`, `storage` and `api` came up, migrations ran, and the seed loaded 11 settings, 6 fee rules, 2 markets, 1 zone and the owner. The compose `web` service's in-container `pnpm install` was too slow on this connection to finish, so it was stopped. The web app itself is verified by the local build, Playwright and the real end-to-end run. Worth one check on a normal connection |
| `/healthz` 200 with version, no DB call; `/readyz` 200 after a heartbeat, 503 with DB down or stale heartbeat; reports `last_backup_at`; a stale backup only warns | Pass | `tests/test_health_and_errors.py` (incl. `test_healthz_reports_the_render_commit`, `test_healthz_never_touches_the_database`); live `/readyz` showed `db: ok`, `worker: ok` |
| Owner signs in with email, password and TOTP and sees the shell with the 24px wordmark; reload keeps the session; sign-out works; works through the `/api` rewrite | Pass | Real end-to-end run against the API, through the rewrite, nothing mocked. Cookie `path=/api/v1/admin/auth`, HttpOnly, SameSite=Strict; survived reload; sign-out redirects. Also covered by Playwright |
| New admin enrols TOTP via QR at first sign-in; non-owner gets 403 on `/v1/admin/users` | Pass | `test_roles_owner_manages_users_others_forbidden`, `test_first_sign_in_enrols_totp`, Playwright enrolment test |
| Admin writes and sign-in events audited; `audit_log` rejects UPDATE/DELETE | Pass | `test_audit_log_is_append_only` and others; live audit rows for create, reset, enrol, login, logout |
| `make seed` twice gives the same counts and keeps edits; tiered transfer fee | Pass | `tests/test_seed_and_fee_rules.py` |
| Alembic up → down → up | Pass | `tests/test_zz_migrations.py` |
| `defer_in_tx` job runs after commit, not after rollback | Pass | `tests/test_jobs_and_migrations.py` |
| Migrations run in the entrypoint; a failure exits non-zero before uvicorn starts | Pass | Entrypoint run against an unreachable DB: exit 1, "migrations failed; not starting the API", no uvicorn. Also checked in `ci-api` on the real image |
| SIGTERM handled gracefully; the worker stops cleanly | Pass | Entrypoint run against the local DB, SIGTERM: "Shutting down" → "Stop requested" (worker) → `api_stopped` → "Application shutdown complete", in ~1 s. Exit code 143 is uvicorn re-raising SIGTERM after a clean shutdown |
| Stalled jobs retried on startup | Pass | `test_stalled_jobs_are_retried_and_live_ones_are_not`, `test_worker_start_retries_stalled_jobs`, `test_heartbeat_task_runs_recovery` |
| Pools capped (API ≤ 5, procrastinate ≤ 3); wrong Supabase endpoints refused | Pass | `test_pools_are_capped`, `test_production_refuses_wrong_supabase_endpoints`, `test_session_pooler_is_accepted` |
| `nightly_backup` streams with no local file; a failing dump leaves no object; pruning | Pass | `tests/test_backup.py`; live: real `pg_dump` 17 → gzip → SeaweedFS, 12 KB in 13 s |
| Restore drill into a scratch database | Pass (local) | `scripts/restore_from_r2.sh` restored the owner, settings, fee rules, markets and procrastinate tables, and again over existing data |
| Lint, types and tests clean; CI green including the image build | Pass locally; CI per the PR checks | ruff and mypy --strict clean; **66 backend tests**; eslint, tsc and `check:copy` clean; 9 Playwright tests |
| Staging on Render: `/healthz` and `/readyz` green against Supabase at `https://api.runns.kopkad.ng`; web on Vercel serves sign-in; owner signs in | **Pending** | Needs the founder's accounts (§7) |
| `nightly_backup` to R2 triggered once by hand | **Pending** | Same; verified against SeaweedFS locally |
| Handoff records the API's memory and CPU on Render, backup duration, DB size after seed, cookie path | **Partial** | Local measurements below; Render figures after the staging deploy |

**Measurements so far** (local Docker on an Intel Mac; Render figures to follow):

| What | Value |
| --- | --- |
| API container, idle, worker running | 111 MiB, ~4% CPU (dev mode, including the auto-reloader) |
| API container peak during a backup | 180 MiB, from the CLI as a second Python process; the nightly task runs in-process, so less |
| Backup duration and size | 13 s for a 12 KB gzip'd custom dump |
| Database size after seed | 19 MB total; the app's own tables are 640 kB |
| API image | 507 MB on disk |
| Cookie path | Vercel rewrite (`/api/:path*` → `https://api.runns.kopkad.ng`), verified locally end to end |

## 3. Deviations

- **Backend host is Render** (founder's change after the build), replacing the previous free container host everywhere.
  - Code and config: `render.yaml`; the entrypoint now migrates and exits non-zero on failure; the version comes from `RENDER_GIT_COMMIT`.
  - Restart safety: stalled-job recovery; graceful SIGTERM.
  - Guards: pool caps lowered from 5 + 2 to 4 + 1; the Supabase URL guard.
  - CI and docs: `deploy.yml` polls the custom domain; the runbook replaces `deploy/vps/`.
  - The two prompt records in `prompts/` still mention the old host, because they are verbatim copies of the founder's prompts. Everything else is free of it.
- **The web app keeps the Vercel `/api` rewrite** even though Render's custom domain would allow direct cross-site calls. It is proven end to end, keeps the refresh cookie first-party and needs no CORS. Only `API_PROXY_TARGET` changed.
- **Local S3 is SeaweedFS, not MinIO.** MinIO's images are no longer freely pullable. Production is unchanged (R2).
- **Local ports** are 5433 (Postgres) and 8333 (S3), to avoid clashes with common local services.
- **Alembic uses the psycopg async driver.** procrastinate's schema is a multi-statement script that asyncpg cannot run. The app still uses asyncpg.
- **The API image is 507 MB**, not ≤ 250 MB. That is disk only: the Python base plus Debian's `postgresql-client-17`, which pulls in Perl.
- **The worker restarts itself with backoff.** This was added after the local stack showed a database error stopping it for good.
- **The restore script stages the archive in `/tmp`** so it can filter `CREATE SCHEMA public` out of the table of contents. Restores run from a laptop or VPS, never on Render.
- **Wrong claim in my spec v1:** the approved delivery bands reproduce only the typical §2 basket (₦2,300), not the small and large ones (§5).
- **Playwright on macOS 12** uses the installed Chrome (`E2E_CHANNEL=chrome`); CI uses the bundled Chromium.
- **PWA icon** is an SVG with a cursive fallback; PNG icons come with the agent portal in Phase 4.

## 4. Decisions needed

1. **Staging accounts** (blocking the last three criteria): create Supabase, R2, Render, Vercel, Cloudflare DNS and cron-job.org per `deploy/README.md`, then put the staging values in a git-ignored `backend/.env.staging`.
   - Default: I seed, run the backup and restore drill, read Render's memory and CPU, and complete this handoff.
2. **Supabase Postgres version.** Default: 17 (local, CI, the image's `pg_dump`).
3. **Render free instance hours** are shared across a workspace's free services.
   - Default: the Runns workspace holds only `runns-api`, so it can run all month.
4. **Proxy hops for client IPs.** Browser traffic passes two proxies (Vercel, Render); webhooks pass one.
   - Default: `TRUSTED_PROXY_HOPS=2`. I log the observed `X-Forwarded-For` chain once on staging to confirm.
5. **Vercel Pro before launch** adds a monthly cost to the ₦210,000 fixed-cost base.
   - Default: no code change; claude.ai to update §2.

## 5. Suggested design changes

- **System design / PRD**
  - §2 sample table:
    - the typical basket's service fee is ₦360 under "nearest ₦10, half up" (the table shows ₦350);
    - the small and large samples use delivery fees of ₦700 and ₦1,500, which are not on the approved bands;
    - transfer fees are now Paystack's tiered ₦10/₦25/₦50.
    Please recompute the samples and unit-economics targets before Phase 3.
  - §2 fixed costs: add Vercel Pro from public launch.
  - §3: the repo copy now says Render; please make the Claude Docs master match, so the next export doesn't undo it.
- **Wireframes**
  - There is no sign-in screen. Built as a centred card (logo tile, 30px wordmark, email and password, then a 6-digit code step with an enrolment QR). Please add one.
  - `overview.png` still shows "Runs" (BRAND.md covers it).

## 6. Known issues and tech debt

- The API image size (§3). It could be trimmed by copying only `pg_dump`, `pg_restore` and libpq from a Postgres image.
- First `uv sync` on macOS 12 compiles wheels from source. Linux, CI and Render use prebuilt wheels.
- `next start` warns about `output: "standalone"`; it is only used for local and CI smoke tests.
- Refresh tokens are stateless: signing out ends every session of that admin (approved).
- procrastinate is pinned `>=3.12,<4`. `defer_in_tx`, `/readyz` and stalled-job recovery depend on its SQL and tables, and tests fail on drift. Its future schema migrations become Alembic revisions.
- No per-IP rate limiting yet; it comes with the public webhooks in Phase 2. Phase 2 webhooks must deduplicate by event ID (CLAUDE.md rule 3) and defer with `defer_in_tx`.

## 7. Config, secrets and setup added

- **Env vars**: all in `backend/.env.example`. New with Render: `JOBS_SHUTDOWN_GRACEFUL_SECONDS`, and `RENDER_GIT_COMMIT` (read automatically). Defaults changed: `DB_POOL_SIZE=4`, `DB_MAX_OVERFLOW=1`, `RUN_MIGRATIONS_ON_START=true`. Web: `NEXT_PUBLIC_API_BASE=/api`, `API_PROXY_TARGET=https://api.runns.kopkad.ng`.
- **`settings` keys**: `pricing.target_margin_kobo`, `pricing.service_fee_rounding_kobo`, `pricing.commission_bp`, `pricing.customer_messages_per_order`, `pricing.message_cost_kobo`, `pricing.include_message_cost_in_free_tier`, `pricing.ai_cost_kobo`, `pricing.payout_share_kobo`, `orders.min_basket_kobo`, `escrow.tranche_cap_kobo`, `escrow.dispatch_cap_multiplier`.
- **`fee_rules` codes**: `collection_fee`, `transfer_fee`, `stamp_duty`, `shopping_fee`, `delivery_fee.bicycle` (Uyo), `delivery_fee.motorbike` (Uyo).
- **GitHub Actions variable**: `API_PUBLIC_URL` (optional; defaults to `https://api.runns.kopkad.ng`).

**Manual steps for the founder, in order** (details in `deploy/README.md`):

1. **Supabase**: create `runns` in eu-central-1; enable PostGIS; note the Postgres version; copy the **session** pooler URI (port 5432); keep the pool size ≥ 10.
2. **Cloudflare R2**: buckets `runns-media` and `runns-backups` (private); an API token for both; note the endpoint.
3. **GitHub** (`Ofektom/runns`):
   - protect `main`: pull request required, checks `ci-api`, `ci-web` and `pr-target-check`, no direct pushes;
   - protect `dev`: checks `ci-api` and `ci-web`.
4. **Render**:
   - create a workspace for Runns; connect GitHub;
   - New → Blueprint from `render.yaml`;
   - fill in the secret env vars (`DATABASE_URL`, `JOBS_DATABASE_URL`, `JWT_SECRET`, `FIELD_ENCRYPTION_KEYS`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`).
5. **Cloudflare DNS**, both DNS only:
   - `api.runns.kopkad.ng` CNAME → the service's `onrender.com` host; wait for Render's certificate;
   - `runns.kopkad.ng` CNAME → `cname.vercel-dns.com`.
6. **Vercel**: import the repo with root `web`; set `NEXT_PUBLIC_API_BASE=/api` and `API_PROXY_TARGET=https://api.runns.kopkad.ng`; domain `runns.kopkad.ng`.
7. **cron-job.org**: `GET https://api.runns.kopkad.ng/healthz` every 5 minutes, all day.
8. **Hand over staging access**: put the staging values in `backend/.env.staging` on this machine (never committed) and tell me.
   - I open the `dev` → `main` PR (you merge it).
   - Then I seed, run the backup and restore drill, measure, and finish this handoff.

## 8. Ready for the next phase

Phase 2 can rely on:

- `defer_in_tx()` (webhook → job in one transaction);
- the procrastinate worker with stalled-job recovery, and periodic tasks (add pruning to `ops/maintenance.py`);
- validated `fee_rules` and seeded `settings`;
- markets and zones with PostGIS;
- admin auth and roles (`require_roles`); `audit.record()`; problem+json errors;
- the typed web client (`make types`).

Phase 2 must:

- deduplicate WhatsApp `message.id` (and later Paystack references) before acting;
- keep every new job idempotent;
- point Meta's webhook at `https://api.runns.kopkad.ng`;
- add raw-webhook pruning to `daily_maintenance`;
- replace the placeholder geofences (marked TODO) when real boundaries exist.

Phase 1 is not yet ready for review: staging is pending (§4.1). Once the steps in §7 are done and this handoff is completed, it ends with: "Phase 1 is ready for review. Share docs/handoff/phase-1-handoff.md with claude.ai for the Phase 2 prompt."
