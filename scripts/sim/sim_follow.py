"""How reliable can the route follow get? Same real trips as sim_trips.py, better methods, three different navs.

Valhalla plays Google: it chooses the route, and its times plus the simulated traffic are the truth.
The car's nav is played by OSRM, by OSRM with other habits, or by GraphHopper.

Methods, each one on top of the previous one:
  none   charger only
  two    sim_trips.py: at most two points, against the plain fastest route
  learn  the app has seen the nav drive 10 other legs and keeps the planner settings that imitate it best; it tries
         at most two points on those models and keeps the ones that lose the least time, none when none is needed
  check  the driver compares the distance the car shows with the one the app expects; if it is off, other points are sent
  loop   on the road: when the car leaves the route, the app takes the best route from there and sends it again,
         if that saves more than a minute; same thing after the first point, when two were not enough
  voice  the phone also says out loud the few forks where the chosen route leaves the roads the nav is expected to take,
         and the driver follows it there; it counts on the driver, so it is reported apart
  known  not a method: "learn" with the tested nav itself as the model, the ceiling of any learning

Traffic: jam = 8 km that cost 30 min more; slow = the normal road costs enough for another road to win by 10 min.
"Good" = less than 2 min lost against the chosen route, traffic included.
Legs start and end on the road next to the charger: the map has no service roads, so the charger itself could be
joined from the wrong side of a motorway.

  python3 sim_follow.py DATA_DIR OUT_DIR --nav osrm|osrm2|gh [--check] [--trips 100] [--jobs 4]
"""
import argparse
import bisect
import itertools
import json
import math
import random
import statistics as st
import sys
import urllib.request
import zlib
from multiprocessing import Pool
from pathlib import Path

import sim_trips as T
from shapely import STRtree
from shapely.geometry import LineString, Point
from shapely.ops import substring

URL = {"osrm": "http://127.0.0.1:5000", "osrm2": "http://127.0.0.1:5001", "gh": "http://127.0.0.1:8989"}
LIB = [dict(use_distance=d, use_highways=h, use_tolls=t, maneuver_penalty=m, top_speed=140)
       for d, h, t, m in itertools.product((0, 0.05, 0.15, 0.3, 0.5, 0.7, 0.9), (0.2, 0.5, 1.0), (0.1, 0.5, 1.0), (5, 30))]
PLAIN = dict(use_distance=0, use_highways=0.5, use_tolls=0.5, maneuver_penalty=5, top_speed=140)
SCENES = ("clear", "jam", "slow")
METHODS = ("none", "two", "learn", "check", "loop", "voice", "known")
JAM_MIN, SLOW_GAIN, GOOD_MIN = 30, 10, 2
OFF_M, SEEN_M, REACT_M = 80, 400, 600  # off the route by 80 m for 400 m, then 600 m to compute, send and accept
MAX_POINTS, MAX_SENDS = 2, 8


def http(url):
    with urllib.request.urlopen(url, timeout=90) as r:
        return json.load(r)


def nav_route(nav, pts, head=None):
    """Route of one engine through pts, as lon/lat."""
    if nav == "gh":
        q = "&".join(f"point={y:.6f},{x:.6f}" for x, y in pts)
        if head is not None:
            q += f"&heading={head:.0f}"
        p = http(f"{URL['gh']}/route?{q}&profile=car&instructions=false&points_encoded=false&way_point_max_distance=0&pass_through=true&ch.disable=true")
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


def bearing(line, s):
    p, q = line.interpolate(max(0, s - 20)), line.interpolate(min(line.length, s + 20))
    return math.degrees(math.atan2(q.x - p.x, q.y - p.y)) % 360


def blur(rng, p):
    return Point(p.x + rng.gauss(0, T.SHIFT_M), p.y + rng.gauss(0, T.SHIFT_M))


