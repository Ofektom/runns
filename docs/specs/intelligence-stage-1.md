# Intelligence stage 1 spec · Assisted ordering

Status: Draft — awaiting founder approval  
Phase prompt: 2026-12-11 (`prompts/intelligence-stage-1.md`)  
Branch: draft only; no branch created  
Inputs: `CLAUDE.md`; `docs/README.md`; `docs/PHASES.md`; `docs/system-design.md` §§3, 4, 11; AI-stage wireframes; Phase 2, Phase 2.1, Phase 4A/4B and AI-provider specs/handoffs.

## 1. Goal

Deliver the assisted-ordering customer flow, explicit standing rules with an auditable timeline, and optional agent photo/voice assistance. The existing ordering flow remains available throughout rollout. The new flow is safe when its rollout switch and all AI feature flags are off; models never make an unbounded approval, change a customer list, or take a money action.

## 2. Scope

### In scope

- One customer list box for text, list photo, voice and repeat order; one editable ready card with estimates, budget, default place/time and the chosen agent with Change.
- Customer rules for overage limits, substitutions and missing items; contextual rule questions, rules page, master switch and timeline Change.
- Agent photo check (item identity, freshness and plausible quantity only), voice item entry with explicit agent confirmation, and a complete shopping list grouped by usual purchase place.
- AI usage and cost accounting, individual settings/feature flags, fallbacks and manual behavior when disabled.
- An admin Settings rollout control that leaves the new flow off in production by default, supports a founder-only pilot, and can enable it for everyone without a deploy.
- Migrations, API/OpenAPI and web types as needed, tests, changelog and handoff.

### Out of scope

- Stage 2 learning features, recommendations based on other customers, price-index generation from real purchases, investment content, or personal financial advice.
- Changes to the ledger, payment providers, order state machine, escrow/tranche rules, matching eligibility or agent payout behavior.
- New paid AI providers, customer accounts, general-purpose chatbot behavior, or changing wireframes/system-design inputs.
- Deploying or enabling production features. Launch requires a separate founder decision after evidence is recorded.

## 3. Design

### Existing patterns and constraints

- Customer ordering currently spans `/order`, `/order/items`, `/order/location`, `/order/agent`, `/order/confirm`; the public API and quote/order lifecycle live in `backend/app/orders/router.py` and `OrderService`. Preserve the existing draft/order cookies, customer verification, quote expiry and payment behavior. Implementing the one-box/ready-card flow must not bypass those APIs or the order state machine.
- `ParserProvider` and `SpeechProvider` already have rules-first parsing and a Groq → Cloudflare → optional Gemini chain. `/v1/public/config` currently exposes parser/speech availability and selected feature flags. AI cost is recorded in `ai_usage`; list attribution is recorded in `list_parses`. Settings are seeded in `catalog/seed_data.py` and edited through the existing admin settings API.
- Agent purchase recording requires a private item photo, records `OrderPurchase`, and enforces approvals and M2 proof. Keep those requirements. `OrderPurchase.market_id` and `OrderItem.price_index_item_id` provide possible data for list grouping; show the ordinary complete list if there is not enough history.
- Existing automatic purchase tolerance is a deterministic global setting (`approvals.auto_tolerance_*`), not a customer rule. Customer rules must be evaluated separately and take precedence only when the master switch and that customer's applicable rule are enabled; do not silently broaden the global tolerance.
- There is currently no `customer_rules` or `decision_log` model/table. The spec therefore proposes these as the canonical persistence for customer rules and recommendations/outcomes; it does not assume an existing implementation.
- Worktree at drafting time is on `fix/offer-deliver-to`, with unrelated, pre-existing edits in dispatch and agent-offer files. This spec does not depend on, replace or authorize changes to those edits. Implementation should be based on the approved phase branch after the current work is resolved.

### Data model changes

Migration proposal; exact columns, indexes and retention to be confirmed in implementation review:

- `customer_rules`: customer owner, rule kind and scope (all items or a catalog item/category), rule value, active state, source question, created/updated timestamps. Retain removed/replaced versions for audit; never store the rule only in a client cookie or model prompt.
- Customer-level preference for automatic decisions, defaulting off for this stage; turning it off preserves individual rules but makes every approval ask again.
- A 30-day suppression record keyed to customer and rule/question kind, with expiry and idempotent upsert semantics.
- `decision_log`: one canonical record for a rule-based decision or AI recommendation and its outcome, with customer/order/item references where available, rule/provider reference, decision kind, bounded evidence/result, timestamp and actor. Avoid copying full media, raw voice or unnecessary PII into this audit row. Rule decisions must be reconstructible and cite the exact rule version used.
- Do not add a separate purchase or approval ledger. Existing `OrderApproval`, `OrderPurchase`, `order_events`, `ai_usage` and `list_parses` remain authoritative for their existing domains; link decision-log records to them where applicable.
- If an order/parse is created before customer verification, do not attach durable customer rules until the verified `customer_id` is known. Repeat orders and rules must be scoped to that customer, never to an unverified phone or shared browser.

