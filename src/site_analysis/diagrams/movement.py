"""Movement Themes: Isochrones, public transport and the footpath network."""
import re

from shapely.geometry import box

from .. import isochrones as iso
from ..frames import LOCATION_SCALES, PLAN_SCALES
from ..render.svg import label_along, text, text_width_mm
from ..style import INK, LINE, PAPER, PT, THEMES
from .common import dot_sample, line_sample, square_sample, tint_sample
from .location import _places
from .plan import Content, PlanTheme, key_box

PED = THEMES["ped"].hue
PTH = THEMES["pt"].hue
BAND_STYLE = {20: (0.05, 0.25, "1.2 0.7"), 10: (0.09, 0.30, None), 5: (0.15, 0.40, None)}
BUS_MODES = {"bus", "coach", "trolleybus"}
RAIL_MODES = {"train", "tram", "light_rail", "subway"}


def _frame_blocks(view, rows, sections=()):
    """Frame areas labels must avoid: key, north point, scale bar."""
    return [key_box(rows, sections), box(view.w - 14, 0, view.w, 14), box(0, view.h - 22, 70, view.h)]


def band_layers(view, bands, fill=True, minutes=iso.BANDS):
    out = []
    order = sorted(minutes, reverse=True)
    if fill:
        out += [f'<path d="{view.d(bands[m])}" fill="{PED}" fill-opacity="{BAND_STYLE[m][0]}" fill-rule="evenodd"/>'
                for m in order]
    for m in order:
        _, w, dash = BAND_STYLE[m]
        da = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(f'<path d="{view.d(bands[m])}" fill="none" stroke="{PED}" stroke-width="{w}"{da} '
                   f'stroke-linejoin="round"/>')
    return out


def band_labels(view, bands, site, blocks):
    inside = view.bounds.buffer(-view.mpm * 6)
    avoid = None
    for b in blocks:  # frame-mm boxes -> BNG
        x0, y0, x1, y1 = b.bounds
        g = box(view.cx + (x0 - view.ax) * view.mpm, view.cy - (y1 - view.ay) * view.mpm,
                view.cx + (x1 - view.ax) * view.mpm, view.cy - (y0 - view.ay) * view.mpm)
        avoid = g if avoid is None else avoid.union(g)
    pts = iso.label_points(bands, site.centroid, avoid if avoid is not None else box(0, 0, 0, 0), inside,
                           min_gap=view.mpm * 14)
    out = []
    for m, p in pts.items():
        x, y = view.xy(p.x, p.y)
        out.append(text(x, y + 0.9, f"{m} min", 7, 600, PED, "middle", True))
    return out


class Isochrones(PlanTheme):
    kind = "isochrones"
    title = "Isochrones"
    scales = PLAN_SCALES + LOCATION_SCALES
    base = "location"
    buildings = False
    base_paths = False

    def sources(self, appr, o):
        return ["location", "movement"], [], [iso.NOTE]

    def extent(self, appr, o):
        bands = appr.isochrones()
        return bands[max(bands)].union(appr.site.boundary).buffer(150)

    def draw(self, appr, view, o):
        bands = appr.isochrones()
        rows = [(tint_sample(PED, 0.15 + 0.09 + 0.05, 0.40), "5 min walk"),
                (tint_sample(PED, 0.09 + 0.05, 0.30), "10 min walk"),
                (tint_sample(PED, 0.05, 0.25, "1.2 0.7"), "20 min walk")]
        blocks = _frame_blocks(view, rows)
        sx, sy = view.xy(*appr.site.boundary.centroid.coords[0])
        places = _places(view, appr.layers("location").places,
                         blocks + [box(sx - 12, sy - 10, sx + 12, sy + 10)])
        return Content(layers=band_layers(view, bands), labels=[places, *band_labels(view, bands, appr.site.boundary,
                                                                                      blocks)],
                       key_rows=rows, themes={"ped"}, focus=bands[max(bands)])


# ---------------------------------------------------------------- public transport

def _route_name(r):
    """'Bus 26A: Inverness Bus Station → Cromarty' -> 'Inverness Bus Station – Cromarty'; else from–to."""
    name = re.sub(r"^(Bus|Coach|Train|Tram)\s*[\w/]*\s*:\s*", "", r.get("name", ""), flags=re.I)
    for arrow in ("=>", "->", "→", "⇒"):
        name = name.replace(arrow, "–")
    name = re.sub(r"\s+", " ", name).strip(" :")
    if not name and r.get("frm") and r.get("to"):
        name = f"{r['frm']} – {r['to']}"
    return name


def _natural(ref):
    m = re.match(r"(\d+)(.*)", ref)
    return (int(m.group(1)), m.group(2)) if m else (10 ** 6, ref)


