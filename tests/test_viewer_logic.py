"""The viewer's state logic, run on the real Viewer class with VTK and Qt replaced by stand-ins (so it needs no GPU).
These cover what the viewer remembers and forgets, the lighting presets and the camera maths. The drawing itself is
covered by the GPU check, which has to be run by hand. Skipped when the real Qt is installed, as then a Viewer is a window."""
import math
from unittest.mock import MagicMock

import numpy as np
import pytest

import viewer as viewer_mod
from viewer import Viewer
from viewer_helpers import turntable_rel

real_qt = viewer_mod._QtBase is not object
needs_stubs = pytest.mark.skipif(real_qt, reason="the real Qt is installed; the state tests use stand-ins")


class FakeCamera:
    def __init__(self, pos=(3.0, 2.0, 3.0), fp=(0.0, 0.0, 0.0), vu=(0.0, 1.0, 0.0)):
        self.pos, self.fp, self.vu = list(pos), list(fp), list(vu)

    def GetPosition(self):
        return tuple(self.pos)

    def SetPosition(self, x, y, z):
        self.pos = [x, y, z]

    def GetFocalPoint(self):
        return tuple(self.fp)

    def GetViewUp(self):
        return tuple(self.vu)

    def SetViewUp(self, x, y, z):
        self.vu = [x, y, z]

    def GetDistance(self):
        return float(np.linalg.norm(np.array(self.pos) - np.array(self.fp)))

    def __getattr__(self, name):                       # the other camera calls (zoom, clipping, projection) do nothing here
        if name.startswith(("Set", "Get", "Zoom", "Dolly", "Parallel")):
            return MagicMock()
        raise AttributeError(name)

    def OrthogonalizeViewUp(self):
        d = np.array(self.fp) - np.array(self.pos)
        d /= np.linalg.norm(d)
        u = np.array(self.vu, float)
        u = u - d * np.dot(u, d)
        self.vu = list(u / np.linalg.norm(u))


_TEMPLATE = {}


def _fresh_viewer():
    """A Viewer as __init__ builds it. The stand-in widgets can only be built once, so the first one is kept as a template
    and every test gets its own copy of its state (plain dicts, lists and sets copied, widgets shared)."""
    if "v" not in _TEMPLATE:
        _TEMPLATE["v"] = Viewer()
    v = Viewer.__new__(Viewer)
    for k, val in vars(_TEMPLATE["v"]).items():
        v.__dict__[k] = type(val)(val) if type(val) in (dict, list, set) else val
    return v


def make_viewer(up="Y", cam=None):
    v = _fresh_viewer()
    v.up_axis = up
    v.cam = cam or FakeCamera()
    v.renderer = MagicMock()
    v.renderer.GetActiveCamera.return_value = v.cam
    for name in ("_sync_skybox", "_sync_shadow", "_sync_env_lights", "_place_hud"):    # drawing and layout, not state
        setattr(v, name, MagicMock())
    return v


# ---------- camera maths (pure) ---------------------------------------------------------------------------------
UP = np.array([0.0, 1.0, 0.0])


def test_turntable_turn_keeps_height_and_distance():
    rel = np.array([3.0, 2.0, 3.0])
    out = turntable_rel(rel, UP, UP, math.radians(37), 0.0)
    assert out[1] == pytest.approx(rel[1])
    assert np.linalg.norm(out) == pytest.approx(np.linalg.norm(rel))


def test_turntable_full_circle_comes_back():
    rel = np.array([3.0, 2.0, -1.0])
    out = rel
    for _ in range(8):
        out = turntable_rel(out, UP, UP, math.radians(45), 0.0)
    assert np.allclose(out, rel, atol=1e-9)


def test_turntable_turn_is_about_the_up_axis_for_z_up():
    z = np.array([0.0, 0.0, 1.0])
    rel = np.array([2.0, 0.0, 1.0])
    out = turntable_rel(rel, z, z, math.radians(90), 0.0)
    assert out[2] == pytest.approx(1.0)
    assert np.allclose(out[:2], [0.0, 2.0], atol=1e-9)


def test_turntable_tilt_stops_short_of_the_poles():
    rel = np.array([3.0, 2.0, 3.0])
    out = turntable_rel(rel, UP, UP, 0.0, math.radians(500))
    elevation = math.degrees(math.asin(out[1] / np.linalg.norm(out)))
    assert elevation == pytest.approx(88.0, abs=1e-6)
    out = turntable_rel(rel, UP, UP, 0.0, math.radians(-500))
    assert math.degrees(math.asin(out[1] / np.linalg.norm(out))) == pytest.approx(-88.0, abs=1e-6)


def test_turntable_handles_a_camera_straight_above():
    rel = np.array([0.0, 5.0, 0.0])
    out = turntable_rel(rel, UP, np.array([0.0, 0.0, -1.0]), math.radians(30), 0.0)
    assert np.all(np.isfinite(out)) and np.linalg.norm(out) == pytest.approx(5.0)


def test_turntable_zero_distance_is_returned_unchanged():
    assert np.allclose(turntable_rel(np.zeros(3), UP, UP, 1.0, 1.0), 0.0)


# ---------- camera state on the viewer --------------------------------------------------------------------------
@needs_stubs
def test_level_horizon_snaps_view_up_to_the_models_up_axis():
    v = make_viewer("Y", FakeCamera(vu=(0.6, 0.6, 0.5)))
    v._level_horizon()
    d = np.array(v.cam.fp) - np.array(v.cam.pos)
    vu = np.array(v.cam.vu)
    assert abs(np.dot(vu, d)) < 1e-9                       # still a valid view-up (square to the view direction)
    assert vu[1] > 0.5                                     # pointing up
    assert abs(np.cross(d, vu)[1]) < 1e-9                  # the sideways direction is flat: the horizon does not roll


@needs_stubs
def test_level_horizon_follows_a_z_up_model():
    v = make_viewer("Z", FakeCamera(pos=(3.0, -3.0, 2.0), vu=(0.0, 1.0, 0.0)))
    v._level_horizon()
    d = np.array(v.cam.fp) - np.array(v.cam.pos)
    vu = np.array(v.cam.vu)
    assert vu[2] > 0.5 and abs(np.cross(d, vu)[2]) < 1e-9


@needs_stubs
def test_level_horizon_leaves_a_camera_looking_straight_down_alone():
    v = make_viewer("Y", FakeCamera(pos=(0.0, 5.0, 0.0), vu=(0.0, 0.0, -1.0)))
    v._level_horizon()
    assert v.cam.vu == [0.0, 0.0, -1.0]


@needs_stubs
def test_turntable_step_turns_about_the_up_axis_and_keeps_the_distance():
    v = make_viewer("Y")
    v.env = dict(v.env, enabled=False)
    before = np.array(v.cam.pos)
    v.turntable_step(30.0, follow_light=False)
    after = np.array(v.cam.pos)
    assert after[1] == pytest.approx(before[1])
    assert np.linalg.norm(after) == pytest.approx(np.linalg.norm(before))
    assert not np.allclose(after, before)