### API

Reuse existing order, parse, quote and agent-order APIs where possible. Exact routes and request/response shapes are implementation details to settle in the approved design; any new public shape must be documented in OpenAPI and generated web types.

| Surface | Purpose |
| --- | --- |
| Existing public config | Expose readiness/availability for the one-box inputs and new feature flags without secrets. Missing settings must not silently enable a feature. |
| Existing order/parse/quote endpoints | Accept the unified list input, return parsed rows and the editable ready-card data, and proceed through existing draft, quote and payment flow. Preserve RFC 9457 errors. |
| Customer rule endpoints (proposed) | List/add/remove rules, update the master switch, submit a contextual answer or “Not now”, and repeat a prior order only for the verified customer. Enforce ownership on every operation. |
| Existing order timeline/customer view | Return rule decision labels and a Change action tied to the exact rule decision; Change re-asks that rule and never edits a settled money action retroactively. |
| Agent order/purchase endpoints (proposed additions) | Request optional photo assessment and transcribe/resolve an item voice entry. Saving remains an explicit agent action through the existing purchase flow. |
| Admin AI usage | Attribute new purposes/outcomes and costs through existing reporting; retain role checks and existing date-range behavior. |

### State machine / flows

- **Flow selection:** keep the existing customer flow intact and selectable. A database-backed admin Settings rollout control has `off`, `pilot`, and `all` modes, seeded to `off` in every environment. In `off`, new order starts use the existing flow. In `pilot`, only the founder's explicitly configured, verified customer identity sees the new flow; in `all`, all customers do. The mode and pilot identity are editable through admin Settings and take effect without a deploy. Missing or invalid setting values fail closed to `off`.
- **Customer:** when selected by the rollout control, list input → parse (rules first, AI only for unresolved lines and only when available) → editable ready card → current location/agent confirmation requirements → quote → existing OTP/payment. An unresolved row remains explicitly not priced and follows the current edit/spend-cap behavior. Repeat-order data is loaded only after customer identity is verified; empty history offers a fresh list.
- “Ready card” consolidates review and chosen-agent display; it does not mean payment is complete. Any edit or agent change requotes through `OrderService`; the existing same-day float gate, slot validation, quote version/expiry and payment window remain authoritative.
- Store the selected flow version on the draft/order so an admin changing rollout mode affects new starts, not an in-progress draft or a paid/active order. Turning rollout off must restore the old flow for new starts immediately, while already-started orders and links remain accessible and complete through the existing order services. Do not require a deploy or data migration to switch modes.
- **Rule question:** enqueue/show only after the manual decision has been sent to the agent or after delivery, never before payment on a first order or while an agent waits. One question at most per order. “Not now” suppresses that kind for 30 days. The question is optional and must not hold up an order or agent action.
- **Rule decision:** under the order row lock, evaluate the verified customer's active rule and master switch. If the action is strictly inside the rule, record the existing approval/skip action plus a decision-log reference to the rule version. Otherwise ask the customer through the existing approval flow. Rule removal, “Always ask me”, or master-off cannot retroactively rewrite an existing decision or ledger journal.
- **Agent photo:** keep uploaded media private and validated by the existing media path. The model may return only a structured item-match/freshness/quantity assessment. Uncertain, failed or unavailable results are “needs agent review”; they cannot be treated as a pass. Existing customer visibility and purchase proof behavior continues only after the agent's review.
- **Agent voice item:** transcribe and resolve using existing providers/catalog. Prefill heard text, matched item and amount for the agent to inspect; do not create or alter a purchase until explicit confirmation. On failure, return to manual entry without blocking the run.
- **Sorted list:** deterministic grouping from available purchase-place history. Do not invent a market/place association; where evidence is absent, mark the group as unknown or use the existing order and item position. Include every item and allow shopping anywhere.

### WhatsApp messages

Keep the existing six customer business-message budget per order and Meta content limits. Consolidate the list input and ready/quote messages where the current channel supports it; rule questions are post-action and optional. Tests must measure actual outbound business messages across the supported happy path and fallback paths. Agent-metered replies remain billed and counted under the existing agent-mode rules.

### Money and ledger impact

No new journals or balance changes. All prices and amounts remain integer kobo and come from customer/agent input or existing catalog/quote logic, never model output. Rule decisions may create or resolve the existing approval records only; purchases, tranche release, refund, payout and settlement remain behind their current services and invariants.

### Screens

Use the existing wireframes without editing them:

- Customer: `customer-ask`, `customer-ready`, `customer-rule-question`, `customer-rules`, `customer-timeline`.
- Agent: `agent-photo-check`, `agent-voice-item`, `agent-list-sorted`.
- Reference index: `docs/wireframes/README.md`.

