"""Climate Themes: sun and shadow (single studies and the standard frame set), sun hours, prevailing wind."""
import math

import contourpy
import numpy as np
import shapely
from shapely.geometry import Polygon

from .. import heights as heights_mod
from .. import shadows, solar, wind
from ..appraisal import NotReady
from ..frames import FRAMES, PLAN_SCALES, fit_scale
from ..render.svg import (MapView, document, group, key, north_point, scale_bar, source_line, text,
                          text_width_mm, veil_outside)
from ..style import INK, INK_2, LINE, PAPER, THEMES, VEIL
from .common import (Diagram, arrow_head, base_map, styled, building_sample, buildings_svg, defs, key_inline, line_sample,
                     site_outline, site_sample, source_sentence, study_area_edge, study_area_sample, tint_sample)
from .plan import Content, Option, PlanTheme

SUN = THEMES["sun"].hue
WIND = THEMES["wind"].hue
SHADOW = (INK, 0.22)
DATE_OPTION = Option("date", "Date", [(v, l) for v, l in solar.STANDARD_DATES], "0621")
TIME_OPTION = Option("time", "Time", [(f"{h:02d}", f"{h:02d}:00") for h in range(7, 20)], "12")


def _date_label(mmdd):
    return dict(solar.STANDARD_DATES)[mmdd]


def sun_at(appr, day, hour):
    lon, lat = appr.lonlat()
    return solar.position(solar.uk_clock_to_utc(day, hour), lat, lon)


def shadow_layers(appr, view, sun):
    """Shadows (Ink tint) with the buildings on top, for one moment."""
    layers = appr.layers("study")
    lon, lat = appr.lonlat()
    hs = appr.heights()
    if not sun.up:
        return [f'<rect x="0" y="0" width="{view.w}" height="{view.h}" fill="{SHADOW[0]}" fill-opacity="{SHADOW[1]}"/>',
                buildings_svg(view, layers.buildings, appr.site.boundary, **styled(appr))]
    reach = view.bounds.buffer(shadows.MAX_SHADOW_M)
    sel = [(b, h.metres) for b, h in zip(layers.buildings, hs) if b.intersects(reach)]
    shade = shadows.cast([b for b, _ in sel], [h for _, h in sel], sun, lon, lat, extra=appr.model_triangles())
    shade = shade.intersection(view.bounds.buffer(view.mpm * 5)) if shade is not None else shade
    return [f'<g id="Shadows"><path d="{view.d(shade)}" fill="{SHADOW[0]}" fill-opacity="{SHADOW[1]}" '
            f'fill-rule="nonzero"/></g>', buildings_svg(view, layers.buildings, appr.site.boundary, **styled(appr))]


def sun_dial(x, y, sun, lon, lat, r=4.5):
    """Where the sun is (a Sun dot on the ring, at its grid bearing) and which way the light goes."""
    if not sun.up:
        return group("Sun_direction", f'<circle cx="{x}" cy="{y}" r="{r}" fill="{PAPER}" fill-opacity="0.92" '
                                      f'stroke="{INK_2}" stroke-width="0.15"/>',
                     text(x, y + 0.8, "Sun down", 6, 500, INK, "middle"))
    a = math.radians(solar.grid_azimuth(sun, lon, lat))
    sx, sy = x + r * math.sin(a), y - r * math.cos(a)
    ex, ey = x - r * 0.55 * math.sin(a), y + r * 0.55 * math.cos(a)
    ang = math.atan2(ey - sy, ex - sx)
    return group("Sun_direction",
                 f'<circle cx="{x}" cy="{y}" r="{r}" fill="{PAPER}" fill-opacity="0.92" stroke="{INK_2}" '
                 f'stroke-width="0.15"/>',
                 f'<line x1="{sx:.2f}" y1="{sy:.2f}" x2="{ex - math.cos(ang) * 1.6:.2f}" y2="{ey - math.sin(ang) * 1.6:.2f}" '
                 f'stroke="{SUN}" stroke-width="0.6"/>',
                 arrow_head(ex, ey, ang, SUN, 1.8, 1.5),
                 f'<circle cx="{sx:.2f}" cy="{sy:.2f}" r="1.2" fill="{SUN}" stroke="{INK}" stroke-width="0.12"/>')


