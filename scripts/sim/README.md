# Route-follow simulation

Question: can the app make the car's own navigation follow a route chosen elsewhere, when nothing tells us which route the car computed?

Method (`sim_trips.py`): 100 trips between real French cities, cut into charging legs of about 200 km at real fast chargers, on the full OpenStreetMap road network of France (tertiary roads and up). Valhalla plays Google. OSRM, an unrelated engine with its own speeds, plays the car's nav. The app never sees OSRM. Points reach the nav with a random 6 m error on each axis, as two maps never match exactly.

Rules the method ended up with:
1. No point when the plain fastest route already is the chosen one. Spare points made things worse.
2. Otherwise at most two points, near the middle of the longest stretches where the plain fastest route leaves the chosen one.
3. The point sits 10 m to the right of the road, at a spot with no other road close by. On the middle of a motorway it can catch the opposite carriageway, and the nav drives to the next exit and back.

## Results (2026-12-31)

Tuned on 100 trips, then checked on 100 others that share no city pair with them. The check counts:

| Leg | Runs | Charger only | At most 2 points | As many points as needed |
| --- | --- | --- | --- | --- |
| Normal traffic | 288 | 92 % | 92 % (no point needed) | 92 % |
| 8 km jam the nav does not know | 286 | 0 % | 76 % | 81 % |
| Another road chosen, 30 % different or more | 157 | 2 % | 77 % | 78 % |

Success = the nav drives 97 % of the chosen route (2 km at each end left out), less than 2 km extra, outside the jam. Over all runs with two points allowed, the nav drives 96 to 99 % of the chosen route on average, depending on the scene. It avoids the jam in 88 % of the runs with two points, against 1 % with the charger alone, and in 94 % with as many points as needed. Two points are enough for 94 % of the runs. 17 of the 443 runs with points still drive more than 5 km extra (45 with points on the middle of the road).

Full tables: `results/check/summary.md`, `results/tuning/summary.md`.

## What this does not show

- Traffic is simulated, not recorded, and the nav is assumed to ignore it. The real one has some live traffic.
- OSRM is not Hyundai's nav. It stands for "another planner".
- Trips start and end on main roads; the last streets are not tested.
- Nothing here tests the car: whether it takes points plus a charger, whether a send during guidance needs a tap, whether preconditioning still starts.

An earlier version (same day) reported 95-96 %. It used a coarse map and the same engine on both sides, and was too optimistic.

## Run it

Push to a branch named `sim/...`: the workflow `route-sim.yml` downloads France, builds both engines (about 25 min, then cached) and commits the results, raw runs included, to that branch.

Data: OpenStreetMap contributors (ODbL), extract by Geofabrik.
