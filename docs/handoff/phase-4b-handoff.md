# Phase 4B handoff · Riders and hand-offs, disputes, WhatsApp agent mode

For: claude.ai (via the founder)
Status: Complete in code, behind flags that are off in production. The staging runs (spec §1: walker → rider with one dispute; WhatsApp mode on Meta's test number) are still to do (founder checklist, spec §7).
PR: https://github.com/Ofektom/runns/pull/62 into dev · CI: see the PR
Spec: docs/specs/phase-4b-riders-disputes.md (approved 9 Dec 2026; §3.17 approved 10 Dec; disputes reworked with the founder's decisions of 11 Dec)

## 1. What was built

**Part 0 · fixes from the 4A staging run** (each with tests in the existing files)
- Admin **Settings** screen: owners change any setting or flag, typed and audited (0.1). Settings are seeded at container start (`seed --settings-only`, inserts missing keys only); `/readyz` and the admin overview list missing settings and env keys (0.5, 0.24).
- Production refuses localhost links and a missing `WEB_PUBLIC_URL` (0.2).
- Admin agent review: "Face matches the ID", readable approval blockers, Unblock sign-in (0.4, 0.26).
- Going online indoors uses `agents.online_max_accuracy_m` (0.6); a refused switch or Pay explains itself (0.7, 0.11).
- Finance shows the same-day gate; owners record float top-ups; a test-mode balance setting (0.8–0.10).
- Paystack-safe transfer references (0.13, shipped as a hotfix); money an agent spent themselves is repaid at completion (0.14).
- A found agent stays found while their phone is locked (0.12); going online asks for notifications (0.21).
- Places search ranks a place's own name first (0.16); tracking follows the stage and says "has arrived" (0.18, 0.19).
- Purchases: the buy sheet reads back what's saved and asks before a mistyped price; admins correct a purchase before settlement; the delivered order page shows what was paid per item (0.20).

**Part A · decisions and 4A follow-ups**
- Buying outside the area needs no customer OK (decision 3); Done shopping waits for Start delivery behind `features.start_delivery_handshake` (decision 10).
- Kopkad Technology Systems Ltd in the footer and privacy page; brand copy says Nigeria; coverage from `coverage.cities`.
- Join, checking, can't-deliver and PIN-locked screens match the boards; the KYC purge deletes the selfie and ID from Cloudinary.

**Part B · legs, riders, hand-offs** (`features.order_split_legs`)
- `order_legs` (shop / deliver), the split decision, sequential rider offers, the 4-digit hand-off code (5 tries, then locked), meeting point, custody change, pick-up issues, re-offer and assign-to-shopper in Live orders.
- Agent app: Find a rider (code, meeting point, the rider coming), rider pick-up, then delivery as usual. The foot agent is now also told when a rider accepts (`rider_found` notice).
- Fee split per leg, each less commission; the worst-case split order stays ≥ ₦190.

**§3.17 · runs not tied to a market**
- No shopping area; "Buy from a specific place?" on the list; flat per-zone delivery fees unless a place is named; matching by road distance with vehicle limits (walker 5 km, bicycle 10 km, motorbike zone-wide), the far-walker stretch with the customer's OK; check-in GPS refuses only when too far; place labels on check-ins and purchases.

**Part C · disputes** (`features.disputes`), reworked with the founder's decisions of 11 Dec 2026
- Reports only at the gate, before the PIN (the PIN accepts the items; Runns doesn't sell goods). Camera photos, bought items only, reasons spoiled / wrong item / short quantity.
- `disputes/service.py`: report, agent reply, decide (upheld / partial / rejected with a fault), refund from `dispute_losses`. No fault (trader, produce) can only be rejected.
- An at-fault agent is paid for the order in full and **owes** the refund (`agent_debt:{agent}`), kept from `disputes.recovery_share_bp` (50%) of each later order's earnings. Wallet and reserve are never touched; nothing is held; a debt doesn't block withdrawals. Guarantor recovery is recorded by owner/finance. Three strikes in 30 days suspend, with a critical guarantor alert while owing; three rejected reports make a customer card-only.
- Customer report screen and status card; agent dispute page ("You owe Runns" card on the account); admin Disputes board (queue by SLA, evidence, rule check, decide, escalate, guarantor recovery); Finance shows dispute losses and open recovery.

**Part D · WhatsApp agent mode** (`features.agent_whatsapp_mode`)
- `channels/agents.py`: the channel-neutral `AgentChannel` (agent code never imports WhatsApp; the API and worker register the WhatsApp adapter at start).
- `agents/wa_mode.py`: a thin adapter over the same services the app uses. ONLINE + pin / OFFLINE; Accept / Skip offers (template `agent_new_job` outside the 24-hour window); a 3-digit proof code on accept; check-in with a pin + a selfie holding the code card; item photos with "item price" captions (`agents/captions.py`), batched acknowledgements; SKIP item, DONE, GO, RIDER + pin, the gate pin and the customer's PIN.
- `ParserProvider.read_code` (Anthropic vision + fake). Below `whatsapp.code_min_confidence_pct` the photo waits in **Photos to check** (Live orders); an item photo held there (`proof_status = review`) isn't proof until accepted.
- Every Runns reply is billed to the agent; the payout takes `whatsapp.agent_reply_cost_kobo` each as its own line, shown in the wallet. Profile: "How you take orders" (App / WhatsApp), refused while an order is open. Capped at T1.

**Migration** `20261209_0014_legs_disputes.py` (with downgrade): legs, offers, place kinds, flat fees, disputes, `agent_debt`, `orders.proof_code`, `order_purchases.proof_status`, `wa_messages.agent_id`, `agent_wa_state`.

## 2. Acceptance criteria

| Criterion (spec §4) | Result | Evidence |
| --- | --- | --- |
| Part 0 findings fixed with tests | Pass in code | commits listed in §1; the 4A run's payout step passed on 9 Dec (0.23) |
| Part A decisions, company name, Nigeria copy, boards, purge | Pass | `test_copy.py`, `site.spec.ts`, `test_agent_onboarding.py` |
| Legs: unsplit order behaves as 4A; 0014 up/down keeps 4A orders | Pass | `test_legs.py`, `test_zz_migrations.py` |
| Split, rider offers, alert after 5 | Pass | `test_dispatch.py`, `test_legs.py` |
| Hand-off code locks after 5; custody moves | Pass | `test_legs.py`; e2e `agent.spec.ts` (walker → rider) |
| Fee split; worst case ≥ ₦190 on both channels | Pass | `test_money.py`, `test_pricing.py` |
| Disputes rules, money, strikes, card-only | Pass (11 Dec rules) | `test_disputes.py` |
| WhatsApp mode: proof code, replies charged, T1 cap | Pass in code | `test_wa_agent_mode.py`, `tests/channels/test_whatsapp.py` |
| WhatsApp mode on the test number, offer to M2 | **Not run** | needs the Meta test number and the approved template (§7) |
| E2E at 390×844: walker → hand-off → rider → PIN; report at the gate; agent replies; admin upholds | Pass | `agent.spec.ts`, `app.spec.ts` (mocked API) |
| Staging §1 run | **Not run** | founder checklist |
| OpenAPI and types, CHANGELOG, PHASES.md, `check:copy` | Pass | `make types`, `docs/CHANGELOG.md`, `docs/PHASES.md` |

Local results on 11 Dec: backend 813 tests (812 + one stale test fixed, all green), ruff and mypy strict clean; web tsc, eslint, `check:copy`, 99 vitest; Playwright 45 (with installed Chrome, `E2E_CHANNEL=chrome`; a few specs time out only under parallel load on this machine and pass alone).

## 3. Deviations

- **Disputes (founder, 11 Dec):** reports only at the gate (no after-delivery window); no refund without an at-fault agent; recovery only from later earnings, never from the wallet or reserve and no payout hold. The spec §3.9–3.10 and decision 6 were updated.
- **WhatsApp mode:**
  - the rider hand-off sends the meeting point and code by message; the `/h/{token}` live map page isn't built;
  - over-limit approvals, substitutes and customer chat are app-only for now (the agent is told to skip instead);
  - the far-agent consent of §3.17 isn't asked when the far agent uses WhatsApp;
  - online in WhatsApp lasts until OFFLINE or the 24-hour window closes (a WhatsApp agent sends no location stream), not `agents.offline_after_seconds`;
  - when ops accept a held photo, the agent isn't messaged (even when it releases money).
- **Rider found:** the foot agent now gets a `rider_found` notice (push, or WhatsApp in WhatsApp mode); the spec didn't list one.

## 4. Decisions needed

1. **Rule 15 `net_float` vs. decision 6.** Completion still takes unproven float back from the wallet, then the reserve (rule 15). That isn't dispute money, but it does touch the wallet. Default: unchanged until the design pass on decision 5 (agents shop with their own money).
2. **Refund to Runns credit.** The API supports `refund_to = credit` behind `refunds.credit_enabled`, but the report screen doesn't offer the choice. Default: card/bank only.
3. **WhatsApp reply cost.** `whatsapp.agent_reply_cost_kobo` is ₦14 per reply, as the spec says. Check it against what Meta actually bills Runns for these messages; it is a setting, so it can change without a deploy.
4. **Reading the proof code** costs an AI call per photo (spec §6.5). Default: not yet added to `pricing.ai_cost_kobo` for WhatsApp-agent orders; confirm whether it should be.

## 5. Suggested design changes

- System design / PRD:
  - decisions 5–12 still need the design pass (own-money shopping, city-wide dispatch, online until off, express premium, bicycle scheme);
  - rule 15 wording after decision 6 (no wallet clawback for disputes; `net_float` still nets unproven float);
  - the M1 wording in rule 15 ("GPS + live selfie") after the 10 Dec change (the selfie decides; GPS refuses only when too far);
  - the area columns on markets/orders are unused since §3.17 and can be dropped in a later migration;
  - the walker option in the quote isn't filtered by whether a walker is actually free.
- Wireframes:
  - **customer-report** (new): the at-gate report screen and the status card on the order page;
  - **agent-dispute**, **agent-account** ("You owe Runns") and **admin-disputes**: built from the spec text, no boards yet;
  - **agent-profile**: "How you take orders" (App / WhatsApp);
  - **admin-live**: "Photos to check";
  - earlier notes still open: privacy page registered address placeholder; Call between walker and rider; the `job_alerts` setting's place on the profile.

## 6. Known issues and tech debt

- Playwright's bundled Chromium doesn't run on this Mac (macOS 12); local runs use `E2E_CHANNEL=chrome`. CI uses the bundled browser.
- WhatsApp agent mode has no simulator path in `make wa-simulate` for agents yet; tests drive `wa_mode.handle` directly plus one webhook-level routing test.
- A held item photo that ops reject stays recorded as bought (it never counts as proof, so unproven float is netted at completion).

## 7. Config, secrets and setup added

- **Flags** (all false in production): `features.order_split_legs`, `features.disputes`, `features.agent_whatsapp_mode`, `features.start_delivery_handshake`.
- **New settings** (seeded at start): `disputes.recovery_share_bp` (5000) and the other `disputes.*` keys; `delivery_fee.*.flat`; `agents.max_km`, `agents.walker_stretch_km`, `checkin.slack_km`; `delivery.pin_fix_fresh_seconds`; `whatsapp.agent_reply_cost_kobo`, `agent_replies_target`, `ack_batch_seconds`, `m1_window_minutes`, `code_min_confidence_pct` (80), `agent_job_template` (`agent_new_job`); `coverage.cities`; `support.phone_display`; `purchases.*` sanity bounds.
- **Env:** `NEXT_PUBLIC_COMPANY_LEGAL_NAME` (Vercel). No new API env vars; WhatsApp mode uses the existing `WA_*` and `ANTHROPIC_API_KEY`.
- **Manual (founder checklist, spec §7):**
  1. Run `make migrate` / deploy (migration 0014 runs in the entrypoint).
  2. Meta: add the test number and recipients, put the `WA_*` values on Render, set the webhook, and **submit the `agent_new_job` template** (body: "New Runns order near {{1}}. You earn ₦{{2}} for {{3}} items. Reply ACCEPT within 90 seconds to take it.", quick-reply button "Accept").
  3. Add the market gates as landmarks in admin Places.
  4. Switch the flags on in admin Settings for the staging runs, and off afterwards if preferred.

## 8. Ready for the next phase

- Legs, rider offers and hand-offs, disputes with debt recovery, and WhatsApp agent mode are in place behind flags, with tests.
- The next phase can rely on `AgentChannel` for any agent-facing channel, `order_legs` for multi-earner orders, and `agent_debt` for amounts owed by agents.
- First: run the two staging runs (spec §1) and record the results; get the `agent_new_job` template approved; take decisions 1–4 above.
