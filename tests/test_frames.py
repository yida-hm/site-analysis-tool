"""Frames, standard scales and scale bars: a scale bar must be true to its printed length."""
import pytest

from site_analysis import frames


def test_frames_match_the_hm_a3_report_grid():
    assert frames.FRAMES["full"] == (299, 186)
    assert frames.FRAMES["half"] == (198, 185)
    assert frames.FRAMES["half-short"] == (198, 143)
    assert frames.FRAMES["single"] == (97, 83)


@pytest.mark.parametrize("extent_m, frame, expected", [
    ((250, 150), "full", 1250),     # 299mm at 1:1250 = 374m wide: fits
    ((1000, 600), "full", 5000),    # 1:2500 would only show 747m
    ((2500, 1500), "full", 10000),
    ((370, 360), "single", 5000),   # 97 x 83mm at 1:5000 = 485 x 415m, less an 8% margin
    ((400, 400), "single", 10000),  # 400m only fits 1:5000 with no margin, so step up
])
def test_fit_scale_picks_the_most_detailed_standard_scale_that_fits(extent_m, frame, expected):
    assert frames.fit_scale(*extent_m, frames.FRAMES[frame]) == expected


def test_fit_scale_never_invents_a_scale():
    with pytest.raises(ValueError):
        frames.fit_scale(40000, 40000, frames.FRAMES["single"])


@pytest.mark.parametrize("scale", frames.PLAN_SCALES + frames.LOCATION_SCALES)
def test_scale_bar_is_true_length(scale):
    steps = frames.scale_bar_steps(scale)
    assert steps[0] == 0
    printed_mm = frames.metres_to_mm(steps[-1], scale)
    assert printed_mm == pytest.approx(steps[-1] / scale * 1000)
    assert 25 <= printed_mm <= 60, "scale bar should be a readable length"


def test_scale_label_names_paper_size():
    assert frames.scale_label(2500) == "1:2500 @ A3"
    assert frames.scale_label(25000) == "1:25 000 @ A3"