class World:
    """One charging leg, its traffic and its chosen route."""

    def __init__(self, a, b, scene, rng):
        self.rng, self.f = rng, T.Frame((a[1] + b[1]) / 2)
        self.avoid, self.slow, self.rate, self.why, self.scene = [], None, 0, None, scene
        road = self.f.line(plan([a, b], {})[0][0])
        s, e = T.clear_spot(road, self.f, 500, 5000), T.clear_spot(road, self.f, road.length - 5000, road.length - 500)
        self.a, self.b, self.head = self.f.lonlat(T.beside(road, s)), self.f.lonlat(T.beside(road, e)), bearing(road, s)
        pts, base = plan([self.a, self.b], {}, (), self.head)[0]
        normal = self.f.line(pts)
        if scene == "jam":
            c = rng.uniform(0.25, 0.75) * normal.length
            self.slow, self.rate = substring(normal, c - 4000, c + 4000), JAM_MIN / 8000
            self.avoid = [self.f.lonlat(self.slow.interpolate(k * 800)) for k in range(11)]
            pts, m = plan([self.a, self.b], {}, self.avoid, self.head)[0]
            if m - base > JAM_MIN - 3:
                self.why = "sitting in the jam is as fast"
        elif scene == "slow":
            others = []
            for p, m in plan([self.a, self.b], {}, (), self.head, alternates=3)[1:]:
                line = self.f.line(p)
                if sum(e - s for s, e in T.gaps(line, normal)) > 0.3 * line.length:
                    others.append((m, p, line))
            if not others:
                self.why = "no alternative"
                return
            m, pts, line = min(others, key=lambda o: o[0])
            self.slow = normal.difference(line.buffer(60))
            self.rate = (m - base + SLOW_GAIN) / self.slow.length
        if self.slow is not None:
            self.zone = self.slow.buffer(25)
        self.ref = self.f.line(pts)
        self.clock = self.watch(pts)

    def watch(self, pts):
        """Minutes driven at each distance along a route of the planner, without traffic."""
        q = {"shape": [{"lon": x, "lat": y} for x, y in pts], "costing": "auto", "shape_match": "edge_walk",
             "filters": {"attributes": ["node.elapsed_time", "edge.end_shape_index"], "action": "include"}}
        ref = self.f.line(pts)
        try:
            edges = json.loads(T.A.trace_attributes(json.dumps(q)))["edges"]
            at, run = [0], 0
            for p, q in zip(ref.coords, ref.coords[1:]):
                run += math.dist(p, q)
                at.append(run)
            marks = [(0, 0)] + [(at[e["end_shape_index"]], e["end_node"]["elapsed_time"] / 60) for e in edges if "elapsed_time" in e.get("end_node", {})]
            if marks[-1][0] < ref.length:
                (x0, t0), (x1, t1) = marks[-2:]
                marks.append((ref.length, t1 + (ref.length - x1) * (t1 - t0) / max(1, x1 - x0)))
        except Exception:
            marks = [(0, 0), (ref.length, minutes_of(pts)[0])]
        return marks

    def at(self, s, clock):
        i = min(max(1, bisect.bisect_left(clock, (s, -1))), len(clock) - 1)
        (x0, t0), (x1, t1) = clock[i - 1], clock[i]
        return t0 + (t1 - t0) * (s - x0) / max(0.001, x1 - x0)

    def lost(self, line):
        """(minutes lost against the chosen route, km timed by guess). Only what differs from it is timed again."""
        pts, ref, total, loose = [Point(c) for c in line.coords], self.ref, 0, 0
        near = [ref.distance(p) < 20 for p in pts]
        s = [ref.project(p) if n else None for p, n in zip(pts, near)]
        i = 0
        while i < len(pts) - 1:
            j = i + 1
            if near[i] and near[j] and abs(s[j] - s[i]) < 100 + 2 * pts[i].distance(pts[j]):
                total += abs(self.at(s[j], self.clock) - self.at(s[i], self.clock))
            else:
                while j < len(pts) - 1 and not near[j]:
                    j += 1
                m, k = minutes_of([self.f.lonlat(p) for p in pts[i:j + 1]])
                total, loose = total + m, loose + k
            i = j
        return total - self.clock[-1][1] + self.traffic(line) - self.traffic(ref), loose

    def traffic(self, line):
        """Minutes lost in traffic; crossing over the slow road does not count."""
        if self.slow is None:
            return 0
        part = line.intersection(self.zone)
        return self.rate * sum(g.length for g in getattr(part, "geoms", [part]) if g.length > 200)

    def best_from(self, p, head):
        """What Google answers when asked again from here, traffic included: (line, minutes)."""
        opts = []
        for avoid in {(), tuple(self.avoid)}:
            try:
                for pts, m in plan([p, self.b], {}, avoid, head, 2 if self.scene == "slow" else 0):
                    line = self.f.line(pts)
                    opts.append((m + self.traffic(line), line))
            except Exception:  # no way around from here
                pass
        return min(opts, key=lambda o: o[0])[::-1] if opts else None


