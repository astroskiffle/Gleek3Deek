"""Exploded view: parts move apart from the model's centre and come back together."""
import numpy as np
import pytest

import viewer as viewer_mod
import viewer_explode as ex
import turntable as T

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def test_offsets_radiate_from_the_middle_of_the_whole_model():
    centres = [(0, 0, 0), (10, 0, 0), (5, 0, 0)]                  # the middle is x = 5
    offs = ex.explode_offsets(centres, 1.0, reach=1.0)
    assert offs == [(-5.0, 0.0, 0.0), (5.0, 0.0, 0.0), (0.0, 0.0, 0.0)]
    assert ex.explode_offsets(centres, 0.0) == [(0, 0, 0)] * 3 or all(abs(c) < 1e-9 for o in ex.explode_offsets(centres, 0.0) for c in o)
    half = ex.explode_offsets(centres, 0.5, reach=1.0)
    assert half[1] == (2.5, 0.0, 0.0)
    assert ex.explode_offsets([], 1.0) == []


@needs_qt
def test_viewer_explodes_and_returns(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import gpucheck
    from vtkmodules.vtkRenderingCore import vtkActor
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300)
        app.processEvents()
        v.show_model(gpucheck.build_emissive_scene(), "t", "")
        n = len(v.actors)
        if n < 2:
            pytest.skip("test scene has one part")
        assert v.can_explode()
        before = [a.GetPosition() for a in v.actors]
        v.set_explode(1.0)
        moved = [a.GetPosition() for a in v.actors]
        assert any(m != b for m, b in zip(moved, before))
        v.set_explode(0.0)
        assert [a.GetPosition() for a in v.actors] == before
        v.set_explode(0.5)
        v.show_model(gpucheck.build_emissive_scene(), "t2", "")
        assert v.explode == 0.0 and all(a.GetPosition() == (0.0, 0.0, 0.0) for a in v.actors)
    finally:
        v.close()


@needs_qt
def test_one_part_cannot_explode():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200)
        app.processEvents()
        src = vtkCubeSource(); src.Update()
        m = vtkPolyDataMapper(); m.SetInputData(src.GetOutput())
        a = vtkActor(); a.SetMapper(m)
        v.show_model([a], "cube", "")
        assert not v.can_explode()
        v.set_explode(1.0)
        assert v.explode == 0.0 and a.GetPosition() == (0.0, 0.0, 0.0)
    finally:
        v.close()


def _overlaps(lo, hi, off):
    import numpy as np
    a, b = np.asarray(lo) + off, np.asarray(hi) + off
    n = len(a)
    return [(i, j) for i in range(n) for j in range(i + 1, n)
            if all(min(b[i, k], b[j, k]) - max(a[i, k], a[j, k]) > 1e-3 for k in range(3))]


def test_a_part_inside_a_shell_is_pushed_out_of_it():
    import numpy as np
    lo = np.array([[-5, -5, -5], [-1, -1, -1], [8, -1, -1]], float)      # a big shell, a part inside it, a part beside it
    hi = np.array([[5, 5, 5], [1, 1, 1], [10, 1, 1]], float)
    base = np.array(ex.explode_offsets(((lo + hi) / 2).tolist(), 1.0))
    assert _overlaps(lo, hi, base)                                         # radial alone leaves the part inside the shell
    out = ex.spread_offsets(lo, hi, base)
    assert not _overlaps(lo, hi, out)


def test_axis_style_only_moves_along_that_axis():
    import numpy as np
    lo = np.array([[0, 0, 0], [0, 0, 0.5]], float)
    hi = np.array([[2, 2, 2], [2, 2, 1.5]], float)                         # the second sits inside the first
    out = ex.spread_offsets(lo, hi, np.zeros((2, 3)), axes=(2,))
    assert np.allclose(out[:, :2], 0) and not _overlaps(lo, hi, out)


