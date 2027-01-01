"""Is the route follow mature? An exam of the frozen method: sim_follow.py is used as it is, nothing is tuned here.

What is new for the method:
  trips   100 trips never used, every one with a town never used; half of them leave France
  navs    three navs never used: osrm3 avoids motorways, gh2 looks for the fastest road with GraphHopper's own speeds,
          live knows one jam in two and may turn round at a point
  stress  the first 40 trips again, with one thing going wrong:
          points   the car's map is off by 15 m instead of 6
          clock    the app's travel times are wrong by 5 % (standard deviation) wherever a road differs from the chosen one
          silent   the driver never gives the distance the car shows
          dayone   nothing learned yet about the nav

Pass marks, written before the first result:
  1 repeat    each known nav within 1.5 points of its first check (99.2, 97.6, 96.8 %)
  2 navs      each new nav: 96 % of the legs lose less than 2 min, 98 % less than 5 min
  3 abroad    trips that leave France at most 2 points below the others, six navs together
  4 stress    each stress costs at most 3 points, three known navs together, on the same legs
  5 ceiling   at most 2 points below what perfect knowledge of the nav would give with two points, each nav

  python3 exam.py DATA_DIR OUT_DIR --set new|points|clock|silent|dayone --nav NAV [--trips N] [--part i/n]
  python3 exam.py --grade OUT_DIR
"""
import argparse
import json
import random
import statistics as st
import sys
import zlib
from multiprocessing import Pool
from pathlib import Path

import sim_follow as F
import sim_trips as T
from shapely import STRtree
from shapely.geometry import Point

TOWNS = {
    "Colmar": (7.3585, 48.0794), "Saint-Etienne": (4.3872, 45.4397), "Toulon": (5.9280, 43.1242), "Quimper": (-4.0970, 47.9975),
    "Vannes": (-2.7599, 47.6586), "Saint-Malo": (-2.0079, 48.6493), "Cherbourg": (-1.6164, 49.6337), "Calais": (1.8587, 50.9513),
    "Saint-Quentin": (3.2876, 49.8489), "Auxerre": (3.5670, 47.7982), "Nevers": (3.1590, 46.9896), "Chateauroux": (1.6910, 46.8107),
    "Niort": (-0.4594, 46.3237), "Angouleme": (0.1562, 45.6484), "Perigueux": (0.7211, 45.1847), "Agen": (0.6165, 44.2033),
    "Tarbes": (0.0782, 43.2328), "Carcassonne": (2.3522, 43.2130), "Rodez": (2.5734, 44.3506), "Aurillac": (2.4400, 44.9260),
    "Le Puy": (3.8850, 45.0434), "Gap": (6.0794, 44.5594), "Bourg-en-Bresse": (5.2281, 46.2052), "Macon": (4.8287, 46.3069),
    "Belfort": (6.8638, 47.6380), "Epinal": (6.4511, 48.1724), "Chalons": (4.3653, 48.9567), "Evreux": (1.1508, 49.0241), "Laval": (-0.7699, 48.0706),
}
ABROAD = {
    "Bruxelles": (4.3517, 50.8503), "Anvers": (4.4025, 51.2194), "Liege": (5.5797, 50.6326), "Gand": (3.7174, 51.0543),
    "Luxembourg": (6.1296, 49.6116), "Amsterdam": (4.9041, 52.3676), "Rotterdam": (4.4777, 51.9244), "Eindhoven": (5.4697, 51.4416),
    "Cologne": (6.9603, 50.9375), "Francfort": (8.6821, 50.1109), "Stuttgart": (9.1829, 48.7758), "Fribourg-en-Brisgau": (7.8421, 47.9990),
    "Karlsruhe": (8.4037, 49.0069), "Munich": (11.5820, 48.1351), "Geneve": (6.1432, 46.2044), "Lausanne": (6.6323, 46.5197),
    "Berne": (7.4474, 46.9480), "Bale": (7.5886, 47.5596), "Zurich": (8.5417, 47.3769), "Turin": (7.6869, 45.0703), "Milan": (9.1900, 45.4642),
    "Genes": (8.9463, 44.4056), "Barcelone": (2.1734, 41.3851), "Gerone": (2.8214, 41.9794), "Saint-Sebastien": (-1.9812, 43.3183),
    "Bilbao": (-2.9350, 43.2630), "Pampelune": (-1.6458, 42.8125), "Saragosse": (-0.8891, 41.6488),
}
KNOWN, UNKNOWN = ("osrm", "osrm2", "gh"), ("osrm3", "gh2", "live")
STRESS = ("points", "clock", "silent", "dayone")
FIRST = dict(osrm=99.2, osrm2=97.6, gh=96.8)
LIVE = dict(use_distance=0.1, use_highways=0.8, use_tolls=0.3, maneuver_penalty=15, top_speed=130)
F.URL.update(osrm3="http://127.0.0.1:5002", gh2=F.URL["gh"], live="")
NOW = None


