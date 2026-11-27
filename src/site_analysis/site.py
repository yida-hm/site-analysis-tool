"""The Site: the land under study, defined by a red-line boundary that is drawn or imported."""
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import ezdxf
from shapely.geometry import MultiPolygon, Polygon, shape

from . import geo

RED_LINE_LAYER = re.compile(r"red|site|boundary|application", re.I)
MIN_AREA_M2, MAX_AREA_M2 = 10.0, 25e6


class ImportProblem(ValueError):
    """A boundary file could not be used. The message is written for the architect."""


class NeedsAlignment(ImportProblem):
    """The drawing is not in British National Grid, so it must be aligned with two known points."""

    def __init__(self, polygon):
        super().__init__("This drawing isn't in British National Grid coordinates. "
                         "Align it with two known points, or export the red line from a georeferenced model.")
        self.polygon = polygon


@dataclass
class Site:
    boundary: Polygon  # British National Grid
    name: str = ""
    source: str = "drawn"

    def study_area(self, distance_m):
        return self.boundary.buffer(distance_m, quad_segs=32)


def from_wgs84(coords):
    """A boundary drawn on the map, as [lon, lat] pairs."""
    return _validated(Polygon([geo.to_bng(lon, lat) for lon, lat in coords]))


def load_boundary(data: bytes, filename: str) -> Polygon:
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext in ("geojson", "json"):
        poly = _from_geojson(data)
    elif ext == "kml":
        poly = _from_kml(data)
    elif ext == "dxf":
        poly = _from_dxf(data)
    else:
        raise ImportProblem(f"Can't read .{ext} files. Use DXF (from CAD), KML (Google Earth) or GeoJSON.")
    return _validated(poly)


def _largest(geom):
    if isinstance(geom, MultiPolygon):
        return max(geom.geoms, key=lambda g: g.area)
    return geom


def _from_geojson(data):
    try:
        obj = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ImportProblem("This isn't valid GeoJSON.") from exc
    geoms = []
    if obj.get("type") == "FeatureCollection":
        geoms = [f.get("geometry") for f in obj.get("features", [])]
    elif obj.get("type") == "Feature":
        geoms = [obj.get("geometry")]
    else:
        geoms = [obj]
    polys = [_largest(shape(g)) for g in geoms if g and g.get("type") in ("Polygon", "MultiPolygon")]
    if not polys:
        raise ImportProblem("The GeoJSON has no polygon to use as the red line.")
    poly = max(polys, key=lambda p: p.area)
    x, y = poly.exterior.coords[0][:2]
    if abs(x) <= 180 and abs(y) <= 90:
        return geo.geom_to_bng(Polygon([c[:2] for c in poly.exterior.coords]))
    if not geo.in_gb(x, y):
        raise NeedsAlignment(poly)
    return poly


def _from_kml(data):
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ImportProblem("This isn't valid KML.") from exc
    node = root.find(".//{*}Polygon/{*}outerBoundaryIs/{*}LinearRing/{*}coordinates")
    if node is None or not (node.text or "").strip():
        raise ImportProblem("The KML has no polygon to use as the red line.")
    pts = [tuple(float(v) for v in tok.split(",")[:2]) for tok in node.text.split()]
    return geo.geom_to_bng(Polygon(pts))


def _closed_polylines(msp):
    for e in msp.query("LWPOLYLINE POLYLINE"):
        if e.dxftype() == "LWPOLYLINE":
            pts = [(p[0], p[1]) for p in e.get_points("xy")]
            closed = e.closed
        else:
            pts = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
            closed = e.is_closed
        if len(pts) >= 3 and (closed or pts[0] == pts[-1]):
            yield e.dxf.layer, Polygon(pts)


def _from_dxf(data):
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
    candidates = list(_closed_polylines(doc.modelspace()))
    if not candidates:
        raise ImportProblem("The DXF has no closed polyline to use as the red line.")
    preferred = [p for layer, p in candidates if RED_LINE_LAYER.search(layer or "")]
    poly = max(preferred or [p for _, p in candidates], key=lambda p: p.area)
    if not geo.in_gb(*poly.centroid.coords[0]):
        raise NeedsAlignment(poly)
    return poly


def _validated(poly):
    if not poly.is_valid:
        poly = _largest(poly.buffer(0))
    if not MIN_AREA_M2 <= poly.area <= MAX_AREA_M2:
        raise ImportProblem(f"The red line encloses {poly.area:,.0f} m², which doesn't look like a site.")
    return poly
