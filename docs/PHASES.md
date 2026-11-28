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

## Phase 2 · WhatsApp ordering

WhatsApp webhook and message log, conversation engine, English text and voice list parsing, catalog (markets, zones, price index with local names), cost-plus quote, delivery slots, order state machine up to Awaiting payment.
**Done when:** a sandbox customer sends a typed or voiced list and a location pin and gets one correct, consolidated quote message, inside the 6-message budget.

## Phase 3 · Money

Paystack dedicated virtual accounts and webhooks, double-entry ledger, Split-Milestone Escrow, completion journals, daily payouts, refunds and credit, float guard, reconciliation, unit-economics test (₦200 profit per order type).
**Done when:** a test order moves Funded to Settled with a balanced ledger and the unit-economics test passes.

## Phase 4 · Agents and delivery

Agent onboarding and KYC, tiers, dispatch, WhatsApp agent mode with metered messages, agent portal (home, runs, wallet, profile, WhatsApp tab), rider matching for foot agents, Trip mode, live tracking page, disputes.
**Done when:** a full order runs end to end (customer on WhatsApp, foot agent, rider with live tracking, delivery PIN), including one dispute.

## Phase 5 · Admin, growth and launch

Admin dashboard screens, landing page, ref codes and Meta Conversions API, alerts and observability, security review, runbooks, launch checklist.
**Done when:** ops can run a full day from the dashboard, and the launch checklist is complete.

## File templates

- Spec: `docs/specs/_TEMPLATE.md`
- Handoff: `docs/handoff/_TEMPLATE.md`