The current app has separate ordering routes, so consolidate the visual flow without bypassing location or other required confirmations. Record any mismatch between the boards and existing safe behavior as a suggested design change, not an invented exception.

### Configuration

Use seeded `settings` entries and the existing admin setting controls. The rollout controls are:

- `features.intelligence_stage1_mode` — enum `off|pilot|all`, default `off`; editable from admin Settings and constrained to those values.
- `features.intelligence_stage1_pilot_customer_id` — nullable verified customer UUID used only in `pilot`; readable/writable only by authorized admins. Never expose it in public config.

The admin Settings UI must display the current mode, the pilot identity when set, and an immediate confirmation of the audience affected. Require a verified customer before saving `pilot`; reject a missing/invalid pilot identity rather than broadening to `all`. A kill-switch action sets `off`. These settings select the ordering UI only; individual AI and rules flags remain separate readiness controls.

Additional feature settings use the existing admin setting controls; boolean switches default false. Proposed names:

- `features.customer_rules` — contextual questions and rule-driven decisions; master preference is per customer and defaults off.
- `features.agent_photo_check` — off until founder approves a labeled photo set and measurable pass mark.
- `features.agent_voice_item` — off until founder approves a labeled voice set and measurable pass mark.
- `features.agent_sorted_list` — off until deterministic grouping and its fallback are accepted; no AI is needed.
- `features.intelligence_one_box` is not a separate switch: it follows the `off|pilot|all` rollout mode so the old and new customer flows cannot be partially mixed for new starts.
- Reuse `ai.order_target_kobo` (₦15), `ai.order_budget_kobo` (₦25), parser/speech readiness and speech thresholds. Add purpose-specific AI usage accounting as needed, not duplicate cost settings.

Feature flags are kill switches, not evidence that a feature passed. Turning a flag off must immediately restore the non-AI path; never delete rules or decision history on disable. The budget must be enforced across all model calls attributable to an order; after the ₦25 cap, skip remaining model calls and use manual handling. Pre-order parses need a stable parse key and later attribution so they cannot escape the cap merely because an order ID did not yet exist.

## 4. Acceptance criteria

- [ ] With rollout mode `off` (the production default), new starts use the existing flow unchanged. In `pilot`, only the configured verified founder customer receives the new flow. In `all`, all customers receive it. Changes take effect without a deploy; invalid or missing values fail closed.
- [ ] The existing flow remains available throughout the pilot and can be restored for new starts in seconds by setting mode to `off`. Existing drafts and orders started in the new flow remain accessible and finish safely after a switch change; no active order is restarted or discarded.
- [ ] Admin Settings clearly identifies the audience affected by `off`, `pilot` or `all`; pilot mode cannot be saved without a verified customer identity and cannot accidentally broaden to all users.
- [ ] When selected by rollout mode, the customer can enter a text/photo/voice/repeat list in one box and reach one editable ready card; the existing location, quote, OTP and payment protections remain intact.
- [ ] Unknown or unpriced lines are visible and editable; no silent item/unit/quantity/price guess or unit conversion.
- [ ] Repeat list access is verified-customer-only; a new customer or one with no previous order gets a clear empty-history path.
- [ ] Each active rule is explicit, timestamped and removable. Questions meet timing and suppression limits. The master switch off causes every approval to ask without deleting configured rules.
- [ ] For every automatic rule action, a deterministic test proves exact rule match, boundary behavior and the matching rule-version audit reference; all outside-rule cases ask.
- [ ] Customer timeline uses exactly “Approved by your rule · Change” / “Skipped by your rule · Change” for applicable actions; Change reopens the relevant question and does not reverse an already executed money action.
- [ ] Agent photo checks never return a price verdict or change the list. Any uncertain/error response requires agent review. Production enablement is blocked until the founder-approved dataset and pass mark are met.
- [ ] Agent voice entry fills a reviewable draft only; no purchase is recorded before agent confirmation. Production enablement is blocked until the founder-approved dataset and pass mark are met.
- [ ] Sorted and fallback lists contain every order item; unknown purchase-place evidence does not remove or falsely categorize an item.
- [ ] Existing Uyo parser golden set remains 100% correct-or-explicitly-unpriced with zero silent mismatches; provider privacy assertions remain green.
- [ ] Voice gate rejects non-English, confidence below 0.6, language confidence below 0.7 when provided, and duration above 120 seconds. Evaluate on the previously requested ~20 real-style Uyo English recordings only if the founder supplies/approves them; no claim of a passing accuracy score without a defined mark and labeled set.
- [ ] AI attempts, outcomes and costs appear in existing AI usage reporting. Per-order spend targets ₦15 and never exceeds the hard cap ₦25; no further model request is made at the cap.
- [ ] Every new flag defaults off; tests prove disabling restores the manual path. Photo-check and voice-item flags cannot be enabled in production without their approved pass evidence.
- [ ] Web and supported WhatsApp happy/fallback flows stay within six customer business messages; webhook and template limits continue to pass.
- [ ] Migration downgrade, OpenAPI/type generation, changelog, lint, strict typing and relevant CI checks pass. No changes are made to unrelated existing worktree edits.

