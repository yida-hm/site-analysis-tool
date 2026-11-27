"""Climate: sun position against a published reference, UK clock time, grid north, shadows, sun hours,
building heights and wind."""
import math
from datetime import date, datetime, timezone

import numpy as np
import pytest
from shapely.geometry import Point, box

from conftest import wind_csv
from site_analysis import diagrams, frames, heights, shadows, solar, wind
from site_analysis.diagrams import climate


def test_sun_position_matches_the_nrel_spa_reference():
    # NREL SPA paper (Reda & Andreas 2004) example: 17 Oct 2003 12:30:30 MST, Golden, Colorado
    sun = solar.position(datetime(2003, 10, 17, 19, 30, 30, tzinfo=timezone.utc), 39.742476, -105.1786)
    assert abs((90 - sun.elevation) - 50.11162) < 0.05
    assert abs(sun.azimuth - 194.34024) < 0.05


def test_uk_clock_time_follows_british_summer_time():
    assert solar.uk_clock_to_utc(date(2026, 6, 21), 12) == datetime(2026, 6, 21, 11, tzinfo=timezone.utc)
    assert solar.uk_clock_to_utc(date(2026, 12, 21), 12) == datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
    assert solar.clock_label(date(2026, 3, 21), 9) == "09:00 GMT"   # BST starts on 29 March 2026
    assert solar.clock_label(date(2026, 3, 30), 9) == "09:00 BST"
    assert solar.clock_label(date(2026, 10, 26), 9) == "09:00 GMT"  # and ends on 25 October


def test_grid_north_correction_has_the_right_sign():
    assert abs(solar.grid_convergence(-2.0, 55.0)) < 0.01       # on the central meridian
    assert 1.5 < solar.grid_convergence(-4.25, 57.47) < 2.3     # Inverness: true north lies east of grid north
    assert solar.grid_convergence(1.3, 52.6) < -1.5             # Norwich: west of grid north


def test_a_cube_casts_a_shadow_as_long_as_it_is_tall_at_45_degrees():
    sun = solar.SunPosition(azimuth=180.0, elevation=45.0)
    shade = shadows.cast([box(0, 0, 10, 10)], [10.0], sun, lon=-2.0, lat=55.0)
    assert shade.bounds == pytest.approx((0, 0, 10, 20), abs=0.05)
    assert shade.area == pytest.approx(200, rel=0.01)
    assert shadows.cast([box(0, 0, 10, 10)], [10.0], solar.SunPosition(180, -3), -2.0, 55.0) is None


def test_sun_hours_count_daylight_and_the_shade_of_a_building():
    day = date(2026, 3, 21)
    tall = box(0, 0, 20, 20)
    xs, ys, hours = shadows.sun_hours([tall], [30.0], (-40, -40, 60, 80), day, 57.47, -4.25, cell=4)
    rise, sset = solar.sunrise_sunset(day, 57.47, -4.25)
    daylight = (sset - rise).total_seconds() / 3600
    open_ground = hours[np.searchsorted(ys, -38), np.searchsorted(xs, -38)]
    behind = hours[np.searchsorted(ys, 30), np.searchsorted(xs, 10)]   # just north of the building
    roof = hours[np.searchsorted(ys, 10), np.searchsorted(xs, 10)]
    assert abs(open_ground - daylight) < 0.4
    assert behind < open_ground - 4
    assert np.isnan(roof)


def test_heights_prefer_the_architect_then_data_then_an_estimate():
    assert heights.height_for({"building": "house"}, override=11) == heights.Height(11.0, "set")
    assert heights.height_for({"building": "yes", "height": "14 m"}) == heights.Height(14.0, "osm_height")
    assert heights.height_for({"building": "yes", "building:levels": "3"}).metres == pytest.approx(10.5)
    h = heights.height_for({"building": "school"})
    assert h.estimated and h.metres == 9.0
    assert "1 Estimated" in heights.summary([h])


def test_a_height_set_by_the_architect_sticks(appr):
    tags = appr.layers("study").building_tags
    bid = tags[0]["_id"]
    appr.set_height(bid, 21.5)
    assert appr.heights()[0] == heights.Height(21.5, "set")
    appr.set_height(bid, None)
    assert appr.heights()[0].source != "set"
    with pytest.raises(ValueError):
        appr.set_height(bid, 900)


def test_generic_wind_csv_reads_knots_and_finds_the_prevailing_direction():
    rec = wind.parse(wind_csv(), "station.csv")
    assert len(rec.direction) == 2 * 365 * 24 and rec.period == "2024–2025"
    r = wind.rose(rec)
    (i, pct), *_ = r.prevailing(1)
    assert wind.SECTOR_NAMES[i] in ("SW", "SSW", "WSW")
    assert abs(r.freq.sum() + r.calm - 100) < 1e-6
    knots = wind.parse("time,direction,speed_knots\n" + "\n".join(f"2024-01-01 {h:02d}:00,90,10" for h in range(24))
                       * 10, "k.csv")
    assert knots.speed[0] == pytest.approx(5.144, abs=0.01)


def test_midas_open_files_keep_the_latest_version_of_each_reading():
    head = ("Conventions,G,BADC-CSV,1\nobservation_station,G,inverness-airport\nlocation,G,57.542,-4.047\n"
            "data\nob_time,version_num,wind_speed_unit_id,wind_direction,wind_speed\n")
    rows = []
    for i in range(150):
        t = f"2020-01-{1 + i // 24:02d} {i % 24:02d}:00:00"
        rows += [f"{t},0,4,90,10", f"{t},1,4,270,10"]
    rec = wind.parse(head + "\n".join(rows) + "\nend data\n", "midas.csv")
    assert rec.station == "Inverness Airport" and rec.lat == pytest.approx(57.542)
    assert len(rec.direction) == 150 and set(rec.direction) == {270}
    assert rec.speed[0] == pytest.approx(5.144, abs=0.01)


def test_too_little_wind_data_is_explained():
    with pytest.raises(wind.WindProblem, match="at least a year"):
        wind.parse("direction,speed\n90,3\n", "x.csv")


SHEETS = [s.kind for s in diagrams.SPECS if s.group == "Sheet"]


@pytest.mark.parametrize("kind", SHEETS)
def test_sheets_carry_the_furniture(appr_wind, kind):
    d = diagrams.build(appr_wind, kind, "full")
    assert 'id="North_point"' in d.svg and 'id="Scale_bar"' in d.svg and 'id="Source_line"' in d.svg
    assert 'id="Site"' in d.svg
    assert min(float(v) / 0.3528 for v in __import__("re").findall(r'font-size="([\d.]+)"', d.svg)) >= 6 - 1e-6
    assert d.scale in frames.PLAN_SCALES


def test_wind_rose_needs_wind_data(appr):
    from site_analysis.appraisal import NotReady
    with pytest.raises(NotReady, match="Import wind data"):
        diagrams.build(appr, "wind", "full")


def test_wind_rose_names_the_source_and_says_it_is_illustrative(appr_wind):
    d = diagrams.build(appr_wind, "wind", "full")
    assert "Imported from station.csv" in d.svg and "Illustrative" in d.svg
    assert "WINTER" in d.svg and "ALL YEAR" in d.svg


def test_shadow_study_flags_estimated_heights(appr):
    d = diagrams.build(appr, "shadow", "full", date="1221", time="12")
    assert any("Estimated" in n for n in d.notes)
    assert "21 DECEMBER · 12:00 GMT" in d.svg
