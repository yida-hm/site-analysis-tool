"""Site boundaries: drawn or imported, always held in British National Grid."""
import json

import ezdxf
import pytest
from shapely.geometry import Polygon

from site_analysis import geo, site

SQUARE_BNG = [(264700, 844400), (264900, 844400), (264900, 844600), (264700, 844600)]


def wgs84_ring():
    return [list(geo.from_bng(e, n)) for e, n in SQUARE_BNG + [SQUARE_BNG[0]]]


def test_geojson_in_wgs84_is_converted_to_bng():
    data = {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [wgs84_ring()]}}
    poly = site.load_boundary(json.dumps(data).encode(), "site.geojson")
    assert poly.area == pytest.approx(40000, rel=1e-4)
    assert geo.in_gb(*poly.centroid.coords[0])


def test_geojson_already_in_bng_is_kept():
    data = {"type": "Polygon", "coordinates": [[list(p) for p in SQUARE_BNG + [SQUARE_BNG[0]]]]}
    poly = site.load_boundary(json.dumps(data).encode(), "site.json")
    assert poly.equals(Polygon(SQUARE_BNG))


def test_kml_from_google_earth():
    coords = " ".join(f"{lon},{lat},0" for lon, lat in wgs84_ring())
    kml = (f'<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><Polygon>'
           f'<outerBoundaryIs><LinearRing><coordinates>{coords}</coordinates></LinearRing></outerBoundaryIs>'
           f'</Polygon></Placemark></kml>')
    poly = site.load_boundary(kml.encode(), "site.kml")
    assert poly.area == pytest.approx(40000, rel=1e-4)


def _dxf_bytes(tmp_path, points, layer="RED LINE", extra=None):
    doc = ezdxf.new()
    msp = doc.modelspace()
    if extra:
        msp.add_lwpolyline(extra, close=True, dxfattribs={"layer": "CONTEXT"})
    msp.add_lwpolyline(points, close=True, dxfattribs={"layer": layer})
    path = tmp_path / "site.dxf"
    doc.saveas(path)
    return path.read_bytes()


def test_dxf_red_line_in_bng(tmp_path):
    bigger = [(264000, 844000), (266000, 844000), (266000, 846000), (264000, 846000)]
    poly = site.load_boundary(_dxf_bytes(tmp_path, SQUARE_BNG, extra=bigger), "site.dxf")
    assert poly.equals(Polygon(SQUARE_BNG)), "the red-line layer wins over a larger polyline"


def test_dxf_on_a_local_grid_needs_alignment(tmp_path):
    local = [(0, 0), (200, 0), (200, 200), (0, 200)]
    with pytest.raises(site.NeedsAlignment):
        site.load_boundary(_dxf_bytes(tmp_path, local), "site.dxf")


def test_unsupported_format_is_rejected():
    with pytest.raises(site.ImportProblem):
        site.load_boundary(b"PK..", "site.dwg")


def test_study_area_is_a_buffer_of_the_site():
    s = site.Site(boundary=Polygon(SQUARE_BNG), name="Test", source="drawn")
    area = s.study_area(500)
    assert area.contains(s.boundary)
    assert area.exterior.distance(s.boundary) == pytest.approx(500, abs=1)
