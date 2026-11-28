# Phase 1 handoff · Foundation

For: claude.ai (via the founder)
Status: **Partially complete.** Everything is built, tested locally and green in CI. The staging deployment (Koyeb + Vercel + Supabase + R2) waits on the founder's accounts, as agreed in spec question 2.
PR: https://github.com/Ofektom/runns/pull/1 into `dev` · CI: green (`ci-api` tests + image build, `ci-web`)
Spec: `docs/specs/phase-1-foundation.md` (approved 2026-11-28; build-time changes listed at its top)

## 1. What was built

- **Step 0 docs**
  - Runns rename across CLAUDE.md and docs; `docs/wireframes/BRAND.md`.
  - Hosting settled on Koyeb (API + in-process worker, kept awake by cron-job.org), Vercel (web), Supabase eu-central-1, Cloudflare R2 and DNS.
  - CLAUDE.md rules 20–22 updated and added; PHASES.md and system design aligned.
- **API** (`backend/app/`):
  - `core/`: settings from env with a production-secrets guard, async SQLAlchemy sized for the session pooler, structlog JSON logs with request ids and redaction, RFC 9457 errors, client IP behind trusted proxies, `/healthz`, `/readyz` (DB, worker heartbeat, last backup as a warning).
  - `auth/`, `admin/`:
    - argon2id at 19 MiB (sized for 0.1 vCPU);
    - TOTP with QR enrolment on first sign-in, a ±1 step window and replay protection;
    - 15-minute access JWT and a rotating `HttpOnly; SameSite=Strict` refresh cookie;
    - revocation by `session_version`; lockout;
    - owner-only admin management (last-owner guard);
    - append-only `audit_log` (trigger) for every write and sign-in event.
  - `jobs/`:
    - procrastinate on Postgres, started from the FastAPI lifespan, restarting itself with backoff if it fails;
    - `heartbeat` (every minute), `nightly_backup` (01:00 UTC), `daily_maintenance` (04:00 UTC);
    - `defer_in_tx()` enqueues inside the caller's transaction (rule 4);
    - `python -m app.jobs.worker` for a separate process later.
  - `ops/`:
    - streamed backup `pg_dump -Fc | gzip` → R2 with no temp file; a failed dump aborts the upload;
    - 14-day pruning;
    - DB size check (warns above 400 MB) and job pruning.
  - `catalog/`: settings, versioned and validated `fee_rules`, markets and zones (PostGIS), idempotent seed.
  - `cli.py`: `seed`, `admin reset-totp`, `backup`, `cleanup`, `r2 latest|get`.
  - Migration `0001_foundation`: the six foundation tables plus procrastinate's schema; downgrade removes everything.
- **Web** (`web/`, Next.js 16):
  - route groups `(admin)`, `(agent)`, `(marketing)` and `track/[token]`; theme tokens; Inter, Space Grotesk and Gluten fonts;
  - `<Wordmark />` and `<LogoTile />`;
  - sign-in (email, password, TOTP and enrolment QR) on the typed `openapi-fetch` client; the access token lives in memory and is restored by the refresh cookie;
  - empty admin shell with the `overview.png` sidebar;
  - PWA manifest and service-worker stub; `/api/:path*` rewrite to the Koyeb URL;
  - `check:copy` guard for the word "escrow".
- **Local**: `docker-compose.yml` (PostGIS 17, SeaweedFS, api with worker and hot reload, web), Makefile, pre-commit, `.env.example`.
- **CI/CD**:
  - `ci-api`: ruff, mypy --strict, OpenAPI drift check, pytest on PostGIS 17, Docker image build;
  - `ci-web`: types drift check, eslint, tsc, copy check, build, Playwright;
  - `pr-target-check`: only `dev` into `main`;
  - `deploy`: waits for `/healthz` to report the pushed commit, then checks `/readyz` and the web app.
- **Deploy docs**: `deploy/README.md` (setup order, restore, VPS triggers), `deploy/koyeb/README.md`, `deploy/vercel/README.md`, `deploy/vps/README.md` (outline); `scripts/backup_to_r2.sh`, `scripts/restore_from_r2.sh`.

## 2. Acceptance criteria