@needs_stubs
def test_turntable_steps_add_up_to_a_full_turn():
    v = make_viewer("Y")
    v.env = dict(v.env, enabled=False)
    start = np.array(v.cam.pos)
    for _ in range(12):
        v.turntable_step(30.0, follow_light=False)
    assert np.allclose(v.cam.pos, start, atol=1e-6)


@needs_stubs
def test_turntable_step_turns_the_sun_with_the_camera_only_when_asked():
    v = make_viewer("Y")
    v.env = dict(v.env, enabled=True, sun_az=10.0, yaw=0.0)
    v._pano = object()
    v.turntable_step(25.0, follow_light=True)
    assert v.env["sun_az"] == pytest.approx(35.0) and v.env["yaw"] == pytest.approx(25.0)
    v.turntable_step(25.0, follow_light=False)
    assert v.env["sun_az"] == pytest.approx(35.0)


@needs_stubs
def test_turntable_light_angles_wrap_into_minus_180_to_180():
    v = make_viewer("Y")
    v.env = dict(v.env, enabled=True, sun_az=170.0, yaw=170.0)
    v._pano = object()
    v.turntable_step(30.0, follow_light=True)
    assert v.env["sun_az"] == pytest.approx(-160.0) and v.env["yaw"] == pytest.approx(-160.0)


# ---------- lighting presets -------------------------------------------------------------------------------------
@needs_stubs
def test_every_builtin_preset_has_the_settings_the_viewer_needs():
    from environment import ENV_BUILTIN_PRESETS, ENV_DEFAULTS
    assert ENV_BUILTIN_PRESETS
    for name, ov in ENV_BUILTIN_PRESETS.items():
        assert set(ov) <= set(ENV_DEFAULTS) | {"pano_proc", "keep_sun"}, name
        if ov.get("keep_sun"):
            assert {"sun_az", "sun_el", "sun_int"} <= set(ov), name


@needs_stubs
def test_a_preset_with_keep_sun_keeps_its_own_sun_after_the_panorama_fit():
    from environment import ENV_BUILTIN_PRESETS
    ov = ENV_BUILTIN_PRESETS["Photo Studio"]
    v = make_viewer("Y")
    v.load_panorama = lambda name: v.env.update(sun_az=99.0, sun_el=80.0, sun_int=2.0)   # the fit puts the sun elsewhere
    v.apply_builtin_preset("Photo Studio")
    assert (v.env["sun_az"], v.env["sun_el"], v.env["sun_int"]) == (ov["sun_az"], ov["sun_el"], ov["sun_int"])


@needs_stubs
def test_a_preset_without_keep_sun_leaves_the_fitted_sun():
    from environment import ENV_BUILTIN_PRESETS
    name = next(n for n, o in ENV_BUILTIN_PRESETS.items() if o.get("pano_proc") and not o.get("keep_sun"))
    v = make_viewer("Y")
    v.load_panorama = lambda n: v.env.update(sun_az=99.0, sun_el=80.0, sun_int=2.0)
    v.apply_builtin_preset(name)
    assert (v.env["sun_az"], v.env["sun_el"], v.env["sun_int"]) == (99.0, 80.0, 2.0)


@needs_stubs
def test_an_unknown_preset_changes_nothing():
    v = make_viewer("Y")
    before = dict(v.env)
    v.apply_builtin_preset("No such preset")
    assert v.env == before


@needs_stubs
def test_cycling_presets_wraps_around():
    from environment import ENV_BUILTIN_PRESETS
    names = list(ENV_BUILTIN_PRESETS)
    v = make_viewer("Y")
    seen = []
    v.apply_builtin_preset = seen.append
    v._preset_idx = len(names) - 1
    v.cycle_lighting_preset()
    assert seen == [names[0]]


@needs_stubs
def test_a_preset_keeps_the_users_ambient_occlusion_choice():
    v = make_viewer("Y")
    v.env = dict(v.env, fake_ao=False, ao_strength=0.9)
    v.load_panorama = lambda n: None
    v.apply_builtin_preset("Studio Soft")
    assert v.env["fake_ao"] is False and v.env["ao_strength"] == pytest.approx(0.9)


# ---------- what a new model makes the viewer forget ------------------------------------------------------------
@needs_stubs
def test_clear_scene_forgets_the_previous_models_analysis_and_settings():
    v = make_viewer("Y")
    v._uv_saved, v._uv_data, v._uv_ready = {"a": 1}, [object()], True
    v.uv_tests, v.uv_heat = {"overlap"}, "stretch"
    v.mesh_tests, v._mesh_data = {"holes"}, {"x": 1}
    v._uv_tex_cache = {"k": object()}
    v._measure_result = {"d": 1.0}
    v._bake_task = object()
    v.actors = [MagicMock(), MagicMock()]
    gone = list(v.actors)
    v.clear_scene()
    assert v._uv_saved == {} and v._uv_data == [] and v._uv_ready is False
    assert v.uv_tests == set() and v.uv_heat == "off"
    assert v.mesh_tests == set() and v._mesh_data is None
    assert v._uv_tex_cache == {} and v._measure_result is None and v._bake_task is None
    assert v.actors == []
    for a in gone:
        v.renderer.RemoveActor.assert_any_call(a)


@needs_stubs
def test_clear_scene_forgets_the_lod_levels():
    v = make_viewer("Y")
    v._lod_sets, v._lod_info, v._lod_level, v.lod_status = {50: []}, {50: {}}, 50, "Done"
    token = v._lod_token
    v.clear_scene()
    assert v._lod_sets is None and v._lod_info == {} and v._lod_level == 0 and v.lod_status == ""
    assert v._lod_token == token + 1                   # a result that arrives late is ignored


@needs_stubs
def test_a_lod_result_for_an_old_model_is_ignored():
    v = make_viewer("Y")
    v._lod_token = 5
    v._lod_done(4, {50: []})
    assert v._lod_sets is None
    v._lod_failed(4, "boom")
    assert v.lod_status == ""


@needs_stubs
def test_a_cancelled_lod_task_is_marked_cancelled_by_clear_scene():
    v = make_viewer("Y")
    v._lod_task = MagicMock()
    task = v._lod_task
    v.clear_scene()
    assert task.cancelled is True and v._lod_task is None


@needs_stubs
def test_show_model_forgets_bookmarks_and_takes_the_models_up_axis():
    v = make_viewer("Y")
    v._bookmarks = {"a": 1}
    v.show_model([MagicMock()], "m", "")
    assert v._bookmarks == {} and v.up_axis == "Y" and len(v.actors) == 1


