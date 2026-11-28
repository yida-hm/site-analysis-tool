"""3D models exported from SketchUp or Revit: read into triangles, placed in British National Grid, and turned into
clean faces for drawing (coplanar triangles merged, so only the model's real edges show, as in SketchUp).

SketchUp (.skp) and Revit (.rvt) files are closed formats, so they come in through the exports both programs make:
COLLADA (.dae) or Google Earth (.kmz) from SketchUp, IFC from Revit, and 3DS, OBJ or STL from either.

A model is either a Proposal (drawn white and held by a heavy outline, and casting shadows) or Context (drawn like
the other buildings, replacing the OpenStreetMap buildings it covers).
"""
import io
import math
import re
import struct
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import numpy as np
import shapely

from . import geo
from .surveys import Drawing, Item

ROLES = {"proposal": "Proposal", "context": "Context"}
FORMATS = {".dae": "COLLADA", ".kmz": "Google Earth KMZ", ".ifc": "IFC", ".3ds": "3DS", ".obj": "OBJ", ".stl": "STL"}
MAX_TRIANGLES = 400_000
GROUND_BAND_M = 0.5    # faces lower than this above the model's ground are its ground (paving, grass)
TALL_M = 2.0           # parts taller than this replace OpenStreetMap buildings, when the model is Context
SKIP_IFC = {"IfcSpace", "IfcOpeningElement", "IfcAnnotation", "IfcGrid", "IfcVirtualElement",
            "IfcFurnishingElement", "IfcFurniture", "IfcDistributionPort"}


class ModelProblem(ValueError):
    pass


@dataclass
class Mesh:
    V: np.ndarray                  # (N, 3) vertices
    F: np.ndarray                  # (M, 3) triangles, indices into V
    part: np.ndarray               # (M,) index into names, for each triangle
    names: list = field(default_factory=list)
    units: str = "m"               # m | mm | ? (unitless formats: a guess from the size)
    georef: bool = False           # vertices already in British National Grid metres
    z_mode: str = "relative"       # relative: z = 0 is the ground | aod: heights above Ordnance Datum

    def __post_init__(self):
        self.V = np.asarray(self.V, dtype=float).reshape(-1, 3)
        self.F = np.asarray(self.F, dtype=np.int64).reshape(-1, 3)
        self.part = np.asarray(self.part, dtype=np.int64).reshape(-1)

    @property
    def triangles(self):
        return self.V[self.F]


# ---------------------------------------------------------------- reading

def read(data, filename):
    ext = Path(filename).suffix.lower()
    if ext == ".skp":
        raise ModelProblem("SketchUp files can't be read directly. In SketchUp, choose File › Export › 3D Model and "
                           "save as COLLADA (.dae), or as Google Earth (.kmz) if the model has its location set. "
                           "Then import that file.")
    if ext in (".rvt", ".rfa"):
        raise ModelProblem("Revit files can't be read directly. In Revit, choose File › Export › IFC (with shared "
                           "coordinates if the project is set up on the OS grid), then import the .ifc file.")
    readers = {".dae": read_dae, ".kmz": read_kmz, ".ifc": read_ifc, ".3ds": read_3ds, ".obj": read_obj,
               ".stl": read_stl}
    if ext not in readers:
        raise ModelProblem(f"{ext or 'That file'} isn't a 3D format the tool reads. Use "
                           + ", ".join(FORMATS) + ".")
    try:
        m = readers[ext](data)
    except ModelProblem:
        raise
    except Exception as exc:
        raise ModelProblem(f"{filename} couldn't be read as {FORMATS[ext]}: {exc}") from None
    return _finish(m, filename)


def _finish(m, filename):
    keep = _non_degenerate(m.V, m.F)
    m.F, m.part = m.F[keep], m.part[keep]
    if not len(m.F):
        raise ModelProblem(f"{filename} has no faces to draw.")
    if len(m.F) > MAX_TRIANGLES:
        raise ModelProblem(f"{filename} has {len(m.F):,} triangles, more than the {MAX_TRIANGLES:,} the tool draws. "
                           "Export the massing only (hide people, trees and furniture), or simplify it.")
    if not m.georef and m.units == "?":
        m.units = "mm" if np.ptp(m.V, axis=0).max() > 2000 else "m"
    if not m.georef:
        for k in (1.0, 0.001):
            if in_bng(m.V * k):
                m.V, m.georef, m.units = m.V * k, True, "m"
                m.z_mode = "aod"
                break
    return m


