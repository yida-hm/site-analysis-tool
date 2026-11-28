"""3D Views: the massing model (axonometric), a perspective, and the exploded axonometric.

The model is a square of ground round the Site, cut like a site model, with every building extruded to its
height (Estimated heights are flagged). Ground can be exaggerated; buildings never are.
"""
import math

import contourpy
import numpy as np
from shapely.geometry import LineString, box

from .. import heights as heights_mod
from .. import models3d
from ..appraisal import NotReady
from ..frames import FRAMES
from ..render.scene import Camera, Face, Fit, Line, Scene, densify, flat, newell_normal, prism, render, terrain_block
from ..render.svg import document, group, key_size, source_line, text
from ..style import (BUILDING, BUILDING_EDGE, BUILDING_SITE, GREEN_BASE, INK, INK_2, LINE, PAPER, PROPOSAL, THEMES, WATER_BASE,
                     WOOD_BASE)
from .common import (Diagram, building_sample, defs, line_sample, site_sample, source_sentence, tint_sample)
from .plan import Option
from ..render.svg import key

SITE = THEMES["site"].hue
GROUND = "#ECECE8"
GROUND_SIDE = "#C9C9C4"
VIEW_OPTION = Option("view", "Seen from", [("225", "South-west"), ("135", "South-east"), ("45", "North-east"),
                                           ("315", "North-west")], "225")
EXAG_OPTION = Option("exaggeration", "Ground", [("1", "True height"), ("2", "Exaggerated ×2"),
                                                ("3", "Exaggerated ×3")], "2")


def _dem(appr):
    try:
        return appr.terrain()
    except NotReady:
        return None


def _parts(g):
    if g.is_empty:
        return []
    return [p for p in (g.geoms if hasattr(g, "geoms") else [g]) if p.geom_type == "Polygon" and p.area > 1]


def north_arrow(x, y, angle, r=3.5):
    """A north point turned to where grid north falls in the view (angle: radians, SVG y-down)."""
    tx, ty = x + r * math.sin(angle), y - r * math.cos(angle)
    bx, by = x - r * math.sin(angle), y + r * math.cos(angle)
    return group("North_point",
                 f'<circle cx="{x}" cy="{y}" r="{r}" fill="{PAPER}" fill-opacity="0.92" stroke="{INK}" stroke-width="0.25"/>',
                 f'<line x1="{bx:.2f}" y1="{by:.2f}" x2="{tx:.2f}" y2="{ty:.2f}" stroke="{INK}" stroke-width="0.35"/>',
                 text(x + (r + 2.2) * math.sin(angle), y - (r + 2.2) * math.cos(angle) + 1, "N", 7, 600, INK,
                      "middle"))


def projected_north(fit, centre_xyz):
    x0, y0, _ = fit.xy(np.array([centre_xyz]))
    x1, y1, _ = fit.xy(np.array([[centre_xyz[0], centre_xyz[1] + 10, centre_xyz[2]]]))
    return math.atan2(x1[0] - x0[0], -(y1[0] - y0[0]))


def _rect(fill, stroke=None, width=0.1):
    s = f' stroke="{stroke}" stroke-width="{width}"' if stroke else ""
    return lambda x, y: f'<rect x="{x + 2}" y="{y - 1.8}" width="4.5" height="3.6" fill="{fill}"{s}/>'


def building_rows(appr):
    """Key rows for the buildings of a 3D View, in the Appraisal's outline style, with any imported Proposal."""
    ol = appr.outlines
    site_p, ctx_p = ol.site_profile3 or (None, 0), ol.profile3 or (None, 0)
    rows = [(_rect(ol.site_fill3, site_p[0], min(site_p[1], 0.35)), "Building on the Site"),
            (_rect(ol.fill3, ctx_p[0] or BUILDING_EDGE, max(ctx_p[1], 0.08)),
             "Building")]
    if appr.models("proposal"):
        rows.append((_rect(PROPOSAL, INK, min(ol.proposal_profile3[1], 0.35)), "Proposal (imported model)"))
    return rows


