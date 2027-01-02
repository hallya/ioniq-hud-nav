# Fast chargers of Europe, for the IONIQ 6 HUD Nav app

`chargers.txt` is rebuilt every week by `.github/workflows/chargers.yml` on the `main` branch, from:

- the French national base of charge points, consolidated by transport.data.gouv.fr, [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/);
- OpenStreetMap, © OpenStreetMap contributors, [ODbL 1.0](https://www.openstreetmap.org/copyright).

The file is a database derived from both, and is available under the ODbL 1.0. Format and rules: `scripts/build-chargers.py`. Powers are what this car can take there, not always what the sign says.

This branch has a single commit, replaced every week: do not base work on it.
