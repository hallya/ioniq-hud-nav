# Google Routes: what is asked, how the reply is read

Read for: `core/src/google.rs`, `core/src/route.rs`, the "Plan" section of the screen.

- One request a comparison: `computeRoutes`, leaving now, `TRAFFIC_AWARE_OPTIMAL`, alternatives (up to 3), traffic along the line, high-quality line. Addresses go as typed, Google finds them in the same request; the iPhone's region says in which country to look first.
- Cost: traffic along the line makes it "Compute Routes Enterprise": 1,000 free a month, then 15 USD per 1,000. Without it ("Pro", 5,000 free, 10 USD) the time in traffic is known only for the whole route. Each has its own free count, so re-checks on the road (step 6) can use the second. Checked on Google's price and SKU pages, 2027-01-01.
- No alternatives when the request has a stop in the middle.
- Key: typed in the app, kept in the Keychain, restricted to `com.hallya.ioniqhudnav` (sent as `X-Ios-Bundle-Identifier`) and to Routes API.
- Google's terms: the reply is used and shown, never written to disk (ephemeral session); "Google Maps" is written next to the result, untranslated; the route's warnings are shown.
- Reading the reply: steps give the length and the usual time of each road, intervals of the line say where it is slow or jammed, the route gives the time now. Sections add up to that time to the second. Zeros are left out by Google, as is the first index of the first interval.
  - Assumed: a jam costs three times what slow traffic does per second of free road, and moves at a tenth of the usual speed at worst; the rest of the delay is spread over the whole route.
  - Steps under 500 m are joined: with whole seconds, 60 m in 1 s is 216 km/h, which `Route::check` refuses.
  - A broken alternative is dropped, the others stay.
- Google gives no slope, temperature or wind: 10 °C, flat, no wind, written at the top of the comparison.
- Codes on the Diagnostic line (`route ko:...`): `key` unknown, `keyapp` restricted to another app, `service` API off, `billing`, `quota`, `noroute`, `format`, `http<n>`, `net<n>`. `google::advice` says what to do.
- Fixtures: `scripts/gen-google-fixtures.py`, synthetic, checked with `--check` against Google's own Python types (2027-01-02: every field, the field mask and the reasons of refusal exist). No real reply has been read yet.
