# Phase 2.3 handoff · Vehicle labels and fee order

For: claude.ai (via the founder)
Status: Complete
PR: into dev (see the PR on `feat/phase-2.3-vehicle-fees`) · CI: see the PR
Spec: docs/specs/phase-2.3-vehicle-fees.md

## 1. What was built
- `web/components/app/screens/agent-screen.tsx`: the tile says **Walker** (it said "Walker + bike").
- `app/catalog/seed_data.py`:
  - walker delivery bands are ₦400 under 2 km, ₦600 for 2–4 km, ₦800 for 4–7 km and ₦1,000 over 7 km (they were the motorbike bands);
  - bicycle over 3 km is ₦900 (it was ₦1,000).
- Migration 0010 adds these as new rule versions on databases that already hold the old rules.
- The walker's description is "Agent shops on foot, then brings it on foot or by keke" (backend copy and web).

## 2. Acceptance criteria
| Criterion | Result | Evidence |
| --- | --- | --- |
| Tile label is "Walker" | Met | `agent-screen.tsx` |
| Walker < bicycle < motorbike at every distance, both channels | Met | `test_walker_is_cheapest_then_bicycle_then_motorbike`, `test_walker_stays_below_motorbike_beyond_bicycle_range` |
| Production gets the new prices without a re-seed | Met | `test_0010_puts_walker_below_bicycle_below_motorbike_on_a_seeded_database` |
| Unit economics unchanged (profit per order) | Met | `tests/test_pricing.py` walker samples: profit ₦196 / ₦202 as before |

## 3. Deviations
- Bicycle over 3 km went from ₦1,000 to ₦900, which the founder didn't ask for. It tied with motorbike under 4 km, so bicycle was not cheaper there.

## 4. Decisions needed
- **Walker band amounts** are placeholders chosen to sit below bicycle. Default: the table in the spec.
- **Bicycle ₦900 over 3 km**, or keep ₦1,000 and raise motorbike's first band instead. Default: ₦900.

## 5. Suggested design changes
- System design / PRD: the fee table should show the walker bands, and walker < bicycle < motorbike at every distance.
- Wireframes:
  - customer-choose and customer-agent: the tile reads "Walker", and Walker is the cheapest (best) option where offered;
  - the website pricing page shows four walker bands.

## 6. Known issues and tech debt
- When a walker hands delivery to a rider (Phase 4), the rider is paid out of the walker's delivery fee. Phase 4 must split that fee; ₦400–₦1,000 may be low for a rider.

## 7. Config, secrets and setup added
- None. Migration 0010 runs in the container entrypoint on deploy.

## 8. Ready for the next phase
- Nothing to do first.
