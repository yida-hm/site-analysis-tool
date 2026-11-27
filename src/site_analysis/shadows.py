"""Shadows cast by buildings on level ground, and hours of direct sun across the ground through a day.

A building is a prism: its shadow is the footprint swept along the sun's direction by height / tan(elevation).
Shadows are drawn on grid north maps, so the sun's true azimuth is turned to grid north first. Terrain is not
modelled (the Source Line says so).
"""
import math

import numpy as np
import shapely
from shapely.affinity import translate

from . import solar

MAX_SHADOW_M = 600   # a sun just above the horizon throws shadows for kilometres; beyond this, it's all shade
NOTE = "Shadows on level ground; terrain not modelled. Sun positions: NOAA solar algorithm."


def direction(sun, lon, lat):
    """Unit vector (east, north) along which shadows fall, in British National Grid."""
    b = math.radians(solar.grid_azimuth(sun, lon, lat) + 180)
    return math.sin(b), math.cos(b)


def _parts(g):
    return list(g.geoms) if hasattr(g, "geoms") else [g]


def pieces(buildings, heights, sun, lon, lat, max_len=MAX_SHADOW_M):
    """The shadow as an array of simple pieces (footprints, swept footprints, swept edges) whose union is the
    shadow. Testing points against the pieces avoids the costly union."""
    k = 1 / math.tan(math.radians(max(sun.elevation, 0.05)))
    ux, uy = direction(sun, lon, lat)
    quads, solids = [], []
    for poly, h in zip(buildings, heights):
        length = min(h * k, max_len)
        dx, dy = ux * length, uy * length
        for part in _parts(poly):
            if part.is_empty or part.geom_type != "Polygon":
                continue
            solids += [part, translate(part, dx, dy)]
            for ring in (part.exterior, *part.interiors):
                c = np.asarray(ring.coords)[:, :2]
                a, b = c[:-1], c[1:]
                quads.append(np.stack([a, b, b + (dx, dy), a + (dx, dy), a], axis=1))
    polys = shapely.polygons(np.concatenate(quads)) if quads else np.array([], dtype=object)
    if len(polys):
        polys = polys[shapely.area(polys) > 1e-6]
    return np.concatenate([np.array(solids, dtype=object), polys])


def cast(buildings, heights, sun, lon, lat, max_len=MAX_SHADOW_M):
    """Union of the shadows of these buildings (with their own footprints), or None if the sun is down."""
    if not sun.up:
        return None
    k = 1 / math.tan(math.radians(max(sun.elevation, 0.05)))
    ux, uy = direction(sun, lon, lat)
    quads, solids = [], []
    for poly, h in zip(buildings, heights):
        length = min(h * k, max_len)
        dx, dy = ux * length, uy * length
        for part in _parts(poly):
            if part.is_empty or part.geom_type != "Polygon":
                continue
            solids += [part, translate(part, dx, dy)]
            for ring in (part.exterior, *part.interiors):
                c = np.asarray(ring.coords)[:, :2]
                a, b = c[:-1], c[1:]
                q = np.stack([a, b, b + (dx, dy), a + (dx, dy), a], axis=1)
                quads.append(q)
    if not solids:
        return shapely.Polygon()
    polys = shapely.polygons(np.concatenate(quads)) if quads else np.array([])
    polys = polys[shapely.area(polys) > 1e-6] if len(polys) else polys
    return shapely.union_all(np.concatenate([np.array(solids, dtype=object), polys]))


def sun_hours(buildings, heights, bounds, day, lat, lon, cell=2.0, step_min=10, reach=300, within=None):
    """Hours of direct sun on each ground cell of a grid over bounds. Cells under a roof, or outside `within`
    (a BNG geometry) if given, are NaN.

    Returns (xs, ys, hours) with hours shaped (len(ys), len(xs))."""
    minx, miny, maxx, maxy = bounds
    xs = np.arange(minx + cell / 2, maxx, cell)
    ys = np.arange(miny + cell / 2, maxy, cell)
    X, Y = np.meshgrid(xs, ys)
    fx, fy = X.ravel(), Y.ravel()
    keep = shapely.contains_xy(within, fx, fy) if within is not None else np.ones(fx.shape, dtype=bool)
    pts = shapely.points(fx[keep], fy[keep])
    region = shapely.box(*bounds).buffer(reach)
    near = [(b, h) for b, h in zip(buildings, heights) if b.intersects(region)]
    bs = [b for b, _ in near]
    hs = [h for _, h in near]
    lit_k = np.zeros(len(pts))
    for _, sun in solar.day_positions(day, lat, lon, step_min):
        if not bs:
            lit_k += 1
            continue
        tree = shapely.STRtree(pieces(bs, hs, sun, lon, lat, max_len=reach))
        shaded = np.zeros(len(pts), dtype=bool)
        shaded[np.unique(tree.query(pts, predicate="intersects")[0])] = True
        lit_k += ~shaded
    lit = np.full(fx.shape, np.nan)
    lit[keep] = lit_k
    hours = lit * step_min / 60
    if bs:
        roofs = shapely.union_all(np.array(bs, dtype=object))
        shapely.prepare(roofs)
        hours[shapely.contains_xy(roofs, fx, fy)] = np.nan
    return xs, ys, hours.reshape(Y.shape)


def share_with_sun(xs, ys, hours, area, threshold=2.0):
    """Fraction of the open ground inside area that gets at least threshold hours."""
    X, Y = np.meshgrid(xs, ys)
    inside = shapely.contains_xy(area, X.ravel(), Y.ravel()).reshape(X.shape) & ~np.isnan(hours)
    if not inside.any():
        return None
    return float((hours[inside] >= threshold).mean())
