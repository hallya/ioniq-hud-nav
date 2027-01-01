"""Throwaway: real routes between big cities, and the real detour to every charger beside them (OSRM demo server, 1 request a second)."""
import gzip, json, math, sys, time, urllib.request
M = 111195.08
CITIES = dict(paris=(48.8566, 2.3522), marseille=(43.2965, 5.3698), barcelona=(41.3874, 2.1686), milan=(45.4642, 9.19), lyon=(45.764, 4.8357), munich=(48.1351, 11.582), bordeaux=(44.8378, -0.5792), madrid=(40.4168, -3.7038), lille=(50.6292, 3.0573), hamburg=(53.5511, 9.9937), london=(51.5072, -0.1276), edinburgh=(55.9533, -3.1883), brest=(48.3904, -4.4861), rome=(41.9028, 12.4964))
TRIPS = ["paris-marseille", "marseille-paris", "paris-barcelona", "barcelona-paris", "paris-milan", "lyon-munich", "munich-lyon", "bordeaux-madrid", "lille-hamburg", "london-edinburgh", "paris-brest", "milan-rome"]
last = [0.0]
def osrm(points, more=""):
    url = "https://router.project-osrm.org/route/v1/driving/" + ";".join(f"{lon:.5f},{lat:.5f}" for lat, lon in points) + "?" + more
    for attempt in range(4):
        time.sleep(max(0, last[0] + 1.05 - time.time())); last[0] = time.time()
        try:
            q = urllib.request.Request(url, headers={"User-Agent": "ioniq-hud-nav check (github.com/hallya/ioniq-hud-nav)"})
            return json.loads(urllib.request.urlopen(q, timeout=60).read())["routes"][0]
        except Exception as e:
            print("retry", repr(e), file=sys.stderr); time.sleep(10 * (attempt + 1))
    return None
chargers = []
text = open(sys.argv[1], encoding="utf-8").read().split("sha256 ", 1)[1].split("\n", 1)[1]
for line in text.splitlines():
    la, lo, kw, side, name = line.split("\t"); chargers.append((int(la) / 1e5, int(lo) / 1e5, int(kw), side, name))
out = dict(trips={}, detours=[])
start = time.time()
for trip in TRIPS:
    a, b = trip.split("-")
    r = osrm([CITIES[a], CITIES[b]], "overview=full&geometries=geojson&annotations=distance,duration")
    if not r: print("::warning::no route", trip); continue
    line = [(p[1], p[0]) for p in r["geometry"]["coordinates"]]
    an = r["legs"][0]["annotation"]
    out["trips"][trip] = dict(points=line, distance=an["distance"], duration=an["duration"])
    print(trip, round(r["distance"] / 1000), "km", round(r["duration"] / 3600, 1), "h", len(line), "points", len(an["distance"]))
    driven = [0.0]
    for p, q in zip(line, line[1:]): driven.append(driven[-1] + math.hypot(q[0] - p[0], (q[1] - p[1]) * math.cos(math.radians(p[0]))) * M)
    cells = {}
    for i, (p, q) in enumerate(zip(line, line[1:])):
        for y in range(int((min(p[0], q[0]) - .012) // .02), int((max(p[0], q[0]) + .012) // .02) + 1):
            for x in range(int((min(p[1], q[1]) - .02) // .02), int((max(p[1], q[1]) + .02) // .02) + 1): cells.setdefault((y, x), []).append(i)
    found = []
    for c in chargers:
        if c[2] < 100: continue
        best = None; e = M * math.cos(math.radians(c[0]))
        for i in cells.get((int(c[0] // .02), int(c[1] // .02)), ()):
            (ax, ay), (bx, by) = [((q[1] - c[1]) * e, (q[0] - c[0]) * M) for q in (line[i], line[i + 1])]
            dx, dy = bx - ax, by - ay; s2 = dx * dx + dy * dy
            t = min(1, max(0, -(ax * dx + ay * dy) / s2)) if s2 else 0
            off = math.hypot(ax + t * dx, ay + t * dy)
            if best is None or off < best[0]: best = (off, driven[i] + t * (driven[i + 1] - driven[i]), dy * ax > dx * ay)
        if best and best[0] < 700 and 20000 < best[1] < driven[-1] - 20000: found.append((best, c))
    print(" ", len(found), "chargers within 700 m")
    def at(m):
        import bisect
        return line[min(len(line) - 1, bisect.bisect(driven, m))]
    for (off, along, left), c in sorted(found):
        if time.time() - start > 2700: break
        A, B = at(along - 8000), at(along + 8000)
        via, direct = osrm([A, c[:2], B], "overview=false"), None
        if not via: continue
        direct = out.setdefault("_d", {}).get((trip, round(along))) or osrm([A, B], "overview=false")
        out["detours"].append(dict(trip=trip, off=round(off), along=round(along), left=left, lat=c[0], lon=c[1], kw=c[2], side=c[3], name=c[4], via_m=via["distance"], via_s=via["duration"], direct_m=direct["distance"], direct_s=direct["duration"]))
out.pop("_d", None)
with gzip.open(sys.argv[2], "wt", encoding="utf-8") as g: json.dump(out, g, ensure_ascii=False)
print(len(out["detours"]), "detours")
