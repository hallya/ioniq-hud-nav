#!/usr/bin/env python3
"""Checks for scripts/build-chargers.py, on real rows of both sources.

    python3 -I scripts/test_build_chargers.py

Run by scripts/core-check.sh (CI too). fixtures/chargers/chargers.txt is what
the script makes of the samples; the core's loader is tested on that same file.
"""

import csv
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "build-chargers.py"
SAMPLES = ROOT / "fixtures" / "chargers"

spec = importlib.util.spec_from_file_location("build_chargers", SCRIPT)
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def read(text):
    """The file as {name: (lat, lon, kW, access)}, and its header."""
    head, body = {}, []
    for line in text.splitlines():
        if "sha256" in head:
            lat, lon, kw, access, name = line.split("\t")
            body.append((name, (int(lat) / 1e5, int(lon) / 1e5, int(kw), access)))
        else:
            key, _, value = line.partition(" ")
            head[key] = value
    assert len(dict(body)) == len(body), "two stations with one name in the samples"
    return head, dict(body)


class Whole(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.out = Path(self.dir.name) / "chargers.txt"

    def tearDown(self):
        self.dir.cleanup()

    def run_script(self, irve=SAMPLES / "irve.csv", osm=SAMPLES / "osm.json", *more):
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), str(irve), str(osm), str(self.out), "--built", "2027-01-02", *map(str, more)],
            capture_output=True,
            text=True,
        )

    def stations(self):
        run = self.run_script()
        self.assertEqual(run.returncode, 0, run.stderr)
        return read(self.out.read_text(encoding="utf-8"))

    def test_same_file_as_the_one_the_core_reads(self):
        self.stations()
        self.assertEqual(self.out.read_bytes(), (SAMPLES / "chargers.txt").read_bytes())

    def test_header(self):
        head, got = self.stations()
        text = self.out.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("hudnav-chargers 1\n"))
        self.assertEqual(head["built"], "2027-01-02")
        self.assertEqual((int(head["france"]), int(head["osm"])), (13, 12))
        self.assertEqual(len(got), 25)
        self.assertIn("OpenStreetMap", head["credit"])
        body = text.split("sha256 ", 1)[1].split("\n", 1)[1]
        self.assertEqual(head["sha256"], hashlib.sha256(body.encode()).hexdigest())

    def test_french_stations(self):
        _, got = self.stations()
        self.assertEqual(got["Tesla - Val-de-Meuse, France"], (47.9915, 5.5128, 100, ""), "the place most rows give")
        self.assertEqual(got["IONITY Vrigny"][2], 350, "'Accès réservé' also marks public networks")
        self.assertEqual(got["Kallista-Yaway - Breteuil"][2], 400, "neither 12800 W nor the total of the station")
        self.assertEqual(got["e-Totem - DASSIN Lemon Hôtel Avignon"][2], 150, "no plug ticked, but 150 kW")
        self.assertIn("DRIVECO - Alcobendas - Club El Estudiante", got, "French operators also list their sites abroad")
        self.assertEqual(sum("Chenôve" in n or "CHENOVE" in n for n in got), 1, "one place, two operators")
        for gone in ("Trucks", "Milence", "BRAY", "AC post", "TEST"):
            self.assertFalse([n for n in got if gone in n], gone)

    def test_openstreetmap_stations(self):
        _, got = self.stations()
        self.assertEqual(len([n for n in got if "Vémars" in n]), 2, "the French base has them already")
        self.assertEqual(got["Applegreen Electric - Warwick South"][2], 180)
        self.assertNotIn("Tesla Supercharger - Warwick - Southbound Supercharger", got, "25 m from a stronger one")
        self.assertEqual(got["EnBW Energie Baden-Württemberg AG"][2], 300, "the strongest of '2x 150 kW, 2x 300 kW'")
        self.assertEqual(got["Pod Point"][2], 50, "50000 W")
        self.assertEqual(got["Bergische Energie und Wasser GmbH"][2], 50, "a CCS plug of unknown power")
        self.assertEqual(got["edp Charge - ALM-00097/98"][2], 50, "202 kW for 4 places")
        self.assertIn("e-Totem - Mr. Bricolage Montguyon", got)
        for gone in ("LamA", "Vattenfall", "Powerdot", "Sodetrel", "Gateshead", "LKW"):
            self.assertFalse([n for n in got if gone in n], gone)

    def test_tesla_gives_this_car_less_than_it_says(self):
        for kw, gets in ((250, 100), (150, 100), (72, 72), (500, 500)):
            self.assertEqual(build.for_this_car(kw, "Tesla"), gets)
            self.assertEqual(build.for_this_car(kw, "TESLA SUPERCHARGER"), gets)
            self.assertEqual(build.for_this_car(kw, "IONITY"), kw)
        _, got = self.stations()
        self.assertEqual(got["Tesla Supercharger - Warwick - Northbound Supercharger"][2], 100)

    def test_motorway_areas(self):
        _, got = self.stations()
        access = {n: s[3] for n, s in got.items()}
        self.assertEqual(access["Fastned Aire de Vémars Est"], "R")
        self.assertEqual(access["Fastned Aire de Vémars Ouest"], "R")
        self.assertEqual(access["Electra A10 - Aire de Cézac (direction Paris)"], "R", "no area opposite, but the name says it")
        self.assertEqual(access["Applegreen Electric - Warwick South"], "L", "the British drive on the left")
        two_ways = next(n for n in got if "Chavanon" in n)
        self.assertEqual(access[two_ways], "r")
        self.assertEqual(access["IONITY Vrigny"], "")
        self.assertEqual(sorted(s for n, s in access.items() if "autostrom" in n.lower()), ["R", "R"])

    def test_counts_what_it_drops_and_why(self):
        report = self.run_script().stdout
        for why in ("trucks", "private", "place", "no fast plug"):
            self.assertRegex(report, rf"(?m)^dropped france: {why}: [1-9]")
        for why in ("private", "not for cars", "closed network", "weak", "already in the French base"):
            self.assertRegex(report, rf"(?m)^dropped osm: {why}: [1-9]")

    def test_a_cut_answer_stops_the_build(self):
        bad = Path(self.dir.name) / "osm.json"
        whole = json.loads((SAMPLES / "osm.json").read_text(encoding="utf-8"))
        bad.write_text(json.dumps({**whole, "remark": "runtime error: Query timed out"}), encoding="utf-8")
        run = self.run_script(SAMPLES / "irve.csv", bad)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("timed out", run.stderr)
        self.assertFalse(self.out.exists())

    def test_a_renamed_column_stops_the_build(self):
        bad = Path(self.dir.name) / "irve.csv"
        text = (SAMPLES / "irve.csv").read_text(encoding="utf-8")
        bad.write_text(text.replace("puissance_nominale", "puissance", 1), encoding="utf-8")
        run = self.run_script(bad)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("puissance_nominale", run.stderr)

    def test_a_sharp_fall_stops_the_build(self):
        self.stations()
        before = Path(self.dir.name) / "before.txt"
        text = self.out.read_text(encoding="utf-8")
        self.out.unlink()
        for counts, stops in (("france 14\nosm 13", False), ("france 20\nosm 12", True), ("france 13\nosm 20", True)):
            before.write_text(text.replace("france 13\nosm 12", counts), encoding="utf-8")
            run = self.run_script(SAMPLES / "irve.csv", SAMPLES / "osm.json", "--previous", before)
            self.assertEqual(run.returncode != 0, stops, (counts, run.stderr))
            self.assertEqual(self.out.exists(), not stops)
            self.out.unlink(missing_ok=True)