def pick(n=100, seed=2030):
    """Half inside France, half leaving it, each with at least one town never used before."""
    rng, old, out, used = random.Random(seed), dict(T.CITIES), [], {}
    T.CITIES.update(TOWNS)
    T.CITIES.update(ABROAD)
    home = [(x, y) for x in TOWNS for y in {**old, **TOWNS} if x != y]
    away = [(x, y) for x in {**old, **TOWNS} for y in ABROAD]
    for pairs, top in ((home, 700), (away, 900)):
        pairs = [p for p in pairs if 110 < T.crow(T.CITIES[p[0]], T.CITIES[p[1]]) < top]
        rng.shuffle(pairs)
        got = []
        for x, y in pairs:
            if used.get(x, 0) < 5 and used.get(y, 0) < 5 and frozenset((x, y)) not in {frozenset(p) for p in got}:
                used[x], used[y] = used.get(x, 0) + 1, used.get(y, 0) + 1
                got.append((x, y) if rng.random() < 0.5 else (y, x))
            if len(got) == n // 2:
                break
        out.append(got)
    return [t for pair in zip(*out) for t in pair]  # alternate, so that the first 40 are a fair sample


class World(F.World):
    def __init__(self, a, b, scene, rng):
        global NOW
        super().__init__(a, b, scene, rng)
        self.told = self.avoid if random.Random(str(self.a)).random() < 0.5 else []
        NOW = self


first_route, first_http = F.nav_route, F.http


def nav_route(nav, pts, head=None):
    if nav == "live":
        try:
            return F.plan(pts, LIVE, NOW.told, head)[0][0]
        except Exception:  # a point or the car itself is in the jam
            return F.plan(pts, LIVE, (), head)[0][0]
    F.http = (lambda u: first_http(u.replace("profile=car&", "profile=fast&"))) if nav == "gh2" else first_http
    return first_route("gh" if nav == "gh2" else nav, pts, head)


F.World, F.nav_route = World, nav_route


def spoil(what):
    """Make one thing go wrong. The app is not told."""
    if what == "points":
        def ask(w, nav, ref, at, a, head):
            via = [T.beside(ref, s) for s in at]
            via = [w.f.lonlat(Point(p.x + w.rng.gauss(0, 15), p.y + w.rng.gauss(0, 15))) for p in via]
            return w.f.line(F.nav_route(nav, [a, *via, w.b], head))
        F.ask = ask
    if what == "silent":
        def checked(w, app, nav, at, tries=4):
            time = w.clock[-1][1] + w.traffic(w.ref)
            return F.ask(w, nav, w.ref, at, w.a, w.head), at, 1, app.tries(app.models, w.ref, time, at, w.a, w.head)[0]
        F.checked = checked

    class App(F.App):
        def drives(self, model, ref, at, a, head):
            line, m = super().drives(model, ref, at, a, head)
            if what == "clock" and not callable(model):
                rng = random.Random(f"{self.w.a}{round(line.length / 500)}")
                m += rng.gauss(0, 0.05) * m * (1 - F.share(line, self.w.ref))
            return line, m

        def pick(self, *args, **more):  # the ceiling is not measured again under stress
            return ((), 0) if callable(self.models[0][0]) else super().pick(*args, **more)
    F.App = App


def columns(what):
    return tuple(m for m in F.METHODS if what == "new" or (m != "known" and not (what == "silent" and m == "check")))


def rate(rows, most=2, how="loop"):
    return 100 * st.mean(r[how]["lost"] < most for r in rows)


