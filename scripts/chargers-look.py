"""Throwaway: keep the useful part of each source, to build the real script on it."""
import csv
import gzip
import json
import time
import urllib.parse
import urllib.request

with open("/tmp/fr.csv", encoding="utf-8-sig", newline="") as f, gzip.open("/tmp/out/fr.csv.gz", "wt", encoding="utf-8", newline="") as g:
    r = csv.DictReader(f)
    drop = {"contact_amenageur", "contact_operateur", "telephone_operateur", "num_pdl", "tarification", "siren_amenageur", "datagouv_dataset_id", "dataset_title", "datagouv_last_modified"}
    w = csv.DictWriter(g, [c for c in r.fieldnames if c not in drop], extrasaction="ignore")
    w.writeheader()
    w.writerows(x for x in r if x["prise_type_combo_ccs"] == "true" or float(x["puissance_nominale"] or 0) > 43)

B = "(35,-11,71.3,32)"
for name, q in {
    "ccs": 'nwr["amenity"="charging_station"][~"^socket:.*(combo|ccs)"~"."]' + B + ";out tags center;",
    "other": 'nwr["amenity"="charging_station"][~"output$"~"([5-9][0-9]|[1-9][0-9][0-9])"][!"socket:type2_combo"]' + B + ";out tags center;",
    "areas": 'wr["highway"~"^(services|rest_area)$"]' + B + ";out tags geom;",
}.items():
    t = time.time()
    req = urllib.request.Request("https://overpass-api.de/api/interpreter", urllib.parse.urlencode({"data": "[out:json][timeout:300][maxsize:1000000000];" + q}).encode(), {"User-Agent": "ioniq-hud-nav (github.com/hallya/ioniq-hud-nav)"})
    body = urllib.request.urlopen(req, timeout=400).read()
    d = json.loads(body)
    print(name, len(body), "bytes", round(time.time() - t, 1), "s", len(d["elements"]), d.get("remark"))
    with gzip.open(f"/tmp/out/{name}.json.gz", "wb") as g:
        g.write(body)
    time.sleep(5)