| Criterion (from the spec) | Result | Evidence |
| --- | --- | --- |
| `make setup && make up` on a clean machine; migrate and seed succeed | Partial | `db`, `storage` and `api` came up, `alembic upgrade head` ran, and seed loaded 11 settings, 6 fee rules, 2 markets, 1 zone and the owner. The compose `web` service started but its in-container `pnpm install` was too slow on this connection to finish (an npm registry reset, then about 1 package a minute), so it was stopped. The web app itself is verified by the local build, the Playwright tests and the real end-to-end run. Worth one check on a normal connection |
| `/healthz` 200 with version; `/readyz` 200 after a heartbeat, 503 with DB down or stale heartbeat; reports `last_backup_at`, stale backup only warns | Pass | `tests/test_health_and_errors.py`; live: `{"db":"ok","worker":"ok",…}` |
| Owner signs in with email, password and TOTP and sees the shell with the 24px wordmark; reload keeps the session; sign-out works; works through the `/api` rewrite | Pass | Real end-to-end run against the API with nothing mocked, through the rewrite. Cookie `path=/api/v1/admin/auth`, HttpOnly, SameSite=Strict; survived reload; sign-out redirects. Also covered by Playwright with a mocked API |
| New admin enrols TOTP via QR at first sign-in; non-owner gets 403 on `/v1/admin/users` | Pass | `test_roles_owner_manages_users_others_forbidden`, `test_first_sign_in_enrols_totp`, Playwright enrolment test |
| Admin writes and sign-in events are audited; `audit_log` rejects UPDATE/DELETE | Pass | `test_audit_log_is_append_only`, `test_role_change_revokes_sessions_and_is_audited`; live audit rows for create, reset, enrol, login, logout |
| `make seed` twice gives the same counts and keeps edited settings; tiered transfer fee | Pass | `test_seed_loads_everything_and_is_idempotent`, `test_seed_keeps_admin_edits`, `test_seeded_values_match_the_design` |
| Alembic up → down → up | Pass | `tests/test_zz_migrations.py` |
| `defer_in_tx` job runs after commit, not after rollback | Pass | `test_defer_in_tx_runs_after_commit`, `test_defer_in_tx_disappears_on_rollback` |
| `nightly_backup` streams with no local file; a failing dump leaves no object; pruning | Pass | `tests/test_backup.py`; live: real `pg_dump` 17 → gzip → SeaweedFS, 12 KB in 13 s |
| `make lint` clean; `make test` green; CI green including the image build | Pass | ruff and mypy --strict clean; 56 backend tests; eslint and tsc clean; 9 Playwright tests; PR checks green |
| Wordmark is one accessible "Runns" element on admin, marketing and tracking; `check:copy` passes | Pass | Playwright `brand wordmark` tests; `pnpm check:copy` |
| Restore drill: backup restores into a scratch database | Pass (local) | `scripts/restore_from_r2.sh` restored the owner, settings, fee rules, markets and procrastinate tables into `scratch`, and again over existing data |
| Staging on Koyeb: `/healthz` and `/readyz` green against Supabase; web on Vercel serves sign-in; owner signs in | **Pending** | Needs the founder's accounts (§7). The same configuration passed locally end to end |
| `nightly_backup` to R2 triggered once by hand | **Pending** | Same; verified against SeaweedFS locally |
| Handoff records the API's memory and CPU on Koyeb, backup duration, DB size after seed, cookie path | **Partial** | Local measurements below; Koyeb figures after the staging deploy |

**Measurements so far** (local Docker on an Intel Mac; Koyeb figures to follow):

| What | Value |
| --- | --- |
| API container, idle, worker running | 111 MiB, ~4% CPU (dev mode, including the auto-reloader) |
| API container peak during a backup | 180 MiB. This ran from the CLI as a second Python process; the nightly task runs in-process, so less |
| Backup duration and size | 13 s for a 12 KB gzip'd custom dump (mostly process and client start-up) |
| Database size after seed | 19 MB total; the app's own tables are 640 kB (the rest is PostGIS and catalogs) |
| API image | 507 MB on disk |
| Cookie path | **Vercel rewrite** (`/api/:path*` → Koyeb), since Koyeb's free plan has no custom domain; verified locally |

## 3. Deviations

- **Local S3 is SeaweedFS, not MinIO.** MinIO's images are no longer freely pullable (Docker Hub reports the repository missing; quay.io returns 401). SeaweedFS is S3-compatible and Apache-licensed. Production is unchanged (R2).
- **Local ports.**
  - The compose database is on host port **5433** (`RUNNS_DB_PORT`), so it doesn't clash with a locally installed Postgres.
  - Local S3 is on **8333** (`RUNNS_S3_PORT`), because 9000 is commonly taken (Portainer here).
