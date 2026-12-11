# Runns — build phases and handoff protocol

Five phases. Each phase is one prompt from claude.ai, one spec and one PR from Claude Code, and one handoff back.
The scope below is the plan; the phase prompt from claude.ai is what Claude Code actually builds.

## The loop (every phase)

```
claude.ai  ── phase prompt ──▶  founder pastes into Claude Code
Claude Code ── writes docs/specs/phase-N-<name>.md ──▶ STOP for founder approval
founder    ── approves (optionally asks claude.ai to review the spec) ──▶ Claude Code
Claude Code ── builds on feat/phase-N-<name>, PR into dev, CI green
Claude Code ── writes docs/handoff/phase-N-handoff.md ──▶ founder shares with claude.ai
claude.ai  ── reviews, updates system design / wireframes if needed, writes the next prompt
```

How claude.ai receives the handoff: the founder pastes the handoff file (or the PR link) into the Runns chat. If the GitHub repo is attached to that chat, claude.ai reads `docs/handoff/` and `docs/specs/` directly, and sends design or wireframe updates as a PR into `dev`.

Rules for both sides:
- One phase at a time. No building ahead of the current prompt.
- The spec is approved before code is written.
- Design changes go through claude.ai, so `docs/system-design.md` and `docs/wireframes/` stay the single design source.
- Every handoff lists deviations and open decisions. An empty list is fine; a missing list is not.

## Phase 1 · Foundation

One repo with the API (and its in-process job worker) and web app; all dependencies installed; local Docker stack; deployment to the free tiers (API on Render, web on Vercel, Supabase, Cloudinary for media, Cloudflare R2 for backups, Vercel DNS); nightly backups; CI/CD; admin sign-in; docs in place.
**Done when:** `make setup && make up` works on a clean machine, CI is green on the PR, the production API on Render answers `/healthz` and `/readyz` against Supabase, the web app on Vercel serves sign-in, an owner admin can sign in with TOTP, and `make seed` loads settings, fee rules, markets and zones.

## Phase 2 · Ordering core (customer web + WhatsApp)

One ordering core shared by two channels: run types (market built; new kinds of run plug in without core edits), order state machine up to Awaiting payment, cost-plus quote per channel, price index with local names, rules-first list parsing with an LLM fallback, English voice notes, delivery slots, SMS codes. The customer web (start, list, choose, review, order page; no sign-up) and WhatsApp (webhook, outbox, conversation engine inside the 6-message budget).
**Done when:** (a) on the web, a customer goes start → list → choose → review → SMS code and the order reaches Awaiting payment with a correct quote; (b) on the WhatsApp test number, a typed or voiced list plus a pin gets one consolidated quote message, and tapping an option reaches Awaiting payment, within the budget.

## Phase 2.1 · Customer app redesign + website

The customer side becomes a phone app at `/order` and a server-rendered website at `/` (spec `docs/specs/phase-2.1-customer-app.md`). Customers never pick or see a market: the nearest agents are matched to the delivery pin automatically. Adds reading photos and PDFs of lists, the markets registry, purchases/approvals/fraud rules, tracking, chat with Runns support, and the self-hosted map fallback.
**Done when:** Playwright at 390×844 walks list → items → delivery spot → agent → confirm → tracking → chat with screenshots; the pricing page equals the seeded fee bands; `check:copy` passes.

## Phase 3 · Money

Paystack checkout (web) and dedicated account (WhatsApp), money held and released by milestones: Paystack webhooks, double-entry ledger, Split-Milestone Escrow, completion journals, daily payouts, refunds and credit, float guard, reconciliation, unit-economics test (₦200 profit per order type).
**Done when:** a test order moves Funded to Settled with a balanced ledger and the unit-economics test passes.

## Phase 4 · Agents and delivery

Split on 8 Dec 2026 into two prompts.

### Phase 4A · Agents in the app (spec `docs/specs/phase-4a-agents.md`)

One agent per order who shops and delivers it themselves (walker within walking distance, bicycle or motorbike), for web customers, in the agent web app:
- sign-up and KYC (manual review, bank name match, guarantor) and admin approval;
- online status and location freshness;
- the real AgentDirectory and SupplyCheck, with 90-second offers and web push;
- shopping with M1, M2, approvals and extras;
- order chat;
- delivery with live tracking and the delivery PIN;
- CustomerNotifier (web push, SMS after 2 minutes);
- the agent home, orders, wallet and profile screens, and admin Agents & KYC and Live orders.

