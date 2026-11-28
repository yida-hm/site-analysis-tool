"""Historic mapping (imported or NLS, licence first) and the 4-up page."""
import re

import numpy as np
import pymupdf
import pytest

from site_analysis import diagrams, frames, historic, style

WORLD = "1.0\n0.0\n0.0\n-1.0\n264700.5\n844599.5\n"  # 1 m pixels, top-left pixel centre


def png(w=100, h=50, rgb=(200, 180, 140)):
    return pymupdf.Pixmap(pymupdf.csRGB, w, h, bytes(rgb * (w * h)), 0).tobytes("png")


def test_an_image_with_its_world_file_is_placed_in_bng():
    m = historic.from_image(png(), WORLD, "OS 25-inch, 1904")
    assert m.bounds == pytest.approx((264700, 844550, 264800, 844600))
    assert m.rgb.shape == (50, 100, 3) and tuple(m.rgb[0, 0]) == (200, 180, 140)


def test_rotated_or_ungeoreferenced_maps_are_refused():
    with pytest.raises(historic.HistoricProblem, match="rotated"):
        historic.from_image(png(), "1\n0.2\n0.2\n-1\n264700\n844600\n", "x")
    with pytest.raises(historic.HistoricProblem, match="British National Grid"):
        historic.from_image(png(), "0.0001\n0\n0\n-0.0001\n-4.25\n57.47\n", "x")


def test_nls_tiles_need_the_licence_first(tmp_path):
    store = tmp_path / "settings.json"
    with pytest.raises(historic.HistoricProblem, match="NLS licence"):
        historic.fetch_nls("os6inch-scotland-1843", (264700, 844500, 264800, 844600), settings_path=store)
    historic.save_settings({"nls_licence": True}, path=store)
    assert historic.nls_allowed(store)


def test_nls_tiles_are_mosaicked_onto_the_grid():
    urls = []
    tile = png(256, 256, (120, 90, 60))
    m = historic.fetch_nls("os6inch-scotland-1843", (264700, 844500, 264800, 844600),
                           get=lambda u: urls.append(u) or tile)
    assert m.rgb.shape[:2] == (167, 167) and tuple(m.rgb[80, 80]) == (120, 90, 60)
    assert all(u.startswith("https://mapseries-tilesets.s3.amazonaws.com/os/6inchfirst/") for u in urls)
    assert "National Library of Scotland" in m.credit


def test_historic_diagram_credits_the_map(appr):
    c = appr.site.boundary.centroid
    world = f"2.0\n0.0\n0.0\n-2.0\n{c.x - 399:.1f}\n{c.y + 399:.1f}\n"
    appr.import_historic(png(400, 400), world, "OS 25-inch, 1904", "Landmark Information Group (licensed)")
    d = diagrams.build(appr, "historic", "full")
    assert "Landmark Information Group (licensed)" in d.svg and "OS 25-inch, 1904" in d.svg
    assert 'id="Historic_map"' in d.svg and 'id="Scale_bar"' in d.svg and 'id="Site"' in d.svg


def test_historic_diagram_without_a_map_says_what_to_do(appr):
    from site_analysis.appraisal import NotReady
    with pytest.raises(NotReady, match="Import a georeferenced map image"):
        diagrams.build(appr, "historic", "full")


def test_four_up_is_four_single_frames_across_the_grid(appr_wind):
    d = diagrams.build(appr_wind, "four-up", "four-up")
    w, h = frames.FRAMES["four-up"]
    assert (w, h) == (400, 92) and f'width="{w}mm"' in d.svg
    for name in ("Access", "Topography", "Environmental", "Solar"):
        assert f'id="Panel_{name}"' in d.svg
    assert 'id="North_point"' in d.svg and 'id="Site"' in d.svg and 'id="Source_line"' in d.svg
    assert "Imported from station.csv" in d.svg
    assert min(float(v) / style.PT for v in re.findall(r'font-size="([\d.]+)"', d.svg)) >= style.MIN_TEXT_PT - 1e-6
    assert {"ped", "pt", "topo", "green", "wind", "sun"} <= d.themes
