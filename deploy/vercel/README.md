# Vercel: the Runns web app

| Setting | Value |
| --- | --- |
| Project | Import `Ofektom/runns`, **Root Directory `web`**, framework Next.js (pnpm is detected from `web/pnpm-lock.yaml`) |
| Production branch | `main` |
| Preview deployments | every other branch and pull request |
| Domain | `https://runns.vercel.app` for now; no custom domain or DNS until Runns has its own (`docs/runbooks/switch-domain.md`) |
| Plan | Hobby for the pilot (founder, 2026-12-01); revisit Pro before public launch (Hobby is for non-commercial use) |

## Environment variables

| Variable | Production | Preview |
| --- | --- | --- |
| `NEXT_PUBLIC_API_BASE` | `/api` | `/api` |
| `API_PROXY_TARGET` | `https://runns.onrender.com` | **not set**. Add it in Vercel → Settings → Environment Variables with only the **Production** box ticked |

`next.config.ts` (through `lib/api-rewrites.ts`) rewrites `/api/:path*` to `API_PROXY_TARGET/:path*`, so the browser talks to the API same-origin and the refresh cookie (`SameSite=Strict`, host-only, path `/api/v1/admin/auth`) is first-party. A direct call would not work: `vercel.app` and `onrender.com` are different sites, so the browser would drop the Strict cookie.

**Previews never reach production.** With no `API_PROXY_TARGET` and `VERCEL_ENV=preview`, every `/api` call answers **503** (`application/problem+json`, "This preview deployment has no API…"), so previews show the UI only. There is no staging API.

WhatsApp and Paystack webhooks never go through Vercel; they call the API's public URL directly (`https://runns.onrender.com` until the domain switch).

`output: "standalone"` stays in `next.config.ts` so the same app can run on a VPS later (`node .next/standalone/server.js`).
