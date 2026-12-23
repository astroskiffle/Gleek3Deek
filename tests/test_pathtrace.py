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

    def __init__(self, meshes, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None):
        FakeTracer.built += 1
        self.meshes, self.env_image, self.sun, self.calls, self.closed = meshes, env_image, sun, [], False

    def render(self, cam, spp, seed=0, depth=None):
        self.calls.append((cam["w"], cam["h"], spp))
        img = np.full((cam["h"], cam["w"], 4), 0.5, np.float32)
        img[..., 3] = 1.0
        return img

    def denoise(self, arr):
        return arr

    relit = 0
    fast = True                              # does the light change in place?
    set_calls = 0

    def relight(self, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None):
        FakeTracer.relit += 1

    def set_light(self, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None):
        FakeTracer.set_calls += 1
        self.env_image, self.sun = env_image, sun
        self.fast_light = FakeTracer.fast
        if not FakeTracer.fast:
            self.relight(env_image, env_rgb, sun)
        return FakeTracer.fast

    def close(self):
        self.closed = True


def _tick_settled(v):
    """A scene change waits a moment before the rebuild (a slider may still be moving); let that moment pass."""
    v._pt_tick()
    for name in ("_pt_pending_t", "_pt_lpending_t"):
        if hasattr(v, name):
            setattr(v, name, getattr(v, name) - 1.0)
    v._pt_tick()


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
        _tick_settled(v)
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


# ----- lighting
def test_srgb_decode_undoes_the_display_curve_and_keeps_going_above_one():
    x = np.array([0.0, 0.2, 0.5, 1.0], np.float32)
    assert np.allclose(pt_core.srgb_decode(pt_core.to_display(x)), x, atol=2e-3)
    assert pt_core.srgb_decode(np.array([1.5]))[0] > 1.0


def test_exposure_and_tone_curves_finish_the_picture():
    x = np.full((1, 1, 3), 0.1, np.float32)
    base = pt_core.to_display(x)
    assert np.allclose(pt_core.to_display(x, 1.0), np.clip(base * 2, 0, 1), atol=1e-4)           # one stop doubles the display value
    for tone in ("reinhard", "aces"):
        out = pt_core.to_display(np.linspace(0, 20, 50, dtype=np.float32), 1.0, tone)
        assert out.max() <= 1.0 and out.min() >= 0.0 and np.all(np.diff(out) >= -1e-6)


def test_background_shows_where_the_model_is_not():
    img = np.ones((4, 2, 3), np.float32)
    alpha = np.zeros((4, 2), np.float32)
    alpha[:, 0] = 1.0
    out = pt_core.composite_background(img, alpha, (0, 0, 0), (1, 0, 0))                      # top red -> bottom black
    assert np.allclose(out[:, 0], 1.0)                                                           # covered: the model
    assert out[0, 1, 0] > out[-1, 1, 0] and out[-1, 1].max() < 0.3                              # uncovered: the gradient


def test_lighting_plan_follows_the_environment_panel():
    base = {"enabled": False, "lighting": True, "skybox": True, "pano_light": 0.0, "pbr": False, "floor": True, "ambient": 2.0,
            "exposure": 1.0, "tonemap": "aces"}
    off = pt_core.plan_lighting(base, True)
    assert off["source"] == "pano" and not off["sun"] and not off["floor"] and off["ev"] == 0 and off["tone"] == "none" and not off["show_sky"]
    assert pt_core.plan_lighting(base, False)["source"] == "hemisphere"
    on = dict(base, enabled=True)
    p = pt_core.plan_lighting(on, True)
    assert p["source"] == "hemisphere" and p["sun"] and p["floor"] and p["ambient"] == 2.0 and p["ev"] == 1.0 and p["tone"] == "aces"
    assert pt_core.plan_lighting(dict(on, pano_light=0.5), True)["source"] == "pano"
    assert pt_core.plan_lighting(dict(on, pbr=True), True)["show_sky"]
    assert not pt_core.plan_lighting(dict(on, pbr=True, skybox=False), True)["show_sky"]
    assert not pt_core.plan_lighting(dict(on, lighting=False), True)["sun"]


def test_hemisphere_envmap_puts_the_sky_colour_overhead():
    env = _env()
    e = {"sky": [0.0, 0.0, 1.0], "equator": [0.0, 1.0, 0.0], "ground": [1.0, 0.0, 0.0]}
    y = env.hemisphere_envmap(e, "Y", 1.0, 128)
    assert np.allclose(y[0].mean(0), [0, 0, 1], atol=0.1) and np.allclose(y[-1].mean(0), [1, 0, 0], atol=0.1)
    assert np.allclose(y[32].mean(0), [0, 1, 0], atol=0.1)                                       # the horizon row
    assert np.allclose(env.hemisphere_envmap(e, "Y", 0.5, 64)[0].mean(0), [0, 0, 0.5], atol=0.1)  # ambient scales it
    z = env.hemisphere_envmap(e, "Z", 1.0, 128)                                                  # Z-up: the sky is along +Z
    assert np.allclose(z[32, 64], [0, 0, 1], atol=0.15)


@needs_qt
def test_the_viewer_hands_the_environment_to_the_path_tracer(monkeypatch):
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
        v.env.update(enabled=True, lighting=True, floor=True, sun_int=0.5, sun_color=[1.0, 1.0, 1.0])
        v._sync_floor()
        v.set_pathtrace(True)
        t = v._pt
        assert t.sun is not None and t.env_image is not None and t.env_image.ndim == 3
        assert np.isclose(np.linalg.norm(t.sun["direction"]), 1.0, atol=1e-4) and t.sun["rgb"].min() > 0
        assert any(m.name == "ground" and m.two_sided for m in t.meshes)                         # the floor is part of the scene
        g = next(m for m in t.meshes if m.name == "ground")
        assert g.alpha_tex is not None and np.ptp(g.verts[:, 0]) > 0                              # a round, soft-edged ground that reaches far
        before = float(t.sun["rgb"].max())
        v.env["sun_int"] = 0.9                                                                   # a lighting change reaches the scene without rebuilding it
        built = FakeTracer.built
        _tick_settled(v)
        assert FakeTracer.built == built and v._pt is t and float(t.sun["rgb"].max()) > before
        v.env["enabled"] = False                                                                 # environment off: no sun, no ground
        _tick_settled(v)
        assert v._pt.sun is None and not any(m.name == "ground" for m in v._pt.meshes)
        v._pt_moving_until = 0
        v._pt_tick()
        shown = v._pt_label.pixmap().toImage().pixelColor(5, 5)
        v.env.update(enabled=True, exposure=-2.0)                                                # exposure: the picture is finished again, not re-rendered
        calls = len(v._pt.calls)
        _tick_settled(v)
        assert v._pt_label.pixmap().toImage().pixelColor(5, 5) != shown
    finally:
        v.close()


def test_despeckle_removes_fireflies_but_keeps_real_detail():
    flat = np.full((9, 9, 4), 0.2, np.float32)
    flat[..., 3] = 1.0
    spike = flat.copy()
    spike[4, 4, :3] = 80.0                                           # one pixel far too bright
    out = pt_core.despeckle(spike)
    assert out[4, 4, :3].max() < 1.5 and np.allclose(out[0, 0], flat[0, 0]) and out[4, 4, 3] == 1.0
    assert np.array_equal(pt_core.despeckle(flat), flat)             # smooth: untouched
    edge = flat.copy()
    edge[:, 5:, :3] = 6.0                                            # a real bright region with a hard edge
    assert np.allclose(pt_core.despeckle(edge), edge)
    glow = flat.copy()
    glow[3:6, 3:6, :3] = 4.0                                         # a small glow several pixels wide
    assert np.allclose(pt_core.despeckle(glow)[4, 4, :3], 4.0, atol=0.01) or pt_core.despeckle(glow)[4, 4, 0] > 2.5
    red = flat.copy()
    red[4, 4, :3] = (60.0, 10.0, 0.0)
    o = pt_core.despeckle(red)[4, 4, :3]
    assert o[0] > o[1] > o[2] and np.isclose(o[1] / o[0], 1 / 6, atol=1e-3)          # the colour of the speck is kept


# ----- glass and cut-outs
def _cube():
    v = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    f = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    return v, f


def test_closed_shell_versus_single_sheet():
    v, f = _cube()
    assert pt_core.is_closed(v, f)
    assert not pt_core.is_closed(v, f[:-2])                                      # a face missing: open
    assert not pt_core.is_closed(np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float), np.array([[0, 1, 2], [1, 3, 2]]))
    split = np.concatenate([v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]])                 # every corner split off (texture seams everywhere)
    n = len(f)
    assert pt_core.is_closed(split, np.stack([np.arange(n), np.arange(n) + n, np.arange(n) + 2 * n], 1))


def _tex(arr, name, mode, raw=False, xf=None):
    d = {"type": "bitmap", "name": name, "raw": raw}
    if xf is not None:
        d["xf"] = xf
    return d


def test_material_descriptions_for_glass_cutouts_and_plain_parts():
    v, f = _cube()
    plain = pt_core.bsdf_dict(PtMesh("p", v, f, rough=0.4, metal=0.2), _tex)
    assert plain["type"] == "principled" and plain["roughness"] == 0.4 and plain["metallic"] == 0.2
    veil = pt_core.bsdf_dict(PtMesh("p", v, f, opacity=0.5), _tex)
    assert veil["type"] == "mask" and veil["opacity"] == 0.5 and veil["material"]["type"] == "principled"
    leaf = pt_core.bsdf_dict(PtMesh("p", v, f, alpha_tex=np.zeros((2, 2), np.uint8)), _tex)
    assert leaf["type"] == "mask" and leaf["opacity"]["type"] == "bitmap" and leaf["opacity"]["raw"]
    pane = pt_core.bsdf_dict(PtMesh("g", v, f, glass=True, glass_closed=False, opacity=0.2, rough=0.0), _tex)
    assert pane["type"] == "thindielectric"
    bottle = pt_core.bsdf_dict(PtMesh("g", v, f, glass=True, glass_closed=True, opacity=0.2, rough=0.0), _tex)
    assert bottle["type"] == "dielectric" and bottle["int_ior"] == 1.5
    frosted = pt_core.bsdf_dict(PtMesh("g", v, f, glass=True, glass_closed=True, opacity=0.2, rough=0.8), _tex)
    assert frosted["type"] == "roughdielectric" and frosted["alpha"] <= 0.3
    clear = pt_core.bsdf_dict(PtMesh("g", v, f, glass=True, opacity=0.0, base_rgb=(0, 0, 1)), _tex)["specular_transmittance"]["value"]
    tinted = pt_core.bsdf_dict(PtMesh("g", v, f, glass=True, opacity=1.0, base_rgb=(0, 0, 1)), _tex)["specular_transmittance"]["value"]
    assert clear == [1.0, 1.0, 1.0] and tinted[0] < 0.01 and tinted[2] > 0.9               # opacity decides how much the colour tints


def test_a_see_through_actor_becomes_glass_only_when_transparency_is_respected():
    pytest.importorskip("PySide6.QtWidgets")
    import types
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    from vtkmodules.vtkFiltersSources import vtkPlaneSource
    import viewer_pathtrace as vp
    src = vtkPlaneSource()
    src.Update()
    mp = vtkPolyDataMapper()
    mp.SetInputData(src.GetOutput())
    a = vtkActor()
    a.SetMapper(mp)
    if "Mock" in type(a).__name__ or "Mock" in type(mp).__name__:
        pytest.skip("mocked VTK")
    a.GetProperty().SetOpacity(0.3)
    a._tr = types.SimpleNamespace(has_effect=True, cutout=False, layers=[])
    g = vp.mesh_from_actor(a, True)
    assert g.glass and not g.glass_closed and abs(g.opacity - 0.3) < 1e-6                    # a single pane
    s = vp.mesh_from_actor(a, False)
    assert not s.glass and s.opacity == 1.0                                                   # 'Respect transparency' off: solid
    a._glass, a._glass_op = True, 0.4                                                         # the glass edge glow keeps the real opacity aside
    a.GetProperty().SetOpacity(1.0)
    assert abs(vp.mesh_from_actor(a, True).opacity - 0.4) < 1e-6
    a._tr = types.SimpleNamespace(has_effect=True, cutout=True, layers=[])
    assert not vp.mesh_from_actor(a, True).glass                                              # a cut-out is a mask, not glass


