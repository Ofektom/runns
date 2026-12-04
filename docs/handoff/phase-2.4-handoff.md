# Phase 2.4 handoff · Local market units and the Your list fixes

For: claude.ai (via the founder)
Status: Complete
PR: fix/local-units-your-list into dev · CI: see the PR
Spec: docs/specs/phase-2.4-local-units.md

## 1. What was built
Built at the founder's direct request after testing the customer app (no phase prompt).
- **Local units, per city, never converted.** An item can be sold in several units, each with its own
  prices (`item_units`); units are named in the city's words and markets carry a city. Lines are priced in
  the unit the customer wrote. Uyo's sample catalog now uses cups, custard buckets (what other cities call
  a paint bucket), half custard buckets, heaps and bundles; "mudu" is not a Uyo unit.
- **Your list screen:** How much field (keeps "2 mudu" when the item isn't sold that way here, and sends it
  to the agent with the item's text), a unit picker on quantity items, Change to swap an item for another
  kind (Garri, white → Garri, yellow), Add an item with how much, spend and a clear Add to list button that
  stays open for the next item, and Cancel on the agent-note sheet.

## 2. Acceptance criteria
- "garri 10 cups" is priced by the cup; "garri 2 custard" by the custard bucket: met (parser and quote tests).
- "rice 2 mudu" keeps "2 mudu", is not priced, needs a spend: met (parser, quote, web unit and e2e tests).
- No unit is converted into another: met (by design; tests check each unit's own price).
- Golden set: every line matched or flagged "not priced": met. Its lists now use Uyo's words; one "mudu"
  line stays as the not-sold-here case.

## 3. Deviations
- Migration is `0011_item_units`. The Phase 3 spec (awaiting approval) planned `0011_money_and_places`; it
  becomes `0012`.

## 4. Decisions needed
- Founder: the word Uyo buyers use for a ₦500 lot of leaves. The app says "bundle" (also understands "bunch").
- Founder: the real prices per unit at Itam and Akpan Andem (the sample prices for cups, heaps and half
  custard buckets are illustrative).

## 5. Suggested design changes
- `system-design.md` (price index): an item has several units per city, each priced on its own, never
  converted; markets belong to a city; the price CSV is one row per item and unit, with an optional city.
- Wireframe `customer-items`: add the How much field, the unit picker, Change on each item, the Add an item
  form (name, how much, spend up to, Add to list, Done) and Cancel on the note sheet.
- Leaves sell in ₦500 lots whose count floats (₦2,000 buys 4, sometimes 5): a future "about N bundles"
  hint could help, but only once seller prices are verified.

## 6. Known issues and tech debt
- No admin screen for units yet (Phase 5 price-index editing).
- Only Uyo has units. Items with no units in a city are not offered there.

## 7. Config, secrets and setup added
- Setting `catalog.default_city` = `uyo`.
- After deploying: run `seed` once (deploy/README.md) to move the sample catalog to the Uyo units.

## 8. Ready for the next phase
Yes. Phase 3 (money) is unaffected apart from renumbering its migration.