def grade(out):
    sets, every = {}, F.METHODS
    for folder in sorted(p for p in Path(out).iterdir() if p.is_dir()):
        for nav in KNOWN + UNKNOWN:
            parts = [json.loads(p.read_text()) for p in sorted(folder.glob(f"{nav}-*.json"))]
            if parts:
                rows = sorted((r for p in parts for r in p["rows"]), key=lambda r: (r["trip"], r["leg"], r["scene"]))
                F.METHODS = columns(folder.name)
                Path(folder, f"{nav}.md").write_text(F.report(rows, nav, sum(p["trips"] for p in parts)) + "\n\n" + parts[0]["told"] + "\n")
                F.METHODS = every
                sets[folder.name, nav] = [r for r in rows if "loop" in r]
    new = {n: sets["new", n] for n in KNOWN + UNKNOWN}
    marks = []
    for n in KNOWN:
        marks.append(("1 repeat", n, f"{rate(new[n]):.1f} %, first check {FIRST[n]} %", rate(new[n]) >= FIRST[n] - 1.5))
    for n in UNKNOWN:
        marks.append(("2 new nav", n, f"{rate(new[n]):.1f} % under 2 min, {rate(new[n], 5):.1f} % under 5 min", rate(new[n]) >= 96 and rate(new[n], 5) >= 98))
    both = [r for rows in new.values() for r in rows]
    home, away = (rate([r for r in both if r["abroad"] is x]) for x in (False, True))
    marks.append(("3 abroad", "all", f"{away:.1f} % leaving France, {home:.1f} % inside", away >= home - 2))
    for s in STRESS:
        name = lambda r: (r["trip"], r["leg"], r["scene"])
        pairs = []
        for n in KNOWN:
            calm = {name(r): r for r in new[n]}
            pairs += [(calm[name(r)], r) for r in sets[s, n] if name(r) in calm]
        x, y = rate([p[0] for p in pairs]), rate([p[1] for p in pairs])
        marks.append(("4 stress", s, f"{y:.1f} %, {x:.1f} % on the same {len(pairs)} legs without it", y >= x - 3))
    for n in KNOWN + UNKNOWN:
        x, y = rate(new[n]), rate(new[n], how="known")
        marks.append(("5 ceiling", n, f"{x:.1f} %, ceiling {y:.1f} %", x >= y - 2))
    text = "\n".join(["| Mark | On | Result | Passed |", "| --- | --- | --- | --- |"] + [f"| {a} | {b} | {c} | {'yes' if d else '**no**'} |" for a, b, c, d in marks])
    Path(out, "exam.md").write_text(text + "\n")
    print(text)


def main():
    if sys.argv[1] == "--grade":
        return grade(sys.argv[2])
    p = argparse.ArgumentParser()
    p.add_argument("data")
    p.add_argument("out")
    p.add_argument("--set", choices=("new", *STRESS), default="new", dest="what")
    p.add_argument("--nav", choices=KNOWN + UNKNOWN, default="osrm")
    p.add_argument("--trips", type=int, default=100)
    p.add_argument("--part", default="0/1")
    p.add_argument("--jobs", type=int, default=4)
    a = p.parse_args()
    T.init(a.data, "")
    stations = json.load(open(f"{a.data}/chargers.json"))
    tree = STRtree([Point(s[0], s[1]) for s in stations])
    lesson = [(u[:2], v[:2]) for t in T.pick_trips(100)[:24] for u, v in T.split(t, tree, stations)][:10]  # the same legs as in the first check
    trips = pick()
    if a.what == "dayone":
        order = F.LIB[:]
        random.Random(0).shuffle(order)
        habits, told = [(1.0, o) for o in sorted(order, key=lambda o: o != F.PLAIN)], "Nothing learned."
    else:
        habits = F.learn(a.nav, lesson)
        told = f"Learned on 10 legs in France: the best setting reproduces {100 * habits[0][0]:.1f} % of the nav's own roads there. {habits[0][1]}"
    print(told, flush=True)
    if a.what != "new":
        spoil(a.what)
    i, n = map(int, a.part.split("/"))
    jobs = []
    for trip in trips[:a.trips][i::n]:
        for k, (u, v) in enumerate(T.split(trip, tree, stations)):
            for scene in F.SCENES:
                jobs.append((u[:2], v[:2], scene, zlib.crc32(f"{trip}{k}{scene}exam".encode()), a.nav, habits,
                             dict(trip=f"{trip[0]} - {trip[1]}", leg=k + 1, start=u[2], end=v[2], abroad=bool({*trip} & {*ABROAD}), ends=[u[:2], v[:2]])))
    print(f"{len(jobs)} runs, nav {a.nav}, {a.what}", flush=True)
    with Pool(a.jobs, T.init, (a.data, "")) as pool:
        rows = []
        for r in pool.imap_unordered(F.run_leg, jobs):
            rows.append(r)
            if len(rows) % 25 == 0:
                print(len(rows), "done", flush=True)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    Path(a.out, f"{a.nav}-{i}.json").write_text(json.dumps(dict(trips=len(trips[:a.trips][i::n]), told=told, rows=rows), ensure_ascii=False))
    F.METHODS = columns(a.what)
    print(F.report(rows, a.nav, len(trips[:a.trips][i::n])))
    if sum("error" in r for r in rows) > 0.05 * len(rows):
        raise SystemExit("too many runs failed: " + str([r["error"] for r in rows if "error" in r][:3]))


if __name__ == "__main__":
    main()
