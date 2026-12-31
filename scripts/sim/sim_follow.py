"""How reliable can the route follow get? Same real trips as sim_trips.py, better methods, three different navs.

Valhalla plays Google: it chooses the route, and its times plus the simulated traffic are the truth.
The car's nav is played by OSRM, by OSRM with other habits, or by GraphHopper. The app never sees the nav that is
being tested: it guesses with Valhalla variants and with the engine of the other family.

Methods, each one on top of the previous one:
  none   charger only
  two    sim_trips.py: at most two points, against the plain fastest route
  best   at most two points, searched so that every guessed nav follows, 6 m map errors included
  check  the driver compares the distance the car shows with the app's; if it is off, the app sends other points
  loop   the phone sees the car leave the route, computes the best route from there and sends it again

Traffic: jam = 8 km that cost 30 min more; slow = the normal road costs enough for another road to win by 10 min.
"Good" = less than 2 min lost against the chosen route, traffic included.

  python3 sim_follow.py DATA_DIR OUT_DIR --nav osrm|osrm2|gh [--check] [--trips 100] [--jobs 4]
"""
import argparse
import itertools
import json
import math
import random
import statistics as st
import urllib.request
from multiprocessing import Pool
from pathlib import Path

import sim_trips as T
from shapely import STRtree
from shapely.geometry import LineString, Point
from shapely.ops import substring

URL = {"osrm": "http://127.0.0.1:5000", "osrm2": "http://127.0.0.1:5001", "gh": "http://127.0.0.1:8989"}
GUESS = [{}, {"use_highways": 1.0, "top_speed": 110}, {"use_highways": 0.25}, {"maneuver_penalty": 40}]
SCENES = ("clear", "jam", "slow")
METHODS = ("none", "two", "best", "check", "loop")
JAM_MIN, SLOW_GAIN, GOOD_MIN = 30, 10, 2
OFF_M, SEEN_M, REACT_M = 80, 400, 600  # off the route by 80 m for 400 m, then 600 m to compute, send and accept
MAX_SENDS = 8


def http(url):
    with urllib.request.urlopen(url, timeout=90) as r:
        return json.load(r)


def nav_route(nav, pts, head=None):
    """Route of one engine through pts, as lon/lat."""
    if nav == "gh":
        q = "&".join(f"point={y:.6f},{x:.6f}" for x, y in pts)
        if head is not None:
            q += f"&heading={head:.0f}"
        p = http(f"{URL['gh']}/route?{q}&profile=car&instructions=false&points_encoded=false&pass_through=true&ch.disable=true")
        return [tuple(c[:2]) for c in p["paths"][0]["points"]["coordinates"]]
    q = ";".join(f"{x:.6f},{y:.6f}" for x, y in pts) + "?overview=full&geometries=polyline6&continue_straight=true"
    if head is not None:
        q += f"&bearings={head:.0f},45" + ";" * (len(pts) - 1)
    return T.decode(http(f"{URL[nav]}/route/v1/driving/{q}")["routes"][0]["geometry"])


def plan(pts, opt, avoid=(), head=None, alternates=0):
    """Valhalla: [(points, minutes)], best first."""
    q = {"locations": [{"lon": x, "lat": y, "type": "break"} for x, y in pts], "costing": "auto",
         "costing_options": {"auto": opt}, "directions_type": "none"}
    if head is not None:
        q["locations"][0].update(heading=round(head) % 360, heading_tolerance=45)
    if avoid:
        q["exclude_polygons"] = [[[x + 60 / 78000 * math.cos(t), y + 60 / 110570 * math.sin(t)]
                                  for t in (k * math.pi / 2 for k in range(5))] for x, y in avoid]
    if alternates:
        q["alternates"] = alternates
    res = json.loads(T.A.route(json.dumps(q)))
    trips = [t["trip"] for t in (res, *res.get("alternates", []))]
    return [([p for leg in t["legs"] for p in T.decode(leg["shape"])], t["summary"]["time"] / 60) for t in trips]


def matched(pts, how):
    q = {"shape": [{"lon": x, "lat": y} for x, y in pts], "costing": "auto", "shape_match": how, "directions_type": "none"}
    t = json.loads(T.A.trace_route(json.dumps(q)))["trip"]["summary"]
    return t["time"] / 60, t["length"]


