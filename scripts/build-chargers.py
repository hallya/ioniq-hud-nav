#!/usr/bin/env python3
"""Build the app's charger file: every public station in Europe where the user's
IONIQ 6 can take 50 kW or more, from the French national base and OpenStreetMap.

    python3 -I scripts/build-chargers.py IRVE.csv OSM.json OUT --built YYYY-MM-DD [--previous OLD]

IRVE.csv: consolidated file of transport.data.gouv.fr. OSM.json: Overpass answer
to scripts/chargers.overpassql. Both are typed by hand by thousands of people:
what is dropped is counted, with the reason. Stops if a source looks cut, or if
it lost more than a tenth of its stations since OLD.

OUT is text, one station a line after the header, read by core/src/charger.rs:
latitude and longitude in 1/100,000 of a degree, kW, access, name. Access is
empty in streets; on a motorway area, the side people drive on: R or L if only
the traffic passing on that side can enter, r or l if both directions can.
"""

import argparse
import collections
import csv
import hashlib
import json
import math
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path

MIN_KW = 50
MAX_KW = 1000  # above, it is watts or the total of the station
SOUTH, WEST, NORTH, EAST = 35, -11, 71.3, 32  # as in chargers.overpassql
METRES_PER_DEG = 111_195.08
SAME_STATION_M = 50  # two sides of a motorway are further apart
SAME_AS_FRENCH_M = 300  # both sources place by hand
IN_AREA_M = 60
OPPOSITE_M = 3000  # best on 12 real trips, see docs/reference/chargers.md
MAX_FALL = 0.9
CREDIT = (
    "Base nationale des IRVE (transport.data.gouv.fr), Licence Ouverte 2.0; "
    "© OpenStreetMap contributors, ODbL 1.0 (openstreetmap.org/copyright)"
)

COLUMNS = (
    "nom_operateur nom_enseigne nom_station id_station_itinerance implantation_station nbre_pdc puissance_nominale "
    "prise_type_2 prise_type_combo_ccs prise_type_chademo condition_acces restriction_gabarit "
    "consolidated_longitude consolidated_latitude"
).split()
STATION_ID = re.compile(r"[A-Z]{2}[A-Z0-9]{3}P\w+")
TRUCKS = re.compile(r"\b(milence|trucks?|camions?|poids[ -]lourds?|lkw)\b", re.I)
TRUCK_SIZE = re.compile(r"que du poids lourd|parking pl\b", re.I)
ONE_WAY = re.compile(r"\b(direction|sens)\b", re.I)
BOTH_WAYS = re.compile(r"\b(2|deux|both) (sens|directions)\b|bilat[ée]ral", re.I)
CLOSED = re.compile(r"corri-?door?\b", re.I)  # motorway network shut down in 2020, still on the map
CCS = re.compile(r"socket:(type2_combo|ccs|tesla_supercharger_ccs)(:output)?")


@dataclass(frozen=True)
class Station:
    lat: float
    lon: float
    kw: float
    name: str
    access: str = ""
    bare: bool = False  # the name is only the operator's


def metres(a, b):
    """Flat distance, good at the scale of a town. `a` and `b` are (lat, lon)."""
    return math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(a[0]))) * METRES_PER_DEG


def in_europe(lat, lon):
    return SOUTH <= lat <= NORTH and WEST <= lon <= EAST


def drives_left(lat, lon):
    """Great Britain and Ireland; the Channel leaves France and Belgium out."""
    return lon < 1.8 and lat > 51.05 or lon < 1.05 and lat > 50


