"""Throwaway: what the two charger sources really hold."""
import collections
import csv
import json
import random
import sys
import time
import urllib.parse
import urllib.request

random.seed(1)
C = collections.Counter


def show(title, rows):
    print(f"\n## {title}")
    for r in rows:
        print(r)


def france(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        cols = reader.fieldnames
    print(len(rows), "rows;", len(cols), "columns:", cols)
    for c in ("prise_type_combo_ccs", "prise_type_chademo", "condition_acces", "implantation_station", "station_deux_roues", "gratuit", "raccordement"):
        if c in cols:
            show(c, C(r[c] for r in rows).most_common(12))
    ccs = [r for r in rows if (r.get("prise_type_combo_ccs") or "").strip().lower() in ("true", "1", "vrai")]
    print("\nCCS rows", len(ccs))

    def kw(r):
        try:
            return float(r["puissance_nominale"].replace(",", "."))
        except ValueError:
            return None

    show("CCS powers", C(kw(r) for r in ccs).most_common(70))
    show("CCS powers, highest", sorted({kw(r) for r in ccs if kw(r) is not None})[-25:])
    show("powers with no CCS, above 43", C(kw(r) for r in rows if r not in () and (r.get("prise_type_combo_ccs") or "").lower() not in ("true", "1", "vrai") and (kw(r) or 0) > 43).most_common(25))
    fast = [r for r in ccs if (kw(r) or 0) >= 50]
    print("\nCCS >= 50 kW rows", len(fast), "ids", len({r["id_station_itinerance"] for r in fast}), "coords", len({r["coordonneesXY"] for r in fast}))
    show("fast: condition_acces", C(r["condition_acces"] for r in fast).most_common(8))
    show("fast: implantation", C(r["implantation_station"] for r in fast).most_common(12))
    show("fast: enseigne", C(r["nom_enseigne"] for r in fast).most_common(80))
    show("fast: gabarit", C(r["restriction_gabarit"] for r in fast).most_common(40))
    show("fast: horaires", C(r["horaires"] for r in fast).most_common(8))
    show("fast: most common station ids", C(r["id_station_itinerance"] for r in fast).most_common(12))
    show("fast: date_mise_en_service, latest", sorted(C(r["date_mise_en_service"] for r in fast).items())[-8:])
    show("fast: date_maj years", C(r["date_maj"][:4] for r in fast).most_common(10))
    show("fast: coordinates outside mainland France", [(r["coordonneesXY"], r["nom_station"], r["code_insee_commune"]) for r in fast if not inside(r)][:25])
    many = collections.defaultdict(set)
    for r in fast:
        many[r["id_station_itinerance"]].add(r["coordonneesXY"])
    show("fast: one id, several places", [(k, len(v), list(v)[:3]) for k, v in many.items() if len(v) > 1][:15])
    words = ("poids lourd", " pl ", "camion", "truck", "hgv")
    show("trucks", C((r["nom_station"], r["restriction_gabarit"]) for r in fast if any(w in (r["nom_station"] + " " + (r.get("observations") or "") + " " + r["restriction_gabarit"]).lower() + " " for w in words)).most_common(25))

    w = csv.DictWriter(sys.stdout, cols)
    print("\n## SAMPLE fast")
    w.writeheader()
    w.writerows(random.sample(fast, 12))
    print("\n## SAMPLE motorway")
    w.writerows(random.sample([r for r in fast if "aire " in r["nom_station"].lower()], 8))
    print("\n## SAMPLE two rows of one station")
    top = collections.defaultdict(list)
    for r in fast:
        top[r["id_station_itinerance"]].append(r)
    for g in random.sample([g for g in top.values() if 2 <= len(g) <= 4], 3):
        w.writerows(g)
    print("\n## SAMPLE slow")
    w.writerows(random.sample([r for r in rows if r not in fast[:0] and (kw(r) or 0) < 43], 4))
    print("\n## SAMPLE odd: power")
    w.writerows([r for r in ccs if kw(r) is None or kw(r) > 700 or kw(r) < 20][:10])
    print("\n## SAMPLE odd: place")
    w.writerows([r for r in fast if not inside(r)][:8])


def inside(r):
    try:
        lon, lat = json.loads(r["coordonneesXY"])
    except (ValueError, TypeError):
        return False
    return -5.3 < lon < 9.7 and 41.2 < lat < 51.2


def ask(query, label):
    for host in ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter"):
        t = time.time()
        try:
            q = urllib.request.Request(host, urllib.parse.urlencode({"data": query}).encode(), {"User-Agent": "ioniq-hud-nav (github.com/hallya/ioniq-hud-nav)"})
            body = urllib.request.urlopen(q, timeout=400).read()
            d = json.loads(body)
            print(label, host, len(body), "bytes", round(time.time() - t, 1), "s", len(d["elements"]), "elements", d.get("osm3s"), d.get("remark"))
            return d["elements"]
        except Exception as e:
            print("::warning::", label, host, round(time.time() - t, 1), "s", repr(e), getattr(e, "headers", None))
            time.sleep(15)
    return []


def osm():
    print(ask('[out:json][timeout:300];nwr["amenity"="charging_station"](35,-11,71.3,32);out count;', "count all"))
    found = ask('[out:json][timeout:300][maxsize:1000000000];nwr["amenity"="charging_station"][~"^socket:(type2_combo|tesla_supercharger|tesla_supercharger_ccs)"~"."](35,-11,71.3,32);out tags center;', "ccs")
    other = ask('[out:json][timeout:300][maxsize:1000000000];nwr["amenity"="charging_station"][~"output$"~"([5-9][0-9]|[1-9][0-9][0-9]) ?k"][!"socket:type2_combo"](35,-11,71.3,32);out tags center;', "output, no ccs")
    tags = [e["tags"] for e in found]
    show("types", C(e["type"] for e in found).items())
    show("keys", C(k for t in tags for k in t).most_common(90))
    show("output values", C(t["socket:type2_combo:output"] for t in tags if "socket:type2_combo:output" in t).most_common(90))
    rare = [v for v, n in C(t["socket:type2_combo:output"] for t in tags if "socket:type2_combo:output" in t).items() if n == 1]
    show("output values, rare", random.sample(rare, min(60, len(rare))))
    show("charging_station:output", C(t["charging_station:output"] for t in tags if "charging_station:output" in t).most_common(25))
    show("no power at all, by brand", C(t.get("brand") or t.get("network") or t.get("operator") for t in tags if not any("output" in k for k in t)).most_common(40))
    show("names", C(t.get("brand") or t.get("network") or t.get("operator") for t in tags).most_common(70))
    for k in ("access", "motor_vehicle", "motorcar", "hgv", "bus", "truck", "opening_hours", "socket:type2_combo", "disused", "operational_status", "maxpower"):
        show(k, C(t[k] for t in tags if k in t).most_common(12))
    show("keys of output, no ccs", C(k for e in other for k in e["tags"] if "output" in k).most_common(20))
    show("brands of output, no ccs", C(e["tags"].get("brand") or e["tags"].get("operator") for e in other).most_common(20))
    print("\n## SAMPLE osm")
    for e in random.sample(found, min(25, len(found))) + random.sample(other, min(6, len(other))):
        print(json.dumps(e, ensure_ascii=False))


{"france": lambda: france(sys.argv[2]), "osm": osm}[sys.argv[1]]()
