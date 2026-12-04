# Phase 2.3 spec · Vehicle labels and fee order

Status: Built (founder request, 2026-12-04)
Phase prompt: 2026-12-04, from the founder in Claude Code. This is a follow-up to Phase 2.2; there was no claude.ai prompt.

## 1. Goal
The customer sees three vehicle options: **Walker**, **Bicycle** and **Motorbike**. They cost walker < bicycle < motorbike at every distance. The customer understands the walker as an agent who shops on foot, then delivers on foot or pays for cheap transport where needed. Bicycles cover trips up to **10 km** (it was 4 km).

## 2. Scope
In scope:
- The agent step's tile says "Walker" (it said "Walker + bike").
- New walker delivery bands, below bicycle's.
- Bicycle offered up to 10 km, with bands that stay between walker and motorbike.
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
| 4–7 km | ₦800 | ₦900 (new: was not offered) | ₦1,400 |
| 7–10 km | ₦900 | ₦1,000 (new) | ₦1,800 |
| over 10 km | ₦900 | not offered | ₦1,800 |

- Walker bands: under 2 km, 2–4 km, 4–7 km, over 7 km. Before this change, walker used the motorbike bands.
- Bicycle bands: under 2 km, 2–3 km, 3–7 km, over 7 km, all within the PRD's ₦600–₦1,000 range.
- Bicycle limits: `market.vehicle_rules.bicycle.max_distance_m` goes from 4,000 to **10,000**, and `agents.max_km.bicycle` goes from 6 to **12**. The agent cap is measured from the agent to the market and then to the pin, so a 10 km trip needs room for the agent's own ride to the market. The 15 kg weight limit stays.
- The walker is still priced for two earners, the worst case where delivery is handed to a rider (₦10 more payout cost). Its delivery fee pays for the keke or the rider.
- The cost-plus service fee keeps the target margin, so the order type with the lowest delivery fee also has the lowest total. "Best" now goes to Walker whenever Walker is offered.

### Data model changes
- Migration `0010` (`20261204_0010_vehicle_fees.py`) adds a new version of `delivery_fee.walker` and `delivery_fee.bicycle` with these bands, for each zone that already has the rule (the highest version is in force).
- It also raises the two bicycle limits in `settings`; downgrade puts them back.
- A fresh database gets the bands from the seed.
- Downgrade deletes the rows the migration added.

### Copy
- Web tile `walker` → "Walker".
- `vehicle.walker` → "Agent shops on foot, then brings it on foot or by keke".

## 4. Tests
- `tests/runtypes/test_market.py`:
  - walker < bicycle < motorbike totals from 0.5 to 9.9 km, on web and WhatsApp;
  - walker < motorbike beyond 10 km;
  - bicycle offered at 9.9 km and hidden at 10.2 km, with a note;
  - walker is best.
- `tests/test_pricing.py`: walker samples re-priced.
- `tests/test_seed_and_fee_rules.py`: the seeded bands.
- `tests/test_zz_migrations.py`: 0010 applied on a database seeded with the old bands and limits, and reverted.
- `tests/test_matching.py`: the bicycle cap is still hard at its new value.
- `tests/test_customer_app_api.py`: a pin 10.1 km away offers walker and motorbike, with the bicycle note.
- `e2e/app.spec.ts`: checkout preselects the cheapest option (Walker).
- `web/e2e/fixtures/fees.json` was regenerated, and the e2e mock now uses the four walker bands.
