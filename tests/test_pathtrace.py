import math
import os
import sys

import numpy as np
import pytest

import pt_core
from pt_core import ProgressiveImage, PtMesh


def test_render_size_is_capped_scaled_even_and_never_tiny():
    assert pt_core.render_size(3200, 1800) == (1600, 900)
    assert pt_core.render_size(800, 600, 0.5) == (400, 300)
    w, h = pt_core.render_size(801, 601, 0.5)
    assert w % 2 == 0 and h % 2 == 0
    assert pt_core.render_size(5, 5) == (16, 16)


def test_camera_key_ignores_float_noise_but_sees_real_moves():
    a = pt_core.camera_key((1, 2, 3), (0, 0, 0), (0, 1, 0), 30, False, 800, 600)
    assert a == pt_core.camera_key((1 + 1e-9, 2, 3), (0, 0, 0), (0, 1, 0), 30, False, 800, 600)
    assert a != pt_core.camera_key((1.01, 2, 3), (0, 0, 0), (0, 1, 0), 30, False, 800, 600)
    assert a != pt_core.camera_key((1, 2, 3), (0, 0, 0), (0, 1, 0), 30, False, 801, 600)


def test_camera_params_are_plain_numbers():
    c = pt_core.camera_params((1, 2, 3), (0, 0, 0), (0, 0, 1), 30.0, 640, 480)
    assert c["origin"] == [1.0, 2.0, 3.0] and c["fov_y"] == 30.0 and (c["w"], c["h"]) == (640, 480)


def test_srgb_encode_endpoints_and_clipping():
    out = pt_core.srgb_encode(np.array([-1.0, 0.0, 0.5, 1.0, 5.0]))
    assert list(out[[0, 1, 3, 4]]) == [0, 0, 255, 255] and 185 <= out[2] <= 190


def test_progressive_image_averages_by_sample_count_and_stops():
    p = ProgressiveImage()
    assert p.mean() is None and not p.done()
    p.add(np.full((2, 2, 3), 1.0), 4)
    p.add(np.full((2, 2, 3), 3.0), 12)
    assert p.spp == 16 and np.allclose(p.mean(), 2.5)
    p.reset()
    assert p.spp == 0 and p.mean() is None
    p.spp = pt_core.MAX_SPP
    assert p.done()
    assert ProgressiveImage().next_batch() < 16


def _mesh(uv=True, nrm=True):
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    return PtMesh("m", v, np.array([[0, 1, 2], [1, 3, 2]]), v.copy() if nrm else None,
                  np.array([[0, 0], [1, 0], [0, 1], [1, 1]], float) if uv else None)


@pytest.mark.parametrize("uv,nrm,face", [(True, True, "f 1/1/1 2/2/2 3/3/3"), (True, False, "f 1/1 2/2 3/3"),
                                          (False, True, "f 1//1 2//2 3//3"), (False, False, "f 1 2 3")])
def test_obj_has_the_right_face_form(tmp_path, uv, nrm, face):
    p = tmp_path / "a.obj"
    pt_core.write_obj(str(p), _mesh(uv, nrm))
    lines = p.read_text().splitlines()
    assert face in lines
    assert sum(l.startswith("v ") for l in lines) == 4
    assert sum(l.startswith("vt ") for l in lines) == (4 if uv else 0)
    assert sum(l.startswith("vn ") for l in lines) == (4 if nrm else 0)


def test_without_the_extra_the_path_traced_view_says_how_to_get_it(monkeypatch):
    import pt_backend
    monkeypatch.setattr(pt_backend, "_PROBE", None)
    monkeypatch.setitem(sys.modules, "mitsuba", None)             # makes `import mitsuba` fail
    ok, why = pt_backend.probe()
    assert not ok and "pip install mitsuba" in why
    monkeypatch.setattr(pt_backend, "_PROBE", None)


def _env():
    pytest.importorskip("PySide6.QtWidgets")
    import environment
    return environment


def test_envmap_for_the_path_tracer_puts_the_sky_overhead():
    env = _env()
    disp = np.zeros((64, 128, 3), np.float32)
    disp[:8] = [1.0, 0.0, 0.0]                                 # the top of the panorama is red
    out = env.mitsuba_envmap(disp, "Y", 0.0, 128)
    assert out.shape == (64, 128, 3)
    assert out[0].mean(0)[0] > 0.9 and out[-1].mean(0)[0] < 0.1           # row 0 looks up (+Y), the last row looks down
    outz = env.mitsuba_envmap(disp, "Z", 0.0, 128)                         # a Z-up model: the sky is overhead along +Z,
    assert outz[32, 64, 0] > 0.9 and outz[0].mean(0)[0] < 0.1             # which the path tracer sees as its horizon


def test_envmap_yaw_turns_the_sky_round_the_up_axis():
    env = _env()
    disp = np.zeros((64, 128, 3), np.float32)
    disp[28:36, 100:108] = 1.0                                 # a bright patch on the horizon
    a = env.mitsuba_envmap(disp, "Y", 0.0, 128)
    b = env.mitsuba_envmap(disp, "Y", 90.0, 128)
    ca = np.unravel_index(a.sum(2).argmax(), a.shape[:2])[1]
    cb = np.unravel_index(b.sum(2).argmax(), b.shape[:2])[1]
    assert abs(((cb - ca) % 128) - 32) <= 2 or abs(((ca - cb) % 128) - 32) <= 2       # a quarter turn


