"""Figure-ground: every building in Ink on white, so the grain of the place reads at a glance."""
from ..appraisal import NotReady
from ..frames import FRAMES, PLAN_SCALES, fit_scale
from ..render.svg import MapView, document, group, source_line, veil_outside
from ..style import INK, VEIL, WATER_BASE
from .common import (Diagram, furniture, ink_square, site_outline, site_sample, source_sentence,
                     study_area_edge, study_area_sample)


def build(appr, frame="full"):
    site = appr.require_site()
    layers = appr.layers("study")
    w, h = FRAMES[frame]
    area = appr.study_area
    sentence, credits = source_sentence(appr, ["study"])
    source_svg, strip = source_line(w, h, sentence)
    minx, miny, maxx, maxy = area.bounds
    try:
        scale = fit_scale(maxx - minx, maxy - miny, (w, h - strip), PLAN_SCALES)
    except ValueError:
        raise NotReady(f"The Study Area ({max(maxx - minx, maxy - miny):,.0f} m across) is too large for a {frame} "
                       f"Frame at 1:{PLAN_SCALES[-1]:,}. Reduce the study distance or use a larger Frame.") from None
    c = area.centroid
    view = MapView((w, h), (c.x, c.y), scale, anchor_mm=(w / 2, (h - strip) / 2))
    appr.require_coverage("study", view.bounds)

    water = "".join(f'<path d="{view.d(g)}"/>' for g in view.visible(layers.water))
    buildings = "".join(f'<path d="{view.d(g)}"/>' for g in view.visible(layers.buildings, 20))
    base = group("Base_map",
                 f'<g id="Water" fill="{WATER_BASE}" fill-rule="evenodd">{water}</g>',
                 f'<g id="Buildings" fill="{INK}" fill-rule="evenodd">{buildings}</g>')
    focus = group("Study_area", veil_outside(view, area, VEIL), study_area_edge(view, area))
    rows = [(site_sample, "Site"), (ink_square, "Building"),
            (study_area_sample, f"Study Area ({appr.study_distance} m)")]
    svg = document(w, h, f"{appr.name} · Figure-ground", base, focus, site_outline(view, site.boundary),
                   group("Furniture", *furniture(w, h, strip, scale, rows)), source_svg)
    return Diagram("figure-ground", frame, scale, svg, credits)
