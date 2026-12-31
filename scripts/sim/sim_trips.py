"""100 real trips in France: does the car's nav follow the route we choose?

Trips join real cities and stop at real fast chargers (OpenStreetMap). Valhalla plays Google.
OSRM, an unrelated engine with its own speeds, plays the car's nav. The app never sees OSRM:
it places its points with Valhalla variants only, as the real app cannot see the nav's route.

Each charging leg is run three times:
  clear    the chosen route is the normal fastest one
  jam      about 8 km of the normal route are blocked, the chosen route goes around, the nav does not know
  variant  the chosen route is one of the planner's alternatives, on another road for 30 % of the way or more

  python3 sim_trips.py DATA_DIR OUT_DIR [--check] [--trips 100] [--jobs 4] [--osrm http://127.0.0.1:5000]
"""
import argparse
import json
import math
import random
import statistics as st
import urllib.request
from multiprocessing import Pool
from pathlib import Path

from shapely import STRtree
from shapely.geometry import LineString, Point

CITIES = {
    "Paris": (2.3522, 48.8566), "Lyon": (4.8357, 45.7640), "Marseille": (5.3698, 43.2965), "Toulouse": (1.4442, 43.6047),
    "Nice": (7.2620, 43.7102), "Nantes": (-1.5536, 47.2184), "Montpellier": (3.8767, 43.6108), "Strasbourg": (7.7521, 48.5734),
    "Bordeaux": (-0.5792, 44.8378), "Lille": (3.0573, 50.6292), "Rennes": (-1.6778, 48.1173), "Reims": (4.0317, 49.2583),
    "Le Havre": (0.1079, 49.4944), "Grenoble": (5.7245, 45.1885), "Dijon": (5.0415, 47.3220), "Angers": (-0.5632, 47.4784),
    "Brest": (-4.4861, 48.3904), "Le Mans": (0.1996, 48.0061), "Clermont-Ferrand": (3.0870, 45.7772), "Tours": (0.6848, 47.3941),
    "Limoges": (1.2611, 45.8336), "Amiens": (2.3023, 49.8941), "Metz": (6.1757, 49.1193), "Perpignan": (2.8954, 42.6887),
    "Besancon": (6.0241, 47.2378), "Orleans": (1.9093, 47.9030), "Rouen": (1.0993, 49.4432), "Mulhouse": (7.3359, 47.7508),
    "Caen": (-0.3707, 49.1829), "Nancy": (6.1844, 48.6921), "Avignon": (4.8055, 43.9493), "Poitiers": (0.3404, 46.5802),
    "La Rochelle": (-1.1508, 46.1603), "Annecy": (6.1294, 45.8992), "Pau": (-0.3708, 43.2951), "Biarritz": (-1.5586, 43.4832),
    "Chambery": (5.9178, 45.5646), "Troyes": (4.0744, 48.2973), "Bourges": (2.3988, 47.0810), "Valence": (4.8924, 44.9334),
}
# What the nav plausibly does, most likely first: the plain fastest route settles its points before the others.
STAND = [{}, {"use_highways": 1.0}, {"maneuver_penalty": 30}, {"top_speed": 110}]
SCENES = ("clear", "jam", "variant")
LEG_KM, NEAR_M, ENDS_M, SHIFT_M = 200, 1500, 2000, 6
RIGHT_M = 10  # points go this far to the right of the road, away from the opposite carriageway
A = OSRM = None


def crow(a, b):
    return math.hypot((a[0] - b[0]) * 111.32 * math.cos(math.radians((a[1] + b[1]) / 2)), (a[1] - b[1]) * 110.57)


def decode(s):
    out, i, la, lo = [], 0, 0, 0
    while i < len(s):
        for k in (0, 1):
            sh = r = 0
            while True:
                b = ord(s[i]) - 63
                i += 1
                r |= (b & 31) << sh
                sh += 5
                if b < 32:
                    break
            d = ~(r >> 1) if r & 1 else r >> 1
            if k == 0:
                la += d
            else:
                lo += d
        out.append((lo / 1e6, la / 1e6))
    return out


class Frame:
    """Local metres around a leg."""

    def __init__(self, lat):
        self.kx, self.ky = 111320 * math.cos(math.radians(lat)), 110570

    def line(self, pts):
        return LineString([(x * self.kx, y * self.ky) for x, y in pts])

    def lonlat(self, p):
        return p.x / self.kx, p.y / self.ky


