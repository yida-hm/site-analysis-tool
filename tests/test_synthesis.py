"""Surveys, two-point alignment, MasterMap, Annotations and the synthesis Diagrams."""
import math

import ezdxf
import pytest
from shapely.affinity import affine_transform
from shapely.geometry import Point

from conftest import SITE
from site_analysis import diagrams, geo, surveys
from site_analysis.appraisal import NotReady

# A local survey grid: the Site's corner is at (1000, 1000), turned 30 degrees from grid north
TURN = math.radians(30)
ORIGIN = (264730.0, 844430.0)


def to_world(x, y):
    dx, dy = x - 1000, y - 1000
    return (ORIGIN[0] + dx * math.cos(TURN) - dy * math.sin(TURN), ORIGIN[1] + dx * math.sin(TURN) + dy * math.cos(TURN))


def local_dxf(tmp_path, mm=False):
    k = 1000 if mm else 1
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4 if mm else 6
    msp = doc.modelspace()
    msp.add_lwpolyline([(1000 * k, 1000 * k), (1170 * k, 1000 * k), (1170 * k, 1170 * k), (1000 * k, 1170 * k)],
                       close=True, dxfattribs={"layer": "BOUNDARY"})
    msp.add_lwpolyline([(1050 * k, 1050 * k), (1090 * k, 1050 * k), (1090 * k, 1080 * k), (1050 * k, 1080 * k)],
                       close=True, dxfattribs={"layer": "BUILDING OUTLINE"})
    msp.add_circle((1120 * k, 1120 * k), 6 * k, dxfattribs={"layer": "TREES - CANOPY"})
    for i, (x, y) in enumerate([(1010, 1010), (1160, 1010), (1160, 1160), (1010, 1160), (1085, 1085), (1100, 1020)]):
        msp.add_point((x * k, y * k, (20 + i) * k), dxfattribs={"layer": "LEVELS"})
    msp.add_text("24.75", dxfattribs={"layer": "SPOT LEVEL TEXT", "insert": (1030 * k, 1140 * k)})
    msp.add_line((1000 * k, 1100 * k), (1170 * k, 1100 * k), dxfattribs={"layer": "GAS MAIN"})
    path = tmp_path / ("survey-mm.dxf" if mm else "survey.dxf")
    doc.saveas(path)
    return path.read_bytes()


def aligned(tmp_path):
    d = surveys.read(local_dxf(tmp_path), "survey.dxf")
    return d, surveys.two_point([(1000, 1000), (1170, 1170)], [to_world(1000, 1000), to_world(1170, 1170)])


def test_two_points_recover_a_turned_survey_grid():
    params = surveys.two_point([(1000, 1000), (1170, 1170)], [to_world(1000, 1000), to_world(1170, 1170)])
    assert math.hypot(params[0], params[2]) == pytest.approx(1.0)
    p = affine_transform(Point(1120, 1050), params)
    assert p.distance(Point(*to_world(1120, 1050))) < 0.01


def test_a_millimetre_drawing_snaps_to_a_thousandth():
    params = surveys.two_point([(1_000_000, 1_000_000), (1_170_000, 1_170_000)],
                               [to_world(1000, 1000), to_world(1170.5, 1170)])  # half a metre of picking error
    assert math.hypot(params[0], params[2]) == pytest.approx(0.001)


def test_dxf_survey_reads_every_kind_of_item(tmp_path):
    d = surveys.read(local_dxf(tmp_path), "survey.dxf")
    assert not d.in_bng()
    assert {"area", "circle", "point", "text", "line"} <= {it.kind for it in d.items}
    assert d.layers["LEVELS"] == 6


def test_placed_survey_carries_levels_and_canopies(tmp_path):
    d, params = aligned(tmp_path)
    fc = surveys.place(d, params)
    lv = surveys.levels(fc)
    assert len(lv) == 7 and 24.75 in lv[:, 2]  # six points with z, and the spot level text
    tree = next(f for f in fc["features"] if f["properties"]["kind"] == "circle")
    assert tree["properties"]["radius"] == pytest.approx(6)


def test_layer_suggestions_and_memory_per_surveyor(tmp_path):
    assert surveys.suggest("TREES - CANOPY") == "green"
    assert surveys.suggest("GAS MAIN") == "util"
    assert surveys.suggest("SPOT LEVEL TEXT") == "topo"
    assert surveys.suggest("Title block") == "hide"
    store = tmp_path / "maps.json"
    surveys.save_mapping("Acme Surveys", {"X-LAYER": "heritage"}, path=store)
    m = surveys.mapping_for(["X-LAYER", "GAS"], "acme surveys ", "topographic", path=store)
    assert m == {"X-LAYER": "heritage", "GAS": "util"}


def test_survey_levels_win_inside_the_site(appr, tmp_path):
    d, params = aligned(tmp_path)
    appr.add_survey(d, params, "topographic", "", "survey.dxf", b"x")
    dem = appr.terrain()
    c = SITE.centroid
    assert "levels inside the Site from survey.dxf" in dem.credit
    assert 19.5 < float(dem.sample(c.x, c.y)) < 26.5        # from the survey's 20 to 25 m levels
    far = float(dem.sample(c.x + 400, c.y))
    assert far == pytest.approx(20 + 0.03 * (400 + 500 - 2.5), abs=0.5)  # the made-up ground, untouched


