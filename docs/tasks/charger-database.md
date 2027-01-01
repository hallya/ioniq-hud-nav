# Charger database (step 2)

## Goal
The planner works on real fast chargers, France and Europe, offline: a weekly GitHub Actions job builds one compact file, bundled in the app.

## What the core expects
`Charger { name, at, power_kw }` in `core/src/charger.rs`: one entry per station, `power_kw` is the highest DC power of one plug. The planner filters with `Wishes.min_power_kw` and was timed with 40,000 chargers.

## Sources
- **France:** the national base on data.gouv.fr, dataset `685965d0ab901919e14a4a1b` (published by transport.data.gouv.fr). Static file: resource `4ca78c71-4ea4-475d-bd3a-d4aef88f7bf8`, CSV, 127 MB, rebuilt every night, duplicates removed, Licence Ouverte 2.0, schema `etalab/schema-irve-statique` 2.3.1 (a v3 is in preparation). One row per charge point: group them into stations. Read on 2027-01-01.
- **Trap:** the older base (`5448d3e0c751df01f85d0572`, and its "data.gouv" twin) stops on 2026-12-31. Many pages still link to it.
- **Rest of Europe:** OpenStreetMap `amenity=charging_station`, from Geofabrik extracts. Its licence (ODbL) asks for a visible credit in the app. Starting point for the filter: `scripts/sim/chargers.py`.
- Open Charge Map: only if the measured coverage of the two others is not enough (probably needs a free key, so the user's click).

## Traps
- data.gouv.fr and Geofabrik are out of reach from the cloud shell (2027-01-02): only GitHub Actions can download. First run: bring back a few dozen rows, nothing else.
- Geofabrik limits downloads: regions, two at a time, cached, as `.github/workflows/route-exam.yml` does.
- A job that commits: never after a cancel, named files only, with a size limit (550 MB committed by mistake on 2027-01-01).
- Operators type the data by hand: expect powers in W, swapped coordinates, AC plugs marked as fast. Count what is dropped, and why.

## Steps
1. Small workflow on a side branch: download, keep a sample of each source, show columns and sizes. Sanitized samples in `fixtures/` (rule 2).
2. Build script, test-first on the samples: parse, filter, group into stations, merge both sources without doubles at the border, write the compact file.
3. Loader in the core, test-first; refuses a damaged or empty file.
4. Weekly workflow; fails if the count falls sharply from one week to the next.
5. Coverage against known motorway sites; then reference trips planned on the real file.

## Done when
- The file is built by CI, loaded by the core, and its size and count are written here.
- Reference trips (long, in France and abroad) give coherent stops in under 50 ms.
- STATE points to `docs/tasks/plan-in-app.md`.

## Read
`core/src/charger.rs`, `scripts/sim/chargers.py`, the download steps of `.github/workflows/route-exam.yml`; `scripts/topic.sh chargers sim`.