def valhalla_route(pts, opt, blocked=(), alternates=0):
    q = {"locations": [{"lon": x, "lat": y, "type": "break"} for x, y in pts], "costing": "auto",
         "costing_options": {"auto": opt}, "directions_type": "none"}
    if blocked:
        q["exclude_polygons"] = [[[x + 80 / 78000 * math.cos(t), y + 80 / 110570 * math.sin(t)]
                                  for t in (k * math.pi / 2 for k in range(5))] for x, y in blocked]
    if alternates:
        q["alternates"] = alternates
    res = json.loads(A.route(json.dumps(q)))
    trips = [t["trip"] for t in (res, *res.get("alternates", []))]
    out = [([p for leg in t["legs"] for p in decode(leg["shape"])], t["summary"]["time"] / 60) for t in trips]
    return out if alternates else out[0]


def osrm_route(pts):
    url = f"{OSRM}/route/v1/driving/" + ";".join(f"{x:.6f},{y:.6f}" for x, y in pts)
    with urllib.request.urlopen(url + "?overview=full&geometries=polyline6&continue_straight=true", timeout=60) as r:
        return decode(json.load(r)["routes"][0]["geometry"])


def gaps(ref, other, tol=30, least=400):
    """Stretches of ref that other does not drive, longest first; the ends in town do not count."""
    d = ref.difference(other.buffer(tol))
    out = []
    for g in getattr(d, "geoms", [d]):
        if g.is_empty or g.length < least:
            continue
        s, e = sorted((ref.project(Point(g.coords[0])), ref.project(Point(g.coords[-1]))))
        s, e = max(s, ENDS_M), min(e, ref.length - ENDS_M)
        if e - s >= least:
            out.append((s, e))
    return sorted(out, key=lambda x: x[0] - x[1])


def beside(ref, s, right=RIGHT_M):
    """A point next to ref at distance s, on the right-hand side of travel."""
    p, q = ref.interpolate(max(0, s - 15)), ref.interpolate(min(ref.length, s + 15))
    d, m = math.hypot(q.x - p.x, q.y - p.y) or 1, ref.interpolate(s)
    return Point(m.x + right * (q.y - p.y) / d, m.y - right * (q.x - p.x) / d)


def turn(a, b):
    return abs((a - b + 180) % 360 - 180)