def _non_degenerate(V, F):
    P = V[F]
    a = np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1)
    return a > 1e-10 * max(1.0, float(np.ptp(V, axis=0).max()) ** 2)


def in_bng(V):
    """Coordinates that can only be British National Grid metres: a site-sized model a long way from 0, 0."""
    lo, hi = V[:, :2].min(axis=0), V[:, :2].max(axis=0)
    return bool(lo[0] > 1000 and lo[1] > 1000 and hi[0] < 700_000 and hi[1] < 1_300_000
                and (hi - lo).max() < 20_000)


def _fan(poly):
    return [(poly[0], poly[i], poly[i + 1]) for i in range(1, len(poly) - 1)]


def read_3ds(data):
    V, F, part, names = [], [], [], []
    base = [0]

    def walk(off, end, obj):
        while off + 6 <= end:
            cid, ln = struct.unpack_from("<HI", data, off)
            if ln < 6:
                break
            body, nxt = off + 6, min(off + ln, end)
            if cid in (0x4D4D, 0x3D3D, 0x4100):
                walk(body, nxt, obj)
            elif cid == 0x4000:
                z = data.index(b"\0", body)
                walk(z + 1, nxt, data[body:z].decode("latin-1") or f"Object {len(names) + 1}")
            elif cid == 0x4110:
                n = struct.unpack_from("<H", data, body)[0]
                base[0] = sum(len(v) for v in V)
                V.append(np.frombuffer(data, "<f4", n * 3, body + 2).reshape(n, 3).astype(float))
            elif cid == 0x4120:
                n = struct.unpack_from("<H", data, body)[0]
                f = np.frombuffer(data, "<u2", n * 4, body + 2).reshape(n, 4)[:, :3].astype(np.int64) + base[0]
                names.append(obj)
                F.append(f)
                part.append(np.full(n, len(names) - 1))
            off = off + ln

    walk(0, len(data), "")
    if not F:
        raise ModelProblem("no meshes in the file")
    return Mesh(np.concatenate(V), np.concatenate(F), np.concatenate(part), names, units="?")


def read_obj(data):
    text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
    V, F, part, names = [], [], [], ["Model"]
    cur = 0
    for line in text.splitlines():
        t = line.split()
        if not t:
            continue
        if t[0] == "v" and len(t) >= 4:
            V.append([float(t[1]), float(t[2]), float(t[3])])
        elif t[0] in ("o", "g") and len(t) > 1:
            names.append(" ".join(t[1:]))
            cur = len(names) - 1
        elif t[0] == "f" and len(t) >= 4:
            idx = [int(x.split("/")[0]) for x in t[1:]]
            idx = [i - 1 if i > 0 else len(V) + i for i in idx]
            for tri in _fan(idx):
                F.append(tri)
                part.append(cur)
    if not F:
        raise ModelProblem("no faces in the file")
    m = Mesh(np.array(V), np.array(F), np.array(part), names, units="?")
    return _y_up_if_needed(m)


def _y_up_if_needed(m):
    """OBJ has no up axis, and SketchUp's OBJ export writes y up unless told otherwise. A site or building model is
    lower than it is wide and deep, so its shortest extent is up: when that is y, turn the model to z up."""
    ext = np.ptp(m.V, axis=0)
    if ext[1] < ext[2] and ext[1] < ext[0]:
        m.V = np.column_stack([m.V[:, 0], -m.V[:, 2], m.V[:, 1]])
    return m


def read_stl(data):
    if data[:5].lower() == b"solid" and b"facet" in data[:2000]:
        pts = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
        P = np.array(pts, dtype=float).reshape(-1, 3, 3)
    else:
        n = struct.unpack_from("<I", data, 80)[0]
        rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]),
                            count=n, offset=84)
        P = rec["v"].astype(float)
    return Mesh(P.reshape(-1, 3), np.arange(len(P) * 3).reshape(-1, 3), np.zeros(len(P)), ["Model"], units="?")