def add_buildings(appr, layer, buildings, heights, site, clip, base_of):
    """OpenStreetMap or MasterMap buildings as prisms, each outlined as the Appraisal's style says."""
    ol = appr.outlines
    for i, (b, hh) in enumerate(zip(buildings, heights)):
        if not b.intersects(clip):
            continue
        on_site = site.contains(b.representative_point())
        prof = ol.site_profile3 if on_site else ol.profile3
        for p in _parts(b.intersection(clip)):
            p = p.simplify(0.4)
            z0 = base_of(np.asarray(p.exterior.coords))
            layer.faces += prism(p, z0, z0 + hh.metres, ol.site_fill3 if on_site else ol.fill3, edge=ol.edge3,
                                 edge_w=ol.edge3_w, group=("b", i))
        if prof:
            layer.profiles[("b", i)] = prof


def add_models(appr, ground_layer, layer, clip, base_of):
    """Imported SketchUp or Revit models, standing on the ground (base_of: x, y -> z there)."""
    ol = appr.outlines
    minx, miny, maxx, maxy = clip.bounds
    for m in appr.placed_models():
        proposal = m.rec["role"] == "proposal"
        base = float(base_of(np.array([m.anchor])))
        colour = PROPOSAL if proposal else ol.fill3
        edge = ol.edge3 or ("#9C9C97" if proposal else None)
        for rings, piece, ztop in m.faces:
            c = rings[0].mean(axis=0)
            if not (minx <= c[0] <= maxx and miny <= c[1] <= maxy):
                continue
            R = [r + np.array([0.0, 0.0, base]) for r in rings]
            if ztop < models3d.GROUND_BAND_M:
                ground_layer.faces.append(Face(R, colour if proposal else "#E2E2DE", edge=edge, edge_w=ol.edge3_w,
                                               shade=False))
                continue
            g = ("m", m.rec["id"], piece)
            layer.faces.append(Face(R, colour, edge=edge, edge_w=ol.edge3_w, group=g))
            prof = ol.proposal_profile3 if proposal else ol.profile3
            if prof:
                layer.profiles[g] = prof


def model_scene(appr, half, exaggeration, step=None):
    """The site model: ground block, water, streets, buildings and the red line."""
    site = appr.require_site().boundary
    c = site.centroid
    bounds = (c.x - half, c.y - half, c.x + half, c.y + half)
    clip = box(*bounds)
    dem = _dem(appr)
    step = step or max(5.0, 2 * half / 90)
    quads, sides, z_of, zmin = terrain_block(dem, bounds, step, exaggeration)
    sc = Scene()
    ground = sc.layer("Ground", sort=False)
    ground.mesh.append((quads, GROUND, 1.0))
    for q in sides:
        n = newell_normal(q)
        if n[:2] @ (q.mean(axis=0)[:2] - (c.x, c.y)) < 0:
            q = q[::-1]
        ground.faces.append(Face([q], GROUND_SIDE, cull=True, edge="#B4B4AF", edge_w=0.1))

    layers = appr.layers("study")
    water = sc.layer("Water", sort=False)
    for g in layers.water:
        for p in _parts(g.intersection(clip)):
            ring = densify(p.exterior.coords, step)
            water.faces.append(Face([np.column_stack([ring, z_of(ring[:, 0], ring[:, 1]) + 0.3])], WATER_BASE,
                                    shade=False, edge=WATER_BASE))
    streets = sc.layer("Streets", sort=False)
    for cls, g in layers.roads:
        piece = g.intersection(clip)
        for ln in (piece.geoms if hasattr(piece, "geoms") else [piece]):
            if ln.is_empty or ln.geom_type != "LineString":
                continue
            pts = densify(ln.coords, step)
            P = np.column_stack([pts, z_of(pts[:, 0], pts[:, 1]) + 0.4])
            major = cls.replace("_link", "") in ("primary", "secondary", "tertiary", "trunk")
            streets.lines.append(Line(P, "#FFFFFF", 0.55 if major else 0.32))

    mground = sc.layer("Model_ground") if appr.models() else None
    built = sc.layer("Buildings")
    base_of = lambda ring: float(np.min(z_of(ring[:, 0], ring[:, 1])))  # noqa: E731
    add_buildings(appr, built, layers.buildings, appr.heights(), site, clip, base_of)
    if mground is not None:
        add_models(appr, mground, built, clip, base_of)

    red = sc.layer("Site", sort=False)
    ring = densify(site.exterior.coords, max(2.0, step / 2))
    red.lines.append(Line(np.column_stack([ring, z_of(ring[:, 0], ring[:, 1]) + 0.8]), SITE, LINE["site"]))
    return sc, dict(bounds=bounds, z_of=z_of, zmin=zmin, dem=dem, centre=(c.x, c.y), half=half)


