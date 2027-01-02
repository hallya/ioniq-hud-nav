# State

Updated: 2027-01-02

**Goal** (user, 2026-12-31): a better ABRP for this one car, by linking what exists instead of rebuilding navigation: pick the best route with live traffic, keep the car's nav on it so the HUD guides, precondition the battery on the way to a fast charger.

**Next task:** `docs/tasks/weather-slope.md`

**Blockers:** step 1 and the car tests wait for the car. The first real answer from Google waits for the user's Google Cloud project, then a build on his iPhone: `docs/tasks/google-routes.md` has the steps. If he says it is ready, that sheet comes first.

## Roadmap

| Step | Status | Sheet |
| --- | --- | --- |
| 1. Proof of life: send a destination from the app | parked, needs the car; all but the send works against Hyundai's real servers | `docs/tasks/car-tests.md` |
| 2. EV brain: chargers, consumption, charging curve, planner | done | `docs/tasks/charger-coverage.md` before a trip to Spain, Italy or Britain |
| 3. Routes with live traffic, compared on a map | built, tested on synthetic answers; no real one yet; weather and slope assumed | `docs/tasks/google-routes.md`, `docs/tasks/weather-slope.md` |
| 4. Route follow: at most two points, then the charger | simulated only | `docs/tasks/route-follow.md` |
| 5. First real trip, then calibration on the user's GPS, charge and arrival times | not started | see `docs/reference/real-trips.md` |
| 6. On the road: re-check traffic, next leg, notification | not started | |

Later, if wanted: live charger occupancy; Google Maps itself in the HUD (needs an unlocked head unit).

Reference trips on real roads and real chargers are coherent and planned in 20 to 30 ms at most in the cloud (2027-01-02). No build with the plan is on the user's iPhone yet: the next one comes with his Google key.

## Read only when the task calls for it

| File | For |
| --- | --- |
| `docs/reference/google-routes.md` | what Google is asked, its price, how the reply is read, refusal codes |
| `docs/reference/planner.md` | route type, consumption, charging, stops: what is measured, what is assumed |
| `docs/reference/chargers.md` | charger file: sources, rules, motorway areas, coverage |
| `docs/reference/bluelink.md` | Hyundai's servers: protocol, chain, error codes |
| `docs/reference/app-and-tests.md` | Swift shell, Mac build, CI, end-to-end tests |
| `docs/reference/route-follow.md` | keeping the car's nav on our route |
| `docs/reference/car.md` | preconditioning, HUD, head unit, OBD |
| `docs/reference/real-trips.md` | the user's trip history, what Hyundai can give |