def sun_sample(x, y):
    return (f'<line x1="{x + 1.5}" y1="{y}" x2="{x + 7}" y2="{y}" stroke="{SUN}" stroke-width="0.6"/>'
            f'<circle cx="{x + 1.5}" cy="{y}" r="1.1" fill="{SUN}" stroke="{INK}" stroke-width="0.12"/>'
            + arrow_head(x + 9, y, 0, SUN, 1.8, 1.5))


def sun_words(sun, lon, lat):
    if not sun.up:
        return "Sun below the horizon"
    return f"Sun {sun.elevation:.0f}° above the horizon, from {sun.azimuth:.0f}° (true bearing)"


def heights_note(appr, region):
    """Source Line words and a preview warning about the heights of the buildings in this drawing."""
    hs = [h for b, h in zip(appr.layers("study").buildings, appr.heights()) if b.intersects(region)]
    n = sum(h.estimated for h in hs)
    warn = [f"{n} of the {len(hs)} building heights here are Estimated. Set known heights in the Data step."] \
        if n else []
    return heights_mod.summary(hs), warn


class Shadow(PlanTheme):
    kind = "shadow"
    title = "Sun and shadow"
    buildings = False
    built_up = False
    options = [DATE_OPTION, TIME_OPTION]

    def sources(self, appr, o):
        return ["study"], [], [heights_note(appr, self.extent(appr, o).buffer(150))[0], shadows.NOTE]

    def extent(self, appr, o):
        return appr.site.boundary.buffer(80)

    def draw(self, appr, view, o):
        day = solar.study_date(o["date"])
        hour = int(o["time"])
        sun = sun_at(appr, day, hour)
        lon, lat = appr.lonlat()
        rows = [(building_sample, "Building"), (tint_sample(*SHADOW, 0), "Shadow"), (sun_sample, "Sun direction")]
        head = f"{_date_label(o['date'])} · {solar.clock_label(day, hour)}".upper()
        return Content(layers=shadow_layers(appr, view, sun),
                       labels=[sun_dial(view.w - 7.5, 22, sun, lon, lat)],
                       key_rows=rows, sections=[(head, [sun_words(sun, lon, lat)])], themes={"sun"}, focus="none",
                       notes=heights_note(appr, view.bounds)[1])


