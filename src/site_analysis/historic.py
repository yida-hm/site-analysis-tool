"""Historic mapping: an old OS map under the Site, from one of two sources.

1. A georeferenced map image HM already holds (JPEG, PNG or TIFF with its world file, in British National
   Grid), as historic map resellers supply them. Always available.
2. The National Library of Scotland's georeferenced OS map tiles. Their images are CC-BY, but using the tile
   service commercially needs an NLS licence (£200 a year for light use, which covers internal business use;
   maps@nls.uk). The tool only fetches NLS tiles once someone records that HM holds that licence.
"""
import base64
import io
import json
import math
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pymupdf

from . import geo
from .context import USER_AGENT

SETTINGS_FILE = Path.home() / ".site-analysis" / "settings.json"
NLS_CREDIT = "Reproduced with the permission of the National Library of Scotland (maps.nls.uk), CC-BY"
NLS_SERIES = {
    # key: (title, XYZ template, max zoom, needs MapTiler key)
    "os6inch-scotland-1843": ("OS six-inch, Scotland, 1843–1882",
                              "https://mapseries-tilesets.s3.amazonaws.com/os/6inchfirst/{z}/{x}/{y}.png", 16, False),
    "os6inch-gb-1888": ("OS six-inch, 1888–1913",
                        "https://api.maptiler.com/tiles/uk-osgb10k1888/{z}/{x}/{y}.jpg?key={key}", 16, True),
    "os25k-gb-1937": ("OS 1:25 000, 1937–1961",
                      "https://api.maptiler.com/tiles/uk-osgb25k1937/{z}/{x}/{y}.jpg?key={key}", 16, True),
}


class HistoricProblem(ValueError):
    pass


def settings(path=SETTINGS_FILE):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_settings(update, path=SETTINGS_FILE):
    data = settings(path)
    data.update(update)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


@dataclass
class HistoricMap:
    """An RGB image (row 0 = north) over a BNG box."""
    rgb: np.ndarray
    bounds: tuple
    title: str
    credit: str

    def png(self):
        h, w = self.rgb.shape[:2]
        return pymupdf.Pixmap(pymupdf.csRGB, w, h, np.ascontiguousarray(self.rgb, dtype=np.uint8).tobytes(), 0) \
            .tobytes("png")

    def data_uri(self):
        return "data:image/png;base64," + base64.b64encode(self.png()).decode()


# ---------------------------------------------------------------- a georeferenced image + world file

def _pixmap_rgb(data):
    try:
        pm = pymupdf.Pixmap(data)
    except Exception as exc:  # noqa: BLE001 - MuPDF raises its own types
        raise HistoricProblem("The map image couldn't be read. Use JPEG, PNG or TIFF.") from exc
    if pm.alpha:
        pm = pymupdf.Pixmap(pm, 0)
    if pm.n != 3:
        pm = pymupdf.Pixmap(pymupdf.csRGB, pm)
    return np.frombuffer(pm.samples, dtype=np.uint8).reshape(pm.height, pm.width, 3).copy()


def read_world_file(text):
    """Six numbers: pixel width, rotation, rotation, pixel height (negative), x and y of the top-left pixel centre."""
    vals = [float(v) for v in text.split()[:6]]
    if len(vals) != 6:
        raise HistoricProblem("The world file should hold six numbers (.jgw, .pgw or .tfw).")
    a, d, b, e, c, f = vals
    if abs(b) > 1e-9 or abs(d) > 1e-9:
        raise HistoricProblem("This map is rotated in its world file. Export it north-up.")
    return a, e, c, f


