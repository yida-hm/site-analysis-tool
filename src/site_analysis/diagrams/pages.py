"""Historic mapping, and the 4-up page (Access, Topography, Environmental, Solar)."""
import math

import contourpy
import numpy as np
from shapely.geometry import LineString, box, shape

from .. import solar, wind
from ..appraisal import NotReady
from ..frames import FRAMES
from ..render.scene import Camera, Face, Fit, Line, densify, render
from ..render.svg import document, group, source_line, text
from ..style import GREEN_BASE, INK, INK_2, LINE, PAPER, THEMES, WATER_BASE
from .common import source_sentence
from .plan import Content, Option, PlanTheme
from .three_d import EXAG_OPTION, VIEW_OPTION, _notes, _parts, model_scene, north_arrow, projected_north

# ---------------------------------------------------------------- historic mapping


class Historic(PlanTheme):
    kind = "historic"
    title = "Historic mapping"
    base = None
    options = [Option("extent", "Extent", [("site", "Site and surroundings"), ("study", "Study Area")], "site")]

    def sources(self, appr, o):
        m = appr.historic_map()
        return [], [m.credit], [f"{m.title}."]

    def extent(self, appr, o):
        return appr.site.boundary.buffer(150) if o["extent"] == "site" else appr.study_area

    def draw(self, appr, view, o):
        m = appr.historic_map()
        x0, y1 = view.xy(m.bounds[0], m.bounds[3])
        x1, y0 = view.xy(m.bounds[2], m.bounds[1])
        img = (f'<image x="{x0:.2f}" y="{y1:.2f}" width="{x1 - x0:.2f}" height="{y0 - y1:.2f}" '
               f'preserveAspectRatio="none" href="{m.data_uri()}"/>'
               f'<rect x="0" y="0" width="{view.w}" height="{view.h}" fill="{PAPER}" fill-opacity="0.18"/>')
        notes = [] if box(*m.bounds).contains(view.bounds) else \
            ["The historic map doesn't cover the whole Frame. Use a smaller extent, or a larger map."]
        rows = [(lambda x, y: f'<rect x="{x}" y="{y - 1.8}" width="9" height="3.6" fill="#D9CDB4"/>', m.title)]
        return Content(layers=[f'<g id="Historic_map">{img}</g>'], key_rows=rows, themes=set(), focus="none",
                       notes=notes)


# ---------------------------------------------------------------- the 4-up page

PANELS = ("ACCESS", "TOPOGRAPHY", "ENVIRONMENTAL", "SOLAR")


def _drape(coords, z_of, lift, step=6.0):
    pts = densify(coords, step)
    return np.column_stack([pts, z_of(pts[:, 0], pts[:, 1]) + lift])


def _clip_lines(geoms, clip):
    for g in geoms:
        piece = g.intersection(clip)
        for ln in (piece.geoms if hasattr(piece, "geoms") else [piece]):
            if not ln.is_empty and ln.geom_type == "LineString":
                yield ln


def access_overlay(appr, info, clip):
    ped, pt, veh = THEMES["ped"].hue, THEMES["pt"].hue, THEMES["veh"].hue
    z_of = info["z_of"]
    lines = []
    try:
        m = appr.movement()
    except NotReady:
        m = None
    if m is not None:
        for ln in _clip_lines([g for _, g, _ in m.paths], clip):
            lines.append(Line(_drape(ln.coords, z_of, 0.8), ped, 0.35))
        for r in m.routes:
            if r["mode"] in ("bus", "coach", "trolleybus"):
                for ln in _clip_lines(r["lines"], clip):
                    lines.append(Line(_drape(ln.coords, z_of, 1.2), pt, 0.45, dash="1.4 0.8", cap="butt"))
    faces = []
    try:
        stops, _ = appr.stops()
        for s in stops:
            if clip.contains(s.point) and s.kind == "bus":
                c = s.point.buffer(4, quad_segs=6)
                ring = np.asarray(c.exterior.coords)
                faces.append(Face([np.column_stack([ring, z_of(ring[:, 0], ring[:, 1]) + 1.5])], pt, shade=False,
                                  edge=PAPER, edge_w=0.15))
    except NotReady:
        pass
    for a in appr.annotations():
        if a["tool"] in ("arrow", "desire") and a["theme"] in ("ped", "veh", "pt"):
            g = shape(a["geometry"])
            lines.append(Line(_drape(g.coords, z_of, 2.0), THEMES[a["theme"]].hue, 0.7,
                              dash="2 1" if a["tool"] == "desire" else None))
    used = {"ped", "pt"} | {a["theme"] for a in appr.annotations() if a["tool"] in ("arrow", "desire")
                            and a["theme"] in ("ped", "veh", "pt")}
    return faces, lines, used, "Footpaths, bus routes and stops"


