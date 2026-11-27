"""Where the sun is: the NOAA solar position algorithm (the one behind NOAA's solar calculator), UK clock time,
and the turn from true north to grid north.

Accuracy: within about 0.01° of NREL's SPA between 1800 and 2100, far inside the 0.5° the benchmark asks for.
Elevation includes standard atmospheric refraction, as NOAA's calculator does.
"""
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

from . import geo

J2000 = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)


@dataclass(frozen=True)
class SunPosition:
    azimuth: float    # degrees clockwise from true north
    elevation: float  # degrees above the horizon, refraction included

    @property
    def up(self):
        return self.elevation > 0


def position(when_utc, lat, lon):
    """Sun position for an aware UTC datetime at latitude/longitude (degrees, east positive)."""
    jd = (when_utc - J2000).total_seconds() / 86400 + 2451545.0
    jc = (jd - 2451545.0) / 36525
    L0 = (280.46646 + jc * (36000.76983 + jc * 0.0003032)) % 360
    M = 357.52911 + jc * (35999.05029 - 0.0001537 * jc)
    e = 0.016708634 - jc * (0.000042037 + 0.0000001267 * jc)
    rM = math.radians(M)
    C = (math.sin(rM) * (1.914602 - jc * (0.004817 + 0.000014 * jc)) + math.sin(2 * rM) * (0.019993 - 0.000101 * jc)
         + math.sin(3 * rM) * 0.000289)
    app_long = L0 + C - 0.00569 - 0.00478 * math.sin(math.radians(125.04 - 1934.136 * jc))
    mean_obliq = 23 + (26 + (21.448 - jc * (46.815 + jc * (0.00059 - jc * 0.001813))) / 60) / 60
    obliq = mean_obliq + 0.00256 * math.cos(math.radians(125.04 - 1934.136 * jc))
    decl = math.degrees(math.asin(math.sin(math.radians(obliq)) * math.sin(math.radians(app_long))))
    y = math.tan(math.radians(obliq / 2)) ** 2
    rL0 = math.radians(L0)
    eot = 4 * math.degrees(y * math.sin(2 * rL0) - 2 * e * math.sin(rM) + 4 * e * y * math.sin(rM) * math.cos(2 * rL0)
                           - 0.5 * y * y * math.sin(4 * rL0) - 1.25 * e * e * math.sin(2 * rM))
    minutes = when_utc.hour * 60 + when_utc.minute + when_utc.second / 60 + when_utc.microsecond / 6e7
    tst = (minutes + eot + 4 * lon) % 1440
    ha = tst / 4 + 180 if tst / 4 < 0 else tst / 4 - 180
    rlat, rdec = math.radians(lat), math.radians(decl)
    cz = math.sin(rlat) * math.sin(rdec) + math.cos(rlat) * math.cos(rdec) * math.cos(math.radians(ha))
    zen = math.degrees(math.acos(max(-1.0, min(1.0, cz))))
    elev = 90 - zen
    elev += _refraction(elev)
    denom = math.cos(rlat) * math.sin(math.radians(zen))
    if abs(denom) < 1e-12:
        az = 180.0
    else:
        x = max(-1.0, min(1.0, (math.sin(rlat) * math.cos(math.radians(zen)) - math.sin(rdec)) / denom))
        a = math.degrees(math.acos(x))
        az = (a + 180) % 360 if ha > 0 else (540 - a) % 360
    return SunPosition(az, elev)


def _refraction(elev):
    if elev > 85:
        return 0.0
    te = math.tan(math.radians(elev))
    if elev > 5:
        r = 58.1 / te - 0.07 / te ** 3 + 0.000086 / te ** 5
    elif elev > -0.575:
        r = 1735 + elev * (-518.2 + elev * (103.4 + elev * (-12.79 + elev * 0.711)))
    else:
        r = -20.772 / te
    return r / 3600


# ---------------------------------------------------------------- UK clock

def _last_sunday(year, month):
    d = date(year, month + 1, 1) - timedelta(days=1) if month < 12 else date(year, 12, 31)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def is_bst(when_utc):
    """British Summer Time: from 01:00 UTC on the last Sunday of March to 01:00 UTC on the last Sunday of October."""
    y = when_utc.year
    start = datetime.combine(_last_sunday(y, 3), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    end = datetime.combine(_last_sunday(y, 10), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    return start <= when_utc < end


def uk_clock_to_utc(day, hour, minute=0):
    """A UK clock time (what's on a wall clock that day) as UTC."""
    naive = datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc)
    guess = naive - timedelta(hours=1)
    return guess if is_bst(guess) else naive


def clock_label(day, hour, minute=0):
    zone = "BST" if is_bst(uk_clock_to_utc(day, hour, minute)) else "GMT"
    return f"{hour:02d}:{minute:02d} {zone}"


# ---------------------------------------------------------------- grid north

@lru_cache(maxsize=256)
def grid_convergence(lon, lat):
    """Degrees to add to a true bearing to get a grid bearing (British National Grid) at this place."""
    e0, n0 = geo.to_bng(lon, lat)
    e1, n1 = geo.to_bng(lon, lat + 0.01)
    # True north's own bearing on the grid. The projection is conformal, so every true bearing turns by the
    # same amount: west of 2°W true north lies east of grid north and the correction is positive.
    return math.degrees(math.atan2(e1 - e0, n1 - n0))


def grid_azimuth(sun, lon, lat):
    return (sun.azimuth + grid_convergence(round(lon, 3), round(lat, 3))) % 360


# ---------------------------------------------------------------- days

STANDARD_DATES = (("0321", "21 March"), ("0621", "21 June"), ("1221", "21 December"))
STANDARD_TIMES = (9, 12, 15)


def study_date(mmdd, year=None):
    year = year or date.today().year
    return date(year, int(mmdd[:2]), int(mmdd[2:]))


def day_positions(day, lat, lon, step_min=10):
    """(utc, SunPosition) through the day while the sun is up."""
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    out = []
    for i in range(0, 24 * 60, step_min):
        t = start + timedelta(minutes=i)
        p = position(t, lat, lon)
        if p.up:
            out.append((t, p))
    return out


def sunrise_sunset(day, lat, lon):
    """Approximate (to the minute) UTC sunrise and sunset, or None when the sun doesn't rise or set."""
    pts = day_positions(day, lat, lon, step_min=1)
    if not pts or len(pts) == 24 * 60:
        return None
    return pts[0][0], pts[-1][0]