def routes_near(appr, area, modes=BUS_MODES):
    """One entry per route number that runs through the area: (ref, name, [lines], [stop points])."""
    by_ref = {}
    for r in appr.movement().routes:
        if r["mode"] not in modes or not any(g.intersects(area) for g in r["lines"]):
            continue
        ref = r["ref"] or r["name"] or "?"
        e = by_ref.setdefault(ref, {"ref": ref, "name": _route_name(r), "operator": "", "lines": [], "stops": []})
        e["name"] = e["name"] or _route_name(r)
        e["operator"] = e["operator"] or r.get("operator", "").strip()
        e["lines"] += r["lines"]
        e["stops"] += r["stops"]
    return sorted(by_ref.values(), key=lambda e: _natural(e["ref"]))


def _stop_groups(stops, radius=150):
    """Pairs of stops either side of a road share a name: label them once."""
    groups = []
    for s in stops:
        for g in groups:
            if g[0].name == s.name and g[0].point.distance(s.point) < radius:
                g.append(s)
                break
        else:
            groups.append([s])
    return groups


class PublicTransport(PlanTheme):
    kind = "public-transport"
    title = "Public transport"

    def sources(self, appr, o):
        _, stop_credit = appr.stops()
        notes = ["Bus and rail routes from OpenStreetMap."]
        if not stop_credit:
            notes.append("Stops from OpenStreetMap (NaPTAN wasn't available).")
        return ["study", "movement"], [stop_credit] if stop_credit else [], notes

    def draw(self, appr, view, o):
        area = appr.study_area
        stops, _ = appr.stops()
        bands = appr.isochrones()
        routes = routes_near(appr, view.bounds)
        rail = [g for _, g in appr.movement().rail if g.intersects(view.bounds)]
        vis_stops = [s for s in stops if view.bounds.contains(s.point)]
        bus_stops = [s for s in vis_stops if s.kind == "bus"]
        stations = [s for s in vis_stops if s.kind != "bus"]

        layers = [f'<path d="{view.d(bands[5])}" fill="{PED}" fill-opacity="0.08" stroke="{PED}" '
                  f'stroke-width="0.40" stroke-linejoin="round"/>',
                  f'<path d="{view.d(bands[10])}" fill="none" stroke="{PED}" stroke-width="0.30" '
                  f'stroke-dasharray="1.2 0.7" stroke-linejoin="round"/>']
        layers.append(f'<g id="Rail" fill="none" stroke="{PTH}" stroke-width="0.5">'
                      + "".join(f'<path d="{view.d(g)}"/>' for g in rail) + "</g>")
        lines = "".join(f'<path d="{view.d(g)}"/>' for r in routes for g in r["lines"] if g.intersects(view.bounds))
        layers.append(f'<g id="Bus_routes" fill="none" stroke="{PTH}" stroke-width="{LINE["route"]}" '
                      f'stroke-dasharray="1.4 0.8" stroke-linejoin="round">{lines}</g>')
        marks = []
        for s in bus_stops:
            x, y = view.xy(s.point.x, s.point.y)
            marks.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="0.85" fill="{PTH}" stroke="{PAPER}" stroke-width="0.25"/>')
        for s in stations:
            x, y = view.xy(s.point.x, s.point.y)
            marks.append(f'<rect x="{x - 1.2:.2f}" y="{y - 1.2:.2f}" width="2.4" height="2.4" fill="{PTH}" '
                         f'stroke="{PAPER}" stroke-width="0.25"/>')
        layers.append(f'<g id="Stops">{"".join(marks)}</g>')

        rows = [(line_sample(PTH, LINE["route"], "1.4 0.8"), "Bus route"), (dot_sample(PTH), "Bus stop")]
        if stations:
            rows.append((square_sample(PTH), "Station"))
        if rail:
            rows.append((line_sample(PTH, 0.5), "Railway"))
        rows += [(tint_sample(PED, 0.08, 0.40), "5 min walk"), (line_sample(PED, 0.30, "1.2 0.7"), "10 min walk")]
        near = routes_near(appr, area)
        listed = [f"{r['ref']}  {r['name']}"[:48] for r in near if r["name"]]
        unnamed = {}  # routes OpenStreetMap doesn't name: list their numbers together, by operator
        for r in near:
            if not r["name"]:
                unnamed.setdefault(r["operator"].title(), []).append(r["ref"])
        for op, refs in unnamed.items():
            listed.append((", ".join(refs) + (f"  {op}" if op else ""))[:48])
        sections = [("BUS ROUTES", listed[:9] + ([f"and {len(listed) - 9} more"] if len(listed) > 9 else []))] \
            if listed else []

        # Stop labels: name and the routes that call there, inside the Study Area, never overlapping.
        # A route serves a stop it passes within 25 m of (OSM stop members are too patchy to rely on).
        placed = _frame_blocks(view, rows, sections)
        sx0, sy1 = view.xy(*appr.site.boundary.bounds[:2])
        sx1, sy0 = view.xy(*appr.site.boundary.bounds[2:])
        placed.append(box(sx0, sy0, sx1, sy1))
        labels = []
        for g in sorted(_stop_groups([s for s in bus_stops + stations if area.contains(s.point)]),
                        key=lambda g: g[0].point.distance(appr.site.boundary)):
            px = sum(s.point.x for s in g) / len(g)
            py = sum(s.point.y for s in g) / len(g)
            refs = sorted({r["ref"] for r in near if any(l.distance(s.point) < 25 for s in g for l in r["lines"])},
                          key=_natural)
            name = g[0].name or "Stop"
            label = f"{name} · {', '.join(refs)}" if refs else name
            x, y = view.xy(px, py)
            tw = text_width_mm(label, 6)
            for dx, anchor in ((2.2, "start"), (-2.2, "end")):
                x0 = x + dx if anchor == "start" else x + dx - tw
                bb = box(x0 - 0.5, y - 6 * PT - 0.4, x0 + tw + 0.5, y + 0.8)
                inside = bb.bounds[0] > 2 and bb.bounds[2] < view.w - 2 and bb.bounds[1] > 2 and bb.bounds[3] < view.h - 12
                if inside and not any(bb.intersects(p) for p in placed):
                    placed.append(bb)
                    labels.append(text(x + dx, y + 0.8, label, 6, 500, INK, anchor, True))
                    break
        return Content(layers=layers, labels=labels, key_rows=rows, sections=sections, themes={"pt", "ped"},
                       under_veil=True)