def share(own, line):
    return 1 - sum(e - s for s, e in T.gaps(own, line)) / own.length


def learn(nav, legs):
    """How much of the nav's own roads each planner setting reproduces on a few legs already driven: [(score, setting)]."""
    score = [0] * len(LIB)
    for a, b in legs:
        w = World(a, b, "clear", random.Random(0))
        own = w.f.line(nav_route(nav, [w.a, w.b], w.head))
        for i, o in enumerate(LIB):
            score[i] += share(own, w.f.line(plan([w.a, w.b], o, (), w.head)[0][0])) / len(legs)
    return sorted(zip(score, LIB), key=lambda x: (-x[0], x[1] != PLAIN))


class App:
    """What the phone can compute for one leg: models of the nav, and the points it would send."""

    def __init__(self, w, habits=(), nav=None):
        self.w, self.habits, self.others, self.rng = w, habits, [], random.Random(7)
        if nav:
            self.models = [(nav, 0.5)] * 2
            return
        likely = [o for x, o in habits if x > habits[0][0] - 0.015][:60]
        self.suppose(likely, w.a, w.head)
        self.others = [o for _, o in habits if o not in likely][:3]

    def suppose(self, settings, a, head):
        """Keep one setting for each different road these settings would drive, weighted by how many agree."""
        groups = []
        for o in settings:
            try:
                line = self.w.f.line(plan([a, self.w.b], o, (), head)[0][0])
            except Exception:
                continue
            same = next((g for g in groups if share(line, g[1]) > 0.99), None)
            if same:
                same[2] += 1
            else:
                groups.append([o, line, 1])
        groups = sorted(groups, key=lambda g: -g[2])[:4] or [[PLAIN, None, 1]]
        self.models = [(o, n / sum(g[2] for g in groups)) for o, _, n in groups]

    def drives(self, model, ref, at, a, head):
        """Path and minutes (traffic included) of a model through the points, with map errors."""
        via = [self.w.f.lonlat(blur(self.rng, T.beside(ref, s))) for s in at]
        if callable(model):
            line = self.w.f.line(model([a, *via, self.w.b], head))
            return line, self.w.lost(line)[0] + self.w.clock[-1][1] + self.w.traffic(self.w.ref)
        pts, m = plan([a, *via, self.w.b], model, (), head)[0]
        line = self.w.f.line(pts)
        return line, m + self.w.traffic(line)

    def tries(self, models, ref, time, at, a, head):
        """(mean minutes lost over the models, path of the one that weighs most in it)"""
        out = []
        for m, weight in models:
            try:
                line, minutes = self.drives(m, ref, at, a, head)
                out.append((weight * min(30, max(0, minutes - time)), line))
            except Exception:
                out.append((weight * 30, None))
        return sum(x for x, _ in out), max(out, key=lambda o: o[0])[1]

    def spots(self, ref, line):
        """Stretches worth a point: the three longest where the model leaves the route, and the one next to the jam."""
        g = T.gaps(ref, line)
        near = min(g, key=lambda x: self.w.slow.distance(ref.interpolate((x[0] + x[1]) / 2)), default=None) if self.w.slow is not None else None
        return g[:3] + ([near] if near and near not in g[:3] else [])

    def pick(self, ref, time, a, head, used=(), limit=MAX_POINTS):
        """Search for the points that lose the least time on the models. Returns positions along ref and the expected loss."""
        seen, price = {}, lambda at: seen[at][0] + 0.3 * len(at) + 0.01 * seen[at][2]

        def look(at):
            if at not in seen:
                loss, line = self.tries(self.models, ref, time, at, a, head)
                seen[at] = loss, line, sum(e - s for s, e in T.gaps(ref, line)) / 1000 if line is not None else 99  # at equal time, stay on the route
            return seen[at]

        look(())
        beam = [()]
        if seen[()][0] >= 0.7 and not used and not callable(self.models[0][0]):  # the simple rule is a good start
            for o in {str(m): m for m in (PLAIN, self.models[0][0])}.values():
                try:
                    got = T.choose(ref, self.w.f, a, self.w.b, [o], 2)
                except Exception:
                    continue
                for at in {tuple(got[:1]), tuple(sorted(got))} - {()}:
                    look(at)
            beam = sorted(seen, key=price)[:3]
        for _ in range(limit):
            if min(seen[x][0] for x in seen) < 0.7:
                break
            new = set()
            for at in beam:
                line = seen[at][1]
                if line is None or len(at) >= limit:
                    continue
                for s, e in self.spots(ref, line):
                    for part in (0.5, 0.25, 0.75, 0.1, 0.9) if e - s > 8000 else (0.5, 0.3, 0.7):
                        x = s + (e - s) * part
                        x = T.clear_spot(ref, self.w.f, max(300, x - 1500, s), min(ref.length - 300, x + 1500, e))
                        if not any(abs(x - u) < 2500 for u in used):
                            new |= {tuple(sorted((*at, x))), tuple(sorted((*(z for z in at if not s - 1000 < z < e + 1000), x)))}
            new = {n for n in new if n not in seen and all(q - p > 1000 for p, q in zip(n, n[1:]))}
            for n in new:
                look(n)
            before, beam = beam, sorted(new, key=price)[:3]
            if not beam or (len(before[0]) > 0 and price(beam[0]) > min(map(price, before)) - 0.2 and price(beam[0]) > min(map(price, seen))):
                break
        best = min(seen, key=price)
        if self.others:  # equally good for the likely habits: take the one that also holds the unlikely ones
            even = sorted((x for x in seen if seen[x][0] < seen[best][0] + 0.4), key=price)[:6]
            if len(even) > 1:
                best = min(even, key=lambda x: price(x) + 0.15 * self.tries([(o, 1 / len(self.others)) for o in self.others], ref, time, x, a, head)[0])
        return best, seen[best][0]

    def guess(self, fits, a, head):
        """Suppose the settings that explain best what the car has just shown; the learned ranking settles ties."""
        found = sorted(((fits(o), score, -i) for i, (score, o) in enumerate(self.habits)), reverse=True)
        self.suppose([self.habits[-i][1] for fit, _, i in found[:12] if fit >= found[0][0]], a, head)


