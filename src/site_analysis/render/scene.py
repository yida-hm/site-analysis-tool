"""A small vector 3D renderer: faces and lines in British National Grid metres, seen by an axonometric or
perspective camera, shaded by a north-west light, sorted back to front, and written as SVG paths.

Vector output keeps 3D views in the House Style and editable in Illustrator, like every plan Diagram.
Layers are drawn in the order they were added; within a layer, faces are sorted by depth (the painter's
algorithm), which suits site models seen from above.
"""
import math
from dataclasses import dataclass, field

import numpy as np
import shapely

LIGHT = (315.0, 50.0)  # azimuth, altitude in degrees: the north-west light of drawings and hillshades


def _rgb(hex_colour):
    h = hex_colour.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=float)


def _hex(rgb):
    r, g, b = np.clip(np.round(rgb), 0, 255).astype(int)
    return f"#{r:02X}{g:02X}{b:02X}"


def light_vector(azimuth=LIGHT[0], altitude=LIGHT[1]):
    a, h = math.radians(azimuth), math.radians(altitude)
    return np.array([math.sin(a) * math.cos(h), math.cos(a) * math.cos(h), math.sin(h)])


class Camera:
    """kind 'axo' (parallel) or 'persp'. azimuth: the bearing you look FROM, clockwise from grid north."""

    def __init__(self, target, azimuth=225.0, elevation=32.0, kind="axo", distance=1000.0, fov=35.0):
        self.target = np.asarray(target, dtype=float)
        self.kind = kind
        self.azimuth, self.elevation = azimuth, elevation
        a, e = math.radians(azimuth), math.radians(elevation)
        self.to_eye = np.array([math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)])
        self.f = -self.to_eye
        r = np.cross(self.f, [0.0, 0.0, 1.0])
        self.r = r / np.linalg.norm(r)
        self.u = np.cross(self.r, self.f)
        self.distance = distance
        self.eye = self.target + self.to_eye * distance
        self.focal = 1 / math.tan(math.radians(fov) / 2)

    def project(self, P):
        """(N,3) -> x, y on the picture plane and depth (larger is farther)."""
        P = np.asarray(P, dtype=float)
        if self.kind == "axo":
            v = P - self.target
            return v @ self.r, v @ self.u, v @ self.f
        q = P - self.eye
        zc = np.maximum(q @ self.f, 1e-3)
        return (q @ self.r) / zc * self.focal, (q @ self.u) / zc * self.focal, zc

    def facing(self, normal, at):
        """Whether a face with this normal at this point faces the camera."""
        if self.kind == "axo":
            return float(normal @ self.to_eye) > 1e-9
        return float(normal @ (self.eye - at)) > 1e-9


def newell_normal(pts):
    p = np.asarray(pts, dtype=float)
    q = np.roll(p, -1, axis=0)
    n = np.array([np.sum((p[:, 1] - q[:, 1]) * (p[:, 2] + q[:, 2])),
                  np.sum((p[:, 2] - q[:, 2]) * (p[:, 0] + q[:, 0])),
                  np.sum((p[:, 0] - q[:, 0]) * (p[:, 1] + q[:, 1]))])
    norm = np.linalg.norm(n)
    return n / norm if norm > 0 else np.array([0.0, 0.0, 1.0])


@dataclass
class Face:
    rings: list                 # (n,3) arrays; the first is the outline, the rest are holes
    colour: str
    opacity: float = 1.0
    cull: bool = False          # drop when facing away (walls)
    shade: bool = True          # light it by its normal
    edge: str = None            # outline colour, or None for the shaded fill colour
    edge_w: float = 0.06
    fill_override: str = None   # e.g. url(#hatch-green) for a Theme mark
    group: object = None        # faces of one object share a group; a Layer can outline each group's profile


@dataclass
class Line:
    pts: np.ndarray
    colour: str
    width: float
    dash: str = None
    opacity: float = 1.0
    cap: str = "round"


@dataclass
class Layer:
    name: str
    faces: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    mesh: list = field(default_factory=list)   # (quads (M,4,3), colour, opacity): terrain, drawn first
    sort: bool = True
    profiles: dict = field(default_factory=dict)  # group -> (colour, width mm): its outline as seen, in depth order


class Scene:
    def __init__(self):
        self.layers = {}

    def layer(self, name, sort=True):
        if name not in self.layers:
            self.layers[name] = Layer(name, sort=sort)
        return self.layers[name]

    def points(self):
        pts = []
        for L in self.layers.values():
            for q, _, _ in L.mesh:
                pts.append(q.reshape(-1, 3))
            for f in L.faces:
                pts.append(f.rings[0])
            for ln in L.lines:
                pts.append(ln.pts)
        return np.concatenate(pts) if pts else np.zeros((0, 3))


