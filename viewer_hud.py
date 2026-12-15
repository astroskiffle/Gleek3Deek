"""The viewer's on-screen buttons and its menus (View, Look, Tools) that the main window lists in its menu bar."""

from __future__ import annotations

from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu, QToolButton
from environment import ENV_BUILTIN_PRESETS
from viewer_helpers import AA_MSAA_LEVELS, BACKGROUNDS, BLOOM_SIZES, BLOOM_STRENGTHS, EMISSIVE_STRENGTHS, ORBIT_SPEEDS, VIEW_LABELS
from settings_util import setting_bool


class HudMixin:
    """Methods of Viewer: The viewer's on-screen buttons and its menus (View, Look, Tools) that the main window lists in its menu bar"""

    # ----- HUD construction -------------------------------------------------
    def _btn(self, text, tip, fn, checkable=False) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setCheckable(checkable)
        if fn is not None:
            b.clicked.connect(fn)
        return b

    def _build_menu_actions(self):
        """Create every viewer action and submenu once. The main window lists them in its View, Look and Tools menus
        (fill_view_menu, fill_look_menu, fill_tools_menu); the compare pane never lists them but still needs them to exist."""
        self.m_background = QMenu("Background\tB", self)
        for i, (name, _c1, _c2) in enumerate(BACKGROUNDS):
            self.m_background.addAction(name, lambda _=False, i=i: self.set_background(i))
        self.m_background.addSeparator()
        self.m_background.addAction("Custom colour…", lambda _=False: self.pick_background())

        self.act_axes = QAction("Axes gizmo\tA", self, checkable=True)
        self.act_axes.setChecked(self.axes_on)
        self.act_axes.toggled.connect(self.set_axes)
        self.act_ortho = QAction("Orthographic\tC", self, checkable=True)
        self.act_ortho.toggled.connect(self.set_ortho)
        self.act_upz = QAction("Z-up model\tU", self, checkable=True)
        self.act_upz.toggled.connect(lambda _=False: self.toggle_up_axis())
        self.m_turn = QMenu("Turn model", self)
        self.m_turn.setToolTip("For a model saved with another up axis: turn it a quarter-turn about X, Y or Z. Remembered per file; the file itself is not changed.")
        for ax in ("X", "Y", "Z"):
            self.m_turn.addAction(f"+90\u00b0 about {ax}", lambda _=False, ax=ax: self.turn_model(ax, 1))
            self.m_turn.addAction(f"\u221290\u00b0 about {ax}", lambda _=False, ax=ax: self.turn_model(ax, -1))
        self.m_turn.addSeparator()
        self.m_turn.addAction("Remove the turn", self.reset_turn)
        self.act_transp = QAction("Respect transparency\tT", self, checkable=True)
        self.act_transp.setChecked(self.transparent)
        self.act_transp.toggled.connect(self.set_transparency)
        self.act_emissive = QAction("Emissive glow", self, checkable=True)
        self.act_emissive.setChecked(self.emissive_on)
        self.act_emissive.setToolTip("Add the material's emissive map (lamps, screens, eyes) to the shaded look, unaffected by the lights")
        self.act_emissive.toggled.connect(self.set_emissive)
        self.act_bloom = QAction("Bloom (halo around the glow)", self, checkable=True)
        self.act_bloom.setChecked(self.bloom_on)
        self.act_bloom.setToolTip("A soft halo of light around emissive parts (lamps, screens, eyes). It appears when the view has been "
                                  "still for a moment and is hidden while you move the camera. Screenshots include it.")
        self.act_bloom.toggled.connect(self.set_bloom)
        self.m_bloom_strength = QMenu("Bloom strength", self)
        self.m_bloom_size = QMenu("Bloom size", self)
        for menu, table, cur, setter in ((self.m_bloom_strength, BLOOM_STRENGTHS, self.bloom_strength, self.set_bloom_strength),
                                         (self.m_bloom_size, BLOOM_SIZES, self.bloom_size, self.set_bloom_size)):
            grp = QActionGroup(menu)
            for name, k in table:
                ba = QAction(name, menu, checkable=True)
                ba.setChecked(abs(k - cur) < 1e-6)
                ba.triggered.connect(lambda _=False, k=k, setter=setter: setter(k))
                grp.addAction(ba)
                menu.addAction(ba)
        self.act_fxaa = QAction("Smooth edges (FXAA)", self, checkable=True)
        self.act_fxaa.setChecked(self.fxaa_on)
        self.act_fxaa.setToolTip("A smoothing pass over the finished picture. It catches jagged edges that the graphics card's own "
                                 "anti-aliasing misses (cut-out textures, highlights, thin lines). Screenshots include it.")
        self.act_fxaa.toggled.connect(self.set_fxaa)
        self.act_linesm = QAction("Smooth lines (wireframe, edges)", self, checkable=True)
        self.act_linesm.setChecked(self.line_smooth_on)
        self.act_linesm.toggled.connect(self.set_line_smooth)
        self.m_msaa = QMenu("Graphics-card anti-aliasing (MSAA)", self)
        self.m_msaa.setToolTip("Smooths the outlines of polygons while they are drawn. Fixed when the window is made: a change applies "
                               "the next time Gleek3Deek starts.")
        mgrp = QActionGroup(self.m_msaa)
        for name, k in AA_MSAA_LEVELS:
            ma = QAction(name, self.m_msaa, checkable=True)
            ma.setChecked(k == self.msaa)
            ma.triggered.connect(lambda _=False, k=k: self.set_msaa(k))
            mgrp.addAction(ma)
            self.m_msaa.addAction(ma)
        self.m_msaa.addSeparator()
        self.m_msaa_note = self.m_msaa.addAction("In use")
        self.m_msaa_note.setEnabled(False)
        self.act_perf = QAction("Performance check…", self)
        self.act_perf.setToolTip("Times the frames of the model on screen, with and without FXAA, ground and overlays, and with the model "
                                 "far away, and says whether geometry or per-pixel work limits the speed.")
        self.act_perf.triggered.connect(self.perf_check)
        self.act_gpupref = QAction("Use the high-performance graphics card…", self)
        self.act_gpupref.setToolTip("Windows laptops with two graphics cards: ask Windows to run this program on the faster one "
                                    "(the same setting as Settings > System > Display > Graphics).")
        self.act_gpupref.triggered.connect(self.gpu_prefer_high_performance)
        self.act_aatest = QAction("Test anti-aliasing…", self)
        self.act_aatest.triggered.connect(self.check_antialiasing)
        self.act_vtint = QAction("Vertex colours on textured parts", self, checkable=True)
        self.act_vtint.setChecked(self.vertex_tint)
        self.act_vtint.setToolTip("glTF multiplies a part's vertex colours into its colour map. Many models carry stray or baked "
                                  "vertex colours that make them look dark, so they are off by default.")
        self.act_vtint.toggled.connect(self.set_vertex_tint)
        self.act_pins = QAction("Show note pins", self, checkable=True)
        self.act_pins.setChecked(self.pins_visible)
        self.act_pins.setToolTip("The numbered pins from the Notes tab. Hiding them keeps the notes and their numbers.")
        self.act_pins.toggled.connect(self.set_pins_visible)
        self.act_pt = QAction("Path-traced view (NVIDIA RTX)\tF9", self, checkable=True)
        self.act_pt.setToolTip("Draws the model with a ray tracer on your NVIDIA RTX card: real reflections, soft light and glow. "
                               "Quick and rough while you move, refining when you stop. Needs the Mitsuba package (pip install mitsuba). "
                               "F9 or Esc leaves it.")
        self.act_pt.toggled.connect(self.set_pathtrace)
        self.act_glass = QAction("Edge glow on transparent surfaces", self, checkable=True)
        self.act_glass.setChecked(self.glass_edge)
        self.act_glass.setToolTip("A faint rim at the edges of glass and other see-through parts, so they can be seen. "
                                  "The middle stays clear. Applies while 'Respect transparency' is on.")
        self.act_glass.toggled.connect(self.set_glass_edge)
        self.act_mctint = QAction("Tint MatCaps with the colour map", self, checkable=True)
        self.act_mctint.setChecked(self.matcap_tint)
        self.act_mctint.setToolTip("Off (default): a MatCap shows the pure material, so shape and surface detail read clearly. "
                                   "On: the model's colour map is multiplied into the MatCap. Normal maps always apply.")
        self.act_mctint.toggled.connect(self.set_matcap_tint)
        self.act_aomap = QAction("Ambient occlusion map", self, checkable=True)
        self.act_aomap.setChecked(self.ao_map_on)
        self.act_aomap.setToolTip("Darken the ambient light of the environment where the material's occlusion map says so "
                                  "(creases, crevices). The sun, the glow and reflections are not affected.")
        self.act_aomap.toggled.connect(self.set_ao_map)
        self.m_emissive = QMenu("Emissive strength", self)
        egroup = QActionGroup(self.m_emissive)
        for name, k in EMISSIVE_STRENGTHS:
            ea = QAction(name, self.m_emissive, checkable=True)
            ea.setChecked(abs(k - self.emissive_strength) < 1e-6)
            ea.triggered.connect(lambda _=False, k=k: self.set_emissive_strength(k))
            egroup.addAction(ea)
            self.m_emissive.addAction(ea)

        self.m_views = QMenu("Standard views", self)
        for key, label in VIEW_LABELS:
            self.m_views.addAction(label, lambda _=False, k=key: self.set_view(k))

        self.m_speed = QMenu("Orbit speed", self)
        group = QActionGroup(self.m_speed)
        for i, (name, _dps) in enumerate(ORBIT_SPEEDS):
            a = QAction(name, self.m_speed, checkable=True)
            a.setChecked(i == self.orbit_speed_idx)
            a.triggered.connect(lambda _=False, i=i: self.set_orbit_speed(i))
            group.addAction(a)
            self.m_speed.addAction(a)

        self.act_env = QAction("Environment (sky, light, shadow)\tL", self, checkable=True)
        self.act_env.setChecked(bool(self.env["enabled"]))
        self.act_env.toggled.connect(self.set_environment_enabled)
        self.m_presets = QMenu("Lighting preset\tCtrl+L", self)
        for preset_name in ENV_BUILTIN_PRESETS:
            self.m_presets.addAction(preset_name, lambda _=False, n=preset_name: self.apply_builtin_preset(n))
        self.act_grid = QAction("Ground grid\tG", self, checkable=True)
        self.act_grid.setChecked(self.grid_on)
        self.act_grid.toggled.connect(self.set_grid)
        self.act_edges = QAction("Edges over shaded\tShift+W", self, checkable=True)
        self.act_edges.setChecked(self.edges_on)
        self.act_edges.toggled.connect(self.set_edges)
        self.act_sharp = QAction("Sharp edges (outline)", self, checkable=True)
        self.act_sharp.setToolTip("Draw the creases and open borders of the model as a line; the angle and colour are in the Scene panel.")
        self.act_sharp.setChecked(self.sharp_on())
        self.act_sharp.toggled.connect(self.set_sharp)
        self.act_turntable = QAction("Lock horizon (turntable)\tH", self, checkable=True)
        self.act_turntable.setChecked(self.turntable)
        self.act_turntable.toggled.connect(self.set_turntable)
        self.act_uv = QAction("UV layout beside the model\tShift+U", self, checkable=True)
        self.act_uv.toggled.connect(self.set_uv_view)
        self.act_split = QAction("Split compare: MatCap | normal\tD", self, checkable=True)
        self.act_split.toggled.connect(self.set_split)
        self.m_split_style = sm = QMenu("Split style\tShift+D", self)
        self._split_style_acts = {}
        grp = QActionGroup(sm)
        for key, label in (("vertical", "Vertical (left | right)"), ("horizontal", "Horizontal (top / bottom)"),
                           ("diagonal", "Diagonal")):
            act = QAction(label, sm, checkable=True)
            act.setChecked(key == self.split_style)
            act.triggered.connect(lambda _=False, k=key: self.set_split_style(k))
            grp.addAction(act)
            sm.addAction(act)
            self._split_style_acts[key] = act
        sm.addSeparator()
        sm.addAction("Swap sides", lambda _=False: self.swap_split_sides())
        sm.addAction("Reset divider to centre", lambda _=False: self.reset_split())
        # how the surface is drawn: one tick, kept in step with the keys (see _sync_mode_actions)
        self._mode_acts = {}
        for key, label, fn in (("surface", "Shaded\tS", lambda: self.set_mode("surface", force=True)),
                               ("albedo", "Albedo (no lighting)\tV", lambda: self.set_view_channel("albedo")),
                               ("normals", "Normals (red = back faces)", lambda: self.set_view_channel("normals")),
                               ("lines_see", "Outline only (see-through)", lambda: self.set_view_channel("lines_see")),
                               ("lines_fill", "Outline only (hidden lines)", lambda: self.set_view_channel("lines_fill")),
                               ("wire", "Wireframe\tW", lambda: self.set_mode("wire")),
                               ("points", "Points\tP", lambda: self.set_mode("points"))):
            act = QAction(label, self, checkable=True)
            act.triggered.connect(lambda _=False, f=fn: f())
            self._mode_acts[key] = act
        self.act_matcap = QAction("Cycle MatCaps\tM", self)
        self.act_matcap.triggered.connect(lambda _=False: self.cycle_matcap())
        self._sync_mode_actions()
        self.act_info = QAction("Model info\tI", self, checkable=True)
        self.act_info.setChecked(self.info_on)
        self.act_info.toggled.connect(self.set_info_visible)
        self.act_compare = QAction("Compare side by side\tK", self)
        self.act_compare.triggered.connect(lambda _=False: self.compare_requested.emit())
        self.act_link = QAction("Link the two cameras when comparing\tShift+K", self, checkable=True)
        self.act_link.setChecked(setting_bool(self.settings, "compare_link", True))
        self.act_gen_uvs = QAction("Generate UVs…", self)
        self.act_gen_uvs.triggered.connect(lambda _=False: self.open_uvgen_dialog())
        self.act_bake = QAction("Bake colours to texture…", self)
        self.act_bake.triggered.connect(lambda _=False: self.open_bake_dialog())
        self.act_ref_sheet = QAction("Reference sheet for AI 3D tools…\tShift+F12", self)
        self.act_ref_sheet.triggered.connect(lambda _=False: self.open_reference_sheet_dialog())
        self.act_ctrl_maps = QAction("Control maps for AI image tools…\tCtrl+F12", self)
        self.act_ctrl_maps.triggered.connect(lambda _=False: self.open_control_maps_dialog())
        self.act_ai_render = QAction("AI render with ComfyUI…\tCtrl+Shift+F12", self)
        self.act_ai_render.triggered.connect(lambda _=False: self.open_ai_panel())
        self.act_save_shot = QAction("Save screenshot…\tF12", self)
        self.act_save_shot.triggered.connect(lambda _=False: self.save_screenshot())
        self.act_copy_shot = QAction("Copy screenshot\tCtrl+C", self)
        self.act_copy_shot.triggered.connect(lambda _=False: self.copy_screenshot())
        self._gated = []                      # the View menu's items that only make sense with a model open

    def fill_view_menu(self, menu):
        """Camera, display and scene items of the View menu (the main window adds its thumbnail items after these)."""
        first = len(menu.actions())
        menu.aboutToShow.connect(self._sync_mode_actions)
        a = self._mode_acts
        for k in ("surface", "albedo", "normals"):
            menu.addAction(a[k])
        menu.addSeparator()
        for k in ("lines_see", "lines_fill"):
            menu.addAction(a[k])
        menu.addSeparator()
        menu.addAction(a["wire"])
        menu.addAction(a["points"])
        menu.addSeparator()
        menu.addAction(self.act_matcap)
        menu.addSeparator()
        menu.addMenu(self.m_background)
        for a in (self.act_axes, self.act_ortho, self.act_upz):
            menu.addAction(a)
        menu.addMenu(self.m_turn)
        menu.addMenu(self.m_views)
        menu.addAction("Frame selection / measurement\tF", self.fit_view)
        menu.addAction("Frame whole model\tHome", self.fit_model)
        menu.addMenu(self.m_speed)
        for a in (self.act_grid, self.act_turntable, self.act_info, self.act_pins, self.act_uv):
            menu.addAction(a)
        self._gated = menu.actions()[first:]

    def fill_look_menu(self, menu):
        """How the model is drawn and lit."""
        for a in (self.act_transp, self.act_edges, self.act_sharp):
            menu.addAction(a)
        menu.addSeparator()
        menu.addAction(self.act_pt)
        menu.addMenu(self.m_ptq)
        menu.addAction(self.act_emissive)
        menu.addMenu(self.m_emissive)
        menu.addAction(self.act_bloom)
        menu.addMenu(self.m_bloom_strength)
        menu.addMenu(self.m_bloom_size)
        menu.addSeparator()
        menu.addAction(self.act_vtint)
        menu.addAction(self.act_mctint)
        menu.addAction(self.act_glass)
        menu.addAction(self.act_aomap)
        menu.addSeparator()
        menu.addAction(self.act_fxaa)
        menu.addAction(self.act_linesm)
        menu.addMenu(self.m_msaa)
        menu.addAction(self.act_aatest)
        menu.addSeparator()
        menu.addAction(self.act_split)
        menu.addMenu(self.m_split_style)
        menu.addSeparator()
        menu.addAction(self.act_env)
        menu.addMenu(self.m_presets)

    def fill_tools_menu(self, menu):
        """Things done to the model, comparing, and the AI hand-offs."""
        menu.addAction(self.act_gen_uvs)
        menu.addAction(self.act_bake)
        menu.addSeparator()
        menu.addAction(self.act_compare)
        menu.addAction(self.act_link)
        menu.addSeparator()
        menu.addAction(self.act_perf)
        menu.addAction(self.act_gpupref)
        menu.addSeparator()
        for a in (self.act_ref_sheet, self.act_ctrl_maps, self.act_ai_render):
            menu.addAction(a)

    def _sync_mode_actions(self):
        """Tick the View menu's entry for the mode in use (none while a MatCap is showing), and highlight the
        matching HUD button the same way -- so which mode is active is visible without opening the menu."""
        for key, act in self._mode_acts.items():
            act.setChecked(key == self.mode)
        for key, btn in getattr(self, "mode_btns", {}).items():
            btn.setChecked(key == self.mode)

    def set_menus_enabled(self, on: bool):
        """The View menu's viewer items are greyed out while the gallery is showing."""
        for a in self._gated + [self.act_save_shot, self.act_copy_shot]:
            a.setEnabled(bool(on))

    # ----- layout -----------------------------------------------------------
    def _place_hud(self):
        self.hud.adjustSize()
        self.hud.move(max(8, self.stage.width() - self.hud.width() - 12), 12)
        self._place_guide()
        self.hud.raise_()
        self._place_info()
