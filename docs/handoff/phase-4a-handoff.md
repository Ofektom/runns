# Phase 4A handoff · Agents in the app

For: claude.ai (via the founder)
Status: Complete in code. The manual staging run with Paystack test transfers is still to do (founder checklist, §7).
PR: https://github.com/Ofektom/runns/pull/52 into dev · CI: see the PR
Spec: docs/specs/phase-4a-agents.md

## 1. What was built

**Backend**

- **Joining and KYC**
  - `agents/kyc.py`: the `KycProvider` interface with a `manual` adapter. It handles the steps, stores the NIN encrypted with its HMAC for uniqueness, resolves the bank account through Paystack and matches the name (`agents/names.py`).
  - `agents/review.py`: approval blockers; approve (creates the Paystack transfer recipient), reject, bank fix, guarantor confirmed, suspend and unsuspend, tier, transport.
  - Routers: `agents/router.py` (`/v1/agent`: sign-in by SMS code with consent, refresh cookie, joining steps, raw-body KYC photo uploads, online, presence, push, offers) and `admin/agents_router.py` (`/v1/admin/agents`: list, detail, signed media, audited NIN reveal, audited actions).
- **Dispatch**
  - `dispatch/directory.py`: the real `AgentDirectory` and `SupplyCheck`, chosen by `SwitchingDirectory` according to `features.order_real_agents`.
  - `dispatch/presence.py`: freshness, `rider_presence` and sampled `rider_positions`.
  - `dispatch/offers.py`: sequential offers, expiry, accept under a row lock, the no-agent refund.
  - `dispatch/assignments.py`: the agent and position for tracking and calls.
  - Today and Book ahead: `orders/slots.py` adds the `today` slot kind and `offer_from`.
- **The order's work**
  - `agents/work.py`: start shopping (live selfie plus M1), purchases (M2), approvals including `skip`, done shopping, arrive (within 150 m), complete by PIN (5 tries, then a lock and an alert), can't deliver, and unassigning silent agents.
  - `agents/orders_router.py`: `/v1/agent/orders`, with chat and Call. Call is a one-minute ticket link that redirects to `tel:`, so the number is never rendered.
- **Delivery PIN** (`orders/pin.py`): an HMAC of a server key and a per-order salt, stored only as the salt and a hash. Tracking shows it only when the agent has arrived or has a fresh fix within 300 m.
- **Notifications**
  - `notify/` holds the push sender (VAPID), the texts (no "escrow"), queueing, push first, then SMS fallback with caps, plus agent status SMS.
  - Order push subscriptions are at `/v1/orders/by-token/{token}/push-*`.
- **Agent home, wallet and profile** (`agents/home_router.py`): home, wallet (from the ledger), transactions, withdrawals with a fee preview, profile (job alerts; transport changes go to review).
- **Admin**: `admin/live_router.py` (`/v1/admin/live` and an audited unlock-pin).
- **Retention** (`ops/maintenance.py`): positions after 30 days, finished orders' push subscriptions, and KYC purges of 90 days for rejected applicants and 5 years after an agent leaves.
- **Jobs**: `notify.deliver`, `notify.sms_fallback`, `dispatch.offer_next`, `dispatch.expire_offer`, periodic `agents.go_offline_stale` and `agents.unassign_silent`.
- **Migration** `20261208_0013_agents.py`.

**Web**

- **Agent app** (`app/(agent)/agent`, `components/agent/*`, `lib/agent/*`):
  - `AgentGate`: sign in, join steps or the "we're checking" screen, then the app.
  - Screens: home with the online switch and offer overlay (`offer.tsx`), order screen by stage (start shopping, shopping list, buy-item sheet, deliver with the PIN, finished), chat, orders, wallet, profile.
  - Presence is reported as often as the API asks (`next_seconds`), and Screen Wake Lock is held during an order.
- **Customer** (`tracking-screen.tsx`, `location-screen.tsx`):
  - the delivery PIN card;
  - a cancel sheet with its preview and fee;
  - a notifications opt-in;
  - Delivery time grouped as **Today** (As soon as possible plus later-today slots) and **Book ahead** (future dates only).