def minutes_of(pts, most=400):
    """(minutes, km that could not be matched) the planner gives to a path it did not choose.

    The matcher may silently return the time of a small part only, so every piece must have the right length.
    A piece that does not is cut in two; the last crumbs count at 50 km/h.
    """
    km = sum(T.crow(p, q) for p, q in zip(pts, pts[1:]))
    if len(pts) <= most:
        for how in ("edge_walk", "map_snap"):
            try:
                m, length = matched(pts, how)
            except Exception:
                continue
            if abs(length - km) < 0.03 + 0.01 * km:
                return m, 0
    if len(pts) <= 3 or km < 0.15:
        return km / 50 * 60, km
    mid = len(pts) // 2
    (m1, k1), (m2, k2) = minutes_of(pts[:mid + 1], most), minutes_of(pts[mid:], most)
    return m1 + m2, k1 + k2


class World:
    """One charging leg, its traffic and its chosen route."""

    def __init__(self, a, b, scene, rng):
        self.a, self.b, self.rng = a, b, rng
        self.f = T.Frame((a[1] + b[1]) / 2)
        pts, base = plan([a, b], {})[0]
        normal = self.f.line(pts)
        self.avoid, self.slow, self.rate, self.why = [], None, 0, None
        if scene == "jam":
            c = rng.uniform(0.25, 0.75) * normal.length
            self.slow, self.rate = substring(normal, c - 4000, c + 4000), JAM_MIN / 8000
            self.avoid = [self.f.lonlat(self.slow.interpolate(k * 800)) for k in range(11)]
            pts, m = plan([a, b], {}, self.avoid)[0]
            if m - base > JAM_MIN - 3:
                self.why = "sitting in the jam is as fast"
        elif scene == "slow":
            others = []
            for p, m in plan([a, b], {}, alternates=3)[1:]:
                line = self.f.line(p)
                if sum(e - s for s, e in T.gaps(line, normal)) > 0.3 * line.length:
                    others.append((m, p, line))
            if not others:
                self.why = "no alternative"
                return
            m, pts, line = min(others, key=lambda o: o[0])
            self.slow = normal.difference(line.buffer(60))
            self.rate = (m - base + SLOW_GAIN) / self.slow.length
        self.pts, self.ref = pts, self.f.line(pts)
        self.normal_km = normal.length / 1000
        if self.slow is not None:
            self.zone = self.slow.buffer(25)
        m, loose = minutes_of(pts)
        self.time = m + self.traffic(self.ref)
        self.fit = loose  # km of the chosen route timed by guess

    def traffic(self, line):
        """Minutes lost in traffic; crossing over the slow road does not count."""
        if self.slow is None:
            return 0
        part = line.intersection(self.zone)
        return self.rate * sum(g.length for g in getattr(part, "geoms", [part]) if g.length > 200)

    def best_from(self, p, head):
        """What Google answers when asked again from here, traffic included."""
        opts = []
        for avoid in {(), tuple(self.avoid)}:
            try:
                for pts, m in plan([p, self.b], {}, avoid, head, 0 if avoid or self.avoid else 2 if self.slow is not None else 0):
                    opts.append((m + self.traffic(self.f.line(pts)), pts))
            except Exception:  # no way around from here
                pass
        return self.f.line(min(opts, key=lambda o: o[0])[1]) if opts else None

    def lonlats(self, line):
        return [self.f.lonlat(Point(c)) for c in line.coords]


def bearing(line, s):
    p, q = line.interpolate(max(0, s - 20)), line.interpolate(min(line.length, s + 20))
    return math.degrees(math.atan2(q.x - p.x, q.y - p.y)) % 360


def blur(rng, p):
    return Point(p.x + rng.gauss(0, T.SHIFT_M), p.y + rng.gauss(0, T.SHIFT_M))


def cost(w, ref, line):
    """How bad a guessed path is, in minutes, with what the app knows: traffic, extra length, share off the route."""
    miss = sum(e - s for s, e in T.gaps(ref, line)) / 1000
    return min(20, max(0, w.traffic(line) - w.traffic(ref)) + 0.8 * max(0, (line.length - ref.length) / 1000) + 0.06 * miss)


