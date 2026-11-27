"""Wind: hourly observations imported from a file, summarised into a wind rose.

Two formats are read:
- Met Office MIDAS Open hourly weather observations (BADC-CSV, Open Government Licence), downloaded from
  CEDA with a free account. Station name, position and period come from the file's header.
- Any CSV with a direction column (degrees from true north) and a speed column (m/s, or knots/mph if the
  header says so), optionally a time column.

The rose is Illustrative: it describes the station's record, not the Site (no CFD).
"""
import csv
import io
import math
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

SECTORS = 16
SECTOR_NAMES = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
SPEED_BANDS = (0.5, 4.0, 8.0, 12.0)   # m/s: calm below 0.5; then light, moderate, fresh, strong
BAND_LABELS = ("Under 4 m/s", "4–8 m/s", "8–12 m/s", "Over 12 m/s")
SEASONS = {"Winter": (12, 1, 2), "Spring": (3, 4, 5), "Summer": (6, 7, 8), "Autumn": (9, 10, 11)}
KNOT = 0.514444
MPH = 0.44704
NOTE = "Wind rose is Illustrative: the station's record, not modelled at the Site (no CFD)."


class WindProblem(ValueError):
    pass


@dataclass
class WindRecord:
    source: str                  # e.g. "Met Office MIDAS Open (OGL)"
    station: str = ""
    lat: float = None
    lon: float = None
    direction: np.ndarray = field(default_factory=lambda: np.array([]))  # degrees from true north
    speed: np.ndarray = field(default_factory=lambda: np.array([]))      # m/s
    month: np.ndarray = field(default_factory=lambda: np.array([]))      # 1..12, 0 if unknown
    first: str = ""
    last: str = ""

    @property
    def period(self):
        if self.first and self.last:
            return f"{self.first[:4]}–{self.last[:4]}" if self.first[:4] != self.last[:4] else self.first[:4]
        return ""

    def credit(self):
        bits = [self.source]
        if self.station:
            bits.append(self.station)
        if self.period:
            bits.append(self.period)
        return ", ".join(bits)


def _num(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _month(stamp):
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%d/%m/%Y %H:%M",
                "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(stamp.strip()[:19], fmt).month
        except ValueError:
            continue
    return 0


def parse(text, filename=""):
    text = text.lstrip("﻿")
    if text.startswith("Conventions,G,BADC-CSV") or "\ndata\n" in text.replace("\r\n", "\n"):
        return _parse_midas(text)
    return _parse_generic(text, filename)


def _parse_midas(text):
    lines = text.replace("\r\n", "\n").split("\n")
    meta = {}
    try:
        start = lines.index("data")
    except ValueError:
        raise WindProblem("This looks like a BADC-CSV file but has no 'data' section.") from None
    for ln in lines[:start]:
        parts = next(csv.reader([ln]))
        if len(parts) >= 3 and parts[1] == "G":
            meta[parts[0]] = parts[2:]
    end = lines.index("end data") if "end data" in lines else len(lines)
    rows = list(csv.DictReader(lines[start + 1:end]))
    if not rows or "wind_direction" not in rows[0] or "wind_speed" not in rows[0]:
        raise WindProblem("The MIDAS file has no wind_direction and wind_speed columns. Use the hourly weather "
                          "observations (uk-hourly-weather-obs) dataset.")
    best = {}  # MIDAS repeats corrected observations under a higher version_num: keep the latest
    for r in rows:
        key = r.get("ob_time", "")
        v = _num(r.get("version_num")) or 0
        if key not in best or v >= best[key][0]:
            best[key] = (v, r)
    d, s, m, times = [], [], [], []
    for key, (_, r) in sorted(best.items()):
        dd, ss = _num(r.get("wind_direction")), _num(r.get("wind_speed"))
        if dd is None or ss is None:
            continue
        unit = (r.get("wind_speed_unit_id") or "4").strip()
        ss = ss * KNOT if unit == "4" else ss  # MIDAS hourly speeds are in knots (unit id 4)
        d.append(dd % 360)
        s.append(ss)
        m.append(_month(key))
        times.append(key)
    station = " ".join(meta.get("observation_station", [])).replace("-", " ").title()
    loc = meta.get("location", [])
    rec = WindRecord("Met Office MIDAS Open (OGL)", station,
                     _num(loc[0]) if loc else None, _num(loc[1]) if len(loc) > 1 else None,
                     np.array(d), np.array(s), np.array(m, dtype=int),
                     times[0] if times else "", times[-1] if times else "")
    return _checked(rec)


def _parse_generic(text, filename):
    reader = csv.DictReader(io.StringIO(text))
    cols = reader.fieldnames or []
    low = {c: c.lower() for c in cols}
    dcol = next((c for c in cols if "dir" in low[c]), None)
    scol = next((c for c in cols if "speed" in low[c] or low[c] in ("ff", "ws", "wspd")), None)
    tcol = next((c for c in cols if any(k in low[c] for k in ("time", "date"))), None)
    if not dcol or not scol:
        raise WindProblem("The file needs a wind direction column and a wind speed column (with 'direction' "
                          "and 'speed' in their headings).")
    factor = KNOT if any(k in low[scol] for k in ("knot", "kt", "kn")) else MPH if "mph" in low[scol] else 1.0
    d, s, m, times = [], [], [], []
    for r in reader:
        dd, ss = _num(r.get(dcol)), _num(r.get(scol))
        if dd is None or ss is None:
            continue
        d.append(dd % 360)
        s.append(ss * factor)
        t = r.get(tcol, "") if tcol else ""
        m.append(_month(t) if t else 0)
        times.append(t)
    rec = WindRecord(f"Imported from {filename}" if filename else "Imported wind data", "", None, None,
                     np.array(d), np.array(s), np.array(m, dtype=int),
                     min(times) if any(times) else "", max(times) if any(times) else "")
    return _checked(rec)


def _checked(rec):
    if len(rec.direction) < 100:
        raise WindProblem(f"Only {len(rec.direction)} usable wind readings. A wind rose needs at least a year of "
                          "hourly data.")
    return rec


@dataclass
class Rose:
    freq: np.ndarray      # (SECTORS, len(SPEED_BANDS)) percentages of all readings
    calm: float           # percentage below the calm threshold
    n: int

    def sector_totals(self):
        return self.freq.sum(axis=1)

    def prevailing(self, k=3):
        """[(sector index, percent)] of the k most frequent directions."""
        t = self.sector_totals()
        order = np.argsort(t)[::-1][:k]
        return [(int(i), float(t[i])) for i in order]


def rose(rec, months=None, turn=0.0):
    """Frequencies by direction and speed. turn: degrees to add (true -> grid north)."""
    sel = np.ones(len(rec.direction), dtype=bool) if not months else np.isin(rec.month, months)
    d = (rec.direction[sel] + turn) % 360
    s = rec.speed[sel]
    n = len(d)
    if n == 0:
        return Rose(np.zeros((SECTORS, len(SPEED_BANDS))), 0.0, 0)
    calm = s < SPEED_BANDS[0]
    width = 360 / SECTORS
    sector = (((d + width / 2) % 360) // width).astype(int)
    band = np.digitize(s, SPEED_BANDS[1:])  # 0..3
    freq = np.zeros((SECTORS, len(SPEED_BANDS)))
    np.add.at(freq, (sector[~calm], band[~calm]), 1)
    return Rose(freq / n * 100, float(calm.mean() * 100), n)
