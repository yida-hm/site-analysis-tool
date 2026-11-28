"""Every Diagram the tool makes, with the options the app offers for each."""
from dataclasses import dataclass, field

from . import climate, figure_ground, location, movement, pages, synthesis, three_d, topography
from ..frames import FRAMES
from .plan import Option


@dataclass
class Spec:
    kind: str
    label: str
    build: object             # build(appr, frame="full", **options) -> Diagram
    options: list = field(default_factory=list)
    group: str = "Plan"       # Plan | 3D | Page
    frames: list = field(default_factory=lambda: [f for f in FRAMES if f != "four-up"])

    def describe(self):
        return {"kind": self.kind, "label": self.label, "group": self.group, "frames": self.frames,
                "options": [o.describe() for o in self.options]}

    def resolve(self, opts):
        o = {opt.name: opt.default for opt in self.options}
        for opt in self.options:
            v = opts.get(opt.name)
            if v not in (None, ""):
                if str(v) not in [c for c, _ in opt.choices]:
                    raise ValueError(f"{opt.label}: {v} is not one of the choices.")
                o[opt.name] = str(v)
        return o


def _location(appr, frame="full", scale="25000"):
    return location.build(appr, frame=frame, scale=int(scale))


def _theme(cls, group="Plan", frames=None):
    t = cls()
    spec = Spec(t.kind, t.title, t.build, t.options, group)
    if frames:
        spec.frames = frames
    return spec


SPECS = [
    Spec("location", "Location", _location,
         [Option("scale", "Scale", [("25000", "1:25 000"), ("50000", "1:50 000")], "25000")]),
    Spec("figure-ground", "Figure-ground", figure_ground.build),
    _theme(movement.Isochrones),
    _theme(movement.PublicTransport),
    _theme(movement.Footpaths),
    _theme(climate.Shadow),
    _theme(climate.ShadowSet, "Sheet"),
    _theme(climate.SunHours),
    _theme(climate.WindRose, "Sheet"),
    _theme(topography.Topography),
    _theme(synthesis.Constraints),
    _theme(synthesis.ConstraintsOpportunities),
    _theme(synthesis.Survey, "Survey"),  # needs an imported Survey, so not part of the every-Diagram checks
    _theme(three_d.Massing, "3D"),
    _theme(three_d.Perspective, "3D"),
    _theme(three_d.Exploded, "3D"),
    _theme(pages.Historic, "Historic"),  # needs a historic map, so not part of the every-Diagram checks
    _theme(pages.FourUp, "Page", frames=["four-up"]),
]
BY_KIND = {s.kind: s for s in SPECS}
BUILDERS = {s.kind: s.build for s in SPECS}


def build(appr, kind, frame="full", **opts):
    spec = BY_KIND.get(kind)
    if spec is None:
        raise ValueError(f"Unknown Diagram: {kind}")
    return spec.build(appr, frame=frame, **spec.resolve(opts))


def stem(kind, frame, scale, opts):
    """Export file name: kind, Frame, scale and any options, so variants never overwrite each other."""
    spec = BY_KIND[kind]
    o = spec.resolve(opts)
    extra = [str(o[opt.name]).replace(":", "").replace(" ", "") for opt in spec.options if opt.name != "scale"]
    return "-".join([kind, frame.replace(":", "x")] + ([f"1to{scale}"] if scale else []) + extra)