def rank(w, ref, a, head, engine, wide=True):
    """Sets of at most two points, best first, as positions on ref."""
    f, rng = w.f, random.Random(7)
    guess = [lambda via, o=o: plan([a, *via, w.b], o, (), head)[0][0] for o in GUESS] + [lambda via: nav_route(engine, [a, *via, w.b], head)]

    def bad(at):
        out = []
        for g in guess:
            via = [f.lonlat(blur(rng, T.beside(ref, s))) for s in at]
            try:
                line = f.line(g(via))
                out.append((cost(w, ref, line), line))
            except Exception:
                out.append((20, None))
        return out

    def total(res, n):
        c = [x for x, _ in res]
        return st.mean(c) + 0.5 * max(c) + 0.3 * n

    first = bad([])
    sets = [(total(first, 0), ())]
    if max(c for c, _ in first) < 1:
        return sets
    spots = {}
    for i, (c, line) in enumerate(first):
        if line is None or c < 0.5:
            continue
        for s, e in T.gaps(ref, line)[:3]:
            for part in ((0.5,) if e - s < 6000 else (0.5, 0.2, 0.8)):
                at = s + (e - s) * part
                near = next((k for k in spots if abs(k - at) < max(1500, 0.08 * (e - s))), None)
                spots[near if near is not None else at] = spots.get(near, 0) + (e - s) * (1 if part == 0.5 else 0.6)
    top = sorted(spots, key=spots.get, reverse=True)[:8 if wide else 5]
    top = [T.clear_spot(ref, f, max(0, s - 1500), min(ref.length, s + 1500)) for s in top]
    ones = sorted((total(bad([s]), 1), (s,)) for s in top)
    sets += ones
    if ones and ones[0][0] > 0.8:
        pairs = [tuple(sorted(p)) for p in itertools.combinations([s for _, (s,) in ones[:5]], 2) if abs(p[0] - p[1]) > 2000]
        sets += [(total(bad(p), 2), p) for p in pairs[:10 if wide else 6]]
    return sorted(sets)


def ask(w, nav, ref, at, a, head=None):
    """The nav's own path for the points at these positions, with the errors of another map."""
    via = [w.f.lonlat(blur(w.rng, T.beside(ref, s))) for s in at]
    return w.f.line(nav_route(nav, [a, *via, w.b], head))


def checked(w, nav, ref, sets, a, head=None, tries=3):
    """Send, compare the distance shown by the car, send the next different set if it is off."""
    tried, used = [], []
    for _, at in sets:
        if any(len(at) == len(u) and all(abs(x - y) < 2000 for x, y in zip(at, u)) for u in used):
            continue
        used.append(at)
        line = ask(w, nav, ref, at, a, head)
        shown = round(line.length / 1000 * (1 + w.rng.gauss(0, 0.002)))
        off = abs(shown - ref.length / 1000)
        tried.append((off, len(tried), line))
        if off <= 1 + 0.003 * ref.length / 1000 or len(tried) == tries:
            break
    return min(tried)[2], len(tried)


def leaves(path, ref):
    """Where the phone notices that the car is off the route, or None."""
    zone, off, s = ref.buffer(OFF_M), 0, 0
    while s < path.length - T.ENDS_M:
        if zone.contains(path.interpolate(s)):
            off = 0
        else:
            off += 100
            if off >= SEEN_M and s > 1000:
                return s
        s += 100
    return None


def drive(w, nav, engine, path):
    """Follow the nav; each time it leaves the route, take the best route from there and send it again."""
    ref, done, sends = w.ref, [], 0
    while sends < MAX_SENDS:
        s = leaves(path, ref)
        if s is None or s + REACT_M > path.length - 3000:
            break
        s += REACT_M
        here, head = path.interpolate(s), bearing(path, s)
        p = w.f.lonlat(here)
        new = w.best_from(p, head)
        if new is None:
            break
        sets = rank(w, new, p, head, engine, wide=False)
        done += list(substring(path, 0, s).coords)
        path, ref = ask(w, nav, new, sets[0][1], p, head), new
        sends += 1
    return LineString(done + list(path.coords)), sends


def run_leg(job):
    a, b, scene, seed, nav, meta = job
    engine = "osrm" if nav == "gh" else "gh"
    try:
        w = World(a, b, scene, random.Random(seed))
        if w.why:
            return dict(meta, scene=scene, skipped=w.why)

        def score(line, sends=0):
            miss = sum(e - s for s, e in T.gaps(w.ref, line)) / w.ref.length
            late, extra = w.traffic(line), (line.length - w.ref.length) / 1000
            m, loose = minutes_of(w.lonlats(line))
            return dict(lost=round(m + late - w.time, 1), late=round(late - w.traffic(w.ref), 1), share=round(1 - miss, 3), extra=round(extra, 1),
                        sends=sends, loose=round(loose, 1))

        old = T.choose(w.ref, w.f, a, b, T.STAND[:1], 2)
        sets = rank(w, w.ref, a, None, engine)
        res = dict(meta, scene=scene, km=round(w.ref.length / 1000, 1), min=round(w.time), points=len(sets[0][1]), guess=round(sets[0][0], 1))
        res["none"] = score(ask(w, nav, w.ref, (), a), 1)
        res["two"] = score(ask(w, nav, w.ref, sorted(old), a), 1)
        res["best"] = score(ask(w, nav, w.ref, sets[0][1], a), 1)
        path, n = checked(w, nav, w.ref, sets, a)
        res["check"] = score(path, n)
        path, more = drive(w, nav, engine, path)
        res["loop"] = dict(score(path, n + more), start=n, road=more)
        return res
    except Exception as e:  # counted, never hidden
        return dict(meta, scene=scene, error=f"{type(e).__name__}: {str(e)[:160]}")


