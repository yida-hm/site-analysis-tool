"""What every Diagram shares: the result type, the Source Line wording, the neutral base map, Theme marks
(hatch, tint, arrow) and the standard furniture."""
import math
from collections import defaultdict
from dataclasses import dataclass, field

from shapely.ops import linemerge

from .. import geo
from ..render.svg import key, nice_date, north_point, scale_bar, label_along, text
from ..style import (BUILDING, BUILDING_EDGE, BUILDING_SITE, BUILT_UP, GREEN_BASE, INK, INK_2, LINE, OUTLINES, PAPER,
                     PATH_BASE, PROPOSAL, ROAD_CASING, THEMES, WATER_BASE, WOOD_BASE)


@dataclass
class Diagram:
    kind: str
    frame: str
    scale: int
    svg: str
    sources: list = field(default_factory=list)
    notes: list = field(default_factory=list)   # warnings shown beside the preview (e.g. Estimated heights)
    themes: set = field(default_factory=set)    # Theme keys drawn (House Style: at most three plus the Site)


def source_sentence(appr, profiles, extra=(), notes=()):
    """The Source Line: every dataset with its retrieval date, how the Site was made, and any caveats."""
    credits = []
    for p in profiles:
        snap = appr.snapshot(p)
        c = f"{snap.credit}, retrieved {nice_date(snap.retrieved)}"
        if c not in credits:
            credits.append(c)
    credits += [c for c in extra if c and c not in credits]
    if appr.models() and any(p == "study" for p in profiles):
        for rec in appr.models():
            how = "placed with two points" if rec["aligned"] else "placed by its own coordinates"
            c = f"3D model {rec['name']} ({rec['role'].capitalize()}), imported {nice_date(rec['imported'])}, {how}"
            if c not in credits:
                credits.append(c)
    if appr.surveys(kind="mastermap") and any(p == "study" for p in profiles):
        from ..surveys import MASTERMAP_CREDIT
        mm = MASTERMAP_CREDIT.format(year=appr.surveys(kind="mastermap")[0]["imported"][:4])
        if mm not in credits:
            credits.append(mm)
    s = appr.require_site()
    origin = "drawn in the Site Analysis Tool" if s.source == "drawn" else f"imported from {s.source}"
    out = f"Source: {'; '.join(credits)}. Site boundary {origin}."
    for n in notes:
        out += f" {n}"
    out += " North point shows grid north."
    if geo.datum_accuracy_m() > 0.1:
        out += f" Positions converted without the OSTN15 grid (±{geo.datum_accuracy_m():.0f} m)."
    return out, credits


# ---------------------------------------------------------------- key samples

def site_sample(x, y):
    return f'<line x1="{x}" y1="{y}" x2="{x + 9}" y2="{y}" stroke="{THEMES["site"].hue}" stroke-width="{LINE["site"]}"/>'


def study_area_sample(x, y):
    return (f'<line x1="{x}" y1="{y}" x2="{x + 9}" y2="{y}" stroke="{INK_2}" stroke-width="0.25" '
            f'stroke-dasharray="0.9 0.6"/>')


def line_sample(colour, width, dash=None):
    da = f' stroke-dasharray="{dash}"' if dash else ""
    return lambda x, y: (f'<line x1="{x}" y1="{y}" x2="{x + 9}" y2="{y}" stroke="{colour}" '
                         f'stroke-width="{width}"{da} stroke-linecap="butt"/>')


def tint_sample(colour, opacity, edge_w=0.3, dash=None):
    da = f' stroke-dasharray="{dash}"' if dash else ""
    return lambda x, y: (f'<rect x="{x}" y="{y - 1.8}" width="9" height="3.6" fill="{colour}" fill-opacity="{opacity}" '
                         f'stroke="{colour}" stroke-width="{edge_w}"{da}/>')


def hatch_sample(theme):
    hue = THEMES[theme].hue
    return lambda x, y: (f'<rect x="{x}" y="{y - 1.8}" width="9" height="3.6" fill="url(#hatch-{theme})" '
                         f'stroke="{hue}" stroke-width="0.25"/>')


def dot_sample(colour, r=0.85):
    return lambda x, y: (f'<circle cx="{x + 4.5}" cy="{y}" r="{r}" fill="{colour}" stroke="{PAPER}" '
                         f'stroke-width="0.25"/>')


def square_sample(colour, s=2.4):
    return lambda x, y: (f'<rect x="{x + 4.5 - s / 2}" y="{y - s / 2}" width="{s}" height="{s}" fill="{colour}" '
                         f'stroke="{PAPER}" stroke-width="0.25"/>')