def _notes(appr, dem, exaggeration, half):
    c = appr.site.boundary.centroid
    region = box(c.x - half, c.y - half, c.x + half, c.y + half)
    hs = [h for b, h in zip(appr.layers("study").buildings, appr.heights()) if b.intersects(region)]
    notes = [heights_mod.summary(hs)]
    if dem is None:
        notes.append("Ground shown level: no ground levels held.")
    else:
        if dem.note:
            notes.append(dem.note)
        if exaggeration > 1:
            notes.append(f"Ground heights exaggerated {exaggeration:g} times; buildings at true height.")
    n_est = sum(h.estimated for h in hs)
    warn = [f"{n_est} of the {len(hs)} building heights here are Estimated. Set known heights in the Data step."] \
        if n_est else []
    return notes, warn


def _layout(w, h, strip, rows):
    kw, kh = key_size(rows)
    if w >= h * 1.2:
        return (kw + 8, 3, w - 3, h - strip - 3)
    return (3, kh + 8, w - 3, h - strip - 3)


class Massing:
    kind = "massing"
    title = "3D massing"
    options = [VIEW_OPTION, EXAG_OPTION]
    elevation = 30.0
    camera_kind = "axo"

    def resolve(self, opts):
        o = {opt.name: opt.default for opt in self.options}
        o.update({k: str(v) for k, v in opts.items() if k in o and v not in (None, "")})
        return o

    def camera(self, info, o):
        cx, cy = info["centre"]
        return Camera((cx, cy, info["zmin"]), float(o["view"]), self.elevation, "axo")

    def build(self, appr, frame="full", **opts):
        o = self.resolve(opts)
        w, h = FRAMES[frame]
        ex = float(o.get("exaggeration", "1"))
        half = float(min(appr.study_distance, 450))
        sc, info = model_scene(appr, half, ex)
        dem = info["dem"]
        notes, warn = _notes(appr, dem, ex, half)
        extra = [dem.credit] if dem is not None else []
        sentence, credits = source_sentence(appr, ["study"], extra, notes)
        source_svg, strip = source_line(w, h, sentence)
        rows = [(site_sample, "Site"), *building_rows(appr),
                (tint_sample(GROUND_SIDE, 1, 0), "Ground" + (f", heights ×{ex:g}" if dem is not None and ex > 1 else ""))]
        cam = self.camera(info, o)
        fit = Fit(cam, sc.points(), _layout(w, h, strip, rows))
        body = render(sc, fit)
        ang = projected_north(fit, (info["centre"][0], info["centre"][1], info["zmin"]))
        svg = document(w, h, f"{appr.name} · {self.title}", defs(), group("Model", body),
                       group("Furniture", key(4, 4, rows), north_arrow(w - 8, 8, ang)), source_svg)
        return Diagram(self.kind, frame, 0, svg, credits, warn, set())


class Perspective(Massing):
    kind = "perspective"
    title = "3D perspective"
    options = [Option("view", "Seen from", [("225", "South-west"), ("180", "South"), ("135", "South-east"),
                                            ("90", "East"), ("45", "North-east"), ("0", "North"),
                                            ("315", "North-west"), ("270", "West")], "225"),
               Option("exaggeration", "Ground", [("1", "True height"), ("2", "Exaggerated ×2")], "1")]
    elevation = 20.0

    def camera(self, info, o):
        cx, cy = info["centre"]
        zc = float(info["z_of"](np.array([cx]), np.array([cy]))[0])
        return Camera((cx, cy, zc), float(o["view"]), self.elevation, "persp", distance=info["half"] * 2.4, fov=40)


