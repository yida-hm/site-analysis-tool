"""Exports print at exactly the Frame size, with fonts embedded."""
import json
import pathlib

import pymupdf
import pytest
from shapely.geometry import Polygon

from site_analysis import appraisal, export, frames
from site_analysis.diagrams import figure_ground

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "charleston_small.json"
MM = 72 / 25.4


@pytest.mark.slow
@pytest.mark.parametrize("frame", ["full", "single"])
def test_pdf_page_is_exactly_the_frame(tmp_path, frame):
    a = appraisal.Appraisal.create(tmp_path / "A", name="Charleston Academy")
    a.set_site(Polygon([(264730, 844430), (264900, 844430), (264900, 844600), (264730, 844600)]), "drawn")
    a.set_study_distance(250)
    a.store_snapshot("study", json.loads(FIXTURE.read_text(encoding="utf-8")), endpoint="fixture")
    paths = export.export(figure_ground.build(a, frame=frame), a.exports_dir, f"fg-{frame}")
    w, h = frames.FRAMES[frame]
    with pymupdf.open(paths["pdf"]) as doc:
        r = doc[0].rect
        assert r.width / MM == pytest.approx(w, abs=0.5) and r.height / MM == pytest.approx(h, abs=0.5)
        fonts = {f[3].split("+")[-1] for f in doc[0].get_fonts()}
    assert any(f.startswith("HKGroteskPro") for f in fonts), fonts
    assert paths["png"].stat().st_size > 10_000
