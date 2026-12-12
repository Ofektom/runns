# Intelligence stage 1 prompt · Assisted ordering

Received 2026-12-11. Paste everything below the line into Claude Code in the Runns repository. This is the assisted-ordering stage in `docs/PHASES.md`, not Phase 1 of the foundation work.

---

Build Intelligence stage 1 · Assisted ordering, using the current repository as the source of truth for existing code and patterns.

## Work protocol

1. Read `CLAUDE.md`, `docs/README.md`, `docs/PHASES.md`, `docs/system-design.md` sections 3, 4 and 11, `docs/wireframes/README.md`, the relevant wireframes, and the Phase 2 and AI-provider specs/handoffs. Inspect the current code, migrations, tests, settings and feature-flag patterns before proposing changes.
2. Check the git branch and worktree first. Preserve existing uncommitted changes; do not overwrite, stage, or revert them. If they conflict with this work, stop and report the conflict.
3. This is spec-first. Write `docs/specs/intelligence-stage-1.md` from `docs/specs/_TEMPLATE.md`, including the exact test sets and launch gates below. Then stop for founder approval. Do not implement, create a branch, or change application code until the spec is approved.
4. Do not edit `docs/system-design.md` or `docs/wireframes/`; claude.ai owns those inputs. Record missing or conflicting design details as decisions needed or suggested design changes in the spec. Do not silently invent behavior.

## Goal and scope

Make returning and new customer ordering quicker and more dependable, while keeping all existing order, payment, money, privacy and channel guarantees. The customer flow should be one list box followed by one ready card. Add customer rules and their visible audit trail, plus optional agent photo checking, voice item entry and a sorted shopping list.

### Customer: one-box ask and ready card

- Replace the current multi-step intake with one ask box that accepts typed items, a list photo, a voice note, or “Same as last time”. Keep the existing web and WhatsApp channel behavior consistent where supported.
- Parse and resolve items using existing catalog aliases, local units, parser rules and the existing free-provider chain. Never invent an item, quantity, unit, price or unit conversion. Anything unresolved remains visibly not priced and must follow the existing edit/spend-cap path.
- After intake, show one ready card: editable items and estimates from the seeded price list, suggested budget, default delivery place and time, and the chosen agent with a short reason and a Change action. The customer can edit any line or change the agent before paying.
- Keep the existing location, same-day float gate, quote expiry, OTP/payment and order-state protections. “As soon as possible” is available only when current settings and available float permit it; otherwise offer the existing book-ahead option.
- Do not add a separate agent-selection step or make list-time estimates sound guaranteed. No price guidance to agents at the stall.

### Customer rules: questions, rules page, timeline and switch

- Implement standing instructions only as explicit customer choices: overage approval limits, allowed substitutions, and skip-versus-ask for missing items. Store the answer, source, and time using existing persistence patterns; the exact schema and migration belong in the approved spec.
- Ask one contextual, one-tap question only after the customer's manual decision has been sent to the agent or after delivery; never before payment on a first order or while an agent is waiting. At most one rule question per order. “Not now” suppresses that rule question for 30 days.
- Questions include “More about rules”. The rules page explains in plain language that Runns acts automatically only inside rules the customer set; lists each active rule with when it was set and Remove; offers Add a rule for unset rule kinds; and has the master switch “Turn off all automatic decisions”.
- When the master switch is off, every approval asks the customer. Do not silently change existing rules when the switch is toggled.
- An approval or skip made inside a rule is deterministic and auditable. The timeline says “Approved by your rule · Change” or “Skipped by your rule · Change”. Change reopens that rule's question; choosing “Always ask me” disables that rule. Decisions outside a rule still ask the customer.
- A model must never set or widen a rule, decide an approval outside a rule, or initiate a transfer, refund or payout. Persist each rule-driven action and its outcome in the existing/approved `decision_log` pattern. Do not create a second source of truth.

### Agent: photo check, voice item and sorted list