class ShadowSet:
    """The standard frame set: 21 March, 21 June, 21 December at 09:00, 12:00 and 15:00, on one sheet."""
    kind = "shadow-set"
    title = "Sun and shadow: standard frames"
    options = []

    def build(self, appr, frame="full"):
        site = appr.require_site()
        w, h = FRAMES[frame]
        notes_line, warn = heights_note(appr, site.boundary.buffer(250))
        sentence, credits = source_sentence(appr, ["study"], [], [notes_line, shadows.NOTE])
        source_svg, strip = source_line(w, h, sentence)
        top, left, bottom, gap = 8, 13, 13, 2.5
        pw = (w - left - 3 - 2 * gap) / 3
        ph = (h - strip - top - bottom - 2 * gap) / 3
        # The largest scale that shows the Site with some surroundings: shrink the margin before the scale
        best = None
        for pad in (50, 35, 20, 8):
            minx, miny, maxx, maxy = site.boundary.buffer(pad).bounds
            try:
                sc = fit_scale(maxx - minx, maxy - miny, (pw, ph), PLAN_SCALES, margin=0.98)
            except ValueError:
                continue
            if best is None or sc < best:
                best = sc
        if best is None:
            raise NotReady(f"Nine frames don't fit a {frame} Frame for this Site. Use the Full Frame.")
        scale = best
        c = site.boundary.centroid
        lon, lat = appr.lonlat()
        layers = appr.layers("study")
        panels = []
        for col, (mmdd, label) in enumerate(solar.STANDARD_DATES):
            day = solar.study_date(mmdd)
            x0 = left + col * (pw + gap)
            panels.append(text(x0 + pw / 2, top - 2.5, label.upper(), 7, 600, INK, "middle"))
            for row, hour in enumerate(solar.STANDARD_TIMES):
                y0 = top + row * (ph + gap)
                if col == 0:
                    panels.append(text(left - 2.5, y0 + ph / 2 + 1, f"{hour:02d}:00", 7, 600, INK, "end"))
                view = MapView((pw, ph), (c.x, c.y), scale)
                appr.require_coverage("study", view.bounds)
                sun = solar.position(solar.uk_clock_to_utc(day, hour), lat, lon)
                cid = f"panel-{col}-{row}"
                body = [base_map(view, layers, site.boundary, buildings=False, built_up=False),
                        *shadow_layers(appr, view, sun),
                        site_outline(view, site.boundary) if (col, row) == (0, 0)
                        else site_outline(view, site.boundary).replace('id="Site"', ""),
                        sun_dial(pw - 5.5, 5.5, sun, lon, lat, r=3.6).replace('id="Sun_direction"', ""),
                        text(2, ph - 2, f"{solar.clock_label(day, hour)} · " +
                             (f"{sun.elevation:.0f}° high" if sun.up else "sun down"), 6, 500, INK, "start", True)]
                panels.append(f'<g transform="translate({x0:.2f} {y0:.2f})"><clipPath id="{cid}"><rect width="{pw:.2f}" '
                              f'height="{ph:.2f}"/></clipPath><g clip-path="url(#{cid})">{"".join(body)}</g>'
                              f'<rect width="{pw:.2f}" height="{ph:.2f}" fill="none" stroke="{INK_2}" '
                              f'stroke-width="0.1"/></g>')
        rows = [(site_sample, "Site"), (building_sample, "Building"), (tint_sample(*SHADOW, 0), "Shadow"),
                (sun_sample, "Sun direction")]
        fy = h - strip - bottom + 6.5
        furniture = [scale_bar(left + 2, fy, scale), north_point(w - 6, fy - 0.5, 3.2),
                     key_inline(left + 75, fy - 1, rows)]
        svg = document(w, h, f"{appr.name} · {self.title}", defs(), group("Frames", *panels),
                       group("Furniture", *furniture), source_svg)
        return Diagram(self.kind, frame, scale, svg, credits, warn, {"sun"})


# ---------------------------------------------------------------- sun hours

HOUR_BANDS = [(0, 2, INK, 0.26, "Under 2 hours"), (2, 4, SUN, 0.12, "2–4 hours"), (4, 6, SUN, 0.24, "4–6 hours"),
              (6, 8, SUN, 0.38, "6–8 hours"), (8, 25, SUN, 0.52, "8 hours or more")]
SUN_HOURS_REACH_M = 120  # coloured across the Site and this far around it
BRE_NOTE = ("Sun hours counted every 10 minutes. BRE guidance (BR 209) looks for at least half of an amenity area "
            "to see 2 hours of sun on 21 March.")


def _filled(gen, lo, hi):
    pts, offs = gen.filled(lo, hi)
    out = []
    for p, o in zip(pts, offs):
        rings = [p[o[i]:o[i + 1]] for i in range(len(o) - 1)]
        if rings and len(rings[0]) >= 4:
            out.append(Polygon(rings[0], [r for r in rings[1:] if len(r) >= 4]))
    return out