class Pieces(unittest.TestCase):
    def test_powers_as_people_type_them(self):
        for text, kw in {
            "150 kW": 150,
            "50": 50,
            "300 kW;150 kW": 300,
            "50kW;100kW;200kW": 200,
            "62,5 kW": 62.5,
            "50000": 50,
            "150000 W": 150,
            "22. kW": 22,
            "3x75+1x150kW": 150,
            "90 kW (one);180kW (1)": 180,
            "150 kW, 300 kW": 300,
            "1000 V": 0,
            "xx kW": 0,
            "fixme": 0,
            "": 0,
        }.items():
            self.assertEqual(build.kilowatts(text), kw, text)

    def test_a_station_absorbs_its_posts_but_not_the_other_side(self):
        def at(metres, kw):
            return build.Station(48 + metres / build.METRES_PER_DEG, 2.0, kw, f"{metres} m")

        got = build.group([at(0, 150), at(30, 300), at(70, 150), at(160, 150)])
        self.assertEqual(sorted(s.name for s in got), ["160 m", "30 m"])

    def test_an_area_names_a_station_without_a_name(self):
        outline = [(48.0, 2.0), (48.0, 2.002), (48.001, 2.002), (48.001, 2.0)]
        station = build.Station(48.0005, 2.001, 300, build.label("", ""), bare=True)
        got = build.with_access([station], [build.Area("Aire du Test", outline)])
        self.assertEqual((got[0].name, got[0].access), ("Aire du Test", "r"))

    def test_areas_up_to_3_km_apart_are_opposite(self):
        def area(name, north_m, east_m):
            lat, lon = 48 + north_m / build.METRES_PER_DEG, 2 + east_m / build.METRES_PER_DEG / 0.669
            return build.Area(name, [(lat, lon), (lat, lon + 0.002), (lat + 0.001, lon + 0.002), (lat + 0.001, lon)])

        station = build.Station(48.0005, 2.001, 300, "Station")
        for north, east, access in ((0, 250, "R"), (2800, 250, "R"), (3500, 250, "r"), (0, 155, "r")):
            got = build.with_access([station], [area("Here", 0, 0), area("There", north, east)])
            self.assertEqual(got[0].access, access, (north, east))

    def test_who_drives_on_the_left(self):
        for place, left in {
            (51.12, 1.31): True,  # Dover
            (53.35, -6.26): True,  # Dublin
            (50.37, -4.14): True,  # Plymouth
            (50.95, 1.86): False,  # Calais
            (49.64, -1.62): False,  # Cherbourg
            (51.22, 2.91): False,  # Ostend
            (48.39, -4.49): False,  # Brest
        }.items():
            self.assertEqual(build.drives_left(*place), left, place)

    def test_the_sample_has_no_contact(self):
        with open(SAMPLES / "irve.csv", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                self.assertNotIn("@", "".join(row.values()))
                self.assertEqual(row["telephone_operateur"] + row["num_pdl"], "")


if __name__ == "__main__":
    unittest.main()
