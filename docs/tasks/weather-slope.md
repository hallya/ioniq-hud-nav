# Weather and slope along the route (step 3)

## Goal
The plan stops assuming 10 °C, no wind and a flat road: each section gets its temperature, headwind, climb and drop at the time the car is there.

## Does not wait for the user
Except if a source needs an account or a card.

## Steps
1. Bound it first: how much do 0 °C, 30 km/h of headwind and the real slope change the stops and the arrival on `fixtures/trips`? Do the one that decides first.
2. Choose the sources, terms before quality: Open-Meteo gives both and refuses automatic page reading, so its API terms are to be read by the user or found in its public repository; Google has Weather and Elevation APIs on the same key, with a free count each; France has free open slope data (IGN).
3. Cut long sections (a motorway step can be 200 km) so that weather and slope fit, without slowing the plan.
4. Request, reply and mapping to `Section` in the core, test-first. Without an answer, plan with the assumptions, and say so, as today.

## Done when
The comparison says which weather it used, and a trip over a pass or in the cold changes its stops accordingly.

## Read
`docs/reference/planner.md`, `core/src/route.rs`, `core/src/google.rs`; `scripts/topic.sh planner routes`.