@needs_qt
def test_screenshot_in_the_path_traced_view_captures_the_path_traced_picture(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", FakeTracer)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        assert v.grab_pathtraced() is None                              # not in the path-traced view: nothing to capture
        v.set_pathtrace(True)
        v.shot_scale, v.shot_transparent = 2, False
        v._pt_tick()
        tracer = v._pt
        n = len(tracer.calls)
        img = v.grab_pathtraced()
        want = pt_core.render_size(v.vtk_widget.width() * 2, v.vtk_widget.height() * 2, 1.0, cap=pt_core.MAX_SHOT_SIDE)
        assert (img.width(), img.height()) == want and not img.hasAlphaChannel()
        calls = tracer.calls[n:]
        assert sum(c[2] for c in calls) == pt_core.SHOT_SPP and all((c[0], c[1]) == want for c in calls)   # all of it at the shot size
        assert not v._pt_capturing
        v.shot_transparent = True
        t = v.grab_pathtraced()
        assert t.hasAlphaChannel() and t.pixelColor(2, 2).alpha() == 255                                  # the model covers the pixel
        v.shot_scale = 4
        v.resize(2400, 1600); app.processEvents()
        big = v.grab_pathtraced()
        assert max(big.width(), big.height()) <= pt_core.MAX_SHOT_SIDE                                    # capped
        assert v._screenshot_image().size() == big.size()                                                # what the buttons use
        v.set_pathtrace(False)
        assert v.grab_pathtraced() is None
    finally:
        v.close()


def test_final_clean_removes_dots_in_dark_areas_but_not_edges():
    dark = np.full((9, 9, 3), 0.05, np.float32)
    dark[4, 4] = 0.6                                           # a dot in a shadow: survives the batch pass, not this one
    assert pt_core.final_clean(dark)[4, 4, 0] < 0.2
    pair = dark.copy(); pair[4, 5] = 0.6
    assert pt_core.final_clean(pair)[4, 4, 0] < 0.3
    edge = np.zeros((8, 8, 3), np.float32); edge[:, 4:] = 1.0
    assert np.allclose(pt_core.final_clean(edge), edge)


def test_blend_denoised_only_where_grainy():
    rng = np.random.default_rng(1)
    orig = np.full((24, 24, 4), 0.3, np.float32); orig[..., 3] = 1.0
    orig[:, :12, :3] *= rng.uniform(0.2, 1.8, (24, 12, 1)).astype(np.float32)     # left half grainy, right half clean
    den = orig.copy(); den[..., :3] = 0.3
    out = pt_core.blend_denoised(orig, den)
    assert np.abs(out[:, 2:8, :3] - 0.3).mean() < np.abs(orig[:, 2:8, :3] - 0.3).mean() * 0.5
    assert np.allclose(out[:, 16:, :3], orig[:, 16:, :3])
    assert np.array_equal(out[..., 3], orig[..., 3])


def _cube_mesh():
    v = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], np.float32)
    f = []
    for a, b, c, d in [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]:
        f += [[a, b, c], [a, c, d]]
    return pt_core.PtMesh("cube", v, np.array(f), uv=v[:, :2] * 0.5 + 0.5, normals=v / np.linalg.norm(v, axis=1, keepdims=True))


def test_section_plane_matches_the_measure_panel():
    o, n = pt_core.section_plane((0, 0, 0), (10, 4, 2), 0, 0.25, False)
    assert np.allclose(o, [2.5, 2, 1]) and np.allclose(n, [1, 0, 0])
    assert np.allclose(pt_core.section_plane((0, 0, 0), (10, 4, 2), 2, 0.5, True)[1], [0, 0, -1])


def test_clip_mesh_keeps_the_positive_side_and_interpolates():
    m = _cube_mesh()
    out = pt_core.clip_mesh(m, (0, 0, 0), (1, 0, 0))
    assert out is not None and out.two_sided and out is not m
    assert out.verts[:, 0].min() >= -1e-5 and out.verts[:, 0].max() <= 1.0 + 1e-5
    assert np.isclose(out.verts[:, 0].min(), 0.0, atol=1e-5)               # the cut lies on the plane
    assert len(out.normals) == len(out.verts) == len(out.uv)
    assert np.allclose(np.linalg.norm(out.normals, axis=1), 1.0, atol=1e-4)
    assert out.faces.max() < len(out.verts)
    flipped = pt_core.clip_mesh(m, (0, 0, 0), (-1, 0, 0))
    assert flipped.verts[:, 0].max() <= 1e-5
    assert pt_core.clip_mesh(m, (5, 0, 0), (1, 0, 0)) is None             # plane beyond the part: nothing left
    assert pt_core.clip_mesh(m, (-5, 0, 0), (1, 0, 0)) is m               # plane misses the part: unchanged


def test_clip_mesh_area_is_right_and_follows_the_part_matrix():
    m = _cube_mesh()

    def area(x):
        t = x.verts[x.faces]
        return float(np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum() / 2)
    half = pt_core.clip_mesh(m, (0, 0, 0), (0, 0, 1))
    assert np.isclose(area(half), 4 + 4 * 2, atol=1e-4)                   # the top (2x2) and four half-sides (2x1); the cut is open
    mat = np.eye(4); mat[0, 3] = 10.0                                      # the part sits at x = 10: the plane is in world coordinates
    moved = pt_core.clip_mesh(pt_core.PtMesh("c", m.verts, m.faces, matrix=mat), (10, 0, 0), (1, 0, 0))
    assert np.isclose(moved.verts[:, 0].min(), 0.0, atol=1e-5) and moved.verts[:, 0].max() <= 1.0 + 1e-5
    glass = pt_core.PtMesh("g", m.verts, m.faces, glass=True, glass_closed=True)
    assert pt_core.clip_mesh(glass, (0, 0, 0), (1, 0, 0)).glass_closed is False


