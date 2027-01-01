# Route-follow simulation

Question: can the app make the car's own navigation follow a route chosen elsewhere, when nothing tells us which route the car computed?

Method (`sim_follow.py`, trips and helpers in `sim_trips.py`): trips between real French cities, cut into charging legs of about 200 km at real fast chargers, on the OpenStreetMap road network of France (tertiary roads and up). Valhalla plays Google: it chooses the route, and its times plus the simulated traffic are the truth. The car's nav is played by three engines that the app never sees:

- **OSRM**: looks for the fastest road, like Google.
- **OSRM with other habits** (`other_habits.py`): sticks to big roads, dislikes turns.
- **GraphHopper**: likes short roads, and on its own loses 2 minutes or more on one normal leg out of five.

Points reach the nav with a random 6 m error on each axis, as two maps never match exactly.

## The method

1. **Learn.** The app has seen the nav drive 10 legs. It scores 126 planner settings (distance, motorways, tolls, turns) by how much of those roads they reproduce, and believes in them accordingly. 30 legs did no better than 10.
2. **Choose at most two points**, tried on the likeliest settings: no point when none is needed; else the pair that loses the least time, that still works when each point is a few metres off, and that also holds the less likely habits. Points sit 10 m to the right of the road, away from other roads.
3. **Check before leaving.** The driver gives the distance the car shows. The app deduces which road the nav took, updates its belief, and sends other points if that road is a bad one.
4. **Correct on the road.** When the car leaves the route, the app updates its belief, takes the best route from there and sends it if that saves more than 2 minutes.

## Results (2026-12-31)

Tuned on 76 trips, then frozen and checked on 100 others that share no city pair with them (744 runs per nav). Success = less than 2 minutes lost against the chosen route, traffic included.

| Nav played by | Charger only | Simple rule, 2 points | + learned habits | + distance check | + correction on the road | Less than 5 min lost |
| --- | --- | --- | --- | --- | --- | --- |
| OSRM | 42 % | 95.3 % | 98.3 % | 99.2 % | **99.2 %** | 99.7 % |
| OSRM, other habits | 42 % | 88.7 % | 93.1 % | 97.0 % | **97.6 %** | 98.8 % |
| GraphHopper | 37 % | 71.0 % | 93.0 % | 95.8 % | **96.8 %** | 98.5 % |

- 95 % confidence: 98.3-99.6, 96.2-98.5, 95.2-97.8.
- By scene, three navs together: normal traffic 99.2 %, jam the nav ignores 97.0 %, slow usual road 96.7 %.
- One send is enough before leaving on 93 to 97 % of the legs, none is needed on the road on 96 to 99 %.
- The app can tell the doubtful legs: where it expects to lose less than 1.5 minutes (94 to 98 % of the legs), success is 99.7, 98.1 and 98.0 %.
- Knowing the nav perfectly, two points sent once would give 99.3, 99.1 and 98.0 %: little is left to gain without more points.
- Mean time lost: about zero. The worst legs still lose 9, 29 and 20 minutes.

Tried and dropped: planning more than two points (the car takes two before leaving), telling the driver the decisive forks out loud (no gain), a fixed set of nav models instead of learned ones.

Full tables: `results/check/`, `results/tuning/`.

## Exam of the frozen method (2027-01-01): not mature

`exam.py`: nothing changed in the method, pass marks committed before the first result (`results/exam/exam.md`). 100 new trips, half of them leaving France, three navs never used, four things going wrong.

| Mark | Result | Passed |
| --- | --- | --- |
| Known navs repeat their first check within 1.5 points | 98.5, 95.9, 95.2 % (were 99.2, 97.6, 96.8 %) | **no**, two of three drop more |
| New navs: 96 % under 2 min lost, 98 % under 5 min | avoids motorways 95.9 / 98.0 %; GraphHopper fast 97.8 / 98.8 %; "live" 32.4 / 36.9 % | **no** |
| Trips leaving France at most 2 points below the others | 0.4 point below (1.4 without "live") | yes |
| Each problem costs at most 3 points | 15 m map errors 1.4, wrong travel times 0.4, silent driver 2.1, nothing learned 1.6 | yes |
| At most 2 points below perfect knowledge of the nav | 0.6, 2.8, 1.2, 3.1, 1.6, 0.5 | **no**, two of six |

What it says:

- **Quote 95 to 98.5 %, not 97 to 99 %.** Five navs together, without "live": 96.7 % of 4,315 legs, 98.5 % under 5 min. The simple two-point rule gives 85.7 %.
- **It holds on navs it never met**: 96.9 % on the two sane new ones, 96.6 % on the three known ones. And abroad, on a poor map, and on the first day.
- **A nav that avoids tolls defeats it.** "live" was meant to know one jam in two; its settings made it flee toll motorways (38 min lost alone on a normal leg, nothing where roads are free). Two points cannot hold it, even with perfect knowledge. The app notices: it is confident on 23 % of those legs only, and right on 99 % of them. So "avoid tolls" must be off in the car, and the app must say so when the distances never match.
- **Live traffic in the nav is still untested**, because of that mistake.
- **Left to gain: about 2 points**, mostly on navs that value road classes differently: ten legs they drive like the plain setting do not reveal them, and the settings library has no speed per road class.

More tuning on invented navs proves little: the next information has to come from the car.

## What this does not show

- None of the three engines is Hyundai's nav. See the exam above for the honest range.
- Traffic is simulated, and the nav is assumed to ignore it. The real one has some live traffic.
- The app and "Google" share the same engine for travel times here; with the real Google they will differ a little.
- Legs start and end on the road next to the charger; the last streets are not tested.
- Nothing here tests the car: whether it takes points plus a charger, whether a send during guidance needs a tap, whether preconditioning still starts.

Earlier numbers, same day: 95-96 % (coarse map, same engine on both sides) and 88 % of jams avoided (one nav only). The first was too optimistic, the second held for one kind of nav only.

## Run it

The exam runs on branches named `exam/...` (`route-exam.yml`): one machine per region, two downloads at a time, every region cached.

Push to a branch named `sim/...`: the workflow `route-sim.yml` downloads France, builds the engines (about 25 min, then cached), runs 30 parts in parallel (about 30 min) and commits the results, raw runs included, to that branch.

Data: OpenStreetMap contributors (ODbL), extract by Geofabrik.
