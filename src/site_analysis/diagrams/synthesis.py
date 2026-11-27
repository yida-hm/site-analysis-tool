"""Synthesis: Annotations, the Constraints & Opportunities Plan, the Constraints Theme and imported Surveys.

House Style marks: a Constraint is a 45° hatch in its Theme's hue; an Opportunity is a tint with a dashed
outline; movement and direction are arrows; Key Views, Labels and Markers are architect's judgement, so Ink.
No more than three Themes per Diagram, plus the Site.
"""
import math
from collections import Counter

import numpy as np
from shapely.geometry import Point, shape

from .. import solar, wind
from ..appraisal import NotReady
from ..frames import PLAN_SCALES
from ..render.svg import leader_label, text
from ..style import INK, INK_2, LINE, PAPER, THEMES
from .common import arrow_head, dot_sample, hatch_sample, line_sample, tint_sample
from .plan import Content, Option, PlanTheme

MAX_THEMES = 3


def _hue(theme):
    return INK if theme in (None, "ink") else THEMES[theme].hue


def _arrow_line(view, coords, colour, width, dash=None):
    pts = [view.xy(x, y) for x, y in coords]
    if len(pts) < 2:
        return ""
    (xa, ya), (xb, yb) = pts[-2], pts[-1]
    ang = math.atan2(yb - ya, xb - xa)
    head = 2.2 + width * 1.5
    trimmed = pts[:-1] + [(xb - math.cos(ang) * head * 0.8, yb - math.sin(ang) * head * 0.8)]
    da = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<path d="M' + "L".join(f"{x:.2f},{y:.2f}" for x, y in trimmed) + f'" fill="none" stroke="{colour}" '
            f'stroke-width="{width}"{da} stroke-linejoin="round" stroke-linecap="round"/>'
            + arrow_head(xb, yb, ang, colour, head, head * 0.8))


def key_view_svg(view, coords, number=None):
    (x0, y0), (x1, y1) = view.xy(*coords[0]), view.xy(*coords[1])
    ang = math.atan2(y1 - y0, x1 - x0)
    r = 9.0
    a0, a1 = ang - math.radians(28), ang + math.radians(28)
    p0 = (x0 + r * math.cos(a0), y0 + r * math.sin(a0))
    p1 = (x0 + r * math.cos(a1), y0 + r * math.sin(a1))
    out = (f'<path d="M{x0:.2f},{y0:.2f}L{p0[0]:.2f},{p0[1]:.2f}A{r},{r} 0 0,1 {p1[0]:.2f},{p1[1]:.2f}Z" '
           f'fill="{INK}" fill-opacity="0.12" stroke="{INK}" stroke-width="0.25"/>'
           f'<circle cx="{x0:.2f}" cy="{y0:.2f}" r="0.7" fill="{INK}"/>')
    if number is not None:
        out += text(x0 - 1.6 * math.cos(ang), y0 - 1.6 * math.sin(ang) + 1, f"V{number}", 6, 600, INK, "middle", True)
    return out


def marker_svg(view, x, y, n):
    px, py = view.xy(x, y)
    return (f'<circle cx="{px:.2f}" cy="{py:.2f}" r="2" fill="{INK}" stroke="{PAPER}" stroke-width="0.3"/>'
            + text(px, py + 0.75, str(n), 6, 600, PAPER, "middle"))