It also moves Runns to its permanent domain, `runns.kopkad.ng`, and applies the Phase 3 decisions (cancellation stages).

**Done when:** in staging, a web customer pays (test mode), and a newly signed-up agent approved by an admin accepts the offer, starts shopping, records every item with photos, gets a customer approval, receives tranches by Paystack test transfers and delivers with the PIN. The fees reach the wallet, the payout batch is approved, and the order reaches Settled with a balanced ledger.

### Phase 4B · Hand-offs, riders, disputes, WhatsApp agents (spec `docs/specs/phase-4b-riders-disputes.md`)

Built on `feat/phase-4b` (handoff `docs/handoff/phase-4b-handoff.md`), every part behind a flag that is off in production:
- Part 0 fixes from the 4A staging run and Part A (decisions 3 and 10, company name, boards, KYC purge);
- foot agents handing off to registered riders: order legs, rider offers, the hand-off code and meeting point, rider pick-up (`features.order_split_legs`);
- runs not tied to a market (§3.17, founder 10 Dec);
- disputes reported at the gate, before the PIN; at-fault refunds owed by the agent and kept from half of their later earnings, never from the wallet or reserve (`features.disputes`, founder 11 Dec);
- WhatsApp agent mode with a proof code, billed replies and ops review of unclear photos (`features.agent_whatsapp_mode`; needs Meta's test number and the `agent_new_job` template).

**Done when:** in staging, a full order runs end to end with a foot agent and a rider, including one dispute, and a test agent takes one order in WhatsApp mode from offer to M2 on Meta's test number. **Still to run** (founder checklist in the spec, §7).

### Original Phase 4 plan (before the split)

Agent onboarding and KYC, tiers, dispatch, WhatsApp agent mode with metered messages, agent portal (home, runs, wallet, profile, WhatsApp tab), rider matching for foot agents (the walker delivers on any transport or hands off to a registered rider), Trip mode, live tracking page, disputes. From the Phase 2 prompt: the real AgentDirectory and SupplyCheck with 90-second acceptance; live tracking on the customer order page (`/o/{token}`); live purchase approvals (5- and 10-minute settings) and the delivery PIN; order chat with phone and bank-number masking and batched relays billed to Runns; rider calls only from pickup to delivery; CustomerNotifier with web push first and SMS after 2 minutes.
**Done when:** a full order runs end to end (customer on WhatsApp, foot agent, rider with live tracking, delivery PIN), including one dispute.

## Intelligence stage 1 · Assisted ordering (phase number to be set)

From system design section 11 (decided 10 Dec 2026). The customer orders in about two taps: one box for the list (text, voice, photo of a handwritten list, or "same as last time"), then one ready card with estimated prices, a suggested budget, default place and time, and the agent already chosen (the separate agent step goes). Standing instructions (auto-approve up to a limit, substitutes per item, skip or ask) decide approvals inside the customer's own rules; others still ask. Rules are set one question at a time, right after the customer makes that decision by hand (at most one question per order), not on a setup screen. Each question ends with a More about rules link to a rules page (what rules do, the customer's rules with Remove, Add a rule, turn off all automatic decisions), and each automatic decision in the timeline has a Change link. Agents get a photo check on the buy sheet (right item and freshness, no price advice: the agent never changes the list, and prices are agreed at the stall), the list sorted by where items are sold, and voice item recording. Customers get price guidance only at list time and after the order, never mid-shopping. `decision_log` for every recommendation and its outcome, and AI spend per order tracked against `ai.order_budget_kobo`. Needs the seeded market price list (the Phase 2 price CSV).
**Done when:** a returning customer reorders in two taps; an approval inside their rule is decided without asking them and shows in the timeline; an agent sees a photo-check warning for a wrong item; AI spend per order is visible in admin and under the cap.

## Phase 5 · Admin, growth and launch

Admin dashboard screens, landing page, ref codes and Meta Conversions API, alerts and observability, security review, runbooks, launch checklist.
**Done when:** ops can run a full day from the dashboard, and the launch checklist is complete.

## Intelligence stage 2 · Learning (phase number to be set)

After a few hundred orders: the price index from real purchases (item × market × day), predicted ETAs, agent quality scores in matching, buy-ahead tips, monthly spending insights, "Save the difference" into Kopkad Wealth, and general investment education cards with the disclaimer (system design section 11; counsel checks the wording first).
**Done when:** list estimates come from the price index, and insights reach customers who opted in.

## File templates

- Spec: `docs/specs/_TEMPLATE.md`
- Handoff: `docs/handoff/_TEMPLATE.md`
