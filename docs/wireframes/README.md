# Runns wireframes for Claude Code

Screens for every phase. Exported from the Runns design canvas; claude.ai re-exports them when the design changes.

- `png/` — a full-page image of every screen. Claude Code can view these directly.
- `html/` — the same screens as static HTML with fonts. Open in a browser to click between screens, or let Claude Code read them for exact colours, sizes and spacing.

All numbers and names on the screens are sample data for layout only.

Brand: every screen shows the current **runns** wordmark (accent second n), which is also the logo. The rules, icons and loader are in [`BRAND.md`](BRAND.md) and on the `brand` screen.

| File | Screen | Built in phase |
| --- | --- | --- |
| overview | Admin · Overview | 5 (sign-in shell in 1) |
| live-orders | Admin · Live orders + order detail. The 4A table (stage, agent, age of the last fix, ETA, Unlock PIN) is enough until about 20 live orders; the map is Phase 5 | 5 (sign-in shell in 1) |
| disputes | Admin · Dispute review: evidence side by side, rule check, decision, fault, note to the customer | 4B |
| agents | Admin · Agents & KYC | 5 (sign-in shell in 1) |
| growth | Admin · Growth & campaigns | 5 (sign-in shell in 1) |
| landing | Public landing page | 5 |
| agent-home | Agent portal · Home | 4 |
| agent-runs | Agent portal · My orders | 4 |
| agent-wallet | Agent portal · Wallet | 4 |
| agent-profile | Agent portal · Profile (no home market: agents shop at the markets nearest them) | 4 |
| agent-find-rider | Foot agent · Hand off to a rider: rider coming with ETA, hand-off code, meeting point, call or choose another rider | 4B |
| rider-trip | Rider · Trip mode: live location, landmark, call the customer, delivery PIN | 4B |
| agent-join | Agent · Join, step 3 of 5: NIN and selfie (steps: phone, how you move, ID and selfie, bank account in the same name, guarantor). Steps 1, 2 and 5 use the same layout: a card with the step's fields and Continue | 4 |
| agent-join-bank | Agent · Join, step 4 of 5: bank account, name shown and matched to the NIN, what happens if it doesn't match | 4 (drawn after 4A) |
| agent-checking | Agent · "We're checking your details": the five steps, guarantor call, Fix a detail | 4 (drawn after 4A) |
| agent-offer | Agent · New order offer: earnings, list size and budget, delivery area and distance, customer voice note, 90-second countdown, Accept / Decline | 4 |
| agent-start-shopping | Agent · Start shopping: live selfie + GPS inside the shopping area unlock the first money (M1) | 4 |
| agent-shopping | Agent · Shopping list: released vs proven bar (M2 at 90%), customer note, items to buy / bought / waiting for OK, chat, Done shopping | 4 |
| agent-buy-item | Agent · Record a purchase: photo, price, quantity, GPS; over the limit asks the customer (small differences auto-approved), buy less, skip, suggest a substitute (needs the customer's OK) or buy outside the area (the customer is told, no OK needed) | 4 (secondary actions 4B) |
| agent-chat | Agent · Chat with the customer: masking notice, voice notes, approval card with countdown, quick replies | 4 |
| agent-deliver | Agent · Deliver it yourself: landmark first, live location shared, directions, call, delivery PIN, Complete delivery | 4 |
| agent-cant-deliver | Agent · "Can't deliver?" sheet: customer not answering, can't find the place, not safe; Get help from Runns | 4 (drawn after 4A) |
| agent-pin-locked | Agent · Delivery PIN locked after 5 wrong tries: call Runns support, wait with the customer | 4 (drawn after 4A) |
| customer-arrived | Customer · Agent at the gate: delivery PIN shown after the customer checks the items | 4 |
| customer-track | Customer · Live tracking page | 4 |
| brand | Brand · wordmark, logo, icons and loader | 1 (brand update) |
| customer-home | Customer app · 1 Your list: market chips, type the list, Scan list, Attach file, Voice note, popular items | Phase 2.1 |
| customer-scan | Customer app · 1b Camera scan of a handwritten list | Phase 2.1 |
| customer-items | Customer app · 2 "We read your list": editable items, spend up to or quantity, budget, optional note for the agent (text or voice, e.g. a preferred seller) | Phase 2.1 |
| customer-agent | Customer app · 4 Nearest agents: vehicle (fees "from"), only agents close enough to serve the delivery spot, ranked automatically; Best match or swipe. No market or place search | Phase 2.1 (agents stubbed until Phase 4) |
| customer-location | Customer app · 3 Delivery spot first (map pin, saved places, landmark), then Delivery time as two tabs: Today (As soon as possible and later-today chips) and Book ahead (future dates only) | Phase 2.1 (tabs 4A) |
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
| rider-offer | Rider · Delivery offer (90 s): earnings, pick-up gate, drop, load, the foot agent | 4B |
| rider-pickup | Rider · Pick up: meet the foot agent, check the bags, enter the hand-off code, report a problem | 4B |
| customer-tracking-rider | Customer · Tracking while a rider delivers: rider, who shopped it, ETA, held-safe line | 4B |
| customer-report | Customer · Report a problem: items, reason (spoiled, wrong item, short quantity), camera photo, note, refund cap, 6-hour window | 4B |
| customer-report-sent | Customer · Problem reported: answer-by time, what happens if upheld, the rest of the order is unaffected | 4B |
| agent-dispute | Agent · Problem reported: their photo and the customer's, their side within 10 minutes, possible outcomes | 4B |
| whatsapp-agent | Agent · WhatsApp mode: offer with Accept/Skip, proof code, location + selfie for the first money, item photos with "item price" captions, consolidated replies, "rider" | 4B |
| customer-ask | Customer · One box: type, say or snap the list; "Same as last Saturday"; place and time already filled | AI 1 |
| customer-ready | Customer · Ready card: items with this week's estimates (price guide only where useful), agent chosen with Change, budget, rules, Pay | AI 1 |
| customer-rule-question | Customer · One rule question right after a hand approval: limit choices, Not now, Save, More about rules | AI 1 |
| customer-rules | Customer · Rules page: what rules do, master switch, each rule with Remove, Add a rule, how rules work | AI 1 |
| customer-timeline | Customer · Order timeline: "Approved by your rule · Change", "Skipped by your rule · Change", and an item outside the rule that still asks | AI 1 |
| agent-photo-check | Agent · Photo check flags a wrong item (water leaf, not ugwu) before the customer sees it; never checks price | AI 1 |
| agent-voice-item | Agent · Record an item by voice: heard text, item and total filled, Save | AI 1 |
| agent-list-sorted | Agent · Shopping list grouped by where items are usually bought; buy anywhere | AI 1 |
| admin-ai-usage | Admin · AI usage: cost per order vs ₦15 target and ₦25 cap, calls by provider and purpose, rate limits and fallbacks (free tiers) | AI 1 |
| customer-insights | Customer · Monthly money insights from their own orders, Save the difference to Kopkad Wealth | AI 2 |
| customer-after-order | Customer · After delivery: rating, under-budget money with Save in Kopkad Wealth, a buy-ahead price tip | AI 2 |
| customer-learn | Customer · Money education card (sector level) with the education-only disclaimer | AI 2 |
| agent-score | Agent · Runns score and its parts; tie-breaker between equally close agents only | AI 2 |
| admin-pricing-index | Admin · Pricing index from agents' paid prices: medians, ranges, 4-week change, item trend | AI 2 |

Tip for Claude Code: "Look at docs/wireframes/png/<name>.png for layout and docs/wireframes/html/<name>.html for exact values. Match them closely, but build with the stack and rules in CLAUDE.md, not by copying the static HTML."