def topography_overlay(appr, info, clip):
    topo = THEMES["topo"].hue
    dem = info["dem"]
    if dem is None:
        return [], [], set(), "Ground levels not held"
    from .. import terrain
    sub = dem.clip(clip.bounds)
    relief = float(np.nanmax(sub.z) - np.nanmin(sub.z))
    step = terrain.contour_interval(relief)
    ny, nx = sub.z.shape
    gen = contourpy.contour_generator(sub.x0 + np.arange(nx) * sub.cell, sub.y0 + np.arange(ny) * sub.cell, sub.z,
                                      line_type=contourpy.LineType.Separate)
    lines = []
    lv = math.ceil(np.nanmin(sub.z) / step) * step
    k = 0
    while lv <= np.nanmax(sub.z):
        major = abs(round(lv / (step * 5)) * step * 5 - lv) < 1e-6
        for seg in gen.lines(lv):
            if len(seg) > 1:
                for ln in _clip_lines([LineString(seg)], clip):
                    lines.append(Line(_drape(ln.coords, info["z_of"], 0.5), topo, 0.4 if major else 0.18))
        lv += step
        k += 1
    return [], lines, {"topo"}, f"Contours every {step:g} m"


def environmental_overlay(appr, info, clip):
    green, water_h, wind_h = THEMES["green"].hue, THEMES["water"].hue, THEMES["wind"].hue
    z_of = info["z_of"]
    layers = appr.layers("study")
    faces, lines = [], []
    for g in layers.green + layers.wood:
        for p in _parts(g.intersection(clip)):
            ring = densify(p.exterior.coords, 8)
            faces.append(Face([np.column_stack([ring, z_of(ring[:, 0], ring[:, 1]) + 0.4])], GREEN_BASE,
                              shade=False, edge=green, edge_w=0.15))
    used = {"green"}
    desc = "Green space and woodland"
    try:
        rec = appr.wind()
        lon, lat = appr.lonlat()
        r = wind.rose(rec, turn=solar.grid_convergence(round(lon, 3), round(lat, 3)))
        cx, cy = info["centre"]
        top = float(np.nanmax(info["z_of"](np.array([cx]), np.array([cy])))) + 25
        R = info["half"]
        for i, pct in r.prevailing(2):
            frm = math.radians(i * 360 / wind.SECTORS)
            for off in (-0.25, 0, 0.25):
                sx = cx + R * 0.95 * math.sin(frm) + off * R * math.cos(frm)
                sy = cy + R * 0.95 * math.cos(frm) - off * R * math.sin(frm)
                ex = cx + R * 0.35 * math.sin(frm) + off * R * math.cos(frm)
                ey = cy + R * 0.35 * math.cos(frm) - off * R * math.sin(frm)
                main = i == r.prevailing(1)[0][0]
                lines.append(Line(np.array([[sx, sy, top], [ex, ey, top]]), wind_h, 0.9 if main else 0.5))
                # an arrowhead lying flat at the same height, pointing where the wind goes
                ux, uy = (ex - sx), (ey - sy)
                n = math.hypot(ux, uy) or 1
                ux, uy = ux / n, uy / n
                size = R * (0.09 if main else 0.06)
                tip = (ex + ux * size * 1.6, ey + uy * size * 1.6)
                faces.append(Face([np.array([[tip[0], tip[1], top], [ex - uy * size, ey + ux * size, top],
                                             [ex + uy * size, ey - ux * size, top]])], wind_h, shade=False,
                                  edge=wind_h, edge_w=0.1))
        used.add("wind")
        desc = "Green space, woodland and prevailing wind"
    except NotReady:
        pass
    return faces, lines, used, desc


def solar_overlay(appr, info, clip):
    sun_h = THEMES["sun"].hue
    lon, lat = appr.lonlat()
    cx, cy = info["centre"]
    z0 = float(info["z_of"](np.array([cx]), np.array([cy]))[0])
    R = info["half"] * 0.8
    lines, faces = [], []
    for mmdd, w in (("0621", 0.7), ("0321", 0.5), ("1221", 0.5)):
        pts = solar.day_positions(solar.study_date(mmdd), lat, lon, step_min=10)
        if not pts:
            continue
        xyz = []
        for _, p in pts:
            az = math.radians(solar.grid_azimuth(p, lon, lat))
            el = math.radians(max(p.elevation, 0))
            xyz.append([cx + R * math.cos(el) * math.sin(az), cy + R * math.cos(el) * math.cos(az), z0 + R * math.sin(el)])
        lines.append(Line(np.array(xyz), sun_h, w))
    # Shadows at noon on the equinox, laid on the ground
    from .. import shadows
    sun = solar.position(solar.uk_clock_to_utc(solar.study_date("0321"), 12), lat, lon)
    layers = appr.layers("study")
    hs = appr.heights()
    sel = [(b, h.metres) for b, h in zip(layers.buildings, hs) if b.intersects(clip)]
    shade = shadows.cast([b for b, _ in sel], [h for _, h in sel], sun, lon, lat, extra=appr.model_triangles())
    covers = [b for b, _ in sel] + [g for _, g in appr.model_footprints()]
    if shade is not None and covers:
        import shapely
        roofs = shapely.union_all(np.array(covers, dtype=object))
        for p in _parts(shade.intersection(clip).difference(roofs)):
            ring = densify(p.exterior.coords, 6)
            faces.append(Face([np.column_stack([ring, info["z_of"](ring[:, 0], ring[:, 1]) + 0.3])], INK, opacity=0.18,
                              shade=False, edge=INK, edge_w=0.0))
    return faces, lines, {"sun"}, "Sun paths on 21 June, March and December; noon shadows, 21 March"


