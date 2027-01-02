# Chargers of Spain, Italy and Britain (step 2, when a trip needs it)

## Goal
Spain, Italy and Great Britain as well covered as France: a reachable site of 150 kW at least every 100 km on the reference trips.

## Sources
- **Spain:** official and free, no key, daily: DATEX II XML, `https://infocar.dgt.es/datex2/v3/miterd/EnergyInfrastructureTablePublication/electrolineras.xml` (found on nap.dgt.es on 2027-01-02, not downloaded yet; licence to read).
- **Italy:** the national platform (PUN) has a map and an app, no open file found. Open Charge Map is the candidate: free key, so the user's click.
- **Great Britain:** not looked at. Open Charge Map too.

## Steps
1. One sample of each source through a side branch, sanitized in `fixtures/chargers/`.
2. Test-first in `scripts/build-chargers.py`: a third source, compared with the map as the French base is (`SAME_AS_FRENCH_M`).
3. Coverage again on the trips to Madrid, Rome and Edinburgh.

## Done when
The goal is met on these trips, and `docs/reference/chargers.md` gives the new figures.

## Read
`docs/reference/chargers.md`, `scripts/build-chargers.py`; `scripts/topic.sh chargers`.
