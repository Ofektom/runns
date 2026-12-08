# Phase 3 handoff · Money (+ admin places)

For: claude.ai (via the founder)
Status: Complete in code. Live Paystack checks wait on the founder's Paystack account (§7).
PR: https://github.com/Ofektom/runns/pull/42 into dev · CI: see the PR
Spec: docs/specs/phase-3-money.md

## 1. What was built

**Payments (A1, A2)**
- `app/payments/`: `PaymentGateway` interface (`gateway.py`), the Paystack client (`paystack.py`), a fake for tests (`fake.py`), and `provider.py` to choose between them (`PAYMENT_PROVIDER` off | paystack).
- Collection (`collect.py`):
  - web Checkout starts from the order page;
  - references follow `RNP-{order code}-{quote version}-{attempt}`;
  - a double tap reuses the open checkout;
  - the verify fallback runs after 20 seconds;
  - duplicate, late, mismatched and overpaid payments are refunded; unknown references are held and alerted.
- The webhook (`webhook.py`) checks the signature, stores the raw event, defers a job and returns 200. Events are deduped on event + reference.
- WhatsApp dedicated accounts (`dva.py`) sit behind `features.whatsapp_dva` (off). Top-ups add up: a short payment is held, and the order is funded when the total is covered.
- The collection fee depends on the channel (web checkout or DVA), with optional VAT. CLAUDE.md rule 17 is amended, and the unit-economics test covers both channels.

**Ledger (A3)**
- `app/ledger/`: accounts, journals and entries; one journal per idempotency key; a deferred trigger that refuses an unbalanced journal.
- `settle.py` holds the Settled rule.
- `recon.py` runs the nightly reconciliation.
- Tracking's "Held safe · released" amounts now come from the ledger.

**Split-Milestone Escrow (A4)**
- `app/escrow/service.py` covers:
  - tranche planning by tier cap and the dispatch rule (WhatsApp agents are capped at T1);
  - M1 (inside the area, GPS within 50 m, live selfie under 2 minutes old);
  - M2 (proof of 90% of the money released so far);
  - approved extras as their own tranche;
  - completion, which nets unproven float from the wallet, then the reserve, then raises an alert;
  - the change refund and full refunds before shopping.
- Transfers (`payments/transfers.py`) get a new reference for each attempt. Failures retry with a backoff (60 s, 5 min, 30 min), then raise an alert. A reversal re-credits the float and sends again.

**Payouts (A5)** (`agents/payouts.py`)
- A daily batch at 18:00 Lagos time, with a 10% reserve up to ₦5,000.
- Sending waits for approval.
- Instant withdrawal exists as a domain function only.

**Refunds (A6)** (`payments/refunds.py`)
- Refunds go through the Paystack Refund API.
- When a refund needs attention, the customer gives an account on the order page; Paystack resolves the name and the customer confirms it. The number is encrypted, shown as the last 4 digits only, and cleared once the refund is processed.
- Outside the refund window the money goes by bank transfer.
- One open refund per payment. Credit is off.

**Float gate (A7)**
- `payments/float_check.py` and `orders/float_gate.py`: "As soon as possible" is offered only while open commitments fit within the Paystack balance minus the margin.
- The balance is cached for 60 seconds. If Paystack can't be reached, same-day is turned off.

**Reconciliation and admin Finance (A8)**
- `admin/finance_router.py` covers reconciliation, resolving issues, payouts, approval, refunds, retry or switching to transfer, retrying a tranche, an order's ledger, and alerts with acknowledge. Every action is audited.
- Web pages: `/admin/finance`, `/admin/finance/payouts`, `/admin/finance/refunds` and `/admin/orders/{id}`, in the existing admin style. The Finance menu item is hidden from support and marketing.

**Customer web**
- `components/app/pay-panel.tsx`: the Paystack InlineJS popup, then "Confirming your payment…", then "Your money is held safe until you confirm delivery."
- `components/app/refund-cards.tsx`: refund cards and the account form.

**Admin Places (Part B)**
- API (`admin/places_router.py`, `catalog/place_editor.py`): list with counts, add, edit (admin-added places only), hide, unhide, and the duplicate check. Every change is audited, with the shape as GeoJSON.
- OpenStreetMap import (`catalog/osm.py`, `catalog/places.py`): roads now come in as their lines (`out geom`) and are matched on `osm_id`. A re-import never un-hides a place or touches an admin-edited one.
- Search, the pin label and the street line use `geom` and skip hidden places.
- Web: `/admin/places` (`components/admin/places.tsx`, `places-map.tsx`, `lib/admin/place-editor.ts`), on desktop and phone. You can:
  - tap the map to add points, use "Add point here" from GPS (refused when worse than ±30 m), or type points when the map can't load;
  - drag points, and Undo;
  - see a road's point count and length.
