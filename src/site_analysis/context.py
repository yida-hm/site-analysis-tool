"""Context from OpenStreetMap: fetched through Overpass, snapshotted, and parsed into BNG layers.

Fetching and parsing are separate so a stored snapshot always re-renders identically.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date

import numpy as np
from shapely.geometry import LineString, Point, Polygon

from . import geo

ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
USER_AGENT = "site-analysis-tool/0.1"
CREDIT = "© OpenStreetMap contributors (ODbL)"

GREEN_LANDUSE = {"grass", "meadow", "recreation_ground", "cemetery", "allotments", "village_green"}
GREEN_LEISURE = {"park", "pitch", "golf_course", "playground", "garden", "nature_reserve", "common"}
BUILT_LANDUSE = {"residential", "commercial", "industrial", "retail", "education", "construction"}
PATH_CLASSES = {"footway", "path", "cycleway", "bridleway", "steps", "pedestrian"}
NOT_ROADS = PATH_CLASSES | {"proposed", "construction", "corridor", "platform", "elevator", "bus_stop"}
PLACE_KINDS = ("city", "town", "village", "suburb", "neighbourhood", "hamlet")


class FetchProblem(RuntimeError):
    """Every Overpass endpoint failed. The message is written for the architect."""


# ---------------------------------------------------------------- queries

def _bbox(b):
    s, w, n, e = b
    return f"{s:.6f},{w:.6f},{n:.6f},{e:.6f}"


# Area features ("wr" = ways and relations): big buildings with courtyards, lakes, woods and parks are
# often multipolygon relations, so asking for ways alone silently drops them.
def study_query(bbox):
    b = _bbox(bbox)
    return f"""[out:json][timeout:180];
(wr[building]({b});way[highway]({b});way[railway]({b});way[waterway]({b});
wr[natural~"^(water|wood|scrub|wetland)$"]({b});
wr[landuse~"^(grass|forest|meadow|recreation_ground|cemetery|allotments|village_green|residential|commercial|industrial|retail|education)$"]({b});
wr[leisure~"^(park|pitch|golf_course|playground|garden|nature_reserve|common)$"]({b});
node[highway=bus_stop]({b});node[railway~"^(station|halt)$"]({b});node[place]({b}););
out geom;"""


def location_query(bbox):
    b = _bbox(bbox)
    return f"""[out:json][timeout:180];
(way[highway~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential)(_link)?$"]({b});
way[waterway~"^(river|canal)$"]({b});wr[natural~"^(water|wood)$"]({b});
wr[landuse~"^(residential|commercial|industrial|retail|education|forest|grass|recreation_ground|cemetery)$"]({b});
wr[leisure~"^(park|golf_course|pitch)$"]({b});way[railway=rail]({b});
node[place~"^(city|town|village|suburb|neighbourhood|hamlet)$"]({b}););
out geom;"""


ROUTE_MODES = "bus|coach|trolleybus|train|tram|light_rail|subway|ferry|bicycle"


def movement_query(bbox):
    """Everything people move along: the whole highway network (for routing), rail, stops, and service
    routes. Route geometry is clipped to the box, or a bus to Aberdeen would arrive whole."""
    b = _bbox(bbox)
    return f"""[out:json][timeout:240];
