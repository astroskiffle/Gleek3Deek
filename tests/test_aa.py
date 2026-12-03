"""Anti-aliasing: the verdict wording, the setting guard, and a real off-screen edge test."""
import pytest

import viewer_aa
from viewer_helpers import AA_MSAA_LEVELS


def test_msaa_levels_are_guarded():
    assert viewer_aa.valid_msaa("8") == 8 and viewer_aa.valid_msaa(0) == 0
    assert viewer_aa.valid_msaa(3) == 4 and viewer_aa.valid_msaa("x") == 4 and viewer_aa.valid_msaa(None) == 4
    assert [k for _n, k in AA_MSAA_LEVELS] == list(viewer_aa.MSAA_LEVELS)


def test_verdict_texts():
    assert "off" in viewer_aa.verdict(0, 0, 0)
    assert "works" in viewer_aa.verdict(4, 3, 120)
    assert "ignored" in viewer_aa.verdict(4, 0, 0)


def test_edge_test_runs_and_reports_smoothing():
    try:
        off = viewer_aa.edge_test(0)
        on = viewer_aa.edge_test(4)
    except Exception as e:                                   # no usable off-screen OpenGL here
        pytest.skip(f"no off-screen rendering: {e}")
    assert off["white"] > 100 and on["white"] > 100         # the triangle was drawn
    assert off["edge_pixels"] == 0                           # no anti-aliasing: edge pixels are black or white
    assert on["edge_pixels"] > 0 and on["levels"] >= 2       # MSAA gives in-between greys