def annotation_layers(view, anns):
    """(zone and line SVG, label SVG, key rows, marker notes, Themes used) for a set of Annotations."""
    zones, lines_, labels = [], [], []
    rows, seen = [], set()
    markers, views = [], []

    def row(key, sample, label):
        if key not in seen:
            seen.add(key)
            rows.append((sample, label))

    for a in anns:
        g = shape(a["geometry"])
        t = a["theme"]
        hue = _hue(t)
        name = THEMES[t].name if t in THEMES else ""
        if a["tool"] == "zone":
            if a["meaning"] == "constraint":
                zones.append(f'<path d="{view.d(g)}" fill="url(#hatch-{t})" stroke="{hue}" stroke-width="0.25" '
                             f'fill-rule="evenodd"/>')
                row(("c", t), hatch_sample(t), f"Constraint: {name}")
            else:
                zones.append(f'<path d="{view.d(g)}" fill="{hue}" fill-opacity="0.18" stroke="{hue}" '
                             f'stroke-width="0.3" stroke-dasharray="1 0.6" fill-rule="evenodd"/>')
                row(("o", t), tint_sample(hue, 0.18, 0.3, "1 0.6"), f"Opportunity: {name}")
            if a["text"]:
                p = g.representative_point()
                x, y = view.xy(p.x, p.y)
                labels.append(text(x, y + 1, a["text"], 7, 500, INK, "middle", True))
        elif a["tool"] in ("arrow", "desire"):
            dash = "2 1" if a["tool"] == "desire" else None
            w = max(LINE["arrow"], THEMES[t].min_line_mm if t in THEMES else 0)
            lines_.append(_arrow_line(view, list(g.coords), hue, w, dash))
            label = "Desire Line" if a["tool"] == "desire" else f"Arrow: {name or 'note'}"
            row((a["tool"], t), (lambda h_, d_: (lambda x, y: _arrow_line_sample(x, y, h_, d_)))(hue, dash), label)
            if a["text"]:  # at the tail, set away from the line, so it never sits on what the arrow points at
                (x0, y0), (x1, y1) = view.xy(*g.coords[0]), view.xy(*g.coords[1])
                right = x0 <= x1
                labels.append(text(x0 + (-1.5 if right else 1.5), y0 + 1, a["text"], 7, 500, INK,
                                   "end" if right else "start", True))
        elif a["tool"] == "keyview":
            views.append(a)
            n = len(views)
            labels.append(key_view_svg(view, list(g.coords), n))
            row(("kv",), lambda x, y: (f'<path d="M{x + 1},{y}L{x + 9},{y - 2.6}A8,8 0 0,1 {x + 9},{y + 2.6}Z" '
                                       f'fill="{INK}" fill-opacity="0.12" stroke="{INK}" stroke-width="0.25"/>'),
                "Key View")
        elif a["tool"] == "label":
            x, y = view.xy(g.x, g.y)
            labels.append(leader_label(x, y, a["text"] or "Label", dx=8, dy=-6, pt=7, weight=500))
        elif a["tool"] == "marker":
            markers.append(a)
            labels.append(marker_svg(view, g.x, g.y, len(markers)))
    if markers:
        row(("m",), lambda x, y: f'<circle cx="{x + 4.5}" cy="{y}" r="1.8" fill="{INK}"/>', "Marker (see notes)")
    notes = [f"{i}  {m['text']}"[:46] for i, m in enumerate(markers, 1) if m["text"]]
    notes += [f"V{i}  {v['text']}"[:46] for i, v in enumerate(views, 1) if v["text"]]
    themes = {a["theme"] for a in anns if a["theme"] in THEMES}
    return zones + lines_, labels, rows, notes, themes


def _arrow_line_sample(x, y, colour, dash):
    da = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{x}" y1="{y}" x2="{x + 6.5}" y2="{y}" stroke="{colour}" stroke-width="0.7"{da}/>'
            + arrow_head(x + 9, y, 0, colour, 2.6, 2.1))


def theme_count_problem(themes, what):
    names = ", ".join(sorted(THEMES[t].name for t in themes))
    return NotReady(f"This {what} would use {len(themes)} Themes ({names}). The House Style allows three plus the "
                    f"Site: change the Theme of some Annotations, or split them across two Diagrams.")


# ---------------------------------------------------------------- sun path and wind for the synthesis plan

def sun_path(appr, view, centre, radius_m):
    """Arcs of the sun's bearing from sunrise to sunset on 21 June and 21 December, with noon marked."""
    lon, lat = appr.lonlat()
    hue = THEMES["sun"].hue
    out = []
    cx, cy = view.xy(centre.x, centre.y)
    r_mm = radius_m / view.mpm
    for mmdd, label, scale_r in (("0621", "21 Jun", 1.0), ("1221", "21 Dec", 0.82)):
        day = solar.study_date(mmdd)
        pts = solar.day_positions(day, lat, lon, step_min=15)
        if not pts:
            continue
        bearings = [solar.grid_azimuth(p, lon, lat) for _, p in pts]
        r = r_mm * scale_r
        xy = [(cx + r * math.sin(math.radians(b)), cy - r * math.cos(math.radians(b))) for b in bearings]
        out.append('<path d="M' + "L".join(f"{x:.2f},{y:.2f}" for x, y in xy) + f'" fill="none" stroke="{hue}" '
                   f'stroke-width="0.5" stroke-dasharray="1.6 0.8"/>')
        noon = max(pts, key=lambda tp: tp[1].elevation)[1]
        nb = math.radians(solar.grid_azimuth(noon, lon, lat))
        nx_, ny_ = cx + r * math.sin(nb), cy - r * math.cos(nb)
        out.append(f'<circle cx="{nx_:.2f}" cy="{ny_:.2f}" r="1.3" fill="{hue}" stroke="{INK}" stroke-width="0.12"/>')
        for (x, y), tag in ((xy[0], "rise"), (xy[-1], "set")):
            out.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="0.8" fill="{hue}" stroke="{INK}" stroke-width="0.12"/>')
        out.append(text(nx_, ny_ + 4.2, f"{label} noon {noon.elevation:.0f}°", 6, 500, INK, "middle", True))
    return out


