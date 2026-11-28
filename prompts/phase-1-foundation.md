# Phase 1 prompt · Foundation

Paste everything below the line into Claude Code, opened in the empty `runs` repo after you have copied in this starter kit (CLAUDE.md, docs/, prompts/).

---

Read `CLAUDE.md`, `docs/README.md`, `docs/PHASES.md` and `docs/system-design.md` (sections 3, 6 and 7) before doing anything.

You are starting **Phase 1 · Foundation** of Runs. This phase sets up the whole repository (backend and frontend, the same way the Dosebooks repo is set up: one repo, Docker for local and VPS, Nginx, backups, GitHub Actions) and installs every dependency the later phases need. It builds no ordering, payment or WhatsApp features yet.

## Step 1 — write the spec, then stop

Create `docs/specs/phase-1-foundation.md` from `docs/specs/_TEMPLATE.md`, covering everything in Step 2. List every dependency you plan to install, with the reason for each. Put any choice you are unsure about under "Risks and open questions" with your default. Then STOP and ask me to approve the spec. Do not write application code before I approve.

## Step 2 — build (after approval)

Work on branch `feat/phase-1-foundation` from `dev`.

**Backend (`backend/`)**
- Python 3.12 managed with `uv` (`pyproject.toml` + `uv.lock`). Install now everything the plan needs so later phases do not churn dependencies: fastapi, uvicorn[standard], pydantic-settings, sqlalchemy[asyncio], asyncpg, alembic, geoalchemy2, redis, arq, httpx, structlog, argon2-cffi, pyotp, pyjwt, cryptography, python-multipart, boto3 (S3-compatible storage), sse-starlette, orjson; dev: pytest, pytest-asyncio, respx, ruff, mypy, types packages, pre-commit.
- App factory, `core/config.py` (every setting from env, documented in `.env.example`), async DB session, Alembic (async) with PostGIS enabled, structlog JSON logs with request IDs, RFC 9457 problem+json errors, CORS for the web origin, `/healthz` and `/readyz` (checks DB and Redis).
- arq worker entrypoint with one heartbeat job.
- First migration with only the foundation tables: `admin_users`, `audit_log`, `settings`, `fee_rules`, `markets`, `zones`. Other tables arrive in their phases.
- Admin auth: email + password (argon2) + TOTP enrolment and verification, short-lived access JWT + refresh cookie, roles owner / ops / finance / support / marketing, every admin write recorded in `audit_log`. A CLI command `make seed` creates the owner admin from env and prints the TOTP enrolment URI once.
- Seed data: settings and fee rules from `docs/system-design.md` section 2 (target margin ₦200, message cost ₦14, DVA 1% cap ₦300, transfer fees, stamp duty ₦50 at ₦10,000+, tranche caps T0 10,000 / T1 25,000 / T2 60,000, minimum basket ₦5,000, shopping fee bands, delivery bands); markets Itam and Akpan Andem with placeholder geofences marked TODO; one Uyo zone.
- Tests: health checks, auth (password, TOTP, refresh, role checks), seed idempotency, migrations up and down.

**Web (`web/`)**
- Next.js (App Router, TypeScript strict) with pnpm, Tailwind, shadcn/ui, TanStack Query, Zod, react-hook-form, openapi-typescript (script `pnpm types` reads the backend OpenAPI schema), Playwright for smoke tests. Map library is chosen in Phase 4, not now.
- Route groups `(admin)`, `(agent)`, `(marketing)` and `track/[token]`, each with a placeholder page.
- Theme tokens from the wireframes (`docs/wireframes/html/*.html`): ground #F7F6F1, ink #17201B, primary #075E54, dark #054D44, bright #25D366 (fills only, never behind small white text), tint #DCF8C6, warning #8A4300 on #FCEBD9, critical #9B1C12 on #FBE3E0; Inter for text, Space Grotesk for headings and numbers; 12px card radius.
- Working admin sign-in (email, password, TOTP) against the API, and an empty admin shell with the sidebar from `docs/wireframes/png/overview.png`.
- PWA manifest and service worker stub for the agent portal.

**Infrastructure (same pattern as Dosebooks)**
- `docker-compose.yml` for local development: postgres:16 with PostGIS, redis:7, minio, api, worker, web, with hot reload.
- Multi-stage Dockerfiles for api (also runs the worker) and web (Next.js standalone).
- `deploy/docker-compose.prod.yml`, `deploy/nginx/` (web on `RUNS_WEB_DOMAIN`, API on `RUNS_API_DOMAIN`; default to `runs.kopkad.ng` and `api.runs.kopkad.ng` until the brand domain is decided), and `deploy/README.md` with one-time VPS steps (certificate by webroot, first manual deploy). Use a distinct compose project name, ports and paths (`/opt/runs`) so it can share a VPS with Dosebooks without clashes.
- `scripts/deploy.sh <tag>` (pull, migrate, restart, wait up to 40 seconds for health), `scripts/backup.sh` (pg_dump, keep 14 days) and `scripts/restore.sh`.
- `Makefile` with: setup, up, down, migrate, seed, test, lint, types.

**GitHub**
- Workflows: `ci-api.yml` (ruff, mypy, pytest with Postgres service), `ci-web.yml` (eslint, tsc, build, Playwright smoke), `docker-publish.yml` (on main: push `ghcr.io/ofektom/runs-api` and `runs-web` with `latest` and `sha-<short>` tags), `pr-target-check.yml` (only `dev` may merge into `main`), `deploy.yml` (manual, SSH to the VPS, runs `scripts/deploy.sh <tag>`, environment `production`).
- `README.md` (what Runs is, quick start), `CONTRIBUTING.md` (branches, conventional commits, spec and handoff rules), `docs/CHANGELOG.md`.

**Do not build in this phase:** WhatsApp, parsing, orders, payments, ledger, agents, tracking, or any dashboard screen beyond sign-in and the empty shell.

## Step 3 — hand off

When everything passes, open the PR into `dev`, make sure CI is green, then write `docs/handoff/phase-1-handoff.md` from the template, commit it to the same PR, and finish with:
"Phase 1 is ready for review. Share docs/handoff/phase-1-handoff.md with claude.ai for the Phase 2 prompt."

Also list in the handoff the manual steps I must do myself (GitHub settings, secrets, VPS, DNS), in order.