OVERLAYS = (access_overlay, topography_overlay, environmental_overlay, solar_overlay)


class FourUp:
    """Four Single Frames side by side across the HM grid's four columns, each one Theme on the site model."""
    kind = "four-up"
    title = "4-up: Access, Topography, Environmental, Solar"
    options = [VIEW_OPTION, Option("exaggeration", "Ground", [("1", "True height"), ("2", "Exaggerated ×2")], "1")]

    def resolve(self, opts):
        o = {opt.name: opt.default for opt in self.options}
        o.update({k: str(v) for k, v in opts.items() if k in o and v not in (None, "")})
        return o

    def build(self, appr, frame="four-up", **opts):
        o = self.resolve(opts)
        if frame != "four-up":
            frame = "four-up"  # the 4-up is always the four-column strip
        w, h = FRAMES[frame]
        ex = float(o["exaggeration"])
        half = float(min(appr.study_distance, 200))
        notes, warn = _notes(appr, None, 1, half)
        sc, info = model_scene(appr, half, ex, step=max(5.0, 2 * half / 70))
        if info["dem"] is not None:
            notes = _notes(appr, info["dem"], ex, half)[0]
        clip = box(*info["bounds"])
        extra = [info["dem"].credit] if info["dem"] is not None else []
        credits_extra, panel_svgs, all_themes = list(extra), [], set()
        cx, cy = info["centre"]
        cam = Camera((cx, cy, info["zmin"]), float(o["view"]), 32.0, "axo")
        sentence_parts = []
        pw, gap = 97.0, 4.0
        strip_guess = 8.0
        ph = h - strip_guess - 9
        for k, (title, overlay) in enumerate(zip(PANELS, OVERLAYS)):
            faces, lines, used, desc = overlay(appr, info, clip)
            all_themes |= used
            layer = sc.layer(f"Overlay_{k}", sort=False)
            layer.faces, layer.lines = faces, lines
            fit = Fit(cam, sc.points(), (0, 0, pw, ph), margin=0.96)
            body = render(sc, fit)
            del sc.layers[f"Overlay_{k}"]
            x0 = k * (pw + gap)
            panel = (f'<g id="Panel_{title.title()}" transform="translate({x0:.2f} 9)">'
                     f'<clipPath id="p4-{k}"><rect width="{pw}" height="{ph:.2f}"/></clipPath>'
                     f'<g clip-path="url(#p4-{k})">{body}</g></g>')
            panel_svgs.append(panel + text(x0, 5, title, 7, 600, INK) + text(x0, 8.2, desc, 6, 400, INK_2))
            if k == 0:
                ang = projected_north(fit, (cx, cy, info["zmin"]))
        try:
            credits_extra.append(appr.stops()[1] or "")
        except NotReady:
            pass
        if appr.dataset("wind"):
            credits_extra.append(appr.wind().credit())
        sentence, credits = source_sentence(appr, ["study"], [c for c in credits_extra if c],
                                            notes + ["Sun paths and shadows: NOAA solar algorithm."])
        source_svg, strip = source_line(w, h, sentence)
        site_mark = (f'<g id="Site"><line x1="{w - 40}" y1="{h - strip - 3}" x2="{w - 31}" y2="{h - strip - 3}" '
                     f'stroke="{THEMES["site"].hue}" stroke-width="{LINE["site"]}"/></g>'
                     + text(w - 29, h - strip - 1.9, "Site", 6, 400, INK))
        svg = document(w, h, f"{appr.name} · 4-up", group("Panels", *panel_svgs),
                       group("Furniture", north_arrow(w - 8, h - strip - 12, ang, r=3), site_mark), source_svg)
        from .common import Diagram
        return Diagram(self.kind, frame, 0, svg, credits, warn, all_themes)
