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
| customer-home | Customer app · 1 Your list: market chips, type the list, Scan list, Attach file, Voice note, popular items | Phase 2.1 |
| customer-scan | Customer app · 1b Camera scan of a handwritten list | Phase 2.1 |
| customer-items | Customer app · 2 "We read your list": editable items, spend up to or quantity, budget, optional note for the agent (text or voice, e.g. a preferred seller) | Phase 2.1 |
| customer-agent | Customer app · 4 Nearest agents: vehicle (fees "from"), only agents close enough to serve the delivery spot, ranked automatically; Best match or swipe. No market or place search | Phase 2.1 (agents stubbed until Phase 4) |
| customer-location | Customer app · 3 Delivery spot first (map pin, saved places, landmark, delivery time), so agents can be matched to it | Phase 2.1 |
| customer-confirm | Customer app · 5 Confirm-and-pay sheet: summary, total, phone and SMS code | Phase 2.1 (payment Phase 3) |
| customer-tracking | Customer app · 6 Live map of the agent and the customer only (no market pins), approval alert, progress, Chat / Call agent / Items | Phase 2.1 shell, live data Phase 4 |
| customer-chat | Customer app · 7 Chat with the agent, approval card inside the chat, quick replies, photo | Phase 2.1 shell, live data Phase 4 |
| website-home | Website · Home: what Runns does, how it works in 4 steps, delivery area, held-safe note, Start an order | Phase 5 (website) |
| website-how-it-works | Website · How it works: the four steps with examples from the app | Phase 5 |
| website-become-an-agent | Website · Become an agent: ways to work, how joining works, requirements, apply on WhatsApp | Phase 5 |
| website-pricing | Website · Pricing and safety: example total, fee bands, how money is kept safe, your details | Phase 5 |
| website-help | Website · Help: FAQ and Find my order | Phase 5 |
| admin-places | Admin · Places: list with search and filters, map of Uyo, add/edit sheet (name, kind, points along a road), duplicate warning within 200 m, hide/unhide, public-places-only note | Phase 3 |
| admin-places-phone | Admin · Add a road on a phone: add a point from GPS or by tapping the map, undo, save | Phase 3 |

Tip for Claude Code: "Look at docs/wireframes/png/<name>.png for layout and docs/wireframes/html/<name>.html for exact values. Match them closely, but build with the stack and rules in CLAUDE.md, not by copying the static HTML."