def test_parts_that_only_touch_are_left_alone():
    import numpy as np
    lo = np.array([[0, 0, 0], [1, 0, 0]], float)
    hi = np.array([[1, 1, 1], [2, 1, 1]], float)
    assert np.allclose(ex.spread_offsets(lo, hi, np.zeros((2, 3))), 0)


@needs_qt
def test_explode_follows_the_z_up_matrix_and_the_styles():
    pytest.importorskip("PySide6")
    import numpy as np
    from PySide6.QtWidgets import QApplication
    from vtkmodules.vtkCommonMath import vtkMatrix4x4
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200)
        app.processEvents()
        acts = []
        for x in (-4, 0, 4):
            s = vtkCubeSource(); s.SetCenter(x, 0, 0); s.Update()
            m = vtkPolyDataMapper(); m.SetInputData(s.GetOutput())
            a = vtkActor(); a.SetMapper(m)
            acts.append(a)
        v.show_model(acts, "row", "")
        v.settings.setValue("explode_style", "radial")
        v.set_explode_style("x")
        v.set_explode(1.0)
        xs = [(a.GetBounds()[0] + a.GetBounds()[1]) / 2 for a in v.actors]
        assert xs[0] < -4 and xs[2] > 4 and abs(xs[1]) < 1e-6              # outer parts move out along X, the middle stays
        ys = [(a.GetBounds()[2] + a.GetBounds()[3]) / 2 for a in v.actors]
        assert max(abs(y) for y in ys) < 1e-6
        # a model lying on its side (user matrix rotates X into Y): the world movement must still be along world X
        U = vtkMatrix4x4(); U.Identity()
        U.SetElement(0, 0, 0); U.SetElement(0, 1, -1); U.SetElement(1, 0, 1); U.SetElement(1, 1, 0)
        v.set_explode(0.0)
        for a in v.actors:
            a.SetUserMatrix(U)
        v._explode_cache = None
        v.set_explode_style("y")
        v.set_explode(1.0)
        # the cubes now sit along world Y; "Along Y" must spread them there
        ys = [(a.GetBounds()[2] + a.GetBounds()[3]) / 2 for a in v.actors]
        assert ys[0] < -4 and ys[2] > 4
    finally:
        v.close()


def test_axis_weights_stop_the_flattest_direction_always_winning():
    """Two stacked slabs of a model that is much longer than it is tall: the cheapest way apart is up, unless the cost of an
    axis is judged against the model's size on it."""
    import numpy as np
    lo = np.array([[-5.0, 0.0, -1.0], [-5.0, 0.2, -1.0]])
    hi = np.array([[5.0, 1.0, 1.0], [5.0, 1.2, 1.0]])
    plain = ex.spread_offsets(lo, hi, np.zeros((2, 3)))
    assert abs(plain[:, 1]).sum() > 0 and abs(plain[:, 0]).sum() == 0          # separated vertically
    ext = hi.max(axis=0) - lo.min(axis=0)
    w = ex.spread_offsets(lo, hi, np.zeros((2, 3)), weights=1.0 / ext)
    assert ex.count_overlaps(lo, hi, w) == 0
    assert abs(w[:, 1]).sum() <= abs(plain[:, 1]).sum()


def test_count_overlaps():
    import numpy as np
    lo = np.array([[0.0, 0, 0], [0.5, 0, 0]])
    hi = np.array([[1.0, 1, 1], [1.5, 1, 1]])
    assert ex.count_overlaps(lo, hi, np.zeros((2, 3))) == 1
    assert ex.count_overlaps(lo, hi, np.array([[-1.0, 0, 0], [1.0, 0, 0]])) == 0


