# Route follow in the app (step 4)

## Goal
The car's nav stays on the chosen route with at most two points, the charger always being the final destination.

## Waits for
Step 3 (routes, on-device planner) and the answers of `docs/tasks/car-tests.md`: points and charger accepted together, tap needed on a second send, preconditioning with points.

## Steps
1. Safe-spot file for points, built weekly with the chargers.
2. Port of `scripts/sim/sim_follow.py` to the core: habits, point chooser, distance check, correction on the road.
3. Ask the driver one thing before leaving: does the car show the expected distance, and if not, which one. Say that "avoid tolls" must be off when the distances never match.

## Done when
The port gives the same choices as the simulation on its trips, then holds on real drives.

## Read
`docs/reference/route-follow.md`, `scripts/sim/README.md`; `scripts/topic.sh follow sim`.
