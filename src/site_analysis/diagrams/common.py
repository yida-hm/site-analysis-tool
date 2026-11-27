"""What every Diagram shares: the result type, the Source Line wording, and the standard furniture."""
from dataclasses import dataclass, field

from .. import geo
from ..render.svg import key, nice_date, north_point, scale_bar
from ..style import INK, INK_2, LINE, THEMES


@dataclass
class Diagram:
    kind: str
    frame: str
    scale: int
    svg: str
    sources: list = field(default_factory=list)


def source_sentence(appr, profiles):
    credits = []
    for p in profiles:
        snap = appr.snapshot(p)
        c = f"{snap.credit}, retrieved {nice_date(snap.retrieved)}"
        if c not in credits:
            credits.append(c)
    s = appr.require_site()
    origin = "drawn in the Site Analysis Tool" if s.source == "drawn" else f"imported from {s.source}"
    out = f"Source: {'; '.join(credits)}. Site boundary {origin}. North point shows grid north."
    if geo.datum_accuracy_m() > 0.1:
        out += f" Positions converted without the OSTN15 grid (±{geo.datum_accuracy_m():.0f} m)."
    return out, credits


def site_sample(x, y):
    return f'<line x1="{x}" y1="{y}" x2="{x + 9}" y2="{y}" stroke="{THEMES["site"].hue}" stroke-width="{LINE["site"]}"/>'


def study_area_sample(x, y):
    return (f'<line x1="{x}" y1="{y}" x2="{x + 9}" y2="{y}" stroke="{INK_2}" stroke-width="0.25" '
            f'stroke-dasharray="0.9 0.6"/>')


def study_area_edge(view, area):
    return (f'<path d="{view.d(area)}" fill="none" stroke="{INK_2}" stroke-width="0.25" '
            f'stroke-dasharray="0.9 0.6"/>')


def site_outline(view, boundary, fill_opacity=0.0):
    hue = THEMES["site"].hue
    fill = f'fill="{hue}" fill-opacity="{fill_opacity}"' if fill_opacity else 'fill="none"'
    return (f'<g id="Site"><path d="{view.d(boundary)}" {fill} stroke="{hue}" stroke-width="{LINE["site"]}" '
            f'stroke-linejoin="round"/></g>')


def furniture(w, h, strip, scale, key_rows):
    """Key top-left, north point top-right, scale bar bottom-left above the Source Line."""
    return [key(4, 4, key_rows), north_point(w - 7.5, 7.5), scale_bar(6, h - strip - 4.5, scale)]


def ink_square(x, y):
    return f'<rect x="{x + 2}" y="{y - 1.8}" width="4.5" height="3.6" fill="{INK}"/>'
