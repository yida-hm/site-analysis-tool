"""Topography in plan: hillshade, contours at an interval suited to the relief, and the Site's levels."""
import base64
import math

import contourpy
import numpy as np
import pymupdf
from shapely.geometry import LineString

from .. import terrain
from ..render.svg import label_along, text
from ..style import INK, INK_2, LINE, THEMES
from .common import arrow_head, line_sample, tint_sample
from .plan import Content, PlanTheme

TOPO = THEMES["topo"].hue
SHADE_STRENGTH = 0.5


def raster(view, dem_bounds, rgba, mm_per_px):
    """An RGBA array (row 0 = north) placed over its BNG bounds as an embedded PNG."""
    h, w = rgba.shape[:2]
    pm = pymupdf.Pixmap(pymupdf.csRGB, w, h, np.ascontiguousarray(rgba, dtype=np.uint8).tobytes(), 1)
    data = base64.b64encode(pm.tobytes("png")).decode()
    x0, y1 = view.xy(dem_bounds[0], dem_bounds[3])
    x1, y0 = view.xy(dem_bounds[2], dem_bounds[1])
    return (f'<image x="{x0:.2f}" y="{y1:.2f}" width="{x1 - x0:.2f}" height="{y0 - y1:.2f}" '
            f'preserveAspectRatio="none" href="data:image/png;base64,{data}"/>')


def upsample(z, factor):
    """Bilinear enlargement, so the hillshade prints smooth rather than in 5 m squares."""
    if factor <= 1:
        return z
    ny, nx = z.shape
    yi = np.linspace(0, ny - 1, (ny - 1) * factor + 1)
    xi = np.linspace(0, nx - 1, (nx - 1) * factor + 1)
    j0 = np.clip(np.floor(yi).astype(int), 0, ny - 2)
    i0 = np.clip(np.floor(xi).astype(int), 0, nx - 2)
    ty = (yi - j0)[:, None]
    tx = (xi - i0)[None, :]
    a = z[j0][:, i0]
    b = z[j0][:, i0 + 1]
    c = z[j0 + 1][:, i0]
    d = z[j0 + 1][:, i0 + 1]
    return (1 - ty) * ((1 - tx) * a + tx * b) + ty * ((1 - tx) * c + tx * d)


def hillshade_svg(view, dem):
    shade = terrain.hillshade(dem)
    flat = math.sin(math.radians(45))  # level ground under the default light: no tone
    dark = np.clip((flat - shade) / flat, 0, 1)
    light = np.clip((shade - flat) / (1 - flat), 0, 1)
    mm_per_cell = dem.cell / view.mpm
    factor = int(max(1, min(4, round(mm_per_cell / 0.25))))
    dark, light = upsample(dark, factor), upsample(light, factor)
    rgba = np.zeros(dark.shape + (4,), dtype=float)
    # shaded slopes darken, lit slopes lighten a touch: the land reads in relief without colour
    rgba[..., :3] = np.where((dark > 0)[..., None], 26, 255)
    rgba[..., 3] = np.where(dark > 0, dark * 255 * SHADE_STRENGTH, light * 255 * 0.35)
    return raster(view, dem.bounds, rgba[::-1], mm_per_cell / factor)


def contours_svg(view, dem, interval, index_every=5):
    ny, nx = dem.z.shape
    xs = dem.x0 + np.arange(nx) * dem.cell
    ys = dem.y0 + np.arange(ny) * dem.cell
    gen = contourpy.contour_generator(xs, ys, dem.z, line_type=contourpy.LineType.Separate)
    lo = math.ceil(np.nanmin(dem.z) / interval) * interval
    hi = math.floor(np.nanmax(dem.z) / interval) * interval
    minor, major, labels = [], [], []
    level = lo
    k = 0
    while level <= hi + 1e-9 and k < 400:
        lines = [LineString(seg) for seg in gen.lines(level) if len(seg) > 1]
        is_index = abs(round(level / (interval * index_every)) * interval * index_every - level) < 1e-6
        (major if is_index else minor).extend(lines)
        if is_index:
            longest = sorted(lines, key=lambda g: g.intersection(view.bounds).length, reverse=True)[:2]
            fmt = f"{level:.0f}" if interval >= 1 else f"{level:.1f}"
            labels += [label_along(view, ln, fmt, 6, INK_2, frac=0.5, weight=500, min_len_mm=25) for ln in longest]
        level = round(level + interval, 6)
        k += 1
    return (f'<g id="Contours" fill="none" stroke="{TOPO}" stroke-linejoin="round">'
            f'<g stroke-width="{LINE["contour_minor"]}">' + "".join(f'<path d="{view.d(g)}"/>' for g in minor) + "</g>"
            f'<g stroke-width="{LINE["band"]}">' + "".join(f'<path d="{view.d(g)}"/>' for g in major) + "</g></g>",
            labels)