## 5. Test plan

- **Unit:** rule evaluation for all kinds and scopes; exact boundary and precedence cases; master switch; removal and version history; suppression expiry; one question per order; idempotency; decision-log references; repeat-list owner/empty history; list completeness and deterministic sort fallback.
- **Parsing:** run `tests/parsing/golden/lists.yaml` (currently 43 lists; minimum 40) with the existing 100% expected-row match-or-explicitly-unpriced bar; preserve Pidgin/local words, typos, mixed item types, units, bullets and comma-separated lists; assert model input has no customer name or phone.
- **Voice:** existing gates and boundary tests at 0.6/0.7/120 seconds; fake-provider tests for errors, timeout, invalid response and manual fallback. The ~20-recording corpus/pass criterion is not considered present until supplied and approved.
- **Photo:** labeled evaluation harness with distinct wrong-item, freshness and plausible-quantity cases; report false-pass and false-warning rates separately. Use provider fakes in unit tests and no external network. Production pass test is parameterized by the founder-approved mark and dataset version.
- **Agent flow:** photo pending-review path; voice transcript → resolved draft → agent edits/confirms → existing purchase service; confirm that no purchase/tranche/M2 side effect occurs before confirmation; complete list under sorted and unsorted modes.
- **Integration:** Postgres migrations up/down; rule changes concurrent with an approval under row lock; verified customer ownership; normal and WhatsApp ordering through quote/payment; AI all-off, one-provider failure, rate-limit, timeout and invalid-output paths; AI budget crossing including pre-order parse attribution.
- **Web/e2e:** one-box → ready card → edit line/change agent → current location/checkout/payment; rule question timing and 30-day dismissal; rules page, switch and timeline Change; agent photo warning, voice review/confirm, sorted fallback. Use fakes and screenshots from the named wireframes.
- **Manual/staging:** after founder approval and keys, run only the features whose gates pass. Record dataset/version, measured marks, AI spend, outcomes, disabled features and rollback check in the handoff. No production switch-on is implied by staging success.

## 6. Risks and open questions

1. **Photo-check evaluation:** no labeled representative set or approved numerical mark is in the repository. Founder must approve the data collection/consent approach, set composition and acceptable false-pass/false-warning rates. Until then, `features.agent_photo_check=false`.
2. **Agent voice-item evaluation:** Phase 2 requested about 20 sample Uyo-accent recordings, but the inspected repository does not establish that the recordings exist or define an accuracy bar. Founder must supply/approve the set and define transcription/item/amount accuracy measures. Until then, `features.agent_voice_item=false`.
3. **Rule semantics:** approve how a customer rule interacts with the existing global automatic purchase tolerance and whether a customer-specific “Always ask me” suppresses only that rule or also the global tolerance. Safe default: customer master-off / matching “Always ask me” always asks; customer rules do not widen the global tolerance.
4. **WhatsApp ready card:** WhatsApp cannot display the web card. Confirm whether its equivalent should be a consolidated interactive summary using existing template/button limits or whether the card is web-only. Safe default: keep the current WhatsApp quote/payment flow and add supported rule behaviors only within the six-message budget.
5. **Customer identity and repeat order:** the web starts anonymously and associates a verified customer during the existing flow; WhatsApp identity is phone-based. Confirm when rule/repeat history becomes available to each channel. Safe default: do not expose history or persist rules until the existing verified customer identity is established.
6. **Rule timing on active orders:** confirm if post-action questions should be delivered through current customer order page/chat only or also WhatsApp. Safe default: use the existing channel adapter and only when it can be delivered without delaying agent work or violating message limits.
7. **Sorted list evidence:** confirm the minimum historical sample before grouping an item by its usual place. Safe default: group only with a deterministic majority from existing purchase records; otherwise show it under “Other items” and retain original order.
8. **Rollout:** off in production by default, then founder-only pilot, then all customers, with an immediate admin kill switch and the old flow retained. The `off|pilot|all` mode and verified pilot customer ID implement this requirement. AI features lacking an approved pass mark remain independently off even in `all` mode.

## 7. Estimate

Large, cross-cutting stage. Suggested sequence after approval: finalize decisions and schemas → migrations/services and deterministic rules → APIs/config and AI usage budget → customer web and supported WhatsApp → agent photo/voice/sorted flows → targeted tests and evaluation → docs/handoff. This draft does not authorize implementation or production enablement.
