"""Ground levels, hillshade, the 3D renderer, the 3D Diagrams and video encoding."""
import re

import numpy as np
import pymupdf
import pytest
from shapely.geometry import box

from conftest import SITE
from site_analysis import diagrams, frames, style, terrain
from site_analysis.render import scene

ASC = """ncols 4
nrows 3
xllcorner 264000
yllcorner 844000
cellsize 10
NODATA_value -9999
30 31 32 33
20 21 -9999 23
10 11 12 13
"""


def test_asc_grid_reads_north_row_first_and_fills_gaps():
    dem = terrain.read_asc(ASC)
    assert dem.z.shape == (3, 4) and dem.cell == 10
    assert dem.x0 == 264005 and dem.y0 == 844005       # cell centres
    assert dem.z[0, 0] == 10 and dem.z[2, 3] == 33     # row 0 is the southern edge
    assert not np.isnan(dem.z).any() and 18 < dem.z[1, 2] < 26
    assert dem.sample(264005, 844010) == pytest.approx(15)  # halfway between 10 and 20
    assert np.isnan(dem.sample(263000, 844000))


def test_asc_outside_british_national_grid_is_refused():
    with pytest.raises(terrain.TerrainProblem, match="British National Grid"):
        terrain.read_asc(ASC.replace("264000", "100").replace("844000", "200"))


def _terrarium(level):
    v = level + 32768
    r, g, b = int(v // 256), int(v % 256), int((v % 1) * 256)
    arr = np.zeros((256, 256, 3), dtype=np.uint8)
    arr[...] = (r, g, b)
    return pymupdf.Pixmap(pymupdf.csRGB, 256, 256, arr.tobytes(), 0).tobytes("png")


def test_terrain_tiles_are_decoded_and_resampled_to_the_grid():
    urls = []
    dem = terrain.fetch_tiles((264000, 844000, 264200, 844100), get=lambda u: urls.append(u) or _terrarium(42.5))
    assert np.allclose(dem.z, 42.5, atol=0.01)
    assert all("/terrarium/14/" in u for u in urls) and dem.cell == terrain.FETCH_CELL_M


def _plane(slope_x, slope_y, n=40, cell=5.0):
    y, x = np.mgrid[0:n, 0:n] * cell
    return terrain.DEM(264000, 844000, cell, 50 + slope_x * x + slope_y * y)


def test_hillshade_lights_slopes_facing_the_north_west():
    flat = terrain.hillshade(_plane(0, 0)).mean()
    facing_nw = terrain.hillshade(_plane(0.3, -0.3)).mean()   # rises to the south-east: faces north-west
    facing_se = terrain.hillshade(_plane(-0.3, 0.3)).mean()
    assert facing_nw > flat > facing_se


def test_site_levels_and_fall():
    dem = _plane(-0.1, 0)  # falls to the east
    lo, hi, p_lo, p_hi = terrain.site_levels(dem, box(264020, 844020, 264120, 844120))
    assert hi - lo == pytest.approx(10, abs=1.1)
    assert terrain.bearing_name(p_lo[0] - p_hi[0], p_lo[1] - p_hi[1]) == "east"
    assert terrain.contour_interval(12) == 0.5 and terrain.contour_interval(180) == 10


def test_axonometric_camera_shows_only_the_walls_facing_it():
    cam = scene.Camera((0, 0, 0), azimuth=225, elevation=30, kind="axo")
    faces = scene.prism(box(-5, -5, 5, 5), 0, 10, "#DEDED9")
    visible = [f for f in faces if not f.cull or cam.facing(scene.newell_normal(f.rings[0]), f.rings[0].mean(axis=0))]
    assert len(faces) == 5 and len(visible) == 3  # two walls (south, west) and the roof
    x, y, d = cam.project(np.array([[0, 0, 10], [0, 0, 0]]))
    assert y[0] > y[1]  # up is up


def test_render_writes_one_group_per_layer_far_faces_first():
    sc = scene.Scene()
    sc.layer("Buildings").faces += scene.prism(box(0, 0, 10, 10), 0, 10, "#DEDED9")
    sc.layer("Buildings").faces += scene.prism(box(40, 40, 50, 50), 0, 10, "#DEDED9")
    cam = scene.Camera((25, 25, 0), 225, 30, "axo")
    svg = scene.render(sc, scene.Fit(cam, sc.points(), (0, 0, 100, 100)))
    assert svg.startswith('<g id="Buildings">') and svg.count("<path") == 6


THREE_D = [s.kind for s in diagrams.SPECS if s.group == "3D"]


@pytest.mark.parametrize("kind", THREE_D)
@pytest.mark.parametrize("frame", ["full", "16:9"])
def test_3d_views_carry_the_furniture(appr, kind, frame):
    d = diagrams.build(appr, kind, frame)
    w, h = frames.FRAMES[frame]
    assert f'width="{w}mm"' in d.svg and 'id="North_point"' in d.svg and 'id="Source_line"' in d.svg
    assert 'id="Site"' in d.svg and style.THEMES["site"].hue in d.svg
    assert min(float(v) / style.PT for v in re.findall(r'font-size="([\d.]+)"', d.svg)) >= style.MIN_TEXT_PT - 1e-6
    assert len(d.themes - {"site"}) <= 3
    assert "Test levels (made up)" in d.svg


def test_3d_without_ground_levels_says_the_ground_is_shown_level(appr):
    appr.data["datasets"].pop("terrain-import")
    appr._cache.clear()
    d = diagrams.build(appr, "massing", "full")
    assert "Ground shown level" in d.svg


def test_topography_reports_the_site_fall_and_credits_the_levels(appr):
    d = diagrams.build(appr, "topography", "full")
    assert "Test levels (made up)" in d.svg and "SITE LEVELS" in d.svg
    assert "towards the west" in d.svg  # the made-up ground rises to the east
    assert 'id="Contours"' in d.svg and "data:image/png;base64," in d.svg


def test_massing_with_ground_notes_the_exaggeration(appr):
    d = diagrams.build(appr, "massing", "full", exaggeration="3")
    assert "exaggerated 3 times" in d.svg and "Test levels (made up)" in d.svg


@pytest.mark.slow
def test_frames_encode_to_an_mp4(tmp_path):
    from site_analysis import animate
    png = pymupdf.Pixmap(pymupdf.csRGB, 64, 36, bytes([200, 30, 30] * 64 * 36), 0).tobytes("png")
    enc = animate.Encoder(tmp_path / "x.mp4", fps=5)
    enc.add(png, repeat=10)
    enc.close()
    data = (tmp_path / "x.mp4").read_bytes()
    assert b"ftyp" in data[:64] and len(data) > 500
