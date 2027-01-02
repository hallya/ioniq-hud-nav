# First real answer from Google (step 3)

## Goal
A real trip shows its alternatives on the phone, compared by arrival time, stops and arrival charge, on a map.

## Waits for the user
On console.cloud.google.com, he agreed to the card:
1. New project with a billing account, then turn on "Routes API".
2. Credentials, create an API key; restrict it to the iOS app `com.hallya.ioniqhudnav` and to Routes API.
3. Routes API, Quotas: `ComputeRoutes` requests a day, 30 (the free count is 1,000 a month).
4. New build on the iPhone (`scripts/ios-build.sh`), "Check connection only", paste the key, two addresses, "Compare routes", send the line.

The key goes in the app only, never in the chat.

## Then
- On `route ko:...`: the codes are in `docs/reference/google-routes.md`.
- Compare with Google Maps at the same minute: times, number of alternatives. Look at where the delay was put.
- Time of the plan on the iPhone: on the line, limit 50 ms a route.

## To settle
- Route through each planned stop and plan again if the detour is long: the charger file cannot know it (`docs/reference/chargers.md`).
- Valhalla on the phone (`Rallista/valhalla-mobile`), which step 4 needs to imitate the nav: size of the tiles for France and Europe, time for a few hundred routes, access to all costing options. Fallback: the user's NAS.
- MapKit is the fallback for routes. TomTom is out (licence).
- Departure from the iPhone's position, and a full-screen map.

## Done when
The user has seen a real comparison, and its figures hold against Google Maps.

## Read
`docs/reference/google-routes.md`; `scripts/topic.sh routes`.