def wind_arrow(appr, view, centre, radius_m):
    rec = appr.wind()
    lon, lat = appr.lonlat()
    r = wind.rose(rec, turn=solar.grid_convergence(round(lon, 3), round(lat, 3)))
    (i, pct), = r.prevailing(1)
    frm = math.radians(i * 360 / wind.SECTORS)
    cx, cy = view.xy(centre.x, centre.y)
    r0, r1 = radius_m / view.mpm * 1.25, radius_m / view.mpm * 0.7
    x0, y0 = cx + r0 * math.sin(frm), cy - r0 * math.cos(frm)
    x1, y1 = cx + r1 * math.sin(frm), cy - r1 * math.cos(frm)
    hue = THEMES["wind"].hue
    ang = math.atan2(y1 - y0, x1 - x0)
    return [f'<line x1="{x0:.2f}" y1="{y0:.2f}" x2="{x1 - math.cos(ang) * 2.5:.2f}" y2="{y1 - math.sin(ang) * 2.5:.2f}" '
            f'stroke="{hue}" stroke-width="1.6"/>', arrow_head(x1, y1, ang, hue, 4, 3.4),
            text(x0 + 3 * math.sin(frm), y0 - 3 * math.cos(frm) + 1, f"Prevailing wind {wind.SECTOR_NAMES[i]}",
                 7, 600, hue, "middle", True)], rec.credit()


EXTENT_OPTION = Option("extent", "Extent", [("site", "Site and surroundings"), ("study", "Study Area")], "site")


class ConstraintsOpportunities(PlanTheme):
    kind = "constraints-opportunities"
    title = "Constraints & Opportunities"
    options = [EXTENT_OPTION]

    def extent(self, appr, o):
        return appr.site.boundary.buffer(120) if o["extent"] == "site" else appr.study_area

    def _plan(self, appr):
        anns = appr.annotations()
        themes = {a["theme"] for a in anns if a["theme"] in THEMES}
        if len(themes) > MAX_THEMES:
            raise theme_count_problem(themes, "plan")
        extra = []
        if len(themes) < MAX_THEMES:
            extra.append("sun")
        if len(themes) + len(extra) < MAX_THEMES and appr.dataset("wind"):
            extra.append("wind")
        return anns, themes, extra

    def sources(self, appr, o):
        anns, themes, extra = self._plan(appr)
        credits, notes = [], []
        if "sun" in extra:
            notes.append("Sun path: NOAA solar algorithm, bearings from grid north.")
        if "wind" in extra:
            credits.append(appr.wind().credit())
            notes.append(wind.NOTE)
        if anns:
            notes.append("Constraints, Opportunities and notes are the architect's Annotations.")
        return ["study"], credits, notes

    def draw(self, appr, view, o):
        anns, themes, extra = self._plan(appr)
        site = appr.site.boundary
        shapes, labels, rows, notes, used = annotation_layers(view, anns)
        layers = list(shapes)
        c = site.centroid
        reach = max(site.bounds[2] - site.bounds[0], site.bounds[3] - site.bounds[1]) * 0.62 + 12
        if "sun" in extra:
            layers += sun_path(appr, view, c, reach)
            rows.append((lambda x, y: f'<line x1="{x}" y1="{y}" x2="{x + 9}" y2="{y}" stroke="{THEMES["sun"].hue}" '
                                      f'stroke-width="0.5" stroke-dasharray="1.6 0.8"/>', "Sun path, sunrise to sunset"))
            used = used | {"sun"}
        if "wind" in extra:
            svg, _ = wind_arrow(appr, view, c, reach)
            layers += svg
            rows.append((lambda x, y: f'<line x1="{x}" y1="{y}" x2="{x + 6.5}" y2="{y}" stroke="{THEMES["wind"].hue}" '
                                      f'stroke-width="1.6"/>' + arrow_head(x + 9, y, 0, THEMES["wind"].hue, 3, 2.6),
                         "Prevailing wind"))
            used = used | {"wind"}
        warn = [] if anns else ["No Annotations yet. Draw Constraints, Opportunities and notes in the Annotations step."]
        return Content(layers=layers, labels=labels, key_rows=rows, sections=[("NOTES", notes)] if notes else [],
                       themes=used, notes=warn)


# ---------------------------------------------------------------- the Constraints Theme

