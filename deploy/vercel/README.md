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
| `NEXT_PUBLIC_WHATSAPP_CHAT_URL` | not set until the chat is staffed; then `https://wa.me/2349079095259` (one-to-one only; group invites are refused) | same |
| `NEXT_PUBLIC_WHATSAPP_MODE` | `human`; `assistant` once the WhatsApp bot is live (adds the ring around the button) | same |
| `NEXT_PUBLIC_MAP_FALLBACK_STYLE_URL` | the self-hosted Nigeria map's `style.json` (`.../ng/style.json`) in the public R2 map bucket (after `make map-tiles` and `make map-upload`); used automatically when OpenFreeMap fails. Unset = no fallback | same |
| `NEXT_PUBLIC_COMPANY_LEGAL_NAME` | the registered company name (footer, terms, privacy notice); a visible placeholder until set | same |
| `NEXT_PUBLIC_SITE_URL` | `https://runns.vercel.app` (absolute links in Open Graph cards; the Runns domain later) | the preview URL, or unset |
| `NEXT_PUBLIC_MAP_STYLE_URL` | optional: unset uses OpenFreeMap (free, no key, no limits, commercial use allowed); a MapLibre style URL for other tiles (e.g. self-hosted on R2), or `off` for no map. If tiles can't load, the map hides and customers use "Use my current location" and a landmark | same |

The WhatsApp button also needs Meta's official logo file at `web/public/brand/whatsapp/whatsapp-logo.svg` (see the README there); until both are in place the button is hidden.

`next.config.ts` (through `lib/api-rewrites.ts`) rewrites `/api/:path*` to `API_PROXY_TARGET/:path*`, so the browser talks to the API same-origin and the refresh cookie (`SameSite=Strict`, host-only, path `/api/v1/admin/auth`) is first-party. A direct call would not work: `vercel.app` and `onrender.com` are different sites, so the browser would drop the Strict cookie.

**Previews never reach production.** With no `API_PROXY_TARGET` and `VERCEL_ENV=preview`, every `/api` call answers **503** (`application/problem+json`, "This preview deployment has no API…"), so previews show the UI only. There is no staging API.

WhatsApp and Paystack webhooks never go through Vercel; they call the API's public URL directly (`https://runns.onrender.com` until the domain switch).

`output: "standalone"` stays in `next.config.ts` so the same app can run on a VPS later (`node .next/standalone/server.js`).
