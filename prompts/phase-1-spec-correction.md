# Phase 1 · spec correction prompt

Received 2026-11-28, after the first draft of `docs/specs/phase-1-foundation.md`. Replaces Northflank with Koyeb + Vercel and answers the spec's open questions.

---

Thanks for the spec. The founder has settled the infrastructure since the Phase 1 prompt, so Northflank is out. Revise docs/specs/phase-1-foundation.md and the Step 0 docs commit as below, list the changes at the top of the spec, then STOP for approval again. Do not start building until I approve.

## 1. Final hosting (replaces every Northflank reference)

| Need | Service (free tier) | How Runns uses it |
| --- | --- | --- |
| API + job worker | Koyeb free instance (new Koyeb account/organisation for Runns), region Frankfurt | One web service: FastAPI with the procrastinate worker in-process (JOBS_MODE=inprocess), exactly as your spec designs it. The free instance has 512 MB RAM, 0.1 vCPU, 2 GB ephemeral disk, one per organisation, and no cron jobs |
| Keep-awake | cron-job.org | GET /healthz every 5 minutes, 24/7. Koyeb's free instance scales to zero after 1 hour without traffic; the ping prevents it |
| Web app | Vercel (Hobby for build and pilot, Pro before public launch) | Next.js from web/, built by Vercel's GitHub integration; preview deployments for PRs |
| Database | Supabase Free, region eu-central-1 (Frankfurt) to sit next to Koyeb | Session-mode pooler (port 5432, IPv4, supports LISTEN/NOTIFY) for both SQLAlchemy and procrastinate |
| Files + backups | Cloudflare R2 | As in your spec |
| DNS | Cloudflare | runns.kopkad.ng → Vercel, api.runns.kopkad.ng → Koyeb |

## 2. What changes in the spec

**Jobs and cron** (Koyeb free has no cron jobs).
- Move the nightly backup and the daily maintenance into procrastinate periodic tasks inside the API: nightly_backup at 01:00 UTC and daily_maintenance at 04:00 UTC (DB size log + cleanup). Phase 3 adds reconciliation as its own periodic task.
- The backup must stream pg_dump -Fc | gzip straight to R2 (boto3 upload_fileobj from the pipe), with no temp file on the 2 GB ephemeral disk. Keep scripts/backup_to_r2.sh and scripts/restore_from_r2.sh for manual runs and restore drills.
- Drop scripts/keepalive.sh: cron-job.org keeps the instance awake, and the worker's minute heartbeat keeps Supabase active.
- /readyz should also report the last successful nightly_backup time (warn only, not fail).

**Resources.**
- Budget the whole API process (FastAPI + worker + periodic tasks) at ≤ 400 MB of the 512 MB, and treat 0.1 vCPU as the norm: one uvicorn process, worker concurrency 1–2, lazy boto3 import, backups niced and streamed.
- Replace the "Expected memory per Northflank service" table with a single Koyeb instance budget, plus the Vercel note.

**Web on Vercel.**
- Remove the web Dockerfile, the app/healthz route and NODE_OPTIONS from Phase 1. Keep output: "standalone" so a VPS move later stays easy.
- Cookies: if Koyeb's free plan allows the custom domain api.runns.kopkad.ng, your SameSite=Strict refresh cookie design stands (same site kopkad.ng). If it does not, use a Vercel rewrite (/api/:path* → the Koyeb URL) so the browser talks to the API same-origin, and keep the cookie Strict. Check this first and state which path you took in the handoff. WhatsApp and Paystack webhooks always go to the API URL directly.

**Deploy and CI.**
- Replace deploy/northflank/ with deploy/koyeb/: README with the one-time setup (new account/organisation, GitHub app, service from backend/Dockerfile, port 8000, health check /healthz, env vars and secrets, custom domain, Frankfurt region, autodeploy on main). Add the Koyeb CLI/koyeb.yaml definition only if it works on the free plan; the README is authoritative.
- Add deploy/vercel/README.md (root web/, env vars, domain, the Hobby → Pro note) and the cron-job.org step to deploy/README.md.
- Koyeb builds from the repo on push to main, so drop docker-publish.yml and GHCR (this also resolves your question 13). Keep a docker build of backend/Dockerfile as a step in ci-api.yml so a broken image is caught before merge.
- deploy.yml becomes a post-deploy check only: on push to main, poll https://api…/healthz until version equals the new GIT_SHA (timeout 10 min).
- RUN_MIGRATIONS_ON_START=true on Koyeb stays, under the advisory lock as you designed.

**Dependencies.**
- Remove sse-starlette for now. Live tracking polls every 10 seconds on the free tier; streaming returns on a VPS.
- Everything else stands, including uuid-utils, openapi-fetch and qrcode.react (approved).

## 3. Answers to your open questions

1. Repo: the founder will create the GitHub repo and send the slug (default runns). Then add the remote, push main, dev and feat/phase-1-foundation, and open the PR.
2. Accounts: your default is approved. The founder creates Koyeb, Supabase, R2, Cloudflare, Vercel and cron-job.org accounts per deploy/README.md and gives you what you need in a git-ignored .env.staging.
3–4. Replaced by Koyeb (above).
5. Region: Koyeb Frankfurt + Supabase eu-central-1.
6. Postgres version: match Supabase. The founder creates the Supabase project first; if it runs 17, use postgis/postgis:17-3.5 (or the matching tag) locally and in CI.
7. Backup format: custom format wrapped in gzip is approved.
8. Two drivers: keep both, as you proposed.
9. Delivery cut-offs: your placeholder bands are approved.
10. Transfer fee: seed Paystack's tiered schedule, not a flat ₦25: ₦10 up to ₦5,000, ₦25 from ₦5,001 to ₦50,000, ₦50 above ₦50,000, plus ₦50 stamp duty at ₦10,000 or more. claude.ai will align the system design.
11. Rounding: "nearest ₦10, half up" is the rule; the code wins. claude.ai will correct the ₦350 sample in the design before Phase 3.
12. session_version: approved.
13. Resolved: no GHCR.
14. Supabase pause: the worker heartbeat covers it.
15. Design doc: the Claude Docs master already describes Koyeb + Vercel + Supabase + R2 + cron-job.org. Make the repo copies match: docs/system-design.md hosting section; CLAUDE.md rule 21: API and in-process worker on Koyeb (kept awake by a cron-job.org ping), web on Vercel, Postgres with PostGIS on Supabase, R2, Cloudflare DNS, no Redis, periodic tasks instead of platform cron; docs/PHASES.md Phase 1 "done when": staging API on Koyeb, web on Vercel.

## 4. Acceptance criteria to update

- Staging on Koyeb: /healthz and /readyz green against Supabase; the web app on Vercel serves sign-in; the owner can sign in.
- nightly_backup (triggered once by hand) produces an object in R2; restore_from_r2.sh restores it into a scratch database.
- The handoff records the API's measured memory and CPU on Koyeb, the backup duration, the DB size after seed, and which cookie path (custom domain or Vercel rewrite) was used.
