"""Ground levels: a regular grid of heights in British National Grid, from the best source available.

Order of preference (v1 scope): Topographic Survey inside the Site, then LiDAR, then OS Terrain 50. The tool
reads any of these as an ESRI ASCII grid (.asc, how OS Terrain 50 and most LiDAR is supplied). Without an
import it fetches open Terrain Tiles (Mapzen/Tilezen on AWS Open Data), which are built from EU-DEM, SRTM and
Environment Agency LiDAR: good for the shape of the land, approximate in level (about ±5 m), and the
Source Line says so.
"""
import io
import math
import urllib.error
import urllib.request
from dataclasses import dataclass

import numpy as np
import pymupdf

from . import geo
from .context import USER_AGENT

TILE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
TILES_CREDIT = ("Terrain Tiles (Mapzen, AWS Open Data) from EU-DEM (Copernicus), SRTM (NASA) and Environment "
                "Agency LiDAR")
TILES_NOTE = "Ground levels approximate (about ±5 m)."
TILE_ZOOM = 14
FETCH_CELL_M = 5.0


class TerrainProblem(ValueError):
    pass


@dataclass
class DEM:
    """Heights z[row, col] at cell centres x0 + col*cell, y0 + row*cell (row 0 is the southern edge)."""
    x0: float
    y0: float
    cell: float
    z: np.ndarray
    source: str = ""
    credit: str = ""
    note: str = ""

    @property
    def bounds(self):
        ny, nx = self.z.shape
        h = self.cell / 2
        return (self.x0 - h, self.y0 - h, self.x0 + (nx - 1) * self.cell + h, self.y0 + (ny - 1) * self.cell + h)

    def sample(self, x, y):
        """Bilinear heights at BNG points (arrays or scalars). NaN outside the grid."""
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        ny, nx = self.z.shape
        fx = (x - self.x0) / self.cell
        fy = (y - self.y0) / self.cell
        i0 = np.clip(np.floor(fx).astype(int), 0, nx - 2)
        j0 = np.clip(np.floor(fy).astype(int), 0, ny - 2)
        tx = np.clip(fx - i0, 0, 1)
        ty = np.clip(fy - j0, 0, 1)
        z = self.z
        out = ((1 - tx) * (1 - ty) * z[j0, i0] + tx * (1 - ty) * z[j0, i0 + 1]
               + (1 - tx) * ty * z[j0 + 1, i0] + tx * ty * z[j0 + 1, i0 + 1])
        outside = (fx < -0.5) | (fx > nx - 0.5) | (fy < -0.5) | (fy > ny - 0.5)
        return np.where(outside, np.nan, out)

    def clip(self, bounds):
        minx, miny, maxx, maxy = bounds
        ny, nx = self.z.shape
        i0 = max(0, int(math.floor((minx - self.x0) / self.cell)))
        i1 = min(nx, int(math.ceil((maxx - self.x0) / self.cell)) + 1)
        j0 = max(0, int(math.floor((miny - self.y0) / self.cell)))
        j1 = min(ny, int(math.ceil((maxy - self.y0) / self.cell)) + 1)
        if i1 - i0 < 2 or j1 - j0 < 2:
            raise TerrainProblem("The ground levels don't cover this area.")
        return DEM(self.x0 + i0 * self.cell, self.y0 + j0 * self.cell, self.cell, self.z[j0:j1, i0:i1].copy(),
                   self.source, self.credit, self.note)

    def covers(self, bounds, tol=1.0):
        b = self.bounds
        return b[0] <= bounds[0] + tol and b[1] <= bounds[1] + tol and b[2] >= bounds[2] - tol and b[3] >= bounds[3] - tol

    # -------------------------------------------------------- storage
    def to_bytes(self):
        buf = io.BytesIO()
        np.savez_compressed(buf, z=self.z.astype(np.float32), meta=np.array([self.x0, self.y0, self.cell]))
        return buf.getvalue()

    @classmethod
    def from_bytes(cls, data, source="", credit="", note=""):
        with np.load(io.BytesIO(data)) as f:
            x0, y0, cell = f["meta"]
            return cls(float(x0), float(y0), float(cell), f["z"].astype(float), source, credit, note)