def test_mesh_from_a_real_actor_keeps_uvs_and_picture_order_textures():
    pytest.importorskip("PySide6.QtWidgets")
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper, vtkTexture
    from vtkmodules.vtkCommonDataModel import vtkImageData
    from vtkmodules.vtkFiltersSources import vtkPlaneSource
    from vtkmodules.util import numpy_support
    import viewer_pathtrace as vp
    src = vtkPlaneSource()
    src.Update()
    mapper = vtkPolyDataMapper()
    mapper.SetInputData(src.GetOutput())
    a = vtkActor()
    a.SetMapper(mapper)
    if "Mock" in type(a).__name__ or "Mock" in type(mapper).__name__:
        pytest.skip("mocked VTK")
    img = vtkImageData()
    img.SetDimensions(2, 2, 1)
    px = np.array([[10, 0, 0], [20, 0, 0], [30, 0, 0], [40, 0, 0]], np.uint8)    # VTK order: bottom row first
    img.GetPointData().SetScalars(numpy_support.numpy_to_vtk(px, deep=True))
    tex = vtkTexture()
    tex.SetInputData(img)
    a.SetTexture(tex)
    m = vp.mesh_from_actor(a)
    assert m.verts.shape == (4, 3) and m.faces.shape == (2, 3) and m.uv.shape == (4, 2)
    assert m.base_tex.shape == (2, 2, 3) and m.base_tex[0, 0, 0] == 30 and m.base_tex[1, 0, 0] == 10     # top row first
    assert m.matrix.shape == (4, 4) and m.opacity == 1.0


# ----- the viewer end of it, with a stand-in for the GPU renderer
import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


class FakeTracer:
    built = 0

    def __init__(self, meshes, env_image=None, env_rgb=(0.8, 0.8, 0.8)):
        FakeTracer.built += 1
        self.meshes, self.calls, self.closed = meshes, [], False

    def render(self, cam, spp, seed=0):
        self.calls.append((cam["w"], cam["h"], spp))
        return np.full((cam["h"], cam["w"], 3), 0.5, np.float32)

    def denoise(self, arr):
        return arr

    def close(self):
        self.closed = True


def _box_actor():
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    s = vtkCubeSource()
    s.Update()
    m = vtkPolyDataMapper()
    m.SetInputData(s.GetOutput())
    a = vtkActor()
    a.SetMapper(m)
    return a


@needs_qt
def test_path_traced_view_runs_refines_and_leaves(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", FakeTracer)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        v.set_pathtrace(True)
        assert v.pt_on and v._pt is not None and v._pt_label.isVisible() and v.act_pt.isChecked()
        v._pt_tick()                                                  # first look: the camera is new, so a quick small picture
        assert v._pt.calls[-1][2] == 2 and v._pt_label.pixmap() is not None and not v._pt_label.pixmap().isNull()
        v._pt_moving_until = 0                                        # the camera has been still for a while
        for _ in range(60):
            v._pt_tick()
        assert v._pt_prog.done()                                      # refined all the way, then stops asking the renderer
        n = len(v._pt.calls)
        v._pt_tick()
        assert len(v._pt.calls) == n
        built = FakeTracer.built
        v.actors[0].GetProperty().SetOpacity(0.5)                     # a material changed: the scene is rebuilt
        v._pt_tick()
        assert FakeTracer.built == built + 1
        tracer = v._pt
        v.set_pathtrace(False)
        assert not v.pt_on and v._pt is None and tracer.closed and not v._pt_label.isVisible() and not v.act_pt.isChecked()
    finally:
        v.close()


@needs_qt
def test_path_traced_view_refuses_politely(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    msgs = []
    v.message.connect(msgs.append)
    try:
        v.show(); app.processEvents()
        v.set_pathtrace(True)                                         # no model yet
        assert not v.pt_on and any("model" in m for m in msgs)
        v.show_model([_box_actor()], "x", "")
        monkeypatch.setattr(pt_backend, "probe", lambda: (False, "needs an NVIDIA card"))
        v.set_pathtrace(True)
        assert not v.pt_on and "needs an NVIDIA card" in msgs[-1] and not v.act_pt.isChecked()
        monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
        monkeypatch.setattr(pt_backend, "PathTracer", FakeTracer)
        v.renderer.GetActiveCamera().ParallelProjectionOn()
        v.set_pathtrace(True)
        assert not v.pt_on and "perspective" in msgs[-1]
        v.renderer.GetActiveCamera().ParallelProjectionOff()
        v.set_pathtrace(True)
        v.show_model([_box_actor()], "y", "")                         # opening another model leaves the view
        assert not v.pt_on
    finally:
        v.close()


@needs_qt
def test_mouse_events_on_the_picture_reach_the_3d_view(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    import pt_backend
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", FakeTracer)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(500, 400); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        before = v.renderer.GetActiveCamera().GetPosition()
        v.set_pathtrace(True)
        lab = v._pt_label
        c = lab.rect().center()
        QTest.mousePress(lab, Qt.LeftButton, Qt.NoModifier, c)
        for i in range(1, 6):
            QTest.mouseMove(lab, c + QPoint(i * 12, 0))
            app.processEvents()
        QTest.mouseRelease(lab, Qt.LeftButton, Qt.NoModifier, c + QPoint(60, 0))
        assert not np.allclose(before, v.renderer.GetActiveCamera().GetPosition())     # dragging the picture orbits the model
    finally:
        v.close()
