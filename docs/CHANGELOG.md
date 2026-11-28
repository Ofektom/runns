# Changelog

- 2026-11-27: Starter kit: CLAUDE.md, docs (system design, PRD, wireframes, phase plan, templates), Phase 1 prompt.
- 2026-11-28: Brand renamed to Runns (wordmark in docs/wireframes/BRAND.md); hosting moved to free tiers until traction (Northflank Sandbox, Supabase Free with PostGIS, Cloudflare R2 and DNS; Postgres job queue with procrastinate, no Redis); fixed costs ₦210,000 a month, break-even about 35 orders a day.
- 2026-11-28: Hosting settled: API + in-process worker on Koyeb free (Frankfurt, kept awake by cron-job.org), web on Vercel, Supabase eu-central-1, R2; scheduled work as procrastinate periodic tasks; tracking polls every 10 s on the free tier (SSE returns on a VPS). Replaces Northflank.
- 2026-11-28: Phase 1 foundation built: FastAPI API with in-process procrastinate worker (heartbeat, streamed nightly backup to R2, daily maintenance), admin auth with TOTP and audit log, foundation tables and seed; Next.js web with the Runns wordmark, admin sign-in and empty shell; compose stack (PostGIS 17, SeaweedFS), CI, Koyeb/Vercel deploy guides. Staging deploy pending accounts.