def ink_square(x, y):
    return f'<rect x="{x + 2}" y="{y - 1.8}" width="4.5" height="3.6" fill="{INK}"/>'


def building_sample(x, y):
    return (f'<rect x="{x + 2}" y="{y - 1.8}" width="4.5" height="3.6" fill="{BUILDING}" stroke="{BUILDING_EDGE}" '
            f'stroke-width="{LINE["building"]}"/>')


# ---------------------------------------------------------------- marks

def defs():
    """Hatch patterns (a Constraint, in its Theme's hue). Referenced as url(#hatch-<theme>)."""
    pats = "".join(
        f'<pattern id="hatch-{k}" patternUnits="userSpaceOnUse" width="1.4" height="1.4" '
        f'patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="1.4" stroke="{t.hue}" '
        f'stroke-width="{LINE["hatch"]}"/></pattern>' for k, t in THEMES.items())
    return f"<defs>{pats}</defs>"


def arrow_head(x, y, angle_rad, colour, length=2.4, width=1.8):
    """A filled arrowhead with its tip at (x, y), pointing along angle (radians, SVG y-down)."""
    ca, sa = math.cos(angle_rad), math.sin(angle_rad)
    bx, by = x - ca * length, y - sa * length
    px, py = -sa * width / 2, ca * width / 2
    return (f'<path d="M{x:.2f},{y:.2f}L{bx + px:.2f},{by + py:.2f}L{bx - px:.2f},{by - py:.2f}Z" '
            f'fill="{colour}"/>')


# ---------------------------------------------------------------- the neutral base

ROAD_M = {"motorway": 16, "trunk": 14, "primary": 12, "secondary": 11, "tertiary": 10, "unclassified": 8,
          "residential": 7, "living_street": 6, "road": 6, "service": 4.5, "track": 3, "motorway_link": 8,
          "trunk_link": 8, "primary_link": 8, "secondary_link": 8, "tertiary_link": 7}
ROAD_MIN_MM = {"motorway": 1.0, "trunk": 0.85, "primary": 0.7, "secondary": 0.6, "tertiary": 0.45,
               "unclassified": 0.25, "residential": 0.18, "living_street": 0.15, "road": 0.15, "service": 0.1,
               "track": 0.1}


def roads(view, road_list, casing=ROAD_CASING):
    """Streets drawn as white with a light casing, true width where the scale allows, never vanishing."""
    vis = [(c, g) for c, g in road_list if c in ROAD_M and g.intersects(view.bounds)]
    vis.sort(key=lambda r: ROAD_M[r[0]])
    if not vis:
        return ""

    def width(c):
        return max(ROAD_M[c] / view.mpm, ROAD_MIN_MM.get(c.replace("_link", ""), 0.15))

    cas = "".join(f'<path d="{view.d(g)}" stroke-width="{width(c) + 0.18:.2f}"/>' for c, g in vis)
    fil = "".join(f'<path d="{view.d(g)}" stroke-width="{width(c):.2f}"/>' for c, g in vis)
    a = 'fill="none" stroke-linecap="round" stroke-linejoin="round"'
    return f'<g id="Roads"><g {a} stroke="{casing}">{cas}</g><g {a} stroke="{PAPER}">{fil}</g></g>'


def plan_buildings(view, buildings, site, outlines=None, models=(), pad=20):
    """Buildings on a plan: Site buildings a shade darker, outlined in the Appraisal's style (Fine or Bold), with
    imported models' footprints: Context like any building, a Proposal white and held by its outline."""
    ol = outlines or OUTLINES["fine"]
    ctx, on = [], []
    for g in view.visible(buildings, pad):
        (on if site.contains(g.representative_point()) else ctx).append(f'<path d="{view.d(g)}"/>')
    for role, g in models:
        if role == "context" and g.intersects(view.bounds):
            ctx.append(f'<path d="{view.d(g)}"/>')
    out = [f'<g fill="{BUILDING}" stroke="{ol.edge}" stroke-width="{ol.edge_w}">' + "".join(ctx) + "</g>",
           f'<g fill="{BUILDING_SITE}" stroke="{ol.site_edge}" stroke-width="{ol.site_edge_w}">' + "".join(on) + "</g>"]
    props = [f'<path d="{view.d(g)}"/>' for role, g in models if role == "proposal" and g.intersects(view.bounds)]
    if props:
        out.append(f'<g id="Proposal" fill="{PROPOSAL}" stroke="{ol.proposal_edge}" stroke-width="{ol.proposal_edge_w}">'
                   + "".join(props) + "</g>")
    return '<g id="Buildings" stroke-linejoin="round" fill-rule="evenodd">' + "".join(out) + "</g>"