STEEP = 1 / 12  # steeper than 1 in 12 is hard for paths and ramps (Part M / Section 4)


class Constraints(PlanTheme):
    kind = "constraints"
    title = "Constraints"
    options = [EXTENT_OPTION]

    def extent(self, appr, o):
        return appr.site.boundary.buffer(120) if o["extent"] == "site" else appr.study_area

    def _parts(self, appr, view):
        """Candidate layers by Theme: Constraint zones, Survey utilities and tree root areas, steep ground."""
        parts = {}
        for a in appr.annotations():
            if a["tool"] == "zone" and a["meaning"] == "constraint":
                parts.setdefault(a["theme"], {"zones": [], "survey": [], "steep": None})["zones"].append(a)
        for rec in appr.surveys():
            if rec["kind"] == "mastermap":
                continue
            fc = appr.survey_features(rec["id"])
            for f in fc["features"]:
                t = rec["mapping"].get(f["properties"]["layer"])
                if t in ("util", "green", "water", "heritage"):
                    parts.setdefault(t, {"zones": [], "survey": [], "steep": None})["survey"].append(f)
        try:
            dem = appr.terrain()
            sub = dem.clip(view.bounds.bounds)
            z = sub.z
            for _ in range(3):  # smooth over ~20 m first: coarse ground models step, and steps read as slopes
                p = np.pad(z, 1, mode="edge")
                z = (p[:-2, :-2] + p[:-2, 1:-1] + p[:-2, 2:] + p[1:-1, :-2] + p[1:-1, 1:-1] + p[1:-1, 2:]
                     + p[2:, :-2] + p[2:, 1:-1] + p[2:, 2:]) / 9
            gy, gx = np.gradient(z, sub.cell)
            steep = np.hypot(gx, gy) > STEEP
            if steep.mean() > 0.002:
                parts.setdefault("topo", {"zones": [], "survey": [], "steep": None})["steep"] = (sub, steep)
        except (NotReady, Exception):  # noqa: BLE001 - no levels, or none here: simply not shown
            pass
        return parts

    def sources(self, appr, o):
        notes = ["Steep ground is steeper than 1 in 12, from the ground levels."]
        extra = []
        try:
            extra.append(appr.terrain().credit)
        except NotReady:
            pass
        extra += [f"Survey: {r['name']}" for r in appr.surveys() if r["kind"] != "mastermap"]
        return ["study"], extra, notes

    def draw(self, appr, view, o):
        parts = self._parts(appr, view)
        weight = {t: len(p["zones"]) * 100 + len(p["survey"]) + (50 if p["steep"] is not None else 0)
                  for t, p in parts.items()}
        chosen = sorted(parts, key=lambda t: -weight[t])[:MAX_THEMES]
        dropped = sorted(set(parts) - set(chosen))
        layers, rows, labels = [], [], []
        for t in chosen:
            p = parts[t]
            hue = THEMES[t].hue
            if p["steep"] is not None:
                import contourpy
                from shapely.geometry import Polygon as P_
                sub, steep = p["steep"]
                ny, nx = steep.shape
                gen = contourpy.contour_generator(sub.x0 + np.arange(nx) * sub.cell, sub.y0 + np.arange(ny) * sub.cell,
                                                  steep.astype(float), fill_type=contourpy.FillType.OuterOffset)
                pts, offs = gen.filled(0.5, 1.5)
                polys = []
                for pp, oo in zip(pts, offs):
                    rings = [pp[oo[i]:oo[i + 1]] for i in range(len(oo) - 1)]
                    if rings and len(rings[0]) >= 4:
                        polys.append(P_(rings[0], [r for r in rings[1:] if len(r) >= 4]))
                from shapely.ops import unary_union
                cell = sub.cell
                tidy = unary_union(polys).buffer(cell).buffer(-cell).simplify(cell * 0.6) if polys else None
                tidy = [g for g in (getattr(tidy, "geoms", [tidy]) if tidy is not None else []) if g.area > 400]
                d = "".join(view.d(g) for g in tidy)
                layers.append(f'<path d="{d}" fill="url(#hatch-topo)" stroke="{hue}" stroke-width="0.2" '
                              f'fill-rule="evenodd"/>')
                rows.append((hatch_sample("topo"), "Steep ground, over 1 in 12"))
            if p["survey"]:
                feats = p["survey"]
                lines = "".join(f'<path d="{view.d(shape(f["geometry"]))}"/>' for f in feats
                                if f["geometry"]["type"] in ("LineString", "MultiLineString"))
                areas = "".join(f'<path d="{view.d(shape(f["geometry"]))}"/>' for f in feats
                                if f["geometry"]["type"] in ("Polygon", "MultiPolygon"))
                circles = "".join(
                    f'<path d="{view.d(shape(f["geometry"]).buffer(f["properties"]["radius"]))}"/>'
                    for f in feats if f["properties"].get("kind") == "circle" and f["properties"].get("radius"))
                layers.append(f'<g fill="url(#hatch-{t})" stroke="{hue}" stroke-width="0.25">{areas}{circles}</g>'
                              f'<g fill="none" stroke="{hue}" stroke-width="{LINE["route"]}">{lines}</g>')
                label = {"util": "Utilities (from Survey)", "green": "Trees and root protection (from Survey)",
                         "water": "Water and drainage (from Survey)", "heritage": "Heritage (from Survey)"}[t]
                rows.append((hatch_sample(t), label))
            if p["zones"]:
                shapes, zl, zr, _, _ = annotation_layers(view, p["zones"])
                layers += shapes
                labels += zl
                rows += zr
        warn = []
        if dropped:
            warn.append("Not shown, to keep to three Themes: " + ", ".join(THEMES[t].name for t in dropped) + ".")
        if not parts:
            warn.append("Nothing to show yet: draw Constraint Zones, import Surveys, or fetch ground levels.")
        return Content(layers=layers, labels=labels, key_rows=rows, themes=set(chosen), notes=warn)


