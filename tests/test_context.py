"""Context from OpenStreetMap: parsed into BNG layers, snapshotted with a retrieval date."""
import json
import pathlib

import pytest

from site_analysis import context

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "charleston_small.json"


@pytest.fixture(scope="module")
def layers():
    return context.parse(json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_parse_builds_layers_in_bng(layers):
    assert len(layers.buildings) == 293
    assert all(b.is_valid and b.area > 0 for b in layers.buildings)
    x, y = layers.buildings[0].centroid.coords[0]
    assert 260000 < x < 270000 and 840000 < y < 850000


def test_roads_keep_their_class(layers):
    classes = {cls for cls, _ in layers.roads}
    assert "residential" in classes
    assert not classes & {"footway", "path", "steps"}, "paths are their own layer"


def test_sidewalks_are_not_drawn_as_paths(layers):
    assert layers.paths, "fixture has footpaths"


def test_assemble_rings_joins_split_multipolygon_members():
    a = [(0, 0), (1, 0), (1, 1)]
    b = [(0, 1), (1, 1)]          # reversed piece
    c = [(0, 1), (0, 0)]
    rings = context.assemble_rings([a, b, c])
    assert len(rings) == 1 and rings[0][0] == rings[0][-1] and len(rings[0]) == 5


def test_buildings_mapped_as_multipolygons_are_kept():
    # Large buildings with courtyards (Charleston Academy is one) are relations, not ways.
    def way(coords):
        return {"type": "way", "geometry": [{"lon": x, "lat": y} for x, y in coords]}
    lon0, lat0, d = -4.2558, 57.4707, 0.001
    outer = way([(lon0, lat0), (lon0 + 2 * d, lat0), (lon0 + 2 * d, lat0 + d), (lon0, lat0 + d), (lon0, lat0)])
    inner = way([(lon0 + .5 * d, lat0 + .25 * d), (lon0 + d, lat0 + .25 * d), (lon0 + d, lat0 + .75 * d),
                 (lon0 + .5 * d, lat0 + .75 * d), (lon0 + .5 * d, lat0 + .25 * d)])
    rel = {"type": "relation", "id": 1, "tags": {"type": "multipolygon", "building": "school"},
           "members": [dict(outer, role="outer", ref=1), dict(inner, role="inner", ref=2)]}
    L = context.parse({"elements": [rel]})
    assert len(L.buildings) == 1
    b = L.buildings[0]
    assert len(b.interiors) == 1, "the courtyard stays open"
    assert 0.7 < b.area / b.convex_hull.area < 0.9


def test_queries_fetch_relations_for_area_features():
    q = context.study_query((57.46, -4.27, 57.48, -4.24))
    assert "wr[building]" in q


def test_snapshot_records_source_and_date():
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    snap = context.Snapshot.from_overpass(raw, profile="study", endpoint="test")
    assert snap.retrieved == "2026-11-27"
    assert "OpenStreetMap" in snap.credit


def test_queries_ask_for_what_each_profile_needs():
    q = context.study_query((57.46, -4.27, 57.48, -4.24))
    assert "building" in q and "bus_stop" in q
    q = context.location_query((57.4, -4.4, 57.5, -4.1))
    assert "place" in q and "building" not in q