# ---------- limits that protect the viewer ----------------------------------------------------------------------
@needs_stubs
def test_set_lod_ignores_levels_that_have_not_been_made():
    v = make_viewer("Y")
    v.actors = [MagicMock()]
    v._lod_sets = None
    v.set_lod(50)
    assert v._lod_level == 0


@needs_stubs
def test_lod_generate_without_a_model_does_nothing():
    v = make_viewer("Y")
    v.actors = []
    v.lod_generate()
    assert v._lod_task is None


@needs_stubs
def test_clear_scene_also_forgets_whether_uv_seams_were_ignored():
    v = make_viewer("Y")
    v._lod_ignore_uv = True
    v.clear_scene()
    assert v._lod_ignore_uv is False


# ---------- shading modes and views -----------------------------------------------------------------------------
def _model(v):
    v.actors = [MagicMock()]
    for name in ("_ao_detach", "_sync_env_lights", "_apply_edges", "_sync_mode_actions", "_split_sync", "_env_code_all",
                 "_reset_camera"):
        setattr(v, name, MagicMock(return_value=False))
    v.matcap_btn = MagicMock()
    v.message = MagicMock()
    return v


@needs_stubs
def test_set_mode_without_a_model_does_nothing():
    v = make_viewer("Y")
    v.actors = []
    v.mode = "surface"
    v.set_mode("wire")
    assert v.mode == "surface"


@needs_stubs
def test_pressing_a_mode_twice_goes_back_to_shaded():
    v = _model(make_viewer("Y"))
    v.mode = "surface"
    v.set_mode("wire")
    assert v.mode == "wire"
    v.set_mode("wire")
    assert v.mode == "surface"
    v.set_mode("points")
    v.set_mode("points")
    assert v.mode == "surface"


@needs_stubs
def test_wire_and_points_set_the_actors_representation():
    v = _model(make_viewer("Y"))
    prop = v.actors[0].GetProperty.return_value
    v.mode = "surface"
    v.set_mode("wire")
    prop.SetRepresentationToWireframe.assert_called()
    v.set_mode("points")
    prop.SetRepresentationToPoints.assert_called()
    v.set_mode("surface")
    prop.SetRepresentationToSurface.assert_called()


@needs_stubs
def test_matcap_falls_back_to_shaded_when_the_shader_cannot_be_installed():
    v = _model(make_viewer("Y"))
    v.mode = "surface"
    v._clear_replacements = MagicMock()
    v._install_matcap = MagicMock(side_effect=RuntimeError("no per-actor shaders"))
    v.set_mode("matcap")
    assert v.mode == "surface"
    v._clear_replacements.assert_called()


@needs_stubs
def test_a_view_shader_that_cannot_be_installed_falls_back_to_shaded():
    from viewer_helpers import VIEW_SHADERS
    mode = next(iter(VIEW_SHADERS))
    v = _model(make_viewer("Y"))
    v.mode = "surface"
    v._clear_replacements = MagicMock()
    v._install_view_shader = MagicMock(side_effect=RuntimeError("rejected"))
    v.set_mode(mode)
    assert v.mode == "surface"


@needs_stubs
def test_front_view_looks_along_minus_z_for_y_up_and_plus_y_for_z_up():
    for up, expect in (("Y", np.array([0.0, 0.0, 1.0])), ("Z", np.array([0.0, -1.0, 0.0]))):
        v = _model(make_viewer(up, FakeCamera(pos=(5.0, 5.0, 5.0))))
        v.set_view("front")
        d = np.array(v.cam.pos) - np.array(v.cam.fp)
        assert np.allclose(d / np.linalg.norm(d), expect, atol=1e-9), up


@needs_stubs
def test_top_view_looks_down_the_up_axis_with_the_front_at_the_bottom_of_the_picture():
    v = _model(make_viewer("Y", FakeCamera(pos=(5.0, 5.0, 5.0))))
    v.set_view("top")
    d = np.array(v.cam.pos) - np.array(v.cam.fp)
    assert np.allclose(d / np.linalg.norm(d), [0.0, 1.0, 0.0], atol=1e-9)
    assert np.allclose(v.cam.vu, [0.0, 0.0, -1.0])


@needs_stubs
def test_iso_view_sits_above_the_model_in_front_and_to_the_right():
    v = _model(make_viewer("Y", FakeCamera(pos=(5.0, 5.0, 5.0))))
    v.set_view("iso")
    x, y, z = np.array(v.cam.pos) - np.array(v.cam.fp)
    assert x > 0 and y > 0 and z > 0 and x == pytest.approx(z) == pytest.approx(y)


@needs_stubs
def test_an_unknown_view_name_means_front():
    v = _model(make_viewer("Y", FakeCamera(pos=(5.0, 5.0, 5.0))))
    v.set_view("nonsense")
    d = np.array(v.cam.pos) - np.array(v.cam.fp)
    assert np.allclose(d / np.linalg.norm(d), [0.0, 0.0, 1.0], atol=1e-9)


# ---------- clicking the axes gizmo (snaps to a standard view, like its number key) --------------------------------
# The geometry -- projecting each candidate view direction through the gizmo's own little renderer and finding the
# nearest one to the click -- needs a real vtkOrientationMarkerWidget/vtkRenderer and was checked by hand against
# real VTK (both up axes, several camera angles, all six arms resolved correctly). These cover the guard clauses,
# which a stand-in Viewer can exercise safely.
@needs_stubs
def test_gizmo_pick_is_none_with_the_gizmo_hidden():
    v = _model(make_viewer("Y"))
    v.axes_on = False
    v._axes_widget = MagicMock()
    assert v._gizmo_pick(10, 10) is None


@needs_stubs
def test_gizmo_pick_is_none_without_a_model():
    v = make_viewer("Y")                 # no actors loaded
    v.axes_on = True
    v._axes_widget = MagicMock()
    assert v._gizmo_pick(10, 10) is None


@needs_stubs
def test_gizmo_pick_is_none_when_the_widget_was_never_built():
    v = _model(make_viewer("Y"))
    v.axes_on = True
    v._axes_widget = None
    assert v._gizmo_pick(10, 10) is None


# ---------- emissive glow -----------------------------------------------------------------------------------------
def _with_emissive(v, has=True):
    v.actors = [MagicMock(), MagicMock()]
    v._has_emissive = lambda: has
    v.message = MagicMock()
    v._emissive_refresh = MagicMock()
    return v


@needs_stubs
def test_the_glow_is_only_added_in_the_shaded_look():
    v = _with_emissive(make_viewer("Y"))
    v.emissive_on, v.emissive_strength, v._emis_broken = True, 2.0, False
    for mode, k in (("surface", 2.0), ("wire", 0.0), ("points", 0.0), ("matcap", 0.0), ("albedo", 0.0), ("normals", 0.0)):
        v._emissive_flags(mode)
        assert all(a._emis_k == k and a._emis_only is False for a in v.actors), mode


