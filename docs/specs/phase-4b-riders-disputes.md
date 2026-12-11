# Phase 4B spec · Riders and hand-offs, disputes, WhatsApp agent mode

Status: **Approved** by the founder on 9 Dec 2026 (PR #60), with the §6 defaults. §3.17 (runs not tied to a market) added and **approved** by the founder on 10 Dec 2026. Decisions 5–8 and 10–12 keep 4A behaviour until claude.ai's design pass, except decision 10 (in scope) and what Part 0 needs (0.14).
Phase prompt: 2026-12-08 (Part A 4A follow-ups and decisions, B riders and hand-offs, C disputes, D WhatsApp agent mode)
Branch: `feat/phase-4b` → PR into `dev`. Paystack stays in **test mode**. Every new behaviour sits behind a flag that is off in production.

## 1. Goal

An order can be shopped by a walker and delivered by a rider, a customer can report a problem with an item and get money back, and an agent can run an order entirely from WhatsApp on Meta's test number.

Done when, in staging:
1. One order runs end to end with a walker who shops and a motorbike rider who delivers (offer, hand-off code, Trip mode, delivery PIN).
2. The customer reports one item at the gate, before the PIN; the agent replies, and an admin upholds it with fault on the agent.
3. The customer is refunded by Runns; the agent is paid for the order in full and owes the refund, kept from half of their later earnings (nothing held, wallet and reserve untouched); the ledger balances and reconciliation is clean.
4. Separately, on Meta's WhatsApp test number, a test agent takes one order in WhatsApp mode from offer to M2.

"Staging" is production with Paystack in test mode and the flags switched on (there is no separate staging service, `deploy/README.md`).

## 2. Scope

**In scope:** Part 0 (fixes from the 4A staging run), Part A (4A follow-ups and the founder's four decisions), Part B (legs, rider offers, hand-off code, Trip mode), Part C (disputes and their money), Part D (WhatsApp agent mode on the test number).

**Out of scope:** batching two orders on one rider; the admin live map (Phase 5; Live orders stays a table); the richer admin settings screens (fee rules, history: Phase 5; the basic Settings screen is in scope, 0.1); an ID provider (decision 1); WhatsApp sign-in for agents (SMS code stays until WhatsApp is live); customer ordering on WhatsApp in production; native background tracking.

## 3. Design

### 3.0 Part 0 · The 4A staging run

The 4A handoff §7 run started on 8 Dec 2026, with the founder on a phone with the GPS spoofed to Itam Market, and Claude Code driving admin in Chrome and reading the production database.

| Step | Result |
| --- | --- |
| Seed after the 4A deploy | **Not done before.** `seed` added 78 missing settings and the 2 `[SAMPLE]` agents (finding 0.5) |
| Flags on | Done by hand in the database with `audit_log` rows (`settings.updated`, actor `founder via claude-code`); no other way exists (0.1) |
| 1. Sign up a test agent | Pass. The founder used a real OPay account; Paystack test keys resolve real names (100% match) and test transfers move no money |
| 2. Approve | Pass. The Paystack recipient (`RCP_…`) was created. Findings 0.2, 0.4 |
| 3–8. Order, shop, approval, PIN, payout, reconciliation | **To run on 9 Dec, 07:00–17:00** (ordering for today is closed outside those hours) |

Findings so far, each fixed first on this branch (small commits, tests in the existing files):

0.1 **No way to change a setting or flag until Phase 5.** During the run, seven settings were changed by hand in the database (with audit rows), and 4B adds three more flags. The founder wants admins to do this in the UI. Bring a basic **admin Settings screen** forward from Phase 5: a searchable list of every setting with its description and current value; edits by owners only, type-checked against the seeded type (number, boolean, text, JSON), with a reason; every change audited (`settings.updated`, before and after). API `GET /v1/admin/settings`, `PATCH /v1/admin/settings/{key}`. Phase 5 keeps the richer screens (fee rules, history).

0.2 **SMS links pointed at `http://localhost:3000`.** The production API had no `WEB_PUBLIC_URL`, and `Settings.web_base_url` silently fell back to the first CORS origin. The founder has set `WEB_PUBLIC_URL` on Render and cut CORS to `https://runns.kopkad.ng`. Code fix: in `production`, the start check refuses a missing `WEB_PUBLIC_URL` and any `localhost`/`127.0.0.1` origin or URL, and the fallback is removed.

0.3 **`runns.vercel.app` is gone** (the founder removed it from Vercel, 8 Dec 2026). Remove it from `render.yaml`, `backend/.env.example`, `deploy/` docs and CLAUDE.md rule 21 (the web runs at `https://runns.kopkad.ng`).

0.4 **Admin review page:**
- The "NIN and selfie" check stays "pending" after approval, because there is no action that records it. Add **"Face matches the ID"** (`POST /v1/admin/agents/{id}/face-confirmed`, audited, after both images were viewed), and make it an approval blocker like the guarantor.
- Raw blocker codes show (`guarantor_not_confirmed`, `not_in_review`). Show sentences ("Approve unlocks when the guarantor is confirmed").

0.5 **Settings missing after a deploy.** 4A ran in production for hours without its 78 settings. Two fixes:
- The container entrypoint runs `python -m app.cli seed --settings-only` after migrations, under the same advisory lock. It only inserts missing keys, never changes a value (portable: entrypoint, not a host hook).
- `/readyz` lists missing setting keys under `warnings`.

0.6 **The agent couldn't go online indoors.** Going online uses `escrow.m1_max_accuracy_m` (50 m), the market check-in standard. An Android phone indoors at night reported worse than that, and the founder couldn't go online. Going online only needs a rough position for matching. Add `agents.online_max_accuracy_m` (200), used by `presence.set_online`; 50 m stays for M1 and Arrive.

0.7 **A refused switch looks broken.** The switch stays "Offline" and the reason is a small line under it. Show the reason in a card under the switch with what to do ("Turn on Google Location Accuracy and Wi-Fi, then try again"), plus a Try again button.

0.8 **Float top-ups aren't recorded.** Same-day was closed because the Paystack test balance was ₦0, and the founder topped it up from the Paystack dashboard. Nothing in Runns records owner money added to the float, so the next nightly check opens a `balance_drift`. Add an owner-only, audited admin action "Record a float top-up" (Finance) that posts `float_topup:{reference}`: Dr `paystack_balance`, Cr a new `owner_funding` account (liability, the owner's money in the float). Reconciliation reports it, and the 9 Dec top-up is recorded with it once shipped.

0.9 **Nobody can see why same-day is closed.** Finance shows the same-day gate: Paystack balance (and when it was read), `float.safety_margin_kobo`, committed money (open tranches, refunds payable), `orders.now_hours`, and open or closed with the reason.

0.10 **The same-day check can never pass in test mode.** Paystack test mode fires the payment webhooks (the order becomes paid) but never credits the balance or settles, so `GET /balance` is always ₦0 (founder, from Kopkad, 9 Dec 2026). A top-up isn't possible while the business is awaiting review. Fix: when the key is a test key (`sk_test_…`), the gate uses `float.test_mode_balance_kobo` (default ₦1,000,000) instead of the Paystack balance; live keys are unaffected. Production refuses this setting's use with a live key. For the 9 Dec run the safety margin was set to −₦1,000,000 by hand (audited) and set back afterwards.

0.11 **Pay refused without a clear reason.** The founder tapped Pay on RN-1009 and saw no Paystack window; no payment was started. The agent app (same phone) had stopped reporting location when it went to the background, so at Pay the supply check found no agent with a fix fresher than `agents.location_fresh_seconds` (120) and answered 409 `no_agent`. The refusal must be unmistakable on the order page: "No agent is available right now. Your order is kept until {time}; try again", with Try again.

0.12 **Agents drop out of supply two minutes after their screen locks** (a web app can't report location in the background). Real agents' phones lock constantly. Needs a design answer: for example, offer to agents whose last fix is up to `agents.offer_fresh_seconds` (600) old, wake them with push, and require a fresh fix on Accept; a native app later.

0.13 **Transfers never reached Paystack** (PR #57, hotfix). The first instalment of RN-1009 was refused: "Your reference contains illegal special characters" (`tranche:{id}:r1-a1`). Every instalment, payout and refund transfer would have failed. References now follow Paystack's rule; the fake gateway refuses bad ones.

0.14 **Money the agent spent from their own pocket is never repaid.** With the instalment failed, the agent proved ₦2,005 of purchases with their own money; the ledger left `agent_float` at −₦2,005 (Runns owes the agent) and nothing moves it. Fix: at completion, a negative float (proven beyond what was sent) moves to the wallet: `float_repay:{order}` Dr agent_float, Cr agent_wallet. Post it for RN-1009 once shipped. This is also the core of decision 5.

0.15 **Directions leaves the agent app and signs the agent out.** Directions opened Google Maps in the same tab; returning needed a fresh sign-in. Open Directions in a new tab (`target="_blank"`, `rel="noopener"`), and find why the session didn't survive (the refresh cookie is `SameSite=Strict`; check that the refresh runs on return).

0.16 **Search put the pin in the wrong place.** Searching "Ifa small junction" placed the pin at "Shelter junction keke bus stop", while the landmark text said Ifa small junction bus stop. Check the places search ranking and that the chosen result's point is the one stored.

0.17 **Customer tracking didn't move live.** The customer and agent shared one phone, so the agent's tab stopped reporting while the customer's was open (browser rule, see decision 9). Separately, the customer page needed a refresh and a new sign-in mid-delivery: check that tracking polls every 10 s without a session (it's by link) and that nothing signs the customer out.

0.18 **Arrival:** when the agent arrived (across the road from the pin) the agent marker disappeared. Keep the marker on arrival, and say "{Name} has arrived" instead of "at your gate" (the drop may be a roadside, not a gate). Same for "~120 min to your gate".

0.19 **The order page after delivery is wrong** (screenshot, RN-1009 completed): the top shows "Delivered", but the card still says "Ofofonono is shopping · ~120 min to your gate", "Calling opens when your agent starts shopping", "Held safe ₦0 · released ₦0 · PIN at delivery", and "Sample prices and agents until launch" with real agents. Completed orders get their own card ("Delivered at 16:04 · Rate {name}"), and the sample line shows only when the samples are used.

0.20 **Price and quantity were swapped, and the app accepted it.** The agent bought ₦5,000 of items (garri ₦1,000, rice ₦3,000, beans ₦1,000), but rice was saved as **₦5 for 3,000 cups**: the item had no quantity on the order, so the Quantity box was empty, and ₦3,000 went into it while the price box got 5. The customer was refunded ₦2,995 of "change" the agent had actually spent (with real money, the agent's loss). Fixes:
   - **Buy sheet:** price first with a fixed "₦" prefix and the label "Total price paid"; quantity prefilled from the limit and the index price (₦3,000 ÷ ₦600 = 5 cups) with its unit shown inside the field; a summary line before saving ("Rice · 5 cups · ₦3,000 · ₦600 a cup").
   - **Plausibility check (server and app):** when the unit price is below `purchases.min_sane_bp` (25%) or above `purchases.max_sane_bp` (400%) of the index price, or the quantity is over `purchases.max_qty_factor` (5) × what the limit buys, the app asks "Check this: ₦5 for 3,000 cups?", and the API refuses it without `confirmed: true`.
   - **Show what was recorded:** the agent's order screen (during and after the order) lists each recorded purchase (price, quantity, photo) beside the item's limit; today a completed order shows only "up to ₦…", so the ₦5 entry went unnoticed. The customer's order page shows the same once delivered.
   - **Admin correction:** owners and ops can correct a recorded purchase (price, quantity) before the order settles, audited, with the proof and change journals reversed and reposted. RN-1009's rice purchase gets corrected with it.

0.21 **No offer alert was sent** (`alert = none`): the agent had no push subscription and the SMS fallback didn't fire. It worked only because the app was open. Check the SMS fallback when there is no subscription, and prompt for notifications at Go online.

0.22 **Pricing with shop-anywhere (decision 8):** RN-1009's delivery fee was priced from the quoted market 8.6 km away (₦1,500, 7+ km band), while the agent shopped about 2 km from the customer. The design pass should say what distance prices delivery when the agent picks the market.

0.23 **Payout batch (step 7) passed** after PR #57 deployed: the 9 Dec batch (₦2,125 earned, ₦212 reserve, ₦1,912.50 sent) was approved by the founder and Paystack accepted the transfer (`payout_…-a1`, success). Reconciliation of 9 Dec (step 8) runs the next morning; expected issues: the ₦2,005 owed to the agent (0.14) and RN-1009's wrong rice purchase (0.20).

0.24 **Env drift: Render doesn't follow `render.yaml`.** `AGENT_REFRESH_COOKIE_PATH` was missing on Render, so the agent's session cookie was set on a path the browser never calls: every reload or return from Directions signed the agent out, and repeated sign-ins hit the code limit ("too many codes requested"). With `WEB_PUBLIC_URL` (0.2), that is the second production bug from a key in `render.yaml` but missing on the service. Fix: in production the API checks at start for every key `render.yaml` lists with a fixed value, and `/readyz` and the admin overview list any that are missing.

0.26 **Sign-in lockout:** the code limit locked the founder's agent number out after the repeated sign-outs (0.24). Keep the limit (each code is a paid SMS; it stops SMS pumping), make its numbers editable on the Settings screen (0.1), and add **Unblock sign-in** on the agent's admin page (clears that number's counters, audited). Confirmed after the Render fix: the agent app stays signed in through reloads.

0.25 **A time-dependent test** (`test_public_config`) failed whenever CI ran after 17:00 Lagos time (first slot is later-today). Fixed in PR #59.

### 3.1 Part A · Decisions and 4A follow-ups

**Decisions (founder, 2026-12-08):**
1. ID provider: manual review only; `KycProvider` stays.
2. KYC retention 90 days rejected / 5 years after exit: unchanged (counsel confirming).
3. **Buying outside the area needs no customer OK.**
   - The agent taps **Buy outside the area** (buy-item sheet). The API records an order event `left_area` (kept for the audit trail) and posts a chat notice to the customer: "{First name} is buying the {item} at a shop outside the market." Location keeps sharing.
   - The `leave_area` approval kind loses its customer step: `POST …/approvals {kind: leave_area}` is refused (`410 gone`, "Buying outside the area doesn't need the customer's OK"), and `Purchases.record` no longer requires an approved `leave_area`. A purchase outside the area is stored with `outside_area = true`.
   - The item still needs a photo and a price; a price over the limit still needs the customer's OK; leaving the area never changes a fee.
   - M1 still checks in inside the shopping area.
4. Agent pay when a customer cancels after accept: nothing (as 4A).
5. **Raised by the founder on 9 Dec 2026, needs claude.ai's design pass: agents shop with their own money.** Item money would be credited to the agent's Runns wallet (repaying what they spent) and withdrawn when they like, instead of being sent to their bank by transfer at each milestone. This reverses CLAUDE.md rule 15 ("agents never spend their own cash"). Consequences:
   - same-day needs no float, since nothing leaves Paystack before a withdrawal; the balance check (rule 19) largely goes;
   - no transfer fee or stamp duty per instalment, so the service fee falls by about ₦25–₦125 an order;
   - the risk moves to the agent: they front ₦10,000–₦60,000 and carry dispute risk, which makes recruiting harder;
   - M1, M2 and the tiers become repayment limits before proof.

   The founder's model in detail (9 Dec 2026):
   - the customer's money stays in the platform's wallet;
   - an item's money moves to the agent's Runns wallet when the agent records it (camera photo + price). Within the customer's limit it moves at once; over the limit it waits for the customer's OK;
   - from then on it is the agent's money: they withdraw it when they like, or shop with their own cash;
   - refunds are paid by the platform. Runns never takes money back out of an agent's wallet (decision 6).

   4B keeps rule 15 as built until the design is updated. The 9 Dec staging run assumes the agent pays from their own money while the transfers run as built.
6. **Raised by the founder on 9 Dec 2026, needs claude.ai's design pass: recover agent debts gradually.** When an agent owes Runns (an upheld at-fault dispute), the platform refunds the customer, and the agent's balance may go negative. Runns recovers it by keeping `disputes.recovery_share_bp` (5,000 = 50%) of the agent's earnings on each later order until the debt is cleared. Nothing is taken back from money already in their wallet. This replaces the prompt's order (unpaid fees, then trust reserve, then guarantor alert) in §3.10. Open points for the design pass:
   - is the trust reserve still kept?
   - is the guarantor contacted when an agent with a debt leaves?
   - does a debt block withdrawals?

   **Decided by the founder on 11 Dec 2026 and built in Part C:** the reserve is kept and never used for disputes; the wallet is never touched and nothing is held; a debt doesn't block withdrawals; an agent who is suspended while owing raises a `dispute_guarantor` alert. Also decided: problems are reported only at the gate (below), and Runns refunds only an agent's mistake.
7. **Raised by the founder on 9 Dec 2026, needs claude.ai's design pass: city-wide dispatch.** Any agent in the city gets offers, not only those within a few km of the market (`agents.max_km` was 3 km for walkers, 12 km for riders). For the 9 Dec run it is 30 km for every vehicle (setting, audited). Open point: a walker offered an order across the city pays their own fare to the market; the delivery fee doesn't cover that leg.
8. **Raised by the founder on 9 Dec 2026, needs claude.ai's design pass: shop anywhere, tracked instead of fenced.** Agents choose where to buy (Ifa, Mbiabong, Afaha, Etuk for garri…) for quality and price; the safeguard is live tracking, not a shopping-area fence. For the 9 Dec run `agents.area_radius_m` is 20,000 m (all of Uyo), so the M1 check-in passes anywhere in the city. A design answer is needed for M1 ("at a market or shop", or anywhere while tracked) and for how quotes pick the market that prices the list. Admin should add the other markets (Admin → Markets).
9. **Raised by the founder on 9 Dec 2026, needs claude.ai's design pass: online stays on until the agent turns it off.** Nothing switches an agent offline except the agent (or a lost connection). Applied in production for the run: `agents.offline_after_seconds` 43,200 (12 h) and `agents.location_fresh_seconds` 3,600, so offers go to online agents by their last known location; push wakes them and the app takes a fresh fix when it opens. Limits to state in the design:
   - a web app can't report location in the background (browser rule); only a native app can;
   - an agent who has moved since their last fix may get an offer that is no longer near and should decline.

   Follow-up in 4B: the delivery PIN reveal (`orders/tracking.py`) reuses `agents.location_fresh_seconds`; give it its own `delivery.pin_fix_fresh_seconds` (120).
10. **Raised by the founder on 9 Dec 2026: shop now, deliver later, with a "Start delivery" handshake.** An agent may shop for several customers in one trip and deliver later. **Proposed for 4B scope:** Done shopping no longer runs `dispatch` at once. The order stays `shopping` with the leg in `ready` (the same waiting point as a rider hand-off, §3.3), and the customer sees "Your items are bought. {Name} starts the delivery by {time}", with no live map. The agent taps **Start delivery** (or the rider enters the hand-off code), which runs `dispatch` and starts tracking. Setting `delivery.start_within_minutes` (60 for "As soon as possible"; for a later slot, by the slot's start), with an ops alert when it passes. Holding several bought orders at once (batching) needs a dispatch change and stays for the design pass (the prompt keeps batching out of 4B).
11. **Raised by the founder on 9 Dec 2026, needs claude.ai's design pass: "As soon as possible" costs more.** Immediate delivery breaks the agent's run or forces a rider hand-off and a split fee. Setting `pricing.express_premium_kobo`, added to the delivery fee for "As soon as possible" only (the system design already allows "a small express premium"). The amount is the founder's.
12. **Raised by the founder on 9 Dec 2026, needs claude.ai's design pass and counsel: bicycle support scheme.** Bicycle delivery is common in Lagos but not yet in Uyo. Runns would pay 60% of a bicycle for an agent and recover it from their earnings, interest-free, with the decision 6 mechanism (a debt recovered as a share of each order). Needs:
    - a ledger account `agent_advances` (asset) with journals for the advance and each recovery;
    - an agreement the agent signs;
    - counsel's view on advancing money to agents;
    - a budget and promotion plan.

    Bicycle delivery itself already exists (vehicle class, fee bands 25% below motorbike, bicycle agents).

**Follow-ups:**
- **Company name.** Footer and privacy page: "Runns is part of the Kopkad Suite by Kopkad Technology Systems Ltd", linking to https://kopkad.ng (`site-footer.tsx`, `privacy/page.tsx`, `site.spec.ts`). `NEXT_PUBLIC_COMPANY_LEGAL_NAME` = "Kopkad Technology Systems Ltd" (`web/.env.example`, Vercel, documented in the founder checklist); the RC number 9920179 goes on the privacy page with the registered address. A vitest grep test fails on "Ofektom Technologies" in `web/` and `backend/app`.
- **Nigeria, not Uyo.**
  - Brand copy (footer tagline, `layout.tsx` and OpenGraph descriptions, help, become-an-agent, agent sign-in) says Nigeria and drops "Uyo, Akwa Ibom".
  - Coverage lines ("Which areas do you cover?", "coming soon to…", the delivery-area map) read a new setting `coverage.cities` (`[{"slug":"uyo","name":"Uyo","state":"Akwa Ibom","status":"live"}]`; `status` `live` or `soon`), served in `/v1/public/config`. The website fetches it server-side with a 1-hour revalidate, and falls back to no city list if the API is down. Adding Port Harcourt later is a setting.
  - Map centres and the admin "Admin · Uyo" label are not brand copy and stay (they come from the zone).
  - The registered address stays where the law needs it (privacy page).
- **agent-buy-item:** two secondary actions, **Suggest a substitute** (existing `substitute` approval, needs the customer's OK) and **Buy outside the area** (decision 3), with the board's footnote.
- **agent-join-bank, agent-checking:** match the boards. Steps 1, 2 and 5 use step 3's layout (stepper, card, Continue). The checking screen lists the five steps with their state, the ops phone number (setting `support.phone_display`) and "Fix a detail" (back to the step).
- **agent-cant-deliver, agent-pin-locked:** match the boards. The "Can't deliver" confirmation gets its own success style (not the error line).
- **KYC purge deletes the Cloudinary assets.** `ops/maintenance.py` calls `MediaStore.delete` (Cloudinary Admin API destroy, `type=authenticated`) for the selfie and ID document before clearing the row. A failed delete leaves the row for the next run and raises an alert after 3 failures. Tests use the fake store.

### 3.2 Part B · Legs

**Table.** `order_legs` already exists (Phase 2): a walker order is planned as `shop` + `deliver` (vehicle `open`), a bicycle or motorbike order as one `shop_deliver`. 4A ignored it. Migration `0014_legs_disputes` extends it rather than adding a table:

| Column | Notes |
| --- | --- |
| `agent_id` | FK agents, null until accepted |
| `status` | `planned` → `offered` → `accepted` → `in_progress` → `awaiting_handoff` (shop legs) → `done`; or `cancelled` |
| `shopping_fee_kobo`, `delivery_fee_kobo` | this leg's share of the quoted fees (gross, before commission) |
| `accepted_at`, `handed_off_at`, `completed_at` | |
| `handoff_salt`, `handoff_hash`, `handoff_attempts`, `handoff_locked_at` | on `deliver` legs only (§3.4) |
| `meeting_point` | geography + `meeting_label` (§3.5) |
| `pickup_issue` | null, or `{kind: damaged\|missing, note, at}` (§3.7) |

**Planning changes.** At confirm, every order now gets **one** `shop_deliver` leg, whatever the vehicle. A split happens only at dispatch time (below), when the leg is replaced by a `shop` leg and a `deliver` leg. The `deliver` leg's vehicle is the customer's vehicle (or §3.3 for walker orders). `rules.legs()` and the walker `open` vehicle go.

**Migration of existing orders.** Every order past `awaiting_payment` gets exactly one `shop_deliver` leg with the order's `agent_id`, fees from its quote, and a status mapped from the order status (`funded` → planned; `agent_assigned` → accepted; `shopping`…`arrived` → in_progress; `completed`, `disputed`, `settled` → done; `refunded` → cancelled). Old `shop` + `deliver` rows are folded into it. Downgrade drops the new columns and restores walker orders to two planned legs. Nothing in 4A behaves differently: `orders.agent_id` stays the **shopping** agent (tranches, float, M3 netting all keep reading it).

**Who holds the bags.** The leg in progress. `dispatch/assignments.py` (tracking, Call, chat access) reads the custodian from the legs instead of `orders.agent_id`.

### 3.3 Part B · When to split

`dispatch.offers.start` (at pay, or the Book ahead lead time) decides, with `features.order_split_legs` on:

1. Vehicle walker: never split at dispatch (a walker delivers on foot).
2. Vehicle bicycle or motorbike: if the real directory has a candidate of that vehicle (4A rules), offer the `shop_deliver` leg as in 4A.
3. Otherwise, if a walker candidate is free within `dispatch.split_walker_radius_m` (1,500) of the shopping area and can carry the basket (tier cap × multiplier), split: the walker gets a **shopping-only offer**; the delivery leg waits.
4. Otherwise: the 4A no-agent path.

A shopping-only offer says "Shopping only · a rider delivers" and shows the shopping fee as "You earn".

**Hand off to a rider (by choice).** After Done shopping, the shopping agent of a `shop_deliver` leg may tap **Hand off to a rider** (load too heavy). The leg is split the same way (the shop leg keeps the shopping fee). The rider's vehicle is the customer's vehicle; on a walker order it is bicycle first, then motorbike (Q3).

**Order status.** No new order states:
- Done shopping on a split order runs no `dispatch` transition. The order stays `shopping`, the shop leg goes to `awaiting_handoff`, and delivery offers start.
- The rider entering the right hand-off code runs `dispatch` (shopping → out_for_delivery), with the rider as the actor.
- `arrive` and `complete` belong to the custodian.

### 3.4 Part B · Rider offers

- Riders are agents with `transport_mode` bicycle or motorbike who accept delivery-only offers. No tier is needed (no item money), so T0 riders qualify.
- `dispatch_offers` gains `leg_id`. The unique key becomes (`leg_id`, `agent_id`), and the partial unique index becomes one open offer per **leg**.
- Candidates: active, online, fresh, not on another run, vehicle = the leg's vehicle, ranked by distance to the meeting point within `agents.max_km`.
- Each offer lasts `dispatch.rider_offer_seconds` (90). Decline, or no answer, goes to the next rider, up to `dispatch.max_offers` (5).
- **The rider offer** (rider-offer board): "You earn" = the delivery leg fee − commission; "Delivery only · items already bought"; pick-up (meeting point and distance); drop (place name and distance, never the landmark); load (items, bags, estimated weight); the foot agent's first name and initial; the countdown.
- **Nobody accepts:** ops alert `rider_not_found` (critical), and a notice to the foot agent: "No rider yet. Stay with the bags; Runns is on it." The foot agent's location keeps reporting (§3.6). The order is **not** refunded (the items are bought). Ops can retry the search from Live orders (`POST /v1/admin/orders/{id}/legs/{leg}/reoffer`, audited), or let the foot agent deliver (`…/assign-to-shopper`: the shopping agent gets the deliver leg and its fee).
- **Agent screen while waiting** (agent-find-rider): the rider found (name, vehicle, rating, distance, ETA), the hand-off code, the meeting point, Call rider, and **Choose another rider** (decline that rider, next offer). Before acceptance it shows "Finding a rider…".

### 3.5 Part B · Hand-off code and meeting point

- **Code.** A 4-digit code per `deliver` leg, made when the leg is split. Code = HMAC(`FIELD_ENCRYPTION_KEYS`[0], leg id ‖ salt) mod 10⁴, zero-padded. Only `handoff_salt` and `handoff_hash` (SHA-256 of salt + code) are stored, the same scheme as the delivery PIN (`orders/pin.py`, generalised to a function both use).
- **Who sees it:** the foot agent only (`GET /v1/agent/orders/{id}` while their leg is `awaiting_handoff`). The rider types it on rider-pickup (`POST /v1/agent/orders/{id}/pickup {code}`).
- **Wrong codes:** each one increments `handoff_attempts`. At `handoff.code_max_tries` (5) the code locks (`handoff_locked_at`) with a critical alert; admin unlocks it from Live orders (`POST /v1/admin/orders/{id}/legs/{leg}/unlock-handoff`, audited), as for the PIN. The endpoint is rate limited.
- **A correct code**, in one transaction under the order lock:
  - the shop leg goes to `done` (`handed_off_at`) and the deliver leg to `in_progress`;
  - the order transition `dispatch` runs;
  - a custody event `handoff` (shopper, rider, time, both positions) is recorded;
  - the customer gets a notice ("{Rider} is bringing your order");
  - the foot agent's chat access ends; the rider joins the chat.
- **Meeting point.** When the leg is split, the API suggests the nearest `places` row of kind `landmark` within the shopping area's radius of the foot agent (else the market point), labelled "Itam Gate B · nearest to you". Places has no gate kind; market gates are added as landmarks in admin Places (founder checklist). The foot agent can change it (`PUT …/meeting-point` with a place or a GPS point) until a rider accepts. Both screens show it, with a Directions link.

### 3.6 Part B · Trip mode and tracking

- **rider-pickup → rider-trip.** After the code, the rider sees the 4A deliver screen: landmark, address, distance and ETA, Directions, Call customer, the delivery-PIN input, and "Can't deliver" after `delivery.wait_minutes`.
- **Trip mode** (`/agent/orders/[id]`, delivery stage):
  - `watchPosition`, with presence sent every `trip.moving_seconds` (10) while moving and `trip.still_seconds` (30) when still (moved < 20 m since the last fix). The API returns `next_seconds`, as in 4A;
  - Screen Wake Lock, and the banner "Trip mode · sharing live location".
- **Foot agent's map** (agent-find-rider): the rider's position from `rider_presence`, polled every 10 s, only from the rider's accept until the hand-off; afterwards the endpoint refuses it (rule 20).
- **Customer** (customer-tracking-rider): after the hand-off the card shows the rider (name, vehicle, "shopped by {foot agent}") and **Call rider**. The live marker is the custodian's position, so the customer never sees the foot agent after the hand-off.
- **Live orders (admin):** each row shows both legs (agent, stage, who holds the bags, age of each agent's last fix in red after 2 minutes), plus Re-offer and Unlock hand-off code actions. No map.

### 3.7 Part B · Failure paths

| Failure | What happens |
| --- | --- |
| Rider declines or times out | Next rider; after `dispatch.max_offers`, the §3.4 "nobody accepts" path. No refund |
| Rider accepts, then goes stale before pick-up | After `agents.assigned_stale_seconds` (300): the offer is withdrawn, the next rider is offered, and the rider gets a strike event (as the 4A `unassign`) |
| Rider stale after pick-up | Ops alert at 10 minutes stale, as in 4A (the rider holds the bags) |
| Damaged or missing bags at pick-up | The rider taps **Report a problem** on rider-pickup (`POST …/pickup-issue {kind, note, photo}`): no hand-off, an ops alert (critical), and the foot agent stays responsible. Ops decide: re-offer, or the foot agent delivers |
| Hand-off code locked | Critical alert; admin unlocks after a call |
| Foot agent goes stale while waiting | Ops alert at 10 minutes, as for a delivering agent |

### 3.8 Part B · Money for split orders

- The customer pays the same quote. Item money, tranches, M1, M2 and M3 netting stay with the **shopping leg's agent** only (`orders.agent_id`).
- **Fee split, posted at Completed** (the `complete` journal becomes one line per leg):
  - shop leg: shopping fee + (100% − share) of the delivery fee;
  - deliver leg: share × the delivery fee;
  - share = `fees.delivery_leg_share_bp[vehicle]`. **Proposal: 10,000 (100%) for bicycle and motorbike.** The rider's band already prices the ride; the walker keeps the shopping fee for walking to the gate. The setting lets the founder move part of it to the walker later.
  - commission (15%) comes off each leg's gross; `platform_revenue` takes commission + service fee, as today.
  - Journal `complete:{order}`: Dr customer_funds (shopping + delivery + service); Cr agent_wallet:{shopper} (net); Cr agent_wallet:{rider} (net); Cr platform_revenue.
- **Riders are paid through `agent_wallet`** (they are agents). The unused `rider_wallet` prefix stays for old data; payouts keep reading both.
- **Pricing.** A bicycle or motorbike order can now be split, so it is priced for 2 earners (`rules.EARNERS` = 2 for every vehicle): +₦10 payout share, so the service fee rises by about ₦10 on bicycle and motorbike orders. Each agent can get one offer SMS (`notify.agent_sms_per_order` per agent). `pricing.web.agent_relays_per_order` (2 × ₦14 = ₦28) already covers 2 SMS of ₦15 within ₦2.
- **Unit-economics test:** a split order, worst case (two agents' offer SMS, two customer SMS, two payouts, T0 tranches), stays ≥ ₦190 on both collection channels.

### 3.9 Part C · Disputes

**Two ways in, one record** (`disputes` table):

| Column | Notes |
| --- | --- |
| `order_id`, `code` (`DP-` + sequence) | |
| `stage` | `at_gate` or `after_delivery` |
| `items` | JSONB `[{item_id, purchase_id, reason, cost_kobo}]`; reason `spoiled`, `wrong_item` or `short_quantity` |
| `photo_media_ids` | customer photos (new media kind `dispute_photo`, authenticated, camera only) |
| `customer_note` | |
| `replies` | JSONB per party: `{agent_id, role: shopper\|rider, text, at}` |
| `reply_due_at`, `decide_due_at` | |
| `evidence` | JSONB, built at creation (below) |
| `status` | `open` → `upheld` \| `partial` \| `rejected`; `escalated` is a flag, not a status |
| `fault` | `shopping_agent` \| `rider` \| `none`, plus `fault_cause` (`handling`, `selection`, `trader`, `produce`) |
| `refund_kobo`, `refund_to` (`source` \| `credit`) | |
| `decided_by`, `decided_at`, `note_to_customer` | |

**At the gate (before the PIN).**
- On `/o/{token}` in `arrived`, next to the PIN card: **Report a problem**. It opens customer-report: choose items, a reason per item, a camera photo, an optional note.
- Submitting runs the existing `dispute` edge (arrived → disputed). The agent's screen says "The customer reported a problem. You can leave; Runns decides." The PIN is no longer needed.
- Ops resolve the dispute; the decision runs `resolve` (disputed → completed) with the completion journals, then the refund (§3.10). The order then settles as usual.

**No reports after delivery (founder, 11 Dec 2026).** The customer checks the items at the gate; giving the PIN accepts them. Runns doesn't sell goods, so a problem found later (an item going bad) isn't Runns's responsibility, until there are registered sellers who can replace bad items. The PIN card says so ("Once you give the PIN, the items are yours"). `disputes.window_hours` is removed. One dispute per order.

**Rules (checked by the API, shown as the admin "rule check"):**
- The reasons are only the three above. Items bought within the customer's limit can't be disputed for preference; the board's footnote says so.
- A refund is ≤ what that item cost (`order_purchases.price_kobo`). The customer page shows "You can get back up to ₦X".
- Skipped items (never bought) can't be disputed; their money came back as change.
- A camera photo is required (`getUserMedia`, no file picker).

**Replies.** The shopping agent, and the rider if the bags changed hands, get `disputes.reply_minutes` (10) to send their side (agent-dispute board: both photos, the customer's words, how it can end). Notices go by push, then SMS fallback (4A notifier, kind `dispute_opened`). A reply is optional; the review doesn't wait past the deadline.

**Evidence pack** (built at creation, shown to admin):
- each disputed item's in-market photo with time, GPS (inside or outside the area), price, and the tranche it was paid from;
- the hand-off time and both agents (if split);
- delivery time and the customer's photo time;
- a chat excerpt (the last 20 messages that mention the item, masked);
- the customer's dispute history, and each agent's upheld disputes in 30 days.

**Admin** (`/admin/disputes`, board `disputes`; the sidebar item is enabled):
- A queue of open disputes with time left against `disputes.sla_minutes` (30), counted only inside `disputes.hours` ("07:00-19:00", Lagos). Outside hours the customer sees "We'll look at this from 7 am".
- The detail shows both photos, both sides, the evidence, the rule check, and the decision form: **Uphold** (refund = item cost), **Partial** (an amount ≤ cost), **Reject**; a fault; a note to the customer (on their order page, and by SMS if unread). **Escalate to owner** flags it and alerts owners; an escalated dispute can be decided by an owner only.
- Roles: owner and ops decide; finance and support view. Every action is audited (`audit_log`) and writes an `order_events` row.
- Board fault buttons map as: Rider handling → `rider`/`handling`; Agent selection → `shopping_agent`/`selection`; Trader → `none`/`trader`; No fault → `none`/`produce`.

**Penalties.**
- Only at fault: an `agent_events` row (`strike`, the dispute). With `disputes.suspend_after` = `{count: 3, days: 30}` upheld or partial at-fault disputes, the agent is suspended automatically (event, audit, SMS). Ops can lift it (existing unsuspend, audited).
- Customers: the admin view shows the dispute rate. With `disputes.customer_card_only_after` = `{count: 3, days: 90}` rejected disputes, `customers.payment_restriction = card_only`: the DVA (WhatsApp transfer) isn't offered to them, only the card link. Web customers already pay by card, so this only bites on WhatsApp.

### 3.10 Part C · Dispute money

**No payout hold (founder, 11 Dec 2026).** Nothing is held from an agent's payout while a dispute is open, and no admin action takes money from an agent's wallet or trust reserve.

**Who pays (founder, 11 Dec 2026).** Runns refunds only an agent's mistake (fault `shopping_agent` or `rider`, and that agent was on the order). With no fault (trader, produce) the only outcome is Reject: Runns doesn't sell the goods. The decision completes the order first, so the agents are paid for it in full.

**Refund and the agent's debt.**

| Step | Journal |
| --- | --- |
| Decision (upheld or partial, amount R) | `dispute_refund:{dispute}`: Dr dispute_losses R, Cr refunds_payable R (then the Phase 3 refund send). If the customer chose credit: Dr dispute_losses R, Cr customer_credit:{customer} R, with no transfer |
| The at-fault agent owes it | `dispute_debt:{dispute}`: Dr agent_debt:{agent} R, Cr dispute_losses R (`agent_debt` is a new asset account) |
| Each later order the agent completes | inside `complete:{order}`: Cr agent_wallet:{agent} (earnings − k), Cr agent_debt:{agent} k, with k = min(owed, earnings × `disputes.recovery_share_bp` (5,000) / 10,000). Money already in the wallet is never debited |
| The guarantor pays | `dispute_recover_guarantor:{dispute}:{n}`: Dr paystack_balance, Cr agent_debt:{agent} (owner or finance, audited, at most what's owed) |
| Suspended while owing | a critical `dispute_guarantor` alert: they earn nothing more to cover it |

- The agent's wallet shows "You owe Runns ₦X" and the share kept from each order.
- Finance shows what agents owe and what Runns carries in `dispute_losses` (zero unless written off).
- **Refund route:** back the way the customer paid (Phase 3 `refunds.create` with a `funds_account` parameter added, default unchanged), or Runns credit if they chose it on customer-report-sent ("Or keep it as Runns credit", needs `refunds.credit_enabled`; otherwise only the bank option shows).
- Customer copy never says "escrow" ("Your money is held safe until you give your PIN").
- **Reconciliation** checks that every decided dispute's journals balance, and reports `dispute_losses` (open recoveries and written-off total) in Finance. Every journal goes through `Ledger.post` (balanced, idempotent).

### 3.11 Part D · WhatsApp agent mode (test number, `features.agent_whatsapp_mode`)

- **Opt-in.** Agent profile, "How you take orders": **App** or **WhatsApp**, with "Each Runns reply costs you ₦{whatsapp.agent_reply_cost_kobo}, taken from your payout" and "WhatsApp agents can reach T1 at most". Switching (`PATCH /v1/agent/profile {channel}`) is refused while the agent has an open order. Hidden while the flag is off.
- **Routing.** In `wa.process_event`, before the customer path: if the flag is on and the sender's phone matches an active agent with `channel = whatsapp`, the message goes to `agents/wa_mode.py`, never to the customer conversation. A WhatsApp-mode agent who wants to order as a customer uses the web.
- **One rule set.** `wa_mode.py` is a thin adapter: it parses each message into a call on `agents/work.py`, `dispatch/offers.py` and the new leg functions, and renders the result through `ChannelAdapter` (rule 7). No business rule lives in it.
- **Offer.** An interactive message (Accept / Skip) inside the agent's 24-hour window; if the window is closed, the utility template `agent_new_job` (draft below; the founder submits it). Same 90 s timer.
- **Proof code.** On accept, a random 3-digit `orders.proof_code` (per order) is sent: "It's yours. Today's proof code is 739. Write it on a card…".
- **M1.** A location pin inside the shopping area + a selfie showing the code card, within `whatsapp.m1_window_minutes` (10) of each other. The code is read from the photo by the existing image `ParserProvider` (vision). Clear match → M1 passes, tranche 1. Unclear → ops review queue (`/admin/live` gets a "Photos to check" list); the agent is told "Checking your photo".
- **Items.** A photo with the caption "item price" (e.g. "pepper 1500"), parsed by the Phase 2 rules-first parser against the order's items. The photo is downloaded by the backend and uploaded through `MediaStore` (authenticated). A photo whose code isn't today's, or is unreadable, is saved but doesn't count towards M2 until ops accept it. An unmatched caption gets one reply listing the items left.
- **Consolidated replies.** Photos within `whatsapp.ack_batch_seconds` (60) get one acknowledgement ("✓ 2 items saved… 4 to go"), and one notice per tranche. Every Runns reply is a `wa_messages` row with `billed_to = agent`, `order_id`, and the cost.
- **Billing.** The payout line's `messages_kobo` (already in the journal, zero until now) = the agent's replies since their last payout × `whatsapp.agent_reply_cost_kobo` (default 1,400); Cr platform_revenue. The wallet itemises it ("WhatsApp replies · 8 × ₦14"). A test asserts a full order stays ≤ `whatsapp.agent_replies_target` (8) replies.
- **"rider".** The bot sends a location request message; the backend runs the same split and rider search (§3.3–3.5) and replies once the rider accepts, with the rider, the meeting point, the hand-off code and a live-map link `/h/{token}` (a public page showing the rider until the hand-off, then expiring).
- **Delivery.** The agent sends the customer's 4-digit PIN; the same `complete` call with the same lock rules.
- **T1 cap.** `escrow.effective_tier` already caps WhatsApp agents at T1; a test covers dispatch and tranches.
- **Sign-in** stays the SMS code.
- **Test setup.** The production API uses Meta's test number (`WA_*` env on Render). The test number can only message up to 5 verified recipients, so the customer bot is reachable only from those numbers.

**Template draft** (`agent_new_job`, utility, English): "New Runns order near {{1}}. You earn ₦{{2}} for {{3}} items. Reply ACCEPT within 90 seconds to take it." It has a quick-reply button "Accept".

### 3.12 Data model (migration `0014_legs_disputes`, with downgrade)

- `order_legs`: + the columns in §3.2.
- `dispatch_offers`: + `leg_id`; unique and partial indexes per leg (§3.4).
- `disputes` (§3.9), with a sequence for `DP-` codes.
- `orders`: + `proof_code` (3 digits, WhatsApp mode only).
- `order_purchases`: + `outside_area` boolean, `proof_status` (`ok` \| `review` \| `rejected`, WhatsApp photos).
- `customers`: + `payment_restriction` (null \| `card_only`).
- `agent_kyc`: + `face_confirmed_by/at` (0.4).
- Ledger: account prefix `dispute_losses` (expense, no owner). No table change.
- Media kinds: + `dispute_photo` (private).

### 3.13 API

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| POST | `/v1/agent/orders/{id}/handoff-request` | shopping agent | Hand off to a rider (split after Done shopping) |
| GET / PUT | `/v1/agent/orders/{id}/meeting-point` | shopping agent | Suggest or change the meeting point |
| GET | `/v1/agent/orders/{id}/rider` | shopping agent | Rider found, position until the hand-off |
| POST | `/v1/agent/orders/{id}/rider/next` | shopping agent | Choose another rider |
| POST | `/v1/agent/orders/{id}/pickup` `{code}` | rider | Hand-off code |
| POST | `/v1/agent/orders/{id}/pickup-issue` | rider | Damaged or missing bags |
| POST | `/v1/agent/orders/{id}/outside-area` `{item_id}` | shopping agent | Decision 3 notice |
| GET / POST | `/v1/agent/disputes/{id}` · `/reply` | involved agent | agent-dispute |
| POST | `/v1/orders/by-token/{token}/disputes` (+ `/media`) | customer | Report a problem |
| GET | `/v1/orders/by-token/{token}/disputes/current` | customer | customer-report-sent |
| PATCH | `/v1/orders/by-token/{token}/disputes/{id}` `{refund_to}` | customer | Bank or credit |
| GET | `/v1/admin/disputes?status=&cursor=` · `/{id}` | admin | Queue, detail |
| POST | `/v1/admin/disputes/{id}/decide` · `/escalate` | owner, ops (escalated: owner) | Audited |
| POST | `/v1/admin/orders/{id}/legs/{leg}/reoffer` · `/unlock-handoff` · `/assign-to-shopper` | owner, ops | Audited |
| POST | `/v1/admin/orders/{id}/purchases/{p}/proof` `{ok}` | owner, ops | WhatsApp photo review |
| POST | `/v1/admin/agents/{id}/face-confirmed` | owner, ops | 0.4 |
| GET | `/h/{token}` (web) · `/v1/public/handoff/{token}` | anyone with the link | Live map until the hand-off |

Tracking (`/v1/orders/by-token/{token}/tracking`) gains `custodian` (role, name, vehicle, shopped_by), `can_report` and `report_until`. Errors are problem+json; lists use cursor pagination; OpenAPI and web types are regenerated.

### 3.14 Screens

| Board | Route | Notes and gaps |
| --- | --- | --- |
| agent-find-rider | `/agent/orders/[id]` (hand-off stage) | Map from §3.6 |
| rider-offer | `/agent` offer overlay (delivery variant) | |
| rider-pickup, rider-trip | `/agent/orders/[id]` (pick-up and delivery stages) | rider-trip's header says "Runns agent · Deliver" |
| customer-tracking-rider | `/o/[token]` | |
| customer-report, customer-report-sent | `/o/[token]/report` and a card on `/o/[token]` | The board's "2 mudu" shows the order's own units (Uyo: cups and buckets) |
| agent-dispute | `/agent/disputes/[id]` and a banner on home | |
| disputes (admin) | `/admin/disputes` | Fault buttons mapped in §3.9 |
| whatsapp-agent | WhatsApp | The live-map link is `/h/{token}` |
| agent-buy-item, agent-join-bank, agent-checking, agent-cant-deliver, agent-pin-locked, customer-location | existing routes | Part A |

Everything is at 390×844 first, in the existing components.

### 3.15 Configuration

New settings (seeded):
- **Dispatch and riders:** `dispatch.split_walker_radius_m` 1500, `dispatch.rider_offer_seconds` 90, `handoff.code_max_tries` 5, `trip.moving_seconds` 10, `trip.still_seconds` 30.
- **Fees:** `fees.delivery_leg_share_bp` `{"bicycle": 10000, "motorbike": 10000, "walker": 10000}`.
- **Disputes:** `disputes.recovery_share_bp` 5,000, `disputes.reply_minutes` 10, `disputes.sla_minutes` 30, `disputes.hours` "07:00-19:00", `disputes.suspend_after` `{"count": 3, "days": 30}`, `disputes.customer_card_only_after` `{"count": 3, "days": 90}`.
- **WhatsApp:** `whatsapp.agent_reply_cost_kobo` 1400, `whatsapp.agent_replies_target` 8, `whatsapp.ack_batch_seconds` 60, `whatsapp.m1_window_minutes` 10.
- **Coverage and support:** `coverage.cities` (Part A), `support.phone_display`.
- **Flags, all false:** `features.order_split_legs`, `features.disputes`, `features.agent_whatsapp_mode`.

Env: none new for the API. The web gets `NEXT_PUBLIC_COMPANY_LEGAL_NAME` = "Kopkad Technology Systems Ltd". For the test number, the existing `WA_*` variables are set on Render.

### 3.16 WhatsApp messages

| Message | Category | Billed to | Per order |
| --- | --- | --- | --- |
| Agent offer (interactive) or `agent_new_job` (template) | service / utility | agent | 1 |
| Accept + proof code, M1 result + tranche, item acks (batched), tranche notices, rider found, delivered | service | agent | about 7 (target ≤ 8 in total) |

Customer messages per order: unchanged (web customers get push and SMS; the WhatsApp customer budget stays 6, and disputes add no customer WhatsApp message).

### 3.17 Part E · Runs not tied to a market (addendum, approved by the founder 10 Dec 2026)

**Why.** An order is matched to a market today: the chosen agent's nearest market becomes the order's shopping area, and item prices, the delivery fee, matching and the rider meeting point all follow it. The founder's decision: the agent buys anywhere that meets the list and the budget, unless the customer names a place. Check-in only confirms the agent is out doing the run. Courier runs are coming, and they have no market at all.

**Already built on this branch.**
- Agents buy anywhere, with nothing to tap: the "Buy outside the area" button, its endpoint and `order_purchases.outside_area` are gone (`c21bdf3`).
- M1 check-in releases money on the live selfie alone, and the location is recorded (`f67f651`). E5 adds the classification.

**E1 · Buy from (optional).**
- The customer may name a place to buy from: a market, a shop, or a pin with a label.
- Web: an optional "Buy from a specific place?" row on the list step, using the existing place search.
- Stored in the intake as `buy_from {label, lat, lng, place_id?}` (`MarketIntakeV1` gains an optional field; old orders read unchanged).
- Shown to the agent on the offer and order screens as "Customer wants it from {label}".
- WhatsApp: out of scope for 4B (it needs the parser and adds a prompt); the handoff flags it.
- Later, a courier's pickup point uses the same field.

**E2 · Prices.**
- No place named: each item is priced at the city-wide median of the price index (every active market in the city).
- A named place that is a known market: that market's prices, as today.
- Any other named place: the city-wide median.
- The order no longer gets `market_id` or a shopping area. The columns stay, filled only on old orders.

**E3 · Delivery fee: flat per zone.**
- No place named: the delivery fee is one flat amount per vehicle for the customer's zone. A new rule kind `{"kind": "flat", "amount_kobo"}` goes under the existing `delivery_fee.{vehicle}` codes, per zone.
- Defaults for Uyo (one zone today; ops can split it later): motorbike ₦2,000, bicycle ₦1,500, walker ₦1,000. These are today's 2–4 km bands.
- A named place: the existing distance bands, from that place to the customer. The distance limits in `market.vehicle_rules` (bicycle ≤ 10 km) apply only to this case. With no place named, only the weight limits apply.
- **Risk:** a flat fee underpays agents on long trips across Uyo and overcharges short ones. The 15% commission keeps Runns' margin unchanged. Splitting Uyo into smaller zones is the lever.

**E4 · Matching: distance limits by vehicle (founder, 10 Dec 2026).**
Orders stay around the delivery, closest agents first. The score is distance, then rating, then completed orders, as today.
- **Distance:** road distance from the agent to the delivery spot. With a named place, it runs agent → named place → delivery.
- **Motorbike:** anywhere in the city. The agent must be inside the delivery's zone (Uyo today), so another town such as Ikot Ekpene is never offered.
- **Bicycle:** up to 10 km.
- **Walker:** up to 5 km normally (walkers can pay their way by keke or bus).
  - **The 5–10 km stretch:** a walker between 5 and 10 km is used only when no bicycle or motorbike agent is free within its own limit of the delivery, and no walker within 5 km is free.
  - **Never beyond 10 km.**
  - **The customer agrees first:** before the order is confirmed, the customer sees "The nearest free agent is {x} km away on foot, so delivery takes longer (about {eta} min). Use this agent?"
    - Yes records `agent_preference.far_ok` and an order event `far_agent_agreed`.
    - No keeps the existing "no agent near you" options (Book ahead, leave a number).
    - WhatsApp: the same question as one message with Yes / No buttons, sent only in this case.
- **Vehicle options at the quote:** the walker option is offered when a walker is free within 5 km. It's also offered within 10 km, behind the question above, when no bicycle or motorbike is free.
- **Dispatch after payment:** offers follow the same limits. A walker in the stretch is offered only when the customer agreed.
- **Settings:**
  - `agents.max_km` becomes `{"walker": 5, "bicycle": 10, "motorbike": null}` (null: anywhere in the zone);
  - `agents.walker_stretch_km` 10.
- **ETA:** the agent's trip (via the named place, if any) plus `eta.shopping_minutes_base` (20).
- **No re-quote:** choosing an agent no longer re-quotes the order (the fee doesn't depend on the agent).

**E5 · Check-in: GPS kept and redesigned (founder, 10 Dec 2026).**
- **The selfie releases the first money,** wherever the agent shops: a market, a shop or any place where goods are bought.
- **GPS decides only on distance.** Check-in is refused, and no money goes out, when the agent is farther from the delivery spot than the vehicle's limit plus `checkin.slack_km` (2, so a market or shop just outside still works). The refusal says: "You're too far from this order ({x} km). Shop near the customer."
  - walker 7 km, or 12 km when the customer agreed to the stretch;
  - bicycle 12 km;
  - motorbike: outside the delivery's zone.
- **Accuracy:** rough GPS is accepted; it is recorded as `gps_rough`.
- **Labels, saved and never a gate:** each check-in is labelled as one of:
  - `market`: inside a known market;
  - `named_place`: within `checkin.place_radius_m` (300) of the customer's named place;
  - `known_place`: near a place in the places directory (a shop, a landmark);
  - `elsewhere`: none of these.
- **Where the labels show:** with the distance, on the admin order page and in the dispute evidence pack.
- **A named place with the agent elsewhere** (but inside the distance limit):
  - the money still goes out;
  - the agent sees "The customer asked for {label}";
  - the customer's chat gets a notice;
  - an order flag `away_from_named_place` goes to ops review.
- **Purchases get the same label:** `place_kind` already holds `market` or `shop`, and gains `named_place` and `elsewhere`. Purchases are never gated.

**E6 · Splits and riders.**
- A walker can shop a bicycle or motorbike order when one is within `dispatch.split_walker_radius_m` of the named place, or of the customer when no place is named.
- The meeting point is suggested from the shopper's position when they tap Done shopping (nearest landmark), not the market.

**E7 · Data and config.**
- No new columns: `buy_from` lives in the order's intake JSON.
- Settings:
  - `agents.max_km` becomes `{"walker": 5, "bicycle": 10, "motorbike": null}`, measured agent → (named place →) delivery;
  - new: `agents.walker_stretch_km` 10, `checkin.slack_km` 2, `checkin.place_radius_m` 300. New fee rule kind `flat`; Uyo's `delivery_fee.*` rules become flat (new version, so old quotes keep theirs).

**E8 · Tests.**
- Quote:
  - with no place: flat fee and city-wide prices;
  - with a known market: that market's prices and the distance bands;
  - with another named place: city-wide prices and the distance bands.
- Matching:
  - agents inside the catchment are offered;
  - a walker within 5 km;
  - a walker at 5–10 km only when no bicycle or motorbike is free, and after the customer agrees;
  - never a walker beyond 10 km;
  - a bicycle up to 10 km;
  - a motorbike anywhere in the zone, never another town.
- Check-in:
  - too far for the vehicle (walker 7 km, or 12 km with the customer's OK; bicycle 12 km; motorbike outside the zone): refused, no money;
  - labels `market`, `named_place`, `known_place` and `elsewhere` are saved;
  - away from a named place: the money still goes out, and the flag and notices are raised.
- The unit-economics test covers the flat fee and the named-place bands, on both collection channels (₦200 ± ₦10, never below ₦190).
- The split test runs with no place named.

## 4. Acceptance criteria

- [ ] Part 0: the findings from the staging run are fixed with tests; the 4A run passes steps 3–8 in staging.
- [ ] Part A: the four decisions; Kopkad Technology Systems Ltd everywhere with a grep test; brand copy says Nigeria and coverage comes from `coverage.cities`; the buy-item, join, checking, can't-deliver and PIN-locked boards match; the KYC purge deletes Cloudinary assets.
- [ ] Legs: an unsplit order behaves as 4A; migration up and down keeps 4A orders intact.
- [ ] Split: bicycle or motorbike with none free and a walker near → shopping-only offer; Done shopping → rider offers (90 s, next rider); after 5, an alert and no refund.
- [ ] Hand-off: the code locks after 5 tries; the right code moves custody (tracking shows the rider, Call rider); the foot agent can't see the rider afterwards.
- [ ] Fees: split posting (shop leg and deliver leg, each less commission); the worst-case split order is ≥ ₦190 on both channels.
- [ ] Disputes: gate-only and reason rules; refund ≤ cost; no refund without an at-fault agent; no hold, wallet and reserve untouched; the debt kept from the next order's earnings; guarantor payment; each outcome × fault with the ledger balanced; suspension after 3 with the guarantor alert while owing; card-only after 3 rejected.
- [ ] WhatsApp mode: proof-code parsing; replies counted and charged in the payout; T1 cap; offer to M2 on the test number.
- [ ] E2E at 390×844 (mocked API): walker → hand-off → rider → PIN; customer reports at the gate; agent replies; admin upholds.
- [ ] Staging: the §1 run and the WhatsApp test-number run.
- [ ] OpenAPI and types, CHANGELOG, PHASES.md, `check:copy` (no "escrow"), module docs, handoff.

## 5. Test plan

Tests go in the existing files where the area exists, and in new files only for new modules (CLAUDE.md global rule):
- `test_dispatch.py`: split decisions, rider offers, timeouts, re-offer.
- `test_agent_work.py`: hand-off code, custody, pick-up issue, outside-area purchase (decision 3).
- `test_money.py`: fee split posting.
- `test_pricing.py`: split worst case.
- `test_agent_onboarding.py`: face check, purge with media delete.
- `test_health_and_errors.py`: production refuses localhost and a missing `WEB_PUBLIC_URL`.
- `test_zz_migrations.py`: 0014 up and down with 4A orders.
- **New:** `test_disputes.py` (the disputes module), `test_agent_whatsapp.py` (the `wa_mode` adapter, with the fake channel and the fake vision parser), `test_admin_settings.py` (the Settings screen API).
- **Web:** vitest for the code input and the report form reducer; Playwright e2e as in §4; the grep test for the company name.
- **Manual (staging):** the §1 run, and the WhatsApp test number run (founder checklist).

## 6. Risks and open questions (default if nobody answers)

1. **Dispute refund source** (§3.10). Default: always through `dispute_losses`, then recovery; the at-gate completion journal posts first. It ends where the prompt intends, without shorting fees.
2. **Delivery share for riders.** Default: 100% of the delivery fee to the rider (bicycle and motorbike).
3. **"Hand off to a rider" on a walker order:** which vehicle, and what fee? Default: bicycle first, then motorbike, paid the walker order's delivery fee (cheaper than a rider's own band). If riders decline these, ops let the walker deliver.
4. **Pricing bicycle and motorbike for 2 earners** adds about ₦10 to their service fee. Default: do it (rule 17's worst case).
5. **Reading the proof code from photos** uses the vision `ParserProvider` (an AI cost per photo, WhatsApp mode only). Default: count it in `pricing.ai_cost_kobo` for WhatsApp-agent orders; ops review the unclear ones.
6. **Testing WhatsApp on the production API** with the test number makes the customer bot reachable by up to 5 allowlisted numbers. Default: accept (no real customers can reach it).
7. **Order status while waiting for a rider** stays `shopping` (no new state). The customer sees "Finding a rider for your bags". Default: as described.
8. **Disputes about an at-gate partial PIN** ("complete the unaffected items"): the whole order resolves together at the decision, and the agent may leave once it's reported. Default: as described (no per-item completion).

## 7. Founder checklist

1. **Today (9 Dec), 07:00–17:00:** finish the 4A run (steps 3–8, §3.0).
2. **Staging agents for 4B:** one walker near Itam and one motorbike rider (a second phone or person), both approved.
3. **WhatsApp test number:**
   - In the Meta app, add the test number and verify up to 5 recipient phones (the test agent's included).
   - Put the five `WA_*` values on Render (a system-user token, not the 24-hour one).
   - Set the webhook to `https://runns.onrender.com/v1/webhooks/whatsapp`.
4. **Submit the `agent_new_job` template** (§3.11) in Meta Business Manager.
5. **Vercel:** set `NEXT_PUBLIC_COMPANY_LEGAL_NAME=Kopkad Technology Systems Ltd`.
6. **Market gates:** add the gates of Itam and Akpan Andem as landmarks in admin Places ("Itam Gate B"), so the meeting point has names.
7. **Flags for the staging runs** (the admin Settings screen, 0.1): `features.order_split_legs`, `features.disputes`, `features.agent_whatsapp_mode`. Switch them off afterwards if you prefer.

## 8. Estimate and order of work

Large: about the size of 4A. Small commits on one branch:
1. Part 0 fixes (admin Settings screen, start checks, entrypoint settings seed, admin face check, online accuracy, float top-up, same-day gate in test mode).
2. Part A (copy, decisions, boards, purge).
3. Migration 0014, legs and the split; rider offers; hand-off code; Trip mode; tracking; Live orders.
4. Fee split and the pricing change.
5. Disputes: API, money, admin, customer and agent screens.
6. WhatsApp agent mode.
7. E2E, OpenAPI and types, CHANGELOG, PHASES.md, handoff; staging runs.
