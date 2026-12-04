# Phase 2.3 handoff · Vehicle labels and fee order

For: claude.ai (via the founder)
Status: Complete
PR: https://github.com/Ofektom/runns/pull/36 into dev · CI: see the PR
Spec: docs/specs/phase-2.3-vehicle-fees.md

## 1. What was built
- `web/components/app/screens/agent-screen.tsx`: the tile says **Walker** (it said "Walker + bike").
- `app/catalog/seed_data.py`: delivery fees start from Uyo dispatch-rider prices, with big gaps between vehicles (sources in the spec).
  - Motorbike (base): ₦1,500 under 2 km, ₦2,000 for 2–4 km, ₦2,500 for 4–7 km, ₦3,000 over 7 km.
  - Bicycle (25% less): ₦1,150 / ₦1,500 / ₦1,900 / ₦2,250.
  - Walker (50% less): ₦750 / ₦1,000 / ₦1,250 / ₦1,500.
  - Bicycles now go up to **10 km** (it was 4 km). The bicycle agent cap (`agents.max_km.bicycle`) goes from 6 to 12 km, because it counts the agent's ride to the market as well as the trip.
- Migration 0010 adds new versions of all three delivery rules and raises the two bicycle limits on databases that already hold the old values.
- The walker's description is "Agent shops on foot, then brings it on foot or by keke" (backend copy and web).

## 2. Acceptance criteria
| Criterion | Result | Evidence |
| --- | --- | --- |
| Tile label is "Walker" | Met | `agent-screen.tsx` |
| Walker < bicycle < motorbike at every distance, both channels | Met | `test_walker_is_cheapest_then_bicycle_then_motorbike` (0.5–9.9 km), `test_walker_stays_below_motorbike_beyond_bicycle_range` |
| Bicycle covers trips up to 10 km | Met | `test_bicycle_is_hidden_beyond_10_km_with_a_note`, `test_far_pin_has_no_bicycle_option_but_has_motorbike` |
| Production gets the new prices and limits without a re-seed | Met | `test_0010_orders_vehicle_fees_and_lets_bicycles_go_10_km_on_a_seeded_database` |
| Unit economics: never below ₦190, ₦200 ± ₦10 where the service fee is above ₦0 | Met | `tests/test_pricing.py` samples ₦196–₦204; `test_small_basket_long_ride_floors_the_fee_at_zero_and_never_earns_below_190` |

## 3. Deviations
- Delivery fees are now above the PRD's ranges (bicycle ₦600–₦1,000, motorbike ₦1,000–₦1,800), on the founder's instruction.
- The typical WhatsApp basket's service fee drops from ₦360 to ₦260, because Runns's 15% of the higher delivery fee covers more of the cost.
- **Rule 17 changed (founder, 2026-12-04).** On small baskets with long rides, the 15% of delivery covers all costs. The service fee floors at ₦0 and the order earns more than ₦200 (up to about ₦400). It never earns below ₦190. CLAUDE.md rule 17 now says this.
- The bicycle agent cap is 12 km, the same as motorbike, so a 10 km trip still finds bicycle agents.
- E2E tests could not run locally (Playwright doesn't support macOS 12); CI runs them.

## 4. Decisions needed
- **The rider base and the discounts.** Motorbike ₦1,500–₦3,000, bicycle −25%, walker −50%. The research is thin; a few real quotes from Uyo riders would firm it up. Default: these values.
- **Walker agent cap is 3 km** (`agents.max_km.walker`). Walker is now the cheapest option at every distance, but beyond about 3 km no walker is matched, so the customer sees "No agent near you yet" on the walker tile. Default: unchanged. Raise it if walkers should take longer trips by keke.

## 5. Suggested design changes
- System design / PRD:
  - the delivery fee table should show the new bands (motorbike base from Uyo rider prices; bicycle −25%, walker −50%);
  - rule 17 / §2 should say the service fee floors at ₦0, so an order earns at least ₦190 and may earn more.
- Wireframes:
  - customer-choose and customer-agent: the tile reads "Walker", and Walker is the cheapest (best) option where offered;
  - the website pricing page shows the same four distance bands for every vehicle;
  - system design §2 (unit economics): the sample service fees change (typical WhatsApp basket ₦260);
  - the bicycle option is shown up to 10 km.

## 6. Known issues and tech debt
- When a walker hands delivery to a rider (Phase 4), the rider is paid out of the walker's delivery fee. Phase 4 must split that fee.

## 7. Config, secrets and setup added
- None. Migration 0010 runs in the container entrypoint on deploy.

## 8. Ready for the next phase
- Nothing to do first.
