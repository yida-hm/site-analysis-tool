"""A Charleston Appraisal built from the small fixture, with every dataset the Diagrams use, so tests never
touch the network. The fixture is OpenStreetMap around the school (ODbL); the bus route and NaPTAN stops
added here are made up for the test, along the real General Booth Road."""
import json
import pathlib

import pytest
from shapely.geometry import Polygon

from site_analysis import appraisal, geo

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
FIXTURE = FIXTURES / "charleston_small.json"
SITE = Polygon([(264730, 844430), (264900, 844430), (264900, 844600), (264730, 844600)])

NAPTAN_HEADER = "ATCOCode,CommonName,Street,Indicator,Easting,Northing,StopType,Status"


def raw_fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def with_bus_route(raw, ref="3", name="Bus 3: Inverness Bus Station → Culloden"):
    """Adds a bus route relation along General Booth Road, shaped as Overpass returns it."""
    road = next(e for e in raw["elements"] if e.get("tags", {}).get("name") == "General Booth Road")
    raw["elements"].append({"type": "relation", "id": 900001,
                            "tags": {"type": "route", "route": "bus", "ref": ref, "name": name},
                            "members": [{"type": "way", "ref": road["id"], "role": "",
                                         "geometry": road["geometry"]}]})
    return raw


def naptan_csv(raw):
    road = next(e for e in raw["elements"] if e.get("tags", {}).get("name") == "General Booth Road")
    mid = road["geometry"][len(road["geometry"]) // 2]
    e, n = geo.to_bng(mid["lon"], mid["lat"])
    rows = [f"6700000001,Charleston Academy,General Booth Road,opp,{e + 8:.1f},{n:.1f},BCT,active",
            f"6700000002,Charleston Academy,General Booth Road,adj,{e - 8:.1f},{n + 20:.1f},BCT,active",
            f"6700000003,Old Stop,General Booth Road,,{e:.1f},{n - 60:.1f},BCT,inactive"]
    return NAPTAN_HEADER + "\n" + "\n".join(rows) + "\n"


@pytest.fixture
def appr(tmp_path):
    a = appraisal.Appraisal.create(tmp_path / "Charleston", name="Charleston Academy")
    a.set_site(SITE, source="drawn")
    a.set_study_distance(250)
    raw = raw_fixture()
    a.store_snapshot("study", raw, endpoint="fixture")
    a.store_snapshot("location", raw, endpoint="fixture")
    moving = with_bus_route(raw_fixture())
    a.store_snapshot("movement", moving, endpoint="fixture")
    a.store_dataset("naptan", "naptan-2026-11-27.csv", naptan_csv(moving), retrieved="2026-11-27",
                    areas=["670"], credit="NaPTAN, Department for Transport (OGL)")
    a.jurisdiction = "Scotland"
    a.save()
    return a
