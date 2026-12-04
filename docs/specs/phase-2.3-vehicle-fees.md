# Phase 2.3 spec · Vehicle labels and fee order

Status: Built (founder request, 2026-12-04)
Phase prompt: 2026-12-04, from the founder in Claude Code. This is a follow-up to Phase 2.2; there was no claude.ai prompt.

## 1. Goal
The customer sees three vehicle options: **Walker**, **Bicycle** and **Motorbike**. They cost walker < bicycle < motorbike at every distance. The customer understands the walker as an agent who shops on foot, then delivers on foot or pays for cheap transport where needed.

## 2. Scope
In scope:
- The agent step's tile says "Walker" (it said "Walker + bike").
- New walker delivery bands, below bicycle's.
- Bicycle's top band goes below motorbike's first band.
- The walker's description changes.
- A migration for databases already seeded with the old bands.

Out of scope:
- Walker hand-off mechanics (Phase 4).
- Changing the two-earner pricing.

## 3. Design
### Fee rules (all in `fee_rules`, seeded in `app/catalog/seed_data.py`)
| Distance | Walker (`delivery_fee.walker`) | Bicycle | Motorbike |
| --- | --- | --- | --- |
| under 2 km | ₦400 | ₦600 | ₦1,000 |
| 2–3 km | ₦600 | ₦800 | ₦1,000 |
| 3–4 km | ₦600 | ₦900 (was ₦1,000) | ₦1,000 |
| 4–7 km | ₦800 | not offered (over 4 km) | ₦1,400 |
| over 7 km | ₦1,000 | not offered | ₦1,800 |

- Walker bands: under 2 km, 2–4 km, 4–7 km, over 7 km. Before this change, walker used the motorbike bands.
- The walker is still priced for two earners, the worst case where delivery is handed to a rider (₦10 more payout cost). Its delivery fee pays for the keke or the rider.
- The cost-plus service fee keeps the target margin, so the order type with the lowest delivery fee also has the lowest total. "Best" now goes to Walker whenever Walker is offered.

### Data model changes
- Migration `0010` (`20261204_0010_delivery_fee_order.py`) adds a new version of `delivery_fee.walker` and `delivery_fee.bicycle` with these bands, for each zone that already has the rule (the highest version is in force).
- A fresh database gets the bands from the seed.
- Downgrade deletes the rows the migration added.

### Copy
- Web tile `walker` → "Walker".
- `vehicle.walker` → "Agent shops on foot, then brings it on foot or by keke".

## 4. Tests
- `tests/runtypes/test_market.py`:
  - walker < bicycle < motorbike totals at 0.5–3.9 km, on web and WhatsApp;
  - walker < motorbike beyond bicycle's range;
  - walker is best.
- `tests/test_pricing.py`: walker samples re-priced.
- `tests/test_seed_and_fee_rules.py`: the seeded bands.
- `tests/test_zz_migrations.py`: 0010 applied on a database seeded with the old bands, and reverted.
- `web/e2e/fixtures/fees.json` was regenerated, and the e2e mock now uses the four walker bands.
