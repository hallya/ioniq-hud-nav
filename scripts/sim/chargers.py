"""Fast chargers (CCS, 100 kW or more, or a known fast network) from an OpenStreetMap extract.

  python3 chargers.py EXTRACT.osm.pbf OUT.json
"""
import json
import re
import sys

import osmium

FAST = re.compile(r"ionity|fastned|electra|tesla|total ?energies|allego|atlante|powerdot|izivia fast|engie vianeo", re.I)


def fast(t):
    if t.get("amenity") != "charging_station" or t.get("socket:type2_combo") == "no":
        return False
    kw = [float(m) for k in t if k.endswith("output") for m in re.findall(r"(\d+(?:\.\d+)?)\s*k", t[k], re.I)]
    if kw:
        return max(kw) >= 100
    return "socket:type2_combo" in t and any(FAST.search(t.get(k, "")) for k in ("operator", "network", "brand", "name"))


def main(src, out):
    found = []
    for o in osmium.FileProcessor(src).with_locations().with_filter(osmium.filter.KeyFilter("amenity")):
        t = dict(o.tags)
        if o.is_relation() or not fast(t):
            continue
        if o.is_node():
            lon, lat = o.lon, o.lat
        else:
            pts = [n for n in o.nodes if n.location.valid()]
            if not pts:
                continue
            lon, lat = sum(n.lon for n in pts) / len(pts), sum(n.lat for n in pts) / len(pts)
        found.append([round(lon, 6), round(lat, 6), t.get("brand") or t.get("network") or t.get("operator") or "fast charger"])
    if not found:
        sys.exit("chargers: none found")
    json.dump(found, open(out, "w"), ensure_ascii=False)
    print(len(found), "fast chargers")


main(*sys.argv[1:3])