- **Service workers**: `public/sw.js` (agent, scope `/agent`) and `public/sw-app.js` (customer) gain push and notification-click handlers. `lib/push.ts` is shared by both.
- **Admin**: `/admin/agents` (queue and list), `/admin/agents/[id]` (review and actions), `/admin/live`. Both are enabled in the sidebar.

## 2. Acceptance criteria

| Criterion (from the spec) | Result | Evidence |
| --- | --- | --- |
| No `runns.ng` in code, config or current docs; Kopkad footer and privacy line | Pass | Earlier commits 3a6309d and 52889ed; grep is clean |
| Cancellation: free before accept; fee kept after accept and before M1, shown before confirming; no self-cancel from shopping | Pass | `test_money.py`, `test_web_api.py`; e2e `app.spec.ts` "after paying: cancel shows the fee…" |
| KYC: 5 resumable steps; a name mismatch blocks approval until fixed; approval creates a recipient; reject shows its reason; NIN never in a response or log | Pass | `test_agent_onboarding.py`; e2e `agent.spec.ts` (join, admin approve) |
| Directory: stale, offline, busy, tier cap, distance cap; samples only with the flag off | Pass | `test_dispatch.py` (directory, distance cap via ranking, supply check) |
| Offers: 90 s → next agent; 5 offers → full refund and message; two agents can't accept (409) | Pass | `test_dispatch.py` |
| Shopping: M1 refused out of area or with an old selfie; no photo refused; auto-approve within tolerance; expiry skips; M2 at 90% releases the next tranche | Pass | `test_agent_work.py`, `test_money.py` |
| Delivery: PIN absent before arrival or 300 m; 5 wrong tries lock; a correct PIN posts the fees and the order reaches Settled | Pass | `test_agent_work.py` |
| Notifications: SMS only after 2 min unread, at most 2 per order; costs logged; economics ≥ ₦190 in the worst case | Pass | `test_dispatch.py::test_customer_sms_waits_for_unread_and_stops_at_the_cap`, `test_agent_onboarding.py` (agent push then SMS, cost logged); `test_pricing.py::test_web_worst_case_notices_keep_profit_at_190` |
| Wallet from the ledger; Withdraw shows the fee first | Pass | `test_agent_work.py`; e2e wallet step |
| Admin: Agents & KYC actions audited; Live orders shows agents' last location and stage | Pass | `test_agent_onboarding.py`, `test_agent_work.py`; e2e admin approve |
| E2E at 390×844 (mocked API) | Pass, split in three | `e2e/agent.spec.ts` (join; online → offer → shop → PIN → wallet; admin approve) and `e2e/app.spec.ts` (customer pays, cancel fee, PIN at arrival) |
| Manual in staging with Paystack test transfers | **Not done yet** | Needs the founder checklist (§7) |
| Migration 0013 up and down; OpenAPI and types; CHANGELOG; PHASES split; `check:copy` | Pass | `test_zz_migrations.py`; `make types`; `pnpm check:copy` |

Local runs:

- backend: all tests pass, plus `ruff` and `mypy --strict`;
- web: `tsc`, `eslint`, vitest (85) and `check:copy`;
- Playwright:
  - The website tests failed in CI on colour contrast: the footer's company-name line, added with the Kopkad Suite line in 3a6309d, was about 4.4:1. It is now about 5.6:1 (814eb5a), and all 8 website tests pass locally when built as CI builds them (with `NEXT_PUBLIC_WHATSAPP_CHAT_URL` set).
  - Two Google-map tests can't run locally: they need WebGL, which the local Chrome on macOS 12 lacks. CI runs them.

## 3. Deviations

- **Routes**:
  - Joining happens at `/agent` behind a gate, not at `/agent/join`.
  - Buying an item is a sheet on `/agent/orders/[id]`, and delivery is a stage of that page, not `…/items/[item]` or `…/deliver`. These are fewer routes, with the same screens.
