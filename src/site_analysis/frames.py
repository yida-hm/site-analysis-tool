"""Frames (exact export sizes on the HM A3 report grid) and standard scales."""

FRAMES = {  # (width, height) in mm
    "full": (299, 186),
    "half": (198, 185),
    "half-short": (198, 143),
    "single": (97, 83),
    "16:9": (320, 180),
    "four-up": (400, 92),  # the 4-up page: four Single Frames across the four columns, with a Source Line
}

PLAN_SCALES = (500, 1250, 2500, 5000, 10000)
LOCATION_SCALES = (25000, 50000)

_STEPS = {  # scale bar divisions in metres, chosen to print 25-60mm long
    500: (0, 5, 10, 25),
    1250: (0, 10, 25, 50),
    2500: (0, 25, 50, 100),
    5000: (0, 50, 100, 200),
    10000: (0, 100, 250, 500),
    25000: (0, 250, 500, 1000),
    50000: (0, 500, 1000, 2000),
}


def metres_to_mm(metres, scale):
    return metres / scale * 1000.0


def fit_scale(width_m, height_m, frame, scales=PLAN_SCALES, margin=0.92):
    """The most detailed standard scale at which an extent fits inside the Frame (with a margin)."""
    fw, fh = frame
    for s in sorted(scales):
        if metres_to_mm(width_m, s) <= fw * margin and metres_to_mm(height_m, s) <= fh * margin:
            return s
    raise ValueError(f"{width_m:.0f} x {height_m:.0f} m does not fit a {fw} x {fh} mm Frame at any standard scale")


def scale_bar_steps(scale):
    return _STEPS[scale]


def scale_label(scale, paper="A3"):
    n = f"{scale:,}".replace(",", " ") if scale >= 10000 else str(scale)
    return f"1:{n} @ {paper}"