- Before an item photo is shown to the customer, the optional photo check may assess only whether it appears to be the listed item, freshness, and plausible quantity. It must not assess price or change the customer's list. A doubtful result returns to the agent for review/correction first; it is not shown as a confident pass.
- Add optional voice item entry: an agent can say an item and amount (for example “tomatoes two thousand”) and attach the item photo; the form fills the heard text, item and total for the agent to review and save. It must not save or change a purchase without the agent's confirmation.
- Group the agent's list by where items are usually bought, using existing purchase-place data if available. This is a convenience only: agents may buy anywhere, and the list must remain complete and editable.
- Preserve existing media validation, private-media handling, proof requirements, purchase recording, M2 and customer-approval flows. No model sees names, phone numbers, addresses, PINs, bank details or NIN data.
- When a feature is switched off or unavailable, its non-AI path remains usable: ordinary photo submission, manual item entry and the complete unsorted list. AI must never be required to complete an order.

## Test sets, pass marks and launch switches

Reuse the previously established sets and thresholds; do not weaken or silently replace them:

- **List parsing:** the existing Uyo golden set (`tests/parsing/golden/lists.yaml`, currently 43 lists; minimum 40). Pass only when 100% of expected rows are either correctly matched or explicitly flagged as not priced. Zero silent mismatches. Keep coverage for Pidgin/local names, typos, mixed item types, units, bullets and comma-separated lists. Preserve the test that provider input contains no customer name or phone number.
- **Voice:** retain the existing English-only gate: reject non-English, transcript confidence below `speech.min_confidence` (0.6), language confidence below `speech.min_language_confidence` (0.7) when the provider supplies it, and audio longer than `speech.max_seconds` (120). Use the existing plan's 20 real-style Uyo English recordings for accuracy evaluation where available. The repository does not define a numerical accuracy pass mark for the new agent voice-item flow: the spec must explicitly ask the founder to approve one before enabling it in production. Until then, its production switch stays off.
- **Photo check:** do not use synthetic-only examples to claim production readiness. Specify a labeled, representative photo set and measurable pass criteria in the spec, including wrong-item and freshness cases and the cost of false passes versus false warnings. The repository has no approved numeric pass mark for this new check: ask the founder to approve the set and mark before enabling it in production. Until then, its production switch stays off.
- **Rules:** exact deterministic tests for each rule kind, boundary values, precedence, no-rule behavior, opt-out, 30-day suppression, one-question-per-order, timeline copy, Change, removal and the master switch. Every outside-rule approval must ask; every inside-rule decision must cite the matching rule. No model is needed for rule evaluation.
- **End-to-end:** test the one-box → ready-card → edit/change → pay flow with fakes, plus the corresponding supported WhatsApp flow without exceeding the existing message budget (six customer business messages per order). Test repeat-list ownership and empty-history handling.
- **Cost and fallback:** record every provider attempt and cost through the existing AI usage path. Keep the ₦15/order target and ₦25/order hard cap in `ai.order_budget_kobo`; when the cap is reached, skip further AI calls and use the safe manual path. Test provider errors, rate limits, timeouts, invalid output, and all-providers-off behavior.
- **Per-feature production gating:** add or reuse explicit configuration flags for each new AI feature, following the repository's settings/seed/API conventions. Defaults must be off. A feature ships enabled only if its approved pass mark is met and the test evidence is recorded. Any feature below its mark, without a founder-approved mark, or without an available provider remains switched off; other passing features and all non-AI ordering continue to work. Do not treat “tests pass” as approval to enable a feature.

## Invariants and implementation boundaries

- Money is integer kobo. Prices always come from the catalog/price index; AI never generates prices.
- All balance changes remain balanced ledger journals. Order state changes remain exclusively through `orders.state_machine.transition()`.
- Preserve idempotency, webhook response-time/signature requirements, channel boundaries, privacy masking, private media access and the no-network-in-unit-tests rule.
- Use the existing provider interfaces and fallback chain from the approved AI-provider work. Do not add a paid provider, card requirement, new AI SDK or provider-specific business logic without founder approval.
- Keep user-facing copy free of “escrow”; customer-facing safety wording must follow `CLAUDE.md`.
- Add migrations with downgrades if needed; regenerate OpenAPI and web types for API changes; update focused tests and `docs/CHANGELOG.md`.

## Spec acceptance

The spec must map each requirement to affected backend/web surfaces, data changes, settings and flags, failure behavior, tests, and an observable acceptance criterion. It must include the approved existing test set/pass marks above and clearly mark the photo-check and agent voice-item launch marks as decisions needed, not guesses. Include rollback/disable behavior for every feature flag.

After writing the spec, report the path and the open decisions, then stop and wait for approval. Do not implement anything in this turn.
