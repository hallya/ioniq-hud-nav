"""Main-road graph of France and its borders from Natural Earth (public domain)."""
import json
import math
import os
import networkx as nx
from shapely.geometry import shape, LineString
from shapely.ops import unary_union

DATA = os.environ.get("SIM_DATA", "/tmp/hudnav-sim")
BOX = (-5.0, 42.3, 8.3, 51.2)
SPEED = {"exp": 118.0, "Major Highway": 82.0, "Secondary Highway": 72.0, "Road": 62.0}

def km(a, b):
    la = math.radians((a[1] + b[1]) / 2)
    return math.hypot((a[0] - b[0]) * 111.32 * math.cos(la), (a[1] - b[1]) * 110.57)

def load(path):
    out = {}
    for f in json.load(open(path))["features"]:
        t = f["properties"].get("type") or ""
        if "Ferry" in t:
            continue
        g = shape(f["geometry"])
        x, y = g.centroid.x, g.centroid.y
        if not (BOX[0] < x < BOX[2] and BOX[1] < y < BOX[3]):
            continue
        cls = "exp" if f["properties"].get("expressway") == 1 else t
        cls = cls if cls in SPEED else "Road"
        out.setdefault(cls, []).append(g)
    return out

def close_gaps(G, pos, reach=9.0):
    """Natural Earth leaves small gaps between lines: join near nodes that are far apart by road."""
    nodes = list(G)
    for i, a in enumerate(nodes):
        near = sorted((km(pos[a], pos[b]), b) for b in nodes if b != a and abs(pos[a][1] - pos[b][1]) < 0.09)
        for d, b in near[:4]:
            if d > reach or G.has_edge(a, b):
                continue
            if G.degree(a) > 1 and d > 4:
                continue
            try:
                far = nx.dijkstra_path_length(G, a, b, weight="km") > 4 * d + 5
            except nx.NetworkXNoPath:
                far = True
            if far:
                G.add_edge(a, b, km=max(d, 0.1), min=max(d, 0.1) / 80 * 60, cls="join")

def build(path, snap=0.004):
    by = load(path)
    lines = []
    for cls, gs in by.items():
        for g in gs:
            for l in (g.geoms if g.geom_type.startswith("Multi") else [g]):
                lines.append((cls, l))
    noded = unary_union([l for _, l in lines])
    tree = {cls: unary_union(gs).buffer(0.0008) for cls, gs in by.items()}
    G = nx.Graph()
    key = lambda p: (round(p[0] / snap), round(p[1] / snap))
    pos = {}
    for l in noded.geoms:
        c = list(l.coords)
        a, b = key(c[0]), key(c[-1])
        if a == b:
            continue
        pos.setdefault(a, c[0])
        pos.setdefault(b, c[-1])
        mid = l.interpolate(0.5, normalized=True)
        cls = next((k for k in ("exp", "Major Highway", "Secondary Highway", "Road") if k in tree and tree[k].contains(mid)), "Road")
        d = sum(km(c[i], c[i + 1]) for i in range(len(c) - 1))
        t = d / SPEED[cls] * 60
        if not G.has_edge(a, b) or G[a][b]["min"] > t:
            G.add_edge(a, b, km=d, min=t, cls=cls)
    close_gaps(G, pos)
    big = max(nx.connected_components(G), key=len)
    G = G.subgraph(big).copy()
    return G, {n: pos[n] for n in G}

if __name__ == "__main__":
    G, pos = build(f"{DATA}/roads.geojson")
    print(G.number_of_nodes(), G.number_of_edges(), round(sum(d["km"] for *_, d in G.edges(data=True))), "km")
    from collections import Counter
    print(Counter(d["cls"] for *_, d in G.edges(data=True)))
    C = {"Paris": (2.35, 48.85), "Lyon": (4.84, 45.76), "Lille": (3.06, 50.63), "Rennes": (-1.68, 48.11), "Bordeaux": (-0.58, 44.84), "Marseille": (5.37, 43.30), "Strasbourg": (7.75, 48.57), "Dijon": (5.04, 47.32), "Toulouse": (1.44, 43.60), "Nantes": (-1.55, 47.22)}
    near = lambda p: min(G, key=lambda n: km(pos[n], p))
    for a, b in [("Paris", "Lyon"), ("Paris", "Lille"), ("Paris", "Rennes"), ("Paris", "Bordeaux"), ("Lyon", "Marseille"), ("Paris", "Strasbourg"), ("Bordeaux", "Toulouse")]:
        p = nx.shortest_path(G, near(C[a]), near(C[b]), weight="min")
        print(a, b, len(p), round(nx.path_weight(G, p, "km")), "km", round(nx.path_weight(G, p, "min") / 60, 1), "h")