def ask(w, nav, ref, at, a, head):
    """The nav's own path for the points at these positions, with the errors of another map."""
    via = [w.f.lonlat(blur(w.rng, T.beside(ref, s))) for s in at]
    return w.f.line(nav_route(nav, [a, *via, w.b], head))


def checked(w, app, nav, at, tries=4):
    """Send, compare the distance shown by the car with the expected one, send other points if it means a bad road."""
    out, used, time = [], [], w.clock[-1][1] + w.traffic(w.ref)

    def km(model, points):
        try:
            return app.drives(model, w.ref, points, w.a, w.head)[0].length / 1000
        except Exception:
            return 1e6

    while True:
        line = ask(w, nav, w.ref, at, w.a, w.head)
        shown = round(line.length / 1000 * (1 + w.rng.gauss(0, 0.002)))
        if abs(shown - w.ref.length / 1000) <= 1:
            loss = app.tries(app.models, w.ref, time, at, w.a, w.head)[0]
            out.append((min(loss, 1), len(out), line, at))
            break
        # not our road: which habits would show this distance, and is their road bad?
        app.guess(lambda o: -round(abs(km(o, at) - shown)), w.a, w.head)
        known = min(abs(km(o, at) - shown) for o, _ in app.models) < 1.5
        loss = app.tries(app.models, w.ref, time, at, w.a, w.head)[0] if known else 10
        out.append((loss, len(out), line, at))
        if loss < 1.5 or len(out) == tries:
            break
        used += at
        new, _ = app.pick(w.ref, time, w.a, w.head)
        if any(new == o[3] for o in out):
            new, _ = app.pick(w.ref, time, w.a, w.head, used)
        if any(new == o[3] for o in out):
            break
        at = new
    loss, _, line, at = min(out, key=lambda o: o[:2])
    return line, at, len(out), loss