@needs_qt
def test_cross_section_reaches_the_path_tracer(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", FakeTracer)

    def width(v):
        return max(float(m.verts[:, 0].max() - m.verts[:, 0].min()) for m in v._pt.meshes if m.name != "ground")
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        v.set_pathtrace(True)
        before = width(v)
        v.set_section(True)
        v.set_section_axis(0)
        v.set_section_pos(0.5)
        _tick_settled(v)
        assert width(v) < before * 0.75                                   # half of the box is gone
        built = FakeTracer.built
        for pos in (0.4, 0.45, 0.5, 0.55):                                # dragging the slider does not rebuild on every step
            v.set_section_pos(pos)
            v._pt_tick()
        assert FakeTracer.built == built
        v._pt_pending_t -= 1.0
        v._pt_tick()
        assert FakeTracer.built == built + 1
        v.set_section(False)
        _tick_settled(v)
        assert np.isclose(width(v), before)
    finally:
        v.close()


@needs_qt
def test_turntable_in_the_path_traced_view(monkeypatch, tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend, media_export
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", FakeTracer)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        v.env.update(enabled=True, lighting=True, sun_int=0.5)
        v.set_pathtrace(True)
        FakeTracer.relit = FakeTracer.set_calls = 0
        img = v.pt_frame(160, 8, False)                                       # a picture of a given size, the view's shape
        assert max(img.width(), img.height()) == 160 and abs(img.width() / img.height() - 400 / 300) < 0.05
        assert FakeTracer.set_calls == 0
        calls = len(v._pt.calls)
        out = str(tmp_path / "frames")
        media_export.export_turntable(v, {"fmt": "png", "frames": 8, "fps": 24, "long_side": 120, "clockwise": True,
                                          "follow_light": True, "pt_spp": 8}, out)
        assert len(list((tmp_path / "frames").glob("*.png"))) == 8
        assert FakeTracer.set_calls == 8                                      # the sun turned with the camera, once per frame
        assert len(v._pt.calls) > calls and all(c[2] <= 8 for c in v._pt.calls[calls:])
        assert not v._pt_hold and v._pt_sig is None                           # the live view rebuilds once afterwards
        built = FakeTracer.built
        _tick_settled(v)
        assert FakeTracer.built == built + 1
        FakeTracer.relit = FakeTracer.set_calls = 0
        media_export.export_turntable(v, {"fmt": "png", "frames": 8, "fps": 24, "long_side": 120, "clockwise": True,
                                          "follow_light": False, "pt_spp": 8}, str(tmp_path / "fixed"))
        assert FakeTracer.relit == 0 and FakeTracer.set_calls == 0                                          # lighting fixed in the world: nothing to redo
    finally:
        v.close()


@needs_qt
def test_turntable_draws_the_sky_for_mp4_and_gif_even_when_screenshots_are_transparent(monkeypatch, tmp_path):
    """GIF and MP4 cannot hold transparency, so the screenshots' transparent-background option must not blank the sky there;
    PNG frames keep it. Either way the option is put back."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend, media_export
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", FakeTracer)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        seen = []
        orig = v.grab_image
        v.grab_image = lambda: (seen.append(v.shot_transparent), orig())[1]
        v.shot_transparent = True
        opts = {"frames": 8, "fps": 24, "long_side": 120, "clockwise": True, "follow_light": True}
        media_export.export_turntable(v, dict(opts, fmt="gif"), str(tmp_path / "a.gif"))
        assert seen and not any(seen) and v.shot_transparent                  # opaque while drawing a GIF, then restored
        seen.clear()
        media_export.export_turntable(v, dict(opts, fmt="png"), str(tmp_path / "frames"))
        assert seen and all(seen) and v.shot_transparent                      # PNG frames keep the transparency
    finally:
        v.shot_transparent = False
        v.close()


@needs_qt
def test_turntable_dialog_has_its_own_transparent_box_for_png(monkeypatch, tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import media_export
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        v.shot_transparent = True
        from panels_animation import AnimationPanel
        dlg = AnimationPanel(v)
        gif, png = dlg.fmt.findData("gif"), dlg.fmt.findData("png")
        assert dlg._transparent_choice                                  # starts from the screenshots' option
        dlg.fmt.setCurrentIndex(gif)                                    # GIF: cannot hold transparency
        assert not dlg.transparent.isEnabled() and not dlg.values()["transparent"]
        dlg.fmt.setCurrentIndex(png)                                    # PNG frames
        assert dlg.transparent.isEnabled() and dlg.values()["transparent"]
        dlg.transparent.setChecked(False)
        assert not dlg.values()["transparent"]
        dlg.fmt.setCurrentIndex(gif); dlg.fmt.setCurrentIndex(png)
        assert not dlg.transparent.isChecked()                          # the choice is remembered across formats
        seen = []
        orig = v.grab_image
        v.grab_image = lambda: (seen.append(v.shot_transparent), orig())[1]
        opts = {"frames": 8, "fps": 24, "long_side": 120, "clockwise": True, "follow_light": True, "fmt": "png"}
        media_export.export_turntable(v, dict(opts, transparent=False), str(tmp_path / "opaque"))
        assert seen and not any(seen) and v.shot_transparent             # opaque for this export, the screenshot option is untouched
        seen.clear()
        media_export.export_turntable(v, dict(opts, transparent=True), str(tmp_path / "clear"))
        assert seen and all(seen)
    finally:
        v.shot_transparent = False
        v.close()


def test_floor_disc_is_a_big_round_sheet_with_a_soft_rim():
    a = pt_core.fade_alpha(256, 0.3)
    assert a.shape == (256, 256) and a.dtype == np.uint8
    assert a[128, 128] == 255 and a[128, 128 + 30] == 255                       # solid in the middle
    assert a[0, 0] == 0 and a[0, 128] <= 5 and a[128, 255] <= 5                 # nothing at the rim and the corners
    row = a[128, 128:].astype(int)
    assert np.all(np.diff(row) <= 0) and 0 < row[int(0.65 * len(row))] < 255    # a gradual fade, not a step
    m = pt_core.floor_disc((1, 2, 3), (0, 0, 1), (1, 0, 0), 50.0, (0.5, 0.5, 0.5))
    assert m.name == "ground" and m.two_sided and m.alpha_tex is not None and m.uv.shape == (4, 2)
    assert np.allclose(m.verts.mean(0), [1, 2, 3], atol=1e-4) and np.allclose(m.verts[:, 2], 3.0)
    assert np.isclose(np.ptp(m.verts[:, 0]), 100.0) and np.isclose(np.ptp(m.verts[:, 1]), 100.0)
    tilted = pt_core.floor_disc((0, 0, 0), (0, 0, 1), (1, 0, 1), 10.0, (0.5, 0.5, 0.5))   # an axis not in the plane is projected into it
    assert np.allclose(tilted.verts[:, 2], 0.0, atol=1e-5)


def test_camera_dirs_look_where_the_camera_looks():
    cam = pt_core.camera_params((0, 0, 0), (1, 0, 0), (0, 1, 0), 60.0, 40, 30)
    d = pt_core.camera_dirs(cam)
    assert d.shape == (30, 40, 3) and np.allclose(np.linalg.norm(d, axis=-1), 1.0, atol=1e-5)
    mid = d[15, 20]
    assert mid[0] > 0.99                                                  # the middle looks along the view direction
    assert d[15, 38, 2] > 0 and d[15, 1, 2] < 0                           # right of the picture is +z here (forward x up = +z)
    assert d[1, 20, 1] > 0 and d[28, 20, 1] < 0                           # the top rows look up
    assert np.allclose(pt_core.camera_dirs(cam, (10, 20)), d[10:20])      # strips give the same rays


def test_sky_view_matches_the_lighting_picture_and_blur_softens():
    from environment import mitsuba_envmap, sky_view
    rng = np.random.default_rng(3)
    pano = rng.uniform(0, 1, (32, 64, 3)).astype(np.float32)
    out_w = 64
    oh, ow = out_w // 2, out_w
    u, v = (np.arange(ow) + 0.5) / ow, (np.arange(oh) + 0.5) / oh
    p, t = np.meshgrid(2 * np.pi * u, np.pi * v)
    dirs = np.stack([np.sin(t) * np.sin(p), np.cos(t), -np.sin(t) * np.cos(p)], -1)         # the directions the lighting picture is laid out in
    for up in ("Y", "Z"):
        ref = mitsuba_envmap(pano, up, 40.0, out_w)
        assert np.allclose(sky_view(pano, up, 40.0, dirs, 0.0), ref, atol=1e-5)               # one convention for the light and the sky
    big = rng.uniform(0, 1, (512, 1024, 3)).astype(np.float32)
    cam = pt_core.camera_params((0, 0, 0), (1, 0, 0), (0, 1, 0), 50.0, 200, 120)
    d = pt_core.camera_dirs(cam)
    sharp = sky_view(big, "Y", 0.0, d, 0.0)
    soft = sky_view(big, "Y", 0.0, d, 0.8)
    assert np.abs(np.diff(soft, axis=1)).mean() < 0.5 * np.abs(np.diff(sharp, axis=1)).mean()
    assert sharp.shape == soft.shape == (120, 200, 3)


def test_env_lookup_reads_the_lighting_picture_back():
    from environment import mitsuba_envmap, hemisphere_envmap
    rng = np.random.default_rng(5)
    pano = rng.uniform(0, 1, (32, 64, 3)).astype(np.float32)
    img = mitsuba_envmap(pano, "Z", 25.0, 64)
    oh, ow = img.shape[:2]
    u, v = (np.arange(ow) + 0.5) / ow, (np.arange(oh) + 0.5) / oh
    p, t = np.meshgrid(2 * np.pi * u, np.pi * v)
    dirs = np.stack([np.sin(t) * np.sin(p), np.cos(t), -np.sin(t) * np.cos(p)], -1)          # the directions the picture is laid out in
    assert np.allclose(pt_core.env_lookup(img, dirs), img, atol=1e-4)                       # the pixel centres give the pixels back
    up = pt_core.env_lookup(img, np.array([[0.0, 1.0, 0.0]]))
    assert np.all(up[0] >= img[0].min(0) - 1e-5) and np.all(up[0] <= img[0].max(0) + 1e-5)    # straight up is on the top row


def test_unpremultiply_takes_the_sky_off_partly_covered_pixels():
    env = np.full((2, 2, 3), 0.5, np.float32)
    a = np.array([[1.0, 0.0], [0.5, 0.25]], np.float32)
    model = 0.8
    rgb = (a[..., None] * model + (1 - a[..., None]) * env).astype(np.float32)             # what the renderer averages
    m = pt_core.unpremultiply(rgb, a, env)
    assert np.allclose(m[0, 0], model) and np.allclose(m[1, 0], model, atol=1e-5) and np.allclose(m[1, 1], model, atol=1e-5)
    assert np.all(np.isfinite(m)) and m[0, 1].max() < 1e4                                  # no coverage: harmless


class _CoverTracer(FakeTracer):
    """Half the picture is model (coverage 1, colour 0.6), the other half only sky (coverage 0, the renderer's own sky 0.5)."""
    def render(self, cam, spp, seed=0):
        self.calls.append((cam["w"], cam["h"], spp))
        img = np.full((cam["h"], cam["w"], 4), 0.5, np.float32)
        img[:, : cam["w"] // 2, :3] = 0.6
        img[..., 3] = 0.0
        img[:, : cam["w"] // 2, 3] = 1.0
        return img


@needs_qt
def test_the_background_replaces_the_sky_and_transparency_is_real(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", _CoverTracer)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        v.env.update(enabled=False)
        v.renderer.SetBackground(1.0, 0.0, 0.0)
        v.renderer.SetBackground2(1.0, 0.0, 0.0)
        v.renderer.GradientBackgroundOff()
        v.set_pathtrace(True)
        v._pt_moving_until = 0
        for _ in range(60):
            v._pt_tick()
        img = v._pt_label.pixmap().toImage()
        w, h = img.width(), img.height()
        left, right = img.pixelColor(w // 4, h // 2), img.pixelColor(3 * w // 4, h // 2)
        assert right.red() > 240 and right.green() < 15 and right.blue() < 15                 # only sky: the view's background colour
        assert abs(left.red() - left.green()) < 12 and left.red() > 120                         # the model keeps its own colour
        v.shot_transparent = True
        shot = v.grab_pathtraced()
        assert shot.hasAlphaChannel()
        assert shot.pixelColor(shot.width() * 3 // 4, shot.height() // 2).alpha() == 0           # no model there: transparent
        assert shot.pixelColor(shot.width() // 4, shot.height() // 2).alpha() == 255
    finally:
        v.close()


def test_coverage_twin_covers_glass_and_glowing_parts():
    import pt_backend
    plain = {"type": "obj", "filename": "a.obj", "bsdf": {"type": "principled"}}
    glow = {"type": "obj", "filename": "b.obj", "bsdf": {"type": "principled"}, "emitter": {"type": "area"}}
    glass = {"type": "obj", "filename": "c.obj", "bsdf": {"type": "normalmap", "bsdf": {"type": "thindielectric"}}}
    assert not pt_backend._needs_twin(plain, PtMesh("p", np.zeros((3, 3)), np.array([[0, 1, 2]])))
    assert pt_backend._needs_twin(glow, PtMesh("g", np.zeros((3, 3)), np.array([[0, 1, 2]])))
    assert pt_backend._needs_twin(glass, PtMesh("w", np.zeros((3, 3)), np.array([[0, 1, 2]]), glass=True))
    t = pt_backend._twin_shape(glow)
    assert "emitter" not in t and t["bsdf"] == {"type": "diffuse"} and t["filename"] == "b.obj"
    g = pt_backend._twin_shape(glass)
    assert g["bsdf"] == {"type": "diffuse"}                                              # the glass becomes a solid sheet for the count
    cut = {"type": "obj", "filename": "d.obj", "bsdf": {"type": "mask", "opacity": 0.4, "material": {"type": "twosided", "bsdf": {"type": "principled"}}}}
    assert pt_backend._twin_shape(cut)["bsdf"] == {"type": "mask", "opacity": 0.4, "material": {"type": "diffuse"}}   # a cut-out keeps its holes


def test_section_outline_segments_and_drawing():
    verts = np.array([[x, y, z] for x in (0.0, 1.0) for y in (0.0, 1.0) for z in (0.0, 1.0)])
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    faces = np.array([t for q in quads for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))])
    m = PtMesh("box", verts, faces)
    segs = pt_core.section_segments([m], [0.5, 0.0, 0.0], [1.0, 0.0, 0.0])
    assert len(segs) > 0 and np.allclose(segs[..., 0], 0.5)                       # every cut point lies on the plane
    assert np.allclose(pt_core.section_segments([m], [5.0, 0, 0], [1.0, 0, 0]).shape, (0, 2, 3))   # a plane that misses draws nothing
    cam = pt_core.camera_params((-3.0, 0.5, 0.5), (0.5, 0.5, 0.5), (0, 1, 0), 40.0, 80, 60)
    img = pt_core.draw_segments(np.zeros((60, 80, 3), np.float32), segs, cam)
    yellow = (img[..., 0] > 0.9) & (img[..., 2] < 0.2)
    assert yellow.sum() > 20 and not yellow[:3].any()                              # a ring in the middle, not the edges
    behind = pt_core.camera_params((3.0, 0.5, 0.5), (-1.0, 0.5, 0.5), (0, 1, 0), 40.0, 80, 60)
    assert pt_core.draw_segments(np.zeros((60, 80, 3), np.float32), segs, behind).shape == (60, 80, 3)


def test_vertex_colours_reach_the_renderer(tmp_path):
    import pt_backend
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
    m = PtMesh("c", v, np.array([[0, 1, 2]]), normals=np.tile([0, 0, 1.0], (3, 1)).astype(np.float32),
               vcol=np.array([[255, 0, 0], [0, 255, 0], [0, 0, 255]], np.uint8))
    p = tmp_path / "c.ply"
    pt_core.write_ply(str(p), m)
    raw = p.read_bytes()
    head, body = raw.split(b"end_header\n", 1)
    assert b"element vertex 3" in head and b"element face 1" in head and b"property float r" in head
    nv = np.frombuffer(body[:3 * 9 * 4], "<f4").reshape(3, 9)                         # x y z nx ny nz r g b per vertex
    assert np.allclose(nv[:, :3], v) and np.allclose(nv[:, 6:], np.eye(3))               # pure colours stay pure after the decode
    assert len(body) == 3 * 9 * 4 + 13                                                    # one triangle: 1 + 3 x 4 bytes
    b = pt_core.bsdf_dict(m, lambda *a, **k: {"type": "bitmap"})
    assert b["base_color"] == {"type": "mesh_attribute", "name": "vertex_color"}
    assert pt_core.bsdf_dict(PtMesh("p", v, m.faces), lambda *a, **k: None)["base_color"]["type"] == "rgb"   # no colours: the flat colour
    tr = object.__new__(pt_backend.PathTracer)                                            # the shape description, without a GPU
    tr.dir = str(tmp_path)
    tr._png = lambda *a, **k: ""
    tr.mi = type("Mi", (), {"ScalarTransform4f": staticmethod(lambda x: x)})
    d = tr._shape(0, m)
    assert d["type"] == "ply" and d["filename"].endswith("part0.ply") and "flip_tex_coords" not in d
    d2 = tr._shape(1, PtMesh("p", v, m.faces))
    assert d2["type"] == "obj" and d2["flip_tex_coords"] is False


@needs_qt
def test_mesh_from_actor_keeps_vertex_colours():
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    from vtkmodules.util import numpy_support as ns
    from vtkmodules.vtkCommonDataModel import vtkPolyData
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray
    pd = vtkPolyData()
    pts = vtkPoints()
    for p in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)):
        pts.InsertNextPoint(*p)
    pd.SetPoints(pts)
    ca = vtkCellArray()
    for t in ((0, 1, 2), (1, 3, 2)):
        ca.InsertNextCell(3, t)
    pd.SetPolys(ca)
    col = ns.numpy_to_vtk(np.array([[255, 0, 0], [0, 255, 0], [0, 0, 255], [9, 9, 9]], np.uint8), deep=True)
    pd.GetPointData().SetScalars(col)
    m = vtkPolyDataMapper()
    m.SetInputData(pd)
    m.SetColorModeToDirectScalars()
    m.ScalarVisibilityOn()
    a = vtkActor()
    a.SetMapper(m)
    pm = viewer_mod.mesh_from_actor(a) if hasattr(viewer_mod, "mesh_from_actor") else __import__("viewer_pathtrace").mesh_from_actor(a)
    assert pm.vcol is not None and pm.vcol.shape == (4, 3) and tuple(pm.vcol[1]) == (0, 255, 0)
    m.ScalarVisibilityOff()
    assert __import__("viewer_pathtrace").mesh_from_actor(a).vcol is None                # colours off: the part's own colour
    cd = ns.numpy_to_vtk(np.array([[255, 0, 0], [0, 0, 255]], np.uint8), deep=True)
    pd.GetPointData().SetScalars(None)
    pd.GetCellData().SetScalars(cd)
    m.SetScalarModeToUseCellData()
    m.ScalarVisibilityOn()
    pc = __import__("viewer_pathtrace").mesh_from_actor(a)                                 # a colour per face: every face gets its own corners
    assert pc.vcol.shape == (6, 3) and len(pc.verts) == 6 and tuple(pc.vcol[3]) == (0, 0, 255)


def test_quality_levels_match_the_turntable_and_limit_the_passes():
    q = pt_core.PT_QUALITY
    assert list(q) == ["draft", "good", "high", "best"] and [q[k]["spp"] for k in q] == [64, 128, 256, 512]
    assert q[pt_core.PT_QUALITY_DEFAULT]["spp"] == pt_core.MAX_SPP                      # the default is how the view behaved before
    assert all(q[a]["spp"] < q[b]["spp"] and q[a]["scale"] <= q[b]["scale"] for a, b in zip(list(q), list(q)[1:]))
    prog = ProgressiveImage(64, 8)
    seen = 0
    while not prog.done():
        n = prog.next_batch()
        assert 1 <= n <= 8
        prog.add(np.zeros((2, 2, 4), np.float32), n)
        seen += n
    assert seen == prog.spp == 64                                                       # stops exactly at the level's limit
    assert ProgressiveImage().max_spp == pt_core.MAX_SPP and ProgressiveImage().next_batch() == 4


@needs_qt
def test_quality_level_in_the_viewport_and_the_turntable_dialog(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend, media_export
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", FakeTracer)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        v.set_pathtrace(True)
        assert [a.text().split()[0] for a in v.m_ptq.actions() if a.text() and a is not v.act_ptdn] == ["Draft", "Good", "High", "Best"]
        v.set_pt_quality("draft")
        assert v._pt_q_actions["draft"].isChecked() and v._pt_prog.max_spp == 64 and v.settings.value("pt_quality") == "draft"
        v._pt_tick()                                                                    # moving: one sample at 0.35 of the size
        w, h = pt_core.render_size(v.vtk_widget.width(), v.vtk_widget.height(), 0.35)
        assert v._pt.calls[-1][2] == 1 and v._pt.calls[-1][0] <= w + 2
        v._pt_moving_until = 0
        for _ in range(40):
            v._pt_tick()
        assert v._pt_prog.done() and v._pt_prog.spp == 64                               # a Draft picture stops at 64 samples
        assert v._pt.calls[-1][0] <= pt_core.render_size(v.vtk_widget.width(), v.vtk_widget.height(), 0.5)[0] + 2   # a still Draft picture is half size
        from panels_animation import AnimationPanel
        dlg = AnimationPanel(v)
        assert dlg.pt_spp.currentData() == 64                                           # the panel starts on the viewport's level
        v.set_pt_quality("best")
        assert v._pt_prog.max_spp == 512 and not v._pt_prog.done()
        assert AnimationPanel(v).pt_spp.currentData() == 512
        v.set_pt_quality("nonsense")
        assert v.pt_quality == "best"
    finally:
        v.set_pt_quality("best")
        v.close()


@needs_qt
def test_moving_the_sun_changes_the_light_without_rebuilding(monkeypatch):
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
        v._pt_moving_until = 0
        for _ in range(60):
            v._pt_tick()
        built, calls, relit = FakeTracer.built, FakeTracer.set_calls, FakeTracer.relit
        FakeTracer.fast = False                                                  # not tried yet / reloads: the first change waits for the slider
        v.env["sun_az"] = float(v.env.get("sun_az", 0.0)) + 30.0
        v._pt_tick()
        assert FakeTracer.set_calls == calls                                     # still settling
        v._pt_lpending_t -= 1.0
        v._pt_tick()
        assert FakeTracer.set_calls == calls + 1 and FakeTracer.built == built and FakeTracer.relit == relit + 1   # a reload of the light, not of the parts
        assert v._pt_prog.spp == 0 and v._pt_moving_until > 0                    # refining starts again, with a quick picture first
        FakeTracer.fast = True
        v.env["sun_az"] += 10.0
        _tick_settled(v)                                                         # the first change finds out that it works in place
        assert v._pt.fast_light is True
        k = FakeTracer.set_calls
        v.env["sun_az"] += 10.0
        v._pt_tick()
        v.env["sun_el"] = float(v.env.get("sun_el", 30.0)) + 5.0                 # now no waiting while dragging: every step goes through
        v._pt_tick()
        assert FakeTracer.set_calls == k + 2 and FakeTracer.built == built
        v.env["sun_az"] += 1.0
        v._pt_tick()
        n = FakeTracer.set_calls
        v._pt_tick()
        assert FakeTracer.set_calls == n                                         # nothing changed: nothing to do
        v.actors[0].GetProperty().SetOpacity(0.5)                                # a part changed: still a full rebuild
        _tick_settled(v)
        assert FakeTracer.built == built + 1
        def boom(*a, **k):
            raise RuntimeError("nope")
        v._pt.set_light = boom                                                   # a light that cannot be changed rebuilds the scene
        v.env["sun_az"] += 7.0
        v._pt_lpending = None
        v._pt_tick()
        v._pt_lpending_t -= 1.0
        v._pt_tick()
        assert FakeTracer.built == built + 2
    finally:
        FakeTracer.fast = True
        v.close()


def test_backend_changes_the_light_in_place_or_reloads(monkeypatch):
    import pt_backend

    class Params(dict):
        updated = 0

        def update(self):
            Params.updated += 1

    class Mi:
        TensorXf = staticmethod(lambda a: ("tensor", a.shape))
        Color3f = staticmethod(lambda r, g, b: ("rgb", r, g, b))

        class Transform4f:
            def look_at(self, origin, target, up):
                return ("look", tuple(target))

        def __init__(self, keys):
            self.keys_ = keys

        def traverse(self, scene):
            return Params({k: None for k in self.keys_})

    def make(keys, state):
        t = object.__new__(pt_backend.PathTracer)
        t.mi, t.scene, t._params, t._light_state = Mi(keys), object(), None, state
        t.relit = 0
        t.relight = lambda *a, **k: setattr(t, "relit", t.relit + 1)
        return t
    keys = ["env.data", "sun.to_world", "sun.irradiance.value", "env.scale"]
    env = np.zeros((4, 8, 3), np.float32)
    sun = {"direction": [0.0, -1.0, 0.0], "rgb": [1.0, 0.9, 0.8]}
    monkeypatch.delenv("GLEEK_PT_SLOW_LIGHT", raising=False)
    t = make(keys, ((4, 8, 3), True))
    assert t.set_light(env, (0.8, 0.8, 0.8), sun) is True and t.fast_light is True and t.relit == 0
    assert t._params["env.data"] == ("tensor", (4, 8, 3)) and t._params["sun.to_world"][0] == "look" and Params.updated == 1
    assert t._params["sun.irradiance.value"] == ("rgb", 1.0, 0.9, 0.8)
    t2 = make(keys, ((4, 8, 3), True))                                             # a sky of another size: the scene is loaded again
    assert t2.set_light(np.zeros((2, 4, 3), np.float32), (0.8,) * 3, sun) is False and t2.fast_light is False and t2.relit == 1
    t3 = make(keys, ((4, 8, 3), False))                                            # the sun was not in the scene
    assert t3.set_light(env, (0.8,) * 3, sun) is False and t3.relit == 1
    t4 = make(["env.data"], ((4, 8, 3), True))                                     # a renderer without these names
    assert t4.set_light(env, (0.8,) * 3, sun) is False and t4.relit == 1
    monkeypatch.setenv("GLEEK_PT_SLOW_LIGHT", "1")
    t5 = make(keys, ((4, 8, 3), True))
    assert t5.set_light(env, (0.8,) * 3, sun) is False and t5.relit == 1           # the switch forces a reload



@needs_qt
def test_denoiser_switch_and_failure_notice(monkeypatch):
    """The Denoise menu item bypasses the denoiser and is remembered; a denoiser that cannot run is reported once."""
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
        seen = []
        v.message.connect(seen.append)
        img = np.zeros((4, 4, 4), np.float32)
        v._pt.denoise = lambda a: a + 1
        assert float(v._pt_den(img)[0, 0, 0]) == 1.0                  # on by default
        v.act_ptdn.setChecked(False)
        assert not v.pt_denoise and v._pt_den(img) is img             # off: the picture passes through untouched
        assert str(v.settings.value("pt_denoise")).lower() == "false"
        v.act_ptdn.setChecked(True)
        v._pt.denoise_ok, v._pt.denoise_error = False, "no OptiX"
        v._pt_den(img); v._pt_den(img)
        assert sum("denoiser could not run" in m and "no OptiX" in m for m in seen) == 1
    finally:
        v.settings.setValue("pt_denoise", "true")
        v.close()


@needs_qt
def test_environment_off_is_explained_once(monkeypatch):
    """With the Environment panel off the path-traced view says what lights it, once per change, and not when it is on."""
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
        seen = []
        v.message.connect(seen.append)
        v.env["enabled"] = True
        v.set_pathtrace(True)
        assert not any("Environment is off" in m for m in seen)
        v.env["enabled"] = False
        _tick_settled(v)
        _tick_settled(v)
        assert sum("Environment is off" in m for m in seen) == 1
        v.env["enabled"] = True
        _tick_settled(v)
        v.set_pathtrace(False)
        seen.clear()
        v.env["enabled"] = False
        v.set_pathtrace(True)
        assert seen and "Environment is off" in seen[-1]          # the last word is the note, after "view on"
        seen.clear()
        _tick_settled(v)
        v._pt_moving_until = 0
        for _ in range(80):
            v._pt_tick()
        assert seen and "samples" in seen[-1] and "Environment is off" in seen[-1]     # the finishing message keeps the reminder
    finally:
        v.close()


@needs_qt
def test_n_key_toggles_denoiser_only_in_the_path_traced_view(monkeypatch):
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
        seen = []
        v.message.connect(seen.append)
        v.toggle_pt_denoise()                                     # not in the path-traced view: it says how to get there
        assert v.pt_denoise and seen and "F9" in seen[-1]
        v.toggle_pathtrace()                                      # F9
        assert v.pt_on
        v.toggle_pt_denoise()
        assert not v.pt_denoise
        v.toggle_pt_denoise()
        assert v.pt_denoise
    finally:
        v.settings.setValue("pt_denoise", "true")
        v.close()


def test_viewer_hotkeys_are_unique_and_include_the_path_trace_keys():
    import re
    src = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "main.py"), encoding="utf-8").read()
    block = src[src.index("bindings = ["):src.index("for i, key in enumerate")]
    keys = re.findall(r'\("([^"]+)",\s*(?:lambda|v\.|self\.)', block)
    assert len(keys) == len(set(keys)), sorted(k for k in set(keys) if keys.count(k) > 1)
    assert "F9" in keys and "N" in keys


def test_ground_level_rests_on_where_the_parts_stand():
    import viewer_helpers as vh
    big = 213.0
    pack = [0.0] * 34 + [0.01, 0.2, 0.3, 1.0, 2.0, 5.0, 9.0, 12.0, 14.0, 20.0, 25.0, 30.0, 33.0, 40.0, 41.0, 45.0, 50.0, 60.0, 70.0, -0.124, -0.494]
    assert vh.ground_level(pack, big) == pytest.approx(-0.124)           # the one deep dip is ignored, the near one is not
    assert vh.ground_level([0.3, 0.0, 0.0, 0.3] * 3, 4.0) == 0.0         # a car: wheels at 0, body higher: the wheels count
    car = [0.3] * 12 + [0.0] * 3
    assert vh.ground_level(car, 4.0) == 0.0                               # a dip of 7% of the size is real, not an outlier
    assert vh.ground_level([-0.5, 0.0, 0.0], 100.0) == -0.5               # few parts: always the lowest point
    assert vh.ground_level([], 1.0) == 0.0


@needs_qt
def test_floor_sits_just_under_the_model_even_in_a_big_scene(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    import pt_backend
    import viewer_helpers as vh
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        acts = [_box_actor(), _box_actor()]
        acts[1].SetPosition(200.0, 0.0, 0.0)                         # two small things 200 units apart: a big, sparse scene
        v.show_model(acts, "x", "")
        v.env["enabled"] = True; v.env["floor"] = True
        v._sync_floor()
        vax = 2 if v.up_axis == "Z" else 1
        lo, _hi = v._model_bounds()
        gap = float(lo[vax]) - v._floor.GetBounds()[2 * vax]
        assert 0 < gap <= vh.FLOOR_DROP * 201 + 1e-6 and gap < 0.2          # was 0.006 * 201 = 1.2, taller than the objects
        tracer_floor = v._pt_floor()
        assert tracer_floor is not None
    finally:
        v.close()


@needs_qt
def test_floor_height_offset_moves_floor_grid_and_shadow_and_resets_per_model(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        v.env["enabled"] = True; v.env["floor"] = True; v.env["shadow"] = True
        v.grid_on = True
        v._sync_floor(); v._sync_shadow(); v._sync_ground()
        vax = 2 if v.up_axis == "Z" else 1
        f0, g0 = v._floor.GetBounds()[2 * vax], v._grid.GetBounds()[2 * vax]
        v.open_environment_panel()
        panel = v._env_panel
        assert panel.floor_off.isEnabled() and panel.floor_off.value() == 0.0
        panel.floor_off.setValue(0.25)                              # typing a value in the box
        assert v.floor_offset == 0.25
        assert v._floor.GetBounds()[2 * vax] == pytest.approx(f0 + 0.25) and v._grid.GetBounds()[2 * vax] == pytest.approx(g0 + 0.25)
        sig = v._pt_signature()
        v.set_floor_offset(0.5)
        assert v._pt_signature() != sig                              # the path-traced scene is rebuilt for it
        v.show_model([_box_actor()], "y", "")                        # another model: back to automatic
        assert v.floor_offset == 0.0 and panel.floor_off.value() == 0.0
        panel.floor_off.setValue(0.1)
        assert v._env_panel.floor_off.singleStep() > 0
        v.env["floor"] = False
        panel.set_env(v.env, "")
        assert not panel.floor_off.isEnabled()
    finally:
        v.close()


@needs_qt
def test_render_look_is_applied_to_the_viewer_and_the_path_tracer(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend, render_look as rl
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", FakeTracer)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        look = {"mode": "wire", "env_preset": "Golden Hour", "exposure": 1.0, "floor": True, "bg_index": 3, "axes": False,
                "grid": True, "up": "Z", "raytrace": True, "samples": 8, "denoise": False}
        rl.apply_look(v, look)
        assert v.mode == "wire" and v.env["enabled"] and v.env["floor"] and v.env["exposure"] == 1.0
        assert v.bg_idx == 3 and not v.axes_on and v.grid_on and v.up_axis == "Z" and not v.shot_transparent
        rl.enable_raytrace(v, look)
        assert v.pt_on and not v.pt_denoise and not v._pt_timer.isActive()          # rendered on request only
        pic = rl.shot(v, look)
        assert pic is not None and not pic.isNull() and v._pt.calls[-1][2] <= 8
        rl.leave_raytrace(v)
        assert not v.pt_on
        assert rl.shot(v, {}) is not None                                          # no ray tracing: the 3D view
        rl.apply_look(v, {"transparent": True, "mode": "matcap", "matcap": "Goosh"})
        assert v.shot_transparent and v.mode == "matcap" and v._matcaps()[v.matcap_idx][0] == "Goosh"
        with pytest.raises(RuntimeError):
            rl.apply_look(v, {"hdri": "/nonexistent/sky.hdr"})
    finally:
        v.close()


@needs_qt
def test_render_camera_options_turn_zoom_frame_and_place_the_camera():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import numpy as np
    import render_look as rl
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(480, 360); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        v.set_view("front")
        cam = v.renderer.GetActiveCamera()
        fp0, pos0 = np.array(cam.GetFocalPoint()), np.array(cam.GetPosition())
        d0 = float(np.linalg.norm(pos0 - fp0))
        rl.apply_camera(v, {"azimuth": 90.0})
        pos = np.array(cam.GetPosition())
        assert abs(float(np.linalg.norm(pos - fp0)) - d0) < 1e-6 * d0                       # same distance, turned round
        assert float(np.dot(pos - fp0, pos0 - fp0)) < 0.05 * d0 * d0                         # a quarter turn: at right angles to before
        up = np.array(v._axes_vectors()[0])
        rl.apply_camera(v, {"elevation": 45.0})
        rel = np.array(cam.GetPosition()) - np.array(cam.GetFocalPoint())
        assert float(np.dot(rel / np.linalg.norm(rel), up)) > 0.6                            # raised well above the horizon
        before = float(np.linalg.norm(rel))
        rl.apply_camera(v, {"zoom": 2.0})
        assert float(np.linalg.norm(np.array(cam.GetPosition()) - np.array(cam.GetFocalPoint()))) == pytest.approx(before / 2)
        v.set_view("iso")
        rl.apply_camera(v, {"frame": "tight"})
        w, h = v.rw.GetSize()
        assert rl._max_ndc(cam, rl._model_points(v), w / h) == pytest.approx(0.94, abs=0.02)   # fills the picture, 6% margin
        rl.apply_camera(v, {"camera_position": (5.0, 4.0, 3.0), "target": (0.0, 0.0, 0.0)})
        assert np.allclose(cam.GetPosition(), (5.0, 4.0, 3.0)) and np.allclose(cam.GetFocalPoint(), (0.0, 0.0, 0.0))
    finally:
        v.close()


@needs_qt
def test_render_look_sets_the_cross_section_and_explode():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import render_look as rl
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        a, b = _box_actor(), _box_actor()
        b.SetPosition(0.2, 0.0, 0.0)                                    # two overlapping boxes
        v.show_model([a, b], "x", "")
        rl.apply_look(v, {"section": (1, 0.25), "section_flip": True})
        assert v.section_on and v.section_axis == 1 and v.section_pos == 0.25 and v.section_flip
        lo0, hi0 = v._model_bounds()
        rl.apply_look(v, {"explode": 1.0, "explode_style": "x"})
        lo1, hi1 = v._model_bounds()
        assert v.explode == 1.0 and (hi1[0] - lo1[0]) > (hi0[0] - lo0[0])       # the parts moved apart along x
        v.show_model([_box_actor()], "one", "")
        with pytest.raises(RuntimeError):
            rl.apply_look(v, {"explode": 0.5})                                   # one piece, nothing to explode
    finally:
        v.close()


@needs_qt
def test_pins_and_measure_are_drawn_over_the_path_traced_picture(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtGui import QColor, QPixmap
    from PySide6.QtWidgets import QApplication
    import pt_backend
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", FakeTracer)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(500, 400); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        name = v.actors[0].GetObjectName() if hasattr(v.actors[0], "GetObjectName") else ""
        import viewer_pins
        pin = {"part": viewer_pins.part_name(v.actors[0], 0), "index": 0, "local": [0.0, 0.0, 0.0]}
        v.set_pins([("n1", 1, pin, False)])
        v._meas_pts = [np.array([0.0, 0.0, 0.0]), np.array([0.2, 0.0, 0.0])]
        assert v.annotation_items() == []                              # normal view: the annotation layer draws these
        v.set_pathtrace(True)
        app.processEvents()
        v.rw.Render()
        kinds = [k for k, _ in v.annotation_items()]
        assert kinds.count("dot") == 3 and kinds.count("line") == 1 and kinds.count("text") == 2
        assert not hasattr(v, "_pt_anno")                                # no extra widget over the picture: the mouse reaches the view
        v._pt_label.setPixmap(QPixmap(500, 400))
        v._pt_label.pixmap().fill(QColor(0, 0, 0))
        img = v._pt_label.grab().toImage()
        assert any(img.pixelColor(x, y).red() > 60 for x in range(0, img.width(), 2) for y in range(0, img.height(), 2))
        v.set_pins_visible(False)
        assert [k for k, _ in v.annotation_items()].count("dot") == 2   # the pin follows the Pins switch
        v.set_pins_visible(True)                                        # the switch is a saved setting: put it back
        v.set_pathtrace(False)
        assert v.annotation_items() == []
    finally:
        v.close()


@needs_qt
def test_mouse_drags_over_the_path_traced_picture_reach_the_view(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QEvent, QObject, QPoint, Qt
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
        v.set_pins([("n1", 1, {"part": "x", "index": 0, "local": [0, 0, 0]}, False)])
        v.set_pathtrace(True)
        app.processEvents()
        seen = []

        class F(QObject):
            def eventFilter(self, o, e):
                if e.type() in (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease):
                    seen.append(int(e.type()))
                return False
        f = F()
        v.vtk_widget.installEventFilter(f)
        lab = v._pt_label
        assert v.stage.childAt(lab.width() // 2, lab.height() // 2) is lab
        p = QPoint(lab.width() // 2, lab.height() // 2)
        QTest.mousePress(lab, Qt.LeftButton, Qt.NoModifier, p)
        QTest.mouseMove(lab, p + QPoint(30, 0))
        QTest.mouseRelease(lab, Qt.LeftButton, Qt.NoModifier, p + QPoint(30, 0))
        assert len(seen) >= 3
    finally:
        v.close()


@needs_qt
def test_obj_uvs_are_turned_to_the_tracers_v_down_and_gltf_uvs_are_kept():
    pytest.importorskip("PySide6")
    from vtkmodules.vtkCommonCore import vtkFloatArray
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    import formats
    res = {}
    for tagged in (False, True):
        s = vtkCubeSource(); s.Update()
        pd = s.GetOutput()
        t = vtkFloatArray(); t.SetNumberOfComponents(2); t.SetName("tc")
        for i in range(pd.GetNumberOfPoints()):
            t.InsertNextTuple2(0.25, 0.1)
        pd.GetPointData().SetTCoords(t)
        if tagged:
            formats.mark_uv_v_down(pd)
        m = vtkPolyDataMapper(); m.SetInputData(pd)
        a = vtkActor(); a.SetMapper(m)
        import viewer_pathtrace as vp
        res[tagged] = vp.mesh_from_actor(a).uv
    assert np.allclose(res[False][:, 1], 0.9) and np.allclose(res[False][:, 0], 0.25)       # OBJ: V up becomes V down
    assert np.allclose(res[True][:, 1], 0.1)                                                  # glTF: already V down


@needs_qt
def test_path_traced_screenshot_carries_the_pins(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend, viewer_pins
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", FakeTracer)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(500, 400); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        v.set_pins([("n1", 1, {"part": viewer_pins.part_name(v.actors[0], 0), "index": 0, "local": [0.0, 0.0, 0.0]}, False)])
        v.set_pathtrace(True); app.processEvents(); v.rw.Render()
        shot = v._screenshot_image()
        plain = v.grab_pathtraced()
        diff = sum(1 for x in range(0, shot.width(), 2) for y in range(0, shot.height(), 2) if shot.pixel(x, y) != plain.pixel(x, y))
        assert diff > 20
        v.set_pins_visible(False)
        shot = v._screenshot_image()
        assert all(shot.pixel(x, y) == plain.pixel(x, y) for x in range(0, shot.width(), 7) for y in range(0, shot.height(), 7))
        v.set_pins_visible(True)
    finally:
        v.close()


def test_a_texture_shared_by_many_parts_is_written_once(tmp_path):
    pytest.importorskip("PIL")
    import pt_backend
    from PIL import Image
    tr = pt_backend.PathTracer.__new__(pt_backend.PathTracer)
    tr.dir = str(tmp_path)
    a = (np.random.rand(64, 64, 3) * 255).astype(np.uint8)
    p0 = tr._png(a, "base0.png", "RGB")
    p1 = tr._png(a.copy(), "base1.png", "RGB")                      # another part with the same picture
    p2 = tr._png(a[..., 1], "rough2.png", "L")                      # a different picture (and mode)
    p3 = tr._png(a + 1, "base3.png", "RGB")
    assert p0 == p1 and p2 != p0 and p3 not in (p0, p2)
    assert sorted(f.name for f in tmp_path.iterdir()) == ["base0.png", "base3.png", "rough2.png"]
    assert np.array_equal(np.asarray(Image.open(p0)), a)


@needs_qt
def test_parts_sharing_one_vtk_texture_convert_it_once():
    pytest.importorskip("PySide6")
    from vtkmodules.vtkIOImage import vtkPNGReader
    from vtkmodules.vtkRenderingCore import vtkTexture
    from vtkmodules.vtkCommonDataModel import vtkImageData
    import viewer_pathtrace as vp
    from environment import numpy_to_vtk_image
    t = vtkTexture(); t.SetInputData(numpy_to_vtk_image((np.random.rand(8, 8, 3) * 255).astype(np.uint8)))
    cache = {}
    x, y = vp.texture_array(t, cache), vp.texture_array(t, cache)
    assert x is y and x is not None and len(cache) == 1
    assert vp.texture_array(None, cache) is None


def test_parts_with_one_material_merge_into_one_mesh_in_world_coordinates():
    import pt_core
    tex = (np.random.rand(8, 8, 3) * 255).astype(np.uint8)

    def part(dx, scale=1.0, **kw):
        v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
        mat = np.eye(4); mat[0, 3] = dx; mat[:3, :3] *= scale
        return pt_core.PtMesh("p", v, np.array([[0, 1, 2]]), normals=np.tile([0.0, 0.0, 1.0], (3, 1)).astype(np.float32),
                              uv=np.array([[0, 0], [1, 0], [0, 1]], np.float32), matrix=mat, base_tex=tex.copy(), **kw)
    glass = part(9.0, glass=True, opacity=0.4)
    out = pt_core.merge_same_material([part(0.0), glass, part(5.0, 2.0), part(7.0, 1.0, rough=0.2)])
    assert len(out) == 3                                        # the two alike merge; glass and the different roughness stay
    m = out[0]
    assert m.faces.shape == (2, 3) and m.faces.max() == 5 and np.allclose(m.matrix, np.eye(4))
    assert np.allclose(m.verts[3], [5, 0, 0]) and np.allclose(m.verts[4], [7, 0, 0]) and np.allclose(m.verts[5], [5, 2, 0])
    assert np.allclose(np.linalg.norm(m.normals, axis=1), 1) and m.uv.shape == (6, 2)
    assert out[1] is glass
    assert len(pt_core.merge_same_material([part(0.0)])) == 1


@needs_qt
def test_a_part_keeps_only_the_points_it_uses():
    pytest.importorskip("PySide6")
    from vtkmodules.vtkCommonCore import vtkFloatArray, vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    import viewer_pathtrace as vp
    pts = vtkPoints()
    for i in range(10):                                   # 10 points in the list, the part's one triangle uses 3 of them
        pts.InsertNextPoint(float(i), 0.0, 0.0)
    pts.SetPoint(7, 0.0, 1.0, 0.0); pts.SetPoint(9, 1.0, 1.0, 0.0)
    tris = vtkCellArray()
    tris.InsertNextCell(3); [tris.InsertCellPoint(i) for i in (3, 7, 9)]
    pd = vtkPolyData(); pd.SetPoints(pts); pd.SetPolys(tris)
    t = vtkFloatArray(); t.SetNumberOfComponents(2)
    for i in range(10):
        t.InsertNextTuple2(i / 10.0, 0.5)
    pd.GetPointData().SetTCoords(t)
    mp = vtkPolyDataMapper(); mp.SetInputData(pd)
    a = vtkActor(); a.SetMapper(mp)
    m = vp.mesh_from_actor(a)
    assert len(m.verts) == 3 and m.faces.tolist() == [[0, 1, 2]]
    assert np.allclose(m.verts[:, 0], [3.0, 0.0, 1.0]) and np.allclose(m.uv[:, 0], [0.3, 0.7, 0.9])


def test_extras_folder_beside_the_program_is_added_to_the_search_path(tmp_path, monkeypatch):
    import sys
    import extras_path
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Gleek3Deek.exe"))
    monkeypatch.setattr(sys, "path", list(sys.path))
    assert extras_path.add_extras() is None                        # no folder: nothing changes
    (tmp_path / "extras" / "mitsuba").mkdir(parents=True)
    got = extras_path.add_extras()
    assert got == str(tmp_path / "extras") and sys.path[-1] == got   # at the end: the packages inside the program win
    extras_path.add_extras()
    assert sys.path.count(got) == 1


def test_packaged_program_tells_how_to_add_the_ray_tracer(tmp_path, monkeypatch):
    import sys
    import pt_backend
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Gleek3Deek.exe"))
    monkeypatch.setitem(sys.modules, "mitsuba", None)              # not importable
    import subprocess

    class Started:
        returncode = 0
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Started())
    monkeypatch.setattr(pt_backend, "_PROBE", None)
    ok, why = pt_backend.probe()
    assert not ok and "install_raytracing_exe.bat" in why and "extras folder is there" not in why
    (tmp_path / "extras").mkdir()
    monkeypatch.setattr(pt_backend, "_PROBE", None)
    ok, why = pt_backend.probe()
    assert ok and why == ""                                        # extras folder and a test process that started: the worker will run it
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(pt_backend, "_PROBE", None)
    assert "pip install mitsuba" in pt_backend.probe()[1]
    monkeypatch.setattr(pt_backend, "_PROBE", None)


def test_the_exe_installer_script_is_shipped_and_matches_the_build():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    bat = (root / "install_raytracing_exe.bat").read_bytes()
    assert b"\r\n" in bat and b"--target" in bat and b"extras" in bat and b"mitsuba" in bat
    assert b"\n" not in bat.replace(b"\r\n", b"")                   # batch labels need Windows line ends throughout
    build = (root / "build_exe.bat").read_text(encoding="utf-8")
    assert "install_raytracing_exe.bat" in build and "exe_python.txt" in build


def test_mitsuba_probe_reports_each_step_and_a_missing_package(tmp_path, monkeypatch):
    import sys
    import mitsuba_probe
    monkeypatch.setitem(sys.modules, "mitsuba", None)
    monkeypatch.setitem(sys.modules, "drjit", None)
    report = tmp_path / "r.txt"
    assert mitsuba_probe.main([str(report)]) == 1
    text = report.read_text(encoding="utf-8")
    assert text.startswith("python ") and "numpy " in text and "error " in text


def test_a_crash_in_the_test_process_becomes_a_message_not_a_crash(tmp_path, monkeypatch):
    import subprocess, sys
    import pt_backend
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Gleek3Deek.exe"))
    (tmp_path / "extras").mkdir()
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    (tmp_path / "gleek3deek_mitsuba_probe.txt").write_text("python 3.13.1 (packaged)\nnumpy 2.3\ndrjit 1.5.0\nFatal Python error: Aborted\n", encoding="utf-8")

    class R:
        returncode = 0xC0000409                                   # what an abort() ends a Windows process with
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: R())
    monkeypatch.setattr(pt_backend, "_PROBE", None)
    ok, why = pt_backend.probe()
    assert not ok and "0xc0000409" in why and "drjit 1.5.0" in why and "gleek3deek_mitsuba_probe.txt" in why
    monkeypatch.setattr(pt_backend, "_PROBE", None)
    R.returncode = 0                                              # started fine: falls through to the normal import (absent here)
    ok, why = pt_backend.probe()
    assert ok and why == ""                                        # started fine: Mitsuba is then used through the worker
    monkeypatch.setattr(pt_backend, "_PROBE", None)


def test_mitsuba_probe_modes_are_known_and_diag_writes_a_report(tmp_path, monkeypatch):
    import subprocess, sys
    import mitsuba_probe
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    calls = []

    class R:
        returncode = 0

    def fake(cmd, **k):
        calls.append(cmd[-1] if cmd[-1] in ("qt", "app", "gl") else "bare")
        (tmp_path / "gleek3deek_mitsuba_diag_part.txt").write_text("python 3.13\nok\n", encoding="utf-8")
        return R()
    monkeypatch.setattr(subprocess, "run", fake)
    assert mitsuba_probe.diag([]) == 0
    assert calls == ["bare", "qt", "app", "gl"]
    text = (tmp_path / "gleek3deek_mitsuba_diag.txt").read_text(encoding="utf-8")
    assert text.count("=== set-up:") == 4 and "exit code 0x0" in text


def _worker_pair(tracer_cls):
    """A RemotePathTracer wired to mitsuba_worker.serve running in a thread (the real code on both ends, a stand-in renderer)."""
    import threading
    from multiprocessing.connection import Client, Listener
    import mitsuba_worker
    lst = Listener(("127.0.0.1", 0), authkey=b"k")
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("c", lst.accept()), daemon=True)
    th.start()
    cli = Client(lst.address, authkey=b"k")
    th.join(5)
    lst.close()
    srv = threading.Thread(target=mitsuba_worker.serve, args=(out["c"], tracer_cls), daemon=True)
    srv.start()

    class Proc:
        def poll(self):
            return None if srv.is_alive() else 0

        def wait(self, timeout=None):
            srv.join(timeout)

        def kill(self):
            pass
    return (lambda: (cli, Proc())), srv


def test_remote_path_tracer_gives_the_same_answers_as_a_local_one():
    import pt_backend
    spawn, srv = _worker_pair(FakeTracer)
    rt = pt_backend.RemotePathTracer([1, 2], env_image=np.ones((2, 2, 3), np.float32), sun={"direction": [0, 0, 1], "rgb": [1, 1, 1]}, _spawn=spawn)
    img = rt.render({"w": 8, "h": 6}, 4, 1)
    assert img.shape == (6, 8, 4) and img.dtype == np.float32 and np.allclose(img[..., 3], 1.0)
    assert rt.set_light(None, (0.8, 0.8, 0.8), None) is True and rt.fast_light in (None, True)
    rt.relight(None, (0.8, 0.8, 0.8), None)
    assert np.array_equal(rt.denoise(img), img)
    rt.denoise_ok = False                                          # the viewer sets this itself after a failed large shot
    assert np.array_equal(rt.denoise(img), img)
    rt.close()
    srv.join(3)
    assert not srv.is_alive()


def test_remote_path_tracer_reports_errors_and_a_stopped_worker():
    import pt_backend

    class Boom(FakeTracer):
        def render(self, cam, spp, seed=0):
            raise ValueError("no card")
    spawn, srv = _worker_pair(Boom)
    rt = pt_backend.RemotePathTracer([], _spawn=spawn)
    with pytest.raises(RuntimeError, match="ValueError: no card"):
        rt.render({"w": 2, "h": 2}, 1)
    rt._conn.close()                                               # the worker's end goes away
    with pytest.raises(RuntimeError, match="process stopped"):
        rt.render({"w": 2, "h": 2}, 1)


def test_worker_process_really_starts_and_reports_why_mitsuba_is_missing(monkeypatch):
    import sys
    import pt_backend
    try:
        import mitsuba  # noqa: F401
        pytest.skip("Mitsuba is installed here")
    except ImportError:
        pass
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    with pytest.raises(RuntimeError, match="mitsuba"):
        pt_backend.RemotePathTracer([])


def test_the_worker_is_used_only_where_mitsuba_cannot_load_in_process(tmp_path, monkeypatch):
    import sys
    import pt_backend
    monkeypatch.delenv("GLEEK_PT_REMOTE", raising=False)
    assert pt_backend.use_worker() is False
    monkeypatch.setenv("GLEEK_PT_REMOTE", "1")
    assert pt_backend.use_worker() is True
    monkeypatch.delenv("GLEEK_PT_REMOTE")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Gleek3Deek.exe"))
    assert pt_backend.use_worker() is False
    (tmp_path / "extras").mkdir()
    assert pt_backend.use_worker() is True


class _HalfDenoiser(FakeTracer):
    def guides(self, cam):
        return False

    def denoise(self, arr):
        out = arr.copy()
        out[..., :3] *= 0.5
        return out


@needs_qt
def test_denoise_choice_for_screenshots_and_turntable_frames(monkeypatch, tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend, media_export
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", _HalfDenoiser)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        v.env.update(enabled=False)
        v.set_pathtrace(True)

        def mean(img):
            a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())[:, :img.width() * 3]
            return float(a.mean())
        off, light, full = (mean(v.grab_pathtraced(120, 8, d)) for d in ("off", "light", "full"))
        assert abs(light - off) < 1.0 and full < off - 5                      # a flat picture is not grainy: light leaves it, full denoises it
        v.pt_denoise = False
        assert abs(mean(v.grab_pathtraced(120, 8)) - off) < 1.0               # None follows the viewport's switch
        v.pt_denoise = True
        assert abs(mean(v.grab_pathtraced(120, 8)) - light) < 1.0
        from panels_animation import AnimationPanel
        dlg = AnimationPanel(v)
        assert dlg.values()["denoise"] in ("light", "full")
        dlg.pt_spp.setCurrentIndex(0)
        dlg.pt_den.setCurrentIndex(dlg.pt_den.findData("full"))
        assert dlg.values()["denoise"] == "full" and dlg.values()["pt_spp"] == 64
        v.pt_denoise = False
        assert AnimationPanel(v).values()["denoise"] == "off"
        v.pt_denoise = True
        seen = []
        orig = v.grab_pathtraced
        v.grab_pathtraced = lambda ls=0, spp=None, den=None, *a, **k: (seen.append(den), orig(ls, spp, den, *a, **k))[1]
        media_export.export_turntable(v, {"fmt": "png", "frames": 8, "fps": 24, "long_side": 120, "clockwise": True,
                                          "follow_light": False, "pt_spp": 8, "denoise": "full"}, str(tmp_path / "f"))
        assert seen == ["full"] * 8
    finally:
        v.close()


@needs_qt
def test_screenshot_and_turntable_work_through_the_worker_process(monkeypatch, tmp_path):
    """The packaged program draws through a separate ray-tracer process: a screenshot and a turntable must come out the same."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend, media_export
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))

    def make(meshes, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None):
        spawn, _srv = _worker_pair(_HalfDenoiser)
        return pt_backend.RemotePathTracer(meshes, env_image=env_image, env_rgb=env_rgb, sun=sun, _spawn=spawn)
    monkeypatch.setattr(pt_backend, "create_tracer", make)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        v.show_model([_box_actor()], "x", "")
        v.env.update(enabled=True, lighting=True, sun_int=0.5)
        v.set_pathtrace(True)
        _tick_settled(v)
        assert isinstance(v._pt, pt_backend.RemotePathTracer)
        shot = v._screenshot_image()
        assert not shot.isNull() and shot.width() >= 400
        FakeTracer.set_calls = 0
        out = tmp_path / "frames"
        media_export.export_turntable(v, {"fmt": "png", "frames": 6, "fps": 24, "long_side": 120, "clockwise": True,
                                          "follow_light": True, "pt_spp": 8, "denoise": "full"}, str(out))
        assert len(list(out.glob("*.png"))) == 6 and FakeTracer.set_calls == 6      # every frame came back, the light turned each time
        gif = tmp_path / "t.gif"
        media_export.export_turntable(v, {"fmt": "gif", "frames": 4, "fps": 12, "long_side": 120, "clockwise": True,
                                          "follow_light": False, "pt_spp": 8, "denoise": "light"}, str(gif))
        assert gif.stat().st_size > 100
        v._pt.close()
    finally:
        v.close()


def test_the_build_keeps_the_ray_tracer_add_on_across_rebuilds():
    from pathlib import Path
    bat = (Path(__file__).resolve().parent.parent / "build_exe.bat").read_bytes()
    text = bat.decode("utf-8")
    assert b"\n" not in bat.replace(b"\r\n", b"")                    # labels and goto need Windows line ends throughout
    i_keep, i_rm, i_back = text.index('move "dist\\extras" ".extras_keep"'), text.index("rmdir /s /q dist"), text.index('move "%KEEPD%" "%OUTD%\\extras"')
    assert i_keep < i_rm < i_back                                    # moved aside before dist is deleted, back after the build
    assert ".python" in text and "exe_python.txt" in text            # and not put back when the build's Python version changed


def test_draft_limits_live_bounces_only():
    assert pt_core.live_depth(pt_core.PT_QUALITY["draft"]) == 8
    for k in ("good", "high", "best"):
        assert pt_core.live_depth(pt_core.PT_QUALITY[k]) is None
    assert pt_core.live_depth({"depth": 99}) is None


class _FakeMi:
    """Just enough of Mitsuba to see which integrator and arguments the tracer uses."""
    def __init__(self):
        self.loaded, self.renders = [], []

    def load_dict(self, d):
        self.loaded.append(d)
        return ("obj", d.get("type"), d.get("max_depth"))

    def render(self, scene, sensor=None, integrator=None, spp=1, seed=0):
        self.renders.append(integrator)
        return np.zeros((2, 3, 4), np.float32)


def _bare_tracer(mi):
    import pt_backend
    t = object.__new__(pt_backend.PathTracer)
    t.mi, t.scene, t.mask_ok, t._twin = mi, "scene", False, None
    t._sensor = lambda cam, spp: "sensor"
    return t


def test_render_depth_uses_a_cached_limited_integrator():
    mi = _FakeMi()
    t = _bare_tracer(mi)
    t.render({}, 1, 0)
    t.render({}, 1, 0, depth=4)
    t.render({}, 1, 0, depth=4)
    t.render({}, 1, 0, depth=12)
    assert mi.renders == [None, ("obj", "path", 4), ("obj", "path", 4), None]
    assert len([d for d in mi.loaded if d.get("max_depth") == 4]) == 1


def test_guided_denoise_falls_back_to_the_plain_one():
    class Mi:
        TensorXf = staticmethod(lambda a: a)

        class OptixDenoiser:
            def __init__(self, input_size, albedo, normals, temporal):
                self.guided = albedo

            def __call__(self, x, **kw):
                if self.guided:
                    raise RuntimeError("no guides")
                return x * 0.5
    import pt_backend
    t = object.__new__(pt_backend.PathTracer)
    t.mi, t._denoisers, t.denoise_ok = Mi, {}, True
    arr = np.ones((2, 3, 4), np.float32)
    t._guide = (np.ones((2, 3, 3), np.float32), np.ones((2, 3, 3), np.float32), None)
    out = t.denoise(arr, guided=True)
    assert np.allclose(out[..., :3], 0.5) and np.allclose(out[..., 3], 1.0)
    assert t.guided_ok is False and "no guides" in t.guided_error and t.denoise_ok is True
    assert t.guides({}) is False                                 # switched off for good


def test_guided_denoise_passes_the_guides():
    seen = {}

    class Mi:
        TensorXf = staticmethod(lambda a: a)

        class OptixDenoiser:
            def __init__(self, input_size, albedo, normals, temporal):
                seen["init"] = (albedo, normals)

            def __call__(self, x, albedo=None, normals=None, to_sensor=None):
                seen["kw"] = (albedo is not None, normals is not None, to_sensor)
                return x * 0.25
    import pt_backend
    t = object.__new__(pt_backend.PathTracer)
    t.mi, t._denoisers, t.denoise_ok = Mi, {}, True
    t._guide = (np.ones((2, 3, 3), np.float32), np.ones((2, 3, 3), np.float32), "T")
    out = t.denoise(np.ones((2, 3, 3), np.float32), guided=True)
    assert seen["init"] == (True, True) and seen["kw"] == (True, True, "T") and np.allclose(out, 0.25)
    assert t._guide is None                                      # used once


def test_remote_tracer_passes_depth_and_guides():
    import pt_backend

    class G(FakeTracer):
        got = []
        guided_ok = True

        def render(self, cam, spp, seed=0, depth=None):
            G.got.append(("render", depth))
            return super().render(cam, spp, seed)

        def guides(self, cam):
            G.got.append(("guides",))
            return True

        def denoise(self, arr, guided=False):
            G.got.append(("denoise", guided))
            return arr
    spawn, srv = _worker_pair(G)
    rt = pt_backend.RemotePathTracer([], _spawn=spawn)
    img = rt.render({"w": 4, "h": 3}, 2, 0)
    rt.render({"w": 4, "h": 3}, 2, 0, 4)
    assert rt.guides({"w": 4, "h": 3}) is True
    rt.denoise(img, True)
    rt.denoise(img)
    assert G.got == [("render", None), ("render", 4), ("guides",), ("denoise", True), ("denoise", False)]
    rt.close()


def test_clear_pixels_of_a_transparent_shot_carry_no_colour():
    disp = np.full((2, 3, 3), 0.4, np.float32)
    a = np.array([[0.0, 0.001, 0.5], [1.0, 0.0, 0.003]], np.float32)
    out = pt_core.clear_under_transparent(disp, a)
    assert (out[0, 0] == 0).all() and (out[0, 1] == 0).all() and (out[1, 1] == 0).all()
    assert np.allclose(out[0, 2], 0.4) and np.allclose(out[1, 0], 0.4) and np.allclose(out[1, 2], 0.4)


def test_texture_transform_matrices_from_a_gltf_material():
    import formats
    mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0, "extensions": {"KHR_texture_transform": {"scale": [5, 6], "offset": [0.25, 0]}}},
                                    "metallicRoughnessTexture": {"index": 2}},
           "normalTexture": {"index": 1, "extensions": {"KHR_texture_transform": {"scale": [5, 6]}}}}
    xf = formats.uv_transforms(mat)
    assert set(xf) == {"base", "normal"}                      # the packed map has none
    assert xf["base"] == ((5.0, 0.0, 0.25), (0.0, 6.0, 0.0), (0.0, 0.0, 1.0))
    assert formats.uv_transforms({"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}) is None
    assert formats.uv_transforms({}) is None


def test_primitives_with_different_tiling_are_told_apart_by_face_count():
    import formats
    mk = lambda name, k, faces: {"color": (1.0, 1.0, 1.0), "emissive": None, "occlusion": (2, 1.0), "alpha_mode": "OPAQUE",
                                 "faces": faces, "path": (name,), "uv_xf": {"base": ((k, 0, 0), (0, k, 0), (0, 0, 1))}}
    prims = [mk("Paisley", 5.0, 100), mk("Striped", 30.0, 50), mk("Brown", 10.0, 80)]
    assert formats.match_primitive((1, 1, 1), prims, 0, 50)["path"] == ("Striped",)
    assert formats.match_primitive((1, 1, 1), prims, 0, 80)["path"] == ("Brown",)


def test_material_description_passes_each_maps_own_transform():
    v, f = _cube()
    img = np.zeros((4, 4, 3), np.uint8)
    xf = ((5, 0, 0), (0, 6, 0), (0, 0, 1))
    d = pt_core.bsdf_dict(PtMesh("a", v, f, base_tex=img, uv_xf={"base": xf}), _tex)
    assert d["base_color"]["xf"] == xf
    d = pt_core.bsdf_dict(PtMesh("a", v, f, base_tex=img, normal_tex=img, uv_xf={"normal": xf}), _tex)
    assert d["type"] == "normalmap" and d["normalmap"]["xf"] == xf and "xf" not in d["bsdf"]["base_color"]
    assert "xf" not in pt_core.bsdf_dict(PtMesh("b", v, f, base_tex=img), _tex)["base_color"]


def test_parts_with_different_tiling_are_not_merged():
    v, f = _cube()
    tex = np.zeros((4, 4, 3), np.uint8)
    uv = np.zeros((len(v), 2), np.float32)
    a = PtMesh("a", v, f, uv=uv, base_tex=tex, uv_xf={"base": ((5, 0, 0), (0, 5, 0), (0, 0, 1))})
    b = PtMesh("b", v, f, uv=uv, base_tex=tex, uv_xf={"base": ((30, 0, 0), (0, 30, 0), (0, 0, 1))})
    c = PtMesh("c", v, f, uv=uv, base_tex=tex, uv_xf={"base": ((5, 0, 0), (0, 5, 0), (0, 0, 1))})
    assert len(pt_core.merge_same_material([a, b, c])) == 2


def test_cut_out_parts_are_lit_from_both_sides():
    v, f = _cube()
    img = np.zeros((4, 4, 3), np.uint8)
    d = pt_core.bsdf_dict(PtMesh("fringe", v, f, base_tex=img, alpha_tex=np.full((4, 4), 255, np.uint8)), _tex)
    assert d["type"] == "mask" and d["material"]["type"] == "twosided"
    assert pt_core.bsdf_dict(PtMesh("solid", v, f, base_tex=img), _tex)["type"] == "principled"


def test_gltf_specular_strength_scales_the_highlight():
    v, f = _cube()
    img = np.zeros((4, 4, 3), np.uint8)
    assert "specular" not in pt_core.bsdf_dict(PtMesh("a", v, f, base_tex=img), _tex)
    assert abs(pt_core.bsdf_dict(PtMesh("a", v, f, base_tex=img, specular=0.3), _tex)["specular"] - 0.15) < 1e-9
    assert pt_core.bsdf_dict(PtMesh("a", v, f, base_tex=img, specular=5.0), _tex)["specular"] == 1.0


def test_sharpen_alpha_removes_faint_edges_and_keeps_solid_ones():
    from viewer_pathtrace import sharpen_alpha
    a = np.array([0, 40, 64, 128, 191, 220, 255], np.uint8)
    out = sharpen_alpha(a)
    assert out[0] == 0 and out[1] == 0 and out[2] == 0          # faint: gone
    assert abs(int(out[3]) - 128) <= 2                           # the middle stays the middle
    assert out[5] == 255 and out[6] == 255 and out[4] >= 240     # near-solid: solid
    assert (np.diff(out.astype(int)) >= 0).all()


def test_a_fabric_that_never_says_it_is_metal_is_not_metal():
    import formats
    sheen = {"KHR_materials_sheen": {}}
    assert formats._fabric_without_metal({"extensions": sheen, "pbrMetallicRoughness": {"roughnessFactor": 0.8}})
    assert not formats._fabric_without_metal({"extensions": sheen, "pbrMetallicRoughness": {"metallicFactor": 1.0}})
    assert not formats._fabric_without_metal({"extensions": sheen, "pbrMetallicRoughness": {"metallicRoughnessTexture": {"index": 2}}})
    assert not formats._fabric_without_metal({"pbrMetallicRoughness": {}})                    # no sheen: the glTF default stands


class MovingFake(FakeTracer):
    """A tracer that can shift parts in place, as the real one can."""
    moves = []

    def move_parts(self, deltas):
        MovingFake.moves.append(dict(deltas))
        return True


@needs_qt
def test_explode_animation_moves_parts_in_place_when_it_can(monkeypatch, tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import pt_backend, media_export
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pt_backend, "probe", lambda: (True, ""))
    monkeypatch.setattr(pt_backend, "PathTracer", MovingFake)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        a, b = _box_actor(), _box_actor()
        a.SetPosition(-3, 0, 0)
        b.SetPosition(3, 0, 0)
        v.show_model([a, b], "x", "")
        v.set_explode_split("off")
        v.env.update(enabled=True, lighting=True, sun_int=0.5)
        v.set_pathtrace(True)
        MovingFake.moves = []
        built = FakeTracer.built
        opts = {"fmt": "png", "frames": 6, "fps": 24, "long_side": 100, "pt_spp": 8, "explode_from": 0.0, "explode_to": 1.0,
                "explode_style": "x", "ease": "linear", "turn": 0, "fit_exploded": False}
        media_export.export_animation(v, opts, str(tmp_path / "f"))
        assert len(list((tmp_path / "f").glob("*.png"))) == 6
        assert FakeTracer.built == built + 1                     # one rig scene, not one per picture
        assert len(MovingFake.moves) == 6
        first = MovingFake.moves[0]                              # (the scene is built fully apart, so the last picture needs no shift)
        moved = [d for k, d in first.items() if k < 2]
        assert any(abs(t[0]) > 0.1 for t in moved)               # the parts really moved apart along X
        assert v.explode == 0.0
    finally:
        v.close()


def _flat_pass(calls):
    def render(n, seed):
        calls.append((n, seed))
        return np.full((2, 2, 4), 0.5, np.float32)
    return render


def test_render_samples_without_a_stop_check_adds_the_passes_as_before():
    calls, seen = [], []
    prog = pt_core.ProgressiveImage()
    pt_core.render_samples(_flat_pass(calls), prog, 80, 32, 1000, between=seen.append)
    assert calls == [(32, 1000), (32, 1032), (16, 1064)]             # passes of 32 samples, the last one shorter, each with its own seed
    assert prog.spp == 80 and seen == [32, 64, 80]                    # the window is kept alive after every pass
    assert np.allclose(prog.mean(), 0.5)


def test_render_samples_stops_within_one_pass_of_being_asked():
    calls, asked = [], []
    prog = pt_core.ProgressiveImage()

    def should_stop():
        asked.append(prog.spp)
        return prog.spp >= 64                                         # Cancel is pressed during the second pass
    with pytest.raises(pt_core.Stopped):
        pt_core.render_samples(_flat_pass(calls), prog, 512, 32, 1000, should_stop=should_stop)
    assert len(calls) == 2 and prog.spp == 64 and asked == [0, 32, 64]   # asked before every pass; no third pass was drawn


def test_render_samples_hears_a_click_handled_between_passes():
    calls = []
    prog = pt_core.ProgressiveImage()
    flag = {"stop": False}

    def between(done):
        if done == 32:
            flag["stop"] = True                                       # what the window's event loop does when Cancel is clicked
    with pytest.raises(pt_core.Stopped):
        pt_core.render_samples(_flat_pass(calls), prog, 256, 32, 1000, between=between, should_stop=lambda: flag["stop"])
    assert len(calls) == 1                                            # the next pass was not started


def test_render_samples_stops_even_when_cancelled_during_the_last_pass():
    calls = []
    prog = pt_core.ProgressiveImage()
    with pytest.raises(pt_core.Stopped):                              # so the finished picture is not cleaned up and denoised for nothing
        pt_core.render_samples(_flat_pass(calls), prog, 64, 32, 1000, should_stop=lambda: len(calls) == 2)
    assert len(calls) == 2


def test_render_samples_cancelled_before_it_starts_draws_nothing():
    calls = []
    with pytest.raises(pt_core.Stopped):
        pt_core.render_samples(_flat_pass(calls), pt_core.ProgressiveImage(), 128, 32, 1000, should_stop=lambda: True)
    assert calls == []


def test_a_colour_factor_tints_the_texture_like_the_shaded_view():
    white = np.full((2, 2, 3), 255, np.uint8)
    assert pt_core.tint_texture(white, (1.0, 1.0, 1.0)) is white                       # white = no change, same array
    dark = pt_core.tint_texture(white, (0.0133, 0.0133, 0.0133))                        # soot glass: nearly black, not white
    assert int(dark.max()) < 90
    orange = pt_core.tint_texture(white, (1.0, 0.2438, 0.0))                            # a flame card: orange, not white
    assert orange[0, 0, 0] == 255 and 0 < orange[0, 0, 1] < 200 and orange[0, 0, 2] == 0
    assert pt_core.tint_texture(None, (0.5, 0.5, 0.5)) is None


def _card(**kw):
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], np.float32)
    f = np.array([[0, 1, 2], [1, 3, 2]])
    n = np.tile(np.array([[0, 0, 1]], np.float32), (4, 1))
    return PtMesh("card", v, f, normals=n, uv=np.zeros((4, 2), np.float32), **kw)


def test_a_double_sided_glowing_card_gets_a_back_face_that_glows_the_other_way():
    glow = np.full((2, 2, 3), 200, np.uint8)
    m = pt_core.glow_both_sides(_card(emissive_tex=glow, alpha_tex=np.full((2, 2), 255, np.uint8)))
    assert len(m.verts) == 8 and len(m.faces) == 4 and len(m.normals) == 8 and len(m.uv) == 8
    assert np.allclose(m.normals[:4, 2], 1) and np.allclose(m.normals[4:, 2], -1)       # the copy faces the other way
    assert np.array_equal(m.faces[2], m.faces[0][::-1] + 4)                             # reversed winding on the copy
    assert np.allclose(m.verts[:4], _card().verts) and np.all(m.verts[4:, 2] < 0)      # the card stays put; its copy sits a hair behind
    assert float(-m.verts[4, 2]) < 0.01                                                 # ... a hair: well under 1% of the card
    assert np.allclose(m.verts[:4, :2], m.verts[4:, :2])                                # and in the same place across


def test_only_double_sided_glows_are_doubled():
    glow = np.full((2, 2, 3), 200, np.uint8)
    solid_glow = _card(emissive_tex=glow)                                               # a one-sided glow stays as it is
    assert pt_core.glow_both_sides(solid_glow) is solid_glow
    plain_sheet = _card(two_sided=True)                                                 # no glow: nothing to double
    assert pt_core.glow_both_sides(plain_sheet) is plain_sheet
    flat = pt_core.glow_both_sides(_card(emissive_rgb=(1.0, 0.5, 0.0), two_sided=True))
    assert len(flat.faces) == 4


def _hard_box_corner():
    """Two faces of a box meeting at a hard edge, as a file keeps them: the edge's points twice, once per face, each with
    its own face's normal."""
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0],           # top face (normal +z)
                  [0, 0, 0], [1, 0, 0], [0, 0, -1], [1, 0, -1]], np.float32)   # front face (normal -y), sharing the edge y=0,z=0
    f = np.array([[0, 1, 2], [1, 3, 2], [4, 6, 5], [5, 6, 7]])
    n = np.array([[0, 0, 1]] * 4 + [[0, -1, 0]] * 4, np.float32)
    return v, f, n


def test_a_glowing_double_sided_part_with_hard_edges_does_not_open_at_the_edges():
    v, f, n = _hard_box_corner()
    glow = np.full((2, 2, 3), 200, np.uint8)
    m = pt_core.glow_both_sides(PtMesh("box", v, f, normals=n, uv=np.zeros((8, 2), np.float32), emissive_tex=glow,
                                       two_sided=True))
    assert len(m.verts) == 16
    assert np.allclose(m.verts[0], m.verts[4]) and np.allclose(m.verts[1], m.verts[5])     # the edge's two copies stay together
    assert np.allclose(m.verts[8], m.verts[12]) and np.allclose(m.verts[9], m.verts[13])   # ... on the back sheet too
    assert np.allclose(m.normals[:8], n) and np.allclose(m.normals[8:], -n)                # shading normals are untouched


def test_a_part_that_only_samples_black_in_a_shared_emissive_map_is_not_doubled():
    tex = np.zeros((4, 4, 3), np.uint8)
    tex[0, 0] = 255                                                                     # one glowing texel, top left
    card = _card()
    dark = pt_core.PtMesh(card.name, card.verts, card.faces, normals=card.normals,
                          uv=np.full((4, 2), 0.8, np.float32), emissive_tex=tex, two_sided=True)
    assert pt_core.glow_both_sides(dark) is dark                                        # samples only the black corner
    lit = pt_core.PtMesh(dark.name, dark.verts, dark.faces, normals=dark.normals,
                         uv=np.full((4, 2), 0.1, np.float32), emissive_tex=tex, two_sided=True)
    assert len(pt_core.glow_both_sides(lit).faces) == 4                                 # samples the glowing texel


def test_only_the_glowing_faces_are_doubled_and_the_part_itself_never_moves():
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [2, 0, 0], [3, 0, 0], [2, 1, 0], [3, 1, 0]], np.float32)
    f = np.array([[0, 1, 2], [1, 3, 2], [4, 5, 6], [5, 7, 6]])
    n = np.tile(np.array([[0, 0, 1]], np.float32), (8, 1))
    tex = np.zeros((8, 8, 3), np.uint8)
    tex[:, :2] = 255                                                                    # only the left edge of the map glows
    uv = np.array([[0.05, 0.5], [0.1, 0.5], [0.05, 0.6], [0.1, 0.6], [0.8, 0.5], [0.9, 0.5], [0.8, 0.6], [0.9, 0.6]], np.float32)
    m = pt_core.glow_both_sides(PtMesh("strip", v, f, normals=n, uv=uv, emissive_tex=tex, two_sided=True))
    assert len(m.faces) == 4 + 2                                                        # the two lit faces get a back copy, the dark two do not
    assert np.allclose(m.verts[:8], v)                                                  # the part's own surface is exactly where it was


def test_closed_glass_takes_its_roughness_from_the_map_not_only_the_factor():
    orm = np.zeros((2, 2, 3), np.uint8)
    orm[..., 1] = [[0, 128], [255, 90]]                                   # smooth, half, fully rough, moderately rough
    a = pt_core.glass_alpha_map(orm, 1.0)
    assert a.shape == (2, 2) and a.dtype == np.uint8
    assert a[0, 0] == round(0.02 * 255)                                   # a smooth texel stays glass-smooth, not frosted
    assert a[1, 0] == round(0.3 * 255)                                    # a rough texel is capped as the scalar case is
    assert a[0, 1] > a[1, 1] > a[0, 0]
    assert int(pt_core.glass_alpha_map(orm, 0.5).max()) < int(a.max())    # the factor scales the map


def test_a_glass_part_with_a_roughness_map_gets_a_textured_roughness():
    seen = []
    def tex(arr, name, mode, raw=False, **kw):
        seen.append(name)
        return {"type": "bitmap", "name": name}
    orm = np.zeros((4, 4, 3), np.uint8)
    m = _card(glass=True, glass_closed=True, opacity=0.2, rough=1.0, orm_tex=orm)
    b = pt_core.bsdf_dict(m, tex)
    assert b["type"] == "roughdielectric" and isinstance(b["alpha"], dict) and "rough" in seen
    m2 = _card(glass=True, glass_closed=True, opacity=0.2, rough=1.0)       # no map: the old scalar behaviour
    assert isinstance(pt_core.bsdf_dict(m2, tex)["alpha"], float)


def test_metal_and_roughness_factors_multiply_their_maps_like_the_shaded_view():
    seen = {}
    def tex(arr, name, mode, raw=False, **kw):
        seen[name] = np.asarray(arr)
        return {"type": "bitmap", "name": name}
    orm = np.zeros((2, 2, 3), np.uint8)
    orm[..., 1], orm[..., 2] = 230, 200                               # a pale map: rough 0.9, metal 0.8
    b = pt_core.bsdf_dict(_card(orm_tex=orm, orm_k=(1.0, 0.3)), tex)
    assert b["type"] == "principled"
    assert int(seen["rough"].max()) == round(230 * 0.3)               # factor 0.3 keeps a pale map glossy
    assert int(seen["metal"].max()) == 200                            # factor 1: unchanged
    seen.clear()
    pt_core.bsdf_dict(_card(orm_tex=orm), tex)                        # no factors given: the map as it is
    assert int(seen["rough"].max()) == 230
    assert pt_core.scale_map(orm[..., 1], 1.0) is not None and int(pt_core.scale_map(orm[..., 1], 2.0).max()) == 255


def test_the_part_builder_really_passes_roughness_and_metal_to_the_mesh():
    """A comment once swallowed `rough=..., metal=...` on a shared line, and every part rendered at the defaults (matte, no
    metal) in the path tracer. The Qt-free test reads the source: both must be live code, on a line with no comment before them."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "viewer_pathtrace.py"), encoding="utf-8").read()
    for key in ("rough=float(pbr[1])", "metal=float(pbr[0])"):
        lines = [ln for ln in src.splitlines() if key in ln]
        assert len(lines) == 1, key
        assert "#" not in lines[0].split(key)[0], f"{key} is inside a comment"


def test_vertex_colours_are_read_whatever_number_type_the_file_carried():
    f = np.array([[0.0, 0.5, 1.0, 1.0], [1.0, 1.0, 1.0, 0.2]], np.float32)             # a glTF COLOR_0: floats 0..1, with alpha
    c = pt_core.colours_to_u8(f)
    assert c.dtype == np.uint8 and c.shape == (2, 3)
    assert c.tolist() == [[0, 128, 255], [255, 255, 255]]
    u8 = np.array([[10, 20, 30, 255]], np.uint8)
    assert pt_core.colours_to_u8(u8).tolist() == [[10, 20, 30]]
    u16 = np.array([[65535, 256 * 7, 0]], np.uint16)
    assert pt_core.colours_to_u8(u16).tolist() == [[255, 7, 0]]
    big = np.array([[255.0, 128.0, 0.0]], np.float32)                                   # floats that run to 255 are 0..255 values
    assert pt_core.colours_to_u8(big).tolist() == [[255, 128, 0]]
    assert pt_core.colours_to_u8(np.zeros((3, 2), np.float32)) is None
    assert pt_core.colours_to_u8(np.zeros((0, 3), np.float32)) is None


def test_bake_emission_keeps_a_plain_map_as_it_is():
    tex = np.full((2, 2, 3), 200, np.uint8)
    assert pt_core.bake_emission(tex, (1.0, 1.0, 1.0), None, 1.0) is tex
    assert pt_core.bake_emission(tex, None, None, 1.0) is tex
    assert pt_core.bake_emission(None, (0.5,) * 3, None, 1.0) is None


def test_bake_emission_applies_the_emissive_factor_in_linear_light():
    tex = np.full((2, 2, 3), 255, np.uint8)
    out = pt_core.bake_emission(tex, (0.06, 0.06, 0.06))
    lin = pt_core.srgb_decode(out[0, 0] / 255.0)
    assert np.allclose(lin, 0.06, atol=0.01)                      # a faint glow, not a lamp
    assert out.dtype == np.uint8 and out.shape == tex.shape


def test_bake_emission_blacks_out_where_the_cut_out_mask_is_clear():
    tex = np.full((2, 2, 3), 255, np.uint8)
    alpha = np.array([[0, 255], [255, 0]], np.uint8)
    out = pt_core.bake_emission(tex, (1.0, 1.0, 1.0), alpha)
    assert out[0, 0].max() == 0 and out[1, 1].max() == 0         # the see-through texels do not glow
    assert out[0, 1].min() == 255 and out[1, 0].min() == 255


def test_bake_emission_samples_a_mask_of_another_size_and_scales_by_opacity():
    tex = np.full((4, 4, 3), 255, np.uint8)
    alpha = np.array([[0, 255]], np.uint8)                        # 1 x 2: left half clear, right half solid
    out = pt_core.bake_emission(tex, None, alpha)
    assert out[:, :2].max() == 0 and out[:, 2:].min() == 255
    half = pt_core.bake_emission(tex, None, None, 0.5)
    assert np.allclose(pt_core.srgb_decode(half[0, 0] / 255.0), 0.5, atol=0.01)


def test_null_layers_counts_masked_parts_so_rays_can_pass_through_stacked_cutouts():
    import pt_backend
    plain = {"bsdf": {"type": "diffuse"}}
    cut = {"bsdf": {"type": "twosided", "bsdf": {"type": "diffuse"}}}
    masked = {"bsdf": {"type": "mask", "opacity": 0.5, "material": {"type": "twosided", "bsdf": {"type": "diffuse"}}}}
    assert pt_backend.null_layers([plain, cut]) == 0
    assert pt_backend.null_layers([plain, masked, masked, masked]) == 6
    assert pt_backend.null_layers([masked] * 100) == 40


def test_two_sided_parts_with_the_same_material_are_merged_but_not_with_one_sided_ones():
    def mesh(two):
        return pt_core.PtMesh(name="m", verts=np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32), faces=np.array([[0, 1, 2]]), two_sided=two)
    out = pt_core.merge_same_material([mesh(True), mesh(True), mesh(False), mesh(False)])
    assert len(out) == 2 and {m.two_sided for m in out} == {True, False}
