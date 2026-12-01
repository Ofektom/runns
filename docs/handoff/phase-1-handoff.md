# Phase 1 handoff · Foundation

For: claude.ai (via the founder)
Status: **Partially complete.** Everything is built and tested locally and in CI, including spec v3 (Render) and v4 (Vercel DNS, Cloudinary media). The first production deployment (Render + Vercel + Supabase + Cloudinary + R2) waits on the founder's accounts. **Render is production** (no staging) until traction justifies a managed VPS such as Vultr.
PRs into `dev`: #1 (foundation, merged), #3 (Render, merged), #6 (Vercel DNS + Cloudinary, open). `dev` → `main`: #2 and #5 merged (before #6)
Spec: `docs/specs/phase-1-foundation.md` (approved 2026-11-28; v3–v5 and v7 change lists at its top)
Brand update (spec v7): PR #11 into `dev`

## 1. What was built

- **Step 0 docs**
  - Runns rename; `docs/wireframes/BRAND.md`.
  - Hosting: Render (API + in-process worker, `render.yaml`, custom domain `api.runns.kopkad.ng`, kept awake by cron-job.org), Vercel (web and DNS), Supabase eu-central-1, Cloudinary (media), Cloudflare R2 (database backups only).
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
- **Web** (`web/`, Next.js 16): wordmark and logo tile, admin sign-in with TOTP, empty shell, placeholders, PWA stub, `/api/:path*` rewrite to `https://api.runns.kopkad.ng`, `check:copy`.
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
- **Local**: compose with PostGIS 17, SeaweedFS (backups bucket only), API with worker, web. Makefile, pre-commit.
- **CI/CD**:
  - `ci-api`: lint, types, OpenAPI drift, pytest, image build, and the failed-migration exit check.
  - `ci-web`, `pr-target-check`.
  - `deploy.yml` polls `https://api.runns.kopkad.ng/healthz` for the pushed commit, then `/readyz`.
- **Docs**:
  - `render.yaml`;
  - `deploy/README.md`, `deploy/render/README.md`, `deploy/vercel/README.md` (now Vercel DNS);
  - `docs/runbooks/move-to-vps.md` (DNS switch in Vercel DNS);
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
| Lint, types and tests clean; CI green | Pass locally; CI on PR #4 | ruff and mypy --strict clean; **99 backend tests**; eslint, tsc, `check:copy`; 9 Playwright tests |
| Production on Render at `https://api.runns.kopkad.ng`; web on Vercel serves sign-in; owner signs in | **Pending** | Needs the founder's accounts (§7) |
| `nightly_backup` to R2 triggered once by hand; a real Cloudinary upload and signed URL | **Pending** | Same; both verified with local stand-ins or mocks |
| **v7:** wordmark accent follows `tone`; no `<text>` in icon SVGs; icons and manifest served; loader delayed 300 ms; `check:copy` | Pass | `web/tests/brand.test.tsx` (9 tests, checked to fail on a swapped accent); `e2e/brand.spec.ts`; 13 Playwright tests pass locally; the colour checks run on every OS |
| **v7:** sign-in and admin shell show the wordmark with the accent n (screenshots) | Pass (changed) | `web/e2e/brand.spec.ts`: computed letter colours on the real pages, plus screenshots attached to the Playwright report. Saved-image comparison was dropped; see §3 |
| Render memory and CPU, backup duration, DB size after seed | **Partial** | Local: 111 MiB idle, 180 MiB backup peak, 13 s backup, 19 MB DB. Render figures after the first deploy |

## 3. Deviations