def leaves(path, ref):
    """Where the phone notices that the car is off the route, or None."""
    zone, off, s = ref.buffer(OFF_M), 0, 0
    while s < path.length - T.ENDS_M:
        if zone.contains(path.interpolate(s)):
            off = 0
        else:
            off += 100
            if off >= SEEN_M:
                return s
        s += 100
    return None


def forks(w, app):
    """Where the chosen route leaves the roads the nav is expected to take without points."""
    out = []
    for o in {str(m): m for m in (PLAIN, *(m for m, _ in app.models[:2]))}.values():
        line = w.f.line(plan([w.a, w.b], o, (), w.head)[0][0])
        out += [s for s, e in T.gaps(w.ref, line) if e - s > 1500 and not any(abs(s - x) < 1500 for x in out)]
    return out


def drive(w, app, nav, path, at, loss, say=()):
    """Follow the nav. When the car leaves the chosen route, or passes the first point of a plan that was not enough,
    send the best route from there if it is worth it. `say`: forks where the driver is told which way to go."""
    ref, a, head, done, sends, told = w.ref, w.a, w.head, [], 0, 0
    for _ in range(2 * MAX_SENDS):
        s = leaves(path, ref)
        after = path.project(T.beside(ref, at[0])) + 300 if at and loss > 1 else None
        if after is not None and (s is None or after < s):
            s, off, loss = after, False, 0
        elif s is not None:
            off = True
            x = ref.project(path.interpolate(max(0, s - SEEN_M)))
            if ref is w.ref and any(abs(x - f) < 1500 for f in say) and x + 1000 < ref.length:  # the driver was told: stays on the route
                done += list(substring(path, 0, max(0, s - SEEN_M)).coords) + list(substring(ref, x, x + 1000).coords)
                a, head = w.f.lonlat(ref.interpolate(x + 1000)), bearing(ref, x + 1000)
                at, told = tuple(z for z in at if z > x + 1200), told + 1
                say = [f for f in say if abs(x - f) >= 1500]
                path = ask(w, nav, ref, at, a, head)
                continue
            s += REACT_M
        if s is None or s > path.length - 3000 or sends == MAX_SENDS:
            break
        p, h = w.f.lonlat(path.interpolate(s)), bearing(path, s)
        if off:
            drove = substring(path, 0, s - REACT_M)

            def fits(o):  # which settings would have driven this way?
                try:
                    return round(share(drove, app.drives(o, ref, at, a, head)[0]), 2) if drove.length > 1000 else 0
                except Exception:
                    return 0

            app.guess(fits, p, h)
        else:
            app.suppose([o for o, _ in app.models], p, h)
        new = w.best_from(p, h)
        if new is None:
            break
        points, better = app.pick(*new, p, h)
        left = [w.f.lonlat(T.beside(ref, x)) for x in at if path.project(T.beside(ref, x)) > s]
        try:  # does sending again beat letting the nav go on with the points it has?
            pts, m = plan([p, *left, w.b], app.models[0][0], (), h)[0]
            stay = m + w.traffic(w.f.line(pts)) - new[1]
        except Exception:
            pts, stay = None, 99
        done, rest = done + list(substring(path, 0, s).coords), substring(path, s, path.length)
        if stay < better + 1:  # the nav does well on its own: watch for the next surprise
            at = tuple(x for x in at if path.project(T.beside(ref, x)) > s) if not off else ()
            path, ref = rest, w.f.line(pts) if off else ref
        else:
            path, ref, at, loss, sends = ask(w, nav, new[0], points, p, h), new[0], points, better, sends + 1
        a, head = p, h
    return LineString(done + list(path.coords)), sends, told


