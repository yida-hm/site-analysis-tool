"""Isochrones: how far you can walk from the Site in 5, 10 and 20 minutes, on the real path network.

Never circles (House Style rule 2). Walking is measured along every walkable street and path in
OpenStreetMap from the points where the network meets the Site, at 80 m a minute (4.8 km/h). The reach is
drawn as a band 35 m either side of each walked line, smoothed, and water is cut out: nobody walks on it.
"""
import math

import networkx as nx
import shapely
from shapely.geometry import MultiLineString, Point, Polygon
from shapely.ops import unary_union

WALK_M_PER_MIN = 80
BANDS = (5, 10, 20)
REACH_BUFFER_M = 35
SMOOTH_M = 60
NOTE = ("Isochrones: walking at 4.8 km/h along the OpenStreetMap street and path network from the Site's edge; "
        "water excluded.")


class NoNetwork(ValueError):
    pass


def graph(movement):
    G = nx.Graph()
    pos = {}
    for nodes, coords, _ in movement.graph_ways:
        for (a, pa), (b, pb) in zip(zip(nodes, coords), zip(nodes[1:], coords[1:])):
            pos[a], pos[b] = pa, pb
            G.add_edge(a, b, length=math.dist(pa, pb))
    return G, pos


def sources(G, pos, site):
    """Network nodes where you can step off the Site: inside it or within 15 m, else within 80 m."""
    nodes = list(G.nodes)
    xy = shapely.points([pos[n] for n in nodes])
    for d in (15, 80):
        zone = site.buffer(d)
        shapely.prepare(zone)
        hit = shapely.contains(zone, xy)
        found = {n for n, h in zip(nodes, hit) if h}
        if found:
            return found
    raise NoNetwork("No street or path comes within 80 m of the Site, so Isochrones can't be measured.")


def compute(site, movement, water=(), bands=BANDS):
    """{minutes: polygon} for each band, plus a count of the network edges walked."""
    G, pos = graph(movement)
    if not G.number_of_edges():
        raise NoNetwork("There is no street or path network in the fetched context. Refresh context.")
    src = sources(G, pos, site)
    limit = max(bands) * WALK_M_PER_MIN
    dist = nx.multi_source_dijkstra_path_length(G, src, cutoff=limit, weight="length")
    near = [w for w in water if w.is_valid and w.distance(site) < limit + 500]
    wet = unary_union(near) if near else None
    out = {}
    for minutes in sorted(bands, reverse=True):
        lim = minutes * WALK_M_PER_MIN
        segs = []
        for u, v, d in G.edges(data=True):
            du, dv = dist.get(u), dist.get(v)
            if du is None and dv is None:
                continue
            pu, pv, ln = pos[u], pos[v], d["length"]
            if du is not None and dv is not None and du <= lim and dv <= lim:
                segs.append((pu, pv))
                continue
            for da, pa, pb in ((du, pu, pv), (dv, pv, pu)):  # partly walked edge at the frontier
                if da is not None and da < lim and ln > 0:
                    f = min(1.0, (lim - da) / ln)
                    segs.append((pa, (pa[0] + (pb[0] - pa[0]) * f, pa[1] + (pb[1] - pa[1]) * f)))
        reach = MultiLineString(segs).buffer(REACH_BUFFER_M, quad_segs=4)
        reach = unary_union([reach, site]).buffer(SMOOTH_M, quad_segs=4).buffer(-SMOOTH_M, quad_segs=4)
        polys = list(reach.geoms) if reach.geom_type == "MultiPolygon" else [reach]
        cleaned = unary_union([Polygon(p.exterior, [h for h in p.interiors if Polygon(h).area > 40000])
                               for p in polys])
        if wet is not None:
            cleaned = cleaned.difference(wet)
        out[minutes] = cleaned.simplify(3)
    # Whatever is reached in 5 minutes is reached in 10: nest them, or smoothing can let a band poke out
    smaller = None
    for minutes in sorted(out):
        if smaller is not None:
            out[minutes] = out[minutes].union(smaller)
        smaller = out[minutes]
    return out


def label_points(bands, centre, avoid, inside, min_gap=None):
    """Where to put each band's '5 min' label: on its edge, on a ray from the Site, clear of the key and
    far enough apart to read (bands can share an edge, along a canal for instance)."""
    best, best_gap = None, -1
    for ang in range(15, 360, 30):
        pts = {}
        ray_end = (centre.x + 6000 * math.cos(math.radians(ang)), centre.y + 6000 * math.sin(math.radians(ang)))
        ray = shapely.linestrings([(centre.x, centre.y), ray_end])
        for m, poly in bands.items():
            hit = ray.intersection(poly.boundary)
            cands = [hit] if hit.geom_type == "Point" else list(getattr(hit, "geoms", []))
            cands = [p for p in cands if inside.contains(p) and not avoid.contains(p)]
            if cands:
                pts[m] = max(cands, key=lambda p: p.distance(centre))
        ps = list(pts.values())
        gap = min((a.distance(b) for i, a in enumerate(ps) for b in ps[i + 1:]), default=0)
        score = (len(pts), gap)
        if best is None or score > (len(best), best_gap):
            best, best_gap = pts, gap
        if len(pts) == len(bands) and min_gap is not None and gap >= min_gap:
            return pts
    return best or {}


def within_walk(points, band):
    shapely.prepare(band)
    return [p for p in points if band.contains(p if isinstance(p, Point) else p.point)]
