"""SVG building blocks: placing BNG geometry in a Frame at a true scale, House Style text, and the
furniture every Diagram carries (north point, scale bar, key, Source Line).

Top-level groups carry ids, which Illustrator turns into named layers.
"""
import math
from datetime import date

from shapely.geometry import box

from .. import frames
from ..style import FONTS, HALO_MM, INK, INK_2, LINE, PAPER, PT


class MapView:
    """Maps British National Grid metres onto a Frame in mm. Map up is grid north."""

    def __init__(self, size_mm, centre, scale, anchor_mm=None):
        self.w, self.h = size_mm
        self.cx, self.cy = centre
        self.scale = scale
        self.mpm = scale / 1000.0  # metres per printed mm
        self.ax, self.ay = anchor_mm or (self.w / 2, self.h / 2)
        self.bounds = box(self.cx - self.ax * self.mpm, self.cy - (self.h - self.ay) * self.mpm,
                          self.cx + (self.w - self.ax) * self.mpm, self.cy + self.ay * self.mpm)

    def xy(self, x, y):
        return (self.ax + (x - self.cx) / self.mpm, self.ay - (y - self.cy) / self.mpm)

    def d(self, geom):
        """SVG path data for any shapely geometry."""
        if geom.is_empty:
            return ""
        t = geom.geom_type
        if t == "Polygon":
            return "".join(self._ring(r, True) for r in (geom.exterior, *geom.interiors))
        if t in ("LineString", "LinearRing"):
            return self._ring(geom, False)
        if hasattr(geom, "geoms"):
            return "".join(self.d(g) for g in geom.geoms)
        return ""

    def _ring(self, ring, close):
        pts = [self.xy(*c[:2]) for c in ring.coords]
        s = "M" + "L".join(f"{x:.2f},{y:.2f}" for x, y in pts)
        return s + ("Z" if close else "")

    def visible(self, geoms, pad_m=50):
        area = self.bounds.buffer(pad_m)
        return [g for g in geoms if g.intersects(area)]


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, pt, weight=400, fill=INK, anchor="start", halo=False, extra=""):
    """House Style text. A halo is a white-stroked copy underneath, which Illustrator imports faithfully."""
    base = (f'x="{x:.2f}" y="{y:.2f}" font-family="{FONTS[weight]}" font-size="{pt * PT:.3f}" '
            f'text-anchor="{anchor}" {extra}')
    out = ""
    if halo:
        out += (f'<text {base} fill="{PAPER}" stroke="{PAPER}" stroke-width="{HALO_MM}" '
                f'stroke-linejoin="round">{esc(s)}</text>')
    return out + f'<text {base} fill="{fill}">{esc(s)}</text>'


def text_width_mm(s, pt):
    return len(s) * pt * PT * 0.52  # HK Grotesk averages about half an em


def group(gid, *children, attrs=""):
    return f'<g id="{gid}" {attrs}>{"".join(children)}</g>'


def north_point(x, y, r=3.5):
    """Points to grid north (map up), which is how every OS-based drawing is set."""
    return group("North_point",
                 f'<circle cx="{x}" cy="{y}" r="{r}" fill="{PAPER}" fill-opacity="0.92" stroke="{INK}" stroke-width="0.25"/>',
                 f'<line x1="{x}" y1="{y - r}" x2="{x}" y2="{y}" stroke="{INK}" stroke-width="0.35"/>')


def scale_bar(x, y, scale, paper="A3"):
    steps = frames.scale_bar_steps(scale)
    length = frames.metres_to_mm(steps[-1], scale)
    parts = [f'<rect x="{x - 2}" y="{y - 4.8}" width="{length + 9}" height="10.4" fill="{PAPER}" fill-opacity="0.92"/>']
    for i in range(len(steps) - 1):
        x0 = x + frames.metres_to_mm(steps[i], scale)
        x1 = x + frames.metres_to_mm(steps[i + 1], scale)
        parts.append(f'<rect x="{x0:.3f}" y="{y}" width="{x1 - x0:.3f}" height="1.2" '
                     f'fill="{INK if i % 2 == 0 else PAPER}" stroke="{INK}" stroke-width="0.15"/>')
    for s in steps:
        parts.append(text(x + frames.metres_to_mm(s, scale), y + 3.7, f"{s}", 6, 400, INK, "middle"))
    parts.append(text(x + length + 3, y + 1.3, "m", 6, 400, INK))
    parts.append(text(x, y - 1.7, frames.scale_label(scale, paper), 6, 500, INK))
    return group("Scale_bar", *parts)


def nice_date(iso):
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b %Y}"


def source_line(w, h, sentence):
    """The credit strip across the foot of the Frame. Never below 6pt: long credits wrap instead."""
    per_line = int((w - 4) / (6 * PT * 0.52))
    words, lines, cur = sentence.split(), [], ""
    for word in words:
        if cur and len(cur) + 1 + len(word) > per_line:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    lines.append(cur)
    lead = 6 * PT * 1.35
    strip = 2.6 + lead * len(lines)
    parts = [f'<rect x="0" y="{h - strip:.2f}" width="{w}" height="{strip:.2f}" fill="{PAPER}" fill-opacity="0.9"/>']
    for i, line in enumerate(lines):
        parts.append(text(2, h - strip + 1.2 + lead * (i + 0.8), line, 6, 400, INK_2))
    return group("Source_line", *parts), strip


