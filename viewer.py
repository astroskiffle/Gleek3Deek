"""The 3D viewer widget: scene, camera, lighting and shading modes, measurements, analyses, export.

The Viewer class is assembled from themed mixins (viewer_*.py) so that each file can be read and changed on its own:
the menus and buttons (viewer_hud), shading and transparency (viewer_shading), compare panes (viewer_compare, viewer_split),
camera (viewer_camera), lighting (viewer_environment, viewer_ao), scene helpers (viewer_scene), UVs (viewer_uv, viewer_uvgen),
measurements (viewer_measure), LOD and mesh checks (viewer_analysis), control maps (viewer_maps) and screenshots (viewer_capture).
This file keeps the signals, construction, loading a model, the event filter, the model info panel and export. It must not
import main.py. The application name and the About-box wording live in app_info.py.
"""

from __future__ import annotations

import vtkmodules.vtkRenderingOpenGL2  # noqa: F401  (registers GL backend)
import vtkmodules.vtkInteractionStyle  # noqa: F401  (registers styles)
import vtkmodules.vtkRenderingFreeType  # noqa: F401  (text for the axes gizmo)
import copy
import json
import math
import os
from PySide6.QtCore import QEvent, Qt, QThreadPool, QTimer, Signal
from settings_isolation import app_settings
from PySide6.QtWidgets import (QDialog, QFileDialog, QFrame, QHBoxLayout, QMessageBox, QSplitter, QToolButton,
    QVBoxLayout, QWidget)
from analysis import (collect_model_info, export_default_name, EXPORT_FORMATS, snapshot_export_parts, UNITS,
    UV_HEAT_DEFAULTS)
from environment import clean_env, ENV_DEFAULTS
from exporters import snapshot_export_scene
from gallery import _setting_int, ORIENT, TURN
from turn import apply_to_actors
from matcap import custom_matcap_parts, preset_to_spec
from panels import ExportDialog, InfoPanel
from pathlib import Path
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleTrackballCamera
from vtkmodules.vtkRenderingCore import vtkRenderer
from settings_util import setting_float as _setting_float
from viewer_helpers import ORBIT_SPEEDS
from viewer_widgets import ExportTask, Overlay, SeparateExportTask, UVLayoutView
from app_info import ABOUT, APP_NAME  # noqa: F401  (re-exported: main.py and others import them from here)
from viewer_hud import HudMixin
from viewer_defmat import DefaultMaterialMixin
from viewer_shading import ShadingMixin
from viewer_aa import AAMixin, valid_msaa
from viewer_perf import PerfMixin
from viewer_explode import ExplodeMixin
from viewer_sharp import SharpMixin
from viewer_bloom import BloomMixin
from viewer_compare import CompareMixin
from viewer_split import SplitMixin
from viewer_camera import CameraMixin
from viewer_environment import EnvironmentMixin
from viewer_ao import AoMixin
from viewer_scene import SceneMixin
from viewer_uv import UvMixin
from viewer_uvgen import UvGenMixin
from viewer_measure import MeasureMixin
from viewer_pins import PinsMixin
from viewer_pathtrace import PathTraceMixin
from viewer_analysis import AnalysisMixin
from viewer_maps import MapsMixin
from viewer_capture import CaptureMixin
from viewer_gltfanim import GltfAnimationMixin
from settings_util import setting_bool


# The stand-ins that the tests use when Qt is not installed are not classes, so the mixins cannot be combined with them.
_QtBase = QWidget if isinstance(QWidget, type) else object