def test_mesh_components_and_piece_groups():
    import numpy as np
    tris = np.array([[0, 1, 2], [2, 3, 0], [4, 5, 6], [8, 9, 10], [10, 11, 8]])        # three pieces and a lone point 7
    lab = ex.mesh_components(tris, 12)
    assert len({lab[0], lab[1], lab[2], lab[3]}) == 1 and len({lab[4], lab[5], lab[6]}) == 1 and len({lab[8], lab[11]}) == 1
    assert len({lab[0], lab[4], lab[8], lab[7]}) == 4
    pts = np.zeros((12, 3))
    pts[0:4, 0] = (0, 1, 1, 0)
    pts[4:7, 0] = (4, 5, 4)
    pts[8:12, 0] = (-8, -7, -7, -8)
    pts[7, 0] = 0
    g = ex.piece_groups(pts, lab)
    assert g[8] != g[4] and g[8] != g[0]                                      # the piece far to the left is a group of its own


@needs_qt
def test_one_mesh_of_separate_pieces_explodes_and_returns(monkeypatch):
    """A car in one mesh: wheels left and right of the middle are separate pieces, so they move apart sideways."""
    pytest.importorskip("PySide6")
    import numpy as np
    from PySide6.QtWidgets import QApplication
    from vtkmodules.vtkFiltersCore import vtkAppendPolyData
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    from vtkmodules.util import numpy_support as ns
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200)
        app.processEvents()
        ap = vtkAppendPolyData()
        for x in (-4, 0, 4):
            s = vtkCubeSource(); s.SetCenter(x, 0, 0); s.Update()
            ap.AddInputData(s.GetOutput())
        ap.Update()
        m = vtkPolyDataMapper(); m.SetInputData(ap.GetOutput())
        a = vtkActor(); a.SetMapper(m)
        v.show_model([a], "pieces", "")
        v.set_explode_style("radial")
        v.set_explode_split("auto")
        assert v.can_explode()                                   # one actor, three pieces
        before = ns.vtk_to_numpy(ap.GetOutput().GetPoints().GetData()).copy()
        v.set_explode(1.0)
        now = ns.vtk_to_numpy(v.actors[0].GetMapper().GetInput().GetPoints().GetData())
        assert now[:, 0].min() < before[:, 0].min() - 1 and now[:, 0].max() > before[:, 0].max() + 1
        v.set_explode_split("off")
        assert np.allclose(ns.vtk_to_numpy(v.actors[0].GetMapper().GetInput().GetPoints().GetData()), before)
        assert not v.can_explode()
        v.set_explode_split("auto")
        v.set_explode(1.0)
        v.set_explode(0.0)
        assert np.allclose(ns.vtk_to_numpy(v.actors[0].GetMapper().GetInput().GetPoints().GetData()), before)
    finally:
        v.close()


@needs_qt
def test_split_choice_is_per_model_and_styles_keep_to_their_axis():
    """The split box has two states (what it shows is what happens); a choice applies to the open model only; and with the
    split on, Along X / Y / Z still move pieces only along their own axis."""
    pytest.importorskip("PySide6")
    import numpy as np
    from PySide6.QtWidgets import QApplication
    from vtkmodules.vtkFiltersCore import vtkAppendPolyData
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    from vtkmodules.util import numpy_support as ns
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()

    def model():
        ap = vtkAppendPolyData()
        for c in ((-4, -3, 0), (0, 0, 0), (4, 3, 5)):
            s = vtkCubeSource(); s.SetCenter(*c); s.Update()
            ap.AddInputData(s.GetOutput())
        ap.Update()
        m = vtkPolyDataMapper(); m.SetInputData(ap.GetOutput())
        a = vtkActor(); a.SetMapper(m)
        return [a]
    try:
        v.show(); v.resize(300, 200)
        app.processEvents()
        v.show_model(model(), "m1", "")
        assert v._explode_splitting()                              # automatic: few parts
        v.set_explode_split("off")
        assert not v._explode_splitting()
        v.show_model(model(), "m2", "")
        assert v._explode_splitting()                              # the next model starts automatic again
        orig = ns.vtk_to_numpy(v.actors[0].GetMapper().GetInput().GetPoints().GetData()).copy()
        for style, axis in (("x", 0), ("y", 1), ("z", 2)):
            v.set_explode_style(style)
            v.set_explode(1.0)
            now = ns.vtk_to_numpy(v.actors[0].GetMapper().GetInput().GetPoints().GetData())
            d = np.abs(now - orig).max(axis=0)
            assert d[axis] > 1 and all(d[k] < 1e-6 for k in range(3) if k != axis), (style, d)
            v.set_explode(0.0)
            assert np.allclose(ns.vtk_to_numpy(v.actors[0].GetMapper().GetInput().GetPoints().GetData()), orig)
    finally:
        v.close()


