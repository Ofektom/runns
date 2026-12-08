# Phase 3 spec · Money (+ admin places)

Status: Approved (founder, 2026-12-08: "continue with phase 3"; §6 defaults taken)
Phase prompt: 2026-12-04 (Part A money, Part B admin places, Part C Phase 2 close-out)
Branch: `feat/phase-3-money` → PR into `dev`. Everything runs in Paystack **test mode** in this phase.

## 1. Goal

A web order is paid with Paystack Checkout. The money is held and released to the agent in tranches by milestone. Fees post at completion, change is refunded, and the order reaches **Settled** with a balanced ledger and ₦200 ± ₦10 profit. Separately, admins can add, edit and hide places, which feed address search, the name under the pin and the tracking street line.

We know it works when:
- a test order runs Funded → M1 → M2 → extra approval → Completed → payout → refund of change → Settled, with every journal balanced, `customer_funds:{order}` at zero, and Runns' profit at ₦200 ± ₦10;
- the unit-economics test passes for every order type on both collection channels;
- an admin adds "Akpabio Street" and a customer finds it from the location screen.

## 2. Scope

**In scope**
- A1 Paystack Checkout on the web (InlineJS popup), with a payment window, re-pricing after it, a supply check before payment, the webhook, and a verify fallback. The WhatsApp dedicated account (DVA) sits behind `features.whatsapp_dva` (off).
- A2 Collection fee by channel (`web_checkout` | `dva`) in `fee_rules`, with an optional VAT rate.
- A3 Double-entry ledger: accounts, journals, the Settled rule, and tracking's held and released amounts read from the ledger.
- A4 Split-Milestone Escrow as domain functions: tranche planner, M1, M2, extra approval, M3, and Paystack transfers with retries and alerts.
- A5 Wallets, a daily payout batch with admin approval, the trust reserve, and instant withdrawal (domain function only).
- A6 Refunds through the Paystack Refund API: the needs-attention flow with a resolved account, a transfer fallback outside the refund window, refunds shown on `/o/{token}`, and credit behind a flag (off).
- A7 `BalanceGate` replaces the open gate. Research on faster settlement is in §8.
- A8 Nightly reconciliation, alerts, and minimal admin Finance pages.
- A9 Copy rule and secrets.
- B1–B8 Admin Places (`/admin/places`), desktop and phone.
- C CLAUDE.md fixes: the rule 21 Supabase region, and the rule 17 amendment from A2.

**Out of scope (later phases)**
- Agent screens, real dispatch, KYC, bank-name matching (Phase 4). Phase 3 drives agent steps through domain calls and test fixtures.
- Disputes and their money (Phase 4). The `dispute` and `resolve` edges stay refused.
- The full admin Finance design (Phase 5; claude.ai designs it).
- Customer top-up when approved extras exceed the money held (see §6, Q3).
- Live Paystack keys (after Paystack approves the business), and any Monnify code (proposal only, §8).
- Editing OpenStreetMap from Runns, and suggesting places from orders.

## 3. Design

### 3.1 Data model changes (migration `0012_money_and_places`, with downgrade; 0011 went to Phase 2.4)

All money is `BIGINT` kobo. All IDs are UUIDv7.

| Table | Key columns | Notes |
| --- | --- | --- |
| `payments` | `order_id`, `customer_id`, `provider` (`paystack`), `kind` (`checkout` \| `dva`), `reference` **unique**, `quote_version`, `amount_kobo`, `paid_kobo`, `fee_kobo`, `channel` (`card` \| `bank_transfer` \| `ussd` \| `dva`), `status` (`initialized` \| `pending` \| `success` \| `failed` \| `abandoned` \| `late` \| `mismatch`), `access_code`, `payer_account_last4`, `payer_bank`, `paid_at`, `settled_at`, `expires_at` | One row for each attempt. `reference` is our idempotency key: `RNP-{order code}-{quote_version}-{attempt}`. |
| `provider_events` | `provider`, `event`, `dedupe_key` **unique**, `payload` JSONB, `signature_ok`, `received_at`, `processed_at` | The raw webhook is kept before any work is done (rule 4). Pruned after 30 days (rule 21). `dedupe_key` = event + data.reference (or data.id). |
| `dedicated_accounts` | `customer_id` unique, `paystack_customer_code`, `account_number_enc`, `account_last4`, `bank_name`, `account_name`, `status` | Only used when `features.whatsapp_dva` is on. The account number is encrypted at the column level (rule 10). |
| `ledger_accounts` | `code` unique (e.g. `agent_float:{uuid}`), `kind` (`asset` \| `liability` \| `revenue` \| `expense`), `owner_type`, `owner_id` | Created lazily on first use. |
| `ledger_journals` | `idempotency_key` **unique**, `kind`, `order_id`, `memo`, `posted_at`, `posted_by` | One journal per idempotency key (rule 3). |
| `ledger_entries` | `journal_id`, `account_id`, `debit_kobo`, `credit_kobo` (one is zero, both ≥ 0) | A deferred constraint trigger checks Σdebit = Σcredit per journal at commit. There is no balance column: balances are `SUM` queries (rule 2). |
| `tranches` | `order_id`, `agent_id`, `seq`, `kind` (`planned` \| `extra`), `amount_kobo`, `milestone` (`M1` \| `M2` \| `extra`), `status` (`planned` \| `unlocked` \| `sending` \| `sent` \| `failed` \| `reversed`), `idempotency_key` unique | Planned at Funded, using the assigned agent's tier caps. |
| `transfers` | `purpose` (`tranche` \| `payout` \| `refund_fallback` \| `reserve_release`), `ref_id`, `recipient_code`, `amount_kobo`, `fee_kobo`, `stamp_duty_kobo`, `reference` **unique**, `attempt`, `status` (`queued` \| `pending` \| `success` \| `failed` \| `reversed`), `failure_reason` | Each attempt gets a new reference: `{idempotency_key}-a{n}`. |
| `transfer_recipients` | `owner_type` (`agent` \| `rider` \| `customer`), `owner_id`, `bank_code`, `account_last4`, `account_number_enc`, `account_name`, `recipient_code` | Phase 3 fixtures only. Phase 4 KYC name-matches these. |
| `agents` (minimal) | `tier`, `status`, `transport_mode`, `channel` | A slim table, so tranches, wallets and payouts have an owner. Phase 4 extends it. Seeded with two **sample** agents (T0 and T1), marked `is_sample`. |
| `milestones` | `order_id`, `agent_id`, `kind` (`M1` \| `M2`), `evidence` JSONB (GPS + accuracy, selfie `media_id`, purchase ids), `passed`, `reason` | The audit trail for each unlock. |
| `refunds` | `order_id`, `payment_id`, `reason` (`change` \| `skipped_item` \| `cancelled` \| `late_payment` \| `duplicate` \| `overpaid` \| `no_agent`), `amount_kobo`, `method` (`refund_api` \| `transfer`), `paystack_refund_id`, `status` (`queued` \| `pending` \| `processing` \| `needs_attention` \| `processed` \| `failed`), `account_last4`, `account_name`, `approved_by` | One open refund per payment at a time (Paystack processes them one after another). |
| `payout_batches` / `payout_lines` | Batch: `date`, `status` (`pending_approval` \| `approved` \| `sending` \| `done`), `approved_by`. Line: `owner`, `gross_kobo`, `netted_float_kobo`, `reserve_kobo`, `fee_kobo`, `net_kobo`, `transfer_id` | One line per agent or rider per day. |
| `recon_runs` / `recon_issues` | Run: `date`, `status`, counts. Issue: `kind`, `ref`, `expected_kobo`, `actual_kobo`, `status` (`open` \| `resolved`), `resolved_by`, `note` | |
| `alerts` | `kind`, `severity`, `ref`, `message`, `status`, `acked_by` | Minimal. Phase 5 adds delivery (email or push). Shown on admin Overview and Finance. |
| `places` (changed) | + `geom geometry(Geometry, 4326)` (Point or LineString), `hidden` bool, `hidden_reason`, `admin_locked` bool, `osm_id`, `updated_at`, `updated_by` | `point` is kept as the representative point (the middle of the line for roads), so older code still works. `is_active` is kept equal to `NOT hidden` by a check constraint (the same pattern as markets). GiST index on `geom`, trigram index on `lower(name)`. |

