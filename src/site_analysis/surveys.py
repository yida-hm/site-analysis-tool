"""Surveys and MasterMap: drawings imported as DXF (or DWG, through the free ODA File Converter) or OS MasterMap
GML, placed in British National Grid, and their CAD layers mapped to Themes.

A drawing already in British National Grid is placed as it is. Any other drawing (a local site grid, or a
drawing in millimetres) is placed by two-point alignment: two points picked on the drawing and the same two
points picked on the map. Layer-to-Theme mappings are remembered per consultant, so the second survey from
the same surveyor needs no setting up.
"""
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import ezdxf
import numpy as np
from shapely.affinity import affine_transform
from shapely.geometry import LineString, Point, Polygon, mapping, shape

from . import geo
from .site import ImportProblem

KINDS = {"topographic": "Topographic", "tree": "Tree", "utility": "Utility", "mastermap": "OS MasterMap",
         "other": "Other drawing"}
TARGETS = ("base", "hide")  # besides Theme keys
MAPPINGS_FILE = Path.home() / ".site-analysis" / "layer-mappings.json"

SUGGEST = [  # (pattern on the layer name, target)
    (r"tree|canopy|rpa|root|hedge|shrub|veg|landscape|planting", "green"),
    (r"water|drain|sewer|culvert|ditch|burn|river|pond|gully|\bsw\b|\bfw\b|storm|foul", "water"),
    (r"gas|elec|cable|\bbt\b|telecom|openreach|virgin|fibre|lighting|util|service|pipe|main|hydrant|valve|"
     r"manhole|\bmh\b|chamber|duct", "util"),
    (r"contour|level|spot|height|\bht\b|\blev|cl\b|ridge|eaves", "topo"),
    (r"title block|titleblock|border|frame|viewport|defpoints|\bdim|annot|legend|north|grid", "hide"),
    (r"listed|heritage|conservation|monument", "heritage"),
    (r"ownership|title plan|land registry|\blr\b", "owner"),
    (r"build|wall|fence|kerb|road|path|step|gate|railing|edge|car|park|line|surface|structure|"
     r"general|natural|rail|glass", "base"),
    (r"text|grid|title|border|frame|viewport|defpoints|dim|annot|key|legend|north", "hide"),
]
MASTERMAP_GROUPS = {  # OS MasterMap descriptive groups -> base map layer
    "Building": "buildings", "Glasshouse": "buildings", "Inland Water": "water", "Tidal Water": "water",
    "Natural Environment": "green", "Road Or Track": "roads_area", "Roadside": "roadside", "Path": "paths_area",
    "Rail": "rail_area", "Structure": "structures", "General Surface": "surface",
}
MASTERMAP_CREDIT = "Contains OS data © Crown copyright and database rights {year}"


class NeedsAlignment(ImportProblem):
    def __init__(self, drawing):
        super().__init__("This drawing isn't in British National Grid. Align it with two points.")
        self.drawing = drawing


def suggest(layer):
    name = layer.lower()
    for pattern, target in SUGGEST:
        if re.search(pattern, name):
            return target
    return "base"


# ---------------------------------------------------------------- the drawing

@dataclass
class Item:
    layer: str
    geom: object          # shapely, drawing units until placed
    kind: str             # line | area | point | text | circle
    text: str = ""
    z: float = None
    radius: float = None


@dataclass
class Drawing:
    name: str
    items: list = field(default_factory=list)
    units: str = "m"      # m | mm

    @property
    def layers(self):
        out = {}
        for it in self.items:
            out[it.layer] = out.get(it.layer, 0) + 1
        return dict(sorted(out.items()))

    def bounds(self):
        b = np.array([it.geom.bounds for it in self.items if not it.geom.is_empty])
        return float(b[:, 0].min()), float(b[:, 1].min()), float(b[:, 2].max()), float(b[:, 3].max())

    def in_bng(self):
        minx, miny, maxx, maxy = self.bounds()
        return geo.in_gb((minx + maxx) / 2, (miny + maxy) / 2) and (maxx - minx) < 20000

    def vertices(self, limit=20000):
        pts = []
        for it in self.items:
            g = it.geom
            if g.geom_type == "Point":
                pts.append(g.coords[0][:2])
            elif g.geom_type == "Polygon":
                pts += [c[:2] for c in g.exterior.coords]
            elif hasattr(g, "coords"):
                pts += [c[:2] for c in g.coords]
            if len(pts) > limit:
                break
        return np.array(pts) if pts else np.zeros((0, 2))