- The admin shell has a scrolling menu row on phones.

**Other**
- Two [SAMPLE] agents (T0, T1) are seeded.
- Raw webhooks are pruned after 30 days.
- The copy scan now covers the payment modules.
- CLAUDE.md rule 21: the Supabase region is eu-west-1.

## 2. Acceptance criteria

| Criterion (from the spec) | Result | Evidence |
| --- | --- | --- |
| Web pay at 390×844: popup, Confirming, Funded; funded only by the webhook or the verify fallback | Pass | e2e `app.spec.ts` "pay with Paystack…" (stubbed InlineJS; still Confirming until the mock webhook runs); `test_money.py::test_web_pay_funds_only_from_the_webhook…`, `test_the_verify_fallback…` |
| Bad signature rejected; duplicate funds once; late payment refunded; underpaid DVA asks for the rest | Pass | `test_a_bad_signature…`, `test_web_pay_funds_only…`, `test_a_payment_after_the_order_expired…`, `test_an_underpaid_dva_transfer…` |
| Every journal balanced; one journal per key | Pass | `test_ledger.py` (trigger refuses unbalanced), happy-path check over all journals |
| Happy path to Settled, `customer_funds` = 0, profit ₦200 ± ₦10 | Pass | `test_an_order_runs_from_funded_to_settled…` (profit equals the quote's planned profit) |
| Tranches: caps, dispatch rule, failed → retry → alert, reversed → re-credit, stamp duty ≥ ₦10,000 | Pass | `test_the_dispatch_rule…`, `test_a_failed_tranche_is_retried…`, happy path checks ₦25 + ₦50 duty |
| Refunds: card; needs-attention → account → retry; transfer fallback; credit off | Pass | `test_a_needs_attention_refund…`, `test_outside_the_refund_window…`, `test_credit_is_off_by_default` |
| Float gate: ASAP hidden when commitments exceed balance − margin; balance at most once a minute | Pass | `test_asap_is_offered_only_while…`, `test_the_gate_fails_closed…` |
| Reconciliation: injected mismatch → issue + alert, shown in admin | Pass | `test_reconciliation_raises_issues…`, `test_admin_finance_roles_actions_and_audit` |
| Unit economics, every order type × both channels, also with VAT 7.5% | Pass | `test_pricing.py` matrix |
| Admin Finance: owner and finance act, ops view, audited | Pass | `test_admin_finance_roles_actions_and_audit`; e2e "support doesn't see Finance" |
| Places: road found along its length, street line, survives re-import, hidden stays hidden, duplicate warning, 403 and no buttons, audit | Pass | `tests/test_admin_places.py` (7 tests); e2e `admin-places.spec.ts` |
| E2E: add "Akpabio Street" in admin, then find it on the location screen | Pass | e2e `admin-places.spec.ts` (mocked API, as all e2e tests are) |
| CLAUDE.md 17 and 21, CHANGELOG, OpenAPI, web types, migration with downgrade | Pass | `test_zz_migrations.py` (0012 up and down), `make types` |
| Manual Paystack test-mode checks (card, Pay with Transfer, transfer, refund, webhook names, fee line) | Not done | Needs the founder's Paystack test keys (§7) |

## 3. Deviations

- **Customer endpoints keep the existing paths:**
  - `POST /v1/orders/by-token/{token}/pay` (not `/v1/orders/{id}/payments`);
  - `GET /v1/orders/by-token/{token}/payment`, `…/refunds`, `…/refunds/{id}/account` and `…/account/confirm` (not `/v1/o/{token}/…`).
  - This matches the order page's other endpoints.
- **When the payment window has passed,** Pay is refused (`window_passed`) and the order expires; it isn't re-priced. There's no awaiting_payment → quoted edge. The customer orders again ("Order this again" from Your orders).
- **The confirm sheet doesn't open Paystack itself.** After checkout the app opens the order page as before, and Pay there opens the popup. That's one extra tap, and it gives the "Confirming" and Funded states a single home.
- **`NEXT_PUBLIC_PAYSTACK_PUBLIC_KEY` isn't needed.** The popup resumes the transaction from the access code our API creates, and the API returns its public key. Nothing was added to Vercel.
- **Extra tranches:**
  - an extra is allowed up to the basket − the amount proven − the quoted value of items still to buy;
  - its ₦10–₦25 transfer fee comes out of the customer's change (§6 Q3 default);
  - the price pause compares the price to the quoted unit price × quantity.
- **Release and payout journals post when the transfer is queued.** A reversal journal undoes them on final failure.
- **The admin Places map** offers typed latitude and longitude points when the map can't load (no WebGL, tiles down). The e2e tests use this path, because they block public tiles.
- **Admin Finance and the order page have no wireframe yet.** They're minimal and in the existing admin style, as the spec says.

## 4. Decisions needed

1. **VAT on Paystack fees** (Q1). Default `vat_bp` = 0. Check the fee line on the first test transaction and set it to 750 if Paystack adds VAT.
2. **Refund windows for bank transfer and USSD** (Q2). Default 30 days, then a transfer. Card is 365 days.
3. **Full refunds lose Paystack's collection fee** (Q4). Default: Runns absorbs it in Phase 3. Decide whether customer cancellations after payment carry a fee.
4. **Settled doesn't wait for the daily payout** (Q7, `ledger.settle_waits_for_payout` = false). Say if it should.
5. **Paystack customer email:** Paystack needs an email for each payment. Runns sends `c-{customer id}@{PAYSTACK_CUSTOMER_EMAIL_DOMAIN}`, which must be a domain Runns controls; the production start refuses an empty or `.invalid` domain. Until the Runns domain exists, a subdomain of `kopkad.ng` works.

## 5. Suggested design changes

- **Wireframes:**
  - order page: a "Confirming your payment…" state and refund cards, with the needs-attention account form (bank picker, 10-digit number, then "Send ₦X to NAME · account ending 1234?"). These were built from the existing card and sheet styles.
  - Admin Finance (reconciliation, payouts, refunds, order ledger): Phase 5 should design them.
  - `admin-places`: typed points when the map can't load.
- **System design:** record that the popup's success callback never funds an order. Only the webhook or the server's verify call does.

## 6. Known issues and tech debt

- **Webhook event names** (Q6): `charge.success`, `transfer.success|failed|reversed`, `refund.processed|failed|needs-attention|pending` and `dedicatedaccount.assign.*` come from Paystack support pages. Confirm them from real test-mode webhooks. Unknown events are stored and never dropped.
- **The DVA flow** was built against Paystack's documented flow and is untested against Paystack (flag off; Q9).
- **Two test flakes, both timing and both passing on re-run:**
  - `tests/channels/test_whatsapp.py::test_rate_limited_messages_are_stored_not_processed` can fail when its four posts straddle a minute (the per-minute window);
  - e2e `maps.spec.ts` "google: search with a session token…" failed once under parallel load.
- **Payouts and settlements:** payout lines show the owner as `agent …abc123` until Phase 4 gives agents real names. Settlement journals use the Settlements API; Q5's balance-increase fallback isn't built, and a gap shows up as a recon issue.
- **Places:** existing OpenStreetMap roads stay points until `make import-places` runs again after deploy (Q11).

## 7. Config, secrets and setup added

- **API env** (`render.yaml` `sync: false`, `backend/.env.example`):
  - `PAYMENT_PROVIDER` (off | paystack; default off);
  - `PAYSTACK_SECRET_KEY`;
  - `PAYSTACK_PUBLIC_KEY`;
  - `PAYSTACK_CUSTOMER_EMAIL_DOMAIN`.
- **Settings** (seeded):
  - `payments.verify_after_seconds`, `payments.checkout_channels`, `features.whatsapp_dva`, `paystack.webhook_ips`;
  - `escrow.m1_*`, `escrow.m2_*`, `transfers.*`, `payouts.*`, `refunds.*`;
  - `float.balance_cache_seconds`, `float.balance_stale_seconds`;
  - `recon.time`, `recon.settle_sla_hours`, `ledger.settle_waits_for_payout`, `places.*`.
- **Fee rules:** `collection_fee.web_checkout`, `collection_fee.dva` (migration 0012 adds them to seeded databases).
- **After deploy:** run `make seed` (new settings and the two sample agents), then `make import-places` (roads as lines).
- **Founder checklist** (spec §7):
  - register the business;
  - complete Paystack compliance and test-to-live activation;
  - enable Transfers and turn off OTP for API transfers;
  - set a Manual Payout Account ("Settled to Balance");
  - for WhatsApp, enable DVA;
  - set the webhook URL `https://runns.onrender.com/v1/webhooks/paystack`;
  - put the keys on Render, then set `PAYMENT_PROVIDER=paystack`;
  - top up the float if "as soon as possible" is wanted on day one.
- **Then the manual sandbox checks in spec §5:** one card payment, one Pay with Transfer, one transfer to a sample recipient, one refund, and the fee line.

## 8. Ready for the next phase

- Phase 4 can call the escrow domain functions directly from the agent API: `assign`, `check_in`, `record_proof`, `approve_extra`, `dispatch`, `arrive`, `complete` and `refund_order`. The `assign` … `complete` edges are already open.
- KYC must create `transfer_recipients` (with name matching) for real agents; the [SAMPLE] agents have none, so nothing is ever sent to them.
- Disputes (`dispute` and `resolve`) are still refused and need their money rules.
- The withdrawal button can call `payouts.request_withdrawal`.