@needs_stubs
def test_the_emissive_view_shows_the_map_alone():
    v = _with_emissive(make_viewer("Y"))
    v.emissive_on, v._emis_broken = True, False
    v._emissive_flags("emissive")
    assert all(a._emis_only is True and a._emis_k == 0.0 for a in v.actors)


@needs_stubs
def test_switching_the_glow_off_removes_it():
    v = _with_emissive(make_viewer("Y"))
    v.emissive_on, v._emis_broken = False, False
    v._emissive_flags("surface")
    assert all(a._emis_k == 0.0 for a in v.actors)


@needs_stubs
def test_a_rejected_emissive_shader_leaves_the_glow_out_everywhere():
    v = _with_emissive(make_viewer("Y"))
    v.emissive_on, v._emis_broken = True, True
    for mode in ("surface", "emissive"):
        v._emissive_flags(mode)
        assert all(a._emis_k == 0.0 and a._emis_only is False for a in v.actors)


@needs_stubs
def test_the_emissive_view_is_refused_for_a_model_without_a_map():
    v = _with_emissive(make_viewer("Y"), has=False)
    v.set_mode = MagicMock()
    v.set_view_channel("emissive")
    v.set_mode.assert_not_called()
    v.message.emit.assert_called()


@needs_stubs
def test_the_view_cycle_skips_the_emissive_stop_without_a_map():
    v = _with_emissive(make_viewer("Y"), has=False)
    v.set_mode = MagicMock()
    v.mode = "normals"
    v.cycle_view_channel()
    assert v.set_mode.call_args[0][0] == "surface"
    v2 = _with_emissive(make_viewer("Y"), has=True)
    v2.set_mode = MagicMock()
    v2.mode = "normals"
    v2.cycle_view_channel()
    assert v2.set_mode.call_args[0][0] == "emissive"


@needs_stubs
def test_set_emissive_and_strength_are_remembered():
    v = _with_emissive(make_viewer("Y"))
    v.settings = MagicMock()
    v.set_emissive(False)
    assert v.emissive_on is False
    v.settings.setValue.assert_any_call("emissive_on", "false")
    v.set_emissive_strength(4.0)
    assert v.emissive_strength == 4.0
    v.settings.setValue.assert_any_call("emissive_strength", 4.0)


@needs_stubs
def test_emissive_is_a_view_channel_with_a_shader():
    from panels import VIEW_CHANNELS
    from viewer_helpers import EMISSIVE_STRENGTHS, VIEW_SHADERS
    assert "emissive" in dict(VIEW_CHANNELS) and "emissive" in VIEW_SHADERS
    assert ("Normal", 1.0) in EMISSIVE_STRENGTHS


# ---------- vertex colours on textured parts ----------------------------------------------------------------------
def _with_vcol(v, flags):
    v.actors = []
    for f in flags:
        a = MagicMock()
        a._vcol = f
        v.actors.append(a)
    v.message = MagicMock()
    v.settings = MagicMock()
    v.rw = MagicMock()
    return v


@needs_stubs
def test_vertex_colours_follow_the_switch_only_on_parts_that_have_them():
    v = _with_vcol(make_viewer("Y"), [True, False])
    v.set_vertex_tint(True)
    v.actors[0].GetMapper().SetScalarVisibility.assert_called_with(True)
    v.actors[1].GetMapper().SetScalarVisibility.assert_not_called()
    v.set_vertex_tint(False)
    v.actors[0].GetMapper().SetScalarVisibility.assert_called_with(False)


@needs_stubs
def test_the_vertex_colour_switch_says_so_when_no_part_has_any():
    v = _with_vcol(make_viewer("Y"), [False, False])
    v.set_vertex_tint(True)
    assert "no vertex colours" in v.message.emit.call_args[0][0]


# ---------- ambient occlusion map ---------------------------------------------------------------------------------------
def _ao_actor(has_map=True, has_uv=True, k=0.7):
    a = MagicMock()
    a.GetProperty().GetTexture.side_effect = lambda n: object() if (has_map and n == "aoTex") else None
    a._ao_k = k
    return a


@needs_stubs
def test_the_occlusion_map_needs_the_switch_a_map_and_texture_coordinates(monkeypatch):
    import viewer_environment
    v = make_viewer("Y")
    v._env_view_locked, v._aomap_broken, v.ao_map_on = False, False, True
    pd = MagicMock()
    monkeypatch.setattr(viewer_environment, "_mapper_data", lambda m: pd)
    assert v._ao_map_of(_ao_actor()) == 0.7
    assert v._ao_map_of(_ao_actor(has_map=False)) == 0.0
    v.ao_map_on = False
    assert v._ao_map_of(_ao_actor()) == 0.0
    v.ao_map_on, v._aomap_broken = True, True
    assert v._ao_map_of(_ao_actor()) == 0.0
    v._aomap_broken = False
    pd.GetPointData().GetTCoords.return_value = None
    assert v._ao_map_of(_ao_actor()) == 0.0


@needs_stubs
def test_the_occlusion_switch_says_so_when_there_is_no_map():
    v = make_viewer("Y")
    v.actors, v.message, v.settings, v._env_refresh = [_ao_actor(has_map=False)], MagicMock(), MagicMock(), MagicMock()
    v.set_ao_map(True)
    assert "no ambient occlusion map" in v.message.emit.call_args[0][0]
    v._env_refresh.assert_called_once()


# ---------- UV panel: repeating the texture across the layout ------------------------------------------------------
def test_the_uv_tile_cells_cover_the_range_the_layout_reaches():
    from viewer_widgets import uv_tile_cells
    assert uv_tile_cells((0.0, 0.0), (1.0, 1.0)) == [(0, 0)]
    assert uv_tile_cells((0.0, 0.0), (2.4, 1.0)) == [(0, 0), (1, 0), (2, 0)]
    assert uv_tile_cells((-0.5, 0.0), (1.0, 2.0)) == [(-1, 0), (0, 0), (-1, 1), (0, 1)]
    assert len(uv_tile_cells((-8.0, -8.0), (30.0, 30.0))) == 256            # capped: 16 x 16


@needs_stubs
def test_the_uv_tile_switch_is_remembered_and_reaches_the_view():
    v = make_viewer("Y")
    v.settings = MagicMock()
    v.uv_view = MagicMock()
    v.set_uv_tile(True)
    assert v.uv_tile_on is True
    v.settings.setValue.assert_called_with("uv_tile", "true")
    v.uv_view.set_tiling.assert_called_with(True)


# ---------- part wireframe (Q) and click-to-choose --------------------------------------------------------------
def _wire_viewer(n=3):
    v = make_viewer("Y")
    v.rw = MagicMock()
    v.message = MagicMock()
    v.uv_changed = MagicMock()
    v._uv_update_layout = MagicMock()
    v.actors = [MagicMock() for _ in range(n)]
    for a in v.actors:
        a.GetVisibility.return_value = True
        a.GetUserMatrix.return_value = None
    return v