def run_leg(job):
    a, b, scene, seed, nav, habits, meta = job
    try:
        w = World(a, b, scene, random.Random(seed))
        if w.why:
            return dict(meta, scene=scene, skipped=w.why)

        def score(line, sends=1, **more):
            miss = sum(e - s for s, e in T.gaps(w.ref, line)) / w.ref.length
            lost, loose = w.lost(line)
            return dict(lost=round(lost, 1), late=round(w.traffic(line) - w.traffic(w.ref), 1), share=round(1 - miss, 3),
                        extra=round((line.length - w.ref.length) / 1000, 1), sends=sends, loose=round(loose, 1), **more)

        time = w.clock[-1][1] + w.traffic(w.ref)
        app, best = App(w, habits), App(w, nav=lambda pts, head: nav_route(nav, pts, head))
        old = T.choose(w.ref, w.f, w.a, w.b, T.STAND[:1], 2)
        at, loss = app.pick(w.ref, time, w.a, w.head)
        sure, _ = best.pick(w.ref, time, w.a, w.head)
        res = dict(meta, scene=scene, km=round(w.ref.length / 1000, 1), min=round(time), points=len(at), guess=round(loss, 1), at=[round(x) for x in at])
        res["none"] = score(ask(w, nav, w.ref, (), w.a, w.head))
        res["two"] = score(ask(w, nav, w.ref, sorted(old), w.a, w.head))
        res["learn"] = score(ask(w, nav, w.ref, at, w.a, w.head))
        res["known"] = score(ask(w, nav, w.ref, sure, w.a, w.head))
        say = forks(w, app)
        path, used, n, left = checked(w, app, nav, at)
        res["check"] = score(path, n)
        after = app.models
        end, more, _ = drive(w, app, nav, path, used, left)
        app.models = after
        there, more2, told = drive(w, app, nav, path, used, left, say)
        res["voice"] = score(there, n + more2, said=len(say), told=told)
        res["loop"] = score(end, n + more, start=n, road=more)
        if res["loop"]["lost"] >= GOOD_MIN:
            thin = lambda l: [[round(v, 5) for v in w.f.lonlat(Point(c))] for c in l.simplify(8).coords]
            res["bad"] = dict(ref=thin(w.ref), first=thin(path), nav=thin(end), via=[[round(v, 5) for v in w.f.lonlat(w.ref.interpolate(x))] for x in used])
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
            f"Points: two in {T.pct(ok, lambda r: r['points'] == 2):.0f} %, none in {T.pct(ok, lambda r: r['points'] == 0):.0f} %. Sends on the road: none in {T.pct(ok, lambda r: r['loop']['road'] == 0):.0f} %, mean {st.mean(road):.2f}, most {max(road)}. "
            f"Forks said out loud: mean {st.mean(r['voice']['said'] for r in ok):.1f} per leg, needed in {T.pct(ok, lambda r: r['voice']['told'] > 0):.0f} % of them. "
            f"Timing check: {100 * sum(r['loop']['loose'] for r in ok) / sum(r['km'] for r in ok):.1f} % of the km could not be matched to a road; "
            f"most minutes gained in normal traffic, which should be near zero: {-min([0] + [r[m]['lost'] for r in ok if r['scene'] == 'clear' for m in METHODS]):.1f}."]
    return "\n".join(out)