# ---------------------------------------------------------------- Surveys in plan

class Survey(PlanTheme):
    kind = "survey"
    title = "Surveys"
    options = [EXTENT_OPTION]
    base_paths = False

    def extent(self, appr, o):
        return appr.site.boundary.buffer(60) if o["extent"] == "site" else appr.study_area

    def sources(self, appr, o):
        recs = [r for r in appr.surveys() if r["kind"] != "mastermap"]
        if not recs:
            raise NotReady("Import a Survey (DXF or DWG) in the Data step first.")
        return ["study"], [f"{r['name']} ({r['consultant'] or 'surveyor not given'})" for r in recs], []

    def draw(self, appr, view, o):
        recs = [r for r in appr.surveys() if r["kind"] != "mastermap"]
        counts = Counter()
        feats_by = {}
        for rec in recs:
            for f in appr.survey_features(rec["id"])["features"]:
                t = rec["mapping"].get(f["properties"]["layer"], "base")
                if t == "hide":
                    continue
                feats_by.setdefault(t, []).append(f)
                if t != "base":
                    counts[t] += 1
        chosen = [t for t, _ in counts.most_common(MAX_THEMES)]
        dropped = [t for t in counts if t not in chosen]
        layers, rows = [], []
        base = feats_by.get("base", [])
        layers.append(f'<g id="Survey_linework" fill="none" stroke="{INK_2}" stroke-width="0.1">'
                      + "".join(f'<path d="{view.d(shape(f["geometry"]))}"/>' for f in base
                                if f["geometry"]["type"] != "Point") + "</g>")
        if base:
            rows.append((line_sample(INK_2, 0.1), "Survey linework"))
        for t in chosen:
            hue = THEMES[t].hue
            fs = feats_by[t]
            lines = "".join(f'<path d="{view.d(shape(f["geometry"]))}"/>' for f in fs
                            if f["geometry"]["type"] in ("LineString", "MultiLineString", "Polygon", "MultiPolygon"))
            dots = "".join(f'<circle cx="{view.xy(*f["geometry"]["coordinates"][:2])[0]:.2f}" '
                           f'cy="{view.xy(*f["geometry"]["coordinates"][:2])[1]:.2f}" r="0.5"/>'
                           for f in fs if f["geometry"]["type"] == "Point" and f["properties"]["kind"] == "point")
            canopies = "".join(f'<path d="{view.d(shape(f["geometry"]).buffer(f["properties"]["radius"]))}"/>'
                               for f in fs if f["properties"].get("kind") == "circle" and f["properties"].get("radius"))
            layers.append(f'<g id="Survey_{t}"><g fill="{hue}" fill-opacity="0.15" stroke="{hue}" stroke-width="0.15">'
                          f'{canopies}</g><g fill="none" stroke="{hue}" stroke-width="{max(0.22, THEMES[t].min_line_mm)}">'
                          f'{lines}</g><g fill="{hue}">{dots}</g></g>')
            rows.append((line_sample(hue, max(0.22, THEMES[t].min_line_mm)), THEMES[t].name))
        warn = ["Not shown, to keep to three Themes: " + ", ".join(THEMES[t].name for t in dropped) + "."] \
            if dropped else []
        return Content(layers=layers, key_rows=rows, themes=set(chosen), notes=warn, focus="none")