class SunHours(PlanTheme):
    kind = "sun-hours"
    title = "Sun hours"
    buildings = False
    built_up = False
    options = [Option("date", "Date", [(v, l) for v, l in solar.STANDARD_DATES], "0321")]

    def sources(self, appr, o):
        return ["study"], [], [heights_note(appr, appr.site.boundary.buffer(400))[0], shadows.NOTE, BRE_NOTE]

    def extent(self, appr, o):
        return appr.site.boundary.buffer(60)

    def grid(self, appr, view, o):
        day = solar.study_date(o["date"])
        lon, lat = appr.lonlat()
        cell = max(1.5, round(view.mpm * 0.8, 1))
        within = appr.site.boundary.buffer(SUN_HOURS_REACH_M)
        b = tuple(round(v) for v in within.intersection(view.bounds).bounds)
        layers = appr.layers("study")
        hs = [hh.metres for hh in appr.heights()]
        fps = [g for _, g in appr.model_footprints()]
        roofs = shapely.union_all(fps) if fps else None
        return appr.cached(("sun-hours", o["date"], b, cell), lambda: shadows.sun_hours(
            layers.buildings, hs, b, day, lat, lon, cell=cell, within=within, extra=appr.model_triangles(),
            extra_roofs=roofs))

    def draw(self, appr, view, o):
        xs, ys, hours = self.grid(appr, view, o)
        gen = contourpy.contour_generator(xs, ys, np.ma.masked_invalid(hours),
                                          fill_type=contourpy.FillType.OuterOffset,
                                          line_type=contourpy.LineType.Separate)
        bands = []
        for lo, hi, colour, op, _ in HOUR_BANDS:
            d = "".join(view.d(p) for p in _filled(gen, lo, hi))
            bands.append(f'<path d="{d}" fill="{colour}" fill-opacity="{op}" fill-rule="evenodd"/>')
        site_g = appr.site.boundary
        two = "".join(view.d(_line(seg).intersection(site_g)) for seg in gen.lines(2.0) if len(seg) > 1)
        within = site_g.buffer(SUN_HOURS_REACH_M)
        layers = [group("Sun_hours", *bands),
                  f'<path d="{view.d(within)}" fill="none" stroke="{INK_2}" stroke-width="0.2" '
                  f'stroke-dasharray="0.9 0.6"/>',
                  f'<path d="{two}" fill="none" stroke="{SUN}" stroke-width="0.5" stroke-linejoin="round"/>',
                  buildings_svg(view, appr.layers("study").buildings, appr.site.boundary, **styled(appr))]
        site = appr.site.boundary
        share = shadows.share_with_sun(xs, ys, hours, site)
        label = _date_label(o["date"])
        lines = [f"{share * 100:.0f}% of the Site's open ground", f"sees 2 hours or more of sun on {label}"] \
            if share is not None else []
        rows = [(tint_sample(c, op, 0), l) for _, _, c, op, l in HOUR_BANDS]
        rows += [(line_sample(SUN, 0.5), "2 hours, on the Site"), (building_sample, "Building"),
                 (lambda x, y: f'<line x1="{x}" y1="{y}" x2="{x + 9}" y2="{y}" stroke="{INK_2}" stroke-width="0.2" '
                               f'stroke-dasharray="0.9 0.6"/>', f"Assessed area ({SUN_HOURS_REACH_M} m round the Site)")]
        return Content(layers=layers, key_rows=rows, sections=[(f"SUN HOURS ON {label.upper()}", lines)],
                       themes={"sun"}, focus="none", notes=heights_note(appr, view.bounds)[1])


def _line(seg):
    from shapely.geometry import LineString
    return LineString(seg)


# ---------------------------------------------------------------- wind

WIND_TINTS = (0.25, 0.5, 0.75, 1.0)