GML = """<?xml version="1.0"?>
<osgb:FeatureCollection xmlns:osgb="http://www.ordnancesurvey.co.uk/xml/namespaces/osgb"
 xmlns:gml="http://www.opengis.net/gml">
 <osgb:topographicMember><osgb:TopographicArea fid="osgb1">
  <osgb:descriptiveGroup>Building</osgb:descriptiveGroup>
  <osgb:polygon><gml:Polygon><gml:outerBoundaryIs><gml:LinearRing>
   <gml:coordinates>{ring}</gml:coordinates>
  </gml:LinearRing></gml:outerBoundaryIs></gml:Polygon></osgb:polygon>
 </osgb:TopographicArea></osgb:topographicMember>
</osgb:FeatureCollection>"""


def test_mastermap_buildings_replace_osm_and_are_credited(appr):
    osm_before = appr.layers("study").buildings
    target = max((b for b in osm_before if SITE.contains(b.representative_point())), key=lambda b: b.area)
    ring = " ".join(f"{x:.2f},{y:.2f}" for x, y in target.envelope.exterior.coords)
    d = surveys.read(GML.format(ring=ring).encode(), "mastermap.gml")
    appr.add_survey(d, surveys.IDENTITY, "mastermap", "", "mastermap.gml", b"x")
    L = appr.layers("study")
    assert any(t.get("_source") == "mastermap" for t in L.building_tags)
    assert len(L.buildings) == len(L.building_tags)
    fg = diagrams.build(appr, "figure-ground", "full")
    assert "Contains OS data © Crown copyright" in fg.svg


def _ll(*pts):
    return [list(geo.from_bng(x, y)) for x, y in pts]


def test_annotations_follow_the_house_style(appr):
    c = SITE.centroid
    with pytest.raises(ValueError, match="Constraint or an Opportunity"):
        appr.add_annotation("zone", _ll((c.x, c.y), (c.x + 30, c.y), (c.x, c.y + 30)), "green")
    with pytest.raises(ValueError, match="Red is kept for the Site"):
        appr.add_annotation("arrow", _ll((c.x, c.y), (c.x + 30, c.y)), "site")
    kv = appr.add_annotation("keyview", _ll((c.x, c.y), (c.x + 30, c.y)), "green", text="From the park")
    assert kv["theme"] == "ink"
    dl = appr.add_annotation("desire", _ll((c.x, c.y), (c.x + 30, c.y + 10)), None)
    assert dl["theme"] == "ped"
    appr.remove_annotation(kv["id"])
    assert [a["tool"] for a in appr.annotations()] == ["desire"]


def test_constraints_and_opportunities_plan(appr):
    c = SITE.centroid
    appr.add_annotation("zone", _ll((c.x - 60, c.y - 60), (c.x - 20, c.y - 60), (c.x - 20, c.y - 20),
                                    (c.x - 60, c.y - 20)), "water", "constraint", "Flood risk")
    appr.add_annotation("zone", _ll((c.x + 20, c.y), (c.x + 60, c.y), (c.x + 60, c.y + 40)), "green", "opportunity",
                        "New green link")
    appr.add_annotation("marker", _ll((c.x, c.y)), None, text="Main entrance")
    d = diagrams.build(appr, "constraints-opportunities", "full")
    assert "url(#hatch-water)" in d.svg and "Opportunity: Landscape" in d.svg and "1  Main entrance" in d.svg
    assert d.themes == {"water", "green", "sun"}   # room for the sun path, not for wind
    assert "Sun path" in d.svg


def test_more_than_three_themes_is_refused_with_a_reason(appr):
    c = SITE.centroid
    for t in ("water", "green", "heritage", "veh"):
        appr.add_annotation("arrow", _ll((c.x, c.y), (c.x + 30, c.y)), t)
    with pytest.raises(NotReady, match="allows three plus the Site"):
        diagrams.build(appr, "constraints-opportunities", "full")


def test_constraints_and_survey_diagrams_use_mapped_layers(appr, tmp_path):
    d, params = aligned(tmp_path)
    appr.add_survey(d, params, "topographic", "", "survey.dxf", b"x")
    con = diagrams.build(appr, "constraints", "full")
    assert "Utilities (from Survey)" in con.svg and "Trees and root protection" in con.svg
    sv = diagrams.build(appr, "survey", "full")
    assert 'id="Survey_util"' in sv.svg and 'id="Survey_green"' in sv.svg
    assert "survey.dxf" in sv.svg


def test_server_aligns_a_local_survey_with_two_points(appr, tmp_path):
    import json
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from site_analysis import server
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    server.State.appr = appr
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        req = urllib.request.Request(base + "/api/survey/import", data=local_dxf(tmp_path),
                                     headers={"X-Site-Analysis": "1", "X-Filename": "survey.dxf",
                                              "X-Kind": "topographic", "X-Consultant": "Acme"})
        res = json.loads(urllib.request.urlopen(req, timeout=20).read())
        assert res["needs_alignment"] and "<svg" in res["svg"]
        world = [geo.from_bng(*to_world(1000.3, 999.8)), geo.from_bng(*to_world(1170, 1170))]
        body = json.dumps({"pending": res["pending"], "local": [[1000.4, 1000.2], [1169.7, 1170.1]],
                           "world": [list(w) for w in world]}).encode()
        req = urllib.request.Request(base + "/api/align", data=body,
                                     headers={"X-Site-Analysis": "1", "Content-Type": "application/json"})
        out = json.loads(urllib.request.urlopen(req, timeout=20).read())
        assert out["aligned"]["scale"] == 1.0 and abs(out["aligned"]["turn"] - 30) < 0.2  # snapped to corners
        assert [s["name"] for s in out["appraisal"]["surveys"]] == ["survey.dxf"]
    finally:
        httpd.shutdown()
        server.State.appr = None