@needs_stubs
def test_q_with_no_model_only_says_so():
    v = _wire_viewer(0)
    v.actors = []
    v.toggle_part_wire()
    assert v.part_wire_on is False
    v.message.emit.assert_called_with("Open a model first")


@needs_stubs
def test_the_part_wireframe_needs_a_chosen_part_and_follows_the_part_box():
    v = _wire_viewer()
    v._pwire_update = MagicMock()
    v.toggle_part_wire()
    assert v.part_wire_on is False                                    # not in the UV tab: Q does nothing
    assert "UV tab" in v.message.emit.call_args[0][0]
    v.uv_tab_active = True
    v.toggle_part_wire()
    assert v.part_wire_on is True
    assert "choose a part" in v.message.emit.call_args[0][0]          # nothing chosen yet: tells the user how
    v._pwire_update.reset_mock()
    v.set_uv_part(1)
    assert v.uv_part == 1
    v._pwire_update.assert_called_once()                              # choosing a part redraws the overlay
    v.toggle_part_wire()
    assert v.part_wire_on is False


@needs_stubs
def test_clicking_a_part_chooses_it_and_a_miss_changes_nothing():
    v = _wire_viewer()
    v._pwire_update = MagicMock()
    v._pick_part = MagicMock(return_value=2)
    v.click_choose_part(10.0, 20.0)
    assert v.uv_part == 2
    v._pick_part = MagicMock(return_value=-1)
    v.click_choose_part(10.0, 20.0)
    assert v.uv_part == 2                                             # a click on empty space keeps the choice


@needs_stubs
def test_the_parts_list_selection_drives_the_wireframe_and_beats_the_uv_part():
    v = _wire_viewer(4)
    v._pwire_update = MagicMock()
    v.highlight_parts([2, 0, 9])                                     # sorted, out-of-range dropped
    assert v.sel_parts == [0, 2]
    v._pwire_update.assert_called_once()
    assert v._pwire_indices() == [0, 2]
    v.part_wire_on, v.uv_part = True, 3
    assert v._pwire_indices() == [0, 2]                              # the Parts selection wins while there is one
    v.highlight_parts([])
    assert v._pwire_indices() == [3]                                 # then the UV tab's part with Q on
    v.part_wire_on = False
    assert v._pwire_indices() == []


@needs_stubs
def test_hidden_parts_are_not_drawn():
    v = _wire_viewer(3)
    v.sel_parts = [0, 1]
    v.actors[1].GetVisibility.return_value = False
    assert v._pwire_indices() == [0]


@needs_stubs
def test_a_click_selects_in_the_parts_list_while_that_tab_shows():
    v = _wire_viewer(3)
    v.part_picked = MagicMock()
    v._pick_part = MagicMock(return_value=1)
    v.parts_pick_on = True
    v.click_choose_part(5.0, 5.0, add=True)
    v.part_picked.emit.assert_called_once_with(1, True)
    assert v.uv_part == -1                                           # the UV part is left alone
    v._pick_part = MagicMock(return_value=-1)
    v.part_picked.reset_mock()
    v.click_choose_part(5.0, 5.0)
    v.part_picked.emit.assert_not_called()                           # a miss selects nothing


# ---------- dragging the placed measure points ------------------------------------------------------------------
def test_the_nearest_marker_must_be_within_the_radius():
    from viewer_measure import nearest_marker
    pts = [(100.0, 100.0), (110.0, 100.0), (300.0, 40.0)]
    assert nearest_marker(pts, 108.0, 100.0) == 1                   # the closer of two overlapping markers
    assert nearest_marker(pts, 100.0, 113.0) == -1                  # 13 px away: miss
    assert nearest_marker(pts, 296.0, 43.0) == 2
    assert nearest_marker([], 1.0, 1.0) == -1


class _NoMods:
    def __and__(self, _other):
        return 0                                                     # no modifier key held (the Qt flags are stubs here)


class _Ev:
    def __init__(self, x, y, button=None, buttons=False, mods=None):
        self._p, self._b, self._bs, self._m = (x, y), button, buttons, mods or _NoMods()
    def position(self):
        return MagicMock(x=lambda: self._p[0], y=lambda: self._p[1])
    def button(self):
        return self._b
    def buttons(self):
        return self._bs
    def modifiers(self):
        return self._m


@needs_stubs
def test_dragging_a_placed_point_moves_it_and_keeps_the_others():
    from PySide6.QtCore import QEvent, Qt
    v = make_viewer("Y")
    v.vtk_widget = MagicMock()
    v.measure_changed = MagicMock()
    v._measure_rebuild = MagicMock()
    v._meas_pts = [np.array([0.0, 0, 0]), np.array([1.0, 0, 0]), np.array([1.0, 1, 0])]
    v._marker_display = MagicMock(return_value=[(10.0, 10.0), (50.0, 10.0), (50.0, 60.0)])
    v._surface_point = MagicMock(return_value=np.array([2.0, 2, 2]))
    # grabbing a marker is used up by the drag (no new point, no orbit)
    assert v._measure_mouse(_Ev(51.0, 12.0, Qt.LeftButton), QEvent.MouseButtonPress) is True
    assert v._meas_drag == 1
    assert v._measure_mouse(_Ev(70.0, 30.0, buttons=True), QEvent.MouseMove) is True
    assert np.allclose(v._meas_pts[1], [2, 2, 2])
    assert np.allclose(v._meas_pts[0], [0, 0, 0]) and np.allclose(v._meas_pts[2], [1, 1, 0])
    v._surface_point = MagicMock(return_value=None)                  # cursor off the model: the point stays put
    v._measure_mouse(_Ev(500.0, 500.0, buttons=True), QEvent.MouseMove)
    assert np.allclose(v._meas_pts[1], [2, 2, 2])
    assert v._measure_mouse(_Ev(500.0, 500.0, Qt.LeftButton), QEvent.MouseButtonRelease) is True
    assert v._meas_drag is None


@needs_stubs
def test_a_press_away_from_the_markers_is_left_to_the_normal_click_and_orbit():
    from PySide6.QtCore import QEvent, Qt
    v = make_viewer("Y")
    v.vtk_widget = MagicMock()
    v._meas_pts = [np.array([0.0, 0, 0])]
    v._marker_display = MagicMock(return_value=[(10.0, 10.0)])
    assert v._measure_mouse(_Ev(200.0, 200.0, Qt.LeftButton), QEvent.MouseButtonPress) is False
    assert v._meas_drag is None


@needs_stubs
def test_events_without_a_position_are_ignored_by_the_marker_drag():
    from PySide6.QtCore import QEvent
    v = make_viewer("Y")
    v.vtk_widget = MagicMock()
    v._meas_pts = [np.array([0.0, 0, 0])]
    ev = MagicMock(spec=[])                                          # no position(): like QInputMethodQueryEvent
    assert v._measure_mouse(ev, QEvent.InputMethodQuery) is False


