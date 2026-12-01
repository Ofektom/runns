# Phase 1 handoff · Foundation

For: claude.ai (via the founder)
Status: **Complete.** Production is live:
- API: `https://runns.onrender.com` (Render free, Frankfurt);
- web: `https://runns.vercel.app`;
- database: Supabase, Postgres 17.12, **eu-west-1** (see §3);
- media: Cloudinary; backups: R2.

The owner has signed in with TOTP. The backup, restore drill and Cloudinary checks pass on the real accounts. Render's memory and CPU figures come from the API's own logs once PR #16 is deployed (§2).
**Render is production** (no staging) until traction justifies a managed VPS such as Vultr.

PRs into `dev`:
- earlier: #1 foundation, #3 Render, #6 Vercel DNS + Cloudinary, #11 brand v7 (all merged);
- #13 interim domains, spec v6 (merged);
- #15 Cloudinary folder `runns` (open);
- #16 backup catch-up and self-reported memory and CPU, with this handoff (open).

`dev` → `main`: latest #14 (includes #13), CI and `deploy.yml` green.

Spec: `docs/specs/phase-1-foundation.md` (approved 2026-11-28; v3–v7 change lists at its top; v6 approved 2026-12-01)

## 1. What was built

- **Step 0 docs**
  - Runns rename; `docs/wireframes/BRAND.md`.
  - Hosting: Render (API + in-process worker, `render.yaml`, kept awake by cron-job.org), Vercel (web), Supabase, Cloudinary (media), Cloudflare R2 (database backups only). v6: no custom domains yet.
  - CLAUDE.md rules 10 (PII and media), 20, 21, 22 and 23 (portability).
- **API** (`backend/app/`)
  - **`core/`**: settings from env.
    - Version from `GIT_SHA`, else `RENDER_GIT_COMMIT`.
    - Pool caps enforced (API ≤ 5, procrastinate ≤ 3); signed-URL lifetime capped at 15 minutes.
    - Staging and production refuse dev secrets, Supabase's direct host and its transaction pooler.
    - Also in `core/`: async SQLAlchemy, JSON logs with request ids, RFC 9457 errors, client IP trusting exactly one proxy hop, `/healthz` (no DB call), `/readyz`.
  - **`auth/`, `admin/`**: argon2id; TOTP with QR enrolment and replay protection; access JWT + rotating `SameSite=Strict` refresh cookie; roles; owner-only admin management; append-only `audit_log`.
  - **`jobs/`**:
    - procrastinate in-process, restarting itself with backoff after a failure and stopping gracefully on SIGTERM;
    - jobs left running by a stopped worker are retried on start and every heartbeat; every task documents why it is idempotent;
    - `heartbeat`, `nightly_backup` (01:00 UTC), `daily_maintenance` (04:00 UTC); `defer_in_tx()`.
  - **`media/`** (new in v4):
    - `MediaStore` interface and `CloudinaryMediaStore`. Uploads are signed server-side, use `overwrite=False`, and the SDK always receives a byte stream, never a string.
    - Kind policies: receipts, proof of delivery, KYC/ID and voice notes are `authenticated`; product and item images are `upload` (public).
    - Signed download URLs with `expires_at` ≤ 15 minutes (default 5).
    - Validation by content before upload: ≤ 10 MB; JPEG, PNG or WebP; Ogg/Opus voice notes as `resource_type="video"`.
    - `StoredMedia`: `public_id` and metadata, no URL field.
    - `ingest_remote()` downloads WhatsApp media in memory with the auth header, refuses an oversized `Content-Length`, aborts the stream at the cap, then uploads.
  - **`ops/`**: streamed `pg_dump -Fc | gzip` → R2 (no disk), 14-day pruning, DB size check, job pruning.
  - **`catalog/`**, **`cli.py`**, migration `0001_foundation`, as in PR #1.