The order gets `paid_at` and `settled_at`. Its status still moves only through `transition()`.

### 3.2 API

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| POST | `/v1/orders/{id}/payments` | customer (order token) | Checks supply and the payment window (re-pricing if the window has passed), initialises the Paystack transaction, returns `{reference, access_code, amount_kobo, public_key}`. |
| GET | `/v1/o/{token}/payment` | customer | Payment status for the "Confirming your payment…" state. After `payments.verify_after_seconds` (20), the server calls Paystack Verify once. A success there goes into the **same** `apply_charge` job as the webhook. The browser's popup callback never funds an order. |
| GET | `/v1/o/{token}/refunds` | customer | Each refund with its amount, reason and status. |
| POST | `/v1/o/{token}/refunds/{id}/account` | customer | Needs-attention only: bank and account number → Resolve Account → returns the account name for the customer to confirm. Rate limited. |
| POST | `/v1/o/{token}/refunds/{id}/account/confirm` | customer | Calls Retry Refund with that account. |
| GET | `/v1/public/banks` | customer | Paystack List Banks, cached for 24 hours. |
| POST | `/v1/webhooks/paystack` | Paystack | Checks the signature, keeps the raw payload, defers a job, returns 200 (rule 4). |
| GET | `/v1/admin/finance/recon?date=` | owner, finance, ops | Reconciliation report and open issues. |
| POST | `/v1/admin/finance/recon/issues/{id}/resolve` | owner, finance | Resolves an issue with a note (audited). |
| GET | `/v1/admin/finance/payouts` | owner, finance, ops | Batches and their lines. |
| POST | `/v1/admin/finance/payouts/{id}/approve` | owner, finance | Approves a batch and sends it (audited). |
| GET | `/v1/admin/finance/refunds?status=` | owner, finance, ops | Refunds needing attention, failed or pending. |
| POST | `/v1/admin/finance/refunds/{id}/retry` | owner, finance | Retries a refund, or switches it to the transfer fallback (audited). |
| GET | `/v1/admin/orders/{id}/ledger` | owner, finance, ops | The order's journals and entries. |
| GET | `/v1/admin/alerts` · POST `…/{id}/ack` | all admin roles / owner, finance, ops | |
| GET | `/v1/admin/places?q=&kind=&source=&status=` | all admin roles | List, filters and counts (B1). |
| POST | `/v1/admin/places` | owner, ops | Add (B2). Returns 409 `possible_duplicate` with the matches unless `confirm_duplicate: true` or `hide_place_id` is sent (B5). |
| PATCH | `/v1/admin/places/{id}` | owner, ops | Edit an admin-added place (B3). Returns 403 for OpenStreetMap places. |
| POST | `/v1/admin/places/{id}/hide` · `/unhide` | owner, ops | Hide or unhide any place, with an optional reason (B4). |
| POST | `/v1/admin/places/check-duplicate` | owner, ops | The live duplicate warning while the form is open. |

Errors use problem+json. The OpenAPI schema and the web types are regenerated.

### 3.3 State machine changes

| From | Event | To | Who / when | New in Phase 3 |
| --- | --- | --- | --- | --- |
| awaiting_payment | `pay` | **funded** | `apply_charge` job (webhook, or the verify fallback), amount ≥ quote total | opened |
| awaiting_payment | `expire` | expired | payment window passed (existing job) | unchanged |
| expired / cancelled | (none) | (none) | A payment that lands late is recorded as `late` and refunded in full automatically. The order **never** moves. | new rule |
| funded, agent_assigned | `refund` | **refunded** | no agent, customer cancels before shopping, or admin; only while no tranche has been sent | opened (agent_assigned added) |
| funded | `assign` | agent_assigned | domain call (sample agent in tests) | opened early for domain calls only; no agent API |
| agent_assigned | `start_shopping` | shopping | M1 passed and tranche 1 sent | opened early |
| shopping | `need_approval` / `approve` | extra_approval / shopping | domain call | opened early |
| shopping | `dispatch` | out_for_delivery | domain call | opened early |
| out_for_delivery | `arrive` | arrived | domain call | opened early |
| arrived | `complete` | **completed** | delivery PIN / Confirm (domain call). Posts the completion journals. | opened early |
| completed | `settle` | **settled** | `ledger.try_settle` job, once every payout, refund and fee for the order has posted and `customer_funds:{order}` = 0 | opened |
| arrived → disputed, disputed → completed | `dispute` / `resolve` | | | still Phase 4 (refused) |

"Opened early" means the edge moves into `TRANSITIONS` and is driven by domain services that Phase 4's agent API will call. No agent-facing endpoint is added in Phase 3.

`refunded` stays terminal for the order. Its money closes when its refund row reaches `processed`. Reconciliation checks that `customer_funds:{order}` = 0 after that.