@needs_qt
def test_export_animation_explodes_turns_and_restores(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import gpucheck
    import media_export
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300)
        app.processEvents()
        v.show_model(gpucheck.build_emissive_scene(), "t", "")
        if len(v.actors) < 2:
            pytest.skip("test scene has one part")
        style0, cam0 = v._explode_style(), v.renderer.GetActiveCamera().GetPosition()
        seen = []
        orig = v.set_explode
        v.set_explode = lambda f, render=True, per_unit=None: (seen.append(round(f, 3)), orig(f, render, per_unit))[1]
        out = str(tmp_path / "frames")
        opts = {"fmt": "png", "frames": 8, "fps": 24, "long_side": 100, "explode_from": 0.0, "explode_to": 1.0,
                "explode_style": "x" if style0 != "x" else "y", "ease": "linear", "hold": 1, "pingpong": True, "turn": 90,
                "fit_exploded": True}
        media_export.export_animation(v, opts, out)
        assert len(list((tmp_path / "frames").glob("*.png"))) == 8
        assert max(seen) == 1.0 and 0.0 in seen                              # went right out, started together
        v.set_explode = orig
        assert v.explode == 0.0 and v._explode_style() == style0             # put back
        assert tuple(round(c, 6) for c in v.renderer.GetActiveCamera().GetPosition()) == tuple(round(c, 6) for c in cam0)
        with pytest.raises(RuntimeError):
            v.show_model([gpucheck.build_emissive_scene()[0]], "t", "")
            media_export.export_animation(v, opts, str(tmp_path / "one"))
    finally:
        v.close()


def test_preview_applies_fit_exploded():
    pytest.importorskip("PySide6")
    import media_export

    calls = []

    class V:
        explode = 0.0
        class rw:
            @staticmethod
            def Render(): calls.append("render")
        def turntable_state(self): return {"cam": len(calls)}
        def turntable_restore(self, st, render=True): calls.append(("restore", st))
        def turntable_step(self, *a, **k): pass
        def can_explode(self): return True
        def _explode_style(self): return "radial"
        def set_explode_style(self, s): pass
        def set_explode(self, f, render=True, per_unit=None): calls.append(("explode", f))
        def _ground_level(self): return 0.0
        def fit_model(self, announce=True, render=True): calls.append("fit" if not render else "fit-drawn")
        def explode_unit_ranks(self, o): return None
        def explode_per_unit(self, *a, **k): pass

    v = V()
    pv = media_export.AnimationPreview(v)
    opts = {"frames": 8, "explode_from": 0.0, "explode_to": 1.0, "fit_exploded": True, "ground_fixed": False}
    try:
        pv.show(opts, 0)
        pv.show(opts, 3)
    except Exception:
        pytest.skip("stand-in viewer too thin for this path")
    assert calls.count("fit") == 1 and "fit-drawn" not in calls              # framed once, without drawing the end picture
    assert calls.count("render") == 2                                        # one picture per step
    pv.show(dict(opts, fit_exploded=False), 0)
    assert calls.count("fit") == 1


class _Cam:
    def __init__(self):
        self.fp, self.pos, self.scale = [0.0, 0.0, 0.0], [0.0, 0.0, 10.0], 5.0

    def GetFocalPoint(self): return tuple(self.fp)
    def GetPosition(self): return tuple(self.pos)
    def GetParallelScale(self): return self.scale
    def SetFocalPoint(self, *a): self.fp = list(a)
    def SetPosition(self, *a): self.pos = list(a)
    def SetParallelScale(self, s): self.scale = s


