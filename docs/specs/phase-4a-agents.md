# Phase 4A spec · Agents in the app (+ domain, + Phase 3 decisions)

Status: Approved (founder merged PR #50, 2026-12-08)
Phase prompt: 2026-12-08 (Part A domain, Part B Phase 3 decisions, Part C agents in the app)
Branch: `feat/phase-4a-agents` → PR into `dev`. Paystack stays in **test mode**.

## 1. Goal

One agent per order shops and delivers it themselves (walker within walking distance, bicycle, motorbike), for web customers, through the agent web app. Done when, in staging: a web customer pays (test mode); an agent who signed up and was approved by an admin accepts the offer, starts shopping (selfie + area), records every item with photos, gets an approval from the customer, receives tranches by Paystack test transfers, and delivers with the PIN; the fees show in their wallet; the payout batch is approved; and the order reaches Settled with a balanced ledger.

## 2. Scope

**In scope:** Part A (runns.kopkad.ng everywhere), Part B (the five Phase 3 decisions), C1–C10 from the prompt, and the `docs/PHASES.md` split into 4A and 4B.

**Out of scope (4B):** foot agents handing off to riders, `handoff_requests`, rider Trip mode, disputes and their money rules (the `dispute` and `resolve` edges stay refused), WhatsApp agent mode (waits for Meta), and integrating any ID provider.

## 3. Design

### 3.1 Part A · Domain
- Remove `runns.ng` and `app.runns.ng` from `render.yaml`, `backend/.env.example`, `deploy/vercel/README.md`, `docs/runbooks/switch-domain.md` (rewritten as "the domain is runns.kopkad.ng"), `web/lib/hosts.ts` comments, `web/tests/hosts.test.ts` (split-host cases use `example.test` hosts) and `backend/tests/test_health_and_errors.py`.
- Production values to document: `NEXT_PUBLIC_SITE_URL` = `WEB_PUBLIC_URL` = `https://runns.kopkad.ng`; `NEXT_PUBLIC_APP_URL` unset; `CORS_ALLOWED_ORIGINS=https://runns.kopkad.ng,https://runns.vercel.app`; `PAYSTACK_CUSTOMER_EMAIL_DOMAIN=runns.kopkad.ng`.
- Website footer and privacy page: "Runns is part of the Kopkad Suite by Ofektom Technologies", linking to https://kopkad.ng.
- Grep test: no `runns.ng` in code, config or current docs. Historical records (`docs/CHANGELOG.md`, older `docs/specs/*` and `docs/handoff/*`) are excluded, because they record what was true then.

### 3.2 Part B · Phase 3 decisions
1. `vat_bp` stays 0 until the first test fee line.
2. Refund windows: 30 days, then a transfer (unchanged).
3. Cancellation stages, all as settings (`cancel.*`):
   - funded, with no agent accepted: free, full refund; Runns absorbs the Paystack fee;
   - agent_assigned, before M1: refund = held − the collection fee. The cancel sheet shows the amount before the customer confirms;
   - from shopping onwards: no self-cancel. "Get help" opens the ops chat.
4. `ledger.settle_waits_for_payout` stays false.
5. The Paystack email domain is `runns.kopkad.ng`.

### 3.3 Data model (migration `0013_agents`, with downgrade)
| Table | Key columns | Notes |
| --- | --- | --- |
| `agents` (extended) | + `phone_e164` unique, `first_name`, `last_name`, `status` (`applicant` \| `in_review` \| `active` \| `rejected` \| `suspended`), `reject_reason`, `online`, `online_changed_at`, `rating_tenths`, `completed_orders`, `photo_media_id`, `job_alerts` (`push` \| `push_sms`), `approved_at/by` | The phone is masked to its last 4 digits in logs and admin lists. |
| `agent_kyc` | `agent_id` PK, `step` 1–5, `nin_enc`, `nin_hmac` unique (duplicate check), `nin_name`, `selfie_media_id`, `id_doc_media_id`, `provider` (`manual`), `provider_result` JSONB, `bank_code`, `account_number_enc`, `account_last4`, `resolved_name`, `name_match_bp`, `guarantor_name`, `guarantor_phone_enc`, `guarantor_relationship`, `guarantor_confirmed_by/at`, `consent_version`, `consent_at`, `submitted_at` | Progress is saved per step. |
| `rider_presence` | `agent_id` PK, `point` geography + GiST, `accuracy_m`, `at` | Named as in CLAUDE.md rule 20. In 4A the agent is the rider; 4B reuses the table. |
| `rider_positions` | `agent_id`, `order_id`, `point`, `accuracy_m`, `at` | Kept only during an order, at most 1 sample per `location.sample_seconds` (30); pruned after 30 days. |
| `dispatch_offers` | `order_id`, `agent_id`, `seq`, `status` (`offered` \| `accepted` \| `declined` \| `expired` \| `withdrawn`), `offered_at`, `expires_at`, `alert` (`push` \| `sms` \| `none`) | Unique (`order_id`, `agent_id`); a partial unique index allows one open offer per order. |
| `push_subscriptions` | `owner_type` (`agent` \| `order`), `owner_id`, `endpoint` unique, `p256dh`, `auth`, `failures` | |
| `notifications` | `order_id`, `recipient` (`agent` \| `customer`), `kind`, `channel` (`push` \| `sms`), `status`, `cost_kobo`, `sent_at`, `read_at` | Per-order cost; used by the "SMS after 2 minutes unread" rule. |
| `orders` | + `pin_salt`, `pin_hash`, `pin_attempts`, `pin_locked_at`, `arrived_at` | The PIN is `HMAC(key, order id ‖ salt) mod 10⁴`, recomputed to show it to the customer and never stored in plain text. Only its hash is kept for checking. |
| `agent_events` | `agent_id`, `kind` (submitted, approved, rejected, tier_changed, suspended, went_online, auto_offline, strike…), `actor_type`, `actor_id`, `data` | The agent's history. Admin writes are also in `audit_log`. |
| `media` kinds | + `kyc_selfie` (private, `private/kyc`) | The ID document uses the existing `kyc_document`. |

### 3.4 State machines
**Order:** the Phase 3 edges are kept, and they now have callers (agent API, offer jobs, the delivery PIN). One edge is new:

| From | Event | To | Who / when |
| --- | --- | --- | --- |
| funded | `assign` | agent_assigned | the agent accepts an offer (`escrow.assign`, under the order's row lock) |
| agent_assigned | **`unassign`** (new) | funded | before M1 only: the agent gives up, or stays stale past `agents.assigned_stale_seconds`. The planned tranches are cancelled and the order is offered to the next agent |
| funded / agent_assigned | `refund` | refunded | no agent accepted (`no_agent`), or the customer cancels (`cancelled`; the collection fee is kept after an agent accepted, Part B), or admin |
| agent_assigned | `start_shopping` | shopping | M1 passed |
| shopping ⇄ extra_approval | `need_approval` / `approve` | | an approval is raised, then decided or expired |
| shopping | `dispatch` | out_for_delivery | "Done shopping": every item bought or skipped, and no approval open |
| out_for_delivery | `arrive` | arrived | the agent is within `delivery.arrive_radius_m` of the pin |
| arrived | `complete` | completed | the right delivery PIN |
| completed | `settle` | settled | Phase 3 rule |

`dispute` and `resolve` stay refused (4B). Ops can still cancel and refund only before money is released (Phase 3 rule). After that, a stuck order is an alert, and ops act in admin.

```
awaiting_payment ─pay─▶ funded ─assign─▶ agent_assigned ─start_shopping(M1)─▶ shopping ⇄ extra_approval
                          ▲  │ refund        │ unassign │ refund                   │ dispatch
                          │  ▼               │          ▼                          ▼
                          └──────────────────┘      refunded      out_for_delivery ─arrive─▶ arrived ─complete(PIN)─▶ completed ─settle─▶ settled
```

**Agent:**
```
applicant ─submit─▶ in_review ─approve(T0)─▶ active ⇄ suspended
                        └─reject(reason)─▶ rejected ─resubmit─▶ in_review
```
Online and offline are a flag on `active` agents only.


Each change is audited (`audit_log`) and writes an `agent_events` row (kind, actor, data). Suspending an agent takes them offline and blocks new offers; an order already running finishes, and ops decide.

### 3.5 Sign-up and KYC (C1, `agent-join`, admin `agents`)

**Sign-in.** Agents sign in with the existing SMS code, using a new OTP purpose `agent_login`, with the same limits as customers (`otp.*`). The magic link over WhatsApp from the system design waits for WhatsApp agent mode (4B). Agent sessions mirror the admin ones:
- a short access token (role `agent`);
- an httpOnly `SameSite=Strict` refresh cookie at the path `/v1/agent/auth`, valid for `agents.session_days` (30);
- through the Vercel `/api` rewrite, so the cookie stays first-party.

An applicant gets the same session, but only the onboarding endpoints accept it.

**`/agent/join`: five steps.** Progress is saved after each step (`agent_kyc.step`). Leaving and signing in again resumes at the first unfinished step.
1. **Phone:** an SMS code. This creates the `agents` row (`applicant`). The consent notice (NDPA) is shown here and logged with `consent_version`.
2. **How you move:** walk, bicycle or motorbike, plus first and last name.
3. **Your ID and selfie** (the wireframe screen):
   - the 11-digit NIN, checked for format and for being unused (`nin_hmac` unique);
   - a live selfie from the in-app camera (`getUserMedia`; picking from the gallery is disabled), stored as `kyc_selfie`;
   - a photo of the NIN slip or card, stored as `kyc_document`. This applies while the provider is `manual`.
4. **Bank account:**
   - bank and 10-digit number go to Paystack Resolve Account, and the name is shown;
   - the server compares it with the NIN name the agent typed: case, punctuation and accents are dropped, the tokens are sorted, a token-set similarity is computed, and one missing middle name is allowed;
   - a score below `kyc.name_match_min_bp` (8,500) marks a **mismatch**. The agent can still continue, but the admin sees the flag and the application can't be approved until it's resolved (see "Request bank fix" below). Nothing is ever approved automatically;
   - the number is encrypted, and only the last 4 digits are shown.
5. **Guarantor:** name, phone and relationship. Submitting moves the agent to `in_review` and shows "Runns reviews everything within 24 hours".

**`KycProvider` interface** (`app/agents/kyc.py`): `verify(nin, selfie) -> KycResult(nin_name?, dob?, face_match_bp?, raw)`. The only implementation is `ManualKyc`, which returns "needs a human" with no network calls. A provider can be added later without touching the flow.

**Admin review** (`/admin/agents`, from the `agents` wireframe):
- the KYC queue shows the NIN check, selfie against the ID document, bank name against the NIN name (pass or mismatch), the guarantor ("Call pending" with a "Confirmed by phone" tick), consent, and an internal note;
- **Approve as T0** needs: guarantor confirmed, no unresolved bank mismatch, and both images viewed. It then:
  - sets `active`, `tier = T0`;
  - creates the Paystack `transfer_recipient` (`nuban`) from the encrypted account in the same request; if Paystack fails, approval fails and can be retried;
  - writes to the audit log and sends the agent an SMS: "You're approved…" (`notify.agent_status_sms`, logged with its cost).
- **Reject** needs a reason, which the agent sees on `/agent/join`; they can fix it and resubmit.
- **Request bank fix** sends the agent back to step 4 with the reason.
- Also: tier change (T0/T1/T2, with a note), suspend and unsuspend (with a reason), and "Copy onboarding link".
- Roles: owner and ops act; finance, support and marketing view the list without documents (no NIN, no images, masked phone). Every action is audited with before and after.
- Images are shown only through signed URLs (`media.signed_url_ttl_seconds`, at most 5 minutes). The NIN shows as `•••••••8901` unless an owner or ops admin taps Reveal, which is audited.

**Privacy rules:**
- NIN, account number and guarantor phone are encrypted at the column level (`FIELD_ENCRYPTION_KEYS`, as Phase 3).
- They never appear in customer responses, agent-to-customer payloads, logs or the OpenAPI examples. A log-scan test and a response-scan test check this.
- KYC media are private (`authenticated`).

**Retention:**
- rejected applicants: KYC fields and media are deleted after `kyc.retention_days_rejected` (90);
- agents who leave: after `kyc.retention_days_after_exit` (1,825, 5 years; to confirm with counsel, Q4). The daily maintenance job purges them;
- M1 check-in selfies follow the chat evidence rule (`chat.retention_days`, 180).

### 3.6 Online, location and freshness (C2)

- The home toggle sets `agents.online`. Going online needs: status `active`, the location permission, and a fix no worse than `escrow.m1_max_accuracy_m`. Push permission is requested at the same time (needed for offers, §3.8).
- While online, with the app open, `POST /v1/agent/presence` runs every `agents.location_seconds` (15), and every `agents.location_seconds_on_order` (10) during an order. The request carries {lat, lng, accuracy_m, at}. It upserts `rider_presence`; during an order it also samples into `rider_positions` (one sample per `location.sample_seconds`, 30).
- **Honest PWA limits** (shown to agents and recorded here): browsers pause `watchPosition` when the screen locks or the app goes to the background, and iOS pauses timers as well. So:
  - an agent is offered orders only if `rider_presence.at` is fresher than `agents.location_fresh_seconds` (120);
  - an agent with no fix for `agents.offline_after_seconds` (600) is set offline automatically, with an event;
  - during an order the app holds a Screen Wake Lock where supported and shows a banner, "Keep Runns open while you deliver";
  - the customer sees "last seen N min ago" once the position is older than `tracking.stale_seconds` (60).
- **Retention:** `rider_positions` older than 30 days are pruned by the existing daily job. `rider_presence` keeps one row per agent. The customer sees the position only while the order is in `LIVE_POSITION` (rule 20).

### 3.7 Real AgentDirectory and SupplyCheck (C3)

`DbAgentDirectory.candidates(pin, vehicle, basket_kobo)` lists agents who meet all of these:
- `status = active` and `online`;
- `rider_presence.at` fresh (≤ 120 s);
- no order in `agent_assigned … arrived` (one at a time in 4A);
- tier cap × `escrow.dispatch_cap_multiplier` ≥ basket (the dispatch rule);
- `transport_mode` serves the order's vehicle: walker → walker; bicycle → bicycle; motorbike → motorbike. The same mapping as the samples, with no cross-vehicle offers.

They are ranked with the existing `matching.rank`, using the `agents.max_km` caps and score.

- `features.order_real_agents` on: the real directory and no samples. Off: samples, as now.
- `DbSupplyCheck`, at confirm and again at pay:
  - Today (as soon as possible, or a time later today): at least one candidate now;
  - Book ahead (a future date): at least `dispatch.min_agents_for_booking` (1) active agent whose last known position is within the cap (online not required);
  - otherwise the existing "no agent" empty state.
- The customer's chosen card keeps working: `agent_preference.ref` = the agent's id.

### 3.7a Today and Book ahead (founder, 8 Dec 2026)

There are two kinds of order:
- **Today:** the customer orders at any time of the day for delivery that same day, either as soon as possible or at a time later today. They're open while `orders.now_hours` and the float gate allow (rule 19).
- **Book ahead:** delivery on a future date, never the present day.

Today the app lists the later-today slots ("This afternoon") under Book ahead (`orders/slots.py`). 4A moves them under **Today**, next to "As soon as possible", so Book ahead shows future dates only. The slot keys, the float gate and the fees don't change; only the grouping and labels on the delivery-time choice do, and the `slots.py` docs follow.

### 3.8 Offers and accept (C4, `agent-offer`)

- **When:**
  - Today orders, as soon as possible or for a time later today: the `pay` transition defers `dispatch.offer_next` at once. The agent who accepts a later-today order plans their shopping to deliver by that time;
  - Book ahead (a future date): offering starts on the delivery day, `dispatch.scheduled_lead_minutes` (60) before the slot opens.
- **Who first:** the customer's pick if they're still a candidate, otherwise Best match. Then the next best: the list is recomputed at each step, and agents who were already offered are skipped.
- **Offer:**
  - a `dispatch_offers` row with `expires_at = now + agents.pick_timeout_seconds` (90);
  - a procrastinate job at `expires_at` expires it and offers the next agent;
  - at most `dispatch.max_offers` (5) offers. When nobody accepts, or there are no candidates left: `escrow.refund_order(reason="no_agent")` (Runns absorbs the fee), and the customer sees "No agent was free. Your money is on its way back." plus a notice (§3.13).
- **Agent sees** (`GET /v1/agent/offers/current`):
  - "You earn" = shopping + delivery fees − commission;
  - item count and budget;
  - the delivery area: the place name under the pin (the existing `reverse`), never the landmark or address text, and the distance from the agent;
  - the vehicle;
  - the customer's note, as text or a voice note through a 5-minute signed URL;
  - the countdown.
  - Never the customer's phone, name, landmark or exact pin before accepting.
- **Accept** (`POST /v1/agent/offers/{id}/accept`):
  - locks the order row, checks that the offer is still `offered` and not expired and that the order is `funded`, then calls `escrow.assign`;
  - any other offers are withdrawn;
  - a second accept, or an accept after expiry, gets **409** (`offer_taken` / `offer_expired`).
- **Decline:** the next agent at once.
- **Alerts:**
  - web push (VAPID, `pywebpush`) to the agent's subscriptions. This works for Android Chrome and for iOS 16.4+ when the PWA is installed. The app explains "Add to Home Screen" on iOS;
  - a sound and vibration while the app is open (the home screen polls `offers/current` every 5 s);
  - SMS only if no push subscription exists, or Web Push answers 404/410 or errors (`notify.agent_sms_fallback` true, at most `notify.agent_sms_per_order` (1)), with the cost logged in `notifications`.
- **Acceptance stats** (accepted / offered over 30 days) go on the agent record for admin. They aren't used in the score in 4A.

### 3.9 Shopping (C5, `agent-start-shopping`, `agent-shopping`, `agent-buy-item`)

- **Where agents buy:** at the market, or at any other outlet (shop, supermarket, stall) that has the items. The choice depends on availability, the agent's judgement, and the customer's wishes in the note to the agent. Every purchase is recorded with its place (`order_purchases.place_kind`: `market` or `shop`, as today). The shopping area (the matched agent's nearest market + `agents.area_radius_m`, 1 km) covers the market and the shops around it, and the agent chooses freely inside it.
  - An outlet outside the area (for example, a supermarket the customer named in the note) needs the existing `leave_area` approval. The customer taps it once, and the agent can also request it before starting. This is kept because a far outlet changes the delivery time and distance.
  - M1 checks in inside the shopping area, or at the approved outlet (within `agents.area_radius_m` of the point the agent sent with the `leave_area` request).
- **Start shopping:**
  - a live selfie (camera only, `selfie_live`) plus a GPS fix → `escrow.check_in`. This reuses the M1 checks: inside the area, accuracy ≤ 50 m, selfie ≤ 120 s old;
  - the screen shows "First money for this order ₦X · Sent to {bank} •••• 1234";
  - the check reads "You're at a market or shop near the customer" (the wireframe says "a market"). Refusals show plain reasons: "You're not inside the shopping area yet", "GPS isn't accurate enough, step outside", "Take the selfie again".
- **The list:**
  - items marked to buy, bought, waiting for OK (with countdown), or skipped;
  - the bar shows Released against Proven, and "Prove ₦X more (90%) to get the next ₦Y" (from `escrow.released_kobo` / `proven_kobo` and the next planned tranche);
  - the customer's note;
  - "Done shopping · N left" is enabled when every item is bought or skipped and no approval is pending.
- **Record a purchase** (`POST /v1/agent/orders/{id}/purchases`):
  - required: photo (`receipt`, camera capture), price, quantity and the GPS fix. A missing photo gets 422 `photo_required`;
  - it calls `Purchases.record`, then `escrow.record_proof` in the same transaction. M2 unlocks on its own at 90%;
  - over the customer's limit:
    - within min(`approvals.auto_tolerance_bp` 5%, `approvals.auto_tolerance_cap_kobo` ₦200), it's auto-approved with a chat notice. The screen says "Small differences up to ₦X are approved for you";
    - above that, "Ask customer to approve ₦X" → `Purchases.request(price_over)`, which also runs `need_approval`. It expires after `approvals.ttl_minutes` (10), and the item is skipped;
    - "Buy N instead" is a smaller quantity within the limit, with no approval;
    - "Substitute" → `Purchases.request(substitute)` with a photo and a note; it needs approval;
    - "Skip item" → `item_skipped`.
  - Approved price increases above the item's money become an extra tranche (`escrow.approve_extra`, Phase 3 rule, its fee paid from the change).
- **Done shopping** → `escrow.dispatch` → out_for_delivery.

### 3.10 Chat (C6, `agent-chat`)

- The agent joins the existing order chat as `sender_role = agent`, with the same masking both ways, the raw copy kept, photos (`chat_photo`), voice notes (`chat_voice`, Ogg/Opus) and approval cards with their countdown.
- Quick replies (settings `chat.agent_quick_replies`): "Is a substitute okay?", "Price has gone up", "On my way".
- The customer's chat header changes from "Runns support" to the agent's first name once the order is assigned. Ops can still read and post (`sender_role = ops`), and the admin chats inbox shows agent messages.
- The agent sees the chat only from `agent_assigned` until the order is completed or refunded, and only for their own order.

### 3.11 Delivery (C7, `agent-deliver`, `customer-arrived`, `customer-tracking`)

- **Agent screen:**
  - landmark first, then the address text, then distance and time (straight line × road factor and `eta.speed_kmh`);
  - **Directions** opens `geo:` on Android and `https://maps.google.com/?q=lat,lng` elsewhere, at the pin. It's a link only, with no API cost;
  - **Call** goes through `GET /v1/agent/orders/{id}/call`, a 302 to `tel:` under the same call window rule as the customer side (ACTIVE statuses). It's logged, and the number is never rendered;
  - a "Sharing live location with the customer" banner and the wake lock.
- **Customer tracking:**
  - `DbAssignments` replaces `NoAssignments`: agent first name, initials, photo, rating and vehicle; position from `rider_presence` while in `LIVE_POSITION`; the phone for Call;
  - the live marker on the existing OSM map, polled every 10 s;
  - "last seen N min ago" when stale;
  - the `features.order_live_gps`, `order_live_map`, `order_live_purchases` and `order_agent_approvals` flags turn on with real agents.
- **Arrive** (`POST …/arrive` with a fix): allowed within `delivery.arrive_radius_m` (150) of the pin, with accuracy ≤ 50 m. Outside that radius: "You're N m away".
- **Delivery PIN:**
  - made at Funded (`pin_salt`, `pin_hash` = SHA-256 of salt + PIN; the PIN = HMAC(`FIELD_ENCRYPTION_KEYS`[0], order id ‖ salt) mod 10⁴, zero-padded);
  - `/o/{token}` includes `delivery_pin` only when the order is `arrived`, or the agent's fresh position is within `delivery.pin_reveal_m` (300) of the pin. Otherwise the field is absent (the customer sees "PIN at delivery");
  - the agent enters it (`POST …/complete {pin}`): a match runs `escrow.complete`;
  - a wrong PIN increments `pin_attempts`. At `delivery.pin_max_attempts` (5) it locks (`pin_locked_at`) with a critical alert, and ops unlock it in admin (audited);
  - the endpoint is also rate limited.
- **Can't deliver:** shown from `arrived_at` + `delivery.wait_minutes` (10). It needs a reason (customer not answering / not at the address / refused). It raises an ops alert and a chat notice. No money moves and the order stays `arrived`; ops resolve it by phone (completing on the customer's word in admin is audited), or it waits for 4B disputes.

### 3.12 Cancellation stages (Part B 3)

| Stage | Customer sees | Money |
| --- | --- | --- |
| funded (no agent yet) | "Cancel order · you get ₦{held} back" | `refund_order(cancelled)`, a full refund; Runns absorbs the fee |
| agent_assigned, before M1 | "Cancel order · you get ₦{held − fee} back. ₦{fee} payment fee isn't refundable once an agent has accepted." | Journal `cancel_fee:{order}` Dr customer_funds Cr platform_revenue (the quote's collection fee), then refund the rest. The agent gets nothing in 4A (no cancel compensation; Q6) |
| shopping onwards | No cancel button; "Get help" opens the chat with ops | Ops only |

Settings: `cancel.free_until` = `funded`, `cancel.keep_collection_fee_from` = `agent_assigned`, `cancel.self_cancel_until` = `agent_assigned`. The sheet's amounts come from `GET /v1/orders/by-token/{token}/cancel-preview`, so what the customer sees is what's charged.

### 3.13 Notifications (C8, and agent alerts)

- `CustomerNotifier` (implementation `PushThenSms` in `app/notify/`):
  - on `/o/{token}`, the page offers "Get updates on this phone". The push subscription is stored with `owner_type=order` and deleted when the order is done;
  - events: `agent_accepted`, `approval_needed`, `agent_arrived`, `refund_sent` (and `no_agent`);
  - each event writes a `notifications` row and sends push;
  - a job at `notify.sms_after_seconds` (120) sends SMS if the row is still unread (the customer's page polled after it, or the push was clicked, marks it read) and the order is under `notify.max_sms_per_order` (2);
  - SMS text is short and carries the `/o/{token}` link (`WEB_PUBLIC_URL`). The cost is logged.
- Agent alerts use the same table (`recipient = agent`).
- **Cost per order:**

| Item | Unit cost | Per order | Priced in the fee? |
| --- | --- | --- | --- |
| Web push | ₦0 | any | n/a |
| Customer SMS fallback | about ₦7–₦16 (₦6.5–₦8 per page on Nigerian DND routes; Termii about $0.0107; Termii's naira rate is unconfirmed). `pricing.sms_cost_kobo` stays ₦15 | 0–2; expected under 1 | Yes, 1 SMS (`pricing.web.sms_fallbacks_per_order`). A second costs about ₦15 of margin on that order |
| Agent offer SMS | about ₦15 | 0–1 (cap) | Yes: `pricing.web.agent_relays_per_order` (2 × ₦14 = ₦28) is priced for WhatsApp-agent relays that 4A doesn't send |
| Agent status SMS (approval) | about ₦15 | once per agent, not per order | Fixed cost |

  The worst case stays inside the existing priced amounts except a second customer SMS (₦15), so profit stays ≥ ₦190 on every order type. The unit-economics test adds that case.

### 3.14 Agent home, orders, wallet, profile (C9)

- **Home** (`agent-home`):
  - greeting, vehicle and tier, the Online toggle;
  - earned today (wallet credits today, from the ledger);
  - the current order card with money for this order (released, proven, left to unlock) and its action button (Start shopping / Add item photo / Deliver);
  - orders and earnings this week, rating (shown as "New" until 5 ratings; 4A has no customer rating yet), on-time %;
  - tier progress (completed orders against `tiers.T1_orders` 15 and `tiers.T2_orders` 60; promotion stays an admin action);
  - recent orders.
  - The **WhatsApp tab and "Continue on WhatsApp" are hidden in 4A** (WhatsApp mode is 4B).
- **Orders** (`agent-runs`): filter by week or month; per order: fees, money released against proven, photos.
- **Wallet** (`agent-wallet`), all from the ledger:
  - available (`agent_wallet`) with the 18:00 auto payout and the bank (masked);
  - **Withdraw now** shows the transfer fee first, then calls `payouts.request_withdrawal`;
  - money for goods with you (`agent_float`);
  - trust reserve (`agent_reserve`);
  - today's transactions (fees, tranches in, change netted);
  - recent payouts.
  - Change bank: the step 4 flow again; the new account goes to admin review before a new recipient is used (Q7).
- **Profile** (`agent-profile`):
  - verification status (NIN, selfie, bank •••• 1234, guarantor);
  - transport (a change goes to admin review);
  - job alerts (push / push + SMS);
  - help (chat with ops, agent rules), sign out.
  - "How you take orders" shows "This app" only in 4A. No home market.

### 3.15 Admin (C10)

- `/admin/agents`: the list (filters all / KYC queue / suspended; mode, tier, orders in 30 days, tranche cap, status, online and last seen) and the detail panel (§3.5).
- `/admin/live` (from `live-orders`):
  - active orders with stage, agent, last location age and ETA;
  - an OSM map of active agents' last positions (polled every 10 s);
  - row → `/admin/orders/{id}` (adds the agent, offers, milestones, purchases with photos, PIN lock with Unlock, and Can't deliver alerts).
- The ops chat inbox and Finance are unchanged (payout lines show agent names now).

### 3.16 Part C API

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| POST | `/v1/agent/auth/otp` · `/verify` · `/refresh` · `/logout` | phone / session | SMS code sign-in (purpose `agent_login`), session cookie |
| GET | `/v1/agent/me` | agent (any status) | Status, step, profile |
| PUT | `/v1/agent/onboarding/move` · `/id` · `/bank` · `/guarantor` | applicant / rejected | Save a step (id: multipart NIN + selfie + document; bank: resolve + match) |
| POST | `/v1/agent/onboarding/submit` | applicant / rejected | → in_review |
| POST | `/v1/agent/online` `{online}` · `/v1/agent/presence` | active | Toggle; location fix |
| POST | `/v1/agent/push-subscriptions` · DELETE | active | Web push |
| GET | `/v1/agent/offers/current` | active | Open offer (or 204) |
| POST | `/v1/agent/offers/{id}/accept` · `/decline` | active | 409 on taken or expired |
| GET | `/v1/agent/orders/current` · `/v1/agent/orders?cursor=` · `/v1/agent/orders/{id}` | active | Current order, history |
| POST | `/v1/agent/orders/{id}/check-in` | assigned agent | M1 (multipart selfie + fix) |
| POST | `/v1/agent/orders/{id}/purchases` | assigned agent | Record a purchase (multipart photo) |
| POST | `/v1/agent/orders/{id}/approvals` | assigned agent | price_over / substitute / quantity_change |
| POST | `/v1/agent/orders/{id}/items/{item}/skip` | assigned agent | Skip |
| POST | `/v1/agent/orders/{id}/done-shopping` · `/arrive` · `/complete` · `/cant-deliver` | assigned agent | Delivery |
| GET | `/v1/agent/orders/{id}/call` | assigned agent | 302 `tel:` inside the window |
| GET/POST | `/v1/agent/orders/{id}/messages` (+ `/media`, `/read`) | assigned agent | Chat |
| GET | `/v1/agent/home` · `/v1/agent/wallet` · `/v1/agent/wallet/transactions?cursor=` | active | Screens |
| POST | `/v1/agent/withdrawals` | active | Instant withdrawal (returns the fee first with `?preview=1`) |
| GET/PATCH | `/v1/agent/profile` | active | Transport (to review), job alerts |
| POST | `/v1/orders/by-token/{token}/push-subscriptions` | customer | Order updates |
| GET | `/v1/orders/by-token/{token}/cancel-preview` | customer | Part B amounts |
| GET | `/v1/admin/agents?status=&q=&cursor=` · `/v1/admin/agents/{id}` | admin (documents: owner, ops) | List, detail |
| GET | `/v1/admin/agents/{id}/media/{kind}` | owner, ops | Signed URL (audited) |
| POST | `/v1/admin/agents/{id}/approve` · `/reject` · `/request-bank-fix` · `/guarantor-confirmed` · `/tier` · `/suspend` · `/unsuspend` · `/reveal-nin` | owner, ops | Audited |
| GET | `/v1/admin/live` | admin | Live orders and positions |
| POST | `/v1/admin/orders/{id}/unlock-pin` | owner, ops | Audited |

The existing `/v1/orders/by-token/{token}/tracking` gains `delivery_pin` (conditional), `agent_last_seen_s` and `can_cancel`, `cancel_kind`. Errors use problem+json, and lists use cursor pagination. The OpenAPI schema and web types are regenerated.

### 3.17 Screens

| Wireframe | Route | Gaps (simplest safe behaviour; listed in the handoff) |
| --- | --- | --- |
| `agent-join` | `/agent/join` | Only step 3 is drawn. Steps 1, 2, 4 and 5 reuse its card, stepper and Continue styles. Copy says "Runns checks your NIN and photo"; the wireframe says "with an ID partner", which isn't true while manual |
| `agent-offer` | `/agent` (overlay) | The ring is the countdown in seconds. The footer "Shop at the markets nearest you" becomes "Shop at a market or shop near you" (§3.9) |
| `agent-start-shopping`, `agent-shopping`, `agent-buy-item` | `/agent/orders/[id]`, `…/items/[item]` | Units show the order's own units (the sample "mudu" isn't used in Uyo). Substitute isn't drawn: it's a secondary button in the buy sheet |
| `agent-chat` | `/agent/orders/[id]/chat` | |
| `agent-deliver` | `/agent/orders/[id]/deliver` | Can't deliver sheet not drawn |
| `customer-arrived`, `customer-tracking`, `customer-chat` | `/o/[token]` | The WhatsApp button at the top right is hidden for web customers. Cancel sheet with fee: existing sheet style |
| `agent-home`, `agent-runs`, `agent-wallet`, `agent-profile` | `/agent`, `/agent/orders`, `/agent/wallet`, `/agent/profile` | WhatsApp tab, "Continue on WhatsApp" and the channel choice hidden until 4B |
| `agents`, `live-orders` | `/admin/agents`, `/admin/live` | |

Everything is at 390×844 first, in the existing app components. The agent PWA keeps its own manifest and service worker (`sw.js`), which gains the push handler.

### 3.18 Configuration

**New settings** (seeded; existing ones unchanged):
- agents: `agents.session_days` 30, `agents.location_seconds` 15, `agents.location_seconds_on_order` 10, `agents.location_fresh_seconds` 120, `agents.offline_after_seconds` 600, `agents.assigned_stale_seconds` 300;
- dispatch: `dispatch.max_offers` 5, `dispatch.scheduled_lead_minutes` 60, `dispatch.min_agents_for_booking` 1;
- location and tracking: `location.sample_seconds` 30, `tracking.stale_seconds` 60;
- delivery: `delivery.arrive_radius_m` 150, `delivery.pin_reveal_m` 300, `delivery.pin_max_attempts` 5, `delivery.wait_minutes` 10, `delivery.late_minutes` 30;
- KYC: `kyc.provider` "manual", `kyc.name_match_min_bp` 8500, `kyc.retention_days_rejected` 90, `kyc.retention_days_after_exit` 1825, `kyc.consent_version` "2026-12";
- notifications: `notify.sms_after_seconds` 120, `notify.max_sms_per_order` 2, `notify.agent_sms_fallback` true, `notify.agent_sms_per_order` 1, `notify.agent_status_sms` true;
- cancellation: `cancel.free_until` "funded", `cancel.keep_collection_fee_from` "agent_assigned", `cancel.self_cancel_until` "agent_assigned";
- tiers: `tiers.T1_orders` 15, `tiers.T2_orders` 60;
- chat: `chat.agent_quick_replies` [3 strings].
- The existing `agents.pick_timeout_seconds` (90) is the offer timer.

**Env:**
- API: `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` (`mailto:` an Ofektom address), all `sync: false` in `render.yaml` and in `.env.example`.
- The production start refuses empty VAPID keys when `features.order_real_agents` is on. The web reads the public key from `/v1/public/config`, so there's no new Vercel variable.
- `SMS_PROVIDER=termii` (existing) for staging.

**Feature flags to switch on in staging:** `features.order_real_agents`, `order_live_gps`, `order_live_map`, `order_live_purchases`, `order_agent_approvals`. Production stays off until the founder says so.

### 3.19 Money and ledger impact

- No new account kinds. A new journal kind, `cancel_fee` (Dr customer_funds, Cr platform_revenue), so the cancel fee recovers the collection fee already posted to provider_fees.
- Wallet credit at completion, M3 netting, payouts and change refunds are the Phase 3 journals, now triggered by the agent API.
- Agent SMS costs post nowhere in the ledger: they're operating costs outside it, like customer SMS, and are logged in `notifications`.

### 3.20 WhatsApp messages

None in 4A: web customers only, and no WhatsApp agent mode. Customer WhatsApp budget unchanged (6).

## 4. Failure handling

| Failure | What happens |
| --- | --- |
| Agent goes offline (or stale) after accepting, before M1 | After `agents.assigned_stale_seconds` (300): `unassign` → funded, the next offer (counts toward the 5), the customer is told "Finding another agent". The agent gets a strike event |
| Agent goes offline mid-shopping or delivery | The customer sees "last seen N min ago". At 10 minutes stale, an ops alert with the agent's phone in admin. No reassignment (money is with the agent); ops call. If abandoned: Phase 3 M3 netting at ops completion or 4B dispute; unrecovered float → `float_unrecovered` alert (guarantor) |
| Transfer fails during shopping | Phase 3 retries (60 s, 5 min, 30 min), then an alert. The agent sees "Money is on its way" and can't record purchases above the released amount. The customer sees nothing new |
| Customer never answers an approval | Expires at 10 minutes, the item is skipped, its money stays for the change refund, chat notice to both |
| Agent never arrives | Alert at ETA + `delivery.late_minutes` (30), shown on Live orders. Ops call the agent |
| Customer not at the gate | "Can't deliver" after 10 minutes → ops alert + help flow. No automatic money moves |
| Wrong PIN 5 times | Locked, critical alert, ops unlock after a call |
| Nobody accepts | After 5 offers, or no candidates: full refund (Runns absorbs the fee), "No agent was free…" |
| Paystack can't create the recipient at approval | Approval fails with the error and can be retried |
| Push fails (410/404) | The subscription is deleted, SMS fallback (within the caps) |
| Server restart mid-offer | Offer timers are procrastinate jobs (they survive restarts). Offer-next is idempotent per (order, seq) |

## 5. Acceptance criteria

- [ ] No `runns.ng` in code, config or current docs (grep test). Production env values documented. Kopkad Suite footer and privacy line.
- [ ] Cancellation: free before accept; collection fee kept after accept and before M1, and shown before confirming; no self-cancel from shopping onwards.
- [ ] KYC: an agent signs up in 5 resumable steps; a name mismatch goes to review and blocks approval until fixed; approval creates a transfer recipient; reject shows its reason; NIN never in a customer response or a log.
- [ ] Directory: stale, offline, busy, tier cap and distance cap each exclude an agent; samples only with the flag off.
- [ ] Offers: 90 s timeout → next agent; 5 offers → full refund and the customer message; two agents can't accept the same order (409).
- [ ] Shopping: M1 refused outside the area or with an old selfie; a purchase without a photo refused; auto-approve within tolerance; approval expiry skips the item; M2 at 90% releases the next tranche.
- [ ] Delivery: PIN absent from the customer page before arrival or 300 m; 5 wrong tries lock it; a correct PIN posts the fees and the order reaches Settled.
- [ ] Notifications: SMS sent only after 2 minutes unread, at most 2 per order; costs logged; unit-economics test still ≥ ₦190 with the worst case.
- [ ] Wallet shows released, proven, reserve and payouts from the ledger; Withdraw shows the fee first.
- [ ] Admin: Agents & KYC actions audited; Live orders shows real agents with last location and stage.
- [ ] E2E at 390×844 (mocked API, as all e2e tests): agent signs up → admin approves → agent goes online → customer orders and pays (stub) → agent accepts, shops, delivers with the PIN → customer sees arrival and the PIN → Settled.
- [ ] Manual in staging (test keys): one full order with real Paystack test transfers to a test recipient.
- [ ] Migration 0013 up and down; OpenAPI and web types; CHANGELOG; PHASES.md split; `check:copy` (no "escrow" in new copy).

## 6. Test plan

New implementation, so new test files: `tests/test_agent_onboarding.py`, `test_dispatch.py`, `test_agent_orders.py`, `test_delivery.py`, `test_notify.py`, `test_admin_agents.py`. Updated: `test_money.py` (cancel stages), `test_pricing.py` (SMS worst case), `test_health_and_errors.py` and `web/tests/hosts.test.ts` (domain), `test_copy.py`, `test_zz_migrations.py`.

- **Unit:** name normaliser and match score; PIN derivation and hashing; directory filters; offer sequencing; notifier timing and caps; cancel preview amounts.
- **Integration (real Postgres, fakes for Paystack, SMS, push and media):**
  - the prompt's tests one by one;
  - the full order from sign-up to Settled through the HTTP API with ledger assertions;
  - concurrent accept with two sessions (row lock);
  - offer expiry via the job;
  - presence freshness;
  - a log and response scan for NIN, account numbers and phones;
  - retention purge.
- **Web:** vitest for the join stepper reducer, the PIN input, the offer countdown and the wallet formatting. Playwright e2e as in §5. A domain grep test (`scripts` or vitest).
- **Manual (staging, Paystack test mode):**
  - sign up a test agent with Paystack's test bank account;
  - approve (recipient created);
  - run an order with real test transfers (M1, M2, an extra);
  - PIN;
  - payout batch approval;
  - check Finance recon is clean;
  - push on an Android phone and an installed iOS PWA.

## 7. Risks and open questions (default if nobody answers)

1. **ID provider.** Default: `manual` only. See §8 for the comparison; ask for quotes before choosing.
2. **PIN "stored hashed" but shown to the customer.** Default: derive it with an HMAC from a server key and a per-order salt, store only the salt and a hash (§3.11). The database alone never reveals it.
3. **Presence table names.** Default: the rule 20 names (`rider_presence`, `rider_positions`) for every agent, since in 4A the agent is also the rider.
4. **KYC retention.** Default: 90 days for rejected applicants, 5 years after an agent leaves. Confirm with counsel (NDPA).
5. **Today and Book ahead** (§3.7a, decided). Open point, with a default: Book-ahead offers start 60 minutes before the slot on the delivery day, and the check at booking needs one active agent within range (not necessarily online).
12. **Outlets outside the shopping area** need the customer's one-tap `leave_area` approval, even when the note names the outlet. Default: keep the approval (notes are free text, so the system can't safely read them as consent).
6. **Agent pay on a customer cancel after accept.** Default: nothing in 4A; the kept fee covers Paystack's fee only.
7. **Change of bank account.** Default: admin review before the new recipient is used.
8. **iOS push** needs the PWA installed (16.4+). Default: explain it in the app; SMS fallback covers the rest.
9. **Agent sign-in by SMS, not the WhatsApp magic link** from the system design. Default: SMS code until WhatsApp is live (design change listed in the handoff).
10. **Second customer SMS** isn't priced (about ₦15). Default: keep 1 priced; measure in the pilot.
11. **Wireframe copy** says "We check your NIN and photo with an ID partner". Default: "Runns checks…" while the provider is manual.

## 8. ID providers and costs

Published per-check prices are rare: most providers sell through a funded wallet or a quote. What could be found on 8 Dec 2026:

| Provider | NIN lookup | Selfie-to-NIN face match | Billing | Source quality |
| --- | --- | --- | --- | --- |
| Prembly (IdentityPass) | Not published. An unattributed page shows ₦50 standard and ₦120 identity-linked per check | NIN + face endpoints exist; price not published | Wallet; quote | Unconfirmed |
| Dojah | Not published ("KYC Basic" = 1 credit; credit price not shown) | One call: `POST /api/v1/kyc/nin/verify` with `selfie_image`; price not published | Prepaid wallet, reported minimum top-up ₦50,000 + VAT; sandbox free | Partly confirmed (docs) |
| Smile ID | Not published | Biometric KYC: selfie against the government ID photo; price not published | Pay-as-you-go wallet, varies by product and ID type | Confirmed that prices aren't published |
| VerifyMe | Not published | Liveness and face match offered; price not published | Quote | Unconfirmed |
| Monnify (for comparison) | ₦60 per NIN check (published) | Not offered | Per check | Published |

Recommendation for later (no budget now): ask Dojah, Prembly and Smile ID for a quote on **NIN lookup + selfie face match per agent**, plus whether retries are billed. At 30–50 sign-ups a month, even ₦300 per agent is under ₦15,000 a month. Lean toward **Dojah**: NIN and selfie in one call, a free sandbox, startup-sized wallets. Choose on the quotes. The `KycProvider` interface means the switch is one adapter.

Sources: [Prembly docs](https://docs.prembly.com/docs/national-id-verification-1), [Dojah pricing](https://dojah.io/pricing), [Dojah NIN with selfie](https://docs.dojah.io/docs/nigeria/verify-nin-with-selfie-image), [Dojah KYC pricing guide](https://dojah.io/blog/kyc-pricing-nigeria), [Smile ID pricing](https://usesmileid.com/pricing), [Monnify verification](https://monnify.com/products/verification-service), [Paystack identity verification pricing](https://support.paystack.com/en/articles/2130818), [sent.dm Nigeria SMS](https://www.sent.dm/resources/sms-pricing/nigeria-sms-pricing), [BulkSMSNigeria calculator](https://www.bulksmsnigeria.com/resources/sms-pricing-calculator).

## 9. Founder checklist

1. **Paystack test keys** on Render (`PAYSTACK_SECRET_KEY`, `PAYSTACK_PUBLIC_KEY`, `PAYMENT_PROVIDER=paystack`) for staging. Transfers enabled in test mode. Webhook URL `https://runns.onrender.com/v1/webhooks/paystack`.
2. **VAPID keys:** I'll give the command (`npx web-push generate-vapid-keys`) in the handoff. Put the three values on Render.
3. **SMS sender:** a Termii sender ID ("Runns") approved for the DND route, with `SMS_PROVIDER=termii` and the keys on Render. Check the naira rate in the Termii dashboard and update `pricing.sms_cost_kobo`.
4. **Domain:** `runns.kopkad.ng` is already connected in Vercel and in use (founder, 8 Dec 2026). Left to check:
   - set `NEXT_PUBLIC_SITE_URL=https://runns.kopkad.ng` (Vercel), `WEB_PUBLIC_URL=https://runns.kopkad.ng`, `CORS_ALLOWED_ORIGINS=https://runns.kopkad.ng,https://runns.vercel.app`, `PAYSTACK_CUSTOMER_EMAIL_DOMAIN=runns.kopkad.ng` (Render);
   - add `https://runns.kopkad.ng/*` to the Google browser key's referrers.
5. **First real agents for testing:** 3–5 people you trust: one walker near Akpan Andem, one bicycle and one motorbike near Itam, each with an Android phone (one iPhone if possible), a bank account in their NIN name, and a guarantor.
6. Ask Dojah, Prembly and Smile ID for KYC quotes (§8).

## 10. Estimate and order of work

Large: about the size of Phase 3. Small commits on one branch.

1. Part A domain and Part B settings, cancel stages and tests (small, first).
2. Migration 0013 and models; agent auth (SMS OTP, session).
3. Onboarding API and KYC (manual provider, Resolve Account, name match), admin Agents & KYC API, recipient on approval.
4. Presence, the real directory and supply check; offers with jobs and push/SMS alerts.
5. Agent order API: check-in, purchases, approvals, done shopping, arrive, PIN, can't deliver, call, chat.
6. CustomerNotifier, tracking (`DbAssignments`, PIN reveal, last seen), cancel preview.
7. Web: `/agent/join`, home, offer, shopping, buy item, chat, deliver, orders, wallet, profile; service worker push.
8. Web: customer arrived and PIN, cancel sheet, push opt-in; admin agents and live orders.
9. E2E, OpenAPI and types, CHANGELOG, PHASES.md, handoff; staging manual run.