KEY_ROW_H = 5.2
KEY_LINE_H = 3.4


def key_size(rows, sections=()):
    width = max([14 + text_width_mm(label, 7) for _, label in rows]
                + [2.5 + text_width_mm(s, 7) for t, ls in sections for s in (t, *ls)] + [20]) + 3
    height = 6.5 + KEY_ROW_H * len(rows) + sum(3 + KEY_LINE_H * ((1 if t else 0) + len(ls)) for t, ls in sections)
    return width, height


def key(x, y, rows, title="KEY", sections=()):
    """rows: (sample_svg_fn(x, y_centre), label). sections: (title, [lines]) set below the rows, such as a
    list of bus routes. Drawn on a white panel."""
    width, height = key_size(rows, sections)
    parts = [f'<rect x="{x}" y="{y}" width="{width:.2f}" height="{height:.2f}" fill="{PAPER}" fill-opacity="0.92"/>',
             text(x + 2.5, y + 4.4, title, 7, 600)]
    for i, (sample, label) in enumerate(rows):
        cy = y + 8.2 + i * KEY_ROW_H
        parts.append(sample(x + 2.5, cy))
        parts.append(text(x + 14, cy + 1.1, label, 7, 400))
    cy = y + 6.5 + KEY_ROW_H * len(rows)
    for title_, lines_ in sections:
        cy += 3
        if title_:
            cy += KEY_LINE_H
            parts.append(text(x + 2.5, cy, title_, 7, 600))
        for line in lines_:
            cy += KEY_LINE_H
            parts.append(text(x + 2.5, cy, line, 7, 400))
    return group("Key", *parts)


def veil_outside(view, focus, opacity):
    """The spotlight: a white veil over everything outside the area of focus."""
    return (f'<path d="M0,0H{view.w}V{view.h}H0Z{view.d(focus)}" fill="{PAPER}" fill-opacity="{opacity}" '
            f'fill-rule="evenodd"/>')


def polygons(view, geoms, fill, extra=""):
    return "".join(f'<path d="{view.d(g)}" fill="{fill}" fill-rule="evenodd" {extra}/>' for g in geoms)


def lines(view, geoms, attrs):
    return f'<g fill="none" {attrs}>' + "".join(f'<path d="{view.d(g)}"/>' for g in geoms) + "</g>"


def label_along(view, line, s, pt, fill, frac=0.5, weight=500, min_len_mm=30):
    """A label set along a line (rivers, roads), kept upright and inside the Frame."""
    inner = view.bounds.buffer(-view.mpm * 10)
    piece = line.intersection(inner)
    if piece.is_empty:
        return ""
    if piece.geom_type == "MultiLineString":
        piece = max(piece.geoms, key=lambda g: g.length)
    if piece.geom_type != "LineString" or piece.length / view.mpm < max(min_len_mm, text_width_mm(s, pt) * 1.2):
        return ""
    d = piece.length * frac
    span = view.mpm * 4
    a, b = piece.interpolate(max(0, d - span)), piece.interpolate(min(piece.length, d + span))
    ang = -math.degrees(math.atan2(b.y - a.y, b.x - a.x))
    if ang > 90:
        ang -= 180
    elif ang < -90:
        ang += 180
    x, y = view.xy(*piece.interpolate(d).coords[0])
    return text(x, y + pt * PT * 0.35, s, pt, weight, fill, "middle", True,
                f'transform="rotate({ang:.1f} {x:.2f} {y:.2f})" letter-spacing="0.15"')


def leader_label(x, y, s, dx=14, dy=-10, pt=7, weight=600):
    lx, ly = x + dx, y + dy
    end = lx + (1.5 if dx >= 0 else -1.5)
    return (f'<circle cx="{x:.2f}" cy="{y:.2f}" r="0.45" fill="{INK}"/>'
            f'<path d="M{x:.2f},{y:.2f}L{lx:.2f},{ly:.2f}L{end:.2f},{ly:.2f}" fill="none" stroke="{INK}" '
            f'stroke-width="{LINE["leader"]}"/>'
            + text(end + (0.8 if dx >= 0 else -0.8), ly + pt * PT * 0.35, s, pt, weight, INK,
                   "start" if dx >= 0 else "end", True))


def font_css():
    faces = "".join(
        f'@font-face{{font-family:"{ps}";src:local("{ps}");}}' for ps in FONTS.values())
    return f"<style>{faces}</style>"


def document(w, h, title, *layers):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" viewBox="0 0 {w} {h}">'
            f'<title>{esc(title)}</title>{font_css()}'
            f'<rect id="Paper" x="0" y="0" width="{w}" height="{h}" fill="{PAPER}"/>'
            f'<clipPath id="frame"><rect x="0" y="0" width="{w}" height="{h}"/></clipPath>'
            f'<g clip-path="url(#frame)">{"".join(layers)}</g></svg>')