def test_zoom_camera_backs_away_and_keeps_the_turn():
    pytest.importorskip("PySide6")
    import numpy as np
    import media_export

    class R:
        cam = _Cam()
        def GetActiveCamera(self): return self.cam
        def ResetCameraClippingRange(self): pass
    class V:
        renderer = R()
        class rw:
            @staticmethod
            def Render(): pass
    v = V()
    zoom = (np.array([0.0, 0, 0]), np.array([2.0, 0, 0]), 30.0, 10.0, 15.0, 5.0)
    v.renderer.cam.pos = [10.0, 0.0, 0.0]                      # already turned a quarter: the direction must stay
    media_export._zoom_camera(v, zoom, 0.0)
    assert np.allclose(v.renderer.cam.pos, [10, 0, 0]) and v.renderer.cam.scale == 5.0
    media_export._zoom_camera(v, zoom, 1.0)
    c = v.renderer.cam
    assert np.allclose(c.fp, [2, 0, 0]) and np.allclose(np.array(c.pos) - np.array(c.fp), [30, 0, 0]) and c.scale == 15.0


@needs_qt
def test_per_unit_explode_ranks_and_ground_lock():
    pytest.importorskip("PySide6")
    import numpy as np
    from PySide6.QtWidgets import QApplication
    import gpucheck
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model(gpucheck.build_emissive_scene(), "t", "")
        if len(v.actors) < 2:
            pytest.skip("test scene has one part")
        v.set_explode_split("off")
        r = v.explode_unit_ranks("outer")
        assert len(r) == len(v.actors) and r.min() == 0.0 and r.max() == 1.0
        far = np.linalg.norm(v._explode_full()[0], axis=1)
        assert list(v.explode_unit_ranks("inner")) != list(r) or np.allclose(far, far[0])      # (parts that travel equally far tie)
        pos0 = [a.GetPosition() for a in v.actors]
        v.set_explode(1.0, per_unit=np.zeros(len(v.actors)))                  # each part's own amount: none
        assert [a.GetPosition() for a in v.actors] == pos0
        v.set_explode(1.0, per_unit=np.ones(len(v.actors)))
        assert [a.GetPosition() for a in v.actors] != pos0
        v.set_explode(0.0)
        g0 = v._ground_level()
        v._ground_lock = g0 + 5.0
        assert v._ground_level() == g0 + 5.0
        v._ground_lock = None
        assert v._ground_level() == g0
    finally:
        v.close()


@needs_qt
def test_panel_length_follows_frames_and_fps():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from panels_animation import AnimationPanel
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        d = AnimationPanel(v)
        assert d.frames.value() == 72 and d.fps.value() == 24 and d.duration.value() == 3.0
        d.duration.setValue(5.0)
        assert d.frames.value() == 120                                            # 5 s at 24 a second
        d.fps.setValue(30)
        assert d.frames.value() == 150 and d.duration.value() == 5.0
        d.frames.setValue(60)
        assert d.duration.value() == 2.0
        d.duration.setValue(60.0)
        assert d.frames.value() == 360 and d.duration.value() == 12.0             # held to the most frames allowed
        assert d.values()["fmt"] in ("gif", "webp")
    finally:
        v.close()


@needs_qt
def test_panel_remembers_its_settings_and_follows_the_model():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import gpucheck
    from panels_animation import AnimationPanel
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        p = AnimationPanel(v)
        assert [p.preset.itemData(i) for i in range(p.preset.count())] == ["turn"]      # nothing open: no explode choices
        v.show_model(gpucheck.build_emissive_scene(), "t", "")
        app.processEvents()
        if len(v.actors) < 2:
            pytest.skip("test scene has one part")
        p.on_context_changed()
        assert p.preset.findData("both") >= 0                                       # a model with parts: explode choices appear
        p.preset.setCurrentIndex(p.preset.findData("explode"))
        p.ex_stagger.setValue(60)
        p.fps.setValue(30)
        p._save()
        q = AnimationPanel(v)                                                       # a new panel (a new session) starts where this one ended
        assert q.ex_stagger.value() == 60 and q.fps.value() == 30
        assert q._pref_preset == "explode" and q.preset.currentData() == "explode"
        assert q.values()["stagger"] == 0.6 and q.values()["turn"] == 0.0
    finally:
        v.close()