@needs_stubs
def test_the_measure_overlay_is_a_second_layer_sharing_the_camera_and_is_made_once():
    v = make_viewer("Y")
    v.rw = MagicMock()
    v.rw.GetNumberOfLayers.return_value = 1
    v._ann_ren = None
    r = v._annotation_renderer()
    r.SetLayer.assert_called_with(1)
    r.SetInteractive.assert_called_with(False)                       # the mouse still reaches the model's renderer
    r.SetActiveCamera.assert_called_with(v.renderer.GetActiveCamera())
    v.rw.SetNumberOfLayers.assert_called_with(2)
    assert v._annotation_renderer() is r
    v.rw.AddRenderer.assert_called_once()


@needs_stubs
def test_ctrl_click_in_the_uv_tab_builds_a_selection_and_none_left_means_all_parts():
    v = _wire_viewer(4)
    v._pwire_update = MagicMock()
    v._pick_part = MagicMock(return_value=1)
    v.click_choose_part(5.0, 5.0)                                    # plain click: just that part
    assert v.uv_parts == [1] and v.uv_part == 1
    v._pick_part = MagicMock(return_value=3)
    v.click_choose_part(5.0, 5.0, add=True)                          # Ctrl+click adds
    assert v.uv_parts == [1, 3] and v.uv_part == -1
    v._pick_part = MagicMock(return_value=1)
    v.click_choose_part(5.0, 5.0, add=True)                          # Ctrl+click on a chosen part takes it out
    assert v.uv_parts == [3]
    v._pick_part = MagicMock(return_value=3)
    v.click_choose_part(5.0, 5.0, add=True)                          # the last one out: back to all parts
    assert v.uv_parts == []
    v._pick_part = MagicMock(return_value=-1)
    v.click_choose_part(5.0, 5.0, add=True)                          # a miss changes nothing
    assert v.uv_parts == []


@needs_stubs
def test_several_uv_parts_all_get_the_wireframe_and_the_selected_entry_is_inert():
    v = _wire_viewer(4)
    v._pwire_update = MagicMock()
    v.part_wire_on = True
    v.toggle_uv_part(0)
    v.toggle_uv_part(2)
    assert v._pwire_indices() == [0, 2]
    v.set_uv_part(4)                                                 # the Part box's "N selected parts" entry
    assert v.uv_parts == [0, 2]
    v.set_uv_part(-1)
    assert v.uv_parts == [] and v.uv_part == -1


def test_the_tight_uv_fit_covers_only_the_chosen_parts_with_a_margin():
    from viewer_widgets import uv_tight_bounds
    a = np.array([[0.2, 0.3], [0.4, 0.5]])
    b = np.array([[0.6, 0.1], [0.7, 0.2]])
    lo, hi = uv_tight_bounds([a, b])
    assert lo[0] < 0.2 and hi[0] > 0.7 and lo[1] < 0.1 and hi[1] > 0.5       # everything inside
    assert lo[0] > 0.1 and hi[1] < 0.6                                       # but not the whole 0..1 tile
    lo, hi = uv_tight_bounds([np.array([[2.3, 3.1], [2.9, 3.4]])])           # a tiled part far outside 0..1
    assert lo[0] > 2.0 and hi[0] < 3.2


def test_the_tight_uv_fit_copes_with_empty_flat_and_wild_parts():
    from viewer_widgets import uv_tight_bounds
    assert uv_tight_bounds([]) is None
    assert uv_tight_bounds([None, np.zeros((0, 2))]) is None
    lo, hi = uv_tight_bounds([np.array([[0.5, 0.5], [0.5, 0.5]])])           # a single point
    assert (hi - lo).min() >= 0.02                                           # still a usable span
    lo, hi = uv_tight_bounds([np.array([[-500.0, 0.0], [900.0, 1.0]])])
    assert lo[0] >= -9 and hi[0] <= 9                                        # clipped like the rest of the view


# ---------- size drawn on the model, and snapping ---------------------------------------------------------------
def test_the_size_labels_give_each_extent_in_the_display_unit_from_the_lowest_corner():
    from viewer_measure import dim_labels
    out = dim_labels((1.0, 2.0, 3.0), (3.0, 2.5, 4.0), 10.0, "cm")
    assert [o[0] for o in out] == ["X", "Y", "Z"]
    assert out[0][1] == "X 20.000 cm" and out[1][1] == "Y 5.000 cm" and out[2][1] == "Z 10.000 cm"      # the same number format as the readouts
    assert np.allclose(out[0][2], [1, 2, 3]) and np.allclose(out[0][3], [3, 2, 3])      # along X from the lowest corner
    assert np.allclose(out[2][3], [1, 2, 4])
    assert len({o[4] for o in out}) == 3                                                # one colour per axis


def test_a_flat_model_has_no_line_for_the_axis_it_has_no_size_in():
    from viewer_measure import dim_labels
    out = dim_labels((0, 0, 0), (2.0, 0.0, 1.0), 1.0, "m")
    assert [o[0] for o in out] == ["X", "Z"]


@needs_stubs
def test_the_size_overlay_is_drawn_on_the_overlay_layer_and_removed_when_switched_off():
    v = make_viewer("Y")
    v.rw = MagicMock()
    v.vtk_widget = MagicMock()
    v.settings = MagicMock()
    v.measure_changed = MagicMock()
    a = MagicMock()
    a.GetVisibility.return_value = True
    a.GetBounds.return_value = (0.0, 2.0, 0.0, 1.0, 0.0, 3.0)
    v.actors = [a]
    v._ann_ren = MagicMock()
    v.show_dims = False
    v._dim_props = []
    v.unit_src = v.unit_disp = "m"
    v.set_show_dims(True)
    assert v.show_dims is True and v._dim_props                                          # lines (and labels) were made
    assert v._ann_ren.AddActor.call_count == len(v._dim_props)
    n = len(v._dim_props)
    v.set_show_dims(False)
    assert v._dim_props == [] and v._ann_ren.RemoveViewProp.call_count == n


@needs_stubs
def test_snapping_is_a_remembered_switch():
    v = make_viewer("Y")
    v.settings = MagicMock()
    v.set_measure_snap(False)
    assert v.measure_snap is False
    v.settings.setValue.assert_called_with("measure_snap", "false")


# ---------- time readout while UVs are generated ----------------------------------------------------------------
def test_durations_read_like_a_person_would_say_them():
    from viewer_uvgen import fmt_duration
    assert fmt_duration(0.4) == "0 s" and fmt_duration(45) == "45 s"
    assert fmt_duration(200) == "3 min 20 s" and fmt_duration(3900) == "1 h 05 min"


