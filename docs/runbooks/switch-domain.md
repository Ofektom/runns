# Runbook: switch to the Runns domain

Until Runns has its own domain, the API is `https://runns.onrender.com` and the web app `https://runns.vercel.app` (spec v6). Render's free plan takes no custom domain, and Runns will not live under `kopkad.ng`. Domains live only in env and config, so this switch changes no code.

Below, `<domain>` is the Runns domain (for example `runns.ng`): the web app at `https://<domain>`, the API at `https://api.<domain>`.

## Before you start

- Decide where the API runs:
  - (a) **Render on a paid plan**, which allows a custom domain; or
  - (b) **a VPS**: follow [`move-to-vps.md`](move-to-vps.md), which uses this checklist for its domain steps.
- Lower the TTL on any record you will change to 300 s a day ahead.
- Note the current values of everything below so you can roll back.

## Checklist, in order

1. **DNS** (wherever the domain's nameservers point; Vercel DNS keeps it in one place):
   - `<domain>` (and `www` if wanted) → the Vercel project, as Vercel shows.
   - `api.<domain>`:
     - (a) a CNAME → `runns.onrender.com`;
     - (b) an A record → the VPS IP.
   - No proxy in front of the API, so `TRUSTED_PROXY_HOPS` stays `1`.
2. **API custom domain**:
   - (a) Render → `runns` service → Settings → Custom Domains → add `api.<domain>`; wait until Render shows the certificate as issued. Add `domains: [api.<domain>]` to `render.yaml` so the blueprint keeps it.
   - (b) the Caddyfile's site is `api.<domain>`; Caddy gets the certificate.
   - Check `https://api.<domain>/healthz` and `/readyz`.
3. **Vercel domains**: Vercel → project → Settings → Domains → add `<domain>` (and `www.<domain>`) for the website and `app.<domain>` for the customer app; set `<domain>` as the production domain. `runns.vercel.app` keeps working. Then set `NEXT_PUBLIC_SITE_URL=https://<domain>` and `NEXT_PUBLIC_APP_URL=https://app.<domain>` (Production) and redeploy: `proxy.ts` serves the app at the root of `app.<domain>` and redirects between the two hosts (`deploy/vercel/README.md`).
   Also set `WEB_PUBLIC_URL=https://app.<domain>` on the API so links in WhatsApp and SMS open the app.
4. **`CORS_ALLOWED_ORIGINS`** (`render.yaml`, or the VPS `.env`): set to `https://<domain>,https://app.<domain>` only, dropping `runns.vercel.app`, `runns.kopkad.ng` and any unused entry. Leave `CORS_ALLOWED_ORIGIN_REGEX` unset unless previews really call the API directly.
5. **`API_PUBLIC_URL`**: set `https://api.<domain>` in `render.yaml` (or the VPS `.env`). Until now it was unset and fell back to `RENDER_EXTERNAL_URL`.
6. **`API_PROXY_TARGET`** (Vercel → Environment Variables, **Production only**): `https://api.<domain>`. Redeploy production so the rewrite picks it up.
7. **GitHub variable** `API_PUBLIC_URL` (Settings → Secrets and variables → Actions → Variables): `https://api.<domain>`. Also change the default in `.github/workflows/deploy.yml`.
8. **cron-job.org**: change the job to `GET https://api.<domain>/healthz` (on a VPS it can be turned off: a VPS does not sleep).
9. **Meta webhook** (WhatsApp, from Phase 2): Meta App → WhatsApp → Configuration → Callback URL `https://api.<domain>/...` (path as in Phase 2), verify, and keep the same verify token.
10. **Paystack webhook** (from Phase 3): Paystack → Settings → API Keys & Webhooks → Webhook URL `https://api.<domain>/...`. Monnify likewise if used.
11. **Docs**: CLAUDE.md rule 21, `deploy/*`, `render.yaml` comments, `backend/.env.example`, the system design's hosting rows, and `docs/CHANGELOG.md`.
12. **Revisit decision 4.2.** Once the web app (`<domain>`) and the API (`api.<domain>`) share a site, the web app can call the API directly with CORS (the `SameSite=Strict` cookie still works same-site). That gives per-person client IPs in the audit log and lockout, instead of Vercel's IP through the rewrite. It needs the cookie path changed and its own spec change.

## Check

- Sign in on `https://<domain>/admin/sign-in` with TOTP; reload keeps the session.
- `deploy.yml` passes on the next push to `main`.
- A test webhook from Meta and Paystack reaches the API (from their consoles).

## Roll back

Put back the noted values in reverse order (webhooks, cron-job.org, GitHub variable, `API_PROXY_TARGET`, `API_PUBLIC_URL`, `CORS_ALLOWED_ORIGINS`). `runns.onrender.com` and `runns.vercel.app` keep working throughout.
