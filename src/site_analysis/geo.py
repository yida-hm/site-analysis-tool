"""Coordinates. Every geometry in the engine is in British National Grid (EPSG:27700) metres.

GPS and OpenStreetMap coordinates (WGS84, treated as ETRS89, which agree to under a metre in GB) are
converted with Ordnance Survey's OSTN15 grid. PROJ downloads it on first use and caches it. If the
grid can't be loaded, the engine falls back to a 7-parameter Helmert (good to a few metres) and
reports that through datum_accuracy_m(), so the Source Line can say so.
"""
import math
from functools import lru_cache

import numpy as np
import shapely
from pyproj import CRS, Transformer, network
from pyproj.transformer import TransformerGroup

network.set_network_enabled(True)

BNG = 27700
ETRS89 = 4258
OSGB36_GEODETIC = 4277
_HELMERT_BNG = CRS.from_proj4(
    "+proj=tmerc +lat_0=49 +lon_0=-2 +k=0.9996012717 +x_0=400000 +y_0=-100000 +ellps=airy "
    "+towgs84=446.448,-125.157,542.06,0.15,0.247,0.842,-20.489 +units=m +no_defs")
_PROBE = (-4.2558, 57.4707)
HELMERT_ACCURACY_M = 5.0


def _best(src, dst, probe, fallback):
    for t in TransformerGroup(src, dst, always_xy=True).transformers:
        if 0 <= t.accuracy <= 0.1:
            a, b = t.transform(*probe)
            if math.isfinite(a) and math.isfinite(b):
                return t, t.accuracy
    return fallback, HELMERT_ACCURACY_M


@lru_cache(maxsize=1)
def _forward():
    return _best(ETRS89, BNG, _PROBE, Transformer.from_crs(ETRS89, _HELMERT_BNG, always_xy=True))


@lru_cache(maxsize=1)
def _inverse():
    return _best(BNG, ETRS89, (264809.45, 844518.59), Transformer.from_crs(_HELMERT_BNG, ETRS89, always_xy=True))


def datum_accuracy_m():
    return _forward()[1]


def to_bng(lon, lat):
    return _forward()[0].transform(lon, lat)


def from_bng(e, n):
    return _inverse()[0].transform(e, n)


def helmert_to_bng(lon, lat):
    return Transformer.from_crs(ETRS89, _HELMERT_BNG, always_xy=True).transform(lon, lat)


def osgb36_geodetic_to_bng(lon, lat):
    return Transformer.from_crs(OSGB36_GEODETIC, BNG, always_xy=True).transform(lon, lat)


def geom_to_bng(geom):
    t = _forward()[0]
    return shapely.transform(geom, lambda xy: np.column_stack(t.transform(xy[:, 0], xy[:, 1])))


def geom_from_bng(geom):
    t = _inverse()[0]
    return shapely.transform(geom, lambda xy: np.column_stack(t.transform(xy[:, 0], xy[:, 1])))


def in_gb(e, n):
    """True for plausible British National Grid coordinates on or near the GB mainland.

    Local site grids usually start near zero, and degrees mistaken for metres are tiny, so both fail.
    """
    return 60_000 <= e <= 660_000 and 5_000 <= n <= 1_220_000
