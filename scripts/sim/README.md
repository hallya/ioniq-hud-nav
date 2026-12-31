# Route-follow simulation

Question: can the app make the car's own navigation follow a route chosen elsewhere, when nothing tells us which route the car computed?

Method: one planner plays Google (it sees the true traffic), another plays the car's nav (a different view of the traffic, or none). The app never sees the nav's route. It guesses with stand-in planners, and adds a point in the middle of the longest stretch where a stand-in leaves the chosen route, until all of them follow it. Then the nav drives through those points to the charger.

```
scripts/sim/fetch.sh
python3 scripts/sim/sim_axes.py 400 3 0.35 0.0     # trips, seed, share of jammed roads, share of roads where the nav knows the traffic
python3 scripts/sim/sim_streets.py 200 2
```

## Results (2026-12-31)

Charging legs on French main roads, 400 per line, median about 240 km. Share of legs where the nav drives the chosen route (97 % of its length):

| Jammed roads | Nav's traffic | Charger only | At most 2 points, sent once | Sliding points |
| --- | --- | --- | --- | --- |
| 12 % | roughly right | 82 % | 96 % | 97 % |
| 12 % | none | 71 % | 96 % | 98.5 % |
| 35 % | roughly right | 71 % | 95 % | 96 % |
| 35 % | none | 50 % | 95 % | 98.5 % |

Two points are enough for 92 to 94 % of the legs; the worst leg needed 5. In the last line, the mean time lost to the wrong route falls from 9.3 min to 0.7 min.

Town trips on real streets (Utrecht, OpenStreetMap, 2 x 200 trips, 11-12 km): 28-32 % without points, 88-90 % with 2, 95-98 % sliding.

## What this does not show

- The French network holds main roads only (about 1,600 junctions) and the traffic is invented: fewer ways to differ than in reality.
- Nothing here tests the car: whether it takes a list of points plus a charger, whether a send during guidance needs a tap, whether preconditioning still starts.

Data: Natural Earth (public domain), OpenStreetMap contributors (ODbL). Neither is stored in this repo.