def clear_spot(ref, frame, s, e, around=0.5):
    """Where to put a point between s and e: near `around` (0 to 1), where no other road is close.

    Another road next to the point (opposite carriageway, crossing, ramp) is what can catch it by mistake.
    """
    best = None
    for k in range(13):
        at = s + (e - s) * (around + 0.02 * ((k + 1) // 2) * (-1) ** k)
        lon, lat = frame.lonlat(beside(ref, at))
        p, q = ref.interpolate(max(0, at - 15)), ref.interpolate(min(ref.length, at + 15))
        way = math.degrees(math.atan2(q.x - p.x, q.y - p.y)) % 360
        found = json.loads(A.locate(json.dumps({"locations": [{"lon": lon, "lat": lat, "radius": 70}], "costing": "auto", "verbose": True})))
        edges = found[0].get("edges") or []
        others = [x["distance"] for x in edges if turn(x["heading"], way) > 25 and not (turn(x["heading"], way) > 155 and x["distance"] < RIGHT_M + 4)]
        room = min([70, *others])
        if best is None or room > best[0] + 10:
            best = (room, at)
        if room >= 40:
            break
    return best[1]


def choose(ref, frame, a, b, stand, limit, careful=True):
    """Points in order of importance: the first stand-in's needs are settled before the next one's."""
    at = []
    for i, opt in enumerate(stand):
        while len(at) < limit:
            via = [frame.lonlat(beside(ref, s, RIGHT_M if careful else 0)) for s in sorted(at)]
            g = [(x, y) for x, y in gaps(ref, frame.line(valhalla_route([a, *via, b], opt)[0]), least=400 if i == 0 else 10_000)
                 if not any(x - 300 < z < y + 300 for z in at)]
            if not g:
                break
            at.append(clear_spot(ref, frame, *g[0]) if careful else (g[0][0] + g[0][1]) / 2)
    return at


def lock(ref, frame, a, b):
    """Two points: when one is enough for the plain fastest route, use both to hold the nav on that stretch."""
    g = gaps(ref, frame.line(valhalla_route([a, b], {})[0]))
    if not g:
        return []
    (s, e), at = g[0], choose(ref, frame, a, b, STAND[:1], 2)
    if len(at) == 1 and e - s > 4000:
        return [clear_spot(ref, frame, s, e, 0.3), clear_spot(ref, frame, s, e, 0.7)]
    return at


def run_leg(job):
    a, b, scene, seed, meta = job
    rng = random.Random(seed)
    frame = Frame((a[1] + b[1]) / 2)
    try:
        normal = frame.line(valhalla_route([a, b], {})[0])
        blocked = []
        if scene == "jam":
            c = rng.uniform(0.25, 0.75) * normal.length
            blocked = [frame.lonlat(normal.interpolate(c + k)) for k in (-4000, 0, 4000)]
        if scene == "variant":
            others = []
            for pts, minutes in valhalla_route([a, b], {}, alternates=3)[1:]:
                line = frame.line(pts)
                if sum(e - s for s, e in gaps(line, normal)) > 0.3 * line.length:
                    others.append((minutes, pts))
            if not others:
                return dict(meta, scene=scene, skipped="no alternative")
            minutes, pts = min(others)
        else:
            pts, minutes = valhalla_route([a, b], {}, blocked)
        ref = frame.line(pts)
        jams = [Point(x * frame.kx, y * frame.ky) for x, y in blocked]

        def score(at, right=RIGHT_M):
            shift = [(rng.gauss(0, SHIFT_M), rng.gauss(0, SHIFT_M)) for _ in at]
            via = [beside(ref, s, right) for s in sorted(at)]
            via = [frame.lonlat(Point(p.x + dx, p.y + dy)) for p, (dx, dy) in zip(via, shift)]
            nav = frame.line(osrm_route([a] + via + [b]))
            g = gaps(ref, nav)
            miss = sum(e - s for s, e in g)
            extra = (nav.length - ref.length) / 1000
            hit = any(nav.distance(j) < 60 for j in jams)
            return dict(share=round(1 - miss / ref.length, 4), extra=round(extra, 2), jam=hit, via=[[round(v, 5) for v in p] for p in via],
                        ok=miss < 0.03 * ref.length and extra < 2 and not hit)

        plain = choose(ref, frame, a, b, STAND[:1], 8)
        held = lock(ref, frame, a, b)
        naive = choose(ref, frame, a, b, STAND[:1], 2, careful=False)
        res = dict(meta, scene=scene, km=round(ref.length / 1000, 1), min=round(minutes), normal_km=round(normal.length / 1000, 1), points=len(plain),
                   none=score([]), two=score(plain[:2]), slide=score(plain), lock=score(held), naive=score(naive, 0))
        res["line"] = [[round(v, 4) for v in frame.lonlat(Point(c))] for c in ref.simplify(150).coords]
        return res
    except Exception as e:  # one leg that cannot be routed must not stop the run, it is counted
        return dict(meta, scene=scene, error=f"{type(e).__name__}: {str(e)[:120]}")


def pick_trips(n, seed=2026, avoid=()):
    rng = random.Random(seed)
    pairs = [(x, y) for x in CITIES for y in CITIES if x != y and 110 < crow(CITIES[x], CITIES[y]) < 700]
    rng.shuffle(pairs)
    used, seen, out = dict.fromkeys(CITIES, 0), {frozenset(t) for t in avoid}, []
    cap = math.ceil(2 * n / len(CITIES)) + 2
    for x, y in pairs:
        if frozenset((x, y)) in seen or used[x] >= cap or used[y] >= cap:
            continue
        seen.add(frozenset((x, y)))
        used[x] += 1
        used[y] += 1
        out.append((x, y))
        if len(out) == n:
            break
    return out


def split(trip, tree, stations):
    """Cut a trip at real fast chargers close to the road, about every LEG_KM."""
    x, y = trip
    a, b = CITIES[x], CITIES[y]
    frame = Frame((a[1] + b[1]) / 2)
    road = frame.line(valhalla_route([a, b], {})[0])
    near = []
    for s in {int(i) for i in tree.query(LineString([(p[0] / frame.kx, p[1] / frame.ky) for p in road.coords]).buffer(0.03))}:
        lon, lat, name = stations[s]
        p = Point(lon * frame.kx, lat * frame.ky)
        if road.distance(p) < NEAR_M:
            near.append((road.project(p), road.distance(p), lon, lat, name))
    stops, last = [], 0.0
    while road.length - last > (LEG_KM + 40) * 1000:
        ok = [n for n in near if last + 130_000 < n[0] < last + 230_000] or [n for n in near if last + 60_000 < n[0] < last + 300_000]
        if not ok:
            break
        best = min(ok, key=lambda n: n[1] + abs(n[0] - last - LEG_KM * 1000) / 40)
        stops.append((best[2], best[3], best[4]))
        last = best[0]
    names = [(a[0], a[1], x), *stops, (b[0], b[1], y)]
    return list(zip(names, names[1:]))


def init(data, osrm):
    global A, OSRM
    import valhalla
    A, OSRM = valhalla.Actor(f"{data}/valhalla.json"), osrm


def pct(rows, f):
    return 100 * sum(map(f, rows)) / len(rows) if rows else float("nan")


def report(rows, trips):
    skipped, bad = [r for r in rows if "skipped" in r], [r for r in rows if "error" in r]
    good = [r for r in rows if "error" not in r and "skipped" not in r]
    legs = len({(r["trip"], r["leg"]) for r in rows})
    out = [f"{len(trips)} trips, {legs} charging legs, {len(good)} runs, median leg {st.median(r['km'] for r in good):.0f} km. "
           f"{len(skipped)} legs have no alternative road, {len(bad)} runs could not be routed.", "",
           "Runs where the nav drives the chosen route (97 % of it, less than 2 km extra, outside the jam):", "",
           "| Scene | Runs | Charger only | Up to 2 points | As many as needed (sliding) | Points needed: median, p90, max | 2 are enough |",
           "| --- | --- | --- | --- | --- | --- | --- |"]
    for sc in (*SCENES, "all"):
        g = [r for r in good if sc in (r["scene"], "all")]
        if not g:
            continue
        p = sorted(r["points"] for r in g)
        out.append(f"| {sc} | {len(g)} | " + " | ".join(f"{pct(g, lambda r: r[k]['ok']):.0f} %" for k in ("none", "two", "slide"))
                   + f" | {st.median(p):.0f}, {p[int(.9 * len(p))]}, {p[-1]} | {pct(g, lambda r: r['points'] <= 2):.0f} % |")
    out += ["", "Average share of the chosen route driven, and runs that still drive into the jam:", "",
            "| Scene | Charger only | Up to 2 points | Sliding | In the jam: charger only | up to 2 points | sliding |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for sc in SCENES:
        g = [r for r in good if sc == r["scene"]]
        if g:
            out.append(f"| {sc} | " + " | ".join(f"{100 * st.mean(r[k]['share'] for r in g):.0f} %" for k in ("none", "two", "slide")) + " | "
                       + " | ".join(f"{pct(g, lambda r: r[k]['jam']):.0f} %" if sc == "jam" else "-" for k in ("none", "two", "slide")) + " |")
    far = lambda k: sum(r[k]["extra"] > 5 and r["points"] > 0 for r in good)
    out += ["", f"More than 5 km extra, on {sum(r['points'] > 0 for r in good)} runs with points: {far('two')} with points beside the road at a clear spot, "
            f"{far('naive')} with points on the middle of the road, anywhere.",
            "Runs that follow, up to 2 points: " + "; ".join(f"{sc} {name} {pct([r for r in good if r['scene'] == sc], lambda r: r[k]['ok']):.0f} %"
                                                        for sc in SCENES[1:] for k, name in (("naive", "anywhere"), ("two", "clear spot"), ("lock", "both on the main stretch"))) + "."]
    return "\n".join(out)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data")
    p.add_argument("out")
    p.add_argument("--trips", type=int, default=100)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--check", action="store_true", help="other trips than the ones the method was tuned on")
    p.add_argument("--osrm", default="http://127.0.0.1:5000")
    a = p.parse_args()
    init(a.data, a.osrm)
    stations = json.load(open(f"{a.data}/chargers.json"))
    tree = STRtree([Point(s[0], s[1]) for s in stations])
    trips, jobs = pick_trips(a.trips), []
    if a.check:
        trips = pick_trips(a.trips, 2027, trips)
    for t, trip in enumerate(trips):
        for k, (u, v) in enumerate(split(trip, tree, stations)):
            for i, scene in enumerate(SCENES):
                jobs.append((u[:2], v[:2], scene, 1000 * t + 10 * k + i + 10**6 * a.check, dict(trip=f"{trip[0]} - {trip[1]}", leg=k + 1, start=u[2], end=v[2])))
    print(f"{len(trips)} trips, {len(jobs)} runs, {len(stations)} fast chargers", flush=True)
    with Pool(a.jobs, init, (a.data, a.osrm)) as pool:
        rows = []
        for r in pool.imap_unordered(run_leg, jobs, chunksize=2):
            rows.append(r)
            if len(rows) % 100 == 0:
                print(len(rows), "done", flush=True)
    rows.sort(key=lambda r: (r["trip"], r["leg"], r["scene"]))
    Path(a.out).mkdir(parents=True, exist_ok=True)
    Path(a.out, "runs.json").write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
    text = report(rows, trips)
    Path(a.out, "summary.md").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
