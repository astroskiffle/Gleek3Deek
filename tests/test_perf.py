"""Performance check: the findings text, and a run on a real viewer."""
import pytest

import viewer as viewer_mod
import viewer_perf

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def test_pixel_bound_verdict():
    out = viewer_perf.perf_verdict({"now": 40.0, "far": 10.0, "nofxaa": 30.0}, 20, 500_000)
    assert any("Per-pixel" in t for t in out) and any("FXAA costs" in t for t in out)


def test_geometry_bound_verdict_and_counts():
    out = viewer_perf.perf_verdict({"now": 40.0, "far": 38.0}, 800, 3_000_000, "Intel(R) UHD Graphics")
    assert any("Geometry dominates" in t for t in out)
    assert any("800 separate parts" in t for t in out) and any("3,000,000" in t for t in out)


def test_integrated_card_hint_only_for_weak_cards():
    rows = {"now": 50.0, "far": 45.0}
    weak = viewer_perf.perf_verdict(rows, 100, 5_000_000, "Intel(R) UHD Graphics")
    assert any("integrated" in t for t in weak) and any("high-performance graphics card" in t for t in weak)
    strong = viewer_perf.perf_verdict(rows, 100, 5_000_000, "NVIDIA GeForce RTX 4060 Laptop GPU/PCIe/SSE2")
    assert not any("integrated" in t or "high-performance graphics card" in t for t in strong)


def test_light_model_and_fast_frames():
    out = viewer_perf.perf_verdict({"now": 10.0, "far": 9.5}, 3, 5000)
    assert any("fixed cost" in t for t in out) and any("60 frames" in t for t in out)
    assert viewer_perf.perf_verdict({"now": 0.0}, 1, 1) == ["The frame time could not be measured."]


@needs_qt
def test_check_runs_and_restores_the_view(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QMessageBox
    import gpucheck
    app = QApplication.instance() or QApplication([])
    shown = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda p, t, txt: shown.append(txt)))
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(500, 400)
        app.processEvents()
        v.show_model(gpucheck.build_emissive_scene(), "t", "")
        cam = v.renderer.GetActiveCamera()
        pos, fx = cam.GetPosition(), v.renderer.GetUseFXAA()
        vis = [p.GetVisibility() for p in v._perf_props()]
        v.perf_check()
        assert "As shown now" in shown[0] and "Model far away" in shown[0]
        assert cam.GetPosition() == pos and v.renderer.GetUseFXAA() == fx
        assert [p.GetVisibility() for p in v._perf_props()] == vis
        assert v.actors[0].GetMapper().GetStatic()
    finally:
        v.close()
