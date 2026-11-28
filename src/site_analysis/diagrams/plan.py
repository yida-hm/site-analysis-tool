"""The shape every plan Diagram shares, so each Theme only says what it shows.

A Theme defines four things: its sources (for the Source Line), the extent it must show, what it draws in a
given MapView, and its options. `build` fits the extent to a true scale in the Frame, draws the neutral base,
the spotlight, the Theme, the Site and the furniture, in that order. The same `draw` also fills a panel of
the 4-up page.
"""
from dataclasses import dataclass, field

from ..appraisal import NotReady
from ..frames import FRAMES, PLAN_SCALES, fit_scale
from ..render.svg import MapView, document, group, key_size, source_line, veil_outside
from ..style import VEIL
from .common import (Diagram, base_map, styled, defs, furniture, road_labels, site_outline, site_sample, source_sentence,
                     study_area_edge, study_area_sample)


@dataclass
class Option:
    name: str
    label: str
    choices: list            # [(value, label)]; values are strings
    default: str

    def describe(self):
        return {"name": self.name, "label": self.label, "default": self.default,
                "choices": [{"value": v, "label": l} for v, l in self.choices]}


@dataclass
class Content:
    layers: list = field(default_factory=list)    # above the base and spotlight, under the Site
    labels: list = field(default_factory=list)    # above the Site
    key_rows: list = field(default_factory=list)
    sections: list = field(default_factory=list)  # (title, [lines]) under the key rows
    themes: set = field(default_factory=set)      # Theme keys used (House Style: at most three)
    focus: object = None                          # geometry to spotlight; None = Study Area
    notes: list = field(default_factory=list)     # shown beside the preview, e.g. Estimated values
    under_veil: bool = False                      # True: the spotlight fades the Theme outside the focus too


class PlanTheme:
    kind = ""
    title = ""
    scales = PLAN_SCALES
    base = "study"           # snapshot profile the base map comes from; None for no base
    buildings = True
    base_paths = True
    street_names = True
    built_up = None          # None: shade built-up land only when buildings aren't drawn
    options = []

    # -- what a Theme overrides
    def sources(self, appr, o):
        """(snapshot profiles, extra credits, notes) for the Source Line."""
        return [self.base], [], []

    def extent(self, appr, o):
        return appr.study_area

    def draw(self, appr, view, o):
        return Content()

    # -- shared
    def resolve(self, opts):
        o = {opt.name: opt.default for opt in self.options}
        for opt in self.options:
            v = opts.get(opt.name)
            if v is None or v == "":
                continue
            v = str(v)
            if v not in [c for c, _ in opt.choices]:
                raise ValueError(f"{opt.label}: {v} is not one of the choices.")
            o[opt.name] = v
        return o

    def fitted_view(self, appr, frame, strip, o):
        w, h = FRAMES[frame]
        ext = self.extent(appr, o)
        minx, miny, maxx, maxy = ext.bounds
        try:
            scale = fit_scale(maxx - minx, maxy - miny, (w, h - strip), self.scales)
        except ValueError:
            raise NotReady(f"This {self.title} Diagram ({max(maxx - minx, maxy - miny):,.0f} m across) is too large "
                           f"for a {frame} Frame at 1:{self.scales[-1]:,}. Use a larger Frame or reduce the "
                           f"study distance.") from None
        view = MapView((w, h), ((minx + maxx) / 2, (miny + maxy) / 2), scale, anchor_mm=(w / 2, (h - strip) / 2))
        return view, scale

    def base_svg(self, appr, view):
        if not self.base:
            return ""
        layers = appr.layers(self.base)
        out = base_map(view, layers, appr.site.boundary, buildings=self.buildings and self.base == "study",
                       paths=self.base_paths, built_up=self.built_up, **styled(appr))
        if self.street_names:
            out += group("Street_names", road_labels(view, layers))
        return out

    def build(self, appr, frame="full", **opts):
        o = self.resolve(opts)
        site = appr.require_site()
        w, h = FRAMES[frame]
        profiles, extra, notes = self.sources(appr, o)
        sentence, credits = source_sentence(appr, [p for p in profiles if p], extra, notes)
        source_svg, strip = source_line(w, h, sentence)
        view, scale = self.fitted_view(appr, frame, strip, o)
        if self.base:
            appr.require_coverage(self.base, view.bounds)
        c = self.draw(appr, view, o)
        if isinstance(c.focus, str):  # "none": no spotlight (shadow studies show the ground as it is)
            focus = ""
        else:
            focus_geom = c.focus if c.focus is not None else appr.study_area
            focus = group("Spotlight", veil_outside(view, focus_geom, VEIL),
                          study_area_edge(view, focus_geom) if c.focus is None else "")
        rows = [(site_sample, "Site"), *c.key_rows]
        if c.focus is None:
            rows.append((study_area_sample, f"Study Area ({appr.study_distance} m)"))
        title = f"{appr.name} · {self.title}"
        theme = group(self.kind.replace("-", "_").title(), *c.layers)
        svg = document(w, h, title, defs(), self.base_svg(appr, view),
                       *((theme, focus) if c.under_veil else (focus, theme)),
                       site_outline(view, site.boundary), group("Labels", *c.labels),
                       group("Furniture", *furniture(w, h, strip, scale, rows, c.sections)), source_svg)
        d = Diagram(self.kind, frame, scale, svg, credits, c.notes)
        d.themes = c.themes
        return d


def key_box(rows, sections=()):
    """The key's footprint in Frame mm, so labels can keep clear of it."""
    from shapely.geometry import box
    kw, kh = key_size([(None, "Site"), *rows, (None, "Study Area (500 m)")], sections)
    return box(0, 0, 4 + kw + 2, 4 + kh + 2)