def _num(s):
    m = re.fullmatch(r"\s*\+?(-?\d{1,4}(?:\.\d{1,3})?)\s*m?\s*", s or "")
    return float(m.group(1)) if m else None


def read_dxf(data, name):
    fd, path = tempfile.mkstemp(suffix=".dxf")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        try:
            doc = ezdxf.readfile(path)
        except (IOError, ezdxf.DXFStructureError) as exc:
            raise ImportProblem("This DXF couldn't be read. Try saving it again as AutoCAD 2013 DXF.") from exc
    finally:
        os.unlink(path)
    units = {4: "mm", 5: "cm", 6: "m"}.get(doc.header.get("$INSUNITS", 6), "m")
    d = Drawing(name, units=units)
    for e in doc.modelspace():
        layer = e.dxf.get("layer", "0")
        t = e.dxftype()
        try:
            if t == "LINE":
                a, b = e.dxf.start, e.dxf.end
                z = a.z if a.z == b.z and a.z else None
                d.items.append(Item(layer, LineString([(a.x, a.y), (b.x, b.y)]), "line", z=z))
            elif t in ("LWPOLYLINE", "POLYLINE"):
                if t == "LWPOLYLINE":
                    pts = [(p[0], p[1]) for p in e.get_points("xy")]
                    closed = e.closed
                    z = e.dxf.get("elevation", 0) or None
                else:
                    locs = [v.dxf.location for v in e.vertices]
                    pts = [(p.x, p.y) for p in locs]
                    closed = e.is_closed
                    zs = {round(p.z, 3) for p in locs}
                    z = zs.pop() if len(zs) == 1 and next(iter({p.z for p in locs})) else None
                if len(pts) < 2:
                    continue
                if (closed or pts[0] == pts[-1]) and len(pts) >= 3:
                    d.items.append(Item(layer, Polygon(pts), "area", z=z))
                else:
                    d.items.append(Item(layer, LineString(pts), "line", z=z))
            elif t == "CIRCLE":
                c = e.dxf.center
                d.items.append(Item(layer, Point(c.x, c.y), "circle", z=c.z or None, radius=e.dxf.radius))
            elif t == "ARC":
                c, r = e.dxf.center, e.dxf.radius
                a0, a1 = math.radians(e.dxf.start_angle), math.radians(e.dxf.end_angle)
                if a1 <= a0:
                    a1 += 2 * math.pi
                n = max(4, int((a1 - a0) / math.radians(10)))
                d.items.append(Item(layer, LineString([(c.x + r * math.cos(a0 + (a1 - a0) * k / n),
                                                        c.y + r * math.sin(a0 + (a1 - a0) * k / n))
                                                       for k in range(n + 1)]), "line"))
            elif t in ("POINT", "INSERT"):
                p = e.dxf.location if t == "POINT" else e.dxf.insert
                d.items.append(Item(layer, Point(p.x, p.y), "point", text=e.dxf.get("name", "") if t == "INSERT" else "",
                                    z=p.z or None))
            elif t in ("TEXT", "MTEXT"):
                p = e.dxf.insert
                s = e.dxf.text if t == "TEXT" else e.plain_text()
                d.items.append(Item(layer, Point(p.x, p.y), "text", text=s.strip(), z=p.z or None))
        except (AttributeError, ValueError):
            continue
    if not d.items:
        raise ImportProblem("The drawing has nothing in model space to import.")
    return d


def find_oda():
    for root in (r"C:\Program Files\ODA", r"C:\Program Files (x86)\ODA"):
        if os.path.isdir(root):
            for sub in sorted(os.listdir(root), reverse=True):
                exe = os.path.join(root, sub, "ODAFileConverter.exe")
                if os.path.exists(exe):
                    return exe
    return shutil.which("ODAFileConverter")


def dwg_to_dxf(data, name):
    exe = find_oda()
    if not exe:
        raise ImportProblem("DWG files need the free ODA File Converter (opendesign.com). Install it, or save the "
                            "drawing as DXF and import that.")
    src, out = tempfile.mkdtemp(), tempfile.mkdtemp()
    try:
        Path(src, "drawing.dwg").write_bytes(data)
        subprocess.run([exe, src, out, "ACAD2018", "DXF", "0", "1", "*.DWG"], check=True, capture_output=True,
                       timeout=300)
        files = list(Path(out).glob("*.dxf"))
        if not files:
            raise ImportProblem("The ODA File Converter couldn't convert this DWG.")
        return files[0].read_bytes()
    except subprocess.SubprocessError as exc:
        raise ImportProblem(f"The ODA File Converter failed ({exc}).") from None
    finally:
        shutil.rmtree(src, ignore_errors=True)
        shutil.rmtree(out, ignore_errors=True)


