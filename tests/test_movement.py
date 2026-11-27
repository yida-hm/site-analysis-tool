"""Movement: the walking network, Isochrones on it, NaPTAN stops and the three Movement Diagrams."""
import math

import pytest
from shapely.geometry import Point, box

from conftest import NAPTAN_HEADER, SITE, raw_fixture
from site_analysis import context, isochrones, transport
from site_analysis.diagrams import movement


def test_walkable_excludes_motorways_and_private_ways():
    assert context.walkable({"highway": "footway"})
    assert context.walkable({"highway": "residential"})
    assert not context.walkable({"highway": "motorway"})
    assert not context.walkable({"highway": "service", "access": "private"})
    assert context.walkable({"highway": "service", "access": "private", "foot": "yes"})


def test_movement_parse_keeps_the_network_and_paths():
    m = context.parse_movement(raw_fixture())
    assert len(m.graph_ways) > 50
    nodes, coords, tags = m.graph_ways[0]
    assert len(nodes) == len(coords) and 200_000 < coords[0][0] < 300_000  # projected to BNG
    assert {k for k, _, _ in m.paths} <= {"footpath", "cycle"} and m.paths
    assert all(t.get("footway") not in ("sidewalk", "crossing") for _, _, t in m.paths)


def test_isochrones_are_nested_and_measured_on_the_network():
    m = context.parse_movement(raw_fixture())
    bands = isochrones.compute(SITE, m)
    assert set(bands) == set(isochrones.BANDS)
    assert bands[5].area < bands[10].area <= bands[20].area
    assert bands[10].buffer(1).contains(bands[5])
    assert bands[5].contains(SITE.centroid)
    # Never a circle: the 5 minute band is much less than a 400 m circle round the Site
    circle = SITE.buffer(5 * isochrones.WALK_M_PER_MIN)
    assert bands[5].area < 0.8 * circle.area


def test_isochrones_never_cross_water():
    m = context.parse_movement(raw_fixture())
    pond = box(264950, 844450, 265050, 844550)
    bands = isochrones.compute(SITE, m, water=[pond])
    assert bands[10].intersection(pond).area < 1


def test_a_site_far_from_any_path_is_explained():
    m = context.parse_movement(raw_fixture())
    with pytest.raises(isochrones.NoNetwork, match="80 m"):
        isochrones.compute(box(250000, 850000, 250100, 850100), m)


def test_naptan_keeps_active_stops_inside_the_area():
    csv = NAPTAN_HEADER + "\n" + "\n".join([
        "1,Charleston Academy,General Booth Rd,opp,264800,844500,BCT,active",
        "2,Old Stop,General Booth Rd,,264800,844510,BCT,inactive",
        "3,Inverness,,,266500,845300,RLY,active",
        "4,Faraway,,,300000,900000,BCT,active",
    ])
    stops = transport.parse(csv, within=box(260000, 840000, 270000, 850000))
    assert [(s.name, s.kind) for s in stops] == [("Charleston Academy", "bus"), ("Inverness", "rail")]


def test_naptan_area_codes_come_from_osm_stops():
    stops = [("A", "", "670000123", Point(0, 0)), ("B", "", "670000456", Point(0, 0)), ("C", "", "", Point(0, 0)),
             ("D", "", "639000001", Point(0, 0))]
    assert transport.area_codes(stops) == ["670", "639"]


def test_route_names_are_tidied_for_the_key():
    assert movement._route_name({"name": "Bus 26A: Inverness Bus Station → Cromarty"}) == \
        "Inverness Bus Station – Cromarty"
    assert movement._route_name({"name": "Inverness => Wick"}) == "Inverness – Wick"
    assert movement._route_name({"name": "", "frm": "Hilton", "to": "Culloden"}) == "Hilton – Culloden"


def test_appraisal_prefers_naptan_stops(appr):
    stops, credit = appr.stops()
    assert credit.startswith("NaPTAN") and "27 Nov 2026" in credit
    assert [s.name for s in stops] == ["Charleston Academy", "Charleston Academy"]  # inactive one dropped


def test_public_transport_labels_stops_with_their_routes(appr):
    d = movement.PublicTransport().build(appr, frame="full")
    assert "Charleston Academy · 3" in d.svg
    assert d.svg.count("Charleston Academy · 3") == 2  # the pair either side of the road, labelled once
    assert "Inverness Bus Station – Culloden" in d.svg
    assert "NaPTAN, Department for Transport (OGL)" in d.svg
    assert d.themes == {"pt", "ped"}


def test_isochrone_diagram_spotlights_the_twenty_minute_band(appr):
    d = movement.Isochrones().build(appr, frame="full")
    assert "20 min walk" in d.svg and "walking at 4.8 km/h" in d.svg
    assert d.themes == {"ped"}


def test_footpaths_diagram_draws_paths_in_the_pedestrian_hue(appr):
    d = movement.Footpaths().build(appr, frame="half")
    assert 'id="Footpaths"' in d.svg and movement.PED in d.svg
    assert "Paths and cycle routes from OpenStreetMap" in d.svg


def test_band_labels_are_spread_apart():
    centre = Point(0, 0)
    bands = {m: Point(0, 0).buffer(m * 100) for m in (5, 10, 20)}
    pts = isochrones.label_points(bands, centre, box(-1, -1, -1, -1), box(-5000, -5000, 5000, 5000), min_gap=300)
    assert len(pts) == 3
    ps = list(pts.values())
    assert min(math.dist(a.coords[0], b.coords[0]) for i, a in enumerate(ps) for b in ps[i + 1:]) >= 300
