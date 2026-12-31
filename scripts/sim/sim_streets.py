"""Same question on a real street network (Utrecht extract, OpenStreetMap) with the Valhalla engine."""
import json
import os
import random
import statistics as st
import sys

import valhalla
from shapely.geometry import LineString, Point

DATA = os.environ.get("SIM_DATA", "/tmp/hudnav-sim")
A = valhalla.Actor(f"{DATA}/valhalla.json")
KX, KY = 68500.0, 111250.0  # metres per degree at 52.1 N
BASE = {}
NAV = {"use_highways": 0.7, "maneuver_penalty": 15, "service_penalty": 60, "use_living_streets": 0.0}
STAND = [{}, {"use_highways": 1.0, "maneuver_penalty": 5}, {"use_highways": 0.2, "maneuver_penalty": 30}, {"top_speed": 90}]

def dec(s):
    out, i, la, lo = [], 0, 0, 0
    while i < len(s):
        for k in (0, 1):
            sh = r = 0
            while True:
                b = ord(s[i]) - 63; i += 1
                r |= (b & 31) << sh; sh += 5
                if b < 32: break
            d = ~(r >> 1) if r & 1 else r >> 1
            if k == 0: la += d
            else: lo += d
        out.append((lo / 1e6, la / 1e6))
    return out

def route(pts, opt, alt=0):
    q = {"locations": [{"lon": x, "lat": y, "type": "break"} for x, y in pts], "costing": "auto", "costing_options": {"auto": opt}, "directions_type": "none"}
    if alt: q["alternates"] = alt
    r = json.loads(A.route(json.dumps(q)))
    res = []
    for t in [r] + r.get("alternates", []):
        c = []
        for l in t["trip"]["legs"]:
            c += dec(l["shape"])
        res.append((LineString([(x * KX, y * KY) for x, y in c]), t["trip"]["summary"]["time"]))
    return res

def gaps(ref, other, tol=18, least=120):
    d = ref.difference(other.buffer(tol))
    parts = [g for g in (d.geoms if hasattr(d, "geoms") else [d]) if g.length > least]
    return sorted(((ref.project(Point(g.coords[0])), ref.project(Point(g.coords[-1])), g.length) for g in parts), key=lambda x: -x[2])

def xy(ref, s):
    p = ref.interpolate(s); return p.x / KX, p.y / KY

def drive(o, d, ref, at, opt):
    return route([o] + [xy(ref, s) for s in sorted(at)] + [d], opt)[0][0]

def choose(o, d, ref, opts, limit=10):
    at = []
    while len(at) < limit:
        worst = None
        for opt in opts:
            g = gaps(ref, drive(o, d, ref, at, opt))
            if g and (worst is None or g[0][2] > worst[2]): worst = g[0]
        if worst is None: break
        s = (worst[0] + worst[1]) / 2
        if any(abs(s - x) < 60 for x in at): break
        at.append(s)
    return at

def main(n, seed):
    rng, rows, tries = random.Random(seed), [], 0
    while len(rows) < n:
        tries += 1
        if tries > 50 and not rows:
            sys.exit("sim_streets: no route found in 50 tries, run fetch.sh first")
        o = (rng.uniform(5.035, 5.165), rng.uniform(52.045, 52.135)); d = (rng.uniform(5.035, 5.165), rng.uniform(52.045, 52.135))
        try:
            rs = route([o, d], BASE, 2)
        except Exception:
            continue
        ref = rs[rng.randrange(len(rs))][0]
        if len(rs) < 2 or not 6000 < ref.length < 25000: continue
        def score(at):
            p = drive(o, d, ref, at, NAV)
            miss = sum(g[2] for g in gaps(ref, p))
            return 1 - miss / ref.length, (p.length - ref.length) / 1000
        try:
            know, blind = choose(o, d, ref, [NAV]), choose(o, d, ref, STAND)
            rows.append(dict(km=ref.length / 1000, none=score([]), know=score(know), nk=len(know), blind=score(blind), nb=len(blind), two=score(blind[:2])))
        except Exception:
            continue
    good = lambda r, k: r[k][0] > 0.97 and abs(r[k][1]) < 0.5
    print(f"{n} town trips, median {st.median(r['km'] for r in rows):.0f} km")
    for k, t in (("none", "destination only"), ("two", "2 points, one send"), ("blind", "sliding, blind"), ("know", "if nav route were known")):
        print(f"{t:26s} same route {100*sum(good(r,k) for r in rows)/n:5.1f} %   extra > 0.5 km {100*sum(r[k][1] > .5 for r in rows)/n:4.1f} %")
    for k in ("nk", "nb"):
        v = sorted(r[k] for r in rows)
        print(k, "points median", st.median(v), "p90", v[int(.9 * n)], "max", v[-1], "| <=2:", round(100 * sum(x <= 2 for x in v) / n), "%")

main(int(sys.argv[1]), int(sys.argv[2]))
