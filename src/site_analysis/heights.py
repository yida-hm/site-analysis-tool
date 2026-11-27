"""Building heights, best source first: set by the architect, OpenStreetMap height, OpenStreetMap storeys,
then a default for the building type, which is Estimated and always flagged.

(MasterMap Building Height Attribute and LiDAR slot in above OpenStreetMap when they're imported.)
"""
import re
from dataclasses import dataclass

STOREY_M = 3.0
ROOF_M = 1.5          # allowance above the top storey for a roof or parapet
TYPE_DEFAULT_M = {
    "house": 7.5, "detached": 7.5, "semidetached_house": 7.5, "terrace": 7.5, "residential": 7.5,
    "bungalow": 5.0, "apartments": 12.0, "flats": 12.0, "dormitory": 12.0,
    "school": 9.0, "college": 10.0, "university": 12.0, "kindergarten": 5.0,
    "commercial": 7.0, "retail": 7.0, "supermarket": 7.5, "office": 12.0, "hotel": 12.0,
    "industrial": 8.0, "warehouse": 8.0, "factory": 9.0,
    "church": 12.0, "chapel": 7.0, "mosque": 10.0, "hospital": 15.0, "civic": 9.0, "public": 9.0,
    "sports_centre": 9.0, "stadium": 12.0, "train_station": 8.0, "transportation": 7.0,
    "garage": 3.0, "garages": 3.0, "shed": 2.5, "hut": 2.5, "carport": 2.5, "roof": 4.0, "kiosk": 3.0,
    "greenhouse": 3.0, "service": 3.5, "farm_auxiliary": 6.0, "barn": 7.0,
}
DEFAULT_M = 7.0

SOURCES = {"set": "Set by architect", "osm_height": "OpenStreetMap height", "osm_levels": "OpenStreetMap storeys",
           "estimated": "Estimated"}


@dataclass(frozen=True)
class Height:
    metres: float
    source: str  # key of SOURCES

    @property
    def estimated(self):
        return self.source == "estimated"


def _metres(v):
    """'12', '12 m', '12.5m', "40'" (feet) -> metres, or None."""
    if not v:
        return None
    v = v.strip().lower()
    m = re.match(r"^([\d.]+)\s*(m|metres|meters)?$", v)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    m = re.match(r"^([\d.]+)\s*(ft|')$", v)
    if m:
        return float(m.group(1)) * 0.3048
    return None


def height_for(tags, override=None):
    if override is not None:
        return Height(float(override), "set")
    h = _metres(tags.get("height") or tags.get("building:height"))
    if h and 1 < h < 400:
        return Height(h, "osm_height")
    try:
        levels = float(tags.get("building:levels", ""))
        if 0 < levels < 120:
            return Height(levels * STOREY_M + ROOF_M, "osm_levels")
    except ValueError:
        pass
    kind = tags.get("building", "yes")
    return Height(TYPE_DEFAULT_M.get(kind, DEFAULT_M), "estimated")


def heights(layers, overrides=None):
    """One Height per building in layers.buildings."""
    overrides = overrides or {}
    tags = layers.building_tags or [{} for _ in layers.buildings]
    return [height_for(t, overrides.get(t.get("_id"))) for t in tags]


def summary(hs):
    """'12 from OpenStreetMap, 281 Estimated by building type' for the Source Line."""
    counts = {}
    for h in hs:
        counts[h.source] = counts.get(h.source, 0) + 1
    parts = []
    if counts.get("set"):
        parts.append(f"{counts['set']} set by the architect")
    osm = counts.get("osm_height", 0) + counts.get("osm_levels", 0)
    if osm:
        parts.append(f"{osm} from OpenStreetMap")
    if counts.get("estimated"):
        parts.append(f"{counts['estimated']} Estimated by building type")
    return "Building heights: " + ", ".join(parts) + "." if parts else ""