def merge(out):
    """Reports of all parts found in out/<set>/<nav>-<part>.json."""
    for folder in sorted(p for p in Path(out).iterdir() if p.is_dir()):
        for nav in URL:
            parts = [json.loads(p.read_text()) for p in sorted(folder.glob(f"{nav}-*.json"))]
            if not parts:
                continue
            rows = sorted((r for p in parts for r in p["rows"]), key=lambda r: (r["trip"], r["leg"], r["scene"]))
            Path(folder, f"{nav}.json").write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
            Path(folder, f"{nav}.md").write_text(report(rows, nav, sum(p["trips"] for p in parts)) + "\n\n" + parts[0]["told"] + "\n")
            for p in folder.glob(f"{nav}-*.json"):
                p.unlink()


def main():
    if sys.argv[1] == "--merge":
        return merge(sys.argv[2])
    p = argparse.ArgumentParser()
    p.add_argument("data")
    p.add_argument("out")
    p.add_argument("--nav", choices=URL, default="osrm")
    p.add_argument("--trips", type=int, default=100)
    p.add_argument("--learn", type=int, default=10, help="legs the app has seen the nav drive before")
    p.add_argument("--part", default="0/1", help="i/n: every n-th trip, starting at i")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--check", action="store_true", help="trips never used while tuning")
    a = p.parse_args()
    T.init(a.data, URL["osrm"])
    stations = json.load(open(f"{a.data}/chargers.json"))
    tree = STRtree([Point(s[0], s[1]) for s in stations])
    trips = T.pick_trips(100)
    legs = [(u[:2], v[:2]) for t in trips[:24] for u, v in T.split(t, tree, stations)][:a.learn]
    habits = learn(a.nav, legs)
    told = f"Learned on {len(legs)} legs: {habits[0][1]} reproduces {100 * habits[0][0]:.1f} % of the nav's own roads there, the plain setting {100 * dict((str(o), x) for x, o in habits)[str(PLAIN)]:.1f} %, {sum(x > habits[0][0] - 0.015 for x, _ in habits)} settings are as likely."
    print(told, flush=True)
    trips = T.pick_trips(100, 2028, trips + T.pick_trips(100, 2027, trips)) if a.check else trips[24:]
    i, n = map(int, a.part.split("/"))
    trips, jobs = trips[:a.trips][i::n], []
    for t, trip in enumerate(trips):
        for k, (u, v) in enumerate(T.split(trip, tree, stations)):
            for scene in SCENES:
                jobs.append((u[:2], v[:2], scene, zlib.crc32(f"{trip}{k}{scene}{a.check}".encode()), a.nav, habits, dict(trip=f"{trip[0]} - {trip[1]}", leg=k + 1, start=u[2], end=v[2])))
    print(f"{len(trips)} trips, {len(jobs)} runs, nav {a.nav}", flush=True)
    rows = []
    with Pool(a.jobs, T.init, (a.data, URL["osrm"])) as pool:
        for r in pool.imap_unordered(run_leg, jobs):
            rows.append(r)
            if len(rows) % 50 == 0:
                print(len(rows), "done", flush=True)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    Path(a.out, f"{a.nav}-{i}.json").write_text(json.dumps(dict(trips=len(trips), told=told, rows=rows), ensure_ascii=False))
    print(report(rows, a.nav, len(trips)))
    if sum("error" in r for r in rows) > 0.05 * len(rows):
        raise SystemExit("too many runs failed: " + str([r["error"] for r in rows if "error" in r][:3]))


if __name__ == "__main__":
    main()