def test_the_estimate_grows_faster_than_the_triangle_count_once_runs_show_it():
    from viewer_uvgen import uvgen_estimate, uvgen_fit
    assert uvgen_fit([], 1.3) is None and uvgen_estimate(1000, None) is None and uvgen_estimate(0, (1.0, 1.0)) is None
    # one run: the assumed exponent carries the estimate to other sizes (ten times the triangles take far more than ten times as long)
    one = uvgen_fit([(10000, 20.0)], 1.3)
    assert uvgen_estimate(10000, one) == pytest.approx(20.0)
    assert uvgen_estimate(100000, one) == pytest.approx(20.0 * 10 ** 1.3, rel=1e-6)
    # runs of different sizes: the exponent is fitted. These follow seconds = 0.0004 * triangles ** 1.5
    runs = [(t, 0.0004 * t ** 1.5) for t in (5000, 20000, 80000)]
    c, p = uvgen_fit(runs, 1.1)
    assert p == pytest.approx(1.5, abs=1e-6)
    assert uvgen_estimate(200000, (c, p)) == pytest.approx(0.0004 * 200000 ** 1.5, rel=1e-4)
    # runs of about the same size say nothing about the exponent: the assumed one is kept
    assert uvgen_fit([(10000, 20.0), (11000, 23.0)], 1.3)[1] == 1.3
    # a wild fit is held to a sensible range
    assert uvgen_fit([(1000, 1.0), (100000, 100000.0)], 1.3)[1] == 2.5
    assert uvgen_fit([(1000, 100.0), (100000, 1.0)], 1.3)[1] == 1.0


def test_the_remembered_runs_survive_a_round_trip_and_bad_text():
    from viewer_uvgen import uvgen_runs_add, uvgen_runs_load
    import json
    runs = uvgen_runs_add([], 1000, 5.0)
    assert uvgen_runs_load(json.dumps(runs)) == [(1000.0, 5.0)]
    assert uvgen_runs_add(runs, 0, 5.0) == runs and uvgen_runs_add(runs, 100, 0.0) == runs
    assert len(uvgen_runs_add([(i + 1, 1.0) for i in range(8)], 99, 2.0)) == 8      # only the newest eight are kept
    assert uvgen_runs_load("not json") == [] and uvgen_runs_load(None) == []


def test_the_bar_never_claims_to_be_done():
    from viewer_uvgen import uvgen_fraction
    assert uvgen_fraction(50, None) is None
    assert uvgen_fraction(50, 200) == pytest.approx(0.25)
    assert uvgen_fraction(500, 200) == 0.99                          # running over: stays just short of full


@needs_stubs
def test_the_note_says_how_long_a_run_has_taken_and_what_is_left():
    import time
    v = make_viewer("Y")
    v._uvgen_task = object()
    v.uvgen_status = "Generating UVs …"
    v._uvgen_learns = True
    v._uvgen_t0 = time.monotonic() - 30
    v._uvgen_expected = None
    assert "30 s so far" in v.uvgen_note() and "first run teaches" in v.uvgen_note()
    v._uvgen_expected = 120.0
    assert "to go" in v.uvgen_note() and v.uvgen_timing()[2] == pytest.approx(0.25, abs=0.02)
    v._uvgen_expected = 10.0
    assert "longer than" in v.uvgen_note()
    v._uvgen_task = None                                             # not running: just the stored status
    assert v.uvgen_note() == "Generating UVs …"


def _metrics(dens, stretch=1.0, area=1.0, n=4):
    return {"dens": np.full(n, float(dens)), "stretch": np.full(n, float(stretch)),
            "area3": np.full(n, float(area)), "valid": np.ones(n, bool)}


def test_texture_need_follows_density_and_stretch():
    from analysis import uv_texture_need
    # 0.01 UV units per model unit: a 1024 map gives 10.24 px per unit
    r = uv_texture_need([_metrics(0.01)], 10.0)
    assert r["typical"] == pytest.approx(1000.0) and r["typical_px"] == 1024 and r["worst_px"] == 1024
    assert r["ideal_px"] == 1024
    # doubling the target doubles the map side; 4x the stretch halves the weaker direction (so doubles the side too)
    assert uv_texture_need([_metrics(0.01)], 20.0)["typical"] == pytest.approx(2000.0)
    s = uv_texture_need([_metrics(0.01, stretch=4.0)], 10.0)
    assert s["typical"] == pytest.approx(2000.0) and s["ideal"] == pytest.approx(1000.0) and s["typical_px"] == 2048
    # the weaker-direction density a map would deliver
    assert r["weak_typ"] == pytest.approx(0.01)
    # coverage = UV area share: dens^2 * area summed
    assert uv_texture_need([_metrics(0.5, area=1.0, n=2)], 1.0)["coverage"] == pytest.approx(0.5)


def test_texture_need_worst_case_and_unusable_triangles():
    from analysis import uv_texture_need
    m = {"dens": np.array([0.01] * 8 + [0.001] * 2), "stretch": np.ones(10), "area3": np.ones(10), "valid": np.ones(10, bool)}
    r = uv_texture_need([m], 10.0)
    assert r["typical_px"] == 1024 and r["worst_px"] == 16384         # the sparse 20% needs ten times the side (10,000 px)
    bad = {"dens": np.zeros(4), "stretch": np.full(4, 1000.0), "area3": np.ones(4), "valid": np.zeros(4, bool)}
    assert uv_texture_need([bad], 10.0) is None and uv_texture_need([], 10.0) is None and uv_texture_need([m], 0) is None
    mixed = uv_texture_need([_metrics(0.01), bad], 10.0)
    assert mixed["valid_share"] == pytest.approx(0.5)


def test_pow2_and_the_readout_text():
    from analysis import next_pow2
    from panels import uv_need_text
    assert [next_pow2(x) for x in (1, 17, 1024, 1025, 3000)] == [16, 32, 1024, 2048, 4096]
    assert uv_need_text(None) == ""
    t = uv_need_text({"target": 10.0, "typical_px": 2048, "worst_px": 4096, "ideal_px": 1024, "coverage": 0.5,
                      "valid_share": 1.0, "current_px": 2048, "current_typ": 9.5, "current_low": 2.0})
    assert "2048 × 2048" in t and "4096 × 4096" in t and "2× the size" in t and "50%" in t and "9.5 px per cm" in t


@needs_stubs
def test_viewer_estimate_uses_units_and_the_existing_map():
    v = make_viewer("Y")
    v.unit_src, v.uv_target = "m", 10.0                                  # 10 px per cm = 1000 px per metre
    v._uv_ready, v.uv_parts = True, []
    v._uv_data = [{"m": _metrics(0.001)}, None]                         # 0.001 UV per metre: 1000 px per metre needs a 1,000,000... per unit
    tex = MagicMock()
    tex.GetInput.return_value.GetDimensions.return_value = (2048, 2048, 1)
    v.actors = [MagicMock(), MagicMock()]
    v.actors[0].GetTexture.return_value = tex
    r = v.uv_texture_estimate()
    assert r["typical"] == pytest.approx(1000.0 / 0.001)
    assert r["current_px"] == 2048 and r["current_typ"] == pytest.approx(0.001 * 2048 / 100.0)   # px per cm
    v._uv_ready = False
    assert v.uv_texture_estimate() is None
    v.set_uv_target(0.0)
    assert v.uv_target == 0.1


