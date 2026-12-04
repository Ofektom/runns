# Phase 2.3 spec · Vehicle labels and fee order

Status: Built (founder request, 2026-12-04)
Phase prompt: 2026-12-04, from the founder in Claude Code. This is a follow-up to Phase 2.2; there was no claude.ai prompt.

## 1. Goal
The customer sees three vehicle options: **Walker**, **Bicycle** and **Motorbike**. They cost walker < bicycle < motorbike at every distance, priced from what dispatch riders charge in Uyo, with big enough gaps that Walker and Bicycle are worth choosing. The customer understands the walker as an agent who shops on foot, then delivers on foot or pays for cheap transport where needed. Bicycles cover trips up to **10 km** (it was 4 km).

## 2. Scope
In scope:
- The agent step's tile says "Walker" (it said "Walker + bike").
- New walker delivery bands, below bicycle's.
- Bicycle offered up to 10 km.
- All three delivery fees re-priced: motorbike is the base, set from Uyo rider prices; bicycle is 25% less and walker 50% less.
- The walker's description changes.
- A migration for databases already seeded with the old bands.

Out of scope:
- Walker hand-off mechanics (Phase 4).
- Changing the two-earner pricing.

## 3. Design
### Fee rules (all in `fee_rules`, seeded in `app/catalog/seed_data.py`)
**Motorbike is the base, set from what dispatch riders charge in Uyo. Bicycle is 25% less and walker is 50% less**, at every distance, rounded to the nearest ₦50. All three vehicles use the same distance bands. The seed computes these from `MOTORBIKE_DELIVERY_KOBO` and `DELIVERY_DISCOUNT_BP`. Each is stored as its own `fee_rules` row, so the admin can change any one later.

Research (2026-12-04), thin but consistent:
- Ordinary trips across Uyo by dispatch rider cost ₦500–₦2,000 by distance, and express or heavy items ₦3,000–₦5,000 ([TrustAm, Uyo](https://www.trustamai.com/services/dispatch-rider-in-uyo)).
- An older listing has ₦700 under 5 km and ₦1,000 above, which predates fuel rises ([Olist](https://olist.ng/logistics-services/Dispatch-riders-145111245848577.html)).
- Chowdeck raised delivery fees 50% after the fuel subsidy ended ([The Condia](https://thecondia.com/swoop-rider-lagos-food-delivery/)).
- The founder's own figure: a keke there and back to Akpan Andem (~10 km) is ₦1,700.

A Runns rider also rides to the market and waits while the order is shopped, so motorbike sits at the top of the ordinary range: ₦1,500, rising to ₦3,000 over 7 km.

| Distance | Walker (−50%) | Bicycle (−25%) | Motorbike (base) |
| --- | --- | --- | --- |
| under 2 km | ₦750 | ₦1,150 | ₦1,500 |
| 2–4 km | ₦1,000 | ₦1,500 | ₦2,000 |
| 4–7 km | ₦1,250 | ₦1,900 | ₦2,500 |
| 7–10 km | ₦1,500 | ₦2,250 | ₦3,000 |
| over 10 km | ₦1,500 | not offered | ₦3,000 |

These replace the Phase 2 bands: walker had the motorbike bands, bicycle ₦600–₦1,000 up to 4 km, and motorbike ₦1,000–₦1,800. They are above the PRD's ranges, on the founder's instruction.

**Margin rule (founder, 2026-12-04).** Runns takes 15% of the delivery fee. On a small basket with a long ride, that alone can cover every cost plus the ₦200 margin. The service fee then floors at ₦0 and the order earns more than ₦200 (up to about ₦400). It never earns below ₦190. Rule 17 in CLAUDE.md now says so.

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
- `tests/test_pricing.py`:
  - every sample re-priced, and each still earns ₦196–₦204;
  - the typical WhatsApp basket's service fee is now ₦260 (it was ₦360);
  - a small basket on a long motorbike ride floors the service fee at ₦0 and earns at least ₦190.
- `tests/runtypes/test_market.py`: the courier sample earns at least ₦190 (no upper bound).
- `tests/test_seed_and_fee_rules.py`: the seeded bands.
- `tests/test_zz_migrations.py`: 0010 applied on a database seeded with the old bands and limits, and reverted.
- `tests/test_matching.py`: the bicycle cap is still hard at its new value.
- `tests/test_customer_app_api.py`: a pin 10.1 km away offers walker and motorbike, with the bicycle note.
- `e2e/app.spec.ts`: checkout preselects the cheapest option (Walker).
- `web/e2e/fixtures/fees.json` was regenerated, and the e2e mock uses the shared distance bands.