class Fit:
    """Maps the camera's picture plane onto a box in the Frame (mm), keeping proportions."""

    def __init__(self, cam, pts, box_mm, margin=0.94):
        x, y, _ = cam.project(pts)
        self.cam = cam
        x0, x1, y0, y1 = x.min(), x.max(), y.min(), y.max()
        bx0, by0, bx1, by1 = box_mm
        self.k = margin * min((bx1 - bx0) / max(x1 - x0, 1e-9), (by1 - by0) / max(y1 - y0, 1e-9))
        self.ox = (bx0 + bx1) / 2 - (x0 + x1) / 2 * self.k
        self.oy = (by0 + by1) / 2 + (y0 + y1) / 2 * self.k

    def xy(self, P):
        x, y, d = self.cam.project(P)
        return self.ox + x * self.k, self.oy - y * self.k, d


def _path(xs, ys):
    return "M" + "L".join(f"{a:.2f},{b:.2f}" for a, b in zip(xs, ys)) + "Z"


def render(scene, fit, light=None):
    """SVG groups, one per layer, in the order the layers were added."""
    L = light_vector(*light) if light else light_vector()
    cam = fit.cam
    out = []
    for layer in scene.layers.values():
        items = []  # (depth, svg)
        for quads, colour, opacity in layer.mesh:
            M = quads.shape[0]
            flat = quads.reshape(-1, 3)
            sx, sy, d = fit.xy(flat)
            sx, sy, d = sx.reshape(M, 4), sy.reshape(M, 4), d.reshape(M, 4)
            a = quads[:, 1] - quads[:, 0]
            b = quads[:, 3] - quads[:, 0]
            n = np.cross(a, b)
            n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
            n[n[:, 2] < 0] *= -1
            lam = np.clip(n @ L, 0, 1)
            base = _rgb(colour)
            cols = [_hex(base * (0.70 + 0.30 * v)) for v in lam]
            depth = d.mean(axis=1)
            for i in np.argsort(-depth):
                c = cols[i]
                items.append((None, f'<path d="{_path(sx[i], sy[i])}" fill="{c}" stroke="{c}" stroke-width="0.05"'
                                    + (f' fill-opacity="{opacity}"' if opacity < 1 else "") + "/>"))
        faces = []
        seen = {}  # group -> (nearest depth, projected polygons) for profiles
        for f in layer.faces:
            outer = f.rings[0]
            n = newell_normal(outer)
            centre = outer.mean(axis=0)
            facing = cam.facing(n, centre)
            if f.cull and not facing:
                continue
            if f.shade:
                nn = n if f.cull or facing else -n  # a two-sided face is lit on the side you see
                lam = max(0.0, float(nn @ L))
                fill = _hex(_rgb(f.colour) * (0.66 + 0.34 * lam))
            else:
                fill = f.colour
            d_str = ""
            depth = None
            rings2 = []
            for ring in f.rings:
                sx, sy, d = fit.xy(ring)
                d_str += _path(sx, sy)
                depth = d.mean() if depth is None else depth
                rings2.append(np.column_stack([sx, sy]))
            if f.group is not None and f.group in layer.profiles:
                near, polys = seen.setdefault(f.group, [depth, []])
                seen[f.group][0] = min(near, depth)  # drawn just after the group's nearest face
                if len(rings2[0]) >= 3:
                    polys.append(shapely.Polygon(rings2[0], rings2[1:]))
            edge = f.edge or _hex(_rgb(fill) * 0.82)
            paint = f.fill_override or fill
            op = f' fill-opacity="{f.opacity}"' if f.opacity < 1 else ""
            faces.append((depth, f'<path d="{d_str}" fill="{paint}"{op} fill-rule="evenodd" stroke="{edge}" '
                                 f'stroke-width="{f.edge_w}" stroke-linejoin="round"/>'))
        for g, (near, polys) in seen.items():
            outline = _profile(polys)
            if outline:
                colour, width = layer.profiles[g]
                faces.append((near - 1e-6, f'<path d="{outline}" fill="none" stroke="{colour}" '
                                           f'stroke-width="{width}" stroke-linejoin="round"/>'))
        if layer.sort:
            faces.sort(key=lambda t: -t[0])
        items += faces
        for ln in layer.lines:
            sx, sy, _ = fit.xy(ln.pts)
            da = f' stroke-dasharray="{ln.dash}"' if ln.dash else ""
            op = f' stroke-opacity="{ln.opacity}"' if ln.opacity < 1 else ""
            items.append((None, f'<path d="M' + "L".join(f"{a:.2f},{b:.2f}" for a, b in zip(sx, sy))
                          + f'" fill="none" stroke="{ln.colour}" stroke-width="{ln.width}"{da}{op} '
                            f'stroke-linecap="{ln.cap}" stroke-linejoin="round"/>'))
        gid = layer.name.replace(" ", "_").replace("&", "and")
        out.append(f'<g id="{gid}">' + "".join(s for _, s in items) + "</g>")
    return "".join(out)