- **Spec v7 (brand)**: the founder compared PR #10's design with my first draft and chose per point: loader 72/28px and the dark splash from the design; manifest `background_color` `#075E54` instead of the prompt's `#F7F6F1`; `BRAND.md` kept with additions (sign-in and agent header sizes, tokens, splash). The WhatsApp photo's wordmark is fitted inside a circle of 84% of the edge rather than a fixed width, so it survives the crop.
- **v7 screenshot tests** don't compare against saved images. Saved images are OS-specific (CI is Linux, local is macOS), and making Linux ones in Docker ran out of memory on the dev machine. With the founder's agreement, the tests assert the computed wordmark colours on the real pages and attach the screenshots to the report instead.
- **Spec v3, v4 and v5** were the founder's changes after the build (Render; Vercel DNS; Cloudinary; Render is production, no staging). Everything named in them is implemented.
- **Vercel previews talk to the production API.** With no staging, PR previews reach the production database through the same rewrite. That is harmless for the sign-in shell; before previews can change data, unset `API_PROXY_TARGET` for previews or add a staging API.
- **One trusted proxy hop, while the web app still uses the Vercel `/api` rewrite.** Admin requests through the rewrite reach Render from Vercel, so their logged client IP (audit log, lockout) is Vercel's address. Webhooks and direct calls get the real client IP. See §4.2.
- **No `media` table yet.** Nothing in Phase 1 uploads media, so `StoredMedia.to_record()` defines the columns and the table arrives with the first feature that stores media (Phase 2 or 4).
- **Cloudinary credentials are optional to start the API in Phase 1.** `get_media_store()` raises a clear error when they're missing; Phase 2 should make them required in staging and production.
- **Voice notes are `authenticated`.** The prompt listed receipts, proof of delivery and KYC as private and product and item images as public. Voice notes contain customers' voices, so I made them private too.
- **Local and environment**: SeaweedFS instead of MinIO (now backups only); ports 5433 and 8333; Alembic on psycopg; 507 MB image (disk, not RAM); Playwright on macOS 12 uses the installed Chrome.
- **Spec v1 error**, still open: the delivery bands reproduce only the typical §2 basket (₦2,300). See §5.
- **Prompt records**: the two files in `prompts/` still name the earlier hosts, because they are verbatim copies of the founder's prompts.

## 4. Decisions needed

1. **Production accounts** (blocking the pending criteria): Supabase, R2, Cloudinary, Render, Vercel (with Vercel DNS for the domain) and cron-job.org, per `deploy/README.md`. Secrets are already generated in the git-ignored `backend/.env.render` (paste into Render) and `backend/.env.production` (for seeding); fill in the account-specific values.
2. **Admin IPs behind the rewrite.** With one trusted hop, admin audit and lockout see Vercel's IP for requests through `/api`. Options:
   - (a) keep it, the current default;
   - (b) have the web app call `https://api.runns.kopkad.ng` directly with CORS (same site, so the Strict cookie still works), which makes one hop right for every request.
   I recommend (b) before launch if per-person IPs in the audit log matter.
3. **Supabase Postgres version.** Default: 17.
4. **Render free instance hours.** Default: `runns-api` is the only free service in the workspace.
5. **Cloudinary plan limits** (credits, storage, bandwidth) are not checked in code. Default: watch usage in the Cloudinary console during the pilot.
6. **Vercel Pro before launch** adds a monthly cost to the ₦210,000 base. Default: no code change; claude.ai to update §2.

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
- **Brand**: `#1DA851` is 2.87:1 on ground `#F7F6F1` (3:1 only on white). The founder kept it (logotypes are exempt). If design ever wants the n to clear 3:1 on ground, `#18A04D` does (3.14:1). `BRAND.md` has the Claude Code additions the founder approved; please carry them into the canvas so the next export keeps them.

## 6. Known issues and tech debt

- **Image size** is 507 MB (the Postgres client pulls in Perl).
- **The Cloudinary SDK is synchronous.** Async callers use `asyncio.to_thread` (done in `ingest_remote`).
- **Signed URLs use Cloudinary's download API** (`private_download_url` with `expires_at`). They are API URLs, not CDN-cached transformation URLs. That suits receipts and KYC; if previews ever need resizing, use Cloudinary's token-based auth.
- **Content sniffing is by magic bytes.** It is not a decoder: a corrupt but well-signed file passes and Cloudinary rejects it (surfaced as `MediaStoreError`).
- Refresh tokens are stateless (approved); procrastinate is pinned `<4`; there is no per-IP rate limiting until the Phase 2 webhooks.

