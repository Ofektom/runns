# Runbook: the Runns domain

Runns lives at **`https://runns.kopkad.ng`**, one product in the Kopkad Suite (permanent, decided 8 Dec 2026). No separate Runns domain will be bought. The website is at `/` and the customer app at `/order`, on the same host; `https://runns.vercel.app` stays as a fallback. The API stays at `https://runns.onrender.com` (Render's free plan takes no custom domain). Domains live only in env and config, so none of this changes code.

## Settings in use

| Where | Variable | Value |
| --- | --- | --- |
| Vercel (Production) | `NEXT_PUBLIC_SITE_URL` | `https://runns.kopkad.ng` |
| Vercel (Production) | `NEXT_PUBLIC_APP_URL` | unset (the app shares the website's host) |
| Render | `WEB_PUBLIC_URL` | `https://runns.kopkad.ng` (links in SMS and WhatsApp) |
| Render | `CORS_ALLOWED_ORIGINS` | `https://runns.kopkad.ng,https://runns.vercel.app` |
| Render | `PAYSTACK_CUSTOMER_EMAIL_DOMAIN` | `runns.kopkad.ng` |
| Google Cloud | browser key referrers | `https://runns.kopkad.ng/*`, `https://runns.vercel.app/*` |

## Connecting the domain (done 8 Dec 2026; kept for a rebuild)

1. Vercel → project → Settings → Domains → add `runns.kopkad.ng`.
2. At the kopkad.ng DNS host, add the CNAME record Vercel shows (`runns` → Vercel's target). Wait until Vercel shows the certificate.
3. Set the values above and redeploy production.
4. Check: `https://runns.kopkad.ng` serves the website, `/order` the app, `/admin/sign-in` signs in with TOTP, and a reload keeps the session.

## If the API later gets a custom host (for example `api.runns.kopkad.ng`)

Only with Render on a paid plan or on a VPS ([`move-to-vps.md`](move-to-vps.md)):

1. DNS: `api.runns.kopkad.ng` → a CNAME to the Render service, or an A record to the VPS. No proxy in front of the API (`TRUSTED_PROXY_HOPS` stays `1`).
2. Render → Custom Domains (or the Caddyfile site) → `api.runns.kopkad.ng`; check `/healthz` and `/readyz`.
3. `API_PUBLIC_URL` (render.yaml or the VPS `.env`), `API_PROXY_TARGET` (Vercel, Production only), the GitHub variable `API_PUBLIC_URL` and the default in `.github/workflows/deploy.yml`.
4. cron-job.org → `GET https://api.runns.kopkad.ng/healthz`.
5. Meta and Paystack webhook URLs.
6. Docs: CLAUDE.md rule 21, `deploy/*`, `render.yaml` comments, `backend/.env.example`, the system design's hosting rows, and `docs/CHANGELOG.md`.

## Roll back

Put back the noted values in reverse order. `runns.onrender.com` and `runns.vercel.app` keep working throughout.
