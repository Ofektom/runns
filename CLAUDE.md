# CLAUDE.md — Runns

Runns is a WhatsApp-first open-market shopping and errand delivery platform for Uyo, Akwa Ibom State, Nigeria.
Customers order entirely inside WhatsApp (no app, no account). Agents and riders can run orders through the WhatsApp bot (paying their own message cost) or the free mobile web agent portal, and every agent uses the portal for history, wallet and profile. Only customers are limited to WhatsApp.
Platform admins use a Next.js dashboard. Later the same API will serve a full customer web and mobile app.

Read `docs/README.md` first. The design lives in `docs/system-design.md`, the wireframes in `docs/wireframes/`, and the build plan in `docs/PHASES.md`.

## Repository layout

One repo, two apps, shared infra (same pattern as Dosebooks).

```
runs/
  backend/            FastAPI API with an in-process Postgres job worker (Python 3.12, uv)
    app/
      core/           config, db, security, logging, idempotency, errors, storage (R2 backups)
      media/          MediaStore interface + Cloudinary implementation, validation, remote ingest
      auth/           admin auth (password + TOTP), agent auth (magic link, trip tokens)
      channels/       ChannelAdapter interface; whatsapp/ implementation
      conversation/   per-customer conversation state machine + renderers
      parsing/        ParserProvider (LLM list parser), SpeechProvider (English voice)
      catalog/        markets, zones, price index, fee rules
      pricing/        cost-plus service fee, unit economics
      orders/         orders, items, legs, state machine, quotes
      dispatch/       agent matching, offers, hand-offs, rider matching, tracking
      payments/       PaymentProvider (paystack/, monnify/), webhooks, float guard
      escrow/         Split-Milestone Escrow (internal name only)
      ledger/         double-entry accounts, journals, reconciliation
      agents/         onboarding, KYC, tiers, wallets, agent portal API
      disputes/       evidence pack, resolution
      growth/         ref codes, campaigns, Meta Conversions API
      admin/          admin API routers, RBAC, audit log
      jobs/           procrastinate tasks, periodic jobs, retries
    migrations/       Alembic
    tests/
  web/                Next.js (App Router, TypeScript, pnpm)
    app/(admin)/      admin dashboard
    app/(agent)/      agent portal (PWA) incl. Find a rider and Trip mode
    app/track/        public order tracking page
    app/(marketing)/  landing page
  render.yaml         Render blueprint for the API (portable settings only)
  deploy/             render/ (API service setup), vercel/ (web setup), README
  scripts/            backup_to_r2.sh, restore_from_r2.sh (manual runs and restore drills)
  .github/workflows/  ci-api (incl. image build), ci-web, pr-target-check, deploy (post-deploy health check; Render and Vercel build on push to main)
  docs/
    README.md         index of everything below
    PHASES.md         phase plan + the Claude Code / claude.ai handoff protocol
    system-design.md  design + PRD decisions (exported from Claude Docs; do not edit here)
    diagrams/         images used by system-design.md
    prd/              original PRD (PDF)
    wireframes/       png/ and html/ of every screen + README
    specs/            phase specs written by Claude Code (source of truth for what was built)
    handoff/          phase handoff notes for claude.ai
    runbooks/         operational runbooks (move-to-vps.md)
    CHANGELOG.md
```

## How we work: Claude Code builds, claude.ai designs