def styled(appr):
    """How this Appraisal draws buildings on plans: its outline style and its imported models."""
    return {"outlines": appr.outlines, "models": appr.model_footprints()}


def base_map(view, layers, site, buildings=True, paths=True, built_up=None, outlines=None, models=()):
    """Neutral base: land, water, streets, paths and buildings in greys. Colour arrives with the Themes."""
    out = []
    if built_up if built_up is not None else not buildings:
        out += [f'<path d="{view.d(g)}" fill="{BUILT_UP}" fill-rule="evenodd"/>' for g in view.visible(layers.built_up)]
    out += [f'<path d="{view.d(g)}" fill="{WOOD_BASE}" fill-rule="evenodd"/>' for g in view.visible(layers.wood)]
    out += [f'<path d="{view.d(g)}" fill="{GREEN_BASE}" fill-rule="evenodd"/>' for g in view.visible(layers.green)]
    out.append(f'<g fill="none" stroke="{WATER_BASE}" stroke-width="0.6">'
               + "".join(f'<path d="{view.d(g)}"/>' for g in view.visible([g for _, g in layers.waterways]))
               + "</g>")
    out += [f'<path d="{view.d(g)}" fill="{WATER_BASE}" fill-rule="evenodd"/>' for g in view.visible(layers.water)]
    out.append(f'<g fill="none" stroke="{INK_2}" stroke-width="0.3">'
               + "".join(f'<path d="{view.d(g)}"/>' for g in view.visible(layers.rail)) + "</g>")
    out.append(roads(view, layers.roads))
    if paths:
        out.append(f'<g fill="none" stroke="{PATH_BASE}" stroke-width="0.14" stroke-dasharray="0.7 0.45" '
                   f'stroke-linecap="round">' + "".join(f'<path d="{view.d(g)}"/>' for g in view.visible(layers.paths))
                   + "</g>")
    if buildings:
        out.append(plan_buildings(view, layers.buildings, site, outlines, models))
    return "<g id=\"Base_map\">" + "".join(out) + "</g>"


def merged_named(items):
    """(name, line) pairs -> one longest line per name, so each name is labelled once."""
    by = defaultdict(list)
    for name, line in items:
        if name:
            by[name].append(line)
    for name, ls in by.items():
        m = linemerge(ls)
        yield name, (max(m.geoms, key=lambda g: g.length) if m.geom_type == "MultiLineString" else m)


def road_labels(view, layers, classes=("primary", "secondary", "tertiary", "unclassified", "residential"),
                limit=8, pt=6):
    """Street names in Ink 2 along the longest named streets, for orientation."""
    named = [(n, g) for n, _, c, g in layers.road_names if n and c in classes and g.intersects(view.bounds)]
    pieces = sorted(merged_named(named), key=lambda nl: nl[1].intersection(view.bounds).length, reverse=True)
    return "".join(label_along(view, line, name, pt, INK_2, frac=0.5, weight=400) for name, line in pieces[:limit])


def site_outline(view, boundary, fill_opacity=0.0):
    hue = THEMES["site"].hue
    fill = f'fill="{hue}" fill-opacity="{fill_opacity}"' if fill_opacity else 'fill="none"'
    return (f'<g id="Site"><path d="{view.d(boundary)}" {fill} stroke="{hue}" stroke-width="{LINE["site"]}" '
            f'stroke-linejoin="round"/></g>')


def study_area_edge(view, area):
    return (f'<path d="{view.d(area)}" fill="none" stroke="{INK_2}" stroke-width="0.25" '
            f'stroke-dasharray="0.9 0.6"/>')


def furniture(w, h, strip, scale, key_rows, sections=(), north=True):
    """Key top-left, north point top-right, scale bar bottom-left above the Source Line."""
    out = [key(4, 4, key_rows, sections=sections)]
    if north:
        out.append(north_point(w - 7.5, 7.5))
    if scale:
        out.append(scale_bar(6, h - strip - 4.5, scale))
    return out


def buildings_svg(view, buildings, site, pad=20, outlines=None, models=()):
    """Buildings on top of a Theme (shadows, sun hours), Site buildings a shade darker."""
    return plan_buildings(view, buildings, site, outlines, models, pad)


def key_inline(x, y, rows, gap=6):
    """A one-line key (sample, label, sample, label...) for sheets where a key panel won't fit."""
    from ..render.svg import text_width_mm
    out = []
    for sample, label in rows:
        out.append(sample(x, y))
        out.append(text(x + 11, y + 1.1, label, 7, 400))
        x += 11 + text_width_mm(label, 7) + gap
    return "".join(out)


def caption(x, y, s, pt=7, weight=500, fill=INK, anchor="start"):
    return text(x, y, s, pt, weight, fill, anchor, True)
