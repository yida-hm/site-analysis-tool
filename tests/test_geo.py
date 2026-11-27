"""Coordinates: everything is computed in British National Grid metres, and must be survey-grade."""
import math

import pytest

from site_analysis import geo


def test_transverse_mercator_matches_os_worked_example():
    # OS "A guide to coordinate systems in Great Britain", worked example (OSGB36 geodetic -> BNG).
    e, n = geo.osgb36_geodetic_to_bng(1 + 43 / 60 + 4.5177 / 3600, 52 + 39 / 60 + 27.2531 / 3600)
    assert math.hypot(e - 651409.903, n - 313177.270) < 0.001


@pytest.mark.network
def test_gps_coordinates_use_ostn15_not_a_ballpark_shift():
    lon, lat = -4.2558, 57.4707  # Charleston Academy
    e, n = geo.to_bng(lon, lat)
    assert geo.datum_accuracy_m() <= 0.1, "OSTN15 grid not in use"
    # A 7-parameter Helmert is good to a few metres; a missing grid would be ~86 m out here.
    he, hn = geo.helmert_to_bng(lon, lat)
    assert math.hypot(e - he, n - hn) < 5


def test_round_trip_is_stable_to_a_millimetre():
    lon, lat = -4.2558, 57.4707
    e, n = geo.to_bng(lon, lat)
    lon2, lat2 = geo.from_bng(e, n)
    e2, n2 = geo.to_bng(lon2, lat2)
    assert math.hypot(e - e2, n - n2) < 0.001


def test_in_great_britain():
    assert geo.in_gb(264809, 844518)
    assert not geo.in_gb(1250, 830)          # a local site grid
    assert not geo.in_gb(-4.2558, 57.4707)   # degrees mistaken for metres
