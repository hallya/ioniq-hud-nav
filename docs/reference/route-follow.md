# Keeping the car's nav on our route

Read for: step 4. Simulation, tables and exam: `scripts/sim/README.md`.

- Nothing exposes the route the car's nav computed: Hyundai's EU API (upstream `f98e9df`) can only send. So the app cannot compare the two routes; it guesses where the nav could leave ours, with stand-in planners, and puts a point there.
- Simulated, method frozen, 100 new trips in France and seven neighbours, five navs, two of them never met before: **95 to 98.5 % of legs lose less than 2 min** (96.7 % together, 98.5 % under 5 min; simple two-point rule 86 %). The exam written beforehand was **not passed** (`scripts/sim/README.md`): good enough to try in the car, not to call mature. No more tuning on invented navs before the car has shown its own habits.
- "Avoid tolls" must be off in the car's nav: with it on, two points cannot hold the route (32 %). The app should say so when the distances never match.
- Method: learn the nav's habits from about 10 driven legs; try at most two points on the likeliest habits; compare the distance the car shows before leaving; correct on the road when the car leaves the route. 93-97 % of legs need one send.
- Needs a planner with adjustable settings next to Google, because Google cannot imitate the nav: Valhalla, free, on the phone (Rallista/valhalla-mobile runs on iOS against tiles on the device). To verify in step 3: size of the tiles for France and Europe, time for a few hundred routes, access to all costing options. Fallback: the user's NAS.
- Needs one input from the driver before leaving: does the car show the expected distance, and if not, which one.
- The car's manual allows two waypoints. The charger must stay the final destination, or the car does not precondition.
- Each send needed a tap on the car's screen in step 0, and Hyundai's servers limit requests per hour and per day: send at the start of a leg, then only if the best route changes or a real divergence remains after the two points.