(way[highway]({b});way[railway~"^(rail|light_rail|tram|subway)$"]({b});
node[highway=bus_stop]({b});node[railway~"^(station|halt|tram_stop)$"]({b});node[amenity=ferry_terminal]({b}););
out geom;
rel[type=route][route~"^({ROUTE_MODES})$"]({b});
out geom({b});"""


def jurisdiction_query(lon, lat):
    return (f'[out:json][timeout:60];is_in({lat:.6f},{lon:.6f})->.a;'
            f'area.a["boundary"="administrative"]["admin_level"="4"];out tags;')


RETRY_WAITS_S = (0, 10, 30)  # public Overpass servers are often briefly at capacity


def fetch(query, endpoints=ENDPOINTS, timeout=200, waits=RETRY_WAITS_S, sleep=time.sleep):
    """Run an Overpass query, trying each public endpoint in turn, in a few rounds with back-off."""
    problems = []
    body = urllib.parse.urlencode({"data": query}).encode()
    for wait in waits:
        sleep(wait)
        for url in endpoints:
            req = urllib.request.Request(url, data=body, headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    text = resp.read().decode("utf-8")
                data = json.loads(text)
                if "elements" in data:
                    data.setdefault("_endpoint", url)
                    return data
                problems.append(f"{url}: no data")
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                problems.append(f"{url}: {exc}")
    raise FetchProblem("OpenStreetMap servers are busy or unreachable. Try again in a few minutes. "
                       + " | ".join(problems[-len(endpoints):]))


def jurisdiction(lon, lat, endpoints=ENDPOINTS):
    data = fetch(jurisdiction_query(lon, lat), endpoints, timeout=90)
    for e in data["elements"]:
        t = e.get("tags", {})
        name = t.get("name:en") or t.get("name", "")
        for j in ("Scotland", "England", "Wales", "Northern Ireland"):
            if j in name:
                return j
    return None


# ---------------------------------------------------------------- snapshot

@dataclass
class Snapshot:
    profile: str
    retrieved: str   # ISO date of the OSM data
    endpoint: str
    raw: dict
    credit: str = CREDIT

    @classmethod
    def from_overpass(cls, raw, profile, endpoint):
        stamp = raw.get("osm3s", {}).get("timestamp_osm_base", "")[:10] or date.today().isoformat()
        return cls(profile=profile, retrieved=stamp, endpoint=endpoint, raw=raw)


# ---------------------------------------------------------------- parsing

@dataclass
class Layers:
    buildings: list = field(default_factory=list)
    water: list = field(default_factory=list)
    green: list = field(default_factory=list)
    wood: list = field(default_factory=list)
    built_up: list = field(default_factory=list)
    roads: list = field(default_factory=list)      # (highway class, LineString)
    paths: list = field(default_factory=list)
    rail: list = field(default_factory=list)
    waterways: list = field(default_factory=list)  # (name, LineString)
    road_names: list = field(default_factory=list)  # (name, ref, class, LineString)
    places: list = field(default_factory=list)     # (name, kind, Point)
    stops: list = field(default_factory=list)
    stations: list = field(default_factory=list)   # (name, Point)
    building_tags: list = field(default_factory=list)  # one dict per building polygon, same order, with "_id"


def assemble_rings(segments):
    """Join multipolygon member ways (which may be split and reversed) into closed rings."""
    segs = [list(s) for s in segments if len(s) >= 2]
    rings = []
    while segs:
        ring = segs.pop(0)
        grown = True
        while ring[0] != ring[-1] and grown:
            grown = False
            for i, s in enumerate(segs):
                if s[0] == ring[-1]:
                    ring += s[1:]
                elif s[-1] == ring[-1]:
                    ring += s[::-1][1:]
                elif s[-1] == ring[0]:
                    ring = s + ring[1:]
                elif s[0] == ring[0]:
                    ring = s[::-1] + ring[1:]
                else:
                    continue
                segs.pop(i)
                grown = True
                break
        if len(ring) >= 4 and ring[0] == ring[-1]:
            rings.append(ring)
    return rings


def _ll(geom):
    return [(g["lon"], g["lat"]) for g in geom]


def _poly(coords):
    p = Polygon(coords)
    return p if p.is_valid else p.buffer(0)


def _area_layer(t):
    """Which polygon layer an area feature belongs to, or None."""
    if "building" in t:
        return "buildings"
    if t.get("natural") == "water":
        return "water"
    if t.get("natural") == "wood" or t.get("landuse") == "forest":
        return "wood"
    if (t.get("landuse") in GREEN_LANDUSE or t.get("leisure") in GREEN_LEISURE
            or t.get("natural") in ("scrub", "wetland")):
        return "green"
    if t.get("landuse") in BUILT_LANDUSE:
        return "built_up"
    return None


def _multipolygon(e):
    members = [m for m in e.get("members", []) if m.get("type") == "way" and "geometry" in m]
    holes = [_poly(r) for r in assemble_rings([_ll(m["geometry"]) for m in members if m.get("role") == "inner"])]
    out = []
    for r in assemble_rings([_ll(m["geometry"]) for m in members if m.get("role") != "inner"]):
        p = _poly(r)
        for h in holes:
            if p.intersects(h):
                p = p.difference(h)
        out.append(p)
    return out


def parse(raw):
    """Turn an Overpass response into BNG layers. Geometry is projected in bulk for speed."""
    L = Layers()
    for e in raw["elements"]:
        t = e.get("tags", {})
        if e["type"] == "node":
            pt = Point(e["lon"], e["lat"])
            if t.get("highway") == "bus_stop":
                L.stops.append(pt)
            elif t.get("railway") in ("station", "halt"):
                L.stations.append((t.get("name", ""), pt))
            elif t.get("place") in PLACE_KINDS and t.get("name"):
                L.places.append((t["name"], t["place"], pt))
            continue
        if e["type"] == "relation":
            layer = _area_layer(t)
            if layer:
                polys = _multipolygon(e)
                getattr(L, layer).extend(polys)
                if layer == "buildings":
                    L.building_tags.extend({**t, "_id": f"r{e['id']}"} for _ in polys)
            continue
        if "geometry" not in e:
            continue
        coords = _ll(e["geometry"])
        closed = len(coords) >= 4 and e["nodes"][0] == e["nodes"][-1]
        hw = t.get("highway")
        layer = _area_layer(t) if closed else None
        if layer:
            getattr(L, layer).append(_poly(coords))
            if layer == "buildings":
                L.building_tags.append({**t, "_id": f"w{e['id']}"})
        elif t.get("railway") == "rail" and not t.get("service"):
            L.rail.append(LineString(coords))
        if t.get("waterway") in ("river", "canal") and t.get("name"):
            L.waterways.append((t["name"], LineString(coords)))
        if hw:
            line = LineString(coords)
            if t.get("name") or t.get("ref"):
                L.road_names.append((t.get("name", ""), t.get("ref", ""), hw, line))
            if hw in PATH_CLASSES:
                if t.get("footway") not in ("sidewalk", "crossing") and t.get("area") != "yes":
                    L.paths.append(line)
            elif hw not in NOT_ROADS:
                L.roads.append((hw, line))
    return _to_bng(L)


def _to_bng(L):
    def proj(items):
        # shapely.transform works on an array of geometries in one call: far faster than one by one
        return list(geo.geom_to_bng(np.array(items, dtype=object))) if items else []

    for name in ("buildings", "water", "green", "wood", "built_up", "paths", "rail", "stops"):
        setattr(L, name, proj(getattr(L, name)))
    L.roads = list(zip([c for c, _ in L.roads], proj([g for _, g in L.roads])))
    L.waterways = list(zip([n for n, _ in L.waterways], proj([g for _, g in L.waterways])))
    L.road_names = [(n, r, c, g) for (n, r, c, _), g in zip(L.road_names, proj([x[3] for x in L.road_names]))]
    L.places = [(n, k, g) for (n, k, _), g in zip(L.places, proj([x[2] for x in L.places]))]
    L.stations = [(n, g) for (n, _), g in zip(L.stations, proj([x[1] for x in L.stations]))]
    keep = [i for i, b in enumerate(L.buildings) if not b.is_empty and b.area > 0]
    L.buildings = [L.buildings[i] for i in keep]
    L.building_tags = [L.building_tags[i] for i in keep] if len(L.building_tags) > max(keep, default=-1) else         [{} for _ in keep]
    return L


# ---------------------------------------------------------------- movement

PATH_KINDS = {"footway": "footpath", "path": "footpath", "pedestrian": "footpath", "steps": "footpath",
              "bridleway": "footpath", "track": "footpath", "cycleway": "cycle"}
NOT_WALKABLE = {"motorway", "motorway_link", "construction", "proposed", "raceway", "bus_guideway", "platform",
                "corridor", "elevator", "bus_stop"}


def walkable(t):
    """Whether a highway can be walked: the network Isochrones are measured on."""
    if t.get("highway") in NOT_WALKABLE or t.get("area") == "yes":
        return False
    if t.get("foot") in ("no", "private", "use_sidepath"):
        return False
    if t.get("access") in ("no", "private") and t.get("foot") not in ("yes", "designated", "permissive"):
        return False
    return True


@dataclass
class Movement:
    graph_ways: list = field(default_factory=list)  # (node ids, BNG coords, tags) for every walkable way
    paths: list = field(default_factory=list)       # (kind, LineString, tags): footpath | cycle
    core_paths: list = field(default_factory=list)  # (name, LineString) Scottish core paths
    rail: list = field(default_factory=list)        # (railway, LineString)
    routes: list = field(default_factory=list)      # dict(mode, ref, name, network, lines, stops)
    stops: list = field(default_factory=list)       # (name, ref, atco, Point) from OpenStreetMap
    stations: list = field(default_factory=list)    # (name, kind, Point)


def parse_movement(raw):
    M = Movement()
    geoms = []  # every LineString/Point, projected in one call at the end

    def keep(g):
        geoms.append(g)
        return len(geoms) - 1

    ways, routes = [], []
    for e in raw["elements"]:
        t = e.get("tags", {})
        if e["type"] == "node":
            if t.get("highway") == "bus_stop":
                M.stops.append((t.get("name", ""), t.get("local_ref") or t.get("ref", ""),
                                t.get("naptan:AtcoCode", ""), keep(Point(e["lon"], e["lat"]))))
            elif t.get("railway") in ("station", "halt", "tram_stop") or t.get("amenity") == "ferry_terminal":
                kind = "ferry" if t.get("amenity") == "ferry_terminal" else t.get("station", t["railway"])                     if t.get("railway") else "ferry"
                M.stations.append((t.get("name", ""), kind, keep(Point(e["lon"], e["lat"]))))
            continue
        if e["type"] == "relation":
            lines, stops = [], []
            for m in e.get("members", []):
                if m.get("type") == "way" and len(m.get("geometry") or []) >= 2:
                    pts = [(g["lon"], g["lat"]) for g in m["geometry"] if g]
                    if len(pts) >= 2:
                        lines.append(keep(LineString(pts)))
                elif m.get("type") == "node" and "lat" in m:
                    stops.append(keep(Point(m["lon"], m["lat"])))
            if lines:
                routes.append(dict(mode=t.get("route", ""), ref=t.get("ref", ""), name=t.get("name", ""),
                                   network=t.get("network", ""), frm=t.get("from", ""), to=t.get("to", ""),
                                   operator=t.get("operator", ""), lines=lines, stops=stops))
            continue
        if "geometry" not in e or len(e["geometry"]) < 2:
            continue
        coords = [(g["lon"], g["lat"]) for g in e["geometry"]]
        hw, rw = t.get("highway"), t.get("railway")
        if rw in ("rail", "light_rail", "tram", "subway") and not t.get("service"):
            M.rail.append((rw, keep(LineString(coords))))
        if not hw:
            continue
        idx = keep(LineString(coords))
        if walkable(t):
            ways.append((e.get("nodes") or [], idx, t))
        kind = PATH_KINDS.get(hw)
        if hw == "track" and t.get("designation") != "core_path":
            kind = None
        if kind and t.get("footway") not in ("sidewalk", "crossing") and t.get("area") != "yes":
            if t.get("bicycle") == "designated" and kind == "footpath":
                kind = "cycle"
            M.paths.append((kind, idx, t))
        if t.get("designation") == "core_path":
            M.core_paths.append((t.get("name", "") or t.get("ref", ""), idx))

    projected = list(geo.geom_to_bng(np.array(geoms, dtype=object))) if geoms else []
    M.stops = [(n, r, a, projected[i]) for n, r, a, i in M.stops]
    M.stations = [(n, k, projected[i]) for n, k, i in M.stations]
    M.rail = [(k, projected[i]) for k, i in M.rail]
    M.paths = [(k, projected[i], t) for k, i, t in M.paths]
    M.core_paths = [(n, projected[i]) for n, i in M.core_paths]
    M.graph_ways = [(nodes, list(projected[i].coords), t) for nodes, i, t in ways
                    if len(nodes) == len(projected[i].coords)]
    for r in routes:
        r["lines"] = [projected[i] for i in r["lines"]]
        r["stops"] = [projected[i] for i in r["stops"]]
    M.routes = routes
    return M
