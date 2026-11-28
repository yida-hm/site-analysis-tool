"""House Style v1, signed off 2026-11-27 as draft 02 (docs/house-style/house-style-draft-02.pdf).

This module is the single source of truth for colour, line weight and type. Diagrams never pick
their own colours: hue encodes the Theme, the mark encodes the meaning.
"""
from dataclasses import dataclass

PT = 0.3528  # mm per typographic point
MIN_TEXT_PT = 6
HALO_MM = 0.6

# HK Grotesk Pro, addressed by PostScript name so Illustrator maps each weight exactly.
FONTS = {350: "HKGroteskPro-Book", 400: "HKGroteskPro-Regular", 500: "HKGroteskPro-Medium",
         600: "HKGroteskPro-SemiBold"}


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    hue: str
    usage: str
    min_line_mm: float = 0.0     # light hues need weight to stay visible on white
    labels_in_ink: bool = False  # light hues are too faint for text


THEMES = {t.key: t for t in [
    Theme("site", "Site", "#E3241B", "Red line. Only ever the Site boundary."),
    Theme("owner", "Ownership", "#23479B", "Blue line. Other land in the same ownership."),
    Theme("ped", "Pedestrian & active travel", "#602039", "Footpaths, Isochrones, Desire Lines."),
    Theme("veh", "Vehicle", "#EE7E1F", "Vehicle access, servicing.", 0.5, True),
    Theme("pt", "Public transport", "#6E46B4", "Bus routes and stops, rail, stations."),
    Theme("green", "Landscape & ecology", "#3D8B47", "Trees, root protection, habitats."),
    Theme("water", "Water & flood", "#1F8DCB", "Watercourses, flood extents, drainage."),
    Theme("sun", "Sun", "#F2B01E", "Sun path, sun hours.", 0.5, True),
    Theme("wind", "Wind", "#4E6B84", "Wind rose, prevailing wind, exposure."),
    Theme("heritage", "Heritage", "#8F5B3B", "Listed buildings, conservation areas."),
    Theme("util", "Utilities", "#4A4A4A", "Services, easements, utility offsets."),
    Theme("topo", "Topography", "#9C9187", "Contours, levels, hillshade."),
]}

# Base map neutrals: the base never carries Theme colour.
INK = "#1A1A1A"
INK_2 = "#6B6B66"
PAPER = "#FFFFFF"
BUILDING = "#DEDED9"
BUILDING_SITE = "#B8B8B2"
BUILDING_EDGE = "#BDBDB7"
BUILT_UP = "#E7E7E3"
ROAD_CASING = "#D2D2CD"
WATER_BASE = "#D8E8F3"
WATER_TEXT = "#3F7FAE"
GREEN_BASE = "#EAF1E5"
WOOD_BASE = "#DBE7D4"
PATH_BASE = "#A9A9A3"
VEIL = 0.55  # white veil outside the area of focus (the spotlight)

LINE = {  # mm at print
    "site": 0.70,
    "arrow": 0.70,
    "owner": 0.50,
    "route": 0.45,
    "band": 0.30,
    "path": 0.22,
    "hatch": 0.20,
    "leader": 0.20,
    "contour_minor": 0.10,
    "building": 0.08,
}

TYPE = {  # (pt, weight)
    "heading": (20, 350),
    "body": (10, 350),
    "key": (8, 400),
    "key_title": (8, 500),
    "label": (7, 500),
    "label_strong": (7, 600),
    "place_major": (9, 600),
    "minor": (6, 400),
}


# ---------------------------------------------------------------- building outlines (an Appraisal-wide choice)

@dataclass(frozen=True)
class Outlines:
    key: str
    label: str
    edge: str              # plans: building outline
    edge_w: float
    site_edge: str         # plans: buildings on the Site
    site_edge_w: float
    fill3: str             # 3D: building colour, before shading
    site_fill3: str
    edge3: str             # 3D: every edge (None: a shade darker than the face)
    edge3_w: float
    profile3: tuple        # 3D: (colour, mm) round each building as seen, or None
    site_profile3: tuple
    proposal_profile3: tuple
    proposal_edge: str     # plans: an imported Proposal's footprint
    proposal_edge_w: float


OUTLINES = {
    "fine": Outlines("fine", "Fine (House Style)", BUILDING_EDGE, LINE["building"], BUILDING_EDGE, LINE["building"],
                     BUILDING, BUILDING_SITE, None, 0.06, None, None, (INK, 0.35), INK, 0.3),
    "bold": Outlines("bold", "Bold (as the Charleston report)", "#5C5C57", 0.13, INK, 0.45,
                     "#F6F6F3", "#C9C9C3", INK, 0.07, (INK, 0.16), (INK, 0.5), (INK, 0.55), INK, 0.5),
}
PROPOSAL = "#FFFFFF"   # an imported Proposal model: white, held by its outline