# ---------------------------------------------------------------- ESRI ASCII grid

def read_asc(text, source="", credit=""):
    """ESRI ASCII grid in British National Grid (OS Terrain 50, EA and Scottish LiDAR, survey exports)."""
    head, values = {}, []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        parts = lines[i].split()
        if len(parts) == 2 and parts[0][0].isalpha():
            head[parts[0].lower()] = float(parts[1])
            i += 1
        else:
            break
    need = {"ncols", "nrows", "cellsize"}
    if not need <= set(head) or not ({"xllcorner", "xllcenter"} & set(head)):
        raise TerrainProblem("This isn't an ESRI ASCII grid (.asc): the header is missing ncols, nrows, "
                             "xllcorner and cellsize.")
    nx, ny, cell = int(head["ncols"]), int(head["nrows"]), head["cellsize"]
    data = np.array(" ".join(lines[i:]).split(), dtype=float)
    if data.size != nx * ny:
        raise TerrainProblem(f"The grid says {nx} × {ny} cells but holds {data.size} values.")
    z = data.reshape(ny, nx)[::-1]  # file rows run north to south
    nodata = head.get("nodata_value")
    if nodata is not None:
        z[z == nodata] = np.nan
    x0 = head["xllcenter"] if "xllcenter" in head else head["xllcorner"] + cell / 2
    y0 = head["yllcenter"] if "yllcenter" in head else head["yllcorner"] + cell / 2
    if not geo.in_gb(x0, y0):
        raise TerrainProblem("The grid isn't in British National Grid metres. Export it in EPSG:27700.")
    if np.isnan(z).all():
        raise TerrainProblem("The grid has no levels in it.")
    if np.isnan(z).any():  # fill small gaps from the nearest values so contours and meshes stay whole
        z = _fill_gaps(z)
    return DEM(x0, y0, cell, z, source, credit, "")


def _fill_gaps(z):
    z = z.copy()
    for _ in range(50):
        holes = np.isnan(z)
        if not holes.any():
            break
        padded = np.pad(z, 1, constant_values=np.nan)
        stack = np.stack([padded[1:-1, :-2], padded[1:-1, 2:], padded[:-2, 1:-1], padded[2:, 1:-1]])
        with np.errstate(all="ignore"):
            mean = np.nanmean(stack, axis=0)
        z[holes] = mean[holes]
    return np.where(np.isnan(z), np.nanmean(z), z)


# ---------------------------------------------------------------- open Terrain Tiles

def _tile_xy(lon, lat, z):
    n = 2 ** z
    return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n


def _decode(png):
    pm = pymupdf.Pixmap(png)
    a = np.frombuffer(pm.samples, dtype=np.uint8).reshape(pm.height, pm.width, pm.n).astype(float)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


