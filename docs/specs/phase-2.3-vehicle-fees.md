# Phase 2.3 spec · Vehicle labels and fee order

Status: Built (founder request, 2026-12-04)
Phase prompt: 2026-12-04, from the founder in Claude Code. This is a follow-up to Phase 2.2; there was no claude.ai prompt.

## 1. Goal
The customer sees three vehicle options: **Walker**, **Bicycle** and **Motorbike**. They cost walker < bicycle < motorbike at every distance, priced on what transport really costs in Uyo (about ₦1,700 by keke, there and back, for ~10 km). The customer understands the walker as an agent who shops on foot, then delivers on foot or pays for cheap transport where needed. Bicycles cover trips up to **10 km** (it was 4 km).

## 2. Scope
In scope:
- The agent step's tile says "Walker" (it said "Walker + bike").
- New walker delivery bands, below bicycle's.
- Bicycle offered up to 10 km.
- All three delivery fees re-priced: walker is the base, bicycle is walker + 10% and motorbike is bicycle + 10%.
- The walker's description changes.
- A migration for databases already seeded with the old bands.

Out of scope:
- Walker hand-off mechanics (Phase 4).
- Changing the two-earner pricing.

## 3. Design
### Fee rules (all in `fee_rules`, seeded in `app/catalog/seed_data.py`)
Walker is the base. Bicycle is walker + 10% and motorbike is bicycle + 10%, at every distance, rounded to the nearest ₦50. All three vehicles use the same distance bands. The seed computes these from `WALKER_DELIVERY_KOBO` and `VEHICLE_STEP_BP` (1,000 = 10%). Each is stored as its own `fee_rules` row, so the admin can change any one later.

| Distance | Walker | Bicycle | Motorbike | Was (walker / bicycle / motorbike) |
| --- | --- | --- | --- | --- |
| under 2 km | ₦800 | ₦900 | ₦950 | ₦1,000 / ₦600 / ₦1,000 |
| 2–4 km | ₦1,100 | ₦1,200 | ₦1,350 | ₦1,000 / ₦800–₦1,000 / ₦1,000 |
| 4–7 km | ₦1,500 | ₦1,650 | ₦1,800 | ₦1,400 / not offered / ₦1,400 |
| 7–10 km | ₦2,000 | ₦2,200 | ₦2,400 | ₦1,800 / not offered / ₦1,800 |
| over 10 km | ₦2,000 | not offered | ₦2,400 | ₦1,800 / not offered / ₦1,800 |

- These are above the PRD's ranges (bicycle ₦600–₦1,000, motorbike ₦1,000–₦1,800), on the founder's instruction.
- Bicycle limits: `market.vehicle_rules.bicycle.max_distance_m` goes from 4,000 to **10,000**, and `agents.max_km.bicycle` goes from 6 to **12**. The agent cap is measured from the agent to the market and then to the pin, so a 10 km trip needs room for the agent's own ride to the market. The 15 kg weight limit stays.
- The walker is still priced for two earners, the worst case where delivery is handed to a rider (₦10 more payout cost). Its delivery fee pays for the keke or the rider.
- The cost-plus service fee keeps the target margin, so the order type with the lowest delivery fee also has the lowest total. "Best" now goes to Walker whenever Walker is offered.

### Data model changes
- Migration `0010` (`20261204_0010_vehicle_fees.py`) adds a new version of `delivery_fee.walker`, `delivery_fee.bicycle` and `delivery_fee.motorbike` with these bands, for each zone that already has the rule (the highest version is in force).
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
- `tests/test_pricing.py`: every sample re-priced. Profit stays ₦196–₦204 per order. The typical WhatsApp basket's service fee is now ₦300 (it was ₦360), because the 15% commission on the higher delivery fee covers more of the cost.
- `tests/test_seed_and_fee_rules.py`: the seeded bands.
- `tests/test_zz_migrations.py`: 0010 applied on a database seeded with the old bands and limits, and reverted.
- `tests/test_matching.py`: the bicycle cap is still hard at its new value.
- `tests/test_customer_app_api.py`: a pin 10.1 km away offers walker and motorbike, with the bicycle note.
- `e2e/app.spec.ts`: checkout preselects the cheapest option (Walker).
- `web/e2e/fixtures/fees.json` was regenerated, and the e2e mock uses the shared distance bands.