- **Alembic uses the psycopg async driver**, not asyncpg. procrastinate's schema is a multi-statement script that asyncpg's prepared statements cannot run. The app still uses asyncpg.
- **The API image is 507 MB**, not ≤ 250 MB. The runtime venv is ~100 MB; the rest is the Python base and Debian's `postgresql-client-17`, which pulls in Perl. This costs disk only, not RAM; Koyeb's limit is 512 MB of RAM.
- **The in-process worker restarts itself with backoff.** This was not in the spec. The local stack showed that a database error stopped it for good while the API stayed up.
- **The restore script stages the archive in a temp directory** so it can filter `CREATE SCHEMA public` out of the table of contents; without that, `--clean` tried to drop the schema PostGIS depends on. Restores run from a laptop or VPS; the nightly backup itself still writes nothing to disk.
- **Wrong claim in my spec:** I said the approved delivery bands reproduce all three §2 sample baskets. They reproduce only the typical one (₦2,300). The small and large samples assume delivery fees of ₦700 and ₦1,500, which are inside the PRD ranges but not on the approved bands. The bands are seeded as approved; the test checks the typical basket and the PRD ranges. See §5.
- **Playwright locally:** Playwright 1.65 no longer supports Chromium on macOS 12, so local runs use the installed Chrome (`E2E_CHANNEL=chrome`). CI uses the bundled Chromium.
- **PWA icon** is an SVG whose "r" uses Gluten with a cursive fallback; PNG icons rendered from the real font come with the agent portal in Phase 4.
- **GitHub repo slug** is `runns` (the founder created `Ofektom/runns`); nothing still says `runs` except the local folder name.

## 4. Decisions needed