def test_view_density_from_the_camera():
    from analysis import nearest_depth, view_pixels_per_cm
    # 90 degree view: the visible height equals twice the distance. 1 m away = 200 cm tall, so 1080 px / 200 cm
    assert view_pixels_per_cm(1080, 1.0, 90.0, 100.0) == pytest.approx(5.4)
    assert view_pixels_per_cm(1080, 1.0, 90.0, 100.0, sharpness=2.0) == pytest.approx(10.8)
    assert view_pixels_per_cm(2160, 1.0, 90.0, 100.0) == pytest.approx(10.8)               # 4K needs twice the 1080p figure
    assert view_pixels_per_cm(1080, 2.0, 90.0, 100.0) == pytest.approx(2.7)                # twice as far, half as much
    assert view_pixels_per_cm(1080, 5.0, 90.0, 100.0, ortho_scale=0.5) == pytest.approx(10.8)   # parallel: distance is ignored
    assert view_pixels_per_cm(1080, 0.0, 60.0, 100.0) == 0.0 and view_pixels_per_cm(0, 1.0, 60.0, 100.0) == 0.0
    box = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (4, 6)]
    assert nearest_depth(box, (0, 0, 0), (0, 0, 1)) == 4.0
    assert nearest_depth(box, (0, 0, 0), (0, 0, -1)) == 0.0                                # all behind the camera


@needs_stubs
def test_target_from_view_sets_the_target_and_reports_problems():
    v = make_viewer("Y")
    v.unit_src, v._uv_ready, v.uv_parts = "m", True, []
    v._uv_data = [{"m": _metrics(0.01)}]
    act = MagicMock()
    act.GetVisibility.return_value = True
    act.GetBounds.return_value = (-1, 1, -1, 1, 1, 3)                  # nearest face 1 m ahead
    v.actors = [act]
    cam = MagicMock()
    cam.GetPosition.return_value, cam.GetFocalPoint.return_value = (0, 0, 0), (0, 0, 5)
    cam.GetViewAngle.return_value, cam.GetParallelProjection.return_value = 90.0, False
    v.renderer.GetActiveCamera.return_value = cam
    text = v.target_from_view(1080, 1.0)
    assert v.uv_target == pytest.approx(5.4) and "5.4 px per cm" in text and "1080" in text
    cam.GetPosition.return_value = (0, 0, 10)                          # now the camera is behind everything
    cam.GetFocalPoint.return_value = (0, 0, 20)
    assert "behind" in v.target_from_view(1080, 1.0)
    act.GetVisibility.return_value = False
    assert "no visible part" in v.target_from_view(1080, 1.0)


@needs_stubs
def test_real_xatlas_progress_replaces_the_time_guess():
    import time
    import uvgen
    v = make_viewer("Y")
    v._uvgen_task = object()
    v.uvgen_status = "Generating UVs …"
    v._uvgen_t0 = time.monotonic() - 30
    v._uvgen_expected = 600.0                                        # the guess says 5% done
    try:
        uvgen.PROGRESS.update(stage="Computing charts", frac=0.5)      # xatlas says half way after 30 s
        el, exp, frac = v.uvgen_timing()
        assert frac == pytest.approx(0.5) and exp == pytest.approx(60.0, abs=1.0)
        note = v.uvgen_note()
        assert "computing charts" in note and "30 s so far" in note and "from xatlas's progress" in note
        uvgen.PROGRESS.update(frac=0.02)                             # too early to trust: back to the guess
        assert v.uvgen_timing()[1] == 600.0 and "rough guess" in v.uvgen_note()
    finally:
        uvgen.reset_progress()


# ---------- the UV view: edges once, and only what is on screen --------------------------------------------------
def test_unique_edges_equals_the_pairwise_unique_and_handles_nothing():
    from viewer_widgets import unique_edges
    rng = np.random.default_rng(3)
    tris = rng.integers(0, 40, (500, 3))
    tris = tris[(tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])]
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e.sort(1)
    assert np.array_equal(unique_edges(tris), np.unique(e, axis=0))
    assert unique_edges(np.empty((0, 3), np.int64)).shape == (0, 2)


def test_segments_and_triangles_in_view_drop_what_is_off_screen():
    from viewer_widgets import segments_in_view, triangles_in_view
    uv = np.array([[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [5.0, 5.0], [5.1, 5.0], [5.1, 5.1]])
    tris = np.array([[0, 1, 2], [3, 4, 5]])
    edges = np.array([[0, 1], [1, 2], [3, 4]])
    seg = segments_in_view(uv, edges, 100.0, 0.0, 100.0, 200.0, 100.0)       # a 200 x 100 view, v up from y = 100
    assert len(seg) == 2 and np.allclose(seg[0], [10.0, 90.0, 20.0, 90.0])
    assert triangles_in_view(uv, tris, np.array([0, 1]), 100.0, 0.0, 100.0, 200.0, 100.0).tolist() == [True, False]
    assert len(segments_in_view(uv, np.empty((0, 2), np.int64), 1, 0, 0, 10, 10)) == 0
    assert len(triangles_in_view(uv, tris, np.array([], int), 1, 0, 0, 10, 10)) == 0


@needs_stubs
def test_the_uv_edge_list_is_kept_with_the_part_data():
    v = make_viewer("Y")
    v._uv_data = [{"tris": np.array([[0, 1, 2], [2, 1, 3]])}]
    first = v._uv_edges(0)
    assert len(first) == 5 and v._uv_edges(0) is first


def test_every_qt_name_the_uv_view_module_uses_is_imported():
    """A missing import only shows when the widget first runs (the stubbed tests never draw), so check the names directly."""
    import ast
    import os
    import re
    src = open(os.path.join(os.path.dirname(__file__), "..", "viewer_widgets.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    imported = {(a.asname or a.name).split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    defined = {n.name for n in ast.walk(tree) if isinstance(n, (ast.ClassDef, ast.FunctionDef))}
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and re.match(r"Q[A-Z]", n.id)}
    assert not (used - imported - defined)


@needs_stubs
def test_switching_the_heatmap_off_removes_the_test_grid_from_a_part_that_had_no_texture():
    v = make_viewer("Y")
    actor, mapper, pd = MagicMock(), MagicMock(), MagicMock()
    v._uv_saved = {1: {"actor": actor, "m": mapper, "pd": pd, "old": None, "vis": True, "smode": 0, "cmode": 0,
                       "tex": None, "light": True, "interp": 1, "ptex": {}}}
    v._uv_restore_heatmap()
    actor.SetTexture.assert_called_once_with(None)
    assert v._uv_saved == {}