class Viewer(HudMixin, DefaultMaterialMixin, ShadingMixin, AAMixin, PerfMixin, ExplodeMixin, SharpMixin, BloomMixin, CompareMixin, SplitMixin, CameraMixin, EnvironmentMixin, AoMixin, SceneMixin, UvMixin, UvGenMixin, MeasureMixin, PinsMixin, PathTraceMixin, AnalysisMixin, MapsMixin, CaptureMixin, GltfAnimationMixin, _QtBase):
    closed = Signal()

    step = Signal(int)                    # -1 previous model, +1 next model

    message = Signal(str)                 # short status text for the main window

    orientation_changed = Signal(str)     # path whose up-axis changed

    about_requested = Signal()            # open the About dialog

    panel_requested = Signal(str)         # show/raise a docked panel: environment, matcap, scene, materials

    uv_changed = Signal()                 # UV analysis or UV view settings changed

    part_picked = Signal(int, bool)        # a part was clicked in the 3D view (index, add to selection)
    uvgen_tick = Signal()                 # once a second while UVs are being generated (the time readout)
    mesh_changed = Signal()               # mesh analysis or mesh test selection changed

    analysis_progress = Signal(str, str)  # ("uv" | "mesh", text) while an analysis runs in the background

    notes_changed = Signal(str)           # the notes of this model file changed (for the gallery badge)
    pin_placed = Signal(dict)             # a pin was placed on the model (see viewer_pins)
    pin_clicked = Signal(str)             # a pin was clicked in the view: the note id
    pin_mode_changed = Signal(bool)
    pins_visibility_changed = Signal(bool)
    measure_changed = Signal()            # measurement results, units, points or section changed

    lod_changed = Signal()                # LOD generation progress, results or shown level changed

    animation_context_changed = Signal()  # a model opened, or the path-traced view or the explode direction changed (the Animation tab follows)

    compare_requested = Signal()          # start or stop the side-by-side compare

    def __init__(self, lean: bool = False):
        super().__init__()
        self._lean = lean                          # the second pane of a compare: only step and close buttons
        self._followed = None                      # what follow() last copied
        self.settings = app_settings()
        self.mode = "surface"
        self.actors: list = []
        self.matcap_idx = 0
        self._editor = None
        self.info_on = setting_bool(self.settings, "info_on", True)
        self._export_task = None
        try:                                      # environment settings from the last session
            self.env = clean_env(json.loads(str(self.settings.value("environment", ""))))
        except Exception:
            self.env = copy.deepcopy(ENV_DEFAULTS)
        self._env_panel = None
        self._env_code = ""
        self._env_view_locked = False
        self._env_lights = None
        self._env_lights_added = False
        self._pano, self._pano_path, self._sky_key = None, "", None
        self._sky_prefilt, self._sky_prefilt_key = None, None    # the slow part of reprojecting the sky, cached per (pano, size)
        self._sky_tex = self._skybox = self._sky_img = None
        self._refl_tex, self._refl_for, self._refl_broken = None, None, False   # PBR panorama reflections
        self._mr_broken = False                                                 # per-pixel metallic-roughness maps
        self._sky_added = False
        self._blob = self._blob_src = None
        self._blob_added = False
        self._floor = self._floor_src = self._floor_tex = None      # the ground floor disc
        self._floor_added, self._floor_key = False, None
        self._thumb, self._thumb_key = None, None                   # cached Environment-panel preview
        self._bg_from_env = False
        self._light_drag = None
        self._preset_idx = -1
        self.fov = float(_setting_int(self.settings, "fov", 30))
        self.grid_on = setting_bool(self.settings, "grid_on", False)
        self.edges_on = setting_bool(self.settings, "edges_on", False)
        self.shot_scale = _setting_int(self.settings, "shot_scale", 2)
        self.shot_transparent = setting_bool(self.settings, "shot_transparent", False)
        self.shot_aspect = str(self.settings.value("shot_aspect", "view") or "view")      # the shape a screenshot is cut to ("view" = the whole viewport)
        self.shot_dim = setting_bool(self.settings, "shot_dim", True)                      # dim what the outline leaves out (a guide only)
        self.shot_long = _setting_int(self.settings, "shot_long", 0)                       # long side in pixels; 0 = as drawn
        self.shot_spp = _setting_int(self.settings, "shot_spp", 0)                         # path-traced samples; 0 = automatic
        self._shot_listeners = []
        self._grid = self._grid_src = None
        self._grid_added = False
        self._bookmarks = {}
        self._scene_panel = None
        self.turntable = setting_bool(self.settings, "turntable", True)
        self._tt_drag = None
        self.split_on = False                      # MatCap | normal shading comparison
        self.split_style = "vertical"
        self.split_pos = 0.5
        self.split_swap = False
        self._split_drag = False
        self._split_props = None
        self._split_cursor = False
        self._split_timer = QTimer(self)
        self._split_timer.setSingleShot(True)
        self._split_timer.timeout.connect(self._split_rebake)
        self._split_resize_timer = QTimer(self)
        self._split_resize_timer.setSingleShot(True)
        self._split_resize_timer.timeout.connect(self._split_after_resize)
        self._materials_panel = None
        keys = [k for k, _l, _f in UNITS]
        u = str(self.settings.value("measure_src", "m"))
        self.unit_src = u if u in keys else "m"
        u = str(self.settings.value("measure_disp", self.unit_src))
        self.unit_disp = u if u in keys else self.unit_src
        try:
            self.density = max(0.0, float(self.settings.value("measure_density", 0.0) or 0.0))      # g/cm3 for the mass; 0 = not set
        except (TypeError, ValueError):
            self.density = 0.0
        self._measure_result = None                # last "Calculate" result, in model units
        self._lod_sets = None                      # {level %: [polydata or None per part]} once generated
        self._lod_orig_counts = (0, 0)
        self._lod_info: dict = {}
        self._lod_level = 0                        # 0 = original geometry
        self._lod_task = None
        self._lod_token = 0
        self._lod_ignore_uv = False                # whether the current _lod_sets were built ignoring UV seams
        self.lod_status = ""
        self.measure_on = False                    # click-to-measure mode
        self._meas_pts: list = []                  # picked world points (A, B, C)
        self._meas_props: list = []
        self._meas_press = None
        self._meas_drag = None                     # index of the placed point being dragged
        self._meas_hover = False
        self.measure_snap = setting_bool(self.settings, "measure_snap", True)   # clicks snap to a nearby corner
        self.show_dims = setting_bool(self.settings, "show_dims", False)      # X, Y, Z size drawn on the model
        self._dim_props: list = []
        self._ann_ren = None                       # overlay renderer for the measure markers (made when first needed)
        self.section_on = False
        self.section_axis = 2
        self.section_pos = 0.5
        self.section_flip = False
        self._sec_plane = None
        self._sec_items: list = []                 # (actor, transform, cut actor)
        self.uv_on = False                         # UV layout shown beside the 3D view
        self.uv_tests: set = set()                 # active UV diagnostics (keys of UV_TESTS)
        self.mesh_tests: set = set()               # active mesh diagnostics (keys of MESH_TESTS)
        self._mesh_data = None                     # per-part mesh analysis; None until asked for
        self._mesh_task, self._mesh_token, self.mesh_status = None, 0, ""     # background integrity analysis
        self._uv_task, self._uv_token, self.uv_status = None, 0, ""           # background UV analysis
        self._uvgen_task, self._uvgen_token, self.uvgen_status = None, 0, ""   # background UV generation
        self._uvgen_t0, self._uvgen_tris, self._uvgen_expected, self._uvgen_learns = None, 0, None, False   # its timing
        self._uvgen_mode = "parts"
        self._uvgen_timer = QTimer(self)
        self._uvgen_timer.timeout.connect(self._uvgen_tick)
        self._bake_task = None                     # background colour baking
        self._bake_groups: list = []              # actor indices behind each baked picture
        self._atlas_id, self._uvgen_shared = 0, False   # parts whose generated UVs share one layout
        self._ao_cav, self._ao_task, self._ao_token, self._ao_on = None, None, 0, False   # Fake AO
        self.uv_parts: list = []                   # parts chosen in the UV tab (empty = all parts)
        self.part_wire_on = False                  # wireframe overlay of the part chosen in the UV tab (Q)
        self._pwire = []                           # overlay actors
        self.sel_parts: list = []                  # parts selected in the Parts list (shown as wireframe)
        self.explode = 0.0                         # exploded view, 0 (together) to 1 (fully apart)
        self._sharp_init()
        self.uv_tab_active = False                 # the UV tab is showing: Q (part wireframe) works only there
        self.parts_pick_on = False                 # the Parts tab is showing: a click on the model selects in its list
        self._pwire_press = None
        self.uv_backdrop_on = True
        self.uv_tile_on = setting_bool(self.settings, "uv_tile", False)   # texture repeated across the layout
        self.uv_heat = "off"                       # off | density | stretch
        self.uv_th = dict(UV_HEAT_DEFAULTS)
        self.uv_grid_n = 8                         # test grid: squares across one UV tile
        self.uv_grid_equal = False                 # test grid: equal physical size on every part instead of equal UV size
        self._uv_grid_tex = {}
        try:
            self.uv_target = max(0.1, float(self.settings.value("uv_target_ppcm", 10.0) or 10.0))   # texture size estimate: px per cm
        except (TypeError, ValueError):
            self.uv_target = 10.0
        self._uv_ref = 0.0                         # reference texel density (area-weighted median)
        self._uv_data: list = []
        self._uv_ready = False                     # UV analysis runs only on request
        self._uv_saved: dict = {}
        self._uv_tex_cache: dict = {}
        self._outline = self._outline_src = None
        self._outline_added = False
        try:                                      # last custom MatCap from the previous session
            self.custom = preset_to_spec(json.loads(str(self.settings.value("custom_matcap", ""))))
            self._custom_parts = custom_matcap_parts(self.custom)
        except Exception:
            self.custom, self._custom_parts = None, ("", "", None)
        self.path = ""
        self.up_axis = "Y"
        self.turn = (1, 0, 0, 0, 1, 0, 0, 0, 1)      # the file's remembered quarter-turns (turn.py)
        self.bg_idx = _setting_int(self.settings, "bg_idx", 0)
        self.axes_on = setting_bool(self.settings, "axes_on", True)
        self.transparent = setting_bool(self.settings, "transparency_on", True)
        self.emissive_on = setting_bool(self.settings, "emissive_on", True)
        self.emissive_strength = _setting_float(self.settings, "emissive_strength", 1.0)
        self.msaa = self.msaa_running = valid_msaa(self.settings.value("msaa", 4))      # MSAA is fixed when the window is made
        self.fxaa_on = setting_bool(self.settings, "fxaa_on", True)
        self.line_smooth_on = setting_bool(self.settings, "line_smooth_on", True)
        self.bloom_on = setting_bool(self.settings, "bloom_on", False)
        self.bloom_strength = _setting_float(self.settings, "bloom_strength", 1.5)
        self.bloom_size = _setting_float(self.settings, "bloom_size", 0.04)
        self.vertex_tint = setting_bool(self.settings, "vertex_tint", False)
        self.glass_edge = setting_bool(self.settings, "glass_edge", True)      # Fresnel rim on transparent parts
        self._glass_broken = False
        self.matcap_tint = setting_bool(self.settings, "matcap_tint", False)   # MatCap multiplied by the colour map
        self.ao_map_on = setting_bool(self.settings, "ao_map_on", True)
        self._aomap_broken = False                                                  # the GPU rejected the occlusion-map shader
        self._emis_broken = False                 # set when the GPU rejects the emissive shader: the glow is then left out
        self.orbit_speed_idx = min(_setting_int(self.settings, "orbit_speed", 1), len(ORBIT_SPEEDS) - 1)
        self._dragging = False
        self._pins_init()
        self._pt_init()
        self._axes_widget = None
        self._axes_actor = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        # The 3D view lives in a stage (with its HUD and messages) inside a splitter, so the UV layout
        # can sit beside it.
        self.view_split = QSplitter(Qt.Horizontal)
        self.view_split.setChildrenCollapsible(False)
        self.view_split.setHandleWidth(5)
        lay.addWidget(self.view_split)
        self.stage = QWidget()
        sl = QVBoxLayout(self.stage)
        sl.setContentsMargins(0, 0, 0, 0)
        self.stage.installEventFilter(self)
        self.vtk_widget = QVTKRenderWindowInteractor(self.stage)
        self.vtk_widget.installEventFilter(self)       # Shift + right-drag rotates the lighting
        sl.addWidget(self.vtk_widget)
        self.view_split.addWidget(self.stage)
        self.uv_view = UVLayoutView()
        self.uv_view.hide()
        self.view_split.addWidget(self.uv_view)
        self.view_split.setStretchFactor(0, 3)
        self.view_split.setStretchFactor(1, 2)

        self.renderer = vtkRenderer()
        self.rw = self.vtk_widget.GetRenderWindow()
        self.rw.AddRenderer(self.renderer)
        self.rw.SetMultiSamples(self.msaa_running)
        self.iren = self.rw.GetInteractor()
        # Trackball: LMB orbit, RMB zoom, MMB pan
        self.style = vtkInteractorStyleTrackballCamera()
        self.style.AddObserver("StartInteractionEvent", lambda *a: (setattr(self, "_dragging", True), self._aa_drag(True)))
        self.style.AddObserver("EndInteractionEvent", lambda *a: (setattr(self, "_dragging", False), self._aa_drag(False)))
        self.iren.SetInteractorStyle(self.style)
        self.iren.Initialize()
        self.renderer.GetActiveCamera().SetViewAngle(self.fov)

        self._aa_init()
        self._bloom_init()
        QTimer.singleShot(600, self.apply_shot_guide)      # a screenshot shape chosen in an earlier session shows its outline again
        QTimer.singleShot(3000, self._log_gpu_once)       # which graphics card this session uses, in the VTK log
        self._orbit_timer = QTimer(self)
        self._orbit_timer.timeout.connect(self._orbit_tick)

        # ----- floating HUD (native child so it sits above the GL surface)
        self.hud = QFrame(self.stage)
        self.hud.setAttribute(Qt.WA_NativeWindow, True)
        self.hud.setObjectName("hud")
        self._build_menu_actions()                  # listed in the main window's View, Look and Tools menus
        h = QHBoxLayout(self.hud)
        h.setContentsMargins(8, 4, 6, 4)
        h.setSpacing(4)
        h.addWidget(self._btn("‹", "Previous model (←)", lambda: self.step.emit(-1)))
        h.addWidget(self._btn("›", "Next model (→)", lambda: self.step.emit(1)))
        # checkable and kept in sync with self.mode by _sync_mode_actions, same as the View menu's own tick marks
        self.mode_btns = {}
        for key, text, tip, fn in (("wire", "Wire", "Wireframe (W)", lambda: self.set_mode("wire")),
                                   ("points", "Points", "Point cloud (P)", lambda: self.set_mode("points")),
                                   ("surface", "Shaded", "Shaded surface (S)", lambda: self.set_mode("surface")),
                                   ("matcap", "MatCap", "Cycle MatCaps (M)", lambda: self.cycle_matcap())):
            b = self._btn(text, tip, fn, checkable=True)
            b.setChecked(key == self.mode)        # _sync_mode_actions ran before this dict existed; set the
            self.mode_btns[key] = b                # initial state directly so it doesn't start out wrong
            if key == "matcap":
                self.matcap_btn = b
            h.addWidget(b)
        self.orbit_btn = self._btn("Orbit", "Auto-orbit (O)", None, checkable=True)
        self.orbit_btn.toggled.connect(self.set_orbit)
        h.addWidget(self.orbit_btn)
        h.addWidget(self._btn("Reset", "Reset camera (R)", self.reset_camera))
        x = self._btn("✕", "Close (Esc)", self.closed.emit)
        x.setObjectName("hudClose")
        h.addWidget(x)

        if lean:
            for b in self.hud.findChildren(QToolButton):
                if b.text() not in ("‹", "›", "✕"):
                    b.hide()
        self.info_panel = InfoPanel(self.stage)
        self.info_panel.hide()
        self.overlay = Overlay(self.stage)
        self.set_background(self.bg_idx, announce=False)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_hud()
        if self.overlay.isVisible():
            self.overlay.reposition()
        if self._split_visible():
            self._split_resize_timer.start(150)

    # ----- scene state ------------------------------------------------------
    def clear_scene(self):
        if getattr(self, "pt_on", False):
            self.set_pathtrace(False)
        self._lod_reset()
        self._measure_clear(render=False)
        self._pins_clear()
        self._dims_clear()
        self._section_clear()
        self._measure_result = None
        self._uv_stop()
        self._uvgen_stop()
        self._bake_task = None
        self._mesh_stop()
        self._uv_saved, self._uv_data = {}, []
        self._uv_ready = False
        self.uv_tests, self.uv_heat = set(), "off"   # settings belong to the previous model
        self._mesh_data = None
        self.mesh_tests = set()                    # tests belong to the previous model; run them again
        self._ao_stop()
        self._uv_tex_cache = {}
        for a in self.actors:
            self.renderer.RemoveActor(a)
        self.actors = []
        self._gltf_anim_live = False                  # the old model's importer/actors are gone with it
        self._gltf_anim_clip_index = None
        self.explode = 0.0
        self._explode_split_choice = "auto"          # the split-into-pieces box starts automatic for every model
        self._explode_cache = None
        self.overlay.hide()
        self._remove_shadow()
        self._remove_floor()
        self._remove_ground()
        self._remove_outline()
        self.sel_parts = []
        self._pwire_clear()
        self.sharp_forget()
        self._sharp_clear()
        self._sync_env_lights()
        if getattr(self, "info_panel", None) is not None:
            self.info_panel.hide()
        self._sync_axes()
        self._split_sync()
        self.rw.Render()

    def show_loading(self, name: str):
        self.clear_scene()
        self.overlay.show_text(f"Loading {name} …", error=False)

    def show_error(self, msg: str):
        self.overlay.show_text("⚠  Could not open asset\n\n" + msg, error=True)

    def show_model(self, actors: list, name: str, path: str = "", reload: bool = False):
        """reload=True re-shows the same file's freshly re-read geometry in place (it changed on disk -- see
        MainWindow's file-watcher) rather than opening it as if for the first time: the current camera, shading
        mode, bookmarks and floor offset are kept exactly as they were, instead of being reset to this model's
        defaults the way a fresh open resets them."""
        self.clear_scene()
        self._outline_auto = False
        if not reload and self.sharp_on():                 # every FRESH open starts without the outline: building it can
            self.settings.setValue("sharp_on", "false")    # take a long time on a dense model, so it is asked for each
            self.act_sharp.setChecked(False)                # time (toggled keeps the Scene panel's tick box in step).
            self.sync_sharp_ui()                            # A reload keeps it on if it was already on for this model.
        self.path = path
        if not reload:
            self.floor_offset = 0.0                        # the Environment panel's floor height offset belongs to one model
            if self._env_panel is not None:
                self._env_panel.set_floor_offset(0.0)
        self.up_axis = ORIENT.get(path) if path else "Y"
        self.act_upz.blockSignals(True)
        self.act_upz.setChecked(self.up_axis == "Z")
        self.act_upz.blockSignals(False)
        self.turn = TURN.get(path) if path else (1, 0, 0, 0, 1, 0, 0, 0, 1)
        if not getattr(actors[0] if actors else None, "_turned", False):
            apply_to_actors(actors, self.turn)                # the file's remembered turn (before the placement is noted)
            for a in actors:
                a._turned = True
        for a in actors:
            a.GetProperty().SetPointSize(2.5)
            try:
                a.GetMapper().StaticOn()                  # the geometry never changes after loading: no per-frame update check
            except Exception:
                pass
            self.renderer.AddActor(a)
        self.actors = actors
        self._cad_default_units(actors)
        self.apply_default_material(render=False)          # parts with no material of their own get the chosen default (aluminium for CAD)
        self._sync_transp_action(self.transparent)
        self._apply_transparency()
        self._apply_vertex_tint()
        if reload:
            self.set_mode(self.mode, force=True)    # reapply the mode already showing, to the freshly loaded actors
        else:
            self.set_mode("surface")
            self.set_view("front")
            self._bookmarks = {}                    # saved views belong to the previous model
        for a in actors:
            a._orig_um = self._user_matrix_list(a)  # so "Reset position" can undo moves
        self._apply_edges()
        self.sharp_update(render=False)
        self._env_refresh()
        self._sync_axes()
        self._place_hud()
        self._update_info()
        self.uv_parts = []
        self.uv_refresh()
        if self.section_on:
            self._section_apply()
        self._dims_rebuild(render=False)
        self.measure_changed.emit()
        if self._materials_panel is not None and self._materials_panel.isVisible():
            self._materials_panel.refresh()
        self.animation_context_changed.emit()

    # ----- Shift + right-drag: rotate the lighting (and the sky) around the model -----
    def eventFilter(self, obj, ev):
        if obj is self.stage:
            if ev.type() == QEvent.Resize and hasattr(self, "overlay"):
                self._place_hud()
                if getattr(self, "pt_on", False):
                    self._pt_place()
                if self.overlay.isVisible():
                    self.overlay.reposition()
                if self._split_visible():
                    self._split_resize_timer.start(150)
            return False
        if obj is not self.vtk_widget:
            return super().eventFilter(obj, ev)
        t = ev.type()
        if t in (QEvent.KeyPress, QEvent.KeyRelease):
            # Every key is handled by the app's own shortcuts. VTK's built-in letter keys (S = solid,
            # W = wireframe, P = pick, E/Q = exit, ...) must never reach the scene: they changed the
            # ground grid and could alter other props.
            return True
        # Clicking an arm of the axes gizmo (bottom-left corner) snaps to that standard view, the same
        # as pressing its number key. Takes priority over part-pick/pin clicks in that one small corner.
        if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton and self.axes_on and self.actors:
            dpr = self.vtk_widget.devicePixelRatioF()
            _w, h = self._view_px()
            name = self._gizmo_pick(ev.position().x() * dpr, h - ev.position().y() * dpr)
            if name is not None:
                self.set_view(name)
                return True
        if (self.part_wire_on or self.parts_pick_on) and not self.measure_on and self.actors and not self.split_on:
            # a click without a drag chooses the part under the cursor (drags still orbit, pan and zoom)
            if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                self._pwire_press = (ev.position().x(), ev.position().y())
            elif t == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton and self._pwire_press is not None:
                x0, y0 = self._pwire_press
                self._pwire_press = None
                if math.hypot(ev.position().x() - x0, ev.position().y() - y0) < 5.0:
                    self.click_choose_part(ev.position().x(), ev.position().y(),
                                           add=bool(ev.modifiers() & Qt.ControlModifier))
        if self.actors and not self.measure_on and not self.split_on:
            self._pin_mouse(ev, t)                         # place a pin, or choose the pin under the cursor
        if self.measure_on and self.actors:
            # a click without a drag picks a point; drags still orbit, pan and zoom as normal;
            # dragging a placed marker moves it
            if self._measure_mouse(ev, t):
                return True
            if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                self._meas_press = (ev.position().x(), ev.position().y())
            elif t == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton and self._meas_press is not None:
                x0, y0 = self._meas_press
                self._meas_press = None
                if math.hypot(ev.position().x() - x0, ev.position().y() - y0) < 5.0:
                    self._measure_pick(ev.position().x(), ev.position().y())
        if self.split_on and t in (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease,
                                   QEvent.MouseButtonDblClick) and self._split_visible():
            if self._split_event(ev, t):
                return True
        # Shift + right-drag: rotate the lighting
        if (t == QEvent.MouseButtonPress and ev.button() == Qt.RightButton
                and bool(ev.modifiers() & Qt.ShiftModifier) and self.env.get("enabled") and self.actors):
            self._light_drag = (ev.position().x(), self.env["sun_az"], self.env["yaw"])
            return True                                    # keep VTK from also starting a zoom
        if self._light_drag is not None:
            if t == QEvent.MouseMove:
                self._rotate_lighting(ev.position().x() - self._light_drag[0])
                return True
            if t == QEvent.MouseButtonRelease:
                self._finish_lighting_drag()
                return True
        # Plain left-drag with the horizon locked: turntable orbit instead of trackball
        if (self.turntable and self.actors and t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton
                and not bool(ev.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier))):
            self._tt_drag = (ev.position().x(), ev.position().y())
            self._dragging = True                          # pauses auto-orbit while you drag
            self._level_horizon()
            return True
        if self._tt_drag is not None:
            if t == QEvent.MouseMove:
                x, y = ev.position().x(), ev.position().y()
                self._turntable_rotate(x - self._tt_drag[0], y - self._tt_drag[1])
                self._tt_drag = (x, y)
                return True
            if t == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton:
                self._tt_drag = None
                self._dragging = False
                return True
        return super().eventFilter(obj, ev)

    # ----- model info panel -------------------------------------------------
    def _place_info(self):
        p = getattr(self, "info_panel", None)
        if p is not None:
            p.adjustSize()
            p.move(12, self.hud.y() + self.hud.height() + 10)
            p.raise_()

    def _update_info(self):
        p = getattr(self, "info_panel", None)
        if p is None:
            return
        if not (self.info_on and self.actors):
            p.hide()
            return
        try:
            p.set_info(collect_model_info(self.actors, self.path, self.up_axis))
        except Exception as e:
            self.message.emit(f"Could not read the model details: {e}")
            p.hide()
            return
        p.show()
        self._place_info()

    def toggle_info(self):
        self.act_info.toggle()

    def set_info_visible(self, on: bool):
        self.info_on = bool(on)
        self.settings.setValue("info_on", "true" if on else "false")
        self._update_info()

    # ----- export / convert --------------------------------------------------
    def _cad_default_units(self, actors):
        """A CAD file is in millimetres (OpenCASCADE converts to them), so unless the user has chosen units themselves, a CAD model
        is measured in mm and any other model in metres, as before."""
        if self.settings.value("measure_src") is not None:
            return                                                  # the user's own choice stands
        want = "mm" if actors and all(getattr(a, "_cad", False) for a in actors) else "m"
        if self.unit_src != want or self.unit_disp != want:
            self.unit_src = self.unit_disp = want
            self._measure_result = None

    def open_export_dialog(self, only=None):
        """Export dialog. `only`: part indices chosen in the Parts list (the dialog then starts on 'Selected parts')."""
        if not isinstance(only, (list, tuple, set, frozenset)):
            only = None                                     # a stray True/False from a menu signal means 'no choice made'
        if not self.actors:
            self.message.emit("Open a model first, then export it")
            return
        if self._export_task is not None:
            self.message.emit("An export is already running")
            return
        sel = sorted({i for i in (only if only is not None else self.sel_parts) if 0 <= i < len(self.actors)})
        shown = [a for a in self.actors if a.GetVisibility()]
        if not shown and not sel:
            self.message.emit("All parts are hidden, so there is nothing to export")
            return
        info = collect_model_info(shown or [self.actors[i] for i in sel], self.path, self.up_axis)
        dlg = ExportDialog(self.window(), info["name"], info["tris"],
                           _setting_int(self.settings, "export_fmt", 0),
                           setting_bool(self.settings, "export_simplify", False),
                           _setting_int(self.settings, "export_keep", 50),
                           setting_bool(self.settings, "export_mats", True),
                           selected=len(sel), only_selected=only is not None,
                           separate=setting_bool(self.settings, "export_separate", False),
                           origin=str(self.settings.value("export_origin", "keep")))
        if dlg.exec() != QDialog.Accepted:
            return
        idx, keep = dlg.values()
        want_mats = dlg.write_materials()
        separate, origin = dlg.separate(), dlg.origin_mode()
        chosen = set(sel) if dlg.only_selected() else None
        self.settings.setValue("export_mats", "true" if want_mats else "false")
        self.settings.setValue("export_fmt", idx)
        self.settings.setValue("export_separate", "true" if separate else "false")
        if separate:
            self.settings.setValue("export_origin", origin)
        else:
            self.settings.setValue("export_simplify", "true" if keep is not None else "false")
            if keep is not None:
                self.settings.setValue("export_keep", int(round(keep * 100)))
        label, ext, kind, binary = EXPORT_FORMATS[idx]
        start = str(self.settings.value("export_dir", "")) or os.path.dirname(self.path) or str(Path.home())
        if not os.path.isdir(start):
            start = str(Path.home())
        if separate:
            self._export_separately(start, kind, binary, ext, want_mats, chosen, origin)
            return
        fn, _ = QFileDialog.getSaveFileName(
            self.window(), "Export model",
            os.path.join(start, export_default_name(self.path, idx, keep is not None)),
            f"{label} (*{ext})")
        if not fn:
            return
        if not fn.lower().endswith(ext):
            fn += ext
        self.settings.setValue("export_dir", os.path.dirname(fn))
        parts = snapshot_export_parts(self.actors, only=chosen)
        if not parts:
            self.message.emit("There is no mesh data to export")
            return
        scene = None
        if kind in ("obj", "glb") and keep is None:         # full scene writer: objects, UVs, colours, materials
            try:
                scene = snapshot_export_scene(self.actors, only=chosen)
            except Exception as e:
                self.message.emit(f"Could not read the scene for export: {e}")
                return
        task = ExportTask(parts, fn, kind, binary, keep, scene, want_mats)
        task.signals.done.connect(self._export_done)
        task.signals.failed.connect(self._export_failed)
        self._export_task = task                  # keeps the task and its signals alive
        self.message.emit("Exporting…")
        QThreadPool.globalInstance().start(task)

    def _export_separately(self, start: str, kind: str, binary: bool, ext: str, want_mats: bool, chosen, origin: str):
        """Every part (or every selected part) to its own file in a folder: no simplifying, full-size textures."""
        folder = QFileDialog.getExistingDirectory(self.window(), "Save each part into this folder", start)
        if not folder:
            return
        self.settings.setValue("export_dir", folder)
        stem = Path(self.path).stem if self.path else "model"
        up = 2 if self.up_axis == "Z" else 1
        ex = float(getattr(self, "explode", 0.0) or 0.0)
        try:
            if ex > 0:
                self.set_explode(0.0, render=False)             # parts are saved where they belong, not where they were moved to
            try:
                scene = snapshot_export_scene(self.actors, only=chosen, origin=origin, up=up, full_textures=True) \
                    if kind in ("obj", "glb") else None
                mesh_idx = []
                mesh_parts = snapshot_export_parts(self.actors, only=chosen, origin=origin, up=up, indices_out=mesh_idx) \
                    if scene is None else None
            finally:
                if ex > 0:
                    self.set_explode(ex, render=True)
        except Exception as e:
            self.message.emit(f"Could not read the parts for export: {e}")
            return
        if scene is not None and not scene[0]:
            self.message.emit("There is no mesh data to export")
            return
        if mesh_parts is not None and not mesh_parts:
            self.message.emit("There is no mesh data to export")
            return
        from exporters import part_file_stems
        names = [p.get("name") for p in scene[0]] if scene is not None else \
            [getattr(self.actors[i], "_name", "") for i in mesh_idx]
        clash = [s + ext for s in part_file_stems(stem, names) if os.path.exists(os.path.join(folder, s + ext))]
        if clash:
            more = f" and {len(clash) - 3} more" if len(clash) > 3 else ""
            r = QMessageBox.question(self.window(), "Replace files?",
                                     f"{len(clash)} file{'s' if len(clash) != 1 else ''} in this folder would be replaced "
                                     f"({', '.join(clash[:3])}{more}). Replace them?",
                                     QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        task = SeparateExportTask(scene, mesh_parts, names, folder, stem, kind, binary, want_mats)
        task.signals.done.connect(self._export_done)
        task.signals.failed.connect(self._export_failed)
        task.signals.progress.connect(self.message.emit)
        self._export_task = task
        self.message.emit("Exporting parts…")
        QThreadPool.globalInstance().start(task)

    def _export_done(self, msg: str):
        self._export_task = None
        self.message.emit(msg)

    def _export_failed(self, msg: str):
        self._export_task = None
        self.message.emit("Export failed")
        QMessageBox.warning(self.window(), "Export / convert", f"The export did not finish.\n\n{msg}")

    def shutdown(self):
        if getattr(self, "_ai_panel", None) is not None:
            self._ai_panel.stop()                       # a running AI request must end before the window goes
        self._uv_stop()
        self._mesh_stop()
        self._orbit_timer.stop()
        self.sharp_forget()                             # no outline build may finish into a window that has gone
        self.vtk_widget.Finalize()