# COLLADA: geometry in libraries, placed by a tree of nodes with matrices. SketchUp writes z up, in metres or inches
# with a <unit meter=".."> saying which.
def read_dae(data, units_to_m=None):
    root = ET.fromstring(data)
    ns = root.tag[:root.tag.index("}") + 1] if root.tag.startswith("{") else ""
    q = lambda *tags: "/".join(ns + t for t in tags)  # noqa: E731
    unit = root.find(q("asset", "unit"))
    meter = float(unit.get("meter", "1")) if unit is not None else 1.0
    up = (root.findtext(q("asset", "up_axis")) or "Y_UP").strip().upper()
    geoms = {g.get("id"): g for g in root.iter(ns + "geometry")}
    lib_nodes = {n.get("id"): n for n in root.iter(ns + "node") if n.get("id")}
    cache = {}

    def floats(el):
        return np.array((el.text or "").split(), dtype=float)

    def geometry(gid):
        if gid in cache:
            return cache[gid]
        g = geoms.get(gid)
        out = (np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64))
        mesh = g.find(ns + "mesh") if g is not None else None
        if mesh is not None:
            sources = {}
            for s in mesh.findall(ns + "source"):
                fa = s.find(ns + "float_array")
                acc = s.find(q("technique_common", "accessor"))
                stride = int(acc.get("stride", "3")) if acc is not None else 3
                if fa is not None:
                    sources[s.get("id")] = floats(fa).reshape(-1, stride)
            vsrc = {}
            for v in mesh.findall(ns + "vertices"):
                for inp in v.findall(ns + "input"):
                    if inp.get("semantic") == "POSITION":
                        vsrc[v.get("id")] = inp.get("source").lstrip("#")
            tris, pos = [], None
            for prim in mesh:
                tag = prim.tag[len(ns):]
                if tag not in ("triangles", "polylist", "polygons"):
                    continue
                inputs = prim.findall(ns + "input")
                stride = max(int(i.get("offset", "0")) for i in inputs) + 1
                voff = next(int(i.get("offset", "0")) for i in inputs if i.get("semantic") == "VERTEX")
                vid = next(i.get("source").lstrip("#") for i in inputs if i.get("semantic") == "VERTEX")
                P = sources[vsrc.get(vid, vid)][:, :3]
                if pos is None:
                    pos = P
                elif pos is not P:
                    continue  # one position source per geometry, as every exporter writes
                if tag == "triangles":
                    p = np.array(" ".join(x.text or "" for x in prim.findall(ns + "p")).split(), dtype=np.int64)
                    tris.append(p.reshape(-1, stride)[:, voff].reshape(-1, 3))
                else:
                    if tag == "polylist":
                        counts = np.array((prim.findtext(ns + "vcount") or "").split(), dtype=np.int64)
                        p = np.array((prim.findtext(ns + "p") or "").split(), dtype=np.int64).reshape(-1, stride)[:, voff]
                        polys, k = [], 0
                        for c in counts:
                            polys.append(p[k:k + c])
                            k += c
                    else:
                        polys = [np.array((pe.text or "").split(), dtype=np.int64).reshape(-1, stride)[:, voff]
                                 for pe in prim.findall(ns + "p")]
                    t = [tri for poly in polys for tri in _fan(list(poly))]
                    if t:
                        tris.append(np.array(t, dtype=np.int64))
            if pos is not None and tris:
                out = (pos, np.concatenate(tris))
        cache[gid] = out
        return out

    def local(node):
        M = np.eye(4)
        for el in node:
            tag = el.tag[len(ns):]
            v = floats(el) if el.text else None
            if tag == "matrix":
                T = v.reshape(4, 4)
            elif tag == "translate":
                T = np.eye(4)
                T[:3, 3] = v
            elif tag == "scale":
                T = np.diag([*v, 1.0])
            elif tag == "rotate":
                x, y, z, ang = v
                axis = np.array([x, y, z]) / (np.linalg.norm([x, y, z]) or 1)
                a = math.radians(ang)
                K = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
                T = np.eye(4)
                T[:3, :3] = np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K
            else:
                continue
            M = M @ T
        return M

    Vs, Fs, parts, names = [], [], [], []
    n = [0]

    def walk(node, M, pidx, depth=0):
        if depth > 64:
            return
        M = M @ local(node)
        for ig in node.findall(ns + "instance_geometry"):
            P, F = geometry(ig.get("url", "").lstrip("#"))
            if len(F):
                W = np.c_[P, np.ones(len(P))] @ M.T
                Vs.append(W[:, :3])
                Fs.append(F + n[0])
                parts.append(np.full(len(F), pidx))
                n[0] += len(P)
        for inn in node.findall(ns + "instance_node"):
            ref = lib_nodes.get(inn.get("url", "").lstrip("#"))
            if ref is not None:
                walk(ref, M, pidx, depth + 1)
        for ch in node.findall(ns + "node"):
            walk(ch, M, pidx, depth + 1)

    url = root.find(q("scene", "instance_visual_scene"))
    scenes = {s.get("id"): s for s in root.iter(ns + "visual_scene")}
    scene = scenes.get(url.get("url", "").lstrip("#")) if url is not None else next(iter(scenes.values()), None)
    if scene is None:
        raise ModelProblem("no scene in the file")
    for top in scene.findall(ns + "node"):
        names.append(top.get("name") or top.get("id") or f"Part {len(names) + 1}")
        walk(top, np.eye(4), len(names) - 1)
    if not Fs:
        raise ModelProblem("no faces in the file")
    V = np.concatenate(Vs) * (units_to_m or meter)
    if up == "Y_UP":
        V = np.column_stack([V[:, 0], -V[:, 2], V[:, 1]])
    elif up == "X_UP":
        V = np.column_stack([-V[:, 1], V[:, 2], V[:, 0]])  # not written by SketchUp or Revit; kept for completeness
    return Mesh(V, np.concatenate(Fs), np.concatenate(parts), names, units="m")