def level_marker(view, x, y, value, above=True):
    px, py = view.xy(x, y)
    return (f'<path d="M{px - 1:.2f},{py:.2f}H{px + 1:.2f}M{px:.2f},{py - 1:.2f}V{py + 1:.2f}" stroke="{INK}" '
            f'stroke-width="0.25"/>' + text(px + 1.4, py + (-0.8 if above else 2.4), f"{value:.1f}", 6, 600, INK,
                                           "start", True))


class Topography(PlanTheme):
    kind = "topography"
    title = "Topography"

    def sources(self, appr, o):
        dem = appr.terrain()
        notes = [dem.note] if dem.note else []
        return ["study"], [dem.credit], notes + ["Levels in metres above sea level."]

    def draw(self, appr, view, o):
        dem = appr.terrain()
        try:
            sub = dem.clip(view.bounds.buffer(dem.cell * 3).bounds)
        except terrain.TerrainProblem:
            from ..appraisal import NotReady
            raise NotReady("The ground levels don't cover this Frame. Refresh context.") from None
        inside = sub.clip(view.bounds.bounds)
        relief = float(np.nanmax(inside.z) - np.nanmin(inside.z))
        interval = terrain.contour_interval(relief)
        contours, labels = contours_svg(view, sub, interval)
        site = appr.site.boundary
        lo, hi, p_lo, p_hi = terrain.site_levels(sub, site)
        fall = hi - lo
        marks = [level_marker(view, *p_hi, hi), level_marker(view, *p_lo, lo, above=False)]
        if fall > 0.5:  # an arrow down the slope, from the highest point to the lowest
            (x0, y0), (x1, y1) = view.xy(*p_hi), view.xy(*p_lo)
            ang = math.atan2(y1 - y0, x1 - x0)
            ln = math.hypot(x1 - x0, y1 - y0)
            if ln > 8:
                xa, ya = x0 + math.cos(ang) * 3, y0 + math.sin(ang) * 3
                xb, yb = x1 - math.cos(ang) * 3, y1 - math.sin(ang) * 3
                marks.append(f'<line x1="{xa:.2f}" y1="{ya:.2f}" x2="{xb - math.cos(ang) * 1.8:.2f}" '
                             f'y2="{yb - math.sin(ang) * 1.8:.2f}" stroke="{INK}" stroke-width="0.35"/>'
                             + arrow_head(xb, yb, ang, INK, 2.0, 1.6))
        direction = terrain.bearing_name(p_lo[0] - p_hi[0], p_lo[1] - p_hi[1])
        lines = [f"Highest {hi:.1f} m, lowest {lo:.1f} m",
                 f"Falls {fall:.1f} m towards the {direction}" if fall > 0.5 else "Close to level"]
        rows = [(line_sample(TOPO, LINE["band"]), f"Contour every {interval * 5:g} m"),
                (line_sample(TOPO, LINE["contour_minor"]), f"Contour every {interval:g} m"),
                (tint_sample(INK, SHADE_STRENGTH * 0.6, 0), "Hillshade, lit from the north-west")]
        return Content(layers=[f'<g id="Hillshade">{hillshade_svg(view, sub)}</g>', contours],
                       labels=labels + marks, key_rows=rows, sections=[("SITE LEVELS", lines)], themes={"topo"},
                       notes=[dem.note] if dem.note else [])