```
awaiting_payment ──pay──▶ funded ──assign──▶ agent_assigned ──start_shopping(M1)──▶ shopping ⇄ extra_approval
     │ expire                 │ refund            │ refund                                │ dispatch
     ▼                        ▼                   ▼                                       ▼
  expired (late pay → auto refund)  refunded ◀────┘              out_for_delivery ──arrive──▶ arrived ──complete──▶ completed ──settle──▶ settled
```

### 3.4 Collection flow (A1)

**Web (`web_checkout`)**

1. On the confirm sheet, Pay calls `POST /orders/{id}/payments`. The server:
   - runs `SupplyCheck` (still the stub; Phase 4 makes it real). If there's no agent, it shows the existing empty state and initialises nothing;
   - checks the window: if `now > payment_expires_at`, it re-prices (a new quote version), and the sheet shows the new total before Pay is enabled again;
   - initialises a transaction for the exact `total_kobo` with `reference`, `channels: [card, bank_transfer, ussd]`, `metadata {order_id, quote_version}`, and a `callback_url` to `/o/{token}`.
2. The web loads Paystack InlineJS only on this sheet and calls `resumeTransaction(access_code)`. When the popup closes (paid or not), it goes to `/o/{token}`.
3. `/o/{token}` shows "Confirming your payment…" while the order is in `awaiting_payment` and a payment is `pending`. It polls `GET /o/{token}/payment` every 3 s for up to 2 minutes, then every 10 s.
4. `charge.success` webhook → `apply_charge(reference)` (procrastinate, queueing lock per reference):
   - unknown reference → alert;
   - amount below the quote total → `mismatch`, alert, full refund;
   - order still `awaiting_payment` and the quote version matches → collection journals, `transition(pay)`, then the tranche plan;
   - order expired or cancelled, or another payment already funded it → `late` or `duplicate`, then an automatic full refund (A6);
   - amount above the total (possible on DVA) → the excess becomes an `overpaid` refund.
5. The channel (`authorization.channel`), the fee, and the payer's last 4 digits and bank (when sent) are recorded on the payment.

**WhatsApp (`dva`, behind `features.whatsapp_dva`, off)**
- One DVA per customer, created on the first confirm (Paystack customer → dedicated account) and reused for every order.
- `charge.success` with a `dedicated_nuban` authorization is matched to the customer's single open `awaiting_payment` order:
  - exact amount, or more → Funded, with any excess refunded;
  - less → the money is held on the order, and one consolidated message asks for the balance (it uses the existing payment message slot, so the budget stays at 6);
  - no open order → a `late` refund.
- Built and tested with fakes. It stays off until Meta verification is done.

**Webhook handling** (rules 4 and 5)
- `x-paystack-signature` is checked as HMAC-SHA512 of the raw body with the secret key, in constant time. A bad signature gets a 401 and nothing is stored apart from a counter.
- The raw payload is stored in `provider_events` (unique `dedupe_key`). A duplicate returns 200 and does nothing. The job is deferred in the same transaction. Target p95 under 200 ms.
- Events handled:
  - `charge.success`;
  - `transfer.success`, `transfer.failed`, `transfer.reversed`;
  - `refund.pending`, `refund.processing`, `refund.processed`, `refund.failed`, `refund.needs-attention`;
  - `dedicatedaccount.assign.success` and `dedicatedaccount.assign.failed` (DVA only).
  - Unknown events are stored and ignored.
  - *Check against the live docs before coding:* Paystack's developer docs refuse automated reads (403), so these names come from Paystack's support site and a third-party catalogue. The names for a rejected bank transfer (Pay with Transfer) and for needs-attention will be confirmed from a real test-mode webhook. Until then, the handler matches on `event` and keeps anything unknown.
- An optional IP allow-list (`paystack.webhook_ips`, empty = off). The client IP comes from the one trusted proxy hop (rule 21).

### 3.5 Money and ledger (A2, A3)

**Collection fee by channel (A2).** New fee rule codes:
- `collection_fee.web_checkout`: `{kind: percent_flat_cap, rate_bp: 150, flat_kobo: 10000, flat_waived_below_kobo: 250000, cap_kobo: 200000, vat_bp: 0}`;
- `collection_fee.dva`: `{kind: percent_cap, rate_bp: 100, cap_kobo: 30000, vat_bp: 0}`.

`pricing.service_fee(quote)` takes `collection_channel` (`web_checkout` | `dva`). The order channel maps to it: web → `web_checkout`, WhatsApp → `dva`. A diaspora card link on WhatsApp would use `web_checkout`. The old `collection_fee` code is kept, read-only, for old quotes.

