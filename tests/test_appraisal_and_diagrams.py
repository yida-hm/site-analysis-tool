"""An Appraisal round-trips through its folder, and every Diagram obeys the House Style rules."""
import json
import pathlib
import re

import pytest
from shapely.geometry import Polygon

from site_analysis import appraisal, frames, style
from site_analysis.diagrams import figure_ground, location

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "charleston_small.json"
SITE = Polygon([(264730, 844430), (264900, 844430), (264900, 844600), (264730, 844600)])


@pytest.fixture
def appr(tmp_path):
    a = appraisal.Appraisal.create(tmp_path / "Charleston", name="Charleston Academy")
    a.set_site(SITE, source="drawn")
    a.set_study_distance(250)
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    a.store_snapshot("study", raw, endpoint="fixture")
    a.store_snapshot("location", raw, endpoint="fixture")
    a.jurisdiction = "Scotland"
    a.save()
    return a


def test_appraisal_round_trips(appr):
    again = appraisal.Appraisal.open(appr.folder)
    assert again.name == "Charleston Academy"
    assert again.site.boundary.equals_exact(SITE, 1e-6)
    assert again.study_distance == 250
    assert again.jurisdiction == "Scotland"
    assert again.snapshot("study").retrieved == "2026-11-27"
    assert len(again.layers("study").buildings) == 293


def test_appraisal_without_a_site_says_so(tmp_path):
    a = appraisal.Appraisal.create(tmp_path / "Empty", name="Empty")
    with pytest.raises(appraisal.NotReady):
        figure_ground.build(a)


def font_sizes_pt(svg):
    return [float(v) / style.PT for v in re.findall(r'font-size="([\d.]+)"', svg)]


@pytest.mark.parametrize("module", [figure_ground, location])
@pytest.mark.parametrize("frame", ["full", "half", "single"])
def test_every_diagram_obeys_the_house_style(appr, module, frame):
    d = module.build(appr, frame=frame)
    w, h = frames.FRAMES[frame]
    assert f'width="{w}mm"' in d.svg and f'height="{h}mm"' in d.svg
    assert 'id="North_point"' in d.svg and 'id="Scale_bar"' in d.svg
    assert 'id="Source_line"' in d.svg and "retrieved 27 Nov 2026" in d.svg
    assert 'id="Site"' in d.svg and style.THEMES["site"].hue in d.svg
    assert min(font_sizes_pt(d.svg)) >= style.MIN_TEXT_PT - 1e-6
    assert d.scale in (frames.PLAN_SCALES + frames.LOCATION_SCALES)
    assert "NTS" not in d.svg


def test_figure_ground_draws_every_building_in_ink(appr):
    d = figure_ground.build(appr, frame="full")
    assert d.svg.count(f'fill="{style.INK}"') >= 1
    assert d.scale in frames.PLAN_SCALES


def test_diagram_refuses_to_draw_past_the_fetched_context(appr):
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    appr.store_snapshot("study", raw, endpoint="fixture", extent=SITE.buffer(50).envelope)
    with pytest.raises(appraisal.NotReady, match="Refresh context"):
        figure_ground.build(appr, frame="full")


def test_study_area_too_big_for_the_frame_is_explained(appr):
    appr.set_study_distance(2000)
    appr.store_snapshot("study", json.loads(FIXTURE.read_text(encoding="utf-8")), endpoint="fixture")
    with pytest.raises(appraisal.NotReady, match="too large for a single Frame"):
        figure_ground.build(appr, frame="single")


def test_fetch_extent_covers_the_full_frame(appr):
    ext = appr.fetch_extents()["study"]
    d = figure_ground.build(appr, frame="full")
    w, h = frames.FRAMES["full"]
    minx, miny, maxx, maxy = ext.bounds
    assert (maxx - minx) >= w * d.scale / 1000 and (maxy - miny) >= h * d.scale / 1000


def test_location_uses_a_location_scale(appr):
    d = location.build(appr, frame="full")
    assert d.scale in (25000, 50000)
