# Phase 1 prompt · Foundation (self-contained)

Received 2026-11-28. Supersedes the starter-kit version of this prompt (see git history). Paste everything below the line into Claude Code, in the repo where you already unzipped the starter kit. This prompt carries every decision made after the kit, so nothing else needs to be copied in.

---

Read CLAUDE.md, docs/README.md, docs/PHASES.md and docs/system-design.md (sections 3, 6 and 7). Several decisions changed after those files were written. Step 0 below updates them first; where anything in the repo conflicts with this prompt, this prompt wins.

If you have already written docs/specs/phase-1-foundation.md or started building Phase 1, do not start over: revise the spec and code to match this prompt, and list what changed at the top of the spec.

## Step 0 — bring the repo docs up to date (first commit)

On branch feat/phase-1-foundation from dev, make these edits and commit them as `docs: free-tier hosting, Runns rename, brand wordmark` before anything else.

### 0.1 The product is now spelled Runns

Replace the brand name "Runs" with "Runns" in every doc, user-facing string, page title, package name, image name and domain default: runns.kopkad.ng (web), api.runns.kopkad.ng (API), images ghcr.io/ofektom/runns-api and ghcr.io/ofektom/runns-web, deploy path /opt/runns (for the later VPS).
Keep the ordinary word "run/runs" for an errand ("next-day runs", "My runs", "Runs this week") and keep the order code prefix RN-.
The GitHub repo slug can stay as it is; note it in the handoff if it is still runs.

### 0.2 Brand wordmark (only the brand name, nowhere else)

Create docs/wireframes/BRAND.md with this, and follow it in the web app:

The wordmark is the lowercase word "runns" set in Gluten (Google Fonts, weight 700), soft and wobbly like play-dough letters, with each letter tilted and nudged off the baseline so the word never sits straight: r rotate(-8deg) translateY(1px); u rotate(6deg) translateY(-2px); n rotate(-4deg) translateY(2px); n rotate(7deg) translateY(-1px); s rotate(-6deg) translateY(1px). Letter-spacing 0.03em, line-height 1. Fallback: 'Comic Sans MS', cursive. In running text the name is still written "Runns"; only the wordmark is lowercase.
Render it as one accessible element (role="img" aria-label="Runns", letters aria-hidden).
Logo tile: a rounded square with a single lowercase "r" in Gluten 700, rotated -8deg.
Sizes: admin sidebar 24px (ink #17201B), landing header 30px (cream #FBF8F0 on #075E54), tracking page header 22px (white on #075E54).
All other text keeps Inter (body) and Space Grotesk (headings and numbers).
Note in the file that the PNG and HTML wireframes in docs/wireframes/ predate the rename: wherever they show "Runs" as the brand, read the lowercase "runns" wordmark described here.

### 0.3 Hosting is free tiers until traction (no VPS yet, no Redis)

The deciding requirement is always-on: WhatsApp and Paystack webhooks and the 90-second offer timers cannot wait for a sleeping server.

| Need | Service (free tier) | Notes |
| --- | --- | --- |
| API and background jobs | Northflank Sandbox, service api: FastAPI with the procrastinate job worker in the same process | Always-on, no sleep. Northflank says the Sandbox is not meant for production, so measure memory and CPU and keep services small |
| Web app (admin, agent portal, tracking page, landing) | Northflank Sandbox, service web: Next.js standalone | Vercel Hobby is not allowed for commercial use |
| Scheduled jobs | Northflank Sandbox, 2 cron jobs: nightly backup + reconciliation; daily cleanup + keep-alive | — |
| Database | Supabase Free Postgres with PostGIS (500 MB) | Pauses after a week of low activity (the daily job prevents it); no automatic backups on Free, so the nightly job dumps to R2; prune data to stay under 500 MB |
| Queue, timers, cache, locks | Postgres itself (procrastinate, row and advisory locks). No Redis | The worker needs a direct or session-mode connection, because LISTEN/NOTIFY does not work through a transaction pooler |
| Photos, voice notes, backups | Cloudflare R2 (private bucket, signed URLs) | — |
| DNS and TLS | Cloudflare | — |
| Fallback compute | Koyeb in a new organisation with a keep-alive ping, or Google Cloud Run | Containers move unchanged |

Move to a VPS (the Dosebooks pattern: Docker Compose, Nginx, nightly backups) when any one is true: database over 400 MB, API over 70% CPU for a week, or about 35 orders a day.

Apply it to the docs:

- docs/system-design.md: insert the table above under section 3 as "### Hosting: free tiers until traction" (after "Technology choices"). In the technology table, set Jobs to "Postgres job queue (procrastinate), run inside the API service", Database to "PostgreSQL with PostGIS on Supabase Free", Cache/session to "Postgres (no Redis in Phase 1)", Media to "Cloudflare R2 (S3-compatible)", Hosting to "Free tiers until traction: Northflank Sandbox, Supabase, Cloudflare R2 and DNS". In section 2, fixed costs become ₦210,000 a month (hosting ₦0), so break-even is 1,050 orders a month, about 35 orders a day (replace every "42 orders a day", "₦250,000" and "1,250 orders"). In section 4, riders' latest positions go in a rider_presence table with a PostGIS index, not Redis GEO. Under the architecture diagram add: "Diagram note: the Redis + arq worker box is now the job worker inside the API (Postgres queue), and object storage is Cloudflare R2." In section 10, Phase 1 now deploys to the free tiers instead of a VPS.
- CLAUDE.md:
  - Layout: backend/ is "FastAPI API with an in-process Postgres job worker (Python 3.12, uv)"; replace worker/ with jobs/ procrastinate tasks, periodic jobs, retries; deploy/ holds northflank/ (service and cron definitions, README) and vps/ (later); scripts/ holds backup_to_r2.sh, restore_from_r2.sh, keepalive.sh; the deploy workflow deploys to Northflank on merge to main.
  - Rule 4: "defer a procrastinate job in the same transaction" instead of "enqueue an arq job".
  - Rule 20: the latest rider position is upserted into rider_presence (PostGIS index for nearest-rider queries), and SSE is fed from Postgres LISTEN/NOTIFY.
  - Conventions: procrastinate instead of arq. make up runs postgres+postgis, minio (stands in for R2), api (+worker), web.
  - Add rule 21: "Free-tier hosting until traction. Production runs on Northflank Sandbox (api = FastAPI + in-process procrastinate worker; web = Next.js standalone; 2 cron jobs), Supabase Free Postgres with PostGIS, Cloudflare R2 and DNS. No Redis. Keep the database under 400 MB (prune raw webhook payloads and location history after 30 days, sample breadcrumbs), use a direct or session-mode connection for the worker, keep memory per service small, and keep everything runnable unchanged on a VPS later."
  - Add rule 22: "Brand: the product is Runns. The wordmark follows docs/wireframes/BRAND.md and is used only for the brand name."
- docs/PHASES.md, Phase 1: "One repo with the API (and its in-process job worker) and web app; all dependencies installed; local Docker stack; deployment to the free tiers (Northflank, Supabase, Cloudflare R2); nightly backups; CI/CD; admin sign-in; docs in place. Done when: make setup && make up works on a clean machine, CI is green on the PR, the staging deployment on Northflank answers /healthz against Supabase, an owner admin can sign in with TOTP, and make seed loads settings, fee rules, markets and zones."
- docs/CHANGELOG.md: one line for these changes.

## Step 1 — write the spec, then stop

Create docs/specs/phase-1-foundation.md from docs/specs/_TEMPLATE.md, covering Step 2. List every dependency with its reason, the memory you expect each Northflank service to use, and how the app stays under Supabase's 500 MB. Put anything uncertain under "Risks and open questions" with your default. Then STOP and ask me to approve the spec. Do not write application code before I approve.

## Step 2 — build (after approval)

### Backend (backend/)

- Python 3.12 with uv (pyproject.toml + uv.lock). Install now what later phases need: fastapi, uvicorn[standard], pydantic-settings, sqlalchemy[asyncio], asyncpg, psycopg[binary] (for procrastinate), alembic, geoalchemy2, procrastinate, httpx, structlog, argon2-cffi, pyotp, pyjwt, cryptography, python-multipart, boto3 (R2 via the S3 API), sse-starlette, orjson; dev: pytest, pytest-asyncio, respx, ruff, mypy, type stubs, pre-commit.
- App factory, core/config.py (every setting from env, documented in .env.example), async DB session sized for Supabase Free connection limits, Alembic (async) with PostGIS enabled, structlog JSON logs with request IDs, RFC 9457 problem+json errors, CORS for the web origin, /healthz (process up) and /readyz (DB reachable, job worker alive).
- Procrastinate worker started from the FastAPI lifespan in the same process, with a heartbeat task and one periodic task; a setting to run it as a separate process later on a VPS.
- First migration with only the foundation tables: admin_users, audit_log, settings, fee_rules, markets, zones, plus procrastinate's schema. Other tables arrive in their phases.
- Admin auth: email + password (argon2) + TOTP enrolment and verification, short-lived access JWT + refresh cookie, roles owner / ops / finance / support / marketing, every admin write in audit_log. make seed creates the owner admin from env and prints the TOTP enrolment URI once.
- Seed data from docs/system-design.md section 2: target margin ₦200, message cost ₦14, DVA 1% capped at ₦300, transfer fees, stamp duty ₦50 at ₦10,000+, tranche caps T0 10,000 / T1 25,000 / T2 60,000, minimum basket ₦5,000, shopping fee bands, delivery bands; markets Itam and Akpan Andem with placeholder geofences marked TODO; one Uyo zone.
- Tests: health checks, auth (password, TOTP, refresh, roles), seed idempotency, migrations up and down, a job round-trip through procrastinate.

### Web (web/)

- Next.js (App Router, TypeScript strict) with pnpm, output: "standalone", Tailwind, shadcn/ui, TanStack Query, Zod, react-hook-form, openapi-typescript (pnpm types reads the backend OpenAPI schema), Playwright for smoke tests. The map library is chosen in Phase 4.
- Route groups (admin), (agent), (marketing) and track/[token], each with a placeholder page.
- Theme tokens: ground #F7F6F1, ink #17201B, primary #075E54, dark #054D44, bright #25D366 (fills only, never behind small white text), tint #DCF8C6, warning #8A4300 on #FCEBD9, critical #9B1C12 on #FBE3E0; Inter for text, Space Grotesk for headings and numbers, Gluten 700 for the wordmark only (via next/font/google); 12px card radius.
- A reusable `<Wordmark size color />` and `<LogoTile />` following docs/wireframes/BRAND.md.
- Working admin sign-in (email, password, TOTP) against the API, and an empty admin shell with the sidebar from docs/wireframes/png/overview.png, showing the new wordmark.
- PWA manifest (name "Runns") and service worker stub for the agent portal.

### Local development

- docker-compose.yml: postgres:16 with PostGIS, minio (stands in for R2), api (with the worker), web, hot reload. No Redis.
- Small multi-stage Dockerfiles for api and web (slim base, no dev dependencies).
- Makefile: setup, up, down, migrate, seed, test, lint, types.

### Deployment (free tiers)

- deploy/northflank/: service and cron definitions (or a precise README if config-as-code is not available on the free plan), health checks on /healthz, env vars per service.
- scripts/backup_to_r2.sh (pg_dump of Supabase, gzip, upload to R2, keep 14 days) and scripts/restore_from_r2.sh; the nightly cron job runs the backup. This is mandatory, because Supabase Free has no automatic backups.
- scripts/keepalive.sh, run by the daily cron job (a light query, so the Supabase project never pauses).
- deploy/README.md: one-time setup in order (Supabase project and PostGIS, R2 bucket and keys, Northflank project and secrets, Cloudflare DNS for RUNNS_WEB_DOMAIN and RUNNS_API_DOMAIN, defaulting to runns.kopkad.ng and api.runns.kopkad.ng until the brand domain is decided), first deploy, restoring a backup, and the VPS upgrade triggers.
- deploy/vps/README.md only, for later.

### GitHub

- Workflows: ci-api.yml (ruff, mypy, pytest with a PostGIS service), ci-web.yml (eslint, tsc, build, Playwright smoke), docker-publish.yml (on main: push ghcr.io/ofektom/runns-api and runns-web with latest and sha-<short> tags), pr-target-check.yml (only dev may merge into main), deploy.yml (on merge to main: trigger the Northflank redeploy of both services and wait for /healthz).
- README.md (what Runns is, quick start), CONTRIBUTING.md (branches, conventional commits, spec and handoff rules).

Do not build in this phase: WhatsApp, parsing, orders, payments, ledger, agents, tracking, or any dashboard screen beyond sign-in and the empty shell.

## Step 3 — hand off

When everything passes, open the PR into dev, make sure CI is green, and deploy a staging build to Northflank against Supabase. Write docs/handoff/phase-1-handoff.md from the template and commit it to the same PR. Include:

- the measured memory and CPU of each Northflank service and the database size after seeding;
- the manual steps I must do myself (accounts, secrets, DNS, GitHub settings), in order;
- whether anything in Step 0 could not be applied as written.

Finish with: "Phase 1 is ready for review. Share docs/handoff/phase-1-handoff.md with claude.ai for the Phase 2 prompt."