## 7. Config, secrets and setup added

**New env vars (v4):**
- `CLOUDINARY_URL`, or `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY` and `CLOUDINARY_API_SECRET`;
- `CLOUDINARY_FOLDER` (default `runns/dev`; `runns/production` in `render.yaml`);
- `MEDIA_MAX_BYTES` (default 10485760);
- `MEDIA_SIGNED_URL_TTL_SECONDS` (default 300, max 900).

**Changed:** `TRUSTED_PROXY_HOPS` is now `1` on Render. **Removed:** `S3_BUCKET_MEDIA`; the `S3_*` variables remain for `S3_BUCKET_BACKUPS`.

**Earlier:**
- env vars: see `backend/.env.example` (database, pools, jobs, backup, auth, owner, S3 backups);
- `settings` keys and `fee_rules` codes are unchanged from PR #1.

**Manual steps for the founder, in order** (details in `deploy/README.md`):

1. **Supabase**: project in eu-central-1; enable PostGIS; note the Postgres version; copy the **session** pooler URI (port 5432); pool size ≥ 10.
2. **Cloudflare R2**: bucket `runns-backups` (private) and an API token for it. This is backups only; no media bucket.
3. **Cloudinary**: a product environment for Runns; copy `CLOUDINARY_URL`. Don't create unsigned upload presets.
4. **GitHub**:
   - protect `main` (pull request required; checks `ci-api`, `ci-web`, `pr-target-check`);
   - protect `dev` (checks `ci-api`, `ci-web`).
5. **Render**:
   - workspace for Runns; Blueprint from `render.yaml`;
   - secrets: `DATABASE_URL`, `JOBS_DATABASE_URL`, `JWT_SECRET`, `FIELD_ENCRYPTION_KEYS`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `CLOUDINARY_URL`.
6. **Vercel DNS**:
   - point the domain's nameservers at Vercel;
   - add `runns.kopkad.ng` to the Vercel project;
   - add a CNAME `api.runns` → the Render service's `onrender.com` host;
   - wait for Render's certificate.
7. **Vercel project**: root `web`; `NEXT_PUBLIC_API_BASE=/api`; `API_PROXY_TARGET=https://api.runns.kopkad.ng`.
8. **cron-job.org**: `GET https://api.runns.kopkad.ng/healthz` every 5 minutes, all day.
8a. **WhatsApp Business profile photo**: upload `docs/brand/whatsapp-profile.png` in Meta Business Manager.
9. **Hand over production access**: fill the account-specific values in `backend/.env.render` and `backend/.env.production` (both git-ignored, secrets already generated), paste `.env.render` into Render, and tell me.
   - I open the `dev` → `main` PR; you merge it.
   - Then I seed, run the backup and restore drill, do one real Cloudinary upload and signed-URL check, measure Render, and finish this handoff.

## 8. Ready for the next phase

Phase 2 can rely on:
- `defer_in_tx()`; the worker with stalled-job recovery; periodic tasks;
- `fee_rules` and `settings`; markets and zones (PostGIS); admin auth, roles and `audit.record()`;
- **`get_media_store()` and `ingest_remote()`** for WhatsApp photos and voice notes (`MediaKind.voice_note`, private);
- the typed web client.

Phase 2 must:
- deduplicate WhatsApp `message.id` before acting;
- keep every job idempotent;
- point Meta's webhook at `https://api.runns.kopkad.ng`;
- make Cloudinary credentials required in production;
- add the `media` table (`StoredMedia` fields only);
- add raw-webhook pruning to `daily_maintenance`;
- replace the placeholder geofences.

Phase 1 is not yet ready for review: the first production deploy is pending (§4.1). Once the steps in §7 are done and this handoff is completed, it ends with: "Phase 1 is ready for review. Share docs/handoff/phase-1-handoff.md with claude.ai for the Phase 2 prompt."
