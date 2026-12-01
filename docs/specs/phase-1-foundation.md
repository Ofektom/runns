# Phase 1 spec · Foundation

Status: Approved (2026-11-28, by the founder) · Built (2026-11-28) · v3: backend host moved to Render · v4: Vercel DNS, Cloudinary for media · v5: Render is production, no staging (2026-11-28); first deploy waits on accounts · v7: brand update (approved and built 2026-12-01) · v6: interim domains, no custom domain (approved 2026-12-01)
Phase prompt: 2026-11-28 (`prompts/phase-1-foundation.md`), corrected the same day (`prompts/phase-1-spec-correction.md`); brand update prompt 2026-12-01; "Finish Phase 1" prompt 2026-12-01

## Changes in v6 (interim domains, no custom domain)

Prompt: "Finish Phase 1", 2026-12-01, Part A. Written after v7 but numbered v6 as the prompt names it. Built on `feat/phase-1-domain-v6`, PR into `dev`.

Runns has no domain of its own yet. Render's free plan won't take a custom domain, and Runns will not live under `kopkad.ng`. Until the Runns domain arrives:

| | URL |
| --- | --- |
| API | `https://runns.onrender.com` |
| Web | `https://runns.vercel.app` (the Vercel project's production URL) |
| Still allowed | `https://runns.kopkad.ng` and `https://runns.ng` as CORS origins only (the possible future web domains) |

1. **No domain in app code.** Domains live only in env and config: `render.yaml`, `backend/.env.example`, Vercel env and the GitHub variable `API_PUBLIC_URL`. Python and TypeScript under `backend/app/` and `web/` (outside comments and tests) name no host. A test greps `backend/app/` for `kopkad`, `onrender.com` and `vercel.app`.
2. **CORS.** `WEB_ORIGIN` is replaced by:
   - `CORS_ALLOWED_ORIGINS`: comma-separated exact origins. Whitespace is trimmed, trailing slashes stripped, empties dropped. Default `http://localhost:3000`. Production value: `https://runns.vercel.app,https://runns.kopkad.ng,https://runns.ng`. (The founder first asked for a wildcard until one production URL exists, and accepted this explicit list instead, because `*` with credentials is what the startup check refuses.)
   - `CORS_ALLOWED_ORIGIN_REGEX` (optional, default unset): for this project's Vercel preview URLs only. Starlette matches it with `fullmatch`.
   - Credentials stay allowed, so in staging and production `check_production_secrets()` refuses to start when:
     - any listed origin contains `*`;
     - the regex matches any probe origin that isn't ours: `https://evil.vercel.app`, `https://runns-evil.vercel.app`, `https://evil.kopkad.ng`, `https://evil.example`, `https://runns.kopkad.ng.evil.example`. That catches `*`, `.*`, and bare `*.vercel.app` / `*.kopkad.ng` patterns, anchored or not.
   - **`WEB_ORIGIN` is a deprecated alias for one release.** It is used only if `CORS_ALLOWED_ORIGINS` is unset. Startup then logs `deprecated_env_var` once. It is removed in Phase 2.
   - Tests: a listed origin is allowed with credentials, an unlisted one gets no CORS headers, trailing slashes are stripped, `WEB_ORIGIN` still works, a preview regex matches only our previews, and `*` (in either variable) or a bare `*.vercel.app` / `*.kopkad.ng` regex is refused in production.
   - With decision 4.2 (a) below, the browser never calls the API cross-origin in production, so the CORS list is a safety net and the regex stays unset. Previews don't need it either (item 6).
3. **`API_PUBLIC_URL` is optional.** `Settings.public_base_url` returns `API_PUBLIC_URL`, else Render's `RENDER_EXTERNAL_URL` (set at runtime, here `https://runns.onrender.com`), else `http://localhost:8000`, with any trailing slash stripped. Webhook URLs and absolute links (Phase 2 onward) use only this property. Tests cover the three fallbacks.
4. **Decision 4.2 = (a), final for now.** The web app keeps calling `/api` on its own origin, and the Vercel rewrite forwards to `API_PROXY_TARGET=https://runns.onrender.com`.
   - Why: `onrender.com` and `vercel.app` are different sites, so a direct call would make the `SameSite=Strict` refresh cookie cross-site and the browser would drop it.
   - The cookie stays host-only (no `Domain` attribute). `TRUSTED_PROXY_HOPS=1` stays. Admin requests therefore log Vercel's IP (audit log, lockout) until Runns has its own domain; recorded in the handoff and in `switch-domain.md`, whose last step revisits it.
5. **`render.yaml`.** The `domains` entry and `API_PUBLIC_URL` are removed (the fallback gives `RENDER_EXTERNAL_URL`). `WEB_ORIGIN` becomes `CORS_ALLOWED_ORIGINS=https://runns.vercel.app,https://runns.kopkad.ng,https://runns.ng`. `BACKUP_RETENTION_DAYS=30` (the R2 bucket's 35-day lifecycle rule is the safety net). The code default stays 14. `deploy.yml` defaults to `https://runns.onrender.com`; the GitHub variable `API_PUBLIC_URL` overrides it.
6. **Vercel previews must not reach production.**
   - `deploy/vercel/README.md` sets `API_PROXY_TARGET` for the **Production** environment only.
   - The rewrite logic moves from `next.config.ts` into a pure function `web/lib/api-rewrites.ts` (`apiRewrites(env)`):
     - target set → `/api/:path*` → `${target}/:path*` (as now);
     - no target and `VERCEL_ENV=preview` → `/api/:path*` → `/preview-api-unavailable`;
     - otherwise → no rewrite (local dev calls the API directly, as now).
   - `web/app/preview-api-unavailable/route.ts` answers every method with **503** `application/problem+json`: "This preview deployment has no API. Previews show the UI only; use the production URL to sign in." The sign-in form shows the problem's message (it already shows API errors).
   - Tests (vitest, existing `web/tests/` setup in a new `api-rewrites.test.ts`, since this is new code): the three branches, and the route's status, content type and body.
7. **Docs.** CLAUDE.md rule 21 (Render URL, no custom domain, no Vercel DNS step; webhooks use `API_PUBLIC_URL`'s host), `deploy/README.md`, `deploy/render/README.md`, `deploy/vercel/README.md`, `render.yaml` comments, the hosting rows of `docs/system-design.md` (the founder asked for this edit), `docs/runbooks/move-to-vps.md` (Caddy site and DNS switch use the future Runns domain), the handoff §7 setup steps (`onrender.com` and the Vercel URL; no Vercel DNS step), the `next.config.ts` comments, §3.2/§3.4/§3.11 of this spec (read v6 over them), and `docs/CHANGELOG.md`.
   - **New `docs/runbooks/switch-domain.md`**: the checklist for when the Runns domain arrives: DNS records; a Render custom domain (needs a paid plan) or the VPS move; the Vercel domain; `CORS_ALLOWED_ORIGINS` (keep only the real web origin); `API_PROXY_TARGET`; the GitHub variable `API_PUBLIC_URL` and `render.yaml`'s `API_PUBLIC_URL`; cron-job.org; Meta and Paystack webhook URLs; then revisit 4.2 (b) once API and web share a site.

**Found while building v6:** `deploy.yml` failed on every `main` push. It polled the unresolvable custom domain, and it waited for the pushed commit even when the push didn't touch `backend/`, which `render.yaml`'s `buildFilter` never redeploys (PR #12 was web-only, so Render still served PR #9's commit). Now it waits for the commit only when the push changed `backend/`, and always checks `/readyz`, retrying for 3 minutes while a sleeping instance wakes.

**Found in the production checks (2026-12-01):**
- **Render was down overnight** (30 Nov 21:30 to 1 Dec 05:10 UTC; it affected every app on Render). cron-job.org disabled the keep-awake job after 3 failures, so the instance kept sleeping and the 01:00 backup was missed. Fix: `heartbeat` now calls `app.jobs.catchup.ensure_recent_backup()`, which queues one `nightly_backup` when the last success is older than `BACKUP_STALE_HOURS`, none is queued or running, and no attempt was made in the last `BACKUP_CATCHUP_RETRY_MINUTES` (60). Tests in `tests/test_jobs_and_migrations.py`.
- **Render's free plan shows no memory or CPU metrics** (bandwidth only). The API now logs its own through `app.ops.procstats`: `api_started`, `process_stats` in daily maintenance (idle, 04:00 UTC), and `backup_started`/`backup_finished` (current and peak RSS, peak RSS of pg_dump/gzip, CPU seconds used). Read them in Render → Logs.

**Cloudinary folder (founder, 2026-12-01):** `CLOUDINARY_FOLDER=runns` on Render instead of `runns/production`. The Cloudinary environment holds production media only, so there is no environment sub-folder, and local development never uses its credentials. The code default stays `runns/dev`, so a misconfigured local run can't write into `runns/`.

**Unchanged:** the `/api` rewrite and cookie path `/api/v1/admin/auth`, one trusted hop, and the rest of rule 21. No migration, no API schema change (OpenAPI unchanged, so no type regeneration).

**Decisions on handoff §4 (founder, 2026-12-01):** 4.2 (a) as above; 4.3 match Supabase's Postgres major for the restore drill; 4.4 confirmed (`runns-api` is the workspace's only free service); 4.5 default (watch Cloudinary usage in its console); 4.6 stay on Vercel Hobby for the pilot.

**Production checks (Part B, after the PR merges):** merge flow feature → `dev` → `main`; `/healthz` on Render shows the new `main` commit and `deploy.yml` passes; seed production; owner signs in with TOTP on `https://runns.vercel.app`; `/readyz` shows the last backup; `nightly_backup` triggered once by hand, the object confirmed in R2, the restore drill into a scratch DB on Supabase's Postgres major; one real Cloudinary upload of a private kind, a signed URL that works then expires, the test asset deleted; Render memory and CPU at idle and during the backup, backup duration, DB size after seed.

**Approved** by the founder on 2026-12-01, with the CORS list above.

## Changes in v7 (brand update)

Design source: `docs/wireframes/png/brand.png`, `html/brand.html` (loader keyframes) and `BRAND.md`, merged into `dev` in PR #10. The founder compared the design with this spec's first draft and chose per point on 2026-12-01: loader sizes and the dark splash from the design, `manifest.ts` `background_color` changed to green, `BRAND.md` kept with additions, and the accent `#1DA851` kept. Built on `feat/phase-1-brand-v7` and merged into `dev` through a PR. (v6, the interim-domain change, was written after v7; see above.)

1. **Wordmark with an accent "n".**
   - New tokens in `globals.css`:
     - `--accent-on-light: #1DA851`;
     - `--accent-on-dark: #25D366`.
     - Both are also exposed to Tailwind as `accent-on-light` / `accent-on-dark`.
   - `<Wordmark size tone />`. `tone` is `"light"` (default) or `"dark"`, and it replaces the free `color` prop:

     | tone | letters | 4th letter (second "n") | use on |
     | --- | --- | --- | --- |
     | `light` | ink `#17201B` | `#1DA851` | ground, white cards |
     | `dark` | cream `#FBF8F0` | `#25D366` | primary `#075E54` |

   - The per-letter tilts and offsets stay exactly as in BRAND.md. They move into CSS variables (`--r`, `--y`) on each letter, so the wordmark and the loader share one table.
   - **The wordmark is the logo.** `LogoTile` is deleted, and each place shows the wordmark alone:

     | Where | Size | Tone |
     | --- | --- | --- |
     | Admin sidebar | 24px | light |
     | Admin sign-in | 30px | light |
     | Agent PWA header | 24px | light |
     | Landing header | 30px | dark |
     | Tracking header | 22px | dark |

     The tracking header letters change from white to cream.
   - `docs/wireframes/BRAND.md` keeps the design's text from PR #10, with these additions approved by the founder:
     - Sizes table rows: admin sign-in 30px light; agent PWA header 24px light.
     - The CSS tokens: `--accent-on-light`, `--accent-on-dark`.
     - The PWA splash: dark tone on `#075E54`, with the manifest background green.
2. **Icons drawn from glyph outlines.** No icon file contains `<text>`, because favicons and app icons can't load web fonts.
   - **Generator**: `scripts/brand/build_icons.py`, committed, run with `uv run scripts/brand/build_icons.py`. It is a uv inline-dependency script using `fonttools` and `resvg-py`, so it adds nothing to the backend or web dependencies.
     - **Font**: `scripts/brand/fonts/Gluten[slnt,wght].ttf` from google/fonts, committed with its `OFL.txt`. The script pins it to `wght=700, slnt=0` with fontTools' instancer.
     - **Layout**: it reproduces the CSS layout. Advance widths plus `0.03em` letter-spacing; each letter is rotated about the centre of its 1em line box, then nudged by its `--y`.
     - **Output**: SVG `<path>` elements, and PNGs rasterised from those SVGs with resvg.
     - The outputs are committed, so builds never run Python. Re-running the script is deterministic.
   - **Files**:

     | File | What |
     | --- | --- |
     | `web/public/icons/icon.svg`, `icon-192.png`, `icon-512.png` | Full wordmark (dark tone: cream letters, `#25D366` n) centred on a `#075E54` rounded square (radius 22% of the edge) |
     | `web/public/icons/icon-maskable-512.png` | Full-bleed `#075E54` square; the wordmark fits inside the central 80% safe-zone circle |
     | `web/app/apple-icon.png` | 180px, full-bleed square (iOS rounds the corners itself) |
     | `web/app/icon.svg`, `web/app/icon1.png` (32px), `web/app/icon2.png` (16px) | Favicon: the accent "n" alone, `#25D366` on a `#075E54` rounded tile, rotated 7deg |
     | `docs/brand/whatsapp-profile.png` | 640×640, full-bleed `#075E54`, wordmark centred with its bounding box inside a circle of 84% of the edge, so it survives WhatsApp's circle crop. The founder uploads it to Meta |

   - **`manifest.ts`**: `theme_color #075E54` and `background_color #075E54`. The prompt said `#F7F6F1`; the founder chose green on 2026-12-01, so the phone's own launch splash and the in-app splash are one continuous green. It also lists the icons 192, 512 and maskable 512 (`purpose: "maskable"`). The SVG stays as `any`.
3. **`<RunnsLoader size tone />`**, in `web/components/brand/runns-loader.tsx` with its CSS in `globals.css`. It uses CSS keyframes only, no JS animation library and no JS timers.
   - **One 2.4s loop per letter.** Each letter is delayed 0.1s more than the one before it, so the drop and the sink travel as a wave:
     1. Each letter drops from about -0.9em while fading in.
     2. It overshoots its `--y` by about 0.12em and over-rotates its `--r` by about 3deg.
     3. It settles into its tilt by about 25% of the loop.
     4. Around 40–60% of the loop, the accent n alone hops (about -0.35em) and wiggles (±10deg about its `--r`), on an inner span so the transforms don't fight.
     5. From about 80%, every letter sinks about 0.3em and fades to 0, ready for the next loop.
   - **300ms delay.** The root starts invisible and is revealed by a 0s animation with a 300ms delay (`animation-fill-mode: both`). Fast loads never flash it, and no JS is needed.
   - **Accessibility**: `role="status"` with `aria-label="Loading"`; the letters are `aria-hidden`. Under `prefers-reduced-motion: reduce`, the letters stay at their tilts and the word only pulses opacity (no transform animation). The 300ms reveal is kept.
   - **Sizes** (BRAND.md): a `size` prop in px, default 72 (full page and splash); about 28 for inline panels.
   - **Keyframes**: follow `docs/wireframes/html/brand.html`.
   - **Used in**:

     | Where | How |
     | --- | --- |
     | `app/loading.tsx` | New. Full page, centred, light tone |
     | Admin session check | `AdminShell`'s "Loading…" text becomes a centred full-page loader |
     | `app/(agent)/agent/loading.tsx` | New. The in-app PWA splash: full screen on `#075E54`, dark tone, 72px. It follows the OS launch splash (manifest icon on the green `background_color`), so a launch goes green → green → the light app |
     | Tracking page | The `Suspense` fallback "Loading…" becomes the inline loader (size 28) |

4. **Tests.**
   - **Unit (new tier, vitest)**:
     - Add `vitest` as a web dev dependency and a `pnpm test:unit` script. CI runs it in `ci-web`.
     - Components are rendered with `react-dom/server`, so no jsdom or Testing Library is needed.
     - **Tone test**: the 4th letter of `<Wordmark>` and `<RunnsLoader>` uses `var(--accent-on-light)` for `tone="light"` and `var(--accent-on-dark)` for `tone="dark"`. No other letter uses an accent colour. Both keep `role` and `aria-label`.
     - **Icon test**: walks `public/` and `app/` and fails if any `.svg` contains a `<text` element.
   - **Playwright, on the sign-in page and the admin shell** (after the mocked sign-in):
     - The test reads the computed colour of each wordmark letter on the rendered page: ink, with only the second n in `#1DA851`.
     - A screenshot of each page is attached to the Playwright report for review.
     - *Changed while building (founder, 2026-12-01):* the screenshots are not compared with saved images (`toHaveScreenshot`). Saved images are OS-specific (CI runs Linux, local runs macOS), and generating Linux ones locally ran out of memory. The colour check proves the accent n on any OS without saved images.
   - **Existing tests**: the existing smoke tests still pass. `pnpm check:copy` still passes. The test that the manifest is served also asserts the 192, 512 and maskable icons, and that each one returns 200.
5. **Docs.** The §3.8 bullets on the wordmark, the logo tile and the PWA (read v7 over them), `docs/CHANGELOG.md`, and the Phase 1 handoff.

**Noted (also in the handoff):**
- **Accent contrast.** `#1DA851` on ground `#F7F6F1` is 2.87:1; it is 3:1 only on white. The founder kept it (2026-12-01): logotypes are exempt, and the accessible name comes from `aria-label`.
- **WhatsApp crop.** The WhatsApp profile photo is a full-bleed square, not a rounded tile, because WhatsApp crops it to a circle.

## Changes made while building

Recorded in `docs/handoff/phase-1-handoff.md` §3:

- Local S3 is **SeaweedFS**, not MinIO: MinIO's images are no longer freely pullable from Docker Hub or quay.io.
- The compose database is published on host port **5433**, to avoid clashing with a locally installed Postgres.
- Alembic runs on the **psycopg** async driver, not asyncpg: procrastinate's schema is a multi-statement script that asyncpg's prepared statements cannot run.
- The API image is ~507 MB, not ≤ 250 MB. The runtime venv is ~100 MB; the rest is the Python base and Debian's `postgresql-client-17`, which pulls in Perl. This is a disk cost only, not RAM.

## Changes in v5 (Render is production)

There is no staging environment. The Render service is production (`APP_ENV=production`, `CLOUDINARY_FOLDER=runns/production`) until traction justifies a managed VPS such as Vultr (`docs/runbooks/move-to-vps.md`). Every "staging deployment" below means this production deployment. Vercel preview deployments talk to the production API.

## Changes in v4 (Vercel DNS, Cloudinary media)

1. **DNS moves to Vercel DNS** (no Cloudflare).
   - `runns.kopkad.ng` is the Vercel project's domain.
   - `api.runns.kopkad.ng` is a CNAME to the Render host; Render issues its certificate.
   - There is no proxy in front of Render, so the API trusts exactly **one** proxy hop (`TRUSTED_PROXY_HOPS=1`, Render).
   - All docs and runbooks that mentioned Cloudflare DNS are updated.
2. **Media moves to Cloudinary**; R2 stays for database backups only.
   - Configured by `CLOUDINARY_URL`, or `CLOUDINARY_CLOUD_NAME` + `CLOUDINARY_API_KEY` + `CLOUDINARY_API_SECRET`.
   - `S3_BUCKET_MEDIA` is removed; `S3_*` remain for `S3_BUCKET_BACKUPS`.
   - A `MediaStore` interface with a Cloudinary implementation (§3.13), so the provider can be swapped.
   - Uploads are server-side only and signed with the API secret.
   - WhatsApp media is downloaded by the backend (in memory, size-capped), then uploaded.
   - Receipts, proof-of-delivery photos, KYC/ID images and voice notes are `type="authenticated"`. They are delivered only through signed URLs that expire in ≤ 15 minutes (default 5 minutes, as CLAUDE.md rule 10 already required). Product and item images are public.
   - The database stores only the `public_id` and resource metadata, never a URL.
   - Limits are checked before upload:
     - ≤ 10 MB per file;
     - images only JPEG, PNG or WebP, checked by their bytes, not the declared type;
     - voice notes only Ogg/Opus, uploaded as `resource_type="video"` (Cloudinary's type for audio).
   - Tests mock the Cloudinary client; there are no network calls in CI.

## Changes in v3 (backend host: Render)

The API moves to Render. Everything else stands: Supabase eu-central-1 with PostGIS, Cloudflare R2 (backups) and DNS (v4: DNS moved to Vercel), Vercel for web, procrastinate in-process, the streamed nightly backup and the ≤ 400 MB budget.

1. **Host.** A Render free web service in Frankfurt, in a workspace used only for Runns.
   - It deploys from GitHub using `backend/Dockerfile`, with auto-deploy on `main`.
   - A `render.yaml` blueprint at the repo root (plan free, region frankfurt, `healthCheckPath: /healthz`) defines it.
   - It uses no Render Postgres, Key Value or disks.
2. **Port and process.** Uvicorn binds `0.0.0.0:$PORT` (Render sets `PORT`) and runs 1 worker. The instance has 512 MB RAM; the budget stays ≤ 400 MB.
3. **Migrations.** The free plan has no pre-deploy command and no shell, so the entrypoint runs `alembic upgrade head` before uvicorn starts.
   - It is guarded by a Postgres advisory lock.
   - A failed migration makes the container exit non-zero, so Render keeps the previous deploy.
4. **Spin-down.** Free services sleep after 15 minutes without traffic, so cron-job.org calls `GET /healthz` every 5 minutes.
   - `/healthz` stays cheap (no DB call) and returns `{status, version}`, with the version taken from `RENDER_GIT_COMMIT`.
   - `/readyz` checks the DB and the worker, for manual and CI checks.
5. **Restarts at any time.**
   - SIGTERM is handled gracefully: uvicorn finishes in-flight requests (10 s), then the lifespan stops the procrastinate worker cleanly (running jobs get 15 s). This fits Render's 30 s shutdown window.
   - Every job is idempotent (rule added to CLAUDE.md).
   - On worker start, and on every heartbeat, jobs left `doing` by a worker that stopped heartbeating are retried.
   - Webhook handlers (Paystack, WhatsApp; Phase 2–3) stay idempotent, deduplicated by event ID (CLAUDE.md rule 3).
6. **Filesystem.** It is ephemeral, and nothing is written to local disk except `/tmp` scratch. The backup streams straight to R2.
7. **Database.** Supabase's session pooler (port 5432) only: never the direct host (IPv6-only) or the transaction pooler (6543, which breaks LISTEN/NOTIFY).
   - Pools are capped: API ≤ 5 (4 + 1 overflow), procrastinate ≤ 3, including its LISTEN connection.
   - Settings refuse larger values, and staging/production refuse a direct or transaction-pooler URL.
8. **Domain.** `api.runns.kopkad.ng` is a Render custom domain: a CNAME to the `onrender.com` host (in Vercel DNS since v4), with the certificate issued by Render.
   - Paystack and Meta webhooks use the custom domain, never the `onrender.com` URL.
   - The web app keeps reaching the API through Vercel's `/api` rewrite, now pointed at `https://api.runns.kopkad.ng`. This was proven end to end in v2: it keeps the refresh cookie first-party and needs no CORS.
9. **CI.** `deploy.yml` deploys nothing. After a push to `main` it polls `https://api.runns.kopkad.ng/healthz` until `version` equals the pushed commit SHA (10-minute timeout), then calls `/readyz`.
10. **Portability.** CLAUDE.md gains a rule: the API is stateless and uses no Render-only feature beyond env vars and `render.yaml`; the same image runs unchanged on a VPS with Docker.
    - `docs/runbooks/move-to-vps.md` covers Docker Compose + Caddy, the env vars and the DNS switch.
    - It replaces `deploy/vps/README.md`.
11. **Files.** `deploy/render/README.md` replaces the old host's guide. `GIT_SHA` is no longer baked into the image: the version comes from `GIT_SHA` if set, else `RENDER_GIT_COMMIT`.

## Changes in v2 (from the spec correction prompt)

Hosting moved off Northflank to free tiers (a container host for the API, superseded by Render in v3; Vercel for web; Supabase; R2). Scheduled work became procrastinate periodic tasks, with the backup streamed to R2. The ≤ 400 MB budget was set, and argon2 was tuned for a small CPU. The web Dockerfile was dropped and the Vercel `/api` rewrite added. Image publishing to GHCR and `sse-starlette` were removed. The transfer fee became Paystack's tiered schedule. v1's open questions were answered.

## 1. Goal

Stand up the Runns repository so every later phase only adds domain code. That means:

- a FastAPI API with an in-process Postgres job worker and periodic tasks;
- a Next.js web app with working admin sign-in (email, password, TOTP) and an empty admin shell showing the new wordmark;
- a local Docker stack, CI, streamed nightly backups to R2, and a production deployment: API on Render, web on Vercel, database on Supabase.

It works when the PHASES.md "done when" holds:

- `make setup && make up` works on a clean machine;
- CI is green on the PR;
- the production API on Render answers `/healthz` and `/readyz` against Supabase;
- the web app on Vercel serves sign-in and an owner admin signs in with TOTP;
- `make seed` loads settings, fee rules, markets and zones.

## 2. Scope

In scope:
- **`backend/`**:
  - app factory, config, DB, logging, errors, health;
  - procrastinate worker and periodic tasks (heartbeat, nightly backup, daily maintenance);
  - first migration, admin auth with roles and audit log;
  - seed and CLI;
  - `Dockerfile` (built by Render).
- **`web/`**: Next.js app with route groups, theme tokens, `<Wordmark />` and `<LogoTile />`, admin sign-in, empty admin shell, PWA manifest and service-worker stub. Built by Vercel, so there is no Dockerfile.
- **Local**: `docker-compose.yml` (PostGIS, SeaweedFS, api with worker, web), Makefile, `.env.example`, pre-commit.
- **Deploy**: `render.yaml` (blueprint), `deploy/README.md`, `deploy/render/README.md`, `deploy/vercel/README.md`, `docs/runbooks/move-to-vps.md`, `scripts/backup_to_r2.sh`, `scripts/restore_from_r2.sh`.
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
      storage.py       R2/S3 client for backups (boto3 imported lazily)
    media/
      store.py         MediaStore interface, MediaKind policies, StoredMedia (public_id + metadata, no URL)
      validation.py    size cap and content sniffing (JPEG/PNG/WebP, Ogg/Opus)
      cloudinary_store.py  Cloudinary implementation (signed server-side uploads, expiring signed URLs)
      ingest.py        download WhatsApp/remote media in memory (size-capped), validate, upload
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
| `GIT_SHA` | – | Build version returned by `/healthz`. If unset, `RENDER_GIT_COMMIT` (set by Render at runtime) is used; else `dev` |
| `DATABASE_URL` | `postgresql+asyncpg://runns:runns@db:5432/runns` | SQLAlchemy (asyncpg) |
| `JOBS_DATABASE_URL` | same DB, `postgresql://…` | procrastinate (psycopg) and `pg_dump`. Session-mode pooler on Supabase |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `4` / `1` | SQLAlchemy pool; the sum is capped at 5 (settings refuse more) |
| `JOBS_POOL_MAX` | `3` | procrastinate psycopg pool, including its LISTEN connection; capped at 3 |
| `JOBS_MODE` | `inprocess` | `inprocess` / `external` / `off` (tests) |
| `JOBS_CONCURRENCY` | `2` | So the heartbeat never waits behind a running backup |
| `JOBS_HEARTBEAT_MAX_AGE_SECONDS` | `180` | `/readyz` fails if no heartbeat succeeded within this |
| `BACKUP_ENABLED` | `false` (dev), `true` (Render) | Registers `nightly_backup` |
| `BACKUP_STALE_HOURS` | `26` | `/readyz` adds a `backup_stale` warning past this (still 200) |
| `BACKUP_CATCHUP_RETRY_MINUTES` | `60` | *(v6)* The heartbeat queues a missed backup (last success older than `BACKUP_STALE_HOURS`, nothing queued or running); after an attempt it waits this long before trying again |
| `BACKUP_RETENTION_DAYS` | `14` | Prune backups older than this *(v6: `30` on Render)* |
| `DB_SIZE_WARN_MB` | `400` | `daily_maintenance` logs a warning above this (VPS trigger) |
| `RUN_MIGRATIONS_ON_START` | `true` (image default; compose dev overrides the entrypoint) | Entrypoint runs `alembic upgrade head` under a Postgres advisory lock before uvicorn; a failure exits non-zero |
| `WEB_ORIGIN` | `http://localhost:3000` | CORS allow-origin for local dev (web on :3000 calling :8000 directly). Unused in production, where the browser is same-origin through the rewrite *(v6: replaced by `CORS_ALLOWED_ORIGINS` and `CORS_ALLOWED_ORIGIN_REGEX`; deprecated alias for one release)* |
| `API_PUBLIC_URL` | `http://localhost:8000` | `https://api.runns.kopkad.ng`: webhooks and the keep-awake ping use the custom domain, never the `onrender.com` URL *(v6: optional; falls back to `RENDER_EXTERNAL_URL`, then `http://localhost:8000`; unset on Render)* |
| `REFRESH_COOKIE_PATH` | `/v1/admin/auth` (dev) | `/api/v1/admin/auth` on staging and production, because the browser sees the `/api` prefix |
| `TRUSTED_PROXY_HOPS` | `0` (dev), `1` (staging/production) | `X-Forwarded-For` hops to trust for the client IP in audit and lockout: exactly one, Render's proxy (no Cloudflare in front) |
| `JWT_SECRET` | dev value | HS256 signing key |
| `ACCESS_TOKEN_TTL_SECONDS` / `REFRESH_TOKEN_TTL_SECONDS` | `900` / `604800` | 15 min / 7 days |
| `FIELD_ENCRYPTION_KEYS` | dev key | Comma-separated Fernet keys (first encrypts, all decrypt) |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_SECONDS` | `5` / `900` | Admin lockout |
| `OWNER_EMAIL` / `OWNER_PASSWORD` / `OWNER_NAME` | – | `make seed` creates the owner admin |
| `S3_ENDPOINT_URL` / `S3_REGION` / `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` / `S3_BUCKET_BACKUPS` | SeaweedFS in dev, R2 in prod | Database backups only (`S3_BUCKET_MEDIA` removed in v4) |
| `CLOUDINARY_URL` | – | `cloudinary://<api_key>:<api_secret>@<cloud_name>`; or set the three below |
| `CLOUDINARY_CLOUD_NAME` / `CLOUDINARY_API_KEY` / `CLOUDINARY_API_SECRET` | – | Alternative to `CLOUDINARY_URL` |
| `CLOUDINARY_FOLDER` | `runns/dev` | Folder prefix for every upload (`runns/production` on Render) *(v6: `runns` on Render; the Cloudinary environment holds production media only)* |
| `MEDIA_MAX_BYTES` | `10485760` | Largest accepted file (10 MB), checked before upload and while downloading |
| `MEDIA_SIGNED_URL_TTL_SECONDS` | `300` | Lifetime of signed URLs for authenticated media; settings refuse more than 900 (15 min) |
| `LOG_LEVEL` | `INFO` | |

Web (Vercel env):

| Var | Purpose |
| --- | --- |
| `NEXT_PUBLIC_API_BASE` | `/api` on Vercel; `http://localhost:8000` in local dev |
| `API_PROXY_TARGET` | `https://api.runns.kopkad.ng`, used by the `/api/:path*` rewrite in `next.config.ts`. When unset, no rewrite is added *(v6: `https://runns.onrender.com`, Production only; previews without it get a 503)* |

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
| GET | `/healthz` | public | Process up, no DB call; `{status, version}`. Render's health check and the cron-job.org ping hit this |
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
- **Cookie path (Vercel rewrite)**: the browser calls `/api/...` on `runns.kopkad.ng`, and Vercel proxies to `https://api.runns.kopkad.ng`. The cookie is first-party on the web host, and no CORS is needed. A custom API domain (with CORS) becomes possible later on a paid plan or a VPS; only env vars change. *(v6: the web host is `runns.vercel.app` and the target `https://runns.onrender.com`; decision 4.2 (a).)*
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
- **`<Wordmark size color />`**: one `role="img" aria-label="Runns"` element with five `aria-hidden` letters using the BRAND.md transforms. **`<LogoTile />`**: a rounded square with a single "r" at -8deg. *(v7: `tone` replaces `color`, and `LogoTile` is removed.)*
- **Sign-in**: email + password, then a TOTP step. First sign-in shows a QR code (`qrcode.react`, client-side) plus the code field. The access token lives in memory; on reload the app calls `/refresh`. The guarded `(admin)` layout redirects to sign-in.
- **Empty admin shell**: sidebar from `overview.png` with the logo tile, the 24px ink wordmark and "Admin · Uyo". Nav: Overview, Live orders, Disputes, Agents & KYC, Finance, Pricing index, Growth, Settings, all disabled except Overview ("Phase 5"). Footer shows the admin and role, plus Sign out. The main area has an Overview heading and an empty state.
- **PWA**: `manifest.webmanifest` (name "Runns", theme `#075E54`, background `#F7F6F1`, icons from the logo tile, scope `/agent`) and `public/sw.js` (install/activate stub). *(v7: background `#075E54`, icons drawn from glyph paths.)*
- **Copy guard**: `pnpm check:copy` fails on "escrow" in user-facing web source (rule 14).

### 3.9 Resource budget

**Render free web service** (512 MB RAM, a fraction of a CPU, ephemeral filesystem, sleeps after 15 minutes idle). Budget: ≤ 400 MB for the whole container.

| Part | Expected memory | How it stays small |
| --- | --- | --- |
| uvicorn + FastAPI + SQLAlchemy + procrastinate (idle) | ~140 MB | One process, no `--workers`; boto3 and the Cloudinary SDK imported lazily (only by backup and media code) |
| Requests + jobs (normal load) | +20–40 MB | Worker concurrency 2; argon2 at 19 MiB per hash |
| `nightly_backup` (01:00) | +40–60 MB for its duration | `pg_dump` and `gzip` subprocesses + an 8 MB upload buffer, niced |
| **Expected peak** | **~250 MB** | About 150 MB of headroom under the 400 MB budget |

- **CPU**: 0.1 vCPU is the norm. The heavy moments are startup with migrations (expected 10–30 s, inside Render's health-check window), the argon2 hash at sign-in (~0.3–0.6 s), and the nightly dump (seconds now, minutes near 400 MB; niced so requests keep priority). Measured values go in the handoff.
- **Disk**: nothing written except logs to stdout. Media is held in memory (≤ 10 MB per file) and uploaded to Cloudinary; nothing touches disk.
- **Vercel**: Next.js runs on Vercel's serverless/edge runtime, so there is no memory to budget on our side. Build minutes and bandwidth stay well inside Hobby at pilot volume. Vercel Hobby is for non-commercial use, so plan the move to Pro before public launch (founder decision; cost note in §6, Q1).

**Supabase connections** (Free, session pooler): SQLAlchemy 5 + 2, procrastinate 3 + 1 listener, `pg_dump` 1, so at most 12. That is under the default session pool size of 15; verify in the dashboard.

**Staying under 500 MB**:

- **After seed**: about 15 MB (PostGIS `spatial_ref_sys` and catalogs), measured in the handoff.
- **Retention** (each rule lands in `daily_maintenance` with its table):
  - finished jobs: 7 days;
  - raw webhook payloads: 30 days;
  - WhatsApp status callbacks: update `wa_messages`, no raw rows;
  - rider breadcrumbs: sampled about every 60 s, kept 30 days;
  - media: Cloudinary `public_id` and metadata only, never URLs or blobs.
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
2. **Cloudflare R2**: bucket `runns-backups` (private), plus an API token scoped to it (backups only).
   **Cloudinary**: a product environment for Runns; copy the API environment variable (`CLOUDINARY_URL`). Media folders are `runns/<env>/…`.
3. **GitHub**: repo `ofektom/runns` (slug from the founder), `dev` as default branch, `main` protected (PR from `dev` only, CI required).
4. **Render** → `deploy/render/README.md`: a workspace used only for Runns. Create the service from the `render.yaml` blueprint (free web service, Frankfurt, Docker from `backend/Dockerfile`, health check `/healthz`, auto-deploy on `main`). Fill in the secret env vars. *(v6: no custom domain.)* No Render Postgres, Key Value or disks.
5. **Vercel** → `deploy/vercel/README.md`: import the repo with root `web/`; env vars (`NEXT_PUBLIC_API_BASE`, `API_PROXY_TARGET`); domain `runns.kopkad.ng`; previews for PRs; Hobby now, Pro before public launch. *(v6: `runns.vercel.app`, Hobby for the pilot.)*
6. **Vercel DNS** (the domain's nameservers point at Vercel): `runns.kopkad.ng` is added to the Vercel project; `api.runns.kopkad.ng` is a CNAME → the service's `onrender.com` host. Render issues the API certificate. *(v6: no DNS step.)*
7. **cron-job.org**: `GET https://api.runns.kopkad.ng/healthz` every 5 minutes, 24/7 (Render's free service sleeps after 15 idle minutes), with failure email to the founder. *(v6: `https://runns.onrender.com/healthz`.)*
8. **First deploy**: push to `main` (Render + Vercel build), run `make seed` against production from a laptop with `.env.production`, then sign in.
9. **Backup drill**: run `scripts/backup_to_r2.sh`, then `scripts/restore_from_r2.sh` into a scratch local database.
10. **VPS upgrade triggers** (database over 400 MB, API over 70% CPU for a week, or about 35 orders a day) and a pointer to `docs/runbooks/move-to-vps.md`.

`render.yaml` sits at the repo root, where Render looks for a blueprint. It uses only portable settings: Docker build, env vars and the health-check path.

### 3.12 GitHub

- **`ci-api.yml`**: uv, ruff, mypy --strict, pytest with a PostGIS service (same major as Supabase), the `openapi.json` drift check, and `docker build` of `backend/Dockerfile` (no push).
- **`ci-web.yml`**: pnpm, eslint, tsc, `check:copy`, `next build`, and Playwright smoke (Chromium, API mocked).
- **`pr-target-check.yml`**: a PR into `main` must come from `dev`.
- **`deploy.yml`**: deploys nothing. On push to `main` it polls `https://api.runns.kopkad.ng/healthz` until `version` equals the pushed commit SHA (timeout 10 min), then calls `/readyz`. *(v6: default `https://runns.onrender.com`.)*
- **Docs**: `README.md` (what Runns is, quick start), `CONTRIBUTING.md` (branches, conventional commits, spec → approval → build → handoff).

### 3.13 Media storage (Cloudinary)

R2 holds database backups only. Media goes through `app.media`.

**Policies (`MediaKind`):**

| Kind | Delivery | Allowed content | Folder |
| --- | --- | --- | --- |
| `product_image`, `item_image` | public (`type="upload"`) | JPEG, PNG, WebP | `runns/<env>/public/...` |
| `receipt`, `proof_of_delivery`, `kyc_document` | **authenticated** | JPEG, PNG, WebP | `runns/<env>/private/...` |
| `voice_note` | **authenticated** | Ogg/Opus, `resource_type="video"` | `runns/<env>/private/voice` |

**Interface:**

```python
class MediaStore(Protocol):
    def upload(self, data: bytes, kind: MediaKind, *, declared_type: str | None = None) -> StoredMedia: ...
    def url_for(self, media: StoredMedia, *, ttl_seconds: int | None = None) -> str: ...
    def delete(self, media: StoredMedia) -> None: ...
```

**`StoredMedia`** holds what the database may keep:
- `public_id`, `resource_type`, `delivery_type`, `format`, `bytes`, `width`, `height`, `duration`, `version`;
- the `kind`, and a sha256 of the content.

It has no URL field. URLs are built on demand: plain delivery URLs for public kinds, and signed download URLs with `expires_at ≤ now + MEDIA_SIGNED_URL_TTL_SECONDS` (≤ 900 s) for authenticated kinds.

**Validation (`validate_media`)**, before any upload:
- **Size:** 1 byte to `MEDIA_MAX_BYTES` (10 MB).
- **Content type:** sniffed from the magic bytes (JPEG `FF D8 FF`; PNG signature; WebP `RIFF....WEBP`; Ogg `OggS` with an `OpusHead` stream). A declared content type is only cross-checked, never trusted.
- **Kind:** must match the content. Voice notes only for `voice_note`; images only for the image kinds.

**Upload:**
- Server-side only, signed with the API secret.
- `public_id` is a UUIDv7, and the delivery type comes from the kind.
- `overwrite=False`, so a retried upload (idempotent jobs) cannot replace an existing file.
- The SDK is synchronous; async callers run it in a thread.
- No unsigned upload presets and no browser uploads.

**WhatsApp media (`ingest_remote`):**
- Downloads with httpx into memory, with the auth header passed by the caller.
- Refuses a declared `Content-Length` over the cap, and aborts the stream as soon as the cap is passed.
- Then validates and uploads. It is used by Phase 2's webhook jobs.

**Configuration:**
- Cloudinary credentials are not required to start the API in Phase 1, because nothing uploads yet.
- `get_media_store()` raises a clear error if they are missing; Phase 2 makes them required in staging and production.

**Data model:** no `media` table in Phase 1. When it arrives with orders, it stores the `StoredMedia` fields only.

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
| boto3 | R2 via the S3 API (database backups only) |
| cloudinary | Media storage: signed server-side uploads, expiring signed URLs (v4) |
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
- [ ] Owner signs in with email, password and TOTP and sees the shell with the 24px "runns" wordmark. Reload keeps the session; sign-out works. Locally the web app calls the API directly; the `/api` rewrite is exercised in Playwright via `API_PROXY_TARGET`.
- [ ] A new admin enrols TOTP via QR at first sign-in; a non-owner gets 403 on `/v1/admin/users`.
- [ ] Admin writes and sign-in events create `audit_log` rows; `audit_log` rejects UPDATE/DELETE.
- [ ] `make seed` twice gives the same row counts and keeps edited settings. Fee rules include the tiered transfer fee.
- [ ] Alembic up → down → up succeeds.
- [ ] `defer_in_tx` job runs after commit and not after rollback.
- [ ] `nightly_backup` streams a gzip'd custom dump to SeaweedFS/R2 with no file written locally. A failing `pg_dump` aborts the upload (no object left) and fails the job. Objects older than the retention window are pruned.
- [ ] `make lint` clean; `make test` green; CI green on the PR, including the `backend/Dockerfile` build.
- [ ] Wordmark is one accessible element named "Runns" on admin, marketing and tracking placeholders; `check:copy` passes.
- [ ] **Production on Render**: `/healthz` and `/readyz` green against Supabase at `https://api.runns.kopkad.ng` *(v6: `https://runns.onrender.com`; web `https://runns.vercel.app`)*. The web app on Vercel serves sign-in, and the owner can sign in.
- [ ] `MediaStore`: validation rejects files over 10 MB, non-JPEG/PNG/WebP images and non-Ogg/Opus audio by their bytes. Authenticated kinds upload with `type="authenticated"` and get signed URLs that expire in ≤ 15 minutes. Public kinds get plain URLs. Nothing stores a URL. Remote ingest stops at the size cap. All tests use a mocked Cloudinary client.
- [ ] `nightly_backup` (triggered once by hand) produces an object in R2, and `restore_from_r2.sh` restores it into a scratch database.
- [ ] The handoff records:
  - the API's measured memory and CPU on Render;
  - the backup duration;
  - the DB size after seed;
  - that sign-in works through the Vercel rewrite.

## 5. Test plan

**Backend** (pytest, real PostGIS, no network; S3 via a fake client; real SeaweedFS in the local drill):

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
- Render deploy, `/readyz`, and memory/CPU from Render metrics;
- Vercel sign-in against production;
- backup by hand + restore drill;
- cron-job.org ping history.

## 6. Risks and open questions

Each has the default used if nobody answers.

1. **Vercel Pro cost.** The design's fixed costs assume hosting ₦0; Pro before public launch adds a small monthly cost to the ₦210,000 base.
   - *Default:* no change in Phase 1; flagged for claude.ai.
2. **Postgres major version.** This waits on the Supabase project.
   - *Default:* if nothing is reported when the build starts, use `postgis/postgis:17-3.5` locally and in CI and `postgresql-client-17` in the image; adjust to the version you report.
3. **procrastinate internals.** `defer_in_tx` uses procrastinate's defer SQL function, and `/readyz` reads its job tables.
   - *Default:* pin the major version; tests catch drift on upgrade.
4. **Periodic run missed across a restart or sleep** (deploy or sleep at 01:00 UTC). The cron-job.org ping keeps the service awake, but a missed ping window lets it sleep.
   - *Default:* procrastinate's `max_delay` defers a run up to 10 minutes late; beyond that `/readyz` shows `backup_stale`.
5. **Render free instance hours.** The workspace's free hours are shared across its free services (750 a month). One always-on service needs about 720–744.
   - *Default:* the Runns workspace holds only this one free web service; nothing else free runs there.
6. **Client IP hops.** `TRUSTED_PROXY_HOPS=1` (Render only), as decided in v4.
   - Webhooks and direct calls get the real client IP.
   - Admin requests that come through Vercel's `/api` rewrite reach Render from Vercel, so their client IP (audit log, lockout) will be Vercel's address.
   - *Default:* keep one hop as instructed and record it. If per-person IPs matter for admin audit, the web app can call `https://api.runns.kopkad.ng` directly (same site, so the Strict cookie still works, with CORS), and one hop is then right everywhere.
7. **Stalled-job retry.** Jobs left `doing` by a worker that stopped heartbeating are retried on start and every minute. That is safe only because every job is idempotent (CLAUDE.md).
   - *Default:* as designed. Each new task documents its idempotency key in its docstring.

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
10. Production on Render + Vercel with the founder's accounts; measurements; backup drill; handoff.

Small conventional commits on `feat/phase-1-foundation`, PR into `dev`.