def read_mastermap_gml(data, name):
    """OS MasterMap Topography Layer GML (GML 2 'coordinates' or GML 3 'posList'), areas by descriptive group."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ImportProblem("This isn't valid GML.") from exc
    d = Drawing(name)
    for feat in root.iter():
        if not feat.tag.endswith("TopographicArea"):
            continue
        group = next((g.text for g in feat.iter() if g.tag.endswith("descriptiveGroup") and g.text), "General Surface")
        rings = []
        for ring in feat.iter():
            if ring.tag.endswith("LinearRing"):
                coords = next((c for c in ring.iter() if c.tag.endswith(("coordinates", "posList"))), None)
                if coords is None or not coords.text:
                    continue
                if coords.tag.endswith("coordinates"):
                    pts = [tuple(float(v) for v in tok.split(",")[:2]) for tok in coords.text.split()]
                else:
                    vals = [float(v) for v in coords.text.split()]
                    dim = int(coords.get("srsDimension") or coords.get("dimension") or 2)
                    pts = [tuple(vals[i:i + 2]) for i in range(0, len(vals), dim)]
                if len(pts) >= 4:
                    rings.append(pts)
        if rings:
            poly = Polygon(rings[0], rings[1:])
            if not poly.is_valid:
                poly = poly.buffer(0)
            d.items.append(Item(group, poly, "area"))
    if not d.items:
        raise ImportProblem("No MasterMap TopographicArea features were found in this GML.")
    return d


def read(data, filename):
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext == "dxf":
        return read_dxf(data, filename)
    if ext == "dwg":
        return read_dxf(dwg_to_dxf(data, filename), filename)
    if ext in ("gml", "xml"):
        return read_mastermap_gml(data, filename)
    raise ImportProblem(f"Can't read .{ext} drawings. Use DXF, DWG or MasterMap GML.")


# ---------------------------------------------------------------- placing

def two_point(local, world, snap=True):
    """Similarity transform (scale, turn, shift) taking two drawing points onto two BNG points.

    Scales within 2% of 1 (metres) or 0.001 (millimetres) are snapped, since survey drawings are true to scale.
    Returns shapely affine parameters [a, b, d, e, xoff, yoff]."""
    (x1, y1), (x2, y2) = local
    (X1, Y1), (X2, Y2) = world
    dl = math.hypot(x2 - x1, y2 - y1)
    if dl < 1e-9:
        raise ImportProblem("The two points on the drawing are the same point. Pick two points far apart.")
    s = math.hypot(X2 - X1, Y2 - Y1) / dl
    if snap:
        for exact in (1.0, 0.001, 0.01):
            if abs(s / exact - 1) < 0.02:
                s = exact
    th = math.atan2(Y2 - Y1, X2 - X1) - math.atan2(y2 - y1, x2 - x1)
    a, b = s * math.cos(th), -s * math.sin(th)
    d_, e = s * math.sin(th), s * math.cos(th)
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2      # fit the midpoints, so error is shared between the two points
    MX, MY = (X1 + X2) / 2, (Y1 + Y2) / 2
    return [a, b, d_, e, MX - (a * mx + b * my), MY - (d_ * mx + e * my)]


IDENTITY = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]


def place(drawing, params):
    """GeoJSON features in BNG: geometry plus layer, kind, text, level (z) and circle radius."""
    s = math.hypot(params[0], params[2])
    feats = []
    for it in drawing.items:
        g = affine_transform(it.geom, params)
        props = {"layer": it.layer, "kind": it.kind}
        if it.text:
            props["text"] = it.text
        if it.z is not None:
            props["z"] = round(float(it.z) * (s if drawing.units == "mm" and s < 0.01 else 1.0), 3)
        if it.radius is not None:
            props["radius"] = round(it.radius * s, 3)
        feats.append({"type": "Feature", "geometry": mapping(g), "properties": props})
    return {"type": "FeatureCollection", "features": feats}


def preview_svg(drawing, width=1000):
    """The drawing's linework as an SVG in its own coordinates (y flipped), for picking alignment points."""
    minx, miny, maxx, maxy = drawing.bounds()
    w, h = maxx - minx or 1, maxy - miny or 1
    pad = max(w, h) * 0.03
    parts = []
    for it in drawing.items:
        g = it.geom
        if g.geom_type == "Polygon":
            coords = list(g.exterior.coords)
        elif g.geom_type == "LineString":
            coords = list(g.coords)
        else:
            continue
        parts.append("M" + "L".join(f"{x:.3f},{-y:.3f}" for x, y, *_ in coords))
    stroke = max(w, h) / 900
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{minx - pad:.3f} {-maxy - pad:.3f} {w + 2 * pad:.3f} '
            f'{h + 2 * pad:.3f}" width="{width}" preserveAspectRatio="xMidYMid meet" data-flip="y">'
            f'<rect x="{minx - pad:.3f}" y="{-maxy - pad:.3f}" width="{w + 2 * pad:.3f}" height="{h + 2 * pad:.3f}" '
            f'fill="#fff"/><path d="{"".join(parts)}" fill="none" stroke="#1A1A1A" stroke-width="{stroke:.4f}"/></svg>')