def rose_svg(cx, cy, radius, r, max_total, title=None, rings=True, compass=("N", "E", "S", "W")):
    """A wind rose: petals stacked by speed band, length in proportion to frequency."""
    if max_total <= 0:
        return ""
    out = []
    step = 5 if max_total <= 25 else 10
    if rings:
        for pct in range(step, int(max_total) + 1, step):
            rr = radius * pct / max_total
            out.append(f'<circle cx="{cx}" cy="{cy}" r="{rr:.2f}" fill="none" stroke="{INK_2}" stroke-width="0.1" '
                       f'stroke-dasharray="0.6 0.5"/>')
            out.append(text(cx + rr * 0.72 + 0.6, cy - rr * 0.72 - 0.4, f"{pct}%", 6, 400, INK_2))
    width = math.radians(360 / wind.SECTORS) * 0.82
    for i in range(wind.SECTORS):
        a = math.radians(i * 360 / wind.SECTORS)
        inner = 0.0
        for b in range(len(wind.SPEED_BANDS)):
            v = r.freq[i, b]
            if v <= 0:
                continue
            outer = inner + v
            r0, r1 = radius * inner / max_total, radius * outer / max_total
            pts = []
            for ang, rad in ((a - width / 2, r0), (a + width / 2, r0), (a + width / 2, r1), (a - width / 2, r1)):
                pts.append((cx + rad * math.sin(ang), cy - rad * math.cos(ang)))
            out.append(f'<path d="M{pts[0][0]:.2f},{pts[0][1]:.2f}L{pts[1][0]:.2f},{pts[1][1]:.2f}'
                       f'L{pts[2][0]:.2f},{pts[2][1]:.2f}L{pts[3][0]:.2f},{pts[3][1]:.2f}Z" fill="{WIND}" '
                       f'fill-opacity="{WIND_TINTS[b]}" stroke="{PAPER}" stroke-width="0.08"/>')
            inner = outer
    for lbl, ang in (("N", 0), ("E", 90), ("S", 180), ("W", 270)):
        if lbl not in compass:
            continue
        a = math.radians(ang)
        out.append(text(cx + (radius + 3) * math.sin(a), cy - (radius + 3) * math.cos(a) + 1, lbl, 7, 600, INK,
                        "middle"))
    out.append(f'<circle cx="{cx}" cy="{cy}" r="0.5" fill="{INK}"/>')
    if title:
        out.append(text(cx, cy - radius - 7, title, 7, 600, INK, "middle"))
    return "".join(out)