def from_image(data, world_text, title, credit=""):
    rgb = _pixmap_rgb(data)
    a, e, c, f = read_world_file(world_text)
    h, w = rgb.shape[:2]
    left, top = c - a / 2, f - e / 2           # world file positions are pixel centres
    right, bottom = left + a * w, top + e * h
    bounds = (min(left, right), min(top, bottom), max(left, right), max(top, bottom))
    if not geo.in_gb((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2):
        raise HistoricProblem("The map isn't georeferenced in British National Grid (EPSG:27700).")
    return HistoricMap(rgb, bounds, title or "Historic map", credit or f"Historic map: {title}")


# ---------------------------------------------------------------- NLS tiles

def nls_allowed(path=SETTINGS_FILE):
    return bool(settings(path).get("nls_licence"))


def fetch_nls(series, bounds, metres_per_px=0.6, get=None, key=None, settings_path=SETTINGS_FILE, timeout=60):
    """Mosaic NLS tiles over a BNG box and resample them onto a north-up BNG grid."""
    if series not in NLS_SERIES:
        raise HistoricProblem(f"Unknown NLS map series: {series}")
    if get is None and not nls_allowed(settings_path):
        raise HistoricProblem("NLS map tiles need an NLS licence for commercial use (£200 a year; maps@nls.uk). "
                              "Once HM holds one, tick it in the Data step. Or import a map image you hold.")
    title, template, max_z, needs_key = NLS_SERIES[series]
    key = key or settings(settings_path).get("maptiler_key", "")
    if needs_key and not key and get is None:
        raise HistoricProblem("This series is served through MapTiler and needs a MapTiler key in the settings.")

    def default_get(url):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            raise HistoricProblem(f"NLS map tiles couldn't be reached ({exc}).") from None

    get = get or default_get
    minx, miny, maxx, maxy = bounds
    nx = int(round((maxx - minx) / metres_per_px))
    ny = int(round((maxy - miny) / metres_per_px))
    if nx * ny > 16e6:
        raise HistoricProblem("That area is too large for one historic map image.")
    xs = minx + (np.arange(nx) + 0.5) * metres_per_px
    ys = maxy - (np.arange(ny) + 0.5) * metres_per_px  # row 0 is north
    X, Y = np.meshgrid(xs, ys)
    lon, lat = geo._inverse()[0].transform(X.ravel(), Y.ravel())
    lon, lat = np.asarray(lon), np.asarray(lat)
    # The zoom whose pixels are about as fine as the grid asked for
    lat0 = float(np.mean(lat))
    z = int(min(max_z, max(10, round(math.log2(156543.03 * math.cos(math.radians(lat0)) / metres_per_px)))))
    n = 2 ** z
    tx = (lon + 180) / 360 * n
    ty = (1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * n
    tx0, tx1, ty0, ty1 = int(tx.min()), int(tx.max()), int(ty.min()), int(ty.max())
    if (tx1 - tx0 + 1) * (ty1 - ty0 + 1) > 400:
        raise HistoricProblem("That area needs too many map tiles. Use a smaller Frame or Study Area.")
    mosaic = np.full(((ty1 - ty0 + 1) * 256, (tx1 - tx0 + 1) * 256, 3), 255, dtype=np.uint8)
    for j in range(ty0, ty1 + 1):
        for i in range(tx0, tx1 + 1):
            try:
                tile = _pixmap_rgb(get(template.format(z=z, x=i, y=j, key=key)))
            except HistoricProblem:
                continue  # beyond the series' coverage: left blank
            th, tw = tile.shape[:2]
            if (th, tw) != (256, 256):
                continue
            mosaic[(j - ty0) * 256:(j - ty0 + 1) * 256, (i - tx0) * 256:(i - tx0 + 1) * 256] = tile
    px = np.clip(((tx - tx0) * 256).astype(int), 0, mosaic.shape[1] - 1)
    py = np.clip(((ty - ty0) * 256).astype(int), 0, mosaic.shape[0] - 1)
    rgb = mosaic[py, px].reshape(ny, nx, 3)
    return HistoricMap(rgb, (minx, miny, maxx, maxy), title, NLS_CREDIT)


def slug(title):
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "map"


def to_bytes(m):
    buf = io.BytesIO()
    np.savez_compressed(buf, rgb=m.rgb, bounds=np.array(m.bounds))
    return buf.getvalue()


def from_bytes(data, title, credit):
    with np.load(io.BytesIO(data)) as f:
        return HistoricMap(f["rgb"], tuple(float(v) for v in f["bounds"]), title, credit)
