# Phase 2.4 spec · Local market units and the Your list fixes

Status: Built (founder direction in chat, 2026-12-04; no claude.ai phase prompt)
Phase prompt: none. The founder asked for this directly after testing the customer app.

## 1. Goal
Customers in Uyo write their list in Uyo's market words (cups, custard buckets, heaps, bundles), and
every line is priced in the unit they wrote. Units are named per city and never converted. The Your
list screen keeps what the customer asked for and lets them edit, change and add items easily.

## 2. Scope
In scope:
- An item can be sold in several units, each priced on its own (`item_units`); units belong to a city;
  markets have a city.
- The Uyo sample catalog in Uyo's words: garri by the custard bucket or the cup; rice and beans by the
  cup; crayfish by the custard bucket, half custard bucket or heap; egusi, ogbono and groundnut by the
  cup or heap; tomatoes, pepper, onions and okra by the heap; leaves by the bundle (about ₦500).
- The list reader recognises a city's unit words (up to three words, plurals, other names such as
  "paint" for the custard bucket) and prices the line in that unit. A unit the item isn't sold in
  there (e.g. "rice 2 mudu") keeps its quantity and unit and asks for a spend cap.
- Your list: How much field (keeps "10 cups" / "2 mudu"), unit picker on quantity items, Change an
  item (Garri, white → Garri, yellow), Add an item with how much + spend and a clear Add to list
  button that stays open for the next item, and a Cancel button on the note sheet.

Out of scope:
- Converting between units (founder: never).
- A second city's catalog (the model supports it; Port Harcourt words and prices come with its markets).
- An admin screen for units (Phase 5 price-index editing).
- Hints such as "about 4 bundles for ₦2,000" (the bundle count per naira floats in the open market).

## 3. Design
### Data model changes (migration `0011_item_units`, with downgrade)
- `markets.city` (text, default `uyo`).
- `item_units(id, item_id → price_index_items, city, name, aliases[], est_weight_g, position, is_active)`,
  unique (item, city, name). `position` 0 is the usual unit.
- `price_observations.unit_id → item_units` (not null); unique (unit, market, source, batch) and index
  (unit, market, observed_at) replace the item ones. `item_id` stays (popular items).
- `price_index_items.unit`, `unit_aliases` and `est_weight_g` move to `item_units`. The migration makes
  each item's one unit a `uyo` unit row; `seed` then moves sample items to the Uyo units (new units added,
  units no longer listed retired). Real (imported) items are never touched by `seed`.

### API
| Method | Path | Change |
| --- | --- | --- |
| GET | /v1/catalog/items | each item adds `units: [{name, price_kobo}]`; `unit` is the usual unit; only items sold in the city |
| POST | /v1/catalog/estimate | each line takes an optional `unit`; the answer names the `unit` priced (null when not sold that way) |
| POST | /v1/parse/* | rows add `units`; `unit` is the unit priced, or the customer's word when not sold that way |
| GET | /v1/admin/price-index | items list `units` (city, name, aliases, weight, prices) instead of one unit |

The city is the basis market's city, else the setting `catalog.default_city` (`uyo`). Quotes price each
line in the unit it carries (`ItemRequest.unit`); a matched item not sold in that unit is unpriced.

### Price import CSV
One row per item and unit (same name on several rows). Optional `city` column (default `uyo`). A unit
given by another name of an existing unit ("paint" for the custard bucket) adds prices to that unit.

### Screens
Your list (`customer-items`): the wireframe has one unit per item and no Change, How much or unit picker;
these are additions (see Suggested design changes in the next handoff).

### Configuration
`catalog.default_city` = `uyo`.

## 4. Acceptance criteria
- "garri 10 cups" is priced by the cup; "garri 2 custard" and "2 paint bucket garri" by the custard bucket.
- "rice 2 mudu" is not priced, keeps "2 mudu", and needs a spend; the agent sees "Rice, foreign (2 mudu)".
- No unit is ever converted into another.
- Golden set: every line matched or flagged "not priced".
