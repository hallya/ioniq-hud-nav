"""Can the app learn a nav's habits, and what is the ceiling if it knew them perfectly?

1. habits: for every charging leg, how much of the nav's own route does each planner setting reproduce?
2. ceiling: points searched against the tested nav itself (impossible in real life), for 2, 3, 4 and 6 points.

  python3 sim_habits.py DATA_DIR OUT_DIR --nav osrm|osrm2|gh [--trips 30]
"""
import argparse
import itertools
import json
import random
import statistics as st
from multiprocessing import Pool
from pathlib import Path

import sim_follow as F
import sim_trips as T
from shapely import STRtree
from shapely.geometry import Point

LIB = [dict(use_distance=d, use_highways=h, use_tolls=t, top_speed=s)
       for d, h, t, s in itertools.product((0, 0.05, 0.15, 0.3, 0.6), (0.2, 0.5, 1.0), (0.1, 0.5, 1.0), (100, 140))]


def one(job):
    a, b, scene, seed, nav, meta = job
    out = dict(meta, scene=scene)
    try:
        w = F.World(a, b, scene, random.Random(seed))
        if w.why:
            return dict(out, skipped=w.why)
        if scene == "clear":
            own = w.f.line(F.nav_route(nav, [a, b]))
            out["share"] = []
            for o in LIB:
                line = w.f.line(F.plan([a, b], o)[0][0])
                out["share"].append(round(1 - sum(e - s for s, e in T.gaps(own, line)) / own.length, 3))
            other = w.f.line(F.nav_route("osrm" if nav == "gh" else "gh", [a, b]))
            out["other"] = round(1 - sum(e - s for s, e in T.gaps(own, other)) / own.length, 3)
        at, out["ceiling"] = [], {}
        for k in range(1, 7):  # each time, one point in the middle of the worst place the nav itself leaves the route
            line = w.f.line(F.nav_route(nav, [a, *(w.f.lonlat(T.beside(w.ref, s)) for s in sorted(at)), b]))
            g = [(s, e) for s, e in T.gaps(w.ref, line) if not any(s - 300 < z < e + 300 for z in at)]
            if g:
                at.append(T.clear_spot(w.ref, w.f, *g[0]))
            if k in (2, 3, 4, 6):
                line = F.ask(w, nav, w.ref, sorted(at), a)
                m, _ = F.minutes_of(w.lonlats(line))
                out["ceiling"][k] = [round(m + w.traffic(line) - w.time, 1), len(at)]
        if out["ceiling"][6][0] >= 2:
            out["bad"] = dict(ref=[[round(v, 5) for v in p] for p in w.lonlats(w.ref)][::1], nav=[[round(v, 5) for v in p] for p in w.lonlats(line)],
                              late=round(w.traffic(line), 1), via=[w.f.lonlat(w.ref.interpolate(x)) for x in sorted(at)])
        return out
    except Exception as e:
        return dict(out, error=f"{type(e).__name__}: {str(e)[:160]}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data")
    p.add_argument("out")
    p.add_argument("--nav", choices=F.URL, default="osrm")
    p.add_argument("--trips", type=int, default=30)
    p.add_argument("--jobs", type=int, default=4)
    a = p.parse_args()
    T.init(a.data, F.URL["osrm"])
    stations = json.load(open(f"{a.data}/chargers.json"))
    tree = STRtree([Point(s[0], s[1]) for s in stations])
    jobs = [(u[:2], v[:2], sc, 1000 * t + 10 * k + i, a.nav, dict(trip=t, leg=k))
            for t, trip in enumerate(T.pick_trips(100)[:a.trips]) for k, (u, v) in enumerate(T.split(trip, tree, stations)) for i, sc in enumerate(F.SCENES)]
    with Pool(a.jobs, T.init, (a.data, F.URL["osrm"])) as pool:
        rows = list(pool.imap_unordered(one, jobs))
    Path(a.out).mkdir(parents=True, exist_ok=True)
    Path(a.out, f"habits-{a.nav}.json").write_text(json.dumps(rows))
    clear = [r for r in rows if "share" in r]
    learn, test = [r for r in clear if r["trip"] < a.trips // 2], [r for r in clear if r["trip"] >= a.trips // 2]
    mean = lambda rs, i: st.mean(r["share"][i] for r in rs)
    order = sorted(range(len(LIB)), key=lambda i: -mean(learn, i))
    base = LIB.index(dict(use_distance=0, use_highways=0.5, use_tolls=0.5, top_speed=140))
    out = [f"## Nav {a.nav}: {len(clear)} legs, {sum('error' in r for r in rows)} errors", "",
           f"Share of the nav's own route reproduced, on legs not used to learn: plain setting {100 * mean(test, base):.1f} %, other engine {100 * st.mean(r['other'] for r in test):.1f} %, "
           f"learned setting {100 * mean(test, order[0]):.1f} % {LIB[order[0]]}", "", "Best five while learning: " + "; ".join(f"{100 * mean(learn, i):.1f} % {list(LIB[i].values())}" for i in order[:5]), "",
           "Ceiling, less than 2 min lost, when the nav is known perfectly:", "", "| Scene | 2 points | 3 | 4 | 6 |", "| --- | --- | --- | --- | --- |"]
    for sc in F.SCENES:
        g = [r for r in rows if r["scene"] == sc and "ceiling" in r]
        out.append(f"| {sc} ({len(g)}) | " + " | ".join(f"{T.pct(g, lambda r: r['ceiling'][k][0] < 2):.1f} %" for k in (2, 3, 4, 6)) + " |")
    text = "\n".join(out)
    Path(a.out, f"habits-{a.nav}.md").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