def good(x):
    return x["lost"] < GOOD_MIN


def report(rows, nav, trips):
    ok = [r for r in rows if "loop" in r]
    bad = [r for r in rows if "error" in r]
    out = [f"Nav played by {nav}: {trips} trips, {len(ok)} runs, {len(bad)} runs could not be routed, "
           f"{sum('skipped' in r for r in rows)} legs without a scene.", "",
           "Less than 2 min lost against the chosen route, traffic included:", "",
           "| Scene | Runs | " + " | ".join(METHODS) + " |", "| --- | --- |" + " --- |" * len(METHODS)]
    for sc in (*SCENES, "all"):
        g = [r for r in ok if sc in (r["scene"], "all")]
        if g:
            out.append(f"| {sc} | {len(g)} | " + " | ".join(f"{T.pct(g, lambda r: good(r[m])):.1f} %" for m in METHODS) + " |")
    out += ["", "| All scenes | " + " | ".join(METHODS) + " |", "| --- |" + " --- |" * len(METHODS)]
    for name, f in (("97 % of the chosen route, < 2 km extra", lambda x: 100 * (x["share"] >= 0.97 and x["extra"] < 2 and x["late"] < 1)),
                    ("Less than 5 min lost", lambda x: 100 * (x["lost"] < 5)), ("Mean share of the chosen route", lambda x: 100 * x["share"])):
        out.append(f"| {name} | " + " | ".join(f"{st.mean(f(r[m]) for r in ok):.1f} %" for m in METHODS) + " |")
    out.append("| Mean minutes lost | " + " | ".join(f"{st.mean(r[m]['lost'] for r in ok):.1f}" for m in METHODS) + " |")
    out.append("| Worst minutes lost | " + " | ".join(f"{max(r[m]['lost'] for r in ok):.0f}" for m in METHODS) + " |")
    road = [r["loop"]["road"] for r in ok]
    out += ["", f"Sends before leaving: 1 in {T.pct(ok, lambda r: r['loop']['start'] == 1):.0f} % of the runs, mean {st.mean(r['loop']['start'] for r in ok):.2f}. "
            f"Sends on the road: none in {T.pct(ok, lambda r: r['loop']['road'] == 0):.0f} %, mean {st.mean(road):.2f}, most {max(road)}. "
            f"Timing check: {100 * sum(r['loop']['loose'] for r in ok) / sum(r['km'] for r in ok):.1f} % of the km could not be matched to a road; "
            f"most minutes gained on the planner's own route, which should be near zero: {-min(r[m]['lost'] for r in ok for m in METHODS):.1f}."]
    return "\n".join(out)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data")
    p.add_argument("out")
    p.add_argument("--nav", choices=URL, default="osrm")
    p.add_argument("--trips", type=int, default=100)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--check", action="store_true", help="trips never used while tuning")
    a = p.parse_args()
    T.init(a.data, URL["osrm"])
    stations = json.load(open(f"{a.data}/chargers.json"))
    tree = STRtree([Point(s[0], s[1]) for s in stations])
    trips = T.pick_trips(100)
    if a.check:
        trips = T.pick_trips(100, 2028, trips + T.pick_trips(100, 2027, trips))
    jobs = []
    for t, trip in enumerate(trips[:a.trips]):
        for k, (u, v) in enumerate(T.split(trip, tree, stations)):
            for i, scene in enumerate(SCENES):
                jobs.append((u[:2], v[:2], scene, 1000 * t + 10 * k + i + 10**6 * a.check, a.nav, dict(trip=f"{trip[0]} - {trip[1]}", leg=k + 1, start=u[2], end=v[2])))
    print(f"{len(trips[:a.trips])} trips, {len(jobs)} runs, nav {a.nav}", flush=True)
    rows = []
    with Pool(a.jobs, T.init, (a.data, URL["osrm"])) as pool:
        for r in pool.imap_unordered(run_leg, jobs):
            rows.append(r)
            if len(rows) % 50 == 0:
                print(len(rows), "done", flush=True)
    rows.sort(key=lambda r: (r["trip"], r["leg"], r["scene"]))
    Path(a.out).mkdir(parents=True, exist_ok=True)
    Path(a.out, f"{a.nav}.json").write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
    text = report(rows, a.nav, len(trips[:a.trips]))
    Path(a.out, f"{a.nav}.md").write_text(text + "\n")
    print(text)
    if sum("error" in r for r in rows) > 0.05 * len(rows):
        raise SystemExit("too many runs failed: " + str([r["error"] for r in rows if "error" in r][:3]))


if __name__ == "__main__":
    main()
