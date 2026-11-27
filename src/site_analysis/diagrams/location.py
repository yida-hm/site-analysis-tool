"""Location: the Site in its town, with the Study Area in a spotlight."""
from collections import defaultdict

from shapely.geometry import box
from shapely.ops import linemerge

from ..frames import FRAMES, LOCATION_SCALES
from ..render.svg import (MapView, document, group, label_along, leader_label, lines, polygons,
                          source_line, text, text_width_mm, veil_outside)
from ..style import (BUILT_UP, GREEN_BASE, INK, INK_2, PAPER, PT, ROAD_CASING, VEIL, WATER_BASE, WATER_TEXT,
                     WOOD_BASE)
from .common import Diagram, furniture, site_outline, site_sample, source_sentence, study_area_edge, study_area_sample

ROAD_MM = {  # printed widths, independent of scale
    "residential": 0.22, "unclassified": 0.3, "tertiary_link": 0.4, "tertiary": 0.55,
    "secondary_link": 0.45, "secondary": 0.7, "primary_link": 0.5, "primary": 0.85,
    "trunk_link": 0.55, "trunk": 1.0, "motorway_link": 0.6, "motorway": 1.2,
}
MAJOR = {"motorway", "trunk", "primary", "secondary"}
PLACE_STYLE = {  # pt, weight, uppercase
    "city": (9, 600, True), "town": (9, 600, True), "suburb": (7, 500, False),
    "village": (7, 500, False), "neighbourhood": (6, 400, False), "hamlet": (6, 400, False),
}
PLACE_ORDER = list(PLACE_STYLE)


def _roads(view, roads):
    vis = [(c, g) for c, g in roads if c in ROAD_MM and g.intersects(view.bounds)]
    vis.sort(key=lambda r: ROAD_MM[r[0]])
    casing = "".join(f'<path d="{view.d(g)}" stroke-width="{ROAD_MM[c] + 0.25:.2f}" '
                     f'stroke="{"#B9B9B4" if c.replace("_link", "") in MAJOR else ROAD_CASING}"/>' for c, g in vis)
    fill = "".join(f'<path d="{view.d(g)}" stroke-width="{ROAD_MM[c]:.2f}"/>' for c, g in vis)
    attrs = 'fill="none" stroke-linecap="round" stroke-linejoin="round"'
    return group("Roads", f'<g {attrs}>{casing}</g>', f'<g {attrs} stroke="{PAPER}">{fill}</g>')


def _merged(items):
    by = defaultdict(list)
    for name, line in items:
        by[name].append(line)
    for name, ls in by.items():
        m = linemerge(ls)
        yield name, (max(m.geoms, key=lambda g: g.length) if m.geom_type == "MultiLineString" else m)


def _places(view, places, blocked):
    out, placed = [], list(blocked)
    for name, kind, pt in sorted(places, key=lambda p: PLACE_ORDER.index(p[1])):
        if not view.bounds.buffer(-view.mpm * 6).contains(pt):
            continue
        size, weight, upper = PLACE_STYLE[kind]
        label = name.upper() if upper else name
        x, y = view.xy(pt.x, pt.y)
        tw = text_width_mm(label, size) * (1.2 if upper else 1.0)
        bb = box(x - tw / 2 - 1, y - size * PT - 0.5, x + tw / 2 + 1, y + 1)
        if any(bb.intersects(p) for p in placed):
            continue
        placed.append(bb)
        extra = 'letter-spacing="0.6"' if upper else ""
        out.append(text(x, y, label, size, weight, INK, "middle", True, extra))
    return group("Place_names", *out)


def build(appr, frame="full", scale=25000):
    if scale not in LOCATION_SCALES:
        raise ValueError(f"Location uses 1:{LOCATION_SCALES[0]} or 1:{LOCATION_SCALES[1]}")
    site = appr.require_site()
    layers = appr.layers("location")
    w, h = FRAMES[frame]
    sentence, credits = source_sentence(appr, ["location"])
    source_svg, strip = source_line(w, h, sentence)
    c = site.boundary.centroid
    view = MapView((w, h), (c.x, c.y), scale, anchor_mm=(w / 2, (h - strip) / 2))
    appr.require_coverage("location", view.bounds)
    area = appr.study_area

    base = group(
        "Base_map",
        polygons(view, view.visible(layers.built_up), BUILT_UP),
        polygons(view, view.visible(layers.green), GREEN_BASE),
        polygons(view, view.visible(layers.wood), WOOD_BASE),
        lines(view, view.visible([g for _, g in layers.waterways]), f'stroke="{WATER_BASE}" stroke-width="0.6"'),
        polygons(view, view.visible(layers.water), WATER_BASE),
        lines(view, view.visible(layers.rail), f'stroke="{INK_2}" stroke-width="0.35"'),
        _roads(view, layers.roads),
    )
    focus = group("Study_area", veil_outside(view, area, VEIL * 0.8), study_area_edge(view, area))

    sx, sy = view.xy(c.x, c.y)
    site_label_box = box(sx, sy - 14, sx + 16 + text_width_mm(appr.name, 7) + 4, sy - 8)
    rows = [(site_sample, "Site"), (study_area_sample, f"Study Area ({appr.study_distance} m)")]
    key_box = box(0, 0, 70, 6.5 + 5.2 * len(rows) + 6)
    blocked = [key_box, box(w - 14, 0, w, 14), box(0, h - strip - 12, 70, h), site_label_box,
               box(sx - 6, sy - 6, sx + 6, sy + 6)]
    refs = {}
    for name, ref, cls, line in layers.road_names:
        if ref and cls in MAJOR:
            refs.setdefault(ref.split(";")[0], []).append(line)
    labels = group(
        "Labels",
        *(label_along(view, line, name, 7, WATER_TEXT, frac=0.35, weight=500) for name, line in _merged(layers.waterways)),
        *(label_along(view, line, ref, 6, INK, frac=0.5, weight=600, min_len_mm=20)
          for ref, line in _merged([(r, g) for r, ls in refs.items() for g in ls])),
        _places(view, layers.places, blocked),
        leader_label(sx, sy, appr.name, dx=16, dy=-11),
    )
    svg = document(w, h, f"{appr.name} · Location", base, focus,
                   site_outline(view, site.boundary, fill_opacity=0.25), labels,
                   group("Furniture", *furniture(w, h, strip, scale, rows)), source_svg)
    return Diagram("location", frame, scale, svg, credits)
