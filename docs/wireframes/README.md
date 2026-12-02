# Runns wireframes for Claude Code

Screens for every phase. Exported from the Runns design canvas; claude.ai re-exports them when the design changes.

- `png/` — a full-page image of every screen. Claude Code can view these directly.
- `html/` — the same screens as static HTML with fonts. Open in a browser to click between screens, or let Claude Code read them for exact colours, sizes and spacing.

All numbers and names on the screens are sample data for layout only.

Brand: every screen shows the current **runns** wordmark (accent second n), which is also the logo. The rules, icons and loader are in [`BRAND.md`](BRAND.md) and on the `brand` screen.

| File | Screen | Built in phase |
| --- | --- | --- |
| overview | Admin · Overview | 5 (sign-in shell in 1) |
| live-orders | Admin · Live orders + order detail | 5 (sign-in shell in 1) |
| disputes | Admin · Dispute review | 5 (sign-in shell in 1) |
| agents | Admin · Agents & KYC | 5 (sign-in shell in 1) |
| growth | Admin · Growth & campaigns | 5 (sign-in shell in 1) |
| landing | Public landing page | 5 |
| agent-home | Agent portal · Home | 4 |
| agent-runs | Agent portal · My runs | 4 |
| agent-wallet | Agent portal · Wallet | 4 |
| agent-profile | Agent portal · Profile | 4 |
| agent-find-rider | Foot agent · Find a rider | 4 |
| rider-trip | Rider · Trip mode (live location) | 4 |
| customer-track | Customer · Live tracking page | 4 |
| brand | Brand · wordmark, logo, icons and loader | 1 (brand update) |
| customer-start | Customer web · 1 Start: run type, delivery pin, market, slot. The WhatsApp button is the icon alone, with no text label | Phase 2 (customer web) |
| customer-list | Customer web · 2 Your list: item picker, spend-up-to or quantity, paste or voice | Phase 2 |
| customer-choose | Customer web · 3 Who runs it: vehicle class with fees, best match or pick an agent | Phase 2 (agents stubbed), Phase 4 |
| customer-review | Customer web · 4 Check and pay: cost breakdown, name, phone and SMS code, consent | Phase 2 (payment stubbed), Phase 3 |
| customer-order | Customer web · 5 Order page: live purchases, approvals, money held and released, message your agent, progress | Phase 2 (status), Phase 4 (live approvals, agent messaging, tracking) |

Tip for Claude Code: "Look at docs/wireframes/png/<name>.png for layout and docs/wireframes/html/<name>.html for exact values. Match them closely, but build with the stack and rules in CLAUDE.md, not by copying the static HTML."