- claude.ai (the founder's Claude chat) owns the PRD/system design, wireframes and phase prompts. Claude Code owns the code, the specs and the handoffs.
- Work happens in phases (`docs/PHASES.md`). Never start a phase without its prompt, and never build beyond the current phase's scope.
- **Spec first.** For every phase, write `docs/specs/phase-N-<name>.md` from `docs/specs/_TEMPLATE.md`, then STOP and ask the founder to approve it. Build only after approval.
- **Branches:** `dev` is the default branch; `main` is protected and only receives PRs from `dev`. Build each phase on `feat/phase-N-<name>`, open a PR into `dev`, keep commits small and conventional.
- **Handoff.** When the phase is done (or blocked), write `docs/handoff/phase-N-handoff.md` from `docs/handoff/_TEMPLATE.md`, commit it in the phase PR, and end with: "Phase N is ready for review. Share docs/handoff/phase-N-handoff.md with claude.ai for the next prompt."
- If the design or wireframes are wrong or missing something, do not silently invent: record it under "Suggested design changes" in the handoff, choose the simplest safe behaviour, and flag it.
- `docs/system-design.md` and `docs/wireframes/` are updated only by claude.ai (through the founder or a PR). Treat them as inputs; treat `docs/specs/` as the record of what was built.

## Non-negotiable rules

1. **Money is integer kobo** (`BIGINT`). Never floats, never Decimal in storage. Format to naira only at the edge.
2. **Every balance change goes through `ledger`** as a balanced journal (sum of debits = sum of credits). No code updates a balance column directly.
3. **Idempotency**: dedupe WhatsApp `message.id`, Paystack/Monnify `reference`, and every outbound transfer by an `idempotency_key` stored in Postgres before acting.
4. **Webhooks return 200 fast** (< 200 ms): verify signature, persist raw payload, defer a procrastinate job in the same transaction, return. All work happens in the worker.
5. **Verify every webhook signature**: Meta `X-Hub-Signature-256` (HMAC-SHA256 with the app secret), Paystack `x-paystack-signature` (HMAC-SHA512 with the secret key). Reject otherwise.
6. **Order state transitions** go only through `orders.state_machine.transition(order_id, event, actor)`, which takes a row lock (`SELECT ... FOR UPDATE`), validates the transition, writes an `order_events` row, and emits side effects via the outbox. No other code sets `order.status`.
7. **Domain code never imports channel code.** `orders`, `payments`, `ledger`, etc. must not import `channels.whatsapp`. Outbound messages go through `channels.ChannelAdapter`.
8. **Vendors behind interfaces**: `PaymentProvider`, `ParserProvider`, `SpeechProvider`, `KycProvider`, `MapsProvider`. Tests use fakes; no network in unit tests.
9. **Secrets only from environment** via `core.config.Settings` (pydantic-settings). Never commit `.env`. Never log secrets, NIN, full bank numbers, or full phone numbers (mask to last 4).
10. **PII and media**: NIN and bank account numbers are encrypted at the column level. Media goes through `media.MediaStore` (Cloudinary): uploads are server-side and signed (WhatsApp media is downloaded by the backend, then uploaded); receipts, proof-of-delivery photos, KYC/ID images and voice notes are `type="authenticated"` and delivered only through signed URLs that expire within 15 minutes (default 5); product and item images may be public. Store only the `public_id` and metadata, never a URL. Accept only JPEG, PNG or WebP images and Ogg/Opus voice notes (`resource_type="video"`), at most 10 MB, checked by content before upload.
11. **WhatsApp message budget**: customer flow targets 6 business messages per order. Consolidate prompts, summaries and buttons into one message. Log every outbound message with its pricing category in `wa_messages`.
12. **Scope guard**: the bot only handles shopping, orders and Runns questions. Off-topic input gets a short redirect. (Meta bans general-purpose AI chatbots on the Business API.)
13. **All business numbers are configurable** (fees, buffers, SLAs, geofences, thresholds, tranche caps) in `settings` / `fee_rules` tables, never hard-coded.
14. **"Escrow" is an internal word only.** Code, tables and docs may say `escrow` / Split-Milestone Escrow. Customer-, agent- and public-facing copy (bot messages, PWA, tracking page, landing page, templates) must never use it; say "Your money is held safe until you confirm delivery." Add a test that scans user-facing message templates for the word.
15. **Split-Milestone Escrow:** agents never spend their own cash and traders are never registered. Item money is released to the agent in tranches capped by tier (T0/T1/T2), each unlocked by a milestone (M1 market check-in with GPS + live selfie; M2 photo + price proof covering >= 90% of money released so far). Every tranche is a ledger journal into `agent_float:{agent}`; unproven float is netted at completion.
16. **Voice notes are English only.** Non-English or low-confidence audio gets a polite request to type the list. Typed lists may use local item names, resolved through price-index aliases.
17. **Self-funded pricing: the customer pays every cost.** Runns revenue = 15% of shopping + delivery fees + a cost-plus service fee computed per order by `pricing.service_fee(quote)`: collection fee by payment channel from `fee_rules` (web checkout 1.5% + ₦100, the ₦100 waived under ₦2,500, capped ₦2,000; DVA 1% capped ₦300; plus VAT when `vat_bp` > 0) + tranche transfer fees + ₦50 stamp duty per tranche >= ₦10,000 + payout share + 6 customer messages at ~₦14 + AI cost + maps cost (`pricing.maps_cost_kobo`, default 0) − 15% of (shopping + delivery) + target margin (default ₦200), rounded to the nearest ₦10. Tranches are planned on the worst case the dispatch rule allows (T0 caps up to 2 × T0 cap, T1 caps up to 2 × T1 cap, else T2), so a higher-tier agent can only raise the margin. Minimum basket ₦5,000. All rates live in `fee_rules`/`settings`. A unit-economics test asserts, on both collection channels, that every order type lands at ₦200 ± ₦10 and never below ₦190; when the commission alone covers the costs (small basket, long ride) the service fee floors at ₦0 and the order may earn more (founder, 2026-12-04).
18. **Agents choose their channel.** `agents.channel` is `whatsapp` or `pwa`. Both drive the same agent service layer through `ChannelAdapter`. In WhatsApp mode every Runns-originated message to the agent is metered (`wa_messages.billed_to = agent`) and deducted from the next payout as an itemised line; consolidate replies to keep it near 8 per run. WhatsApp-mode proofs use a per-order 3-digit proof code visible in photos plus a location pin; WhatsApp-mode agents are capped at tier T1.
19. **No float assumed.** Paystack credits collections to the transfer balance the next working day. Orders delivered today ("as soon as possible", the default the customer sees first, and later-today slots) are allowed only while open tranche commitments fit within `available_balance - safety_margin` (checked via the balance API) and ordering for today is open (`orders.now_hours`); otherwise the app and the bot offer only "Book ahead" scheduled slots (next day after `orders.next_day_cutoff`). `orders.same_day_enabled` is the master switch. (Founder, 2026-12-03: real-time is the default, booking ahead is the option.)
20. **Live tracking never uses WhatsApp live location** (the Business API does not deliver it). Live positions come only from the rider's Trip mode web page (Geolocation watchPosition + Screen Wake Lock), the latest position upserted into `rider_presence` (PostGIS index for nearest-rider queries) and sampled to `rider_positions`, shown to viewers by polling every 10 seconds on the free tier (Server-Sent Events fed from Postgres LISTEN/NOTIFY return on a VPS). WhatsApp carries links and one-off location pins only, and tracking adds zero customer messages. The agent's or rider's location is visible to the customer only while the order is active, from the start of shopping to delivery (the map never labels a market), and to the foot agent only until hand-off; history is deleted after 30 days.
21. **Free-tier hosting until traction.** The API and its in-process procrastinate worker run on one Render free web service (Frankfurt, 512 MB, `render.yaml`), at `https://runns.onrender.com` (no custom domain until Runns has its own; Render's free plan takes none) and kept awake by a cron-job.org ping to `/healthz` every 5 minutes; the web app runs on Vercel at `https://runns.kopkad.ng` (website at `/`, customer app at `/order`, agent app at `/agent`, admin at `/admin`) and reaches the API through its `/api` rewrite (Production only; previews get 503); Postgres with PostGIS on Supabase Free (eu-west-1) through the session pooler (port 5432) only, never the direct host or the transaction pooler; media on Cloudinary; Cloudflare R2 for database backups (private bucket) and the self-hosted Uyo map tiles (a separate public bucket holding only the Protomaps fallback), nothing else. No proxy in front of Render: trust exactly one proxy hop. Domains live only in env and config (`render.yaml`, `.env.example`, Vercel env, the GitHub variable `API_PUBLIC_URL`), never in app code; `docs/runbooks/switch-domain.md` is the checklist for when the Runns domain arrives. No Redis, no Render Postgres, Key Value or disks, and no platform cron: scheduled work (nightly backup, daily maintenance, later reconciliation) runs as procrastinate periodic tasks. Migrations run in the container entrypoint under an advisory lock. Cap the pools (API ≤ 5, procrastinate ≤ 3). Keep the database under 400 MB (prune raw webhook payloads and location history after 30 days, sample breadcrumbs) and the API process under 400 MB. The host can restart at any time: handle SIGTERM gracefully, make every job idempotent (stalled jobs are retried on startup), and write nothing to disk except `/tmp` scratch. Webhooks, absolute links and other external callers use `Settings.public_base_url` (`API_PUBLIC_URL`, else Render's `RENDER_EXTERNAL_URL`).
22. **Brand: the product is Runns.** The wordmark follows `docs/wireframes/BRAND.md` and is used only for the brand name.
23. **Portability.** The API is stateless and uses no Render-only feature beyond env vars and `render.yaml`. The same image must run unchanged on a plain VPS with Docker (`docs/runbooks/move-to-vps.md`: Docker Compose + Caddy, the env vars, the DNS switch). Don't adopt host-specific features (managed cron, pre-deploy hooks, disks, Render databases) without changing that runbook and this rule.

## Conventions

- Python: FastAPI, Pydantic v2, SQLAlchemy 2.0 async, Alembic, procrastinate, httpx, structlog. Type hints everywhere; `ruff` + `mypy --strict` on `app/`.
- Tests: pytest + pytest-asyncio, a real Postgres via docker-compose for integration tests, `respx` for HTTP fakes. Every state transition and ledger journal has a test.
- API: REST under `/v1`; admin under `/v1/admin`; errors as RFC 9457 problem+json; cursor pagination.
- IDs: UUIDv7. Human order codes: `RN-` + sequence.
- Time: store UTC, display Africa/Lagos.
- Frontend: Next.js App Router, TypeScript strict, Tailwind, shadcn/ui, TanStack Query, Zod. API types generated from the backend OpenAPI schema (`openapi-typescript`). No business logic in components.
- Commits: small, conventional commits. Update `docs/` when behaviour changes.

## Commands

```
make setup         # install backend (uv) and web (pnpm) dependencies, pre-commit hooks
make up            # docker compose (dev): postgres+postgis, seaweedfs (S3, stands in for R2), api (+worker), web
make down          # stop the stack
make migrate       # alembic upgrade head
make seed          # settings, fee rules, markets, zones, owner admin
make test          # backend + web tests
make lint          # ruff + mypy + eslint + tsc
make types         # regenerate web API types from the backend OpenAPI schema
```

## Definition of done for any task

- Tests added and passing; lint and type checks clean.
- Migration included if the schema changed, with downgrade.
- No new hard-coded business numbers.
- Updated OpenAPI schema and regenerated web types if the API changed.
- A short note in `docs/CHANGELOG.md`.
- At the end of a phase: the handoff file is written and the PR into `dev` is open with CI green.
