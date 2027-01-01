# State

Updated: 2027-01-01

**Goal (user, 2026-12-31):** a better ABRP for this one car, by linking what exists instead of rebuilding navigation: pick the best route with live traffic, keep the car's nav on it so the HUD guides, precondition the battery on the way to a fast charger.

**Step:** 2, EV brain: the planner works on synthetic routes, the charger database is next. Step 1 is parked: everything works against Hyundai's real servers except the send, which waits for the car.

**Roadmap** (decided 2026-12-31; reasons in DECISIONS)
1. Proof of life: send a destination from the app (parked, needs the car).
2. EV brain: chargers, consumption, charging curve, planner on a neutral route type. No car, no key needed.
3. Routes with traffic: Google Routes, 2-3 alternatives compared by arrival time (traffic, weather, the user's speed, charging) and arrival SoC, on a map.
4. Route follow: at most two points from the chosen route, then the charger as final destination, sent to the car's nav; resend only when needed.
5. First real trip, then calibration on the user's own GPS, SoC and arrival times.
6. On the road: re-check traffic, next leg, notification.
Options, later: live charger occupancy; Google Maps itself in the HUD (needs an unlocked head unit).

**Done**
- Step 0: destination sent from myHyundai reaches the car's nav and the HUD guides. The car asks for confirmation on its screen. Not yet checked: battery preconditioning on a sent DC charger, multiple waypoints.
- Repo, CI, core with diagnostic line, UniFFI bridge, SwiftUI Diagnostic screen, Mac build script.
- Core deps: serde + serde_json + hmac + sha2, vendored; `scripts/core-check.sh` builds and tests the core offline (CI runs it). Both CI jobs, bridge and Swift bindings included, also run in Claude's workspace.
- Bluelink EU protocol in the core (`core/src/bluelink/`), sans-IO, 36 tests: device registration (`spa::register_request`, `Stamp`), IDP authorize / RSA key / sign-in (`idp`), CCI token and CCS exchange with `X-Fingerprint` (`cci`), vehicle list, state of charge (CCS2 and legacy), PIN control token, send destination (`spa`). Errors give short Diagnostic codes (`gate9036`, `4002`, `creds`, `login20`, `pin`...). Module doc in `bluelink/mod.rs` lists the call order.
- Fixtures: synthetic, written by `scripts/gen-bluelink-fixtures.py`, an independent stdlib-Python oracle of upstream's chain. No recording exists yet.
- App constants at build time: `scripts/app-constants.py` reads upstream's `const.py`, `ApiImplType1.py`, `KiaUvoApiEU.py`, `cci_fingerprint.py` with `ast` (never runs them) and writes `ios/Generated/bluelink_constants.json`; `scripts/ios-build.sh` stage "Bluelink constants" fetches upstream at one commit (`HUDNAV_UPSTREAM_REF` pins it) and fails if the bundle lacks the file. Dry-run in the cloud workspace on upstream `b952510`: ok. Not yet run on the Mac.
- Signature repair in the core: `bluelink::upstream::FingerprintOverride::from_upstream` reads the Hyundai signing key and Android build identity from `cci_fingerprint.py` text, header-safe values only (`parse-fpkey`, `parse-fpident`, `parse-fpvalue`); `AppConstants::with_override` applies it. Core and script agree on the real file (ignored test `live_upstream_file_parses`, run with `HUDNAV_UPSTREAM_FP` and `HUDNAV_UPSTREAM_CONSTANTS`).
- Chain driver in the core: `bluelink::run::Run`, sans-IO, drives register → IDP → CCI/CCS → vehicles → charge → PIN → send and ends with the Diagnostic report and a `repair_signature` flag (gate 9035/9036). Shell gives the clock on each call and 72 random bytes once (UUID, push id, two nonces); the password stays in Swift: the core hands over the IDP key as PKCS#1 DER (`idp::public_key_der`, checked against openssl vectors in `fixtures/bluelink_eu/rsa_vectors.json`) and takes the ciphertext. Transport failures carry the URLError code (`net1009` offline, `net1200` TLS, `net1022` ATS). Empty destination = connection check. 11 tests replay the fixture chain end to end. Charge failure does not stop the send; first vehicle of the account is used.
- Exported through UniFFI: `BluelinkRun` (`start`, `resume`), `fingerprint_override_from_upstream`, `test_destination` (Tour Eiffel, a public landmark), `bluelink_entropy_len`.
- Swift shell (not compiled yet, no Swift toolchain in the cloud): `BluelinkClient` (ephemeral URLSession per run, per-task no-redirect delegate, SecKey RSA PKCS#1), `Keychain` (email, password, PIN), `SignatureRepair` (downloads upstream `cci_fingerprint.py`, stores the override in Application Support with the SHA-256 of the bundled constants, so a new build drops it). Diagnostic screen: "Send test destination", "Check connection only", "Update signature and retry", account form.
- End-to-end tests against `scripts/e2e/mock_bluelink.py` (synthetic fixtures on 127.0.0.1; checks the IDP cookie, the unfollowed sign-in 302, the RSA-decrypted password, PIN, destination): `scripts/e2e-linux.sh` (core through UniFFI Python bindings, 4 scenarios incl. 2 self-tests; CI ffi job) and `scripts/ios-sim-test.sh` (CI job `ios-sim` on `macos-26`: Simulator build, static-link check, UI test of account entry → "Check connection only" → "Send test destination", then the mock's checks). Both green on 2026-11-04 (commit 3980d74). Failure lines of the Simulator job are annotations: readable unauthenticated through `check-runs/{job id}/annotations`.
- Charge age: `spa::parse_charge` returns the charge and when the car reported it (CCS2 `Date` in UTC, legacy `time` in Europe/Berlin, `bluelink/time.rs`); the Diagnostic line shows `soc 80 (12 min)`, and every plan carries the time. Checked against Python's time zone data, and end to end with the mock.
- EV brain in the core, no dependency added: `route.rs` (neutral route: geometry, sections with length, duration, climb, drop, temperature, wind), `car.rs` (consumption, charging curve, cold battery), `charger.rs` (chargers along a route), `plan.rs` (stops that arrive earliest, on a half-percent grid, every arrival rounded down).
  - Consumption within 8 % of six published figures for this exact version (90 to 130 km/h, -10 to 23 C); 10 to 80 % within 4 % of published times at 350, 150 and 50 kW. Sources in the tests of `car.rs`.
  - Never later than an exhaustive search on 120 random trips, and re-driven by an independent simulation. 1,300 km with 3,250 sections and 40,000 chargers: 13 ms in the cloud, limit of 50 ms enforced by `core-check.sh`.
  - Assumed, to correct with the user's trips (step 5) or the car test: efficiency 90 % out and 80 % back, cooling above 24 C, battery warm after 30 min of driving from 24 %, 2.5 kWh to warm it near freezing, 5 min lost per stop, chargers reached at 40 km/h over 1.3 times the straight line.
  - Not seen by the planner: speed changes inside a section, which side of a motorway a charger is on, chargers out of order or busy.
- Synthetic copies of the four upstream files in `fixtures/bluelink_eu/upstream_synthetic/`; CI checks the script turns them into `constants_synthetic.json` (`scripts/test_app_constants.py`, run by `core-check.sh`).

**Bluelink EU findings** (reference: Hyundai-Kia-Connect/hyundai_kia_connect_api, MIT, very active; re-read at upstream `b952510`, 2026-11-03, unchanged since the morning)
- Path to use: upstream's `KiaUvoApiEU` (region 1, legacy SPA endpoints on `prd.eu-ccapi.hyundai.com:8080`). It has `set_navigation`. The newer GSPA path (`HyundaiCciApiEU`, region 9) has no send-destination call.
- Chain: (1) Device id: `POST /api/v1/spa/notifications/register` with a `Stamp` header, done first. (2) IDP login on idpconnect-eu.hyundai.com: authorize → RSA key → sign in with RSA-PKCS1 encrypted password → 302 with auth code; one cookie store, no redirect follow on sign-in. (3) CCI tokens: `POST cci-api-eu.hyundai.com/auth/v1/token?code=…`. (4) CCS token: `POST …/auth/v1/token-exchange?serviceType=CCS`, TTL 1 h. (5) Vehicle list, then `…/ccs2/carstatus/latest` (or `status/latest`) for the charge. (6) **Control token: `PUT /api/v1/user/pin` with the Bluelink PIN** (new finding 2026-11-03: send destination needs it). (7) Send destination: `POST /api/v2/spa/vehicles/{id}/location/routes` with `deviceID` and `poiInfoList` (several waypoints possible); returns `msgId`.
- Steps (3) and (4) are fingerprint-gated since 2026-10-14. `X-Fingerprint` = HMAC-SHA256, key = client identity + three constants recovered from the official Android OneApp 1.4.0, message = identity + OS version + `X-Timestamp` + body without whitespace. Headers present the Android app identity. Errors 9035 missing, 9036 bad signature, 9037 timestamp out of window. Constants rotate with app releases.
- `Stamp` = base64(app CFB constant XOR "APP_ID:unix_seconds").
- Crypto split: RSA in the Swift shell (Security framework); HMAC-SHA256 and Stamp in the core.
- Constants rotation: none seen so far (Hyundai constants and client version 1.4.0 unchanged since 2026-10-14).
- Not ported (see DECISIONS): unsigned legacy CCI fallback, pre-login cookie and session-language calls, token refresh (`/auth/v2/token-refresh`).
- Fragile: upstream changes often (WAF blocks, consent prompts, fingerprint gate). Plan a weekly scheduled check of upstream's EU files.

**Route follow** (feasibility, 2026-12-31; `scripts/sim/README.md`)
- Nothing exposes the route the car's nav computed: Hyundai's EU API (upstream `f98e9df`) can only send. So the app cannot compare the two routes; it guesses where the nav could leave ours, with stand-in planners, and puts a point there.
- Simulated, method frozen, 100 new trips in France and seven neighbours, five navs, two of them never met before: **95 to 98.5 % of legs lose less than 2 min** (96.7 % together, 98.5 % under 5 min; simple two-point rule 86 %). The exam written beforehand was **not passed** (`scripts/sim/README.md`): good enough to try in the car, not to call mature. No more tuning on invented navs before the car has shown its own habits.
- "Avoid tolls" must be off in the car's nav: with it on, two points cannot hold the route (32 %). The app should say so when the distances never match.
- Method: learn the nav's habits from about 10 driven legs; try at most two points on the likeliest habits; compare the distance the car shows before leaving; correct on the road when the car leaves the route. 93-97 % of legs need one send.
- Needs a planner with adjustable settings next to Google, because Google cannot imitate the nav: Valhalla, free, on the phone (Rallista/valhalla-mobile runs on iOS against tiles on the device). To verify in step 3: size of the tiles for France and Europe, time for a few hundred routes, access to all costing options. Fallback: the user's NAS.
- Needs one input from the driver before leaving: does the car show the expected distance, and if not, which one.
- The car's manual allows two waypoints. The charger must stay the final destination, or the car does not precondition.
- Each send needed a tap on the car's screen in step 0, and Hyundai's servers limit requests per hour and per day: send at the start of a leg, then only if the best route changes or a real divergence remains after the two points.

**Preconditioning**
- Conditions known for this platform: option on, DC charger as nav destination, battery below about 20 C, SoC about 24 % or more (stops at 20 %), enough travel time, charger in range. The route does not matter, so a recalculation should not stop it.
- Remote start through Hyundai's servers exists upstream (`battery-conditioning`) but the official app shows no such button for this car (user, 2026-12-31): treat as unavailable. The profile field `batteryPreconditioningOption` (2 = supported) can confirm it.
- Runtime flag `BatteryConditioning` in the CCS2 status: use it to confirm heating in tests.

**Direct access to the car** (updated 2026-12-31)
- Bluelink stays the send path. Hyundai's stock CarPlay service has no route guidance on this head unit, per the projects below: expect Google Maps not to show in the HUD.
- The head unit is Linux Gen5W (`S5W_L`). SINON unlocks it (IONIQ 6 2023 Europe reported working on software 260128 and 260820) and addioCable then shows Google and Apple Maps in the HUD. Not chosen now: warranty, brick risk, one month old, changes daily. Note the car's software version before any update.
- An add-on kit on the multimedia CAN (tylerharvey/Ioniq5_CAN) can start preconditioning. Not chosen: writes on the car's network.
- OBD-II BLE dongle: live SoC and battery temperatures, read-only. Still open for the user.
- ioniqforum.com sends automated readers to a TollBit paywall: do not try to read it.

**Next** (step 2, no car needed)
1. Charger database: a build script run weekly in GitHub Actions, IRVE (France) + OpenStreetMap `amenity=charging_station` (rest of Europe), written to a compact file bundled in the app. A small sanitized sample of each source goes in `fixtures/` before its parser (rule 2). Measure coverage against Open Charge Map before deciding on OCM. Geofabrik limits downloads: regions, two at a time, cached (`route-exam.yml` does it).
2. Plan through the bridge: route and charge in, stops out, shown as text on the Diagnostic screen (rule 6, whole chain before features).
3. Safe-spot file for points, same weekly build as the chargers; then habits, point chooser, distance check and correction in the core (port of `scripts/sim/sim_follow.py`), once routes and the on-device planner exist.

**Step 1, when the car is back** (user)
1. Preconditioning: battery cold, SoC above 25 %, option on, fast charger 30 min away or more, sent from myHyundai. If nothing starts, pick the same charger in the car's nav: if that heats, the send is the problem.
2. "Send test destination", confirm on the car's screen, send the line. Only the PIN control token and the route call are unproven. On `ko`: `send ko:pin` = PIN refused, `send ko:4002` = device id, other codes in `spa.rs`; reproduce in the mock or a core test first, fix, CI green (rule 7), then a new phone build.
3. Route follow: do two points and a charger arrive together; does a second send during guidance need a tap; does preconditioning still start with two points before the charger. Parked or with a passenger.
4. Once all `ok`: record sanitized real exchanges as fixtures next to the synthetic ones.
5. Already proven on 2026-11-04 09:32: "Check connection only" gave `auth ok · veh ok · soc 83 · send -` (registration, IDP login, fingerprint gate, CCS token, vehicle list, CCS2 charge from Hyundai's cache).

**The user's own history** (found 2027-01-01, nothing built yet)
- Hyundai's servers, with the login the app already has: `POST /api/v1/spa/vehicles/{id}/tripinfo` (per month or day: start time, minutes driven and idle, km, average and top speed of each trip) and `POST .../drvhistory` (30 days, per day: Wh in total, for the motor, climate, electronics and battery care, Wh recovered, km). Upstream `update_day_trip_info` and `_get_driving_info`, reading only. No charging session there.
- myHyundai's own export (an .xlsx, 90 days) already gives each trip: date, start and end, km, minutes, kWh used and kWh recovered. Enough for consumption, so reading `tripinfo` and `drvhistory` in the app is not needed for now. Read it with care: "used" already has the recovered energy taken off; some trips end after the next one starts, so a duration can be too long; no place, temperature, charge level or charging session.
- First comparison with `car.rs`, on motorway trips and without their route or weather: below the model in mild weather, about 10 % above it in winter. `Car::factor` stays at 1.0; until it is fitted, a winter plan may be too optimistic.
- An average speed cannot fit it, even with the towns known: on a long trip, steady driving and motorway plus jams differ by about half for the same distance and time. It takes the speed over time, with wind and temperature: the Data Act file if it is per minute, or the phone's own GPS during a drive.
- EU Data Act: the owner can ask hcm.dataprotection@hyundai-europe.com for battery, location, speed and powertrain data, in JSON, kept 90 days; every minute if the car speaks CCS 2.0, at the end of each drive otherwise. Charging sessions can be read from it.
- Use: `Car::factor`, charging times, warming time, and the legs that teach the nav's habits. This is personal data: it stays on the phone or the user's Mac, never in this public repo.

**Exit criterion (step 2):** reference trips coherent, plan computed in under 50 ms (both met on synthetic routes), on real chargers (not yet).

**Blockers:** none for step 2. Step 1 and the car tests wait for the car. Step 3 on the phone needs the user's Google Cloud project (billing card, key restricted to the app, daily quota below the free 5,000 traffic requests a month); core tests do not.