# ---------------------------------------------------------------- exploded axonometric

def _plane(z, bounds, colour=PAPER, opacity=0.94):
    minx, miny, maxx, maxy = bounds
    return Face([np.array([[minx, miny, z], [maxx, miny, z], [maxx, maxy, z], [minx, maxy, z]])], colour,
                opacity=opacity, shade=False, edge="#9A9A95", edge_w=0.15)


def _lines3(geoms, clip, z, step=10.0):
    out = []
    for g in geoms:
        piece = g.intersection(clip)
        for ln in (piece.geoms if hasattr(piece, "geoms") else [piece]):
            if not ln.is_empty and ln.geom_type == "LineString":
                pts = densify(ln.coords, step)
                out.append(np.column_stack([pts, np.full(len(pts), z)]))
    return out


class Exploded:
    kind = "exploded"
    title = "Exploded axonometric"
    options = [VIEW_OPTION]

    def resolve(self, opts):
        o = {opt.name: opt.default for opt in self.options}
        o.update({k: str(v) for k, v in opts.items() if k in o and v not in (None, "")})
        return o

    def build(self, appr, frame="full", **opts):
        o = self.resolve(opts)
        w, h = FRAMES[frame]
        site = appr.require_site().boundary
        c = site.centroid
        half = float(min(appr.study_distance, 260))
        bounds = (c.x - half, c.y - half, c.x + half, c.y + half)
        clip = box(*bounds)
        gap = 2 * half * 0.34
        layers = appr.layers("study")
        dem = _dem(appr)
        green_hue, ped = THEMES["green"].hue, THEMES["ped"].hue
        site_ring = np.asarray(site.exterior.coords)[:, :2]
        sc = Scene()
        labels = []

        def red(layer, z):
            layer.lines.append(Line(np.column_stack([site_ring, np.full(len(site_ring), z)]), SITE, 0.45))

        # 0 Ground: contours
        g0 = sc.layer("Ground", sort=False)
        g0.faces.append(_plane(0, bounds, "#F4F4F1", 1.0))
        interval = None
        if dem is not None:
            try:
                sub = dem.clip(bounds)
                relief = float(np.nanmax(sub.z) - np.nanmin(sub.z))
                from .. import terrain
                interval = terrain.contour_interval(relief) * (2 if relief > 10 else 1)
                ny, nx = sub.z.shape
                gen = contourpy.contour_generator(sub.x0 + np.arange(nx) * sub.cell, sub.y0 + np.arange(ny) * sub.cell,
                                                  sub.z, line_type=contourpy.LineType.Separate)
                lv = math.ceil(np.nanmin(sub.z) / interval) * interval
                while lv <= np.nanmax(sub.z):
                    for seg in gen.lines(lv):
                        if len(seg) > 1:
                            for P in _lines3([LineString(seg)], clip, 0, 1e9):
                                g0.lines.append(Line(P, THEMES["topo"].hue, 0.2))
                    lv += interval
            except Exception:
                interval = None
        red(g0, 0)
        labels.append(("GROUND", f"Contours every {interval:g} m" if interval else "Ground levels not held", 0))

        # 1 Landscape and water
        g1 = sc.layer("Landscape_and_water", sort=False)
        z1 = gap
        g1.faces.append(_plane(z1, bounds))
        for g in layers.wood + layers.green:
            for p in _parts(g.intersection(clip)):
                g1.faces.append(flat(p, z1, GREEN_BASE, edge=green_hue, edge_w=0.12,
                                     fill_override=None))
        for g in layers.water:
            for p in _parts(g.intersection(clip)):
                g1.faces.append(flat(p, z1, WATER_BASE, edge=WATER_BASE))
        red(g1, z1)
        labels.append(("LANDSCAPE AND WATER", "Parks, woods, pitches, water", z1))

        # 2 Movement
        g2 = sc.layer("Movement", sort=False)
        z2 = 2 * gap
        g2.faces.append(_plane(z2, bounds))
        for cls, g in layers.roads:
            for P in _lines3([g], clip, z2):
                g2.lines.append(Line(P, "#C4C4BF", 0.9 if cls in ("primary", "secondary", "tertiary") else 0.55))
        for cls, g in layers.roads:
            for P in _lines3([g], clip, z2):
                g2.lines.append(Line(P, PAPER, 0.6 if cls in ("primary", "secondary", "tertiary") else 0.32))
        for P in _lines3(layers.paths, clip, z2):
            g2.lines.append(Line(P, ped, 0.3))
        red(g2, z2)
        labels.append(("MOVEMENT", "Streets, and footpaths in plum", z2))

        # 3 Buildings (the plane on its own layer, so it never sorts in among the buildings)
        z3 = 3 * gap
        sc.layer("Buildings_plane", sort=False).faces.append(_plane(z3, bounds))
        g3m = sc.layer("Model_ground") if appr.models() else None
        g3 = sc.layer("Buildings")
        add_buildings(appr, g3, layers.buildings, appr.heights(), site, clip, lambda ring: z3)
        if g3m is not None:
            add_models(appr, g3m, g3, clip, lambda ring: z3 + 0.05)
        g3b = sc.layer("Site_line_top", sort=False)
        red(g3b, z3 + 0.2)
        labels.append(("BUILDINGS", "Heights from OpenStreetMap or Estimated", z3))

        # Connectors at the Site's corners
        conn = sc.layer("Site", sort=False)
        corners = np.asarray(site.convex_hull.simplify(5).exterior.coords)[:-1]
        for x, y in corners[:8]:
            conn.lines.append(Line(np.array([[x, y, 0], [x, y, z3]]), SITE, 0.2, dash="0.8 0.6"))

        hs = [hh for b, hh in zip(layers.buildings, appr.heights()) if b.intersects(clip)]
        notes = [heights_mod.summary(hs), "Layers drawn apart; each is to the same plan scale."]
        extra = [dem.credit] if dem is not None else []
        sentence, credits = source_sentence(appr, ["study"], extra, notes)
        source_svg, strip = source_line(w, h, sentence)
        cam = Camera((c.x, c.y, 0), float(o["view"]), 30.0, "axo")
        label_w = 58
        fit = Fit(cam, sc.points(), (label_w + 6, 4, w - 4, h - strip - 4), margin=0.96)
        body = render(sc, fit)
        # Labels: left of each plane, at the height of its nearest-left corner
        corners4 = [(bounds[0], bounds[1]), (bounds[2], bounds[1]), (bounds[2], bounds[3]), (bounds[0], bounds[3])]
        label_svg = []
        for title, sub, z in labels:
            P = np.array([[x, y, z] for x, y in corners4])
            sx, sy, _ = fit.xy(P)
            i = int(np.argmin(sx))
            lx, ly = 4, sy[i]
            label_svg += [f'<path d="M{sx[i] - 1.5:.2f},{ly:.2f}H{lx + label_w - 2:.2f}" stroke="{INK_2}" '
                          f'stroke-width="{LINE["leader"]}"/>',
                          text(lx, ly - 1.2, title, 7, 600, INK), text(lx, ly + 3.2, sub, 6, 400, INK_2)]
        ang = projected_north(fit, (c.x, c.y, 0))
        svg = document(w, h, f"{appr.name} · {self.title}", defs(), group("Model", body),
                       group("Labels", *label_svg),
                       group("Furniture", north_arrow(w - 8, 8, ang)), source_svg)
        n_est = sum(hh.estimated for hh in hs)
        warn = [f"{n_est} of the {len(hs)} building heights here are Estimated."] if n_est else []
        return Diagram(self.kind, frame, 0, svg, credits, warn, {"topo", "green", "ped"})
