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


@pytest.fixture(autouse=True)
def no_accounts(tmp_path_factory, monkeypatch):
    """Tests never see or change the accounts on this PC: each starts with none."""
    from site_analysis import auth
    monkeypatch.setattr(auth, "USERS_FILE", tmp_path_factory.mktemp("accounts") / "users.json")
    auth.reset()
    yield
    auth.reset()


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
    add_ground(a)
    a.jurisdiction = "Scotland"
    a.save()
    return a


def add_ground(a):
    """Made-up ground levels rising 3 m per 100 m to the east, over 1 km round the Site."""
    import numpy as np
    from site_analysis import terrain
    c = SITE.centroid
    y, x = np.mgrid[0:200, 0:200] * 5.0
    dem = terrain.DEM(c.x - 500, c.y - 500, 5.0, 20 + 0.03 * x, "import", "Test levels (made up)", "")
    a.store_dataset("terrain-import", "terrain-test.npz", dem.to_bytes(), source="import", credit=dem.credit,
                    original="test.asc", cell=5.0)


def wind_csv(years=2, seed=7):
    """Hourly readings with a south-westerly prevailing wind, as a generic CSV (time, direction, speed in m/s)."""
    import numpy as np
    from datetime import datetime, timedelta
    rng = np.random.RandomState(seed)
    n = years * 365 * 24
    start = datetime(2024, 1, 1)
    prevailing = rng.rand(n) < 0.45
    direction = np.where(prevailing, rng.normal(225, 25, n), rng.uniform(0, 360, n)) % 360
    speed = np.abs(rng.normal(5, 3, n))
    rows = [f"{(start + timedelta(hours=i)):%Y-%m-%d %H:%M},{direction[i]:.0f},{speed[i]:.1f}" for i in range(n)]
    return "time,wind_direction_deg,wind_speed_ms\n" + "\n".join(rows) + "\n"


@pytest.fixture
def appr_wind(appr):
    appr.import_wind(wind_csv(), "station.csv")
    return appr
