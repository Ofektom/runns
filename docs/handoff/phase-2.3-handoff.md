# Phase 2.3 handoff · Vehicle labels and fee order

For: claude.ai (via the founder)
Status: Complete
PR: https://github.com/Ofektom/runns/pull/36 into dev · CI: see the PR
Spec: docs/specs/phase-2.3-vehicle-fees.md

## 1. What was built
- `web/components/app/screens/agent-screen.tsx`: the tile says **Walker** (it said "Walker + bike").
- `app/catalog/seed_data.py`:
  - walker delivery bands are ₦400 under 2 km, ₦600 for 2–4 km, ₦800 for 4–7 km and ₦900 over 7 km (they were the motorbike bands);
  - bicycles now go up to **10 km** (it was 4 km), at ₦600 under 2 km, ₦800 for 2–3 km, ₦900 for 3–7 km and ₦1,000 over 7 km;
  - the bicycle agent cap (`agents.max_km.bicycle`) goes from 6 to 12 km, because it counts the agent's ride to the market as well as the trip.
- Migration 0010 adds the new rule versions and raises the two bicycle limits on databases that already hold the old values.
- The walker's description is "Agent shops on foot, then brings it on foot or by keke" (backend copy and web).

## 2. Acceptance criteria
| Criterion | Result | Evidence |
| --- | --- | --- |
| Tile label is "Walker" | Met | `agent-screen.tsx` |
| Walker < bicycle < motorbike at every distance, both channels | Met | `test_walker_is_cheapest_then_bicycle_then_motorbike` (0.5–9.9 km), `test_walker_stays_below_motorbike_beyond_bicycle_range` |
| Bicycle covers trips up to 10 km | Met | `test_bicycle_is_hidden_beyond_10_km_with_a_note`, `test_far_pin_has_no_bicycle_option_but_has_motorbike` |
| Production gets the new prices and limits without a re-seed | Met | `test_0010_orders_vehicle_fees_and_lets_bicycles_go_10_km_on_a_seeded_database` |
| Unit economics unchanged (profit per order) | Met | `tests/test_pricing.py` walker samples: profit ₦196 / ₦202 as before |

## 3. Deviations
- Bicycle for 3–4 km went from ₦1,000 to ₦900, which the founder didn't ask for. It tied with motorbike there, so bicycle was not cheaper.
- The bicycle agent cap is 12 km, the same as motorbike, so a 10 km trip still finds bicycle agents.
- E2E tests could not run locally (Playwright doesn't support macOS 12); CI runs them.

## 4. Decisions needed
- **Walker band amounts** are placeholders chosen to sit below bicycle. Default: the table in the spec.
- **Bicycle amounts** stay within the PRD's ₦600–₦1,000 range: ₦1,000 is the most a bicycle trip costs, even at 10 km. Default: the table in the spec.
- **Walker agent cap is 3 km** (`agents.max_km.walker`). Walker is now the cheapest option at every distance, but beyond about 3 km no walker is matched, so the customer sees "No agent near you yet" on the walker tile. Default: unchanged. Raise it if walkers should take longer trips by keke.

## 5. Suggested design changes
- System design / PRD: the fee table should show the walker bands, and walker < bicycle < motorbike at every distance.
- Wireframes:
  - customer-choose and customer-agent: the tile reads "Walker", and Walker is the cheapest (best) option where offered;
  - the website pricing page shows four walker bands and four bicycle bands;
  - the bicycle option is shown up to 10 km.

## 6. Known issues and tech debt
- When a walker hands delivery to a rider (Phase 4), the rider is paid out of the walker's delivery fee. Phase 4 must split that fee; ₦400–₦1,000 may be low for a rider.

## 7. Config, secrets and setup added
- None. Migration 0010 runs in the container entrypoint on deploy.

## 8. Ready for the next phase
- Nothing to do first.