def _profile(polys):
    """The outline of an object as seen: the union of its projected faces, as one SVG path (holes included)."""
    polys = [p if p.is_valid else p.buffer(0) for p in polys]
    polys = [p for p in polys if not p.is_empty and p.area > 1e-8]
    if not polys:
        return ""
    u = shapely.union_all([p.buffer(0.004, join_style="mitre") for p in polys]).buffer(-0.004, join_style="mitre")
    d = []
    for part in (u.geoms if hasattr(u, "geoms") else [u]):
        if part.geom_type != "Polygon" or part.area < 0.05:
            continue
        for ring in (part.exterior, *part.interiors):
            c = np.asarray(ring.coords)
            if len(c) >= 4:
                d.append(_path(c[:-1, 0], c[:-1, 1]))
    return "".join(d)


# ---------------------------------------------------------------- building blocks

def prism(polygon, z0, z1, colour, roof_colour=None, edge=None, edge_w=0.06, group=None):
    """Walls and roof of an extruded footprint (shapely Polygon, oriented here)."""
    from shapely.geometry.polygon import orient
    poly = orient(polygon, 1.0)
    faces = []
    for ring in (poly.exterior, *poly.interiors):
        c = np.asarray(ring.coords)[:, :2]
        for (x0, y0), (x1, y1) in zip(c[:-1], c[1:]):
            if (x1 - x0) ** 2 + (y1 - y0) ** 2 < 1e-4:
                continue
            q = np.array([[x0, y0, z0], [x1, y1, z0], [x1, y1, z1], [x0, y0, z1]])
            faces.append(Face([q], colour, cull=True, edge=edge, edge_w=edge_w, group=group))
    rings = [np.column_stack([np.asarray(r.coords)[:, :2], np.full(len(r.coords), z1)])
             for r in (poly.exterior, *poly.interiors)]
    faces.append(Face(rings, roof_colour or colour, edge=edge, edge_w=edge_w, group=group))
    return faces


def flat(polygon, z, colour, opacity=1.0, edge=None, edge_w=0.06, fill_override=None, shade=False):
    rings = [np.column_stack([np.asarray(r.coords)[:, :2], np.full(len(r.coords), z)])
             for r in (polygon.exterior, *polygon.interiors)]
    return Face(rings, colour, opacity=opacity, shade=shade, edge=edge or colour, edge_w=edge_w,
                fill_override=fill_override)


def densify(coords, step):
    c = np.asarray(coords, dtype=float)[:, :2]
    out = [c[0]]
    for a, b in zip(c[:-1], c[1:]):
        n = max(1, int(math.ceil(np.linalg.norm(b - a) / step)))
        for k in range(1, n + 1):
            out.append(a + (b - a) * k / n)
    return np.array(out)


def terrain_block(dem, bounds, step, exaggeration=1.0, base_depth=8.0, colour="#E9E9E5", side="#CFCFCA"):
    """Quads for the ground over a square, with skirts down to a flat base, like a site model.

    Returns (top quads, side quads, z_of(x, y) for draping, z_min)."""
    minx, miny, maxx, maxy = bounds
    xs = np.linspace(minx, maxx, max(2, int(round((maxx - minx) / step)) + 1))
    ys = np.linspace(miny, maxy, max(2, int(round((maxy - miny) / step)) + 1))
    X, Y = np.meshgrid(xs, ys)
    if dem is not None:
        Z = dem.sample(X, Y)
        Z = np.where(np.isnan(Z), np.nanmin(Z) if not np.isnan(Z).all() else 0.0, Z)
    else:
        Z = np.zeros_like(X)
    zmin = float(Z.min())
    Ze = zmin + (Z - zmin) * exaggeration
    P = np.dstack([X, Y, Ze])
    quads = np.stack([P[:-1, :-1], P[:-1, 1:], P[1:, 1:], P[1:, :-1]], axis=2).reshape(-1, 4, 3)
    base = zmin - base_depth * max(1.0, exaggeration)
    sides = []  # one face per side: the ground's profile along the edge, closed along the base
    for edge in (P[0, :], P[-1, ::-1], P[::-1, 0], P[:, -1]):
        bottom = np.column_stack([edge[::-1, 0], edge[::-1, 1], np.full(len(edge), base)])
        sides.append(np.vstack([edge, bottom]))

    def z_of(x, y):
        if dem is None:
            return np.full(np.shape(x), zmin)
        z = dem.sample(x, y)
        z = np.where(np.isnan(z), zmin, z)
        return zmin + (z - zmin) * exaggeration

    return quads, sides, z_of, zmin