def fetch_tiles(bounds, zoom=TILE_ZOOM, cell=FETCH_CELL_M, get=None, timeout=60):
    """A DEM over a BNG box, resampled from Terrain Tiles. get(url) -> bytes can be swapped in tests."""
    def default_get(url):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            raise TerrainProblem(f"Terrain Tiles couldn't be reached ({exc}).") from None

    get = get or default_get
    minx, miny, maxx, maxy = bounds
    xs = np.arange(minx + cell / 2, maxx, cell)
    ys = np.arange(miny + cell / 2, maxy, cell)
    X, Y = np.meshgrid(xs, ys)
    lon, lat = geo._inverse()[0].transform(X.ravel(), Y.ravel())
    lon, lat = np.asarray(lon), np.asarray(lat)
    n = 2 ** zoom
    tx = (lon + 180) / 360 * n
    ty = (1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * n
    tx0, tx1 = int(np.floor(tx.min())), int(np.floor(tx.max()))
    ty0, ty1 = int(np.floor(ty.min())), int(np.floor(ty.max()))
    if (tx1 - tx0 + 1) * (ty1 - ty0 + 1) > 64:
        raise TerrainProblem("That area needs too many terrain tiles. Reduce the study distance.")
    mosaic = np.zeros(((ty1 - ty0 + 1) * 256, (tx1 - tx0 + 1) * 256))
    for j in range(ty0, ty1 + 1):
        for i in range(tx0, tx1 + 1):
            tile = _decode(get(TILE_URL.format(z=zoom, x=i, y=j)))
            mosaic[(j - ty0) * 256:(j - ty0 + 1) * 256, (i - tx0) * 256:(i - tx0 + 1) * 256] = tile
    px = (tx - tx0) * 256 - 0.5
    py = (ty - ty0) * 256 - 0.5
    i0 = np.clip(np.floor(px).astype(int), 0, mosaic.shape[1] - 2)
    j0 = np.clip(np.floor(py).astype(int), 0, mosaic.shape[0] - 2)
    fx, fy = np.clip(px - i0, 0, 1), np.clip(py - j0, 0, 1)
    z = ((1 - fx) * (1 - fy) * mosaic[j0, i0] + fx * (1 - fy) * mosaic[j0, i0 + 1]
         + (1 - fx) * fy * mosaic[j0 + 1, i0] + fx * fy * mosaic[j0 + 1, i0 + 1])
    return DEM(float(xs[0]), float(ys[0]), cell, z.reshape(X.shape), "tiles", TILES_CREDIT, TILES_NOTE)


# ---------------------------------------------------------------- analysis

def hillshade(dem, azimuth=315.0, altitude=45.0, z_factor=1.0):
    """0 (shade) .. 1 (lit), the standard GIS hillshade, lit from the north-west."""
    gy, gx = np.gradient(dem.z * z_factor, dem.cell)  # rows run north, so axis 0 is d/dnorth
    a, h = math.radians(azimuth), math.radians(altitude)
    lx, ly, lz = math.sin(a) * math.cos(h), math.cos(a) * math.cos(h), math.sin(h)
    shade = (-gx * lx - gy * ly + lz) / np.sqrt(gx * gx + gy * gy + 1)  # surface normal . light
    return np.clip(shade, 0, 1)


def contour_interval(relief_m):
    """An interval giving roughly 8 to 25 contours over the relief shown."""
    for step in (0.25, 0.5, 1, 2, 5, 10, 20, 50):
        if relief_m / step <= 25:
            return step
    return 100


def site_levels(dem, polygon):
    """(min, max, (x, y) of min, (x, y) of max) over the cells inside a polygon."""
    import shapely
    ny, nx = dem.z.shape
    X, Y = np.meshgrid(dem.x0 + np.arange(nx) * dem.cell, dem.y0 + np.arange(ny) * dem.cell)
    inside = shapely.contains_xy(polygon, X.ravel(), Y.ravel()).reshape(X.shape)
    if not inside.any():
        c = polygon.centroid
        v = float(dem.sample(c.x, c.y))
        return v, v, (c.x, c.y), (c.x, c.y)
    zz = np.where(inside, dem.z, np.nan)
    jmin, imin = np.unravel_index(np.nanargmin(zz), zz.shape)
    jmax, imax = np.unravel_index(np.nanargmax(zz), zz.shape)
    return (float(zz[jmin, imin]), float(zz[jmax, imax]), (float(X[jmin, imin]), float(Y[jmin, imin])),
            (float(X[jmax, imax]), float(Y[jmax, imax])))


def bearing_name(dx, dy):
    names = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]
    return names[int(((math.degrees(math.atan2(dx, dy)) + 22.5) % 360) // 45)]
