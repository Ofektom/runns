# Phase 2.3 handoff · Vehicle labels and fee order

For: claude.ai (via the founder)
Status: Complete
PR: https://github.com/Ofektom/runns/pull/36 into dev · CI: see the PR
Spec: docs/specs/phase-2.3-vehicle-fees.md

## 1. What was built
- `web/components/app/screens/agent-screen.tsx`: the tile says **Walker** (it said "Walker + bike").
- `app/catalog/seed_data.py`: delivery fees are priced on Uyo transport costs (about ₦1,700 by keke there and back for ~10 km).
  - Walker: ₦800 under 2 km, ₦1,100 for 2–4 km, ₦1,500 for 4–7 km, ₦2,000 over 7 km.
  - Bicycle: walker + 10%, giving ₦900 / ₦1,200 / ₦1,650 / ₦2,200.
  - Motorbike: bicycle + 10%, giving ₦950 / ₦1,350 / ₦1,800 / ₦2,400.
  - All amounts are rounded to ₦50, and all three vehicles use the same distance bands.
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
| Unit economics: profit ₦200 ± ₦10 per order | Met | `tests/test_pricing.py`: every sample ₦196–₦204 |

## 3. Deviations
- Delivery fees are now above the PRD's ranges (bicycle ₦600–₦1,000, motorbike ₦1,000–₦1,800), on the founder's instruction.
- The typical WhatsApp basket's service fee drops from ₦360 to ₦300, because the 15% commission on the higher delivery fee covers more of the cost. The customer still pays more overall (₦3,000 in fees instead of ₦2,660).
- The bicycle agent cap is 12 km, the same as motorbike, so a 10 km trip still finds bicycle agents.
- E2E tests could not run locally (Playwright doesn't support macOS 12); CI runs them.

## 4. Decisions needed
- **The 10% step** between vehicles (`VEHICLE_STEP_BP` in the seed). The founder asked for a percentage, and 10% matches their example of ₦200 on ₦2,000. Default: 10%.
- **Walker amounts at shorter distances** (₦800, ₦1,100, ₦1,500) are scaled from the founder's ₦2,000 for ~10 km. Default: the table in the spec.
- **Walker agent cap is 3 km** (`agents.max_km.walker`). Walker is now the cheapest option at every distance, but beyond about 3 km no walker is matched, so the customer sees "No agent near you yet" on the walker tile. Default: unchanged. Raise it if walkers should take longer trips by keke.

## 5. Suggested design changes
- System design / PRD: the delivery fee table should show the new bands (walker base, +10% per vehicle step), with walker < bicycle < motorbike at every distance.
- Wireframes:
  - customer-choose and customer-agent: the tile reads "Walker", and Walker is the cheapest (best) option where offered;
  - the website pricing page shows the same four distance bands for every vehicle;
  - system design §2 (unit economics): the sample service fees change (typical WhatsApp basket ₦300);
  - the bicycle option is shown up to 10 km.

## 6. Known issues and tech debt
- When a walker hands delivery to a rider (Phase 4), the rider is paid out of the walker's delivery fee. Phase 4 must split that fee.

## 7. Config, secrets and setup added
- None. Migration 0010 runs in the container entrypoint on deploy.

## 8. Ready for the next phase
- Nothing to do first.