def snap_to_vertex(drawing, x, y, tolerance):
    v = drawing.vertices()
    if not len(v):
        return x, y
    d = np.hypot(v[:, 0] - x, v[:, 1] - y)
    i = int(np.argmin(d))
    return (float(v[i, 0]), float(v[i, 1])) if d[i] <= tolerance else (x, y)


# ---------------------------------------------------------------- layer mappings, remembered per consultant

def load_mappings(path=MAPPINGS_FILE):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_mapping(consultant, mapping_, path=MAPPINGS_FILE):
    if not consultant:
        return
    data = load_mappings(path)
    data.setdefault(consultant.strip().lower(), {}).update(mapping_)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")


def mapping_for(layers, consultant, kind, path=MAPPINGS_FILE):
    known = load_mappings(path).get((consultant or "").strip().lower(), {})
    out = {}
    for layer in layers:
        if layer in known:
            out[layer] = known[layer]
        elif kind == "mastermap":
            out[layer] = "base"
        else:
            out[layer] = suggest(layer)
    return out


# ---------------------------------------------------------------- levels

def levels(fc):
    """(x, y, level) spot levels from a placed survey: points and texts with a z, and numeric level texts."""
    out = []
    for f in fc["features"]:
        p = f["properties"]
        g = f["geometry"]
        if g["type"] != "Point":
            continue
        x, y = g["coordinates"][:2]
        if p.get("z") not in (None, 0):
            out.append((x, y, float(p["z"])))
        elif p.get("kind") == "text" and re.search(r"lev|spot|ht|height|cl\b", p.get("layer", ""), re.I):
            v = _num(p.get("text", ""))
            if v is not None and -50 < v < 1500:
                out.append((x, y, v))
    return np.array(out) if out else np.zeros((0, 3))


def surveyed_dem(base, pts, area, cell=None, power=2.0, k=8):
    """Ground levels with the survey's spot levels used inside the area (inverse-distance weighting of the
    nearest spot levels), and the base levels everywhere else."""
    import shapely
    from .terrain import DEM
    if len(pts) < 3:
        return base
    cell = cell or base.cell
    z = base.z.copy()
    ny, nx = z.shape
    X, Y = np.meshgrid(base.x0 + np.arange(nx) * base.cell, base.y0 + np.arange(ny) * base.cell)
    inside = shapely.contains_xy(area, X.ravel(), Y.ravel())
    qx, qy = X.ravel()[inside], Y.ravel()[inside]
    if not len(qx):
        return base
    d = np.hypot(qx[:, None] - pts[None, :, 0], qy[:, None] - pts[None, :, 1])
    kk = min(k, len(pts))
    idx = np.argpartition(d, kk - 1, axis=1)[:, :kk]
    dd = np.take_along_axis(d, idx, axis=1)
    w = 1 / np.maximum(dd, 0.5) ** power
    vals = (w * pts[idx, 2]).sum(axis=1) / w.sum(axis=1)
    flat = z.ravel().copy()
    flat[inside] = vals
    return DEM(base.x0, base.y0, base.cell, flat.reshape(z.shape), base.source, base.credit, base.note)
