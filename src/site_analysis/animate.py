"""Animations: MP4 videos at 1920 × 1080 (the 16:9 Frame), drawn frame by frame in the House Style.

- Shadow time-lapse: the shadows of a day, sunrise to sunset, with a clock.
- Orbit: the massing model turning once.
- Themes building up: the Site, then each Movement Theme arriving on the plan in turn.

Frames are SVG, rendered by headless Edge (so HK Grotesk Pro is exact) and encoded with ffmpeg.
"""
import json
import math
import subprocess
from datetime import timedelta

import numpy as np
from shapely.geometry import box

from . import shadows, solar
from .appraisal import NotReady
from .frames import FRAMES, PLAN_SCALES, fit_scale
from .render.browser import Browser
from .render.svg import MapView, document, group, source_line, text, veil_outside
from .style import INK, INK_2, PAPER, VEIL

FPS = 25
PX = (1920, 1080)
FRAME = "16:9"


class AnimationProblem(RuntimeError):
    pass


def ffmpeg_exe():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # noqa: BLE001
        raise AnimationProblem("The video encoder (ffmpeg) isn't installed. Run: pip install imageio-ffmpeg") from exc


class Encoder:
    def __init__(self, path, fps=FPS):
        self.path = path
        self.proc = subprocess.Popen(
            [ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "png",
             "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium",
             "-movflags", "+faststart", str(path)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        self.count = 0

    def add(self, png, repeat=1):
        for _ in range(repeat):
            self.proc.stdin.write(png)
            self.count += 1

    def close(self):
        self.proc.stdin.close()
        err = self.proc.stderr.read().decode(errors="replace")
        if self.proc.wait() != 0:
            raise AnimationProblem(f"The video couldn't be encoded: {err.strip()[:300]}")


# ---------------------------------------------------------------- shadow time-lapse

def _clock(x, y, label, sub):
    return (f'<g id="Clock"><rect x="{x - 40}" y="{y - 7}" width="44" height="13" fill="{PAPER}" fill-opacity="0.92"/>'
            + text(x, y, label, 14, 500, INK, "end") + text(x, y + 4.5, sub, 7, 400, INK_2, "end") + "</g>")


def shadow_day(appr, browser, enc, date="0621", step_min=6, progress=lambda m: None):
    from .diagrams.climate import Shadow, shadow_layers, sun_dial
    day = solar.study_date(date)
    lon, lat = appr.lonlat()
    rise_set = solar.sunrise_sunset(day, lat, lon)
    if rise_set is None:
        raise NotReady("The sun doesn't rise and set on that day here.")
    rise, sset = rise_set
    theme = Shadow()
    d = theme.build(appr, FRAME, date=date, time="12")
    w, h = FRAMES[FRAME]
    # The same view the Diagram used, to redraw only the shadows each frame
    view, _ = theme.fitted_view(appr, FRAME, _strip_of(d.svg, h), {"date": date, "time": "12"})
    # The key's fixed '21 JUNE · 12:00' heading would contradict the moving clock: take it out
    import re
    from .diagrams.climate import _date_label, sun_words
    head = f"{_date_label(date)} · {solar.clock_label(day, 12)}".upper()
    words = sun_words(solar.position(solar.uk_clock_to_utc(day, 12), lat, lon), lon, lat)
    base = d.svg
    for s_ in (head, words):
        base = re.sub(r"<text[^>]*>" + re.escape(s_) + "</text>", "", base)
    base = base.replace("</svg>", _clock(w - 16, 24, "", "") + "</svg>")
    browser.show_svg(base)
    t = rise + timedelta(minutes=10)
    times = []
    while t <= sset - timedelta(minutes=10):
        times.append(t)
        t += timedelta(minutes=step_min)
    for i, t in enumerate(times):
        sun = solar.position(t, lat, lon)
        layers = shadow_layers(appr, view, sun)
        local = t + (timedelta(hours=1) if solar.is_bst(t) else timedelta())
        zone = "BST" if solar.is_bst(t) else "GMT"
        dial = sun_dial(w - 7.5, 22, sun, lon, lat)
        clock = _clock(w - 16, 40, f"{local:%H:%M}", f"{zone} · sun {sun.elevation:.0f}° high")
        browser.evaluate(
            "(()=>{const s=document.querySelector('svg');"
            f"const th=s.querySelector('#Shadow');if(th)th.innerHTML={json.dumps(''.join(layers))};"
            f"const d=s.querySelector('#Sun_direction');if(d)d.outerHTML={json.dumps(dial)};"
            f"const c=s.querySelector('#Clock');if(c)c.outerHTML={json.dumps(clock)};"
            "return new Promise(r=>requestAnimationFrame(()=>r(1)))})()")
        enc.add(browser.screenshot())
        if i % 10 == 0:
            progress(f"Frame {i + 1} of {len(times)}")
    if times:
        enc.add(browser.screenshot(), repeat=FPS)  # hold the last frame for a second


def _strip_of(svg, h):
    """Height of the Source Line strip in a Diagram's SVG (its white panel)."""
    import re
    m = re.search(r'<g id="Source_line" ><rect x="0" y="([\d.]+)"', svg)
    return h - float(m.group(1)) if m else 8.0


# ---------------------------------------------------------------- orbit

def orbit(appr, browser, enc, seconds=10, exaggeration=2.0, progress=lambda m: None):
    from .diagrams.three_d import north_arrow, model_scene, projected_north, _notes, building_rows
    from .diagrams.common import source_sentence, site_sample, building_sample, defs
    from .render.scene import Camera, Fit, render
    from .render.svg import key
    w, h = FRAMES[FRAME]
    half = float(min(appr.study_distance, 400))
    sc, info = model_scene(appr, half, exaggeration, step=max(8.0, 2 * half / 60))
    notes, _ = _notes(appr, info["dem"], exaggeration, half)
    extra = [info["dem"].credit] if info["dem"] is not None else []
    sentence, _ = source_sentence(appr, ["study"], extra, notes)
    source_svg, strip = source_line(w, h, sentence)
    cx, cy = info["centre"]
    target = (cx, cy, info["zmin"])
    pts = sc.points()
    area = (70, 6, w - 6, h - strip - 4)
    ks = [Fit(Camera(target, a, 30.0, "axo"), pts, area).k for a in range(0, 360, 30)]
    k = min(ks)
    rows = [(site_sample, "Site"), *building_rows(appr)]
    n = int(seconds * FPS)
    for i in range(n):
        az = (225 + 360 * i / n) % 360
        cam = Camera(target, az, 30.0, "axo")
        fit = Fit(cam, pts, area)
        fit.k = k
        x0, y0, _ = cam.project(np.array([target]))
        fit.ox = (area[0] + area[2]) / 2 - x0[0] * k
        fit.oy = (area[1] + area[3]) / 2 + y0[0] * k
        body = render(sc, fit)
        ang = projected_north(fit, target)
        svg = document(w, h, f"{appr.name} · Orbit", defs(), group("Model", body),
                       group("Furniture", key(4, 4, rows), north_arrow(w - 8, 8, ang)), source_svg)
        browser.show_svg(svg)
        enc.add(browser.screenshot())
        if i % 10 == 0:
            progress(f"Frame {i + 1} of {n}")


# ---------------------------------------------------------------- Themes building up

def build_up(appr, browser, enc, progress=lambda m: None):
    from .diagrams import movement
    from .diagrams.common import (base_map, defs, road_labels, site_outline, styled, study_area_edge)
    w, h = FRAMES[FRAME]
    site = appr.require_site().boundary
    area = appr.study_area
    sentence = ("Source: © OpenStreetMap contributors (ODbL); NaPTAN, Department for Transport (OGL). "
                "Isochrones: walking at 4.8 km/h on the street and path network. North point shows grid north.")
    source_svg, strip = source_line(w, h, sentence)
    minx, miny, maxx, maxy = area.bounds
    try:
        scale = fit_scale(maxx - minx, maxy - miny, (w, h - strip), PLAN_SCALES)
    except ValueError:
        raise NotReady("The Study Area is too large for a 16:9 Frame at a plan scale.") from None
    view = MapView((w, h), ((minx + maxx) / 2, (miny + maxy) / 2), scale, anchor_mm=(w / 2, (h - strip) / 2))
    appr.require_coverage("study", view.bounds)
    layers = appr.layers("study")
    steps = []

    def step(title, *svg):
        steps.append((title, "".join(svg)))

    step("The Site", site_outline(view, site))
    step("Study Area", veil_outside(view, area, VEIL), study_area_edge(view, area))
    try:
        iso = movement.Isochrones().draw(appr, view, {})
        step("Walking distance", *iso.layers)
    except NotReady:
        pass
    try:
        pt = movement.PublicTransport().draw(appr, view, {})
        step("Public transport", *pt.layers[2:])
    except NotReady:
        pass
    try:
        fp = movement.Footpaths().draw(appr, view, {})
        step("Footpaths and cycle routes", *fp.layers)
    except NotReady:
        pass
    from .render.svg import north_point, scale_bar
    groups = [f'<g id="step-{i}" opacity="0">{svg}</g>' for i, (_, svg) in enumerate(steps)]
    titles = "".join(text(6, 12 + 6 * i, f"{i + 1}  {t}", 9, 500, INK, "start", True,
                          f'id="title-{i}" opacity="0"') for i, (t, _) in enumerate(steps))
    svg = document(w, h, f"{appr.name} · Themes", defs(),
                   base_map(view, layers, site, **styled(appr)), group("Street_names", road_labels(view, layers)),
                   *groups, group("Titles", titles),
                   group("Furniture", north_point(w - 7.5, 7.5), scale_bar(6, h - strip - 4.5, scale)), source_svg)
    browser.show_svg(svg)
    fade, hold = int(FPS * 0.8), int(FPS * 1.6)
    dimmed = set()
    enc.add(browser.screenshot(), repeat=FPS)
    themes_from = 2  # steps 0 and 1 are the Site and Study Area, which stay at full strength
    for i in range(len(steps)):
        for f in range(1, fade + 1):
            op = f / fade
            dim = 1 - 0.6 * op  # earlier Themes step back as the new one arrives, so each reads in turn
            js = "".join(f"s.querySelector('#step-{j}').setAttribute('opacity','{dim:.3f}');"
                         for j in range(themes_from, i) if i >= themes_from and j not in dimmed)
            browser.evaluate(f"(()=>{{const s=document.querySelector('svg');{js}"
                             f"s.querySelector('#step-{i}').setAttribute('opacity','{op:.3f}');"
                             f"s.querySelectorAll('[id=\"title-{i}\"]').forEach(e=>e.setAttribute('opacity','{op:.3f}'));"
                             "return new Promise(r=>requestAnimationFrame(()=>r(1)))})()")
            enc.add(browser.screenshot())
        dimmed.update(range(themes_from, i))
        enc.add(browser.screenshot(), repeat=hold)
        progress(f"Theme {i + 1} of {len(steps)}")
    enc.add(browser.screenshot(), repeat=FPS * 2)


# ---------------------------------------------------------------- registry

KINDS = {
    "shadow-day": ("Shadow time-lapse", [("date", "Date", [("0321", "21 March"), ("0621", "21 June"),
                                                          ("1221", "21 December")], "0621")]),
    "orbit": ("Orbit of the massing model", []),
    "build-up": ("Themes building up", []),
}


def describe():
    return [{"kind": k, "label": label,
             "options": [{"name": n, "label": l, "default": d, "choices": [{"value": v, "label": vl} for v, vl in c]}
                         for n, l, c, d in opts]} for k, (label, opts) in KINDS.items()]


def make(appr, kind, progress=lambda m: None, **opts):
    if kind not in KINDS:
        raise ValueError(f"Unknown Animation: {kind}")
    appr.require_site()
    suffix = "-".join(str(v) for v in opts.values() if v)
    path = appr.exports_dir / (f"animation-{kind}" + (f"-{suffix}" if suffix else "") + ".mp4")
    progress("Starting the renderer")
    with Browser(*PX, timeout=120) as browser:
        browser.goto("about:blank", settle=0.2)
        enc = Encoder(path)
        try:
            if kind == "shadow-day":
                shadow_day(appr, browser, enc, date=opts.get("date") or "0621", progress=progress)
            elif kind == "orbit":
                orbit(appr, browser, enc, progress=progress)
            else:
                build_up(appr, browser, enc, progress=progress)
        finally:
            enc.close()
    progress(f"Saved {path.name}")
    return path