def kilowatts(text):
    """The highest power in what people type: '50', '2x 150 kW, 1x 50kW', '50000'."""
    found = [float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?(?![\d.,]*\s*[VA]\b)", text)]
    found = [n / 1000 if n >= 5 * MAX_KW else n for n in found]
    return max((n for n in found if n <= MAX_KW), default=0)


def for_this_car(kw, operator):
    """Tesla's 250 kW cabinets stop at 500 V, where an 800 V Hyundai or Kia from
    before 2025 gets 97 to 100 kW (InsideEVs); its 500 kW ones go to 1000 V."""
    return min(kw, 100) if kw <= 250 and "tesla" in operator.casefold() else kw


def label(brand, detail):
    """'Tesla' and 'Bègles' make 'Tesla - Bègles'; 'IONITY GMBH' adds nothing to 'IONITY Vrigny'."""
    brand, detail = " ".join(brand.split()), " ".join(detail.split())
    said = next((w for w in brand.split() if len(w) > 3), brand)
    if not detail or said.casefold() in detail.casefold():
        return detail or brand
    return f"{brand} - {detail}"


class Grid:
    """Finds neighbours without comparing everything with everything."""

    CELL = 0.02  # degrees: over 700 m in the far north

    def __init__(self):
        self.cells = collections.defaultdict(list)

    def add(self, lat, lon, item):
        self.cells[int(lat // self.CELL), int(lon // self.CELL)].append(item)

    def near(self, lat, lon, reach=1):
        y, x = int(lat // self.CELL), int(lon // self.CELL)
        for dy in range(-reach, reach + 1):
            for dx in range(-reach, reach + 1):
                yield from self.cells.get((y + dy, x + dx), ())


def group(stations):
    """One entry per place: the strongest absorbs what stands around it."""
    kept, grid = [], Grid()
    for s in sorted(stations, key=lambda s: (-s.kw, s.name, s.lat, s.lon)):
        if all(metres((s.lat, s.lon), (k.lat, k.lon)) > SAME_STATION_M for k in grid.near(s.lat, s.lon)):
            kept.append(s)
            grid.add(s.lat, s.lon, s)
    return kept


def french(path, dropped):
    """One row per charge point; the rows of a station share its identifier."""
    points = collections.defaultdict(list)
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (rows.fieldnames or ())]
        if missing:
            sys.exit(f"build-chargers: the French base has no column {', '.join(missing)}")
        for r in rows:
            yes = {c for c in COLUMNS if r[c].strip().lower() == "true"}
            kw = french_kilowatts(r["puissance_nominale"], r["nbre_pdc"])
            # Some operators tick no plug, or the wrong one: above 100 kW only CCS is left.
            ccs = "prise_type_combo_ccs" in yes or kw >= 100 and "prise_type_chademo" not in yes
            try:
                place = float(r["consolidated_latitude"]), float(r["consolidated_longitude"])
            except ValueError:
                place = 0, 0
            # Ionity and Electra declare "Accès réservé" on public stations, so it is not enough.
            private = "réservé" in r["condition_acces"] and "réservé" in r["implantation_station"]
            if not ccs:
                dropped["no fast plug"] += 1
            elif kw < MIN_KW:
                dropped["weak"] += 1
            elif private:
                dropped["private"] += 1
            elif TRUCKS.search(r["nom_station"]) or TRUCK_SIZE.search(r["restriction_gabarit"]):
                dropped["trucks"] += 1
            elif not in_europe(*place):
                dropped["place"] += 1
            else:
                number = r["id_station_itinerance"].replace("*", "")
                brand = r["nom_enseigne"] or r["nom_operateur"]
                kw = for_this_car(kw, f"{brand} {r['nom_operateur']}")
                station = Station(*place, kw, label(brand, r["nom_station"]))
                points[number if STATION_ID.fullmatch(number) else place].append(station)
    stations = []
    for rows in points.values():
        (lat, lon), _ = collections.Counter((p.lat, p.lon) for p in rows).most_common(1)[0]
        best = max(rows, key=lambda p: (p.kw, p.name))
        stations.append(replace(best, lat=lat, lon=lon))
    return group(stations)


def french_kilowatts(power, points):
    try:
        kw = float(power.replace(",", "."))
        if kw >= 5 * MAX_KW:
            return kw / 1000
        return kw / max(int(points), 1) if kw > MAX_KW else kw
    except ValueError:
        return 0


def openstreetmap(elements, already, dropped):
    known = Grid()
    for s in already:
        known.add(s.lat, s.lon, s)
    stations = []
    for e in elements:
        t = e["tags"]
        at = e.get("center", e)
        if t.get("amenity") != "charging_station" or "lat" not in at:
            continue  # an area; some are also tagged as a station
        lat, lon = at["lat"], at["lon"]
        brand = t.get("brand") or t.get("operator") or t.get("network") or ""
        detail = t.get("name") or t.get("branch") or t.get("addr:city") or ""
        cars = t.get("motorcar")
        if t.get("access") in ("private", "no", "employees", "permit", "restricted"):
            dropped["private"] += 1
        elif cars in ("no", "private") or t.get("hgv") in ("designated", "only") and not cars:
            dropped["not for cars"] += 1
        elif TRUCKS.search(f"{t.get('name')} {t.get('branch')}") and cars != "yes":
            dropped["trucks"] += 1
        elif any(CLOSED.search(t.get(k, "")) for k in ("network", "brand", "operator")):
            dropped["closed network"] += 1
        elif osm_kilowatts(t) < MIN_KW:
            dropped["weak"] += 1
        elif any(metres((lat, lon), (s.lat, s.lon)) < SAME_AS_FRENCH_M for s in known.near(lat, lon)):
            dropped["already in the French base"] += 1
        else:
            kw = for_this_car(osm_kilowatts(t), f"{brand} {t.get('operator')}")
            stations.append(Station(lat, lon, kw, label(brand, detail), bare=not detail))
    return group(stations)


def osm_kilowatts(t):
    plug = max((kilowatts(v) for k, v in t.items() if CCS.fullmatch(k) and k.endswith("output")), default=0)
    if plug:
        return plug
    # The total of the station, alternating current included, says little: shared between its places.
    places = re.match(r"[1-9]\d*", t.get("capacity", ""))
    shared = kilowatts(t.get("charging_station:output", "")) / int(places[0]) if places else 0
    # Nine CCS plugs out of ten whose power is known give 50 kW or more.
    return max(shared, MIN_KW) if any(CCS.fullmatch(k) for k in t) else shared


class Area:
    """One outline of a service or rest area: list of (lat, lon)."""

    def __init__(self, name, ring):
        self.name, self.ring = name, ring
        lats, lons = [p[0] for p in ring], [p[1] for p in ring]
        self.centre = (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2

    def metres_to(self, p):
        """0 inside."""
        east = math.cos(math.radians(p[0]))
        flat = [((lon - p[1]) * east * METRES_PER_DEG, (lat - p[0]) * METRES_PER_DEG) for lat, lon in self.ring]
        inside, closest = False, math.inf
        for (ax, ay), (bx, by) in zip(flat, flat[1:] + flat[:1]):
            if (ay > 0) != (by > 0) and ax - ay * (bx - ax) / (by - ay) > 0:
                inside = not inside
            dx, dy = bx - ax, by - ay
            square = dx * dx + dy * dy
            share = min(1, max(0, -(ax * dx + ay * dy) / square)) if square else 0
            closest = min(closest, math.hypot(ax + share * dx, ay + share * dy))
        return 0 if inside else closest


def read_areas(elements):
    areas = []
    for e in elements:
        if "highway" not in e["tags"]:
            continue
        rings = [e["geometry"]] if "geometry" in e else [m.get("geometry") for m in e.get("members", ()) if m.get("role") == "outer"]
        for ring in rings:
            points = [(p["lat"], p["lon"]) for p in ring or () if p]
            if len(points) > 2:
                areas.append(Area(e["tags"].get("name", ""), points))
    return areas


def with_access(stations, areas):
    """Marks the stations of motorway areas, and which direction can enter them.

    An area with another one opposite serves its own side only; alone, it is
    often at a junction and open to both, unless the operator names a direction.
    """
    grid = Grid()
    for a in areas:
        # Listed wherever it reaches, since some are over a cell long.
        for cell in {(int(lat // grid.CELL), int(lon // grid.CELL)) for lat, lon in a.ring}:
            grid.cells[cell].append(a)
    result = []
    for s in stations:
        here = (s.lat, s.lon)
        around = [(a.metres_to(here), i, a) for i, a in enumerate(dict.fromkeys(grid.near(*here)))]
        area = min(around, default=(math.inf, 0, None))
        if area[0] > IN_AREA_M:
            result.append(s)
            continue
        area = area[2]
        # Outlines that touch are pieces of one area.
        opposite = any(
            metres(a.centre, area.centre) < OPPOSITE_M and min(area.metres_to(p) for p in a.ring) > 20
            for a in dict.fromkeys(grid.near(*area.centre, reach=2))
            if a is not area
        )
        side = "L" if drives_left(*here) else "R"
        one_way = not BOTH_WAYS.search(s.name) and (opposite or ONE_WAY.search(s.name))
        result.append(
            replace(
                s,
                access=side if one_way else side.lower(),
                name=label(s.name, area.name) if s.bare else s.name,
            )
        )
    return result


def write(path, built, counts, stations):
    lines = sorted(f"{s.lat * 1e5:.0f}\t{s.lon * 1e5:.0f}\t{int(s.kw)}\t{s.access}\t{s.name[:80]}" for s in stations)
    body = "".join(line + "\n" for line in lines).encode()
    head = ["hudnav-chargers 1", f"built {built}", *(f"{k} {n}" for k, n in counts.items()), f"credit {CREDIT}"]
    head.append(f"sha256 {hashlib.sha256(body).hexdigest()}")
    Path(path).write_bytes("".join(line + "\n" for line in head).encode() + body)


def check_fall(previous, counts):
    text = Path(previous).read_text(encoding="utf-8")
    for source, now in counts.items():
        before = re.search(rf"^{source} (\d+)$", text, re.M)
        if not before:
            sys.exit(f"build-chargers: {previous} does not say how many stations {source} had")
        if now < MAX_FALL * int(before[1]):
            sys.exit(f"build-chargers: {source} fell from {before[1]} to {now} stations, file not written")


def main():
    parser = argparse.ArgumentParser()
    for name in ("irve", "osm", "out", "--built", "--previous"):
        parser.add_argument(name, **({"required": True} if name == "--built" else {}))
    args = parser.parse_args()

    answer = json.loads(Path(args.osm).read_text(encoding="utf-8"))
    if "remark" in answer:  # Overpass reports its own failures with a success code
        sys.exit(f"build-chargers: Overpass says: {answer['remark']}")
    dropped = {"france": collections.Counter(), "osm": collections.Counter()}
    france = french(args.irve, dropped["france"])
    osm = openstreetmap(answer["elements"], france, dropped["osm"])
    counts = {"france": len(france), "osm": len(osm)}
    for source, reasons in dropped.items():
        for why, n in reasons.most_common():
            print(f"dropped {source}: {why}: {n}")
    print("stations:", ", ".join(f"{k} {n}" for k, n in counts.items()))
    if not all(counts.values()):
        sys.exit("build-chargers: a source gave no station")
    if args.previous:
        check_fall(args.previous, counts)
    stations = with_access(france + osm, read_areas(answer["elements"]))
    write(args.out, args.built, counts, stations)
    access = collections.Counter(s.access for s in stations)
    print(f"on motorway areas: {len(stations) - access['']}, of which one direction only: {access['R'] + access['L']}")
    print(f"file: {Path(args.out).stat().st_size} bytes")


if __name__ == "__main__":
    main()