class WindRose:
    """Prevailing wind: arrows to the Site from the most frequent directions, the annual rose and the seasons."""
    kind = "wind"
    title = "Prevailing wind"
    options = []

    def build(self, appr, frame="full"):
        site = appr.require_site()
        rec = appr.wind()
        w, h = FRAMES[frame]
        lon, lat = appr.lonlat()
        turn = solar.grid_convergence(round(lon, 3), round(lat, 3))
        annual = wind.rose(rec, turn=turn)
        seasons = {n: wind.rose(rec, months=m, turn=turn) for n, m in wind.SEASONS.items()}
        has_seasons = all(s.n > 200 for s in seasons.values())
        sentence, credits = source_sentence(appr, ["study"], [rec.credit()],
                                            [f"{annual.n:,} hourly readings.", wind.NOTE])
        source_svg, strip = source_line(w, h, sentence)
        portrait = w < h * 1.3
        mw = w if portrait else w * 0.56
        mh = (h - strip) * (0.55 if portrait else 1.0)

        # Map panel
        area = appr.study_area
        scale = None
        for extent in (area, site.boundary.buffer(150)):  # the Study Area if it fits, else close to the Site
            minx, miny, maxx, maxy = extent.bounds
            try:
                scale = fit_scale(maxx - minx, maxy - miny, (mw, mh), PLAN_SCALES)
                break
            except ValueError:
                continue
        if scale is None:
            raise NotReady("The map doesn't fit this Frame at a plan scale. Use a larger Frame.")
        c = area.centroid
        view = MapView((mw, mh), (c.x, c.y), scale)
        appr.require_coverage("study", view.bounds)
        arrows = []
        prevailing = annual.prevailing(3)
        top = prevailing[0][1] if prevailing else 1
        sc = site.boundary.centroid
        sx, sy = view.xy(sc.x, sc.y)
        reach = min(mw, mh) * 0.42
        for i, pct in prevailing:
            frm = math.radians(i * 360 / wind.SECTORS)
            x0, y0 = sx + reach * math.sin(frm), sy - reach * math.cos(frm)
            x1, y1 = sx + reach * 0.32 * math.sin(frm), sy - reach * 0.32 * math.cos(frm)
            sw = 0.7 + 1.8 * pct / top
            ang = math.atan2(y1 - y0, x1 - x0)
            arrows.append(f'<line x1="{x0:.2f}" y1="{y0:.2f}" x2="{x1 - math.cos(ang) * 2:.2f}" '
                          f'y2="{y1 - math.sin(ang) * 2:.2f}" stroke="{WIND}" stroke-width="{sw:.2f}"/>')
            arrows.append(arrow_head(x1, y1, ang, WIND, 2.6 + sw, 2.2 + sw))
            arrows.append(text(x0 + 3 * math.sin(frm), y0 - 3 * math.cos(frm) + 1,
                               f"{wind.SECTOR_NAMES[i]} · {pct:.0f}%", 7, 600, WIND, "middle", True))
        arrow_sample = (lambda x, y: f'<line x1="{x}" y1="{y}" x2="{x + 6.5}" y2="{y}" stroke="{WIND}" '
                                     f'stroke-width="1.2"/>' + arrow_head(x + 9, y, 0, WIND, 3, 2.6))
        map_key = key(4, 4, [(site_sample, "Site"), (study_area_sample, f"Study Area ({appr.study_distance} m)"),
                             (arrow_sample, "Prevailing wind")],
                      sections=[("", ["Arrow width shows how often", "the wind comes from there"])])
        map_body = [base_map(view, appr.layers("study"), site.boundary, **styled(appr)),
                    veil_outside(view, area, VEIL), study_area_edge(view, area),
                    site_outline(view, site.boundary), group("Prevailing_wind", *arrows), map_key,
                    north_point(mw - 7.5, 7.5), scale_bar(6, mh - 4.5, scale)]
        map_panel = (f'<g id="Map"><clipPath id="map-panel"><rect width="{mw:.2f}" height="{mh:.2f}"/></clipPath>'
                     f'<g clip-path="url(#map-panel)">{"".join(map_body)}</g></g>')

        # Roses: the year large with the speed key beside it, the four seasons in a row beneath
        rx0 = 4 if portrait else mw + 6
        ry0 = mh + 4 if portrait else 4
        rw = w - rx0 - 4
        rh = h - strip - ry0 - 3
        roses, legend = [], []
        biggest = max(annual.sector_totals().max(), 1)
        key_w = 34
        seasons_on = has_seasons and rh >= 100
        small_r = min(rw / 8 - 3, 15) if seasons_on else 0
        season_h = 2 * small_r + 26 if seasons_on else 0
        big_r = max(8, min((rh - season_h - 24) / 2, (rw - key_w - 14) / 2))
        block = 10 + 2 * big_r + 8 + season_h          # centre the whole set of roses in the column
        top = ry0 + max(0, (rh - block) / 2)
        bx, by = rx0 + (rw - key_w) / 2, top + 10 + big_r
        roses.append(rose_svg(bx, by, big_r, annual, biggest, "ALL YEAR"))
        if seasons_on:
            smax = max(max(s_.sector_totals().max() for s_ in seasons.values()), 1)
            sy = by + big_r + 8 + 16 + small_r
            for k, (name, s_) in enumerate(seasons.items()):
                cx = rx0 + rw * (k + 0.5) / 4
                roses.append(rose_svg(cx, sy, small_r, s_, smax, name.upper(), rings=False, compass=("N",)))
        krows = [(tint_sample(WIND, WIND_TINTS[b], 0), wind.BAND_LABELS[b]) for b in range(len(wind.SPEED_BANDS))]
        kx = rx0 + rw - key_w
        ky = by - 5.2 * (len(krows) + 2) / 2
        legend.append(text(kx, ky, "WIND SPEED", 7, 600))
        for j, (sample, label) in enumerate(krows):
            legend += [sample(kx, ky + 4.5 + j * 5.2), text(kx + 11, ky + 5.6 + j * 5.2, label, 7, 400)]
        legend.append(text(kx, ky + 6.6 + len(krows) * 5.2, f"Calm {annual.calm:.0f}% of the time", 7, 400, INK_2))
        if rec.station or rec.period:
            legend.append(text(kx, ky + 10.2 + len(krows) * 5.2,
                               (rec.station + ", " if rec.station else "") + rec.period, 7, 400, INK_2))
        svg = document(w, h, f"{appr.name} · {self.title}", defs(), map_panel, group("Wind_roses", *roses),
                       group("Key", *legend), source_svg)
        return Diagram(self.kind, frame, scale, svg, credits, [], {"wind"})
