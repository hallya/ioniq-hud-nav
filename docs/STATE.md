# State

Updated: 2027-01-02

**Goal** (user, 2026-12-31): a better ABRP for this one car, by linking what exists instead of rebuilding navigation: pick the best route with live traffic, keep the car's nav on it so the HUD guides, precondition the battery on the way to a fast charger.

**Next task:** `docs/tasks/charger-database.md`

**Blockers:** none for step 2. Step 1 and the car tests wait for the car. Step 3 waits for the user's Google Cloud project.

## Roadmap

| Step | Status | Sheet |
| --- | --- | --- |
| 1. Proof of life: send a destination from the app | parked, needs the car; all but the send works against Hyundai's real servers | `docs/tasks/car-tests.md` |
| 2. EV brain: chargers, consumption, charging curve, planner | planner done on synthetic routes | `docs/tasks/charger-database.md`, then `docs/tasks/plan-in-app.md` |
| 3. Routes with live traffic, compared on a map | not started | `docs/tasks/google-routes.md` |
| 4. Route follow: at most two points, then the charger | simulated only | `docs/tasks/route-follow.md` |
| 5. First real trip, then calibration on the user's GPS, charge and arrival times | not started | see `docs/reference/real-trips.md` |
| 6. On the road: re-check traffic, next leg, notification | not started | |

Later, if wanted: live charger occupancy; Google Maps itself in the HUD (needs an unlocked head unit).

Step 2 ends when: reference trips are coherent and planned in under 50 ms (both met on synthetic routes), on real chargers (not yet).

## Read only when the task calls for it

| File | For |
| --- | --- |
| `docs/reference/planner.md` | route type, consumption, charging, stops: what is measured, what is assumed |
| `docs/reference/bluelink.md` | Hyundai's servers: protocol, chain, error codes |
| `docs/reference/app-and-tests.md` | Swift shell, Mac build, CI, end-to-end tests |
| `docs/reference/route-follow.md` | keeping the car's nav on our route |
| `docs/reference/car.md` | preconditioning, HUD, head unit, OBD |
| `docs/reference/real-trips.md` | the user's trip history, what Hyundai can give |
