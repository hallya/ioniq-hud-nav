"""Can a few points make one route planner follow another's route? Main roads of France.

"Google" plans with the true traffic. "Nav" plans with its own, different view of traffic.
"Blind" never looks at the nav's route: it guesses with stand-in planners, as the real app must.
"""
import random
import statistics as st
import sys

import networkx as nx
from fr_graph import DATA, build, km

def path(G, a, b, w):
    return nx.bidirectional_dijkstra(G, a, b, weight=w)[1]

def via(G, a, b, pts, w):
    """Route a -> each point (a directed road section) -> b."""
    out, cur = [a], a
    for u, v in pts:
        out += path(G, cur, u, w)[1:] + [v]
        cur = v
    return out + path(G, cur, b, w)[1:]

def edges(p):
    return list(zip(p, p[1:]))

def cost(G, p, w):
    return sum(G[u][v][w] for u, v in edges(p))

def gaps(ref, other):
    """Stretches of ref (index ranges) that other does not drive."""
    have, out, start = set(edges(other)), [], None
    for i, e in enumerate(edges(ref) + [None]):
        if e is not None and e not in have:
            start = i if start is None else start
        elif start is not None:
            out.append((start, i)); start = None
    return out

def choose(G, ref, planners, limit=12):
    """Add a point in the middle of the longest uncovered stretch until every planner follows ref."""
    a, b, E, idx = ref[0], ref[-1], edges(ref), []
    while len(idx) < limit:
        worst = None
        for w in planners:
            for s, e in gaps(ref, via(G, a, b, [E[i] for i in sorted(idx)], w)):
                L = sum(G[u][v]["km"] for u, v in E[s:e])
                if worst is None or L > worst[0]:
                    worst = (L, s, e)
        if worst is None:
            break
        _, s, e = worst
        half, run, pick = worst[0] / 2, 0, s
        for i in range(s, e):
            run += G[E[i][0]][E[i][1]]["km"]
            if run >= half:
                pick = i; break
        if pick in idx:
            break
        idx.append(pick)
    return idx

def views(G, rng, jam=0.12, aware=0.8):
    for u, v, d in G.edges(data=True):
        t = d["min"] * rng.uniform(0.95, 1.1)
        if rng.random() < jam:
            t *= rng.uniform(1.3, 2.5)
        d["google"] = t
        d["free"] = d["min"]
        d["nav"] = t * rng.uniform(0.85, 1.18) if rng.random() < aware else d["min"] * rng.uniform(0.95, 1.1)
        for k in range(4):
            d[f"s{k}"] = t * rng.uniform(0.85, 1.18) if rng.random() < 0.8 else d["min"] * rng.uniform(0.95, 1.1)

def main(n=400, seed=1, jam=0.12, aware=0.8):
    rng = random.Random(seed)
    G, pos = build(f"{DATA}/roads.geojson")
    nodes = [x for x in G if 43 < pos[x][1] < 50.8 and -4 < pos[x][0] < 7.5]
    stand = ["free", "s0", "s1", "s2", "s3"]
    rows = []
    while len(rows) < n:
        a, b = rng.sample(nodes, 2)
        if not 110 < km(pos[a], pos[b]) < 230:
            continue
        views(G, rng, jam, aware)
        ref = path(G, a, b, "google")
        L, T = cost(G, ref, "km"), cost(G, ref, "google")
        E = edges(ref)
        def score(idx):
            p = via(G, a, b, [E[i] for i in sorted(idx)], "nav")
            miss = sum(sum(G[u][v]["km"] for u, v in E[s:e]) for s, e in gaps(ref, p))
            return 1 - miss / L, cost(G, p, "google") - T
        know = choose(G, ref, ["nav"])
        blind = choose(G, ref, stand)
        rows.append(dict(km=L, none=score([]), know=score(know), nk=len(know), blind=score(blind), nb=len(blind), two=score(blind[:2])))
    ok = lambda k: 100 * sum(r[k][0] > 0.97 for r in rows) / n
    late = lambda k: st.mean(r[k][1] for r in rows)
    late5 = lambda k: 100 * sum(r[k][1] > 5 for r in rows) / n
    print(f"{n} legs, median {st.median(r['km'] for r in rows):.0f} km")
    for k, t in (("none", "charger only"), ("two", "2 points, one send"), ("blind", "sliding, blind"), ("know", "if nav route were known")):
        print(f"{t:26s} same route {ok(k):5.1f} %   mean loss {late(k):4.1f} min   loss > 5 min {late5(k):4.1f} %")
    for k in ("nk", "nb"):
        v = sorted(r[k] for r in rows)
        s = [1 + max(0, x - 2) for x in v]
        print(k, "points median", st.median(v), "p90", v[int(.9 * n)], "max", v[-1], "| sends median", st.median(s), "p90", sorted(s)[int(.9 * n)], "| <=2 points", round(100 * sum(x <= 2 for x in v) / n), "%")

if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[0]) if a else 400, int(a[1]) if len(a) > 1 else 1, float(a[2]) if len(a) > 2 else 0.12, float(a[3]) if len(a) > 3 else 0.8)
