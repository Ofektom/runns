# Vercel: the Runns web app

| Setting | Value |
| --- | --- |
| Project | Import `Ofektom/runns`, **Root Directory `web`**, framework Next.js (pnpm is detected from `web/pnpm-lock.yaml`) |
| Production branch | `main` |
| Preview deployments | every other branch and pull request |
| Domain | `runns.kopkad.ng`, on **Vercel DNS** (the domain's nameservers point at Vercel); Vercel issues the certificate |
| DNS records | Vercel → Domains → DNS records: `api.runns` CNAME → the Render service's `onrender.com` host |
| Plan | Hobby for the build and the pilot; **upgrade to Pro before public launch** (Hobby is for non-commercial use) |

## Environment variables

| Variable | Production | Preview |
| --- | --- | --- |
| `NEXT_PUBLIC_API_BASE` | `/api` | `/api` |
| `API_PROXY_TARGET` | `https://api.runns.kopkad.ng` | same: there is no staging, so previews talk to the **production** API and database (fine for the sign-in shell; revisit before previews can change data) |

`next.config.ts` rewrites `/api/:path*` to `API_PROXY_TARGET/:path*`, so the browser talks to the API same-origin and the refresh cookie (`SameSite=Strict`, path `/api/v1/admin/auth`) is first-party. WhatsApp and Paystack webhooks never go through Vercel; they call `https://api.runns.kopkad.ng` directly (never the `onrender.com` URL).

`output: "standalone"` stays in `next.config.ts` so the same app can run on a VPS later (`node .next/standalone/server.js`).