**VAT.** I could not confirm whether Paystack adds 7.5% VAT to Nigerian fees. Its pricing page and docs refuse automated reads, and no source says so for Nigeria (the VAT-exclusive wording found applies to South Africa, Côte d'Ivoire and international fees). Each collection rule therefore carries `vat_bp`, default 0. The founder confirms it from the first test-mode transaction's fee line or a Paystack invoice (Q1). With `vat_bp = 750`, every sample still lands between ₦195 and ₦202 profit (below).

**Effect on the customer price** (current seed: bicycle 2.6 km, motorbike or walker 5 km; computed with the real `service_fee` code):

| Basket | Order channel → collection | Collection fee | Service fee now | Service fee after A2 | Customer pays in total | Runns profit | With 7.5% VAT: fee / profit |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ₦8,000, 4 items, bicycle | web → web_checkout | ₦260.65 | ₦50 | **₦210** (+₦160) | ₦10,710 | ₦201.35 | ₦230 / ₦201.48 |
| ₦8,000, 4 items, bicycle | WhatsApp → dva | ₦105.80 | ₦80 | ₦80 | ₦10,580 | ₦200.20 | ₦90 / ₦202.16 |
| ₦20,000, 8 items, bicycle | web → web_checkout | ₦451.75 | ₦230 | **₦450** (+₦220) | ₦23,450 | ₦200.25 | ₦480 / ₦195.89 |
| ₦20,000, 8 items, bicycle | WhatsApp → dva | ₦232.60 | ₦260 | ₦260 | ₦23,260 | ₦203.40 | ₦270 / ₦195.85 |
| ₦50,000, 15 items, motorbike | web → web_checkout | ₦928.00 | ₦70 | **₦700** (+₦630) | ₦55,200 | ₦199.00 | ₦770 / ₦198.28 |
| ₦50,000, 15 items, motorbike | WhatsApp → dva | ₦300.00 | ₦100 | ₦100 | ₦54,600 | ₦201.00 | ₦120 / ₦198.50 |
| ₦50,000, 15 items, walker | web → web_checkout | ₦911.95 | ₦270 | **₦880** (+₦610) | ₦54,130 | ₦197.55 | ₦950 / ₦198.03 |
| ₦50,000, 15 items, walker | WhatsApp → dva | ₦300.00 | ₦300 | ₦300 | ₦53,550 | ₦203.50 | ₦320 / ₦201.00 |

What this means:
- Web checkout costs the customer ₦160–₦630 more than a WhatsApp DVA payment on the same basket, and the gap grows with the basket (1.5% against 1% capped at ₦300).
- The margin holds on both channels. The website pricing page and `/v1/public/fees` keep showing fee bands, and the service fee note says it includes payment costs.
- Option for later (not built): show a "Pay by bank transfer to your Runns account" option on the web once DVAs are live, at the DVA price.

**Ledger accounts**

| Account | Kind | Holds |
| --- | --- | --- |
| `paystack_clearing` | asset | Collected by Paystack, not yet in the transfer balance |
| `paystack_balance` | asset | Paystack transfer balance (the float) |
| `customer_funds:{order}` | liability | Money received for one order until it settles |
| `agent_float:{agent}` | asset (owed by the agent until proven) | Item money released and not yet proven |
| `agent_wallet:{agent}` / `rider_wallet:{rider}` | liability | Earned fees waiting for payout |
| `agent_reserve:{agent}` | liability | Trust reserve (10% of payouts until ₦5,000) |
| `refunds_payable` | liability | Refunds approved and not yet processed |
| `customer_credit:{customer}` | liability | Only if `refunds.credit_enabled` (off) |
| `unmatched_receipts` | liability | Money we can't match yet (unknown reference, or a DVA payment with no open order) |
| `platform_revenue` | revenue | 15% commission + service fee + extra-tranche cost recovery |
| `provider_fees` | expense | Paystack collection fees, transfer fees, stamp duty |

**Journals for the ₦20,000 sample basket** (web checkout; one T0 sample agent who shops and delivers by bicycle; quote total ₦23,450 = basket ₦20,000 + shopping ₦1,500 + delivery ₦1,500 + service ₦450). Story: tranche 1 ₦10,000 at M1; the agent proves ₦9,600; fish costs ₦400 over its estimate and the customer approves; tranche 2 ₦10,000 at M2; the agent proves ₦10,100 more (₦19,700 in all); ₦700 of float is unproven at completion; change ₦300.

| # | Journal (idempotency key) | When | Debit | Credit | Amount |
| --- | --- | --- | --- | --- | --- |
| 1 | `collect:{reference}` | charge.success | paystack_clearing | customer_funds:{order} | ₦23,450.00 |
| 2 | `collect_fee:{reference}` | same job | provider_fees | paystack_clearing | ₦451.75 |
| 3 | `release:{tranche1}` | M1 passed, transfer queued | agent_float:{A} | paystack_balance | ₦10,000.00 |
| 4 | `release_fee:{tranche1}` | transfer.success (actual fee) | provider_fees | paystack_balance | ₦75.00 (₦25 + ₦50 stamp duty) |
| 5 | `proof:{purchase ids}` | purchases proven | customer_funds:{order} | agent_float:{A} | ₦9,600.00 |
| 6 | `release:{tranche_extra}` | extra approval approved | agent_float:{A} | paystack_balance | ₦400.00 |
| 7 | `release_fee:{tranche_extra}` | transfer.success | provider_fees | paystack_balance | ₦10.00 |
| 7b | `extra_cost:{tranche_extra}` | same | customer_funds:{order} | platform_revenue | ₦10.00 (customer pays the extra transfer: Q3) |
| 8 | `release:{tranche2}` | M2 passed (≥ 90% of ₦10,400 released so far) | agent_float:{A} | paystack_balance | ₦10,000.00 |
| 9 | `release_fee:{tranche2}` | transfer.success | provider_fees | paystack_balance | ₦75.00 |
| 10 | `proof:{…}` | more purchases proven | customer_funds:{order} | agent_float:{A} | ₦10,100.00 |
| 11 | `complete:{order}` | `complete` | customer_funds:{order} | agent_wallet:{A} ₦2,550.00 (85% of ₦3,000) · platform_revenue ₦900.00 (₦450 commission + ₦450 service fee) | ₦3,450.00 |
| 12 | `net_float:{order}` (M3) | same transaction | agent_wallet:{A} | agent_float:{A} | ₦700.00 |
| 13 | `refund:{refund id}` | change refund approved | customer_funds:{order} | refunds_payable | ₦290.00 (₦300 − ₦10, line 7b) |
| 14 | `refund_paid:{refund id}` | refund.processed | refunds_payable | paystack_balance | ₦290.00 |
| 15 | `settle:{settlement id}:{reference}` | T+1 settlement data | paystack_balance | paystack_clearing | ₦22,998.25 |
| 16 | `payout:{line}` | 18:00 batch approved, transfer.success | agent_wallet:{A} | paystack_balance ₦1,665.00 · agent_reserve:{A} ₦185.00 (10%) | ₦1,850.00 |
| 17 | `payout_fee:{line}` | same | provider_fees | paystack_balance | ₦10.00 |

Checks on this example:
- `customer_funds:{order}` = 23,450 − 9,600 − 10 − 10,100 − 3,450 − 290 = **0**. `agent_float:{A}` = 20,400 − 19,700 − 700 = **0**. `paystack_clearing` = 0 after line 15.
- Profit = platform_revenue (₦910) − provider_fees (₦451.75 + 75 + 10 + 75 + 10 = ₦621.75) − costs outside the ledger taken from the order's quote (web SMS and relays ₦58, AI ₦30, maps ₦0) = **₦200.25**. This equals the quote's planned profit, because the payout fee is the ₦10 priced as the payout share and the extra tranche was paid by the customer.
- **Settled** = the order is `completed`, every tranche, payout line, refund and fee journal for it has posted, and `customer_funds:{order}` = 0. `try_settle` runs after each money event on the order.
- Fees post at their **actual** amount from the webhook (`data.fee`, and the stamp duty when Paystack reports it separately). Reconciliation compares them with the rules.
- **Payout timing and Settled:** the payout journal (16) moves the agent's wallet, not the order's money. Settled waits only for the order's own journals: collection, fees, proofs, completion, net float and refunds. Otherwise every order would wait for the 18:00 batch. The happy-path test still runs the payout and checks the wallet goes to zero. *(If you want Settled to wait for the payout too, say so: it is a one-line change.)*

**Tracking** reads held and released amounts from the ledger. Held = credits to `customer_funds:{order}` less refunds. Released = Σ tranche releases. The held-safe wording is unchanged.

### 3.6 Split-Milestone Escrow (A4), as domain functions (`app/escrow/`)

- `plan(order, agent)`: tranches use the agent's tier cap from `escrow.tranche_cap_kobo`. The dispatch rule is a basket > `escrow.dispatch_cap_multiplier` × cap → needs a higher tier. `assign` refuses an agent whose tier breaks it (`tier_too_low`).
- `check_in(order, agent, gps, accuracy_m, selfie_media_id)` → M1:
  - the GPS must be inside the order's shopping area (`area_point` + `area_radius_m`), with accuracy ≤ `escrow.m1_max_accuracy_m` (50);
  - the selfie must be a `media` row of kind `selfie_live` taken within `escrow.m1_selfie_max_age_s` (120);
  - it unlocks tranche 1 = min(item budget, cap).
- `record_proof(order, purchase ids)` → M2 unlocks the next tranche when proven purchases ≥ `escrow.m2_proof_bp` (9,000) × released so far:
  - the next tranche = min(cap, item money still needed − unproven float);
  - an item more than `escrow.m2_price_pause_bp` (2,000) above the weekly median pauses the next tranche and raises an ops flag (reuses `order_flags`).
- `approve_extra(approval)`: an approved extra is released as its own tranche, only up to the order's spare item money (money held for items − money already committed). Anything beyond that is refused (`not_enough_held`); top-up is Q3.
- `reconcile(order)` (M3, at `complete`): any unproven float is netted from the agent's wallet. If the wallet can't cover it, the rest comes from `agent_reserve`, then an alert for guarantor recovery (Phase 4).
- **Transfers:**
  - one Paystack transfer recipient per agent bank account (test recipients in fixtures);
  - each tranche has an idempotency key, and each attempt a reference `{key}-a{n}`;
  - `transfer.failed` → retry up to `transfers.max_attempts` (3) after `transfers.retry_backoff_s` (60, 300, 1800), then an alert. The tranche stays `failed` until an admin acts;
  - `transfer.reversed` → reversal journal (Dr paystack_balance, Cr agent_float), the tranche goes back to `unlocked` and is retried, with an alert.
  - The fee and the ₦50 stamp duty (on transfers ≥ ₦10,000) are posted to `provider_fees`.
- **WhatsApp-mode agents** (Phase 4 UI) use the same functions with a location pin and a proof code in place of the live selfie. Their tier is capped at T1 by `plan`.
- **Fixtures:** two sample agents, `T0` (₦10,000 cap) and `T1` (₦25,000 cap), with Paystack **test** recipients (Paystack's test bank account) and the `is_sample` flag. They are never matched to real orders (`AgentDirectory` stays a stub).

### 3.7 Payouts (A5)

- At `complete`, fees post to wallets (journal 11). When a walker has handed delivery to a rider, the delivery fee goes to `rider_wallet` (Phase 4 splits it; Phase 3 posts it to the single assigned agent).
- **Daily batch** at `payouts.batch_time` (18:00 Lagos), as a procrastinate periodic task. One line per agent or rider whose wallet is > 0:
  - net = wallet − reserve top-up − fee;
  - reserve = 10% (`payouts.reserve_bp`) until the reserve reaches `payouts.reserve_target_kobo` (₦5,000).
  - While `payouts.require_approval` (true), the batch waits for owner or finance approval. Approval sends one transfer per line.
- **Instant withdrawal:** `request_withdrawal(owner)` uses the same line logic, with the transfer fee passed on (`payouts.instant_fee_passthrough` true). It is a domain function only; Phase 4 adds the agent's wallet button.
- **WhatsApp-mode message costs** (rule 18) are a payout line item (`wa_messages.billed_to = agent`). They are read but are zero until Phase 4.

### 3.8 Refunds and change (A6)

- **Created for:**
  - change at completion (unspent and unproven money, skipped and expired-approval items);
  - cancellation and refund (`refund` edge);
  - late, duplicate, mismatched or overpaid payments.
- **Default:** a refund to the payer (`refunds.default = refund`). Credit (`customer_credit`) is built behind `refunds.credit_enabled` (false) and is never offered while it is off.
- **Paystack Refund API:**
  - a partial refund of the original transaction, one refund in flight per transaction;
  - change refunds are queued after `complete` and sent with no approval below `refunds.auto_max_kobo` (₦20,000). Above that, owner or finance approve them.
- **Needs attention** (a bank-transfer or USSD payment with no payer account on file):
  1. the refund goes to `needs_attention`, and `/o/{token}` shows a card: "We need your bank account to return ₦X";
  2. the customer picks the bank, enters the account number, and sees the resolved name;
  3. they confirm, and Runns calls Retry Refund with `refund_account_details {currency, account_number, bank_id}`.
  The account number is kept only encrypted, and only as long as the refund runs. Admin sees the same queue.
- **Refund windows:**
  - Paystack's support article says card refunds must fall within **1 year** of the transaction (from 15 Oct 2026). The bank-transfer and USSD windows could not be read (the article table is not reachable automatically).
  - Settings: `refunds.window_days.card` 365, `.bank_transfer` 30, `.ussd` 30. The last two are placeholders that the founder confirms from the article (Q2).
  - Outside the window, or if the Refund API refuses, the refund switches to `method = transfer`: it pays the customer's resolved account through the Transfer API, with its fee posted to provider_fees.
- **Refund failed** → an alert and the admin retry button.
- **Customer view:** `/o/{token}` lists each refund: amount, reason ("Change from your order", "Item not bought", "Payment after the order closed"), status (Sending / On its way / Done / We need your account) and date.

### 3.9 Float gate (A7)

`BalanceGate` replaces `NoPaymentsYetGate` once `PAYMENT_PROVIDER=paystack`.

- **Available:** Paystack Balance API (`GET /balance`, NGN), cached for `float.balance_cache_seconds` (60) in process. On error, the last value no older than 5 minutes is used, else 0 (fail closed: Book ahead only).
- **Commitments:**
  - unreleased planned tranches and approved extras of every funded, not-yet-completed order, **except** orders whose own collection hasn't settled yet and whose slot is on a later day (their own money arrives first);
  - plus `refunds_payable`;
  - plus today's unsent payout lines.
- "As soon as possible" and later-today slots are offered only while commitments + this order's basket ≤ available − `float.safety_margin_kobo` (₦20,000). `orders.same_day_enabled` and `orders.now_hours` still apply.
- **What this means at launch (plainly):** with no float in the Paystack balance, **every order is Book ahead** until money has settled. Collections settle the next working day, so the first same-day order becomes possible only once the balance exceeds ₦20,000 plus the open commitments. To offer "as soon as possible" on day one, the founder must top up the balance (Paystack allows free top-ups by Checkout for Nigerian businesses) by roughly **one day of same-day baskets + ₦20,000**: for example, 10 same-day orders of ₦20,000 need about ₦220,000. With automatic payouts, a Friday's collections only come back on Monday, so cover the weekend too, or switch to manual payouts ("Settled to Balance"), which credit the balance on weekends and holidays.

### 3.10 Reconciliation and admin finance (A8)

- **Nightly** periodic job `recon.run` at `recon.time` (02:00 Lagos) for the previous Lagos day. It compares:
  - Paystack transactions (`GET /transaction?from&to`) against `payments` and collection journals: amount, fee, status;
  - settlements (`GET /settlement` and its transactions) against settlement journals;
  - transfers (`GET /transfer`) against `transfers` and their journals, fee and stamp duty;
  - refunds (`GET /refund`) against `refunds`;
  - the balance (`GET /balance`) against the ledger's `paystack_balance`, within ₦0;
  - plus internal checks: every journal balanced, no settled order with non-zero `customer_funds`, no completed order older than `recon.settle_sla_hours` (48) that hasn't settled.
  Each gap opens a `recon_issue` and an `alert`.
- **Admin pages** (existing admin style; no wireframe yet):
  - `/admin/finance`: reconciliation by day, open issues, resolve with a note;
  - `/admin/finance/payouts`: the batch, its lines, and Approve;
  - `/admin/finance/refunds`: needs attention, failed and pending, with Retry or switch to transfer;
  - a ledger panel on a new minimal `/admin/orders/{id}` page (status, events, journals).
  - The Finance nav item is added.
- **Roles:** owner and finance approve payouts and refunds and resolve issues; ops view; support and marketing don't see Finance. The API returns 403, and buttons are hidden by role. Every action writes `audit_log` with before and after.

### 3.11 Copy and safety (A9)

- No "escrow" in user-facing copy. `check:copy` and `tests/test_copy.py` cover the new strings: the confirming state, refund cards, the needs-attention form and admin pages.
- **Secrets:**
  - `PAYSTACK_SECRET_KEY` and `PAYSTACK_PUBLIC_KEY` (API) go in `backend/.env.example` and `render.yaml` (`sync: false`);
  - `NEXT_PUBLIC_PAYSTACK_PUBLIC_KEY` (web) goes in `deploy/vercel/README.md`;
  - `PAYMENT_PROVIDER` (`off` | `paystack`, default `off` → `NotLiveProvider` as today).
- Never logged: keys, signatures, full account numbers (last 4 only), full phone numbers. A log-scan test captures the logs during the webhook and refund tests.

### 3.12 Admin Places (Part B)

- **B1 List** (`/admin/places`):
  - search (trigram on name), filter pills (All / Roads / Areas / Landmarks / Added by admins / Hidden, with counts), and the table: name, kind, source, status, last change and who made it;
  - the map of Uyo shows every place: lines for roads and dots for areas and landmarks; hidden places are greyed;
  - it uses the OSM tracking map component (`maps.tracking_provider`), so Google is never used here. It follows `admin-places.png`.
- **B2 Add** (side panel on desktop, bottom sheet on phone, per `admin-places-phone.png`):
  - name, then kind (Road / Area / Landmark);
  - area and landmark: one pin;
  - road: points added in order by tapping the map or with "Add point here" from `watchPosition`, which shows "GPS · ±N m";
  - a point is refused when its accuracy is worse than `places.max_gps_accuracy_m` (30);
  - Undo removes the last point; the panel shows the point count and length;
  - 2 to `places.max_points` (50) points;
  - stored as a LineString in the order entered; `point` = the middle of the line.
- **B3 Edit** (admin-added only): rename, drag points, add or remove points, change kind. Changing to or from road needs the shape to be re-entered.
- **B4 Hide / unhide:**
  - any place can be hidden or unhidden, with an optional reason;
  - search, the pin label (`reverse`) and the street line all filter `NOT hidden`, and all use `geom`: `ST_DWithin` / `ST_Distance` to the line, so the whole road matches;
  - `import-places` matches on `osm_id`, never un-hides, never touches `admin_locked` rows, and stores OpenStreetMap roads as their way lines (`out geom`), so OSM roads also match along their length after the next import.
  - Admin edits set `admin_locked`.
- **B5 Duplicate warning:**
  - before saving, a place with `similarity(lower(name)) ≥ places.duplicate_similarity` (0.5) within `places.duplicate_distance_m` (200) of the new geometry is shown: "A similar place is N m away";
  - the options are Open it, Hide it and save mine (one audited transaction), or Different place, save anyway.
- **B6 Roles:** owner and ops add, edit and hide; the other roles view only (API 403, no buttons). Every change writes `audit_log` with before and after (geometry as GeoJSON).
- **B7** The text next to the Add button and in the phone sheet reads: "Public places only: streets, estates, churches, schools, junctions. Never a customer's home or anything taken from an order." There is no code path from orders to places.
- **B8 Settings:** `places.max_gps_accuracy_m` 30, `places.max_points` 50, `places.duplicate_similarity` 0.5, `places.duplicate_distance_m` 200, `maps.road_snap_m` 150 (existing).

### 3.13 WhatsApp messages

| Message | Category | Billed to | Count per order |
| --- | --- | --- | --- |
| Payment details (existing slot; DVA account number when the flag is on) | service | Runns | 1 (unchanged) |
| "Payment received, we're on it" (replaces today's confirmation) | service | Runns | 1 (unchanged) |
| Underpaid DVA: "₦X received, please send the remaining ₦Y" | service | Runns | 0 normally; 1 only when underpaid, inside the window, and it replaces the next status message |
| Refund notice: included in the completion message ("₦300 change is on its way to your card") | service | Runns | 0 extra |

Customer messages per order after this phase: **6** (budget 6). WhatsApp payments stay off anyway until Meta verification.

### 3.14 Screens

- **Confirm sheet** (`customer-confirm.png`): Pay opens the Paystack popup. If the window has passed, the new price is shown first. If no agent is available, the empty state is shown.
- **`/o/{token}`** (`customer-track.png`, `customer-tracking.png`): adds the "Confirming your payment…" state; then Funded with "Your money is held safe until you confirm delivery"; refund cards; the needs-attention form. **Gap:** there's no wireframe for the refund card or the needs-attention form. I'll follow the existing card and sheet styles and list them under "Suggested design changes".
- **Admin Places:** `admin-places.png` and `admin-places-phone.png`.
- **Admin Finance and order detail:** minimal, existing admin style, **no wireframe** (Phase 5).

### 3.15 Configuration

**Settings** (seeded; existing values kept):
- payments: `payments.verify_after_seconds` 20, `features.whatsapp_dva` false, `paystack.webhook_ips` [];
- escrow: `escrow.m1_max_accuracy_m` 50, `escrow.m1_selfie_max_age_s` 120, `escrow.m2_proof_bp` 9000, `escrow.m2_price_pause_bp` 2000;
- transfers: `transfers.max_attempts` 3, `transfers.retry_backoff_s` [60, 300, 1800];
- payouts: `payouts.batch_time` "18:00", `payouts.require_approval` true, `payouts.reserve_bp` 1000, `payouts.reserve_target_kobo` 500000, `payouts.instant_fee_passthrough` true;
- refunds: `refunds.default` "refund", `refunds.credit_enabled` false, `refunds.auto_max_kobo` 2000000, `refunds.window_days` {card 365, bank_transfer 30, ussd 30};
- float and reconciliation: `float.balance_cache_seconds` 60, `recon.time` "02:00", `recon.settle_sla_hours` 48;
- places: `places.*` (B8).
- The payment window stays the existing `orders.payment_window_minutes` (30). The prompt calls it `payments.window_minutes`; I'm keeping the one key, not adding a second.

**Fee rules:** `collection_fee.web_checkout` and `collection_fee.dva` (new rule kind `percent_flat_cap`, and `vat_bp` on both).

**Env:** `PAYMENT_PROVIDER`, `PAYSTACK_SECRET_KEY`, `PAYSTACK_PUBLIC_KEY` (API); `NEXT_PUBLIC_PAYSTACK_PUBLIC_KEY` (web).

## 4. Acceptance criteria

- [ ] Web pay at 390×844: the Paystack popup (stubbed in CI), then "Confirming…", then Funded on `/o/{token}`, triggered only by the webhook or the server-side verify fallback.
- [ ] A bad signature is rejected; a duplicate `charge.success` funds once; a late payment after expiry is refunded automatically; an underpaid DVA payment asks for the balance (flag on in the test).
- [ ] Every journal is balanced (DB trigger and test). One journal per idempotency key.
- [ ] Happy path: fund → M1 → M2 → extra approval → complete → payout → refund of change ends **Settled**, with `customer_funds:{order}` = 0 and profit = ₦200 ± ₦10.
- [ ] Tranches: caps per tier, the dispatch rule, failed → retry → alert, reversed → float re-credited, stamp duty at ≥ ₦10,000.
- [ ] Refunds: card refund; transfer refund needs-attention → account resolved → retry; transfer fallback outside the window; credit off by default.
- [ ] Float gate: ASAP hidden when commitments exceed balance − margin; balance read at most once a minute.
- [ ] Reconciliation: an injected mismatch raises an issue and an alert, shown in admin.
- [ ] Unit economics: every order type × both collection channels lands at ₦200 ± ₦10 and never below ₦190 (also with `vat_bp` 750).
- [ ] Admin Finance: payout approval and refund retry for owner and finance only; ops view only; audited.
- [ ] Places: an admin-added road is found by search, used by the street line along its whole length, and survives a re-import; a hidden OSM place stays hidden after re-import; the duplicate warning appears; a view-only role gets 403 and no buttons; an audit row for every change.
- [ ] E2E: add "Akpabio Street" in admin, then find it from the customer location screen.
- [ ] CLAUDE.md rules 17 and 21 amended. CHANGELOG, OpenAPI, web types, migration with downgrade.

## 5. Test plan

**Unit** (no network; `FakePaystack` behind `PaymentProvider`, respx for the HTTP adapter):
- signature check;
- fee rules (`percent_flat_cap` with the waiver and the cap, VAT);
- `service_fee` per collection channel (samples table §3.5);
- tranche planner and dispatch rule;
- M1 geofence and selfie age; M2 at 90%; the extra-approval headroom;
- M3 netting order (wallet, then reserve, then alert);
- payout line maths (reserve to ₦5,000);
- BalanceGate commitments and caching;
- refund reason mapping.

**Integration** (real Postgres):
- webhook → `provider_events` → job → journals → transition, all in one transaction;
- duplicate and late payments;
- every journal kind balanced, plus a trigger test that an unbalanced insert fails;
- the full happy path in §3.5 asserting each line, Settled, and profit;
- transfer failed, retry, alert; reversed;
- refund needs-attention → resolve → retry; window fallback to transfer;
- reconciliation with injected gaps (fee off by ₦1, missing transfer, balance drift);
- payout batch approval and roles;
- log scan for secrets and account numbers;
- places: road search along the line, street line at both ends of a road, re-import keeps hidden and locked rows, duplicate check, roles and audit;
- migration up and down.

**Web:**
- vitest for the refund card states and the places editor reducer (points, undo, accuracy refusal, max 50);
- Playwright 390×844:
  - pay with the stubbed InlineJS → Confirming → Funded (the test triggers the webhook through a test-only signed call);
  - add "Akpabio Street" in admin → search it on the location screen;
  - a view-only admin sees no buttons;
- `check:copy`.

**Manual (sandbox, Paystack test mode):**
- one real test-mode card payment and one Pay with Transfer payment;
- check the webhook event names and the fee line (VAT question);
- one test transfer to the sample recipient;
- one refund.

## 6. Risks and open questions (each with the default used if nobody answers)

1. **VAT on Paystack fees in Nigeria is unconfirmed.** Default: `vat_bp` 0. The founder checks the fee on the first test transaction or a Paystack invoice and sets 750 if VAT is added. The margin holds either way (§3.5).
2. **Refund windows for bank transfer and USSD are unconfirmed.** Default: 30 days, with the transfer fallback beyond it. Card is 1 year (Paystack support).
3. **Extra approvals:**
   - (a) Who pays an extra tranche's transfer fee (₦10–₦25)? Default: the customer, taken from their change and shown on the refund line ("₦10 transfer for the extra"), so the order still earns ₦200. Alternative: absorb it, which lets profit fall to about ₦175 on those orders and breaks the ₦190 floor.
   - (b) An extra above the spare money held is refused in Phase 3. Default: no top-up payment until Phase 4.
4. **Full refunds lose the collection fee** (Paystack keeps its fee on refunded transactions, as far as we know; unconfirmed). On a no-agent cancellation of a ₦20k web order that's ₦451.75 lost. Default: Runns absorbs it on Runns-caused cancellations (the supply check makes them rare). On customer cancellations after payment, also absorb in Phase 3, and decide a cancellation fee later.
5. **Settlement data in "Settled to Balance" (manual payout) mode.** It isn't clear that Paystack's Settlements API lists balance settlements the same way. Default: journal settlements from the Settlements API; if it's empty for a day, journal from the balance increase and the expected T+1 set, and raise a recon issue when they differ.
6. **Webhook event names.** Paystack's docs refused automated reads. The names come from Paystack's support site and a third-party catalogue. Default: the list in §3.4, confirmed from real test-mode webhooks before the PR. Unknown events are stored, never dropped.
7. **Payout and Settled.** Default: Settled does not wait for the daily payout transfer (§3.5). Say if it should.
8. **Opening the Phase 4 edges early** (assign … complete) for domain calls. Default: yes, with no agent API. Phase 4 adds the endpoints on top.
9. **DVA customer identification.** Paystack may require customer details (or BVN validation) before assigning a DVA. Default: built against the documented flow, behind the flag, and checked when WhatsApp goes live.
10. **Float on day one** (§3.9): every order is Book ahead until the balance holds the float. Default: the gate is on as specified; the founder tops up if ASAP is wanted at launch.
11. **Places geometry change.** Moving search and the street line from `point` to `geom` changes results slightly for OSM roads (better after re-import). Default: run `make import-places` after deploy.

## 7. Founder checklist for going live with Paystack

1. **Register the business:** Runns as a business name under Ofektom Technologies Ltd (CAC). Transfers and manual payouts are only for **registered** businesses (starter businesses aren't eligible).
2. **Paystack compliance:** submit the documents and the business description (shopping and delivery errands, money held until delivery) and ask for **test → live** activation. Mention the held-funds model, so Paystack's terms are checked (the system design also says a fintech lawyer should review it).
3. **Transfers:** ask Paystack to enable Transfers, then **disable OTP for API transfers** (Settings → Preferences → Transfers). Otherwise every tranche waits for an OTP.
4. **Payout mode:** request a Manual Payout Account ("Settled to Balance") so collections stay in the balance, including on weekends, for tranches and refunds. Confirm that Preferences shows "Settled to Balance".
5. **DVA enablement** (for WhatsApp): request Dedicated Virtual Accounts and a limit increase above the default 1,000 accounts.
6. **Webhook URL:** `https://runns.onrender.com/v1/webhooks/paystack` for both test and live. Copy the test and live secret keys to Render (`PAYSTACK_SECRET_KEY`), and the public key to Render and Vercel.
7. **IP allow-list:** if you turn on Paystack's API IP whitelisting, add Render's outbound IPs for Frankfurt. Optionally fill `paystack.webhook_ips` with Paystack's published webhook IPs (copy them from the dashboard docs).
8. **Float for "as soon as possible" on day one:** top up the balance by Checkout (free for Nigerian businesses) with about one day of same-day baskets + ₦20,000 (for example, ₦220,000 for 10 × ₦20,000 orders). With ₦0, the app offers Book ahead only.
9. **Check the fee line** on the first live transaction (VAT, Q1) and the refund windows table (Q2), then update `vat_bp` and `refunds.window_days`.
10. **Switch on:** set `PAYMENT_PROVIDER=paystack`, keep `payouts.require_approval=true` for the first weeks, and watch Finance → Reconciliation each morning.

## 8. Research (A7): faster settlement

**Paystack** (from its support articles; its docs and pricing pages refuse automated reads):
- Automatic payouts in Nigeria are **T+1 working day** to the bank account.
- **Manual payouts ("Settled to Balance")** credit the Paystack balance the next working day, *including weekends and holidays*. They need a registered business and a Manual Payout Account with Paystack's banking partner.
- The balance can be **topped up by Checkout with no fee** for Nigerian businesses.
- There is no same-day or instant settlement option on any page read.
- Verdict: Paystack does not remove the float problem. Manual payouts cut the weekend gap, and a top-up gives a float.

**Monnify** (its site and developer docs refuse automated reads; this comes from search snippets of its pricing page, its May 2025 product post and its support pages, so it is **unconfirmed**):
- Collections settle **T+0 by 22:00**, and on-demand **"Get Settled Now"** settles the pending balance to the **Monnify wallet** or a bank account, with three Express Settlements a day.
- Disbursements are paid from the wallet.
- Collection fee is about 1.5% capped at ₦2,000 (bank transfer and local cards), plus a ₦40 flat fee on transfers of ₦50,000 or more.
- The fees for instant settlement and for reserved accounts are not published.
- Verdict: if Monnify confirms that (a) a customer's payment can be settled to the wallet within minutes, (b) the wallet funds single transfers immediately, and (c) the fees for reserved accounts, instant settlement and disbursements, then customer money could fund its own tranches the same day, and the float problem largely goes away.

**Proposal for Phase 3.1** (not built now): a `MonnifyProvider` behind the existing `PaymentProvider` and a `TransferProvider` interface, used for same-day orders only, while Paystack stays the default for Book ahead. **First step for the founder:** ask a Monnify account manager the three questions above, plus whether CAC registration is required, before any code.

## 9. Part C close-out

- CLAUDE.md rule 21: Supabase region **eu-west-1** (not eu-central-1).
- CLAUDE.md rule 17: "collection fee by channel from `fee_rules`: web checkout 1.5% + ₦100 (₦100 waived under ₦2,500), capped ₦2,000; DVA 1% capped ₦300; plus VAT if `vat_bp` > 0. The unit-economics test covers both channels."
- `maps.provider` stays `osm`; Google stays off.

## 10. Estimate and order of work

Large: about 3 to 4 times Phase 2.2. Each step is its own commit, and the PR is one branch.

1. Part C docs and the A2 fee rules plus the unit-economics test (small; lands first so prices are right).
2. Migration 0011, ledger core (accounts, journals, the balance trigger, `post()`), with tests.
3. Paystack adapter (initialise, verify, transfer, recipient, refund, retry, resolve, banks, balance, settlements, lists) with respx fakes; the webhook endpoint and jobs.
4. Web Pay, Confirming and Funded, and the verify fallback; the state machine edges.
5. Escrow domain (plan, M1, M2, extra, M3), transfers with retries and alerts, sample agents.
6. Completion journals, Settled, payouts and batch approval.
7. Refunds (API, needs-attention, transfer fallback), the customer refund UI.
8. BalanceGate.
9. Reconciliation, alerts, admin Finance pages and the order ledger panel.
10. Part B Places: geometry migration, search and street on `geom`, import changes, admin API, admin UI (desktop and phone), e2e.
11. DVA path behind the flag.
12. Handoff, CHANGELOG, OpenAPI and types, CI green.