# Google Earth KMZ: a COLLADA model plus where it stands (longitude, latitude, heading). SketchUp writes this when
# the model has its location set, so the model places itself.
def read_kmz(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    kml_name = next((n for n in z.namelist() if n.lower().endswith(".kml")), None)
    if kml_name is None:
        raise ModelProblem("no .kml inside the .kmz")
    root = ET.fromstring(z.read(kml_name))
    ns = root.tag[:root.tag.index("}") + 1] if root.tag.startswith("{") else ""
    meshes = []
    for model in root.iter(ns + "Model"):
        loc = model.find(ns + "Location")
        href = model.findtext(f"{ns}Link/{ns}href") or ""
        if loc is None or not href:
            continue
        lon, lat = float(loc.findtext(ns + "longitude")), float(loc.findtext(ns + "latitude"))
        heading = float(model.findtext(f"{ns}Orientation/{ns}heading") or 0)
        sc = model.find(ns + "Scale")
        s = np.array([float(sc.findtext(ns + a) or 1) for a in ("x", "y", "z")]) if sc is not None else np.ones(3)
        path = str(Path(kml_name).parent / href).replace("\\", "/").lstrip("./") if not href.startswith("/") else href
        names = {n.lower(): n for n in z.namelist()}
        member = names.get(path.lower()) or names.get(href.lower())
        if member is None:
            raise ModelProblem(f"the .kmz names {href} but doesn't hold it")
        m = read_dae(z.read(member))
        V = m.V * s
        h = math.radians(heading)  # clockwise from north
        x = V[:, 0] * math.cos(h) + V[:, 1] * math.sin(h)
        y = -V[:, 0] * math.sin(h) + V[:, 1] * math.cos(h)
        # metres east and north to degrees, with the GRS80 ellipsoid's radii of curvature at this latitude
        a, e2 = 6_378_137.0, 0.00669438002290
        s2 = math.sin(math.radians(lat)) ** 2
        M = a * (1 - e2) / (1 - e2 * s2) ** 1.5
        N = a / math.sqrt(1 - e2 * s2)
        lats = lat + np.degrees(y / M)
        lons = lon + np.degrees(x / (N * math.cos(math.radians(lat))))
        e, n_ = geo.to_bng(lons, lats)
        m.V = np.column_stack([e, n_, V[:, 2]])
        m.georef, m.z_mode = True, "relative"
        meshes.append(m)
    if not meshes:
        raise ModelProblem("no placed model in the .kmz. In SketchUp, set the model's location before exporting")
    return _concat(meshes)


def _concat(meshes):
    V, F, part, names, n = [], [], [], [], 0
    for m in meshes:
        V.append(m.V)
        F.append(m.F + n)
        part.append(m.part + len(names))
        names += m.names
        n += len(m.V)
    first = meshes[0]
    return Mesh(np.concatenate(V), np.concatenate(F), np.concatenate(part), names, first.units, first.georef,
                first.z_mode)


def read_ifc(data):
    try:
        import ifcopenshell
        import ifcopenshell.geom
    except ImportError:
        raise ModelProblem("IFC needs the ifcopenshell package. Install it once with: "
                           "python -m pip install ifcopenshell") from None
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "model.ifc"
        p.write_bytes(data)
        f = ifcopenshell.open(str(p))
        settings = ifcopenshell.geom.settings()
        try:
            settings.set("use-world-coords", True)
        except Exception:
            settings.set(settings.USE_WORLD_COORDS, True)
        it = ifcopenshell.geom.iterator(settings, f)
        V, F, part, names, n = [], [], [], [], 0
        by_name = {}
        if it.initialize():
            while True:
                sh = it.get()
                el = f.by_id(sh.id)
                if el.is_a() not in SKIP_IFC and not any(el.is_a(t) for t in SKIP_IFC):
                    verts = np.array(sh.geometry.verts, dtype=float).reshape(-1, 3)
                    faces = np.array(sh.geometry.faces, dtype=np.int64).reshape(-1, 3)
                    if len(faces):
                        label = el.is_a()[3:]
                        pidx = by_name.setdefault(label, len(by_name))
                        V.append(verts)
                        F.append(faces + n)
                        part.append(np.full(len(faces), pidx))
                        n += len(verts)
                if not it.next():
                    break
        names = list(by_name)
        if not F:
            raise ModelProblem("no building elements with geometry")
        V = np.concatenate(V)
        m = Mesh(V, np.concatenate(F), np.concatenate(part), names, units="m")
        conv = f.by_type("IfcMapConversion") if f.schema != "IFC2X3" else []
        if conv:
            c = conv[0]
            xa, xo = float(c.XAxisAbscissa or 1.0), float(c.XAxisOrdinate or 0.0)
            norm = math.hypot(xa, xo) or 1.0
            ca, sa, s = xa / norm, xo / norm, float(c.Scale or 1.0)
            x, y = m.V[:, 0], m.V[:, 1]
            m.V = np.column_stack([float(c.Eastings) + s * (ca * x - sa * y),
                                   float(c.Northings) + s * (sa * x + ca * y),
                                   m.V[:, 2] + float(c.OrthogonalHeight or 0.0)])
            m.georef, m.z_mode = True, "aod"
        return m


# ---------------------------------------------------------------- placing

@dataclass
class Placed:
    rec: dict           # the Appraisal's record: id, name, role...
    V: np.ndarray       # BNG metres; z above the ground where the model stands
    F: np.ndarray
    footprint: object   # plan outline of everything above the ground
    anchor: tuple       # where it stands: the middle of its extent

    @cached_property
    def faces(self):
        """merge_faces(): (rings, piece, top z), made when a 3D View first needs them."""
        return merge_faces(self.V, self.F, components(self.V, self.F))



def place(mesh, params):
    """Vertices in BNG from a two-point (similarity) transform [a, b, d, e, xoff, yoff]; heights scaled alike."""
    a, b, d, e, xo, yo = params
    s = math.hypot(a, d)
    V = mesh.V
    return np.column_stack([a * V[:, 0] + b * V[:, 1] + xo, d * V[:, 0] + e * V[:, 1] + yo, V[:, 2] * s])


def plan_drawing(mesh, name):
    """The model seen from above, one outline per connected piece, for picking the two alignment points."""
    comp = components(mesh.V, mesh.F)
    T = mesh.triangles[:, :, :2]
    polys = shapely.polygons(np.concatenate([T, T[:, :1]], axis=1))
    items = []
    for c in np.unique(comp):
        sel = polys[comp == c]
        u = shapely.union_all(shapely.buffer(sel[shapely.area(sel) > 0], 1e-6 * _span(mesh)))
        for p in (u.geoms if hasattr(u, "geoms") else [u]):
            if p.geom_type == "Polygon" and not p.is_empty:
                items.append(Item("Model", p.simplify(1e-4 * _span(mesh)), "area"))
    return Drawing(name, items, units=mesh.units)


def _span(mesh):
    return float(np.ptp(mesh.V[:, :2], axis=0).max()) or 1.0


def components(V, F, snap=0.002):
    """Connected pieces (triangles sharing a corner), so each building gets its own outline."""
    key = np.round(V / snap).astype(np.int64)
    _, vid = np.unique(key, axis=0, return_inverse=True)
    vid = vid.reshape(-1)
    parent = np.arange(vid.max() + 1)

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b, c in vid[F]:
        ra, rb, rc = find(a), find(b), find(c)
        parent[rb] = ra
        parent[find(rc)] = ra
    roots = np.array([find(i) for i in range(len(parent))])
    return roots[vid[F[:, 0]]]


# ---------------------------------------------------------------- clean faces for drawing

def merge_faces(V, F, comp, tol_n=0.004, tol_d=0.02):
    """Coplanar neighbouring triangles merged into polygons (with holes), each returned as (rings, piece, z_top).

    Two-sided faces (a front and a back triangle) merge into one face; the renderer lights the side you see."""
    P = V[F]
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True)
    flip = (n[:, 2] < -1e-9) | ((np.abs(n[:, 2]) <= 1e-9) & ((n[:, 1] < -1e-9) | ((np.abs(n[:, 1]) <= 1e-9) & (n[:, 0] < 0))))
    n[flip] *= -1
    d = np.einsum("ij,ij->i", n, P[:, 0])
    keys = np.column_stack([comp, np.round(n / tol_n), np.round(d / tol_d)]).astype(np.int64)
    _, grp = np.unique(keys, axis=0, return_inverse=True)
    grp = grp.reshape(-1)
    out = []
    order = np.argsort(grp, kind="stable")
    bounds = np.flatnonzero(np.diff(grp[order])) + 1
    for idx in np.split(order, bounds):
        nn = n[idx].mean(axis=0)
        nn /= np.linalg.norm(nn)
        dd = float(d[idx].mean())
        u = np.cross(nn, [0.0, 0.0, 1.0])
        if np.linalg.norm(u) < 1e-6:
            u = np.array([1.0, 0.0, 0.0])
        u /= np.linalg.norm(u)
        v = np.cross(nn, u)
        T = P[idx]
        if len(idx) == 1:  # a lone triangle (curved surfaces are mostly these): no merging to do
            out.append(([T[0]], int(comp[idx[0]]), float(T[0, :, 2].max())))
            continue
        uv = np.stack([T @ u, T @ v], axis=-1)
        polys = shapely.polygons(np.concatenate([uv, uv[:, :1]], axis=1))
        polys = polys[shapely.area(polys) > 1e-10]
        if not len(polys):
            continue
        if len(polys) == 1:
            merged = polys[0]
        else:
            merged = shapely.union_all(shapely.buffer(polys, 1e-5, join_style="mitre")).buffer(-1e-5, join_style="mitre")
        for poly in (merged.geoms if hasattr(merged, "geoms") else [merged]):
            if poly.geom_type != "Polygon" or poly.area < 1e-8:
                continue
            poly = poly.simplify(0.002)
            rings = []
            for r in (poly.exterior, *poly.interiors):
                c = np.asarray(r.coords)[:-1]
                if len(c) >= 3:
                    rings.append(np.outer(c[:, 0], u) + np.outer(c[:, 1], v) + nn * dd)
            if rings:
                out.append((rings, int(comp[idx[0]]), float(T[:, :, 2].max())))
    return out


def footprint(V, F, min_height=0.3):
    """Plan outline of everything standing higher than min_height above z = 0 (the model's ground)."""
    T = V[F]
    keep = T[:, :, 2].max(axis=1) > min_height
    if not keep.any():
        return shapely.Polygon()
    t = T[keep][:, :, :2]
    polys = shapely.polygons(np.concatenate([t, t[:, :1]], axis=1))
    polys = polys[shapely.area(polys) > 1e-6]
    if not len(polys):
        # walls seen edge-on from above: their footprint is the strip they stand on
        segs = shapely.linestrings(t)
        return shapely.union_all(shapely.buffer(segs, 0.15))
    return shapely.union_all(shapely.buffer(polys, 0.02, join_style="mitre")).buffer(-0.02, join_style="mitre")
