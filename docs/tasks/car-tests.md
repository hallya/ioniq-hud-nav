# Tests in the car (step 1, then what step 4 needs)

## Goal
Settle what only the car can show: the send, preconditioning on a sent charger, points before the charger. Waits for the user and the car. One test at a time, at most three actions per message; the user answers `E<n> ok|ko : ...` with the Diagnostic line.

Before starting: note the car's software version; "avoid tolls" off in the nav.

## Steps
1. Preconditioning: battery cold, SoC above 25 %, option on, fast charger 30 min away or more, sent from myHyundai. If nothing starts, pick the same charger in the car's nav: if that heats, the send is the problem.
2. "Send test destination", confirm on the car's screen, send the line. Only the PIN control token and the route call are unproven. On `ko`: `send ko:pin` = PIN refused, `send ko:4002` = device id, other codes in `spa.rs`; reproduce in the mock or a core test first, fix, CI green (rule 7), then a new phone build.
3. Route follow: do two points and a charger arrive together; does a second send during guidance need a tap; does preconditioning still start with two points before the charger. Parked or with a passenger.
4. Once all `ok`: record sanitized real exchanges as fixtures next to the synthetic ones.
5. Already proven on 2026-11-04 09:32: "Check connection only" gave `auth ok · veh ok · soc 83 · send -` (registration, IDP login, fingerprint gate, CCS token, vehicle list, CCS2 charge from Hyundai's cache).

## Done when
Every step has an answer written in `docs/reference/car.md`, and sanitized real exchanges are in `fixtures/bluelink_eu`.

## Read
`docs/reference/car.md`; `docs/reference/bluelink.md` if a send fails; `scripts/topic.sh car bluelink`.