- **Uploads**: KYC and item photos are uploaded as a raw request body (`POST …/media/{what}`), not as multipart, the same as Phase 2.1 chat media.
- **Sign-in endpoint** is `/v1/agent/auth/otp` (the spec named it `/code` in one place).
- **VAPID public key**: the web reads it from `/v1/agent/push-key` and `/v1/orders/by-token/{token}/push-key`, not from `/v1/public/config`. It needs no new Vercel variable either way.
- **The production start check** refuses a half-configured VAPID setup (a public key without a private key, or the reverse). With none set, push is off and SMS covers notices; it does not refuse on the feature flag.
- **`/admin/live`** is a table (stage, agent, age of the last fix in red after 2 minutes, ETA, Unlock PIN) plus a list of online agents. The OSM map of agents is not built yet, and Unlock lives on this page rather than on `/admin/orders/{id}`, which still shows the order's ledger only.
- **Agent deliver screen**: no map. It has the landmark, address, distance, ETA, a Directions link (Google Maps) and Call.
- **Substitute and leave-area approvals** exist in the API (`/approvals` kinds) but have no button in the buy sheet yet. Over-the-limit asking is built.
- **Test files**: the notification, admin-agent and delivery cases live in `test_agent_onboarding.py`, `test_dispatch.py` and `test_agent_work.py`. There are no separate `test_notify.py`, `test_admin_agents.py` or `test_delivery.py` files.
- **Web vitest** for the join stepper, PIN input and countdown is not added. Those screens are covered end to end in `e2e/agent.spec.ts` instead.

## 4. Decisions needed

1. **ID provider** (spec §8). Default: manual review only.
2. **KYC retention** of 90 days rejected and 5 years after exit. Default as seeded; confirm with counsel (NDPA).
3. **Leaving the area for an outlet** still needs the customer's one-tap OK (spec §7.12). Default: keep it.
4. **Agent pay when a customer cancels after accept.** Default: nothing in 4A.

## 5. Suggested design changes

- System design: agents sign in by SMS code, not the WhatsApp magic link, until WhatsApp is live.
- Wireframes:
  - **customer-location**: draw Delivery time as two tabs, Today (As soon as possible plus later-today chips) and Book ahead (future dates only).
  - **agent-deliver**: draw the "Can't deliver?" sheet (three reasons) and the locked-PIN state.
  - **agent-buy-item**: draw Substitute and "Shop outside the area" as secondary actions.
  - **live-orders**: confirm whether the map is needed on the free tier, or whether the table is enough until there are many agents.
  - **agent-join**: draw the steps other than step 3, and the "We're checking your details" screen.

## 6. Known issues and tech debt

- After a KYC purge the selfie and ID images stay in Cloudinary (only our record is cleared). Deleting the Cloudinary assets needs an Admin API call; that's a later job.
- Push needs the production build (the service worker isn't registered in development). On iPhone it needs the app added to the Home Screen (iOS 16.4+), and the app says so.
- A "Can't deliver" confirmation reuses the error line's style for its success message.
- Locally, two Google-map e2e tests can't draw WebGL on macOS 12 Chrome (CI is fine).

## 7. Config, secrets and setup added

- **Env (Render)**: `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` (a `mailto:` Ofektom address). Generate the keys with `npx web-push generate-vapid-keys`. All three are in `render.yaml` (`sync: false`) and `.env.example`.
- **Settings**: every Phase 4A setting is seeded (spec §3.18), and `location.retention_days` is 30. Run `make seed` (or the seed command on Render) after deploying, so production gets the new keys.
- **Flags to switch on in staging**: `features.order_real_agents`, `order_live_gps`, `order_live_map`, `order_live_purchases`, `order_agent_approvals`. Production stays off until the founder says so.
- **Founder checklist** (spec §9):
  - Paystack test keys with transfers enabled, and the webhook URL;
  - the VAPID keys;
  - the Termii sender ID, and update `pricing.sms_cost_kobo`;
  - `PAYSTACK_CUSTOMER_EMAIL_DOMAIN=runns.kopkad.ng`;
  - 3 to 5 trusted test agents;
  - KYC quotes.
- **The manual staging run**:
  1. sign up a test agent with Paystack's test bank;
  2. approve them;
  3. place and pay a web order;
  4. accept, start shopping, record every item;
  5. one approval;
  6. enter the PIN;
  7. approve the payout batch;
  8. check that Finance reconciliation is clean.

## 8. Ready for the next phase

- Phase 4B can rely on:
  - one agent service layer (`agents/work.py`) that a WhatsApp channel can drive;
  - offers and presence keyed by agent;
  - the PIN;
  - the notify queue with per-recipient caps;
  - the agent wallet read from the ledger.
- Before hand-offs and riders, 4B needs a leg model for split orders. In 4A, `rider_presence` is keyed by the agent.
