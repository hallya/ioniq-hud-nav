# Routes with live traffic (step 3)

## Goal
Google Routes gives 2 or 3 alternatives with live traffic; the core compares them by arrival time (traffic, weather, the user's speed, charging) and arrival charge, on a map.

## Waits for the user
A Google Cloud project: billing card, key restricted to the app, daily quota below the free 5,000 traffic requests a month. He agreed to the card; the project does not exist yet. Core tests do not need it.

## Start without him
1. Request and reply of Google's `computeRoutes` in the core, test-first on synthetic fixtures: alternatives, live traffic along the road, provider credit, into `core/src/route.rs`.
2. Plan every alternative and compare them; `built_in_route()` in `ffi/src/lib.rs` and the "Plan" section of the Diagnostic screen are what this replaces.

## To settle
- Route through each planned stop and plan again if the detour is long: the charger file cannot know it (`docs/reference/chargers.md`).
- Google's results may not be stored: fixtures are synthetic. MapKit is the fallback. TomTom is out (licence).
- Valhalla on the phone (`Rallista/valhalla-mobile`), which step 4 needs to imitate the nav: size of the tiles for France and Europe, time for a few hundred routes, access to all costing options. Fallback: the user's NAS.
- Weather source: not chosen. Open-Meteo refuses automatic page reading, its API terms are to be read first.

## Done when
A real trip shows its alternatives on the phone, each with arrival time, stops and arrival charge.

## Read
`docs/reference/planner.md`, `core/src/route.rs`; `scripts/topic.sh routes follow`.
