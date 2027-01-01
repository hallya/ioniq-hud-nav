# EV brain: route type, consumption, charging, stops

Read for: `core/src/route.rs`, `core/src/car.rs`, `core/src/charger.rs`, `core/src/plan.rs`.

- EV brain in the core, no dependency added: `route.rs` (neutral route: geometry, sections with length, duration, climb, drop, temperature, wind), `car.rs` (consumption, charging curve, cold battery), `charger.rs` (chargers along a route), `plan.rs` (stops that arrive earliest, on a half-percent grid, every arrival rounded down).
  - Consumption within 8 % of six published figures for this exact version (90 to 130 km/h, -10 to 23 C); 10 to 80 % within 4 % of published times at 350, 150 and 50 kW. Sources in the tests of `car.rs`.
  - Never later than an exhaustive search on 120 random trips, and re-driven by an independent simulation. 1,300 km with 3,250 sections and 40,000 chargers: 13 ms in the cloud, limit of 50 ms enforced by `core-check.sh`.
  - Assumed, to correct with the user's trips (step 5) or the car test: efficiency 90 % out and 80 % back, cooling above 24 C, battery warm after 30 min of driving from 24 %, 2.5 kWh to warm it near freezing, 5 min lost per stop, chargers reached at 40 km/h over 1.3 times the straight line.
  - Not seen by the planner: speed changes inside a section, which side of a motorway a charger is on, chargers out of order or busy.