1. **Staging accounts** (blocking the last three criteria): create Supabase, R2, Koyeb, Vercel, Cloudflare DNS and cron-job.org per `deploy/README.md`, then put the staging values in a git-ignored `backend/.env.staging` (template: `backend/.env.example`). Default: I deploy, seed, run the backup and restore drill, measure Koyeb memory and CPU, and complete this handoff.
2. **Supabase Postgres version.** Default: 17 (local, CI and the image's `pg_dump`). If the project reports another major version, change `PG_MAJOR` and the two image tags.
3. **Build version on Koyeb.** The entrypoint uses `KOYEB_GIT_SHA` if Koyeb sets it. Default: if `/healthz` shows `version: "unknown"` after the first deploy, add a `GIT_SHA` build argument in Koyeb; until then `deploy.yml` cannot confirm the new commit.
4. **Vercel Pro before launch** adds a monthly cost to the ₦210,000 fixed-cost base (which assumes hosting ₦0). Default: no change in the code; claude.ai to update §2.

## 5. Suggested design changes

- **System design / PRD:**
  - §2 sample table:
    - the typical basket's service fee computes to ₦355.50, which is ₦360 under "nearest ₦10, half up", not ₦350 (the founder confirmed the rule);
    - the small and large samples use delivery fees of ₦700 and ₦1,500, which are not on the approved bands (bicycle ₦600/₦800/₦1,000; motorbike ₦1,000/₦1,400/₦1,800);
    - transfer fees are now Paystack's tiered ₦10/₦25/₦50, not a flat ₦25.
    Please recompute the samples (and the unit-economics targets) before Phase 3.
  - §3: the local S3 stand-in is SeaweedFS; production is unchanged.
  - §2 fixed costs: add Vercel Pro from public launch.
- **Wireframes:**
  - There is no sign-in screen. Built as a centred card on ground (logo tile + 30px wordmark, email and password, then a 6-digit code step with an enrolment QR). Please add one so later phases match it.
  - `overview.png` still shows "Runs" and an "R" tile (BRAND.md covers it).

## 6. Known issues and tech debt

- The API image size (§3). It could be trimmed later by copying only `pg_dump`, `pg_restore` and libpq from a Postgres image.
- Local development on macOS 12 compiles `cryptography` and other wheels from source (slow first `uv sync`). Linux, CI and Koyeb use prebuilt wheels.
- `next start` warns that `output: "standalone"` prefers `node .next/standalone/server.js`; it works and is only used for local and CI smoke tests. Vercel ignores standalone.
- Refresh tokens are stateless (revocation by `session_version`): signing out ends every session of that admin. This was approved; add an `admin_sessions` table if per-device sign-out is needed.
- procrastinate is pinned `>=3.12,<4`; `defer_in_tx` and `/readyz` read its SQL and tables, and tests fail if an upgrade changes them. Its future schema migrations must be added as Alembic revisions.
- No rate limiting beyond the per-account lockout yet; per-IP limits come with the public webhooks in Phase 2.

## 7. Config, secrets and setup added

- **Env vars**: all in `backend/.env.example` with comments (database URLs and pools, jobs, backup, HTTP, cookie path, proxy hops, JWT and encryption keys, owner, S3/R2). Web: `NEXT_PUBLIC_API_BASE`, `API_PROXY_TARGET`.
- **`settings` keys**: `pricing.target_margin_kobo`, `pricing.service_fee_rounding_kobo`, `pricing.commission_bp`, `pricing.customer_messages_per_order`, `pricing.message_cost_kobo`, `pricing.include_message_cost_in_free_tier`, `pricing.ai_cost_kobo`, `pricing.payout_share_kobo`, `orders.min_basket_kobo`, `escrow.tranche_cap_kobo`, `escrow.dispatch_cap_multiplier`.
- **`fee_rules` codes**: `collection_fee`, `transfer_fee`, `stamp_duty`, `shopping_fee`, `delivery_fee.bicycle` (Uyo), `delivery_fee.motorbike` (Uyo).
- **GitHub Actions variables**: `API_PUBLIC_URL`, `WEB_URL` (enable the post-deploy check).

**Manual steps for the founder, in order** (details in `deploy/README.md`):

1. Supabase: create `runns` in eu-central-1; enable PostGIS; note the Postgres version; copy the session-pooler URI; keep the pool size ≥ 15.
2. Cloudflare R2: buckets `runns-media` and `runns-backups` (private); an API token for both; note the endpoint.
3. GitHub (`Ofektom/runns`):
   - protect `main` (pull request required; checks `ci-api`, `ci-web`, `pr-target-check`; no direct pushes);
   - protect `dev` (checks `ci-api`, `ci-web`);
   - add the Actions variables `API_PUBLIC_URL` and `WEB_URL`.
4. Koyeb: a new organisation for Runns; GitHub app; web service from `backend/Dockerfile` (work directory `backend`), Frankfurt, free instance, port 8000, health check `/healthz`, env and secrets from `deploy/koyeb/README.md`, autodeploy on `main`.
5. Vercel: import the repo with root `web`, `NEXT_PUBLIC_API_BASE=/api`, `API_PROXY_TARGET=<koyeb URL>`, domain `runns.kopkad.ng`.
6. Cloudflare DNS: `runns.kopkad.ng` CNAME → `cname.vercel-dns.com` (DNS only).
7. cron-job.org: `GET <koyeb URL>/healthz` every 5 minutes, all day.
8. Put the staging values in `backend/.env.staging` on this machine (never committed) and tell me. I deploy (merge `dev` → `main` by PR, which you merge), seed, run the backup and restore drill, measure, and finish this handoff.

**Step 0 as written:** applied, with two adjustments the founder made afterwards:

- Northflank was replaced by Koyeb + Vercel.
- The API stays on its `*.koyeb.app` URL behind a Vercel rewrite (no custom domain on Koyeb free).

The wireframe PNG/HTML files and the PRD PDF were left untouched, as instructed; BRAND.md explains the old "Runs" in them.

## 8. Ready for the next phase

Phase 2 can rely on:

- `defer_in_tx()` for webhook → job in one transaction;
- the procrastinate worker and periodic tasks (add pruning to `ops/maintenance.py`);
- validated `fee_rules` (`BandsRule.amount_for`, `PercentCapRule`, `ThresholdRule`) and the seeded `settings`;
- markets and zones with PostGIS geometry;
- admin auth and roles (`require_roles`); `audit.record()`; problem+json errors;
- the typed web client (`make types`).

Phase 2 must first:

- replace the placeholder geofences (marked TODO) if real boundaries exist;
- add raw-webhook pruning to `daily_maintenance` with the webhook tables;
- keep WhatsApp status callbacks out of raw storage (500 MB budget).

Phase 1 is not yet ready for review: staging is pending (§4.1). Once the staging steps in §7 are done and this handoff is completed, it ends with: "Phase 1 is ready for review. Share docs/handoff/phase-1-handoff.md with claude.ai for the Phase 2 prompt."
