# Chargers: sources, file, access from a motorway

Read for: `scripts/build-chargers.py`, `core/src/charger.rs`, `.github/workflows/chargers.yml`, `core/examples/reference_trips.rs`.

## The file
- 32,395 stations on 2027-01-02 (10,442 from the French base, 21,953 from OpenStreetMap), 1.5 MB, 0.5 MB compressed, loaded in 10 ms. Everything of 50 kW or more for cars, one entry per place.
- Built on Sundays by `chargers.yml`, also when its code changes on `main`; published as the only commit of the `data` branch: `https://raw.githubusercontent.com/hallya/ioniq-hud-nav/data/chargers.txt`. The header carries the date, the counts, the credit to show in the app and a checksum the core verifies.
- A run stops, and last week's file stays, if Overpass reports an error, a French column is renamed, a source loses over a tenth of its stations, or a reference trip has no sensible plan. After a wanted fall: run it by hand with `accept_fall`.
- GitHub may switch off a weekly run after 60 days without activity in the repository.

## Sources
- **France:** data.gouv.fr dataset `685965d0ab901919e14a4a1b`, resource `4ca78c71-4ea4-475d-bd3a-d4aef88f7bf8`, 134 MB, nightly, Licence Ouverte 2.0. The older base (`5448d3e0c751df01f85d0572`) stopped on 2026-12-31. A v3 of the schema is in preparation.
- **Elsewhere:** OpenStreetMap through one Overpass query (42 MB, seconds), so no Geofabrik extract. ODbL: credit visible in the app, derived file under ODbL.

## What the data gets wrong, and the rule
| Seen | Rule |
| --- | --- |
| "Accès réservé" on every public Ionity and Electra site | private only if the place is also reserved to customers |
| 1,300 points of e-Totem, Bump and C4M with no CCS ticked; the map confirms them | 100 kW or more without CHAdeMO is CCS |
| 12800 (watts), 1200 (total of the station) | converted, or shared between the points |
| A French Tesla point placed near the Caspian Sea | place given by most rows of the station; outside Europe dropped |
| Truck-only sites | dropped by name, size field or `hgv` tag |
| CCS of unknown power on the map | counted as 50 kW |
| Tesla 250 kW | 100 kW: an 800 V Hyundai or Kia from before 2025 gets 97 to 100 kW there (InsideEVs); the 500 kW ones are kept |

Not known: which Superchargers outside France still refuse other makes.

## Access from a motorway
- 2,519 stations stand on a motorway area (`highway=services` or `rest_area`, 60 m). With another area within 3 km, or a direction in the name, only the near side enters (1,838). Alone, it is treated as open to both, the far side paying for an exit.
- Checked on 2027-01-02 against real detours: 1,268 cases: every charger of 100 kW or more within 700 m of 12 real routes between big cities, routed through by OSRM's public server.
  - One-way areas: 174 of 174 on the near side are reachable; of 166 on the far side, 152 cost over 5 km (often 20 to 50) and 14 are lost for nothing.
  - Areas taken as open to both: 7 of 34 on the far side are really out of reach.
  - Chargers in streets: 6.4 min and 3.6 km on average, median 5.4 min and 2.3 km, hardly depending on the straight distance; one in six costs over 5 km. Hence `EXIT_M` and `DETOUR_KMH`. Areas: 2.7 min, inside the 5 min lost at every stop.
- So the file is enough to plan, not to promise: once a route provider is there (step 3), route through each stop and plan again if the detour is long.

## Reference trips
12 trips of 570 to 1,037 km in `fixtures/trips/` (OSRM, no traffic, flat, 10 C, 90 % at departure): 1 to 20 ms each in CI, one or two stops of 300 kW or more, 6 to 21 min each. All 15 stops cost at most 3.1 km and 5.1 min by OSRM.

## Coverage
Largest stretch without a reachable site of 150 kW: about 40 km Paris-Marseille and Paris-Brest, 98 km Paris-Barcelona, 107 km Paris-Milan, 80 km Lyon-Munich, 59 km Lille-Hamburg. Thin: 196 km London-Edinburgh, 252 km Bordeaux-Madrid, 259 km Milan-Rome, where only 4 sites are known beside the road. Next sources: `docs/tasks/charger-coverage.md`.