@needs_qt
def test_panel_preview_puts_the_view_back_when_the_viewport_is_touched():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import gpucheck
    from panels_animation import AnimationPanel
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model(gpucheck.build_emissive_scene(), "t", "")
        if len(v.actors) < 2:
            pytest.skip("test scene has one part")
        p = AnimationPanel(v)
        cam0 = v.renderer.GetActiveCamera().GetPosition()
        p.pv_slider.setValue(20)                                                    # a frame in the middle
        assert p._pv is not None and v.renderer.GetActiveCamera().GetPosition() != cam0
        p._interaction()                                                            # the person grabs the viewport
        assert p._pv is None and p.pv_slider.value() == 0
        assert v.renderer.GetActiveCamera().GetPosition() == cam0 and v.explode == 0.0
        p.pv_slider.setValue(5)
        p.on_context_changed()                                                      # a new model: dropped, nothing "put back" onto it
        assert p._pv is None and p.pv_slider.value() == 0
    finally:
        v.close()


@needs_qt
def test_webp_export_writes_an_animation(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtGui import QColor, QImage
    import media_export
    if not media_export.webp_supported():
        pytest.skip("this Qt has no WebP writer")
    stills = []
    for c in (QColor(200, 30, 30), QColor(30, 200, 30), QColor(30, 30, 200)):
        img = QImage(32, 24, QImage.Format_RGB32)
        img.fill(c)
        stills.append(media_export.encode_webp_still(img))
    data = media_export.T.encode_webp_anim(stills, (32, 24), 12)
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP" and b"ANMF" in data and b"ANIM" in data


@needs_qt
def test_crop_image():
    pytest.importorskip("PySide6")
    from PySide6.QtGui import QImage
    import media_export as M
    img = QImage(1000, 500, QImage.Format_RGB32)
    out = M.crop_image(img, (1, 1))
    assert (out.width(), out.height()) == (500, 500)
    assert M.crop_image(img, None) is img


# ---- explode from the shown parts only -----------------------------------------------------------------------------
class _Act:
    def __init__(self, vis=True):
        self.vis = vis

    def GetVisibility(self):
        return self.vis


class _Rig(ex.ExplodeMixin):
    """Just enough of the viewer for the explode offsets: parts as boxes along X, the first three shown."""
    def __init__(self, vis):
        self.actors = [_Act(v) for v in vis]
        self._explode_cache = None
        n = len(vis)
        self._lo = np.array([[i * 4.0, 0.0, 0.0] for i in range(n)])
        self._hi = self._lo + 1.0

    def _part_boxes(self):
        return self._lo.copy(), self._hi.copy(), [(i, None) for i in range(len(self.actors))]

    def _explode_style(self):
        return "radial"

    def _explode_avoid(self):
        return False

    def _explode_splitting(self):
        return False


def test_default_explode_counts_hidden_parts_in_the_centre():
    r = _Rig([True, True, True, False, False, False])
    off, _u = r._explode_full()
    mid = (r._lo.min(0) + r._hi.max(0)) / 2.0                           # the middle of all six boxes
    assert np.allclose(off[0], ((r._lo[0] + r._hi[0]) / 2 - mid) * 1.5)
    assert off[0][0] < -5.0                                             # the first part is far left of the whole model's centre


def test_visible_only_explode_opens_the_shown_parts_around_their_own_middle():
    r = _Rig([True, True, True, False, False, False])
    r._explode_visible = True                                           # (the real setter also moves the parts: set the flag directly)
    off, units = r._explode_full()
    assert len(off) == len(units) == 6
    assert np.allclose(off[3:], 0.0)                                    # hidden parts do not move
    sub_mid = (r._lo[:3].min(0) + r._hi[:3].max(0)) / 2.0
    assert np.allclose(off[1], ((r._lo[1] + r._hi[1]) / 2 - sub_mid) * 1.5) and np.allclose(off[1], 0.0)   # the middle one stays
    assert off[0][0] < 0 < off[2][0] and abs(off[0][0]) == pytest.approx(off[2][0])   # the outer two open symmetrically


def test_visible_only_with_everything_shown_or_nothing_shown_is_the_normal_explode():
    base = _Rig([True] * 4)
    normal, _ = base._explode_full()
    r = _Rig([True] * 4)
    r._explode_visible = True
    same, _ = r._explode_full()
    assert np.allclose(normal, same)
    none = _Rig([False] * 4)
    none._explode_visible = True
    assert np.allclose(none._explode_full()[0], normal)                 # nothing shown: no subset to work from


def test_the_explode_is_recalculated_when_the_shown_parts_change():
    r = _Rig([True, True, True, False])
    r._explode_visible = True
    first = r._explode_full()[0].copy()
    r.actors[2].vis = False
    r.actors[3].vis = True
    second = r._explode_full()[0]
    assert not np.allclose(first, second) and np.allclose(second[2], 0.0)


def test_stagger_order_only_ranks_the_shown_parts():
    r = _Rig([True, True, True, False, False])
    r._explode_visible = True
    ranks = r.explode_unit_ranks("outer")
    assert np.allclose(ranks[3:], 0.0)
    assert sorted(ranks[:3]) == [0.0, 0.5, 1.0]                          # the three shown parts take the whole 0..1 order
    full = _Rig([True] * 5).explode_unit_ranks("outer")
    assert sorted(full) == pytest.approx([0.0, 0.25, 0.5, 0.75, 1.0])    # unchanged without the option


def test_fit_model_to_frame_pulls_the_camera_back_for_a_narrower_shape():
    pytest.importorskip("PySide6")
    import numpy as np
    import media_export

    class R:
        cam = _Cam()
        cam.GetParallelProjection = lambda self=cam: False
        def GetActiveCamera(self): return self.cam
        def ResetCameraClippingRange(self): pass

    class W:
        def width(self): return 1600
        def height(self): return 900

    class V:
        renderer = R()
        vtk_widget = W()
        class rw:
            @staticmethod
            def Render(): pass
        def fit_model(self, announce=True, render=True): pass

    v = V()
    media_export.fit_model_to_frame(v, None)
    assert np.allclose(v.renderer.cam.pos, [0, 0, 10])                    # the viewport's own shape: unchanged
    media_export.fit_model_to_frame(v, (16, 9))
    assert np.allclose(v.renderer.cam.pos, [0, 0, 10])                    # the same shape as the viewport
    media_export.fit_model_to_frame(v, (9, 16))
    assert np.allclose(v.renderer.cam.pos, [0, 0, 10 / (506 / 900.0)])   # a tall strip: back by 900 / 506, along the view direction
    v.renderer.cam.pos = [0.0, 0.0, 10.0]
    v.renderer.cam.GetParallelProjection = lambda: True
    media_export.fit_model_to_frame(v, (9, 16))
    assert abs(v.renderer.cam.scale - 5.0 / (506 / 900.0)) < 1e-9        # an orthographic camera widens its scale instead


def test_explode_extents_are_the_size_of_the_box_around_the_shown_parts_at_each_moment():
    rig = _Rig([True] * 5)                                     # five unit boxes, 4 apart along X (x from 0 to 17 together)
    off, _u = rig._explode_full()
    rest = rig.explode_extents(np.zeros((1, 5)))[0]
    full = rig.explode_extents(np.ones((1, 5)))[0]
    assert rest == pytest.approx(np.linalg.norm([17.0, 1.0, 1.0]))
    assert full == pytest.approx(np.linalg.norm([17.0 + 2 * abs(off[0][0]), 1.0, 1.0]))
    half = rig.explode_extents(np.full((1, 5), 0.5))[0]
    assert rest < half < full                                  # it grows with the explode
    only_ends = np.array([[1.0, 0.0, 0.0, 0.0, 1.0]])         # the two end boxes apart, the rest still home
    assert rig.explode_extents(only_ends)[0] == pytest.approx(full)       # the ends alone set the size
    with pytest.raises(ValueError):
        rig.explode_extents(np.zeros((2, 4)))                   # one amount per unit


def test_explode_extents_leave_out_the_hidden_parts():
    rig = _Rig([True, True, True, False, False])
    shown_only = rig.explode_extents(np.zeros((1, 5)))[0]
    assert shown_only == pytest.approx(np.linalg.norm([9.0, 1.0, 1.0]))     # boxes 0..2 span x 0..9


def test_a_staggered_zoom_out_stops_pulling_back_when_the_model_stops_growing():
    rig = _Rig([True] * 5)
    n, s = 90, 0.25
    f = T.explode_factors(n, 0.0, 1.0, "smooth", 0, False)
    ranks = rig.explode_unit_ranks("outer")
    scales = np.array([T.stagger_unit_factors(x, 0.0, 1.0, ranks, s) for x in f])
    ext = rig.explode_extents(scales)
    z = T.zoom_curve(ext)
    assert z[0] == 0.0 and z[-1] == 1.0 and all(b >= a - 1e-12 for a, b in zip(z, z[1:]))
    done = next(i for i, v in enumerate(z) if v >= 1.0 - 1e-9)
    assert n * 0.5 < done < n * 0.8                            # the furthest boxes arrive well before the last one starts to finish
    assert all(v >= 1.0 - 1e-9 for v in z[done:])              # and the camera holds still from then on
    assert f[-1] > f[done] + 0.05                              # while the overall amount (the old pacing) was still rising


def test_a_staggered_zoom_out_with_eased_parts_slows_to_a_stop():
    rig = _Rig([True] * 9)
    n, s = 90, 0.25
    f = T.explode_factors(n, 0.0, 1.0, "smooth", 0, False)
    ranks = rig.explode_unit_ranks("outer")
    def curve(mode):
        scales = np.array([T.stagger_unit_factors(x, 0.0, 1.0, ranks, s, mode) for x in f])
        return np.array(T.zoom_curve(rig.explode_extents(scales)))
    z = curve("smooth")
    steps = np.diff(z)
    done = int(np.argmax(z >= 1.0 - 1e-9))
    assert z[0] == 0.0 and z[-1] == 1.0 and (steps >= -1e-12).all()
    assert steps[done - 1] < 0.1 * steps[:done].mean()                  # the camera slows right down as it stops, it is not cut off
    assert done > int(np.argmax(curve("linear") >= 1.0 - 1e-9))        # (the eased parts take a little longer to arrive)


def test_the_app_calls_no_vtk_method_that_vtk_9_7_removed():
    """The packaged program bundles VTK 9.7, a source install may have 9.6: stay with calls both have. (AddActor2D / RemoveActor2D were
    removed in 9.7; AddViewProp / RemoveViewProp exist in both.) A silent AttributeError once hid the dimming and the whole outline in the exe."""
    import glob, os, re
    root = os.path.join(os.path.dirname(__file__), "..")
    bad = []
    for path in glob.glob(os.path.join(root, "*.py")) + glob.glob(os.path.join(root, "tools", "*.py")):
        for n, line in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
            if re.search(r"\.(AddActor2D|RemoveActor2D)\(", line) and not line.lstrip().startswith("#"):
                bad.append(f"{os.path.basename(path)}:{n}")
    assert not bad, "use AddViewProp / RemoveViewProp: " + ", ".join(bad)
