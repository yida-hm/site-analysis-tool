"""Public transport stops from NaPTAN, the Department for Transport's national register (Open Government
Licence). OpenStreetMap stops are the fallback when NaPTAN can't be reached.

NaPTAN is published per ATCO area (a council or PTE). The area codes come from the first three digits of
the ATCO codes OpenStreetMap stops carry, so the tool never has to guess which council a Site is in.
"""
import csv
import io
import urllib.error
import urllib.request
from dataclasses import dataclass

from shapely.geometry import Point

from .context import USER_AGENT

URL = "https://naptan.api.dft.gov.uk/v1/access-nodes?dataFormat=csv&atcoAreaCodes={codes}"
CREDIT = "NaPTAN, Department for Transport (OGL)"

KINDS = {  # NaPTAN StopType -> what the Diagram draws
    "BCT": "bus", "BCS": "bus", "BCQ": "bus", "BST": "bus",
    "RLY": "rail", "MET": "tram", "FER": "ferry", "FBT": "ferry",
}
DEAD = {"inactive", "del", "deleted", "pen", "pending"}


class TransportProblem(RuntimeError):
    pass


@dataclass
class Stop:
    atco: str
    name: str
    indicator: str
    street: str
    kind: str      # bus | rail | tram | ferry
    point: Point   # BNG

    @property
    def label(self):
        return self.name


def area_codes(osm_stops):
    """ATCO area codes from OpenStreetMap stops' naptan:AtcoCode tags, most common first."""
    counts = {}
    for _, _, atco, _ in osm_stops:
        if atco and len(atco) >= 3 and atco[:3].isdigit():
            counts[atco[:3]] = counts.get(atco[:3], 0) + 1
    return sorted(counts, key=counts.get, reverse=True)


def fetch_csv(codes, timeout=90):
    url = URL.format(codes=",".join(codes))
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8-sig")
    except (urllib.error.URLError, TimeoutError, UnicodeDecodeError) as exc:
        raise TransportProblem(f"NaPTAN couldn't be reached ({exc}).") from None


def _col(row, *names):
    for n in names:
        v = row.get(n)
        if v not in (None, ""):
            return v.strip()
    return ""


def parse(text, within=None):
    """NaPTAN CSV rows -> Stops (BNG). within: a BNG geometry to keep stops inside."""
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        kind = KINDS.get(_col(row, "StopType"))
        if not kind or _col(row, "Status").lower() in DEAD:
            continue
        try:
            pt = Point(float(_col(row, "Easting")), float(_col(row, "Northing")))
        except ValueError:
            continue
        if within is not None and not within.contains(pt):
            continue
        out.append(Stop(_col(row, "ATCOCode"), _col(row, "CommonName"), _col(row, "Indicator"),
                        _col(row, "Street"), kind, pt))
    return out


def filtered_csv(text, within):
    """Keep only the rows inside the fetched extent, so the snapshot stays small."""
    reader = csv.DictReader(io.StringIO(text))
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=reader.fieldnames)
    w.writeheader()
    for row in reader:
        try:
            pt = Point(float(_col(row, "Easting")), float(_col(row, "Northing")))
        except ValueError:
            continue
        if within.contains(pt):
            w.writerow(row)
    return buf.getvalue()


def from_osm(osm_stops, osm_stations):
    """Fallback when NaPTAN isn't available."""
    out = [Stop(atco, name, ref, "", "bus", pt) for name, ref, atco, pt in osm_stops]
    out += [Stop("", name, "", "", "ferry" if kind == "ferry" else ("tram" if kind == "tram_stop" else "rail"), pt)
            for name, kind, pt in osm_stations]
    return out