- **Container**: the entrypoint migrates under an advisory lock and exits non-zero on failure; one uvicorn worker on `0.0.0.0:$PORT`; 10 s request drain on SIGTERM.
- **Web** (`web/`, Next.js 16): wordmark and logo tile, admin sign-in with TOTP, empty shell, placeholders, PWA stub, `/api/:path*` rewrite to `API_PROXY_TARGET` (v6: `https://runns.onrender.com`), `check:copy`.
- **Brand update (spec v7, PR #11)**:
  - **Wordmark**: `<Wordmark size tone>` with the accent second n (`--accent-on-light` `#1DA851`, `--accent-on-dark` `#25D366`). It is the logo: `LogoTile` is gone from the admin sidebar, sign-in and agent header, and the landing and tracking headers use the dark tone. The letter table lives once in `web/components/brand/letters.ts`, applied through `--r`/`--y` CSS variables.
  - **Icons**: drawn from Gluten 700 glyph paths (no `<text>`) by `scripts/brand/build_icons.py`. It is a uv inline script (fonttools + resvg-py, pinned) using the committed OFL font `scripts/brand/fonts/Gluten[slnt,wght].ttf`, instanced to weight 700. The outputs are committed:
    - `web/public/icons/icon.svg`, `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`;
    - `web/app/apple-icon.png`, `icon.svg`, `icon1.png` (32), `icon2.png` (16);
    - `docs/brand/whatsapp-profile.png` (640).
  - **Manifest**: theme and background `#075E54`, with the PNG and maskable icons.
  - **`<RunnsLoader size tone>`**: CSS keyframes from `html/brand.html`, revealed after 300 ms by a delayed 0s animation, a fade only under reduced motion, `role="status"`. It is used in `app/loading.tsx`, the admin session check, `agent/loading.tsx` (green splash, 72px) and the tracking page fallback (28px).
  - **Tests**:
    - vitest (`pnpm test:unit`, now in `ci-web`): the accent follows `tone` for both components, and no SVG in `public/` or `app/` contains `<text>`;
    - Playwright: icons served; the loader's 300 ms delay; on the sign-in page and the admin shell, the computed letter colours (ink, with the accent n `#1DA851`), with a screenshot of each attached to the report.
- **Interim domains (spec v6, PR #13)**:
  - No domain in app code: domains live only in `render.yaml`, `backend/.env.example`, Vercel env and the GitHub variable `API_PUBLIC_URL` (set to `https://runns.onrender.com`). A test checks that `backend/app/` names no deployment host.
  - CORS: `CORS_ALLOWED_ORIGINS` (exact origins, trimmed, trailing slashes stripped) and an optional `CORS_ALLOWED_ORIGIN_REGEX`, with credentials. Production refuses `*`, and any regex that matches origins that aren't ours (`evil.vercel.app`, `runns-evil.vercel.app`, `evil.kopkad.ng`, `<listed origin>.evil.example`). `WEB_ORIGIN` stays as a deprecated alias for one release.
  - `Settings.public_base_url`: `API_PUBLIC_URL`, else `RENDER_EXTERNAL_URL`, else `http://localhost:8000`. Webhook URLs and absolute links must use only this.
  - The web app keeps calling `/api` on its own origin (decision 4.2 (a)). `lib/api-rewrites.ts` forwards it to `API_PROXY_TARGET`, which is set for Vercel Production only. Previews with no target get a **503** problem+json from `/preview-api-unavailable`.
  - `render.yaml`: no `domains`, no `API_PUBLIC_URL`, `BACKUP_RETENTION_DAYS=30` (R2's 35-day lifecycle rule is the safety net).
  - `deploy.yml` defaults to `https://runns.onrender.com`. It waits for the pushed commit only when the push changed `backend/` (Render's `buildFilter` skips the others), and always checks `/readyz`.
  - New runbook `docs/runbooks/switch-domain.md` for when the Runns domain arrives.
- **Cloudinary folder (PR #15)**: `CLOUDINARY_FOLDER=runns`. The Cloudinary environment holds production media only, so there's no environment sub-folder.
- **Downtime hardening (PR #16)**:
  - `heartbeat` queues a missed `nightly_backup` (`app/jobs/catchup.py`, `BACKUP_CATCHUP_RETRY_MINUTES`).
  - The API logs its own memory and CPU (`app/ops/procstats.py`) in `api_started`, the daily `process_stats` and `backup_finished`.
- **Local**: compose with PostGIS 17, SeaweedFS (backups bucket only), API with worker, web. Makefile, pre-commit.
- **CI/CD**:
  - `ci-api`: lint, types, OpenAPI drift, pytest, image build, and the failed-migration exit check.
  - `ci-web`, `pr-target-check`.
  - `deploy.yml` polls `/healthz` on `API_PUBLIC_URL` (default `https://runns.onrender.com`) for the pushed commit when `backend/` changed, then `/readyz`.
- **Docs**:
  - `render.yaml`;
  - `deploy/README.md`, `deploy/render/README.md`, `deploy/vercel/README.md` (v6: no DNS step);
  - `docs/runbooks/move-to-vps.md` and `docs/runbooks/switch-domain.md`;
  - backup and restore scripts.

## 2. Acceptance criteria

| Criterion (from the spec) | Result | Evidence |
| --- | --- | --- |
| `make setup && make up` on a clean machine; migrate and seed succeed | Partial | `db`, `storage` and `api` came up, migrated and seeded. The compose `web` service's `pnpm install` was too slow on this connection to finish. The web app itself is verified by build, Playwright and a real end-to-end run |
| `/healthz` (no DB call, version from `RENDER_GIT_COMMIT`); `/readyz` 200/503; backup staleness only warns | Pass | `tests/test_health_and_errors.py` |
| Owner sign-in with TOTP, reload keeps the session, sign-out; works through the `/api` rewrite | Pass | Real end-to-end run through the rewrite; Playwright |
| Roles, audit log (append-only), seed idempotency, migrations up/down/up, `defer_in_tx` | Pass | `tests/test_auth.py`, `test_seed_and_fee_rules.py`, `test_zz_migrations.py`, `test_jobs_and_migrations.py` |
| Migrations in the entrypoint; failure exits non-zero before uvicorn | Pass | Local entrypoint run (exit 1); `ci-api` check on the real image |
| SIGTERM graceful; stalled jobs retried on startup | Pass | Local entrypoint run (clean shutdown, worker stopped); recovery tests |
| Pool caps; wrong Supabase endpoints refused | Pass | `test_pools_are_capped`, `test_production_refuses_wrong_supabase_endpoints` |
| **Media:** validation rejects >10 MB, non-JPEG/PNG/WebP images and non-Ogg/Opus audio by their bytes | Pass | `tests/test_media.py` (sniffing, size, kind mismatch, declared-type mismatch, GIF/PDF/SVG/Vorbis rejected) |
| **Media:** private kinds upload as `authenticated`, signed URLs expire ≤ 15 min; public kinds get plain URLs | Pass | `test_private_images_upload_as_authenticated`, `test_voice_note_uploads_as_video_resource`, `test_private_media_gets_a_signed_url_that_expires`, `test_signed_url_lifetime_is_capped_at_15_minutes`, `test_public_media_gets_a_plain_delivery_url` |
| **Media:** only `public_id` and metadata stored; signed server-side uploads; remote ingest stops at the cap; no network in tests | Pass | `test_stored_media_has_no_url`, `test_record_round_trip_keeps_only_ids_and_metadata`, `test_ingest_*` (respx); `cloudinary.uploader` faked; signing is pure |
| **DNS:** one trusted proxy hop | Pass | `test_client_ip_trusts_exactly_one_hop`; `render.yaml` sets `TRUSTED_PROXY_HOPS=1` |
| Streamed backup (no file, failed dump leaves no object, pruning); restore drill | Pass (local) | `tests/test_backup.py`; real `pg_dump` 17 → SeaweedFS and restore into a scratch DB |
| Lint, types and tests clean; CI green | Pass | ruff and mypy --strict clean; **124 backend tests**; vitest 15; eslint, tsc, `check:copy`; Playwright; CI green on PRs #13, #15 and #16 |
| **v6:** listed origin allowed with credentials; unlisted refused; wildcard and broad regex refused in production; `WEB_ORIGIN` alias; `API_PUBLIC_URL` fallbacks; no domain in app code | Pass | `tests/test_health_and_errors.py` (`test_cors_*`, `test_production_refuses_wildcard_cors`, `test_public_base_url_falls_back_to_render_then_localhost`, `test_app_code_names_no_domain`) |
| **v6:** previews without a target get 503 on `/api` | Pass | `web/tests/api-rewrites.test.ts`; a `VERCEL_ENV=preview` production build answered `POST /api/v1/admin/auth/login` with 503 problem+json. Real previews are also behind Vercel's login (302) |
| Merge flow feature → `dev` → `main`; `/healthz` shows the new `main` commit; `deploy.yml` passes | Pass | #13 → `dev`, #14 → `main`; `/healthz` reports `0c21cb8` (= `main`); `deploy.yml` run 46591416877 green (the first green run: earlier ones polled the unresolvable custom domain) |
| Production seeded; owner signs in with TOTP on the web URL | Pass | Seed: 11 settings, 6 fee rules, 2 markets, 1 zone, owner. The founder signed in at `https://runns.vercel.app/admin/sign-in` with TOTP; a reload kept the session |
| `/readyz` shows the last backup; `nightly_backup` once by hand; object in R2; restore drill on Supabase's major | Pass | Queued on Render's worker: 7.2 s (07:14:30–07:14:38 UTC), `backups/runns-20261201-071433.dump.gz` (101 KB) in R2; `/readyz` 200, no warnings. Restored into a scratch Postgres 17 database in 3 s, with every seeded row present; the dump copies were deleted afterwards |
| One real Cloudinary upload of a private kind; signed URL works, then expires; asset deleted | Pass | A receipt PNG at `runns/private/receipts/…`, `authenticated`. Plain URL 401; signed URL (60 s) 200; the same URL after 75 s 401; after delete 404 |
| **v7:** wordmark accent follows `tone`; no `<text>` in icon SVGs; icons and manifest served; loader delayed 300 ms; `check:copy` | Pass | `web/tests/brand.test.tsx` (9 tests, checked to fail on a swapped accent); `e2e/brand.spec.ts`; 13 Playwright tests pass locally; the colour checks run on every OS |
| **v7:** sign-in and admin shell show the wordmark with the accent n (screenshots) | Pass (changed) | `web/e2e/brand.spec.ts`: computed letter colours on the real pages, plus screenshots attached to the Playwright report. Saved-image comparison was dropped; see §3 |
| Render memory and CPU, backup duration, DB size after seed | **Partial** | On Render: backup 7.2 s; database **21 MB** after seed (Supabase). Render's free plan shows bandwidth only, no memory or CPU. PR #16 makes the API log them (`api_started`, `process_stats`, `backup_finished`); read them in Render → Logs after it deploys and the next backup runs. Local stand-ins: 111 MiB idle, 180 MiB peak during a backup |

## 3. Deviations

- **Spec v7 (brand)**: the founder compared PR #10's design with my first draft and chose per point: loader 72/28px and the dark splash from the design; manifest `background_color` `#075E54` instead of the prompt's `#F7F6F1`; `BRAND.md` kept with additions (sign-in and agent header sizes, tokens, splash). The WhatsApp photo's wordmark is fitted inside a circle of 84% of the edge rather than a fixed width, so it survives the crop.
- **v7 screenshot tests** don't compare against saved images. Saved images are OS-specific (CI is Linux, local is macOS), and making Linux ones in Docker ran out of memory on the dev machine. With the founder's agreement, the tests assert the computed wordmark colours on the real pages and attach the screenshots to the report instead.
- **Spec v3, v4 and v5** were the founder's changes after the build (Render; Vercel DNS; Cloudinary; Render is production, no staging). Everything named in them is implemented.
- **Spec v6 (interim domains)** was the founder's change after the build: no custom domain until Runns has its own. The founder first asked for a CORS wildcard until one production URL exists, then accepted an explicit list (`https://runns.vercel.app,https://runns.kopkad.ng,https://runns.ng`), because `*` with credentials is what the production check refuses.
- **Supabase is in eu-west-1 (Ireland)**, not eu-central-1 (Frankfurt) as the design and spec say. Supabase Free offers only general regions (Americas, Europe, Asia-Pacific) and picks the data centre itself, so Frankfurt can't be chosen, and the region of an existing project is fixed. Render (Frankfurt) to Supabase (Ireland) adds roughly 20–30 ms per database round trip. That is fine for Phase 1, and webhooks stay inside 200 ms because they only persist the payload and defer a job. Render has no Ireland region. Decided with the founder on 2026-12-01: keep eu-west-1.
- **Previews no longer reach production** (v6): `API_PROXY_TARGET` is Production-only and previews answer 503 on `/api`.
- **One trusted proxy hop, while the web app uses the Vercel `/api` rewrite** (decision 4.2 (a), final until Runns has its own domain). Admin requests through the rewrite reach Render from Vercel, so their logged client IP (audit log, lockout) is Vercel's address. Webhooks and direct calls get the real client IP. `switch-domain.md` revisits this.
- **Overnight downtime (30 Nov 21:30 to 1 Dec 05:10 UTC).** Render had an outage that hit every app on it. cron-job.org disabled the keep-awake job after 3 failures, so the instance kept sleeping afterwards (gaps of about 20 minutes whenever there was no traffic), and the 01:00 backup was missed. Fixed in PR #16 (catch-up). The founder re-enables the job; a second pinger is suggested in §4.
- **No Render memory or CPU figures**: the free plan doesn't show them, so the API now logs its own (PR #16).
- **The restore drill ran `restore_from_r2.sh`'s steps inside the Postgres 17 container** (the local `pg_restore` is 14 and can't read a v17 archive). The script is unchanged.
- **`deploy.yml` fix**: it failed on every `main` push before v6. It polled the unresolvable custom domain, and it waited for commits that don't touch `backend/`, which Render never redeploys.
- **No `media` table yet.** Nothing in Phase 1 uploads media, so `StoredMedia.to_record()` defines the columns and the table arrives with the first feature that stores media (Phase 2 or 4).
- **Cloudinary credentials are optional to start the API in Phase 1.** `get_media_store()` raises a clear error when they're missing; Phase 2 should make them required in staging and production.
- **Voice notes are `authenticated`.** The prompt listed receipts, proof of delivery and KYC as private and product and item images as public. Voice notes contain customers' voices, so I made them private too.
- **Local and environment**: SeaweedFS instead of MinIO (now backups only); ports 5433 and 8333; Alembic on psycopg; 507 MB image (disk, not RAM); Playwright on macOS 12 uses the installed Chrome.
- **Spec v1 error**, still open: the delivery bands reproduce only the typical §2 basket (₦2,300). See §5.
- **Prompt records**: the two files in `prompts/` still name the earlier hosts, because they are verbatim copies of the founder's prompts.

## 4. Decisions

Decided by the founder on 2026-12-01:
- 4.1 accounts: live.
- 4.2 (a): keep the `/api` rewrite until Runns has its own domain.
- 4.3: match Supabase's version (17).
- 4.4: confirmed, `runns` is the workspace's only free service.
- 4.5: default, watch Cloudinary usage in its console.
- 4.6: Vercel Hobby for the pilot.

Still open:
1. **Keep-awake resilience.** Re-enable the cron-job.org job and raise or remove its failure limit, and add a second free pinger (for example UptimeRobot, 5-minute checks) so an outage of either one doesn't put Runns to sleep. Default: the founder does both; no code change.
2. **Runns domain.** When it's chosen, follow `docs/runbooks/switch-domain.md`.

## 5. Suggested design changes

- **System design / PRD**
  - §2 sample table:
    - the typical basket's service fee is ₦360 under "nearest ₦10, half up" (the table shows ₦350);
    - the small and large samples assume delivery fees (₦700, ₦1,500) that are not on the approved bands;
    - transfer fees are tiered (₦10/₦25/₦50).
    Please recompute before Phase 3.
  - §2 fixed costs: Vercel Pro from launch, and Cloudinary if usage passes its free tier.
  - §3 and §6: the repo copy now says Render, Vercel DNS, Cloudinary for media and R2 for backups, and the Trust domain's `media` table stores the Cloudinary `public_id` and metadata. Please make the Claude Docs master match so the next export doesn't undo it.
  - §7 security: signed URLs now expire within 15 minutes (default 5), not exactly 5.
- **Wireframes**: add a sign-in screen (built as a centred card with the 30px light wordmark, credentials, then a 6-digit code step with an enrolment QR).
- **Hosting region** (system design §hosting, CLAUDE.md rule 21): Supabase is in **eu-west-1 (Ireland)**, because Supabase Free can't choose Frankfurt. Please change "Supabase Free (eu-central-1)" to eu-west-1. When Runns moves to a VPS, choose one near Ireland (London or Dublin), not Frankfurt, so API and database are close.
- **Brand**: `#1DA851` is 2.87:1 on ground `#F7F6F1` (3:1 only on white). The founder kept it (logotypes are exempt). If design ever wants the n to clear 3:1 on ground, `#18A04D` does (3.14:1). `BRAND.md` has the Claude Code additions the founder approved; please carry them into the canvas so the next export keeps them.

## 6. Known issues and tech debt

- **Image size** is 507 MB (the Postgres client pulls in Perl).
- **The Cloudinary SDK is synchronous.** Async callers use `asyncio.to_thread` (done in `ingest_remote`).
- **Signed URLs use Cloudinary's download API** (`private_download_url` with `expires_at`). They are API URLs, not CDN-cached transformation URLs. That suits receipts and KYC; if previews ever need resizing, use Cloudinary's token-based auth.
- **Content sniffing is by magic bytes.** It is not a decoder: a corrupt but well-signed file passes and Cloudinary rejects it (surfaced as `MediaStoreError`).
- **`WEB_ORIGIN`** is a deprecated alias (v6); remove it in Phase 2.
- **R2 lifecycle rule** (35 days) couldn't be read with the backups token (object access only); it rests on the founder's setup.
- Refresh tokens are stateless (approved); procrastinate is pinned `<4`; there is no per-IP rate limiting until the Phase 2 webhooks.

## 7. Config, secrets and setup added

**New env vars (v4):**
- `CLOUDINARY_URL`, or `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY` and `CLOUDINARY_API_SECRET`;
- `CLOUDINARY_FOLDER` (default `runns/dev`; `runns/production` in `render.yaml`);
- `MEDIA_MAX_BYTES` (default 10485760);
- `MEDIA_SIGNED_URL_TTL_SECONDS` (default 300, max 900).

**Changed:** `TRUSTED_PROXY_HOPS` is now `1` on Render. **Removed:** `S3_BUCKET_MEDIA`; the `S3_*` variables remain for `S3_BUCKET_BACKUPS`.

**v6 and after:**
- `CORS_ALLOWED_ORIGINS` and `CORS_ALLOWED_ORIGIN_REGEX` replace `WEB_ORIGIN` (deprecated alias);
- `API_PUBLIC_URL` is optional (falls back to `RENDER_EXTERNAL_URL`);
- `BACKUP_RETENTION_DAYS=30` on Render;
- `BACKUP_CATCHUP_RETRY_MINUTES` (default 60);
- `CLOUDINARY_FOLDER=runns` on Render;
- Vercel: `NEXT_PUBLIC_API_BASE=/api` (Production and Preview), `API_PROXY_TARGET=https://runns.onrender.com` (Production only);
- GitHub variable `API_PUBLIC_URL=https://runns.onrender.com`.

**Earlier:**
- env vars: see `backend/.env.example` (database, pools, jobs, backup, auth, owner, S3 backups);
- `settings` keys and `fee_rules` codes are unchanged from PR #1.

**Setup done by the founder** (details in `deploy/README.md`; all complete):

1. **Supabase**: project with PostGIS; Postgres 17.12; **session** pooler URI (port 5432, `aws-0-eu-west-1`) in `DATABASE_URL` and `JOBS_DATABASE_URL`.
2. **Cloudflare R2**: private bucket `runns-backups` with a 35-day lifecycle rule; a token for it.
3. **Cloudinary**: cloud `dlyqa4ei4`, folder `runns`, production media only.
4. **GitHub**: `main` and `dev` protected; Actions variable `API_PUBLIC_URL=https://runns.onrender.com`.
5. **Render**: service `runns` from `render.yaml` at `https://runns.onrender.com`; secrets set; `CORS_ALLOWED_ORIGINS` set; `WEB_ORIGIN` and `API_PUBLIC_URL` deleted. No custom domain.
6. **Vercel**: project `runns` at `https://runns.vercel.app`, Hobby; `NEXT_PUBLIC_API_BASE=/api`; `API_PROXY_TARGET=https://runns.onrender.com` for **Production only**. No DNS step.
7. **cron-job.org**: `GET https://runns.onrender.com/healthz` every 5 minutes. Re-enable it after the outage (§4.2).
8. **Seed**: done from `backend/.env.production`; the owner enrolled TOTP and signed in.

**Still to do:**
- Merge #15 and #16 into `dev`, then `dev` → `main`.
- After the next backup, paste the `api_started` and `backup_finished` log lines (Render → Logs) for the memory and CPU figures.
- Delete the seed output file holding the TOTP secret (`/private/tmp/claude-502/-Users-decagon-Documents-Ofektom-runs-kit/52cbc31a-040e-4315-ad7d-bb7d2daaec28/scratchpad/seed-output.txt`).

## 8. Ready for the next phase

Phase 2 can rely on:
- `defer_in_tx()`; the worker with stalled-job recovery; periodic tasks;
- `fee_rules` and `settings`; markets and zones (PostGIS); admin auth, roles and `audit.record()`;
- **`get_media_store()` and `ingest_remote()`** for WhatsApp photos and voice notes (`MediaKind.voice_note`, private);
- the typed web client.

Phase 2 must:
- deduplicate WhatsApp `message.id` before acting;
- keep every job idempotent;
- build webhook URLs only from `Settings.public_base_url` and point Meta's webhook at it (`https://runns.onrender.com` until the domain switch);
- remove the deprecated `WEB_ORIGIN` alias;
- make Cloudinary credentials required in production;
- add the `media` table (`StoredMedia` fields only);
- add raw-webhook pruning to `daily_maintenance`;
- replace the placeholder geofences.

Phase 1 is ready for review. Share docs/handoff/phase-1-handoff.md with claude.ai for the next prompt.