# ---------------------------------------------------------------- footpaths

class Footpaths(PlanTheme):
    kind = "footpaths"
    title = "Footpath network"
    base_paths = False

    def sources(self, appr, o):
        return ["study", "movement"], [], ["Paths and cycle routes from OpenStreetMap; pavements beside roads "
                                           "are not shown."]

    def draw(self, appr, view, o):
        M = appr.movement()
        vb = view.bounds
        foot = [g for k, g, _ in M.paths if k == "footpath" and g.intersects(vb)]
        cycle = [g for k, g, _ in M.paths if k == "cycle" and g.intersects(vb)]
        core = [(n, g) for n, g in M.core_paths if g.intersects(vb)]
        ncn = [r for r in M.routes if r["mode"] == "bicycle" and r["network"] in ("ncn", "rcn")
               and any(g.intersects(vb) for g in r["lines"])]
        layers = []
        if core:
            layers.append(f'<g id="Core_paths" fill="none" stroke="{PED}" stroke-opacity="0.22" stroke-width="1.6" '
                          f'stroke-linecap="round" stroke-linejoin="round">'
                          + "".join(f'<path d="{view.d(g)}"/>' for _, g in core) + "</g>")
        layers.append(f'<g id="Footpaths" fill="none" stroke="{PED}" stroke-width="{LINE["path"]}" '
                      f'stroke-linecap="round" stroke-linejoin="round">'
                      + "".join(f'<path d="{view.d(g)}"/>' for g in foot) + "</g>")
        layers.append(f'<g id="Cycle_paths" fill="none" stroke="{PED}" stroke-width="{LINE["route"]}" '
                      f'stroke-linecap="round" stroke-linejoin="round">'
                      + "".join(f'<path d="{view.d(g)}"/>' for g in cycle) + "</g>")
        ncn_lines = "".join(f'<path d="{view.d(g)}"/>' for r in ncn for g in r["lines"] if g.intersects(vb))
        layers.append(f'<g id="National_cycle_network" fill="none" stroke="{PED}" stroke-width="0.7" '
                      f'stroke-linecap="round" stroke-linejoin="round">{ncn_lines}</g>')
        labels = []
        for r in ncn:
            longest = max((g.intersection(vb) for g in r["lines"]), key=lambda g: g.length)
            if longest.geom_type == "MultiLineString":
                longest = max(longest.geoms, key=lambda g: g.length)
            if longest.geom_type == "LineString":
                tag = ("NCN " if r["network"] == "ncn" else "Route ") + (r["ref"] or r["name"])
                labels.append(label_along(view, longest, tag, 7, PED, frac=0.4, weight=600))
        rows = [(line_sample(PED, LINE["path"]), "Footpath")]
        if cycle:
            rows.append((line_sample(PED, LINE["route"]), "Cycle path"))
        if ncn:
            rows.append((line_sample(PED, 0.7), "National Cycle Network"))
        if core:
            rows.append((lambda x, y: f'<line x1="{x}" y1="{y}" x2="{x + 9}" y2="{y}" stroke="{PED}" '
                                      f'stroke-opacity="0.22" stroke-width="1.6"/>', "Core path"))
        return Content(layers=layers, labels=labels, key_rows=rows, themes={"ped"}, under_veil=True)
