"""The Animation tab of the Scene panel: settings for an exploding and/or turning animation, a preview in the viewport, and Export.

It replaces the floating "Export animation" dialog. The window-free parts (schedules, encoders) are in turntable.py; the preview
and the rendering loop are in media_export.py. Every setting is remembered between sessions.
"""
from __future__ import annotations

import json

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDockWidget, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QSlider, QSpinBox, QVBoxLayout, QWidget, QFrame)

import media_export
import turntable as T
from panels_widgets import CollapsibleSection

STATE_KEY = "animation_panel"
PRESETS = (("turn", "Turntable (camera turns)"), ("explode", "Explode (parts move apart)"), ("both", "Explode while turning"))


class AnimationPanel(QWidget):
    def __init__(self, viewer):
        super().__init__()
        self.viewer = viewer
        self._loading = True
        self._pref_preset = "both"
        self._pt_touched = False
        self._pv = None                                           # the picture shown in the viewport while this tab is open
        self._pv_sig = None                                       # which parts it was made for
        self._shown = False                                       # this tab is the one in front
        self._dock_on = True                                      # and its dock is showing (not hidden behind another panel's tab)
        self._on = False                                          # preview mode: the viewport shows an animation frame instead of the person's view
        self._views = {"start": None, "end": None, "path": ""}    # camera views captured for the animation to fly between
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self._save)
        self._play_timer = QTimer(self)
        self._play_timer.timeout.connect(self._tick)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        # ----- always visible: preview and export ---------------------------------------------------------------
        top = QVBoxLayout()
        top.setContentsMargins(8, 8, 8, 0)
        row = QHBoxLayout()
        self.mode_view = QPushButton("Your view")
        self.mode_prev = QPushButton("Preview")
        for b in (self.mode_view, self.mode_prev):
            b.setCheckable(True)
        self.mode_view.setChecked(True)
        self.mode_view.setToolTip("The viewport is yours: orbit, set the start and end views, change parts. Nothing is moved for the animation.")
        self.mode_prev.setToolTip("The viewport shows a frame of the animation (drag the slider or press Play). Touching the viewport, "
                                  "the Parts panel's explode controls, or leaving this tab gives your own view back.")
        self.mode_view.clicked.connect(lambda: self._set_mode(False))
        self.mode_prev.clicked.connect(lambda: self._set_mode(True))
        row.addWidget(self.mode_view)
        row.addWidget(self.mode_prev)
        top.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Frame"))
        self.pv_slider = QSlider(Qt.Horizontal)
        self.pv_slider.setRange(1, 72)
        self.pv_slider.setToolTip("Drag to preview a frame of the animation in the viewport. The frame is remembered.")
        self.pv_text = QLabel("1 / 72")
        self.pv_text.setMinimumWidth(64)
        row.addWidget(self.pv_slider, 1)
        row.addWidget(self.pv_text)
        top.addLayout(row)
        row = QHBoxLayout()
        self.play_btn = QPushButton("Play")
        self.play_btn.setToolTip("Loop the preview in the viewport at the frame rate (a heavy model may play slower).")
        self.play_btn.clicked.connect(self._toggle_play)
        self.export_btn = QPushButton("Export…")
        self.export_btn.clicked.connect(self._export)
        row.addWidget(self.play_btn)
        row.addWidget(self.export_btn)
        top.addLayout(row)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setObjectName("barLabel")
        top.addWidget(self.info)
        outer.addLayout(top)

        # ----- the settings, in folding sections ------------------------------------------------------------------
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(8, 0, 8, 8)

        def section(title, key, expanded):
            sec = CollapsibleSection(title, key, viewer.settings, expanded=expanded)
            form = QFormLayout()
            form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
            form.setRowWrapPolicy(QFormLayout.WrapLongRows)
            sec.body_layout.addLayout(form)
            bl.addWidget(sec)
            self._last_section = sec
            return form

        f = section("Motion", "anim_motion", True)
        self.preset = QComboBox()
        f.addRow("Animation", self.preset)
        self.ex_from, self.ex_to = QSpinBox(), QSpinBox()
        for w, v in ((self.ex_from, 0), (self.ex_to, 100)):
            w.setRange(0, 100)
            w.setValue(v)
            w.setSuffix(" %")
        pair = QHBoxLayout()
        pair.addWidget(self.ex_from)
        pair.addWidget(QLabel("to"))
        pair.addWidget(self.ex_to)
        f.addRow("Explode from", pair)
        self.ex_style = QComboBox()
        import viewer_explode
        self.ex_style.addItem("As in the Parts panel", None)
        for key, label in viewer_explode.STYLES:
            self.ex_style.addItem(label, key)
        self.ex_style.setToolTip("The animation can use its own direction. The default follows the Style set in the Materials panel's Parts tab.")
        f.addRow("Direction", self.ex_style)
        self.ex_ease = QComboBox()
        for key, label in T.EASES:
            self.ex_ease.addItem(label, key)
        f.addRow("Motion", self.ex_ease)
        self.ex_hold = QSpinBox()
        self.ex_hold.setRange(0, 60)
        self.ex_hold.setValue(6)
        self.ex_hold.setSuffix(" frames")
        self.ex_hold.setToolTip("Still frames at each end, so the eye can rest on the assembled and the exploded model.")
        f.addRow("Hold at each end", self.ex_hold)
        self.ex_stagger = QSpinBox()
        self.ex_stagger.setRange(0, 90)
        self.ex_stagger.setValue(25)
        self.ex_stagger.setSuffix(" %")
        self.ex_stagger.setToolTip("0 = all parts move together. Higher: parts set off one after another, each starting a little later.")
        f.addRow("Stagger parts", self.ex_stagger)
        self.ex_order = QComboBox()
        self.ex_order.addItem("Outer parts first", "outer")
        self.ex_order.addItem("Inner parts first", "inner")
        f.addRow("Stagger order", self.ex_order)
        self.ex_back = QCheckBox("Come back together (out and back, loops)")
        self.ex_back.setChecked(True)
        f.addRow(self.ex_back)
        self.ex_ground = QCheckBox("Keep the ground at its starting level")
        self.ex_ground.setChecked(True)
        self.ex_ground.setToolTip("Otherwise the floor follows the lowest part as the parts move, so the model can seem to sink.")
        f.addRow(self.ex_ground)

        f = section("Camera", "anim_camera", True)
        self.turn = QSpinBox()
        self.turn.setRange(0, 360)
        self.turn.setValue(360)
        self.turn.setSuffix("°")
        self.turn.setToolTip("How far the camera turns over the animation. 360 = a full circle that loops; 0 = the camera stays.")
        f.addRow("Camera turn", self.turn)
        self.direction = QComboBox()
        self.direction.addItems(["Default direction", "Reverse direction"])
        f.addRow("Turn direction", self.direction)
        self._view_rows = {}
        for key, label in (("start", "Start view"), ("end", "End view")):
            box = QHBoxLayout()
            box.setContentsMargins(0, 0, 0, 0)
            status = QLabel("as it is now")
            status.setObjectName("barLabel")
            set_b, show_b, clear_b = QPushButton("Set"), QPushButton("Show"), QPushButton("Clear")
            set_b.setToolTip(f"Remember the camera as it is now as the {key} of the animation.")
            show_b.setToolTip("Move the camera to this view.")
            clear_b.setToolTip("Forget it: the animation uses the camera as it is when you export.")
            for b in (set_b, show_b, clear_b):
                b.setMaximumWidth(56)
            set_b.clicked.connect(lambda _=False, k=key: self._set_view(k))
            self._set_buttons = getattr(self, "_set_buttons", []) + [set_b]
            show_b.clicked.connect(lambda _=False, k=key: self._show_view(k))
            clear_b.clicked.connect(lambda _=False, k=key: self._clear_view(k))
            box.addWidget(status, 1)
            for b in (set_b, show_b, clear_b):
                box.addWidget(b)
            f.addRow(label, box)
            self._view_rows[key] = (status, show_b, clear_b)
        self.ex_fit = QCheckBox("Frame the fully exploded model")
        self.ex_fit.setToolTip("Frames the model at its widest from the first picture, so nothing leaves the view.")
        self.ex_fit.setChecked(True)
        f.addRow(self.ex_fit)
        self.ex_zoom = QCheckBox("Zoom out: start as framed now, pull back to show everything")
        self.ex_zoom.setToolTip("Frame a close shot first. The camera backs away as the parts move apart.")
        f.addRow(self.ex_zoom)
        self.follow = QCheckBox("Lighting turns with the camera")
        self.follow.setToolTip("Like a model spinning under fixed lights.")
        self.follow.setChecked(True)
        f.addRow(self.follow)

        f = section("Output", "anim_output", True)
        self.fmt = QComboBox()
        self.fmt.addItem("GIF animation", "gif")
        self.fmt.addItem("Animated WebP (smooth, small)" if media_export.webp_supported() else "Animated WebP (not supported by this Qt)", "webp")
        self.fmt.addItem("MP4 video" if T.find_ffmpeg() else "MP4 video (needs ffmpeg, not found)", "mp4")
        self.fmt.addItem("PNG frames (a folder)", "png")
        if not media_export.webp_supported():
            self.fmt.model().item(1).setEnabled(False)
        if not T.find_ffmpeg():
            self.fmt.model().item(2).setEnabled(False)
        f.addRow("Format", self.fmt)
        self.duration = QDoubleSpinBox()
        self.duration.setRange(0.3, 60.0)
        self.duration.setDecimals(1)
        self.duration.setSingleStep(0.5)
        self.duration.setSuffix(" s")
        self.duration.setValue(3.0)
        self.frames = QSpinBox()
        self.frames.setRange(8, 360)
        self.frames.setValue(72)
        self.frames.setToolTip("Length and frames are tied together by the frame rate: change either one.")
        self.fps = QSpinBox()
        self.fps.setRange(5, 60)
        self.fps.setValue(24)
        trio = QHBoxLayout()
        trio.addWidget(self.duration)
        trio.addWidget(self.frames)
        f.addRow("Length / frames", trio)
        f.addRow("Frames per second", self.fps)
        self.aspect = QComboBox()
        for key, label, _r in T.ASPECTS:
            self.aspect.addItem(label, key)
        self.aspect.setToolTip("The shape of the pictures. The middle of the viewport is used, and an outline over the viewport "
                               "shows what will be kept, so the result does not depend on how wide the panel is.")
        f.addRow("Shape", self.aspect)
        self.size = QSpinBox()
        self.size.setRange(240, 3840)
        self.size.setSingleStep(120)
        self.size.setValue(720)
        self.size.setSuffix(" px")
        f.addRow("Long side", self.size)
        self.transparent = QCheckBox("Transparent background (PNG frames and WebP)")
        self.transparent.setChecked(bool(getattr(viewer, "shot_transparent", False)))
        self._transparent_choice = self.transparent.isChecked()
        self.transparent.toggled.connect(lambda on: setattr(self, "_transparent_choice", bool(on)) if self.transparent.isEnabled() else None)
        f.addRow(self.transparent)

        self.pt_form = section("Path tracing", "anim_pt", True)
        self._pt_sec = self._last_section
        self.pt_spp = QComboBox()
        for label, n in (("Draft (64 samples per frame)", 64), ("Good (128)", 128), ("High (256)", 256), ("Best (512)", 512)):
            self.pt_spp.addItem(label, n)
        self.pt_form.addRow("Quality", self.pt_spp)
        self.pt_den = QComboBox()                                 # grain at few samples: the denoiser smooths it
        for label, key in (("Off", "off"), ("Light: only where grainy", "light"), ("Full: smoothest", "full")):
            self.pt_den.addItem(label, key)
        self.pt_den.setToolTip("The OptiX AI denoiser. Draft frames are grainy without it; Full suits few samples, Light suits many.")
        self.pt_form.addRow("Denoise", self.pt_den)
        bl.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        self._ex_rows = [self.ex_from, self.ex_to, self.ex_style, self.ex_ease, self.ex_hold, self.ex_back, self.ex_fit,
                         self.ex_zoom, self.ex_stagger, self.ex_order, self.ex_ground]

        self._load()
        self._set_length(self.frames.value() / float(self.fps.value()))
        self._rebuild_preset()
        self._sync_pt_defaults(force=True)
        self._sync_view_rows()
        self._loading = False
        self._preset_enable()
        self._wire()
        self._update()
        for sig in (getattr(viewer, "animation_context_changed", None),):
            if sig is not None:
                sig.connect(self.on_context_changed)
        if hasattr(viewer, "explode_edited"):
            viewer.explode_edited.connect(self._explode_edit)
        style = getattr(viewer, "style", None)
        if style is not None:
            style.AddObserver("StartInteractionEvent", lambda *a: self._interaction())

    # ----- wiring -------------------------------------------------------------------------------------------------
    def _wire(self):
        self.pv_slider.actionTriggered.connect(lambda *_: self._set_mode(True))      # touching the slider means "show me the frame"
        self.pv_slider.valueChanged.connect(self._preview)
        self.duration.valueChanged.connect(self._length_changed)
        self.frames.valueChanged.connect(self._frames_changed)
        self.fps.valueChanged.connect(self._length_changed)
        self.preset.currentIndexChanged.connect(self._preset_changed)
        for w in (self.turn, self.ex_from, self.ex_to, self.ex_hold, self.ex_stagger, self.size):
            w.valueChanged.connect(self._update)
        for w in (self.ex_style, self.ex_ease, self.ex_order, self.direction, self.fmt, self.aspect):
            w.currentIndexChanged.connect(self._update)
        for w in (self.ex_back, self.ex_fit, self.ex_zoom, self.ex_ground, self.follow, self.transparent):
            w.toggled.connect(self._update)
        self.ex_zoom.toggled.connect(lambda *_: self._preset_enable())
        for w in (self.pt_spp, self.pt_den):
            w.currentIndexChanged.connect(self._pt_touch)
            w.currentIndexChanged.connect(self._update)

    def _pt_touch(self, *_):
        if not self._loading:
            self._pt_touched = True

    # ----- remembered settings ------------------------------------------------------------------------------------
    _CHECKS = ("ex_back", "ex_fit", "ex_zoom", "ex_ground", "follow", "transparent")
    _SPINS = ("ex_from", "ex_to", "ex_hold", "ex_stagger", "turn", "frames", "fps", "size")
    _COMBOS = ("ex_style", "ex_ease", "ex_order", "direction", "fmt", "aspect")

    def _state(self) -> dict:
        d = {"preset": self._pref_preset, "duration": self.duration.value(), "views": self._views}
        for n in self._CHECKS:
            d[n] = getattr(self, n).isChecked() if n != "transparent" else self._transparent_choice
        for n in self._SPINS:
            d[n] = getattr(self, n).value()
        for n in self._COMBOS:
            d[n] = getattr(self, n).currentData() if n != "direction" else self.direction.currentIndex()
        return d

    def _load(self):
        try:
            d = json.loads(str(self.viewer.settings.value(STATE_KEY, "") or "{}"))
            if not isinstance(d, dict):
                d = {}
        except Exception:
            d = {}
        for n in self._CHECKS:
            if isinstance(d.get(n), bool):
                if n == "transparent":
                    self._transparent_choice = d[n]
                getattr(self, n).setChecked(d[n])
        for n in self._SPINS:
            if isinstance(d.get(n), int) and not isinstance(d.get(n), bool):
                w = getattr(self, n)
                w.setValue(max(w.minimum(), min(w.maximum(), d[n])))
        for n in self._COMBOS:
            if n in d:
                w = getattr(self, n)
                i = d[n] if n == "direction" and isinstance(d[n], int) else (0 if d[n] is None else w.findData(d[n]))
                if isinstance(i, int) and 0 <= i < w.count():
                    w.setCurrentIndex(i)
        v = d.get("views")
        if isinstance(v, dict):
            self._views = {"start": self._clean_view(v.get("start")), "end": self._clean_view(v.get("end")), "path": str(v.get("path") or "")}
        if isinstance(d.get("duration"), (int, float)):
            self.duration.setValue(float(d["duration"]))
        if d.get("preset") in dict(PRESETS):
            self._pref_preset = d["preset"]

    def _save(self):
        try:
            self.viewer.settings.setValue(STATE_KEY, json.dumps(self._state()))
        except Exception:
            pass

    def _sync_pt_defaults(self, force: bool = False):
        """The path-traced quality and denoise start from the viewport's own level until they are changed here."""
        if self._pt_touched and not force:
            return
        import pt_core
        q = getattr(self.viewer, "pt_quality", "good")
        self.pt_spp.blockSignals(True)
        self.pt_spp.setCurrentIndex(max(0, list(pt_core.PT_QUALITY).index(q) if q in pt_core.PT_QUALITY else 1))
        self.pt_spp.blockSignals(False)
        start = "off" if not getattr(self.viewer, "pt_denoise", True) else ("full" if self.pt_spp.currentData() <= 64 else "light")
        self.pt_den.blockSignals(True)
        self.pt_den.setCurrentIndex(max(0, self.pt_den.findData(start)))
        self.pt_den.blockSignals(False)

    # ----- what the model and view allow -------------------------------------------------------------------------
    def _can_explode(self) -> bool:
        try:
            return bool(self.viewer.actors) and bool(self.viewer.can_explode())
        except Exception:
            return False

    def _rebuild_preset(self):
        can = self._can_explode()
        self.preset.blockSignals(True)
        self.preset.clear()
        for key, label in PRESETS:
            if key == "turn" or can:
                self.preset.addItem(label, key)
        want = self._pref_preset if self.preset.findData(self._pref_preset) >= 0 else "turn"
        self.preset.setCurrentIndex(max(0, self.preset.findData(want)))
        self.preset.blockSignals(False)

    def _preset_enable(self):
        kind = self.preset.currentData()
        ex = kind in ("explode", "both")
        for w in self._ex_rows:
            w.setEnabled(ex)
        if ex and self.ex_zoom.isChecked():
            self.ex_fit.setEnabled(False)
        if ex and self._views_set():                           # the saved views decide the camera
            self.ex_fit.setEnabled(False)
            self.ex_zoom.setEnabled(False)
        self.turn.setEnabled(kind != "explode")
        self.direction.setEnabled(kind != "explode")

    def _preset_changed(self, *_):
        if self._loading:
            return
        kind = self.preset.currentData()
        self._pref_preset = kind
        self._preset_enable()
        if kind == "explode":
            self.turn.setValue(0)
        elif kind == "turn":
            self.turn.setValue(360)
        elif self.turn.value() == 0:
            self.turn.setValue(360)
        self._update()

    def on_context_changed(self):
        """A model was opened, or the path-traced view or the explode direction changed."""
        if self._pv is not None:
            if self._pv_sig == self._scene_sig():              # the same model (the path-traced view changed): put the view back first
                self.end_preview()
            else:                                             # a new model: the preview belonged to the old scene, nothing to put back
                self._stop_play()
                self._pv.discard()
                self._pv = None
        self._on = False                                       # back to the person's own view
        self._sync_mode()
        if self._views["path"] != self._model_path():          # views belong to the model they were set on
            self._views = {"start": None, "end": None, "path": ""}
        self._loading = True
        self._rebuild_preset()
        self._loading = False
        self._sync_pt_defaults()
        self._sync_view_rows()
        self._preset_enable()
        self._update()

    def showEvent(self, e):
        self._shown = True
        self._rebuild_preset()
        self._sync_pt_defaults()
        self._sync_view_rows()
        self._preset_enable()
        self._update()
        self._hook_dock()
        self._sync_guide(True)
        super().showEvent(e)

    def hideEvent(self, e):
        self._shown = False
        self._set_mode(False)
        self._sync_guide(False)
        self._save()
        super().hideEvent(e)

    # ----- the shape guide and the saved views --------------------------------------------------------------------
    def _sync_guide(self, visible=None):
        """The outline of the picture shape, over the viewport while this tab is showing."""
        try:
            on = (self._shown and self._dock_on) if visible is None else visible
            key = self.aspect.currentData()
            ratio = T.aspect_ratio(key) if on else None
            self.viewer.set_frame_guide(ratio, key if ratio else "")
        except Exception:
            pass

    def _hook_dock(self):
        """Switching to another panel's tab inside the same dock area hides this panel's dock without any hide event reaching this
        tab, so the dock's own visibility signal is what ends the preview and removes the outline."""
        if getattr(self, "_dock_hooked", False):
            return
        w = self.parentWidget()
        while w is not None and not isinstance(w, QDockWidget):
            w = w.parentWidget()
        if w is None:
            return
        self._dock_hooked = True
        w.visibilityChanged.connect(self._dock_visible)

    def _dock_visible(self, visible: bool):
        self._dock_on = bool(visible)
        if not visible:
            self._set_mode(False)
            self._sync_guide(False)
        else:                                                 # once the dock has finished showing: the outline comes back
            QTimer.singleShot(0, self._sync_guide)

    def _scene_sig(self):
        return tuple(id(a) for a in getattr(self.viewer, "actors", []))

    def _model_path(self) -> str:
        return str(getattr(self.viewer, "path", "") or "")

    @staticmethod
    def _clean_view(v):
        keys = ("pos", "fp", "up", "angle", "scale")
        try:
            if isinstance(v, dict) and all(k in v for k in keys):
                return {"pos": [float(x) for x in v["pos"]], "fp": [float(x) for x in v["fp"]], "up": [float(x) for x in v["up"]],
                        "angle": float(v["angle"]), "scale": float(v["scale"])}
        except Exception:
            pass
        return None

    def _views_set(self) -> bool:
        return bool(self._views["start"] or self._views["end"]) and self._views["path"] == self._model_path()

    def _sync_view_rows(self):
        ok = self._views["path"] == self._model_path()
        for key, (status, show_b, clear_b) in self._view_rows.items():
            have = bool(self._views[key]) and ok
            status.setText("saved" if have else "as it is now")
            show_b.setEnabled(have)
            clear_b.setEnabled(have)
        for b in getattr(self, "_set_buttons", []):               # views are set from the person's own view, never from a preview frame
            b.setEnabled(not self._on)
            b.setToolTip("Remember the camera as it is now." if not self._on else "Switch to Your view first: this takes the camera you see.")

    def _set_view(self, key):
        if not self.viewer.actors:
            self.viewer.message.emit("Open a model first")
            return
        self._set_mode(False)
        if self._views["path"] != self._model_path():
            self._views = {"start": None, "end": None, "path": self._model_path()}
        self._views[key] = self._clean_view(self.viewer.turntable_state())
        self._views["path"] = self._model_path()
        self.viewer.message.emit(f"Saved the camera as the {key} view")
        self._views_changed()

    def _show_view(self, key):
        v = self._views.get(key)
        if v and self._views["path"] == self._model_path():
            self._set_mode(False)
            self.viewer.turntable_restore(media_export._merge_view(self.viewer.turntable_state(), v))

    def _clear_view(self, key):
        self._views[key] = None
        self._views_changed()

    def _views_changed(self):
        self._sync_view_rows()
        self._preset_enable()
        self._update()

    # ----- length, frames, frame rate -----------------------------------------------------------------------------
    def _length_changed(self, *_):
        n = T.frames_for(self.duration.value(), self.fps.value(), self.frames.minimum(), self.frames.maximum())
        self.frames.blockSignals(True)
        self.frames.setValue(n)
        self.frames.blockSignals(False)
        self._set_length(n / float(self.fps.value()))
        self._update()

    def _frames_changed(self, *_):
        self._set_length(self.frames.value() / float(self.fps.value()))
        self._update()

    def _set_length(self, secs: float):
        self.duration.blockSignals(True)
        self.duration.setValue(round(secs, 1))
        self.duration.blockSignals(False)

    def _pt_on(self) -> bool:
        return bool(getattr(self.viewer, "pt_on", False))

    def estimate_text(self) -> str:
        """How long a path-traced export will take, from the speed measured on earlier exports (empty when not path tracing)."""
        if not self._pt_on():
            return ""
        rate = media_export.saved_pt_rate()
        if rate <= 0:
            return "  Path-traced frames take longer; the time is estimated here once you have made one."
        v = self.viewer
        w, h = (v.width(), v.height()) if hasattr(v, "width") else (16, 9)
        w, h = T.fit_long_side(max(1, w), max(1, h), self.size.value(), make_even=True)
        one = T.pt_frame_estimate(rate, self.pt_spp.currentData(), w, h)
        return f"  Rendering will take roughly {T.format_duration(one * self.frames.value())} ({one:.1f} s a frame, from your earlier exports)."

    def _update(self, *_):
        if self.pv_slider.maximum() != self.frames.value():
            self.pv_slider.setMaximum(self.frames.value())
        secs = self.frames.value() / float(self.fps.value())
        note = "  GIF frame rates are rounded to hundredths of a second." if self.fmt.currentData() == "gif" else ""
        alpha_ok = self.fmt.currentData() in ("png", "webp")
        self.transparent.setEnabled(alpha_ok)                 # GIF and MP4 cannot hold transparency: they show the background
        self.transparent.setToolTip("" if alpha_ok else "GIF and MP4 cannot hold transparency, so they are drawn with the background")
        self.transparent.blockSignals(True)
        self.transparent.setChecked(self._transparent_choice and alpha_ok)
        self.transparent.blockSignals(False)
        self.info.setText(f"{secs:.1f} seconds long ({self.frames.value()} frames).{note}{self.estimate_text()}")
        self._pt_sec.setVisible(self._pt_on())                # the quality choices only matter while the path-traced view is on
        self._sync_guide()
        if self._play_timer.isActive():
            self._play_timer.setInterval(max(30, int(1000 / max(1, self.fps.value()))))
        if not self._loading:
            self._save_timer.start()
        self._preview()

    def values(self) -> dict:
        kind = self.preset.currentData()
        out = {"fmt": self.fmt.currentData(), "frames": self.frames.value(), "fps": self.fps.value(),
               "long_side": self.size.value(), "clockwise": self.direction.currentIndex() == 0,
               "follow_light": self.follow.isChecked(),
               "transparent": self.transparent.isEnabled() and self.transparent.isChecked(),
               "pt_spp": self.pt_spp.currentData() if self._pt_on() else 0,
               "denoise": self.pt_den.currentData() if self._pt_on() else "",
               "turn": float(self.turn.value()) if kind != "explode" else 0.0, "explode_from": None, "explode_to": None,
               "aspect": self.aspect.currentData(), "ease": self.ex_ease.currentData()}
        if self._views_set():
            out.update(start_view=self._views["start"], end_view=self._views["end"])
        if kind in ("explode", "both"):
            out.update(explode_from=self.ex_from.value() / 100.0, explode_to=self.ex_to.value() / 100.0,
                       explode_style=self.ex_style.currentData(), ease=self.ex_ease.currentData(), hold=self.ex_hold.value(),
                       pingpong=self.ex_back.isChecked(), fit_exploded=self.ex_fit.isChecked(), zoom_out=self.ex_zoom.isChecked(),
                       stagger=self.ex_stagger.value() / 100.0, stagger_order=self.ex_order.currentData(),
                       ground_fixed=self.ex_ground.isChecked())
        return out

    # ----- preview ------------------------------------------------------------------------------------------------
    # Two explicit modes share the one viewport. "Your view": the viewport is the person's, untouched by the animation (this is where
    # the start and end views are composed). "Preview": the viewport is lent to the animation and shows the chosen frame; leaving the
    # mode puts the camera, explode amount and lighting back exactly. The tab always opens in "Your view".
    def _can_preview(self) -> bool:
        return (self._on and self._shown and self._dock_on and not self._loading
                and bool(getattr(self.viewer, "actors", None)))

    def _sync_mode(self):
        for b, on in ((self.mode_view, not self._on), (self.mode_prev, self._on)):
            b.blockSignals(True)
            b.setChecked(on)
            b.blockSignals(False)
        self._sync_view_rows()

    def _set_mode(self, preview: bool):
        preview = bool(preview) and bool(getattr(self.viewer, "actors", None))
        if preview == self._on:
            self._sync_mode()
            return
        self._on = preview
        if preview:
            self._sync_mode()
            self._preview()
        else:
            self.end_preview()
            self._sync_mode()

    def _preview(self, *_):
        n = self.frames.value()
        i = max(1, min(self.pv_slider.value(), n))
        self.pv_text.setText(f"{i} / {n}")
        if not self._can_preview():
            return
        try:
            if self._pv is None:
                self._pv = media_export.AnimationPreview(self.viewer)
                self._pv_sig = self._scene_sig()
            self._pv.show(self.values(), i - 1)
            self.pv_text.setToolTip("")
        except Exception as e:                                    # a preview must never get in the way of exporting
            self._stop_play()
            try:
                if self._pv is not None:
                    self._pv.end()
            except Exception:
                pass
            self._pv = None
            self._on = False
            self._sync_mode()
            self.pv_text.setText("n/a")
            self.pv_text.setToolTip(str(e)[:200])

    def end_preview(self):
        """Put the viewport back as it was before the preview, and stop playing. The chosen frame is kept."""
        self._stop_play()
        try:
            if self._pv is not None:
                self._pv.end()
        except Exception:
            pass
        self._pv = None

    def _interaction(self, *_):
        """The person grabbed the viewport: it is theirs again, so the preview ends (their view goes back first)."""
        if self._on:
            self._set_mode(False)

    def _explode_edit(self, *_):
        """The Parts panel's explode controls were used: the preview ends first, so the new setting applies to the person's own view."""
        if self._on:
            self._set_mode(False)

    # ----- playing ------------------------------------------------------------------------------------------------
    def _toggle_play(self):
        if self._play_timer.isActive():
            self._stop_play()
            return
        if not self.viewer.actors:
            self.viewer.message.emit("Open a model first")
            return
        self._set_mode(True)
        if not self._on:
            return
        self.play_btn.setText("Stop")
        self._play_timer.start(max(30, int(1000 / max(1, self.fps.value()))))

    def _stop_play(self):
        self._play_timer.stop()
        self.play_btn.setText("Play")

    def _tick(self):
        n = self.pv_slider.maximum()
        nxt = self.pv_slider.value() + 1
        self.pv_slider.setValue(1 if nxt > n else nxt)

    # ----- export -------------------------------------------------------------------------------------------------
    def _export(self):
        if not self.viewer.actors:
            self.viewer.message.emit("Open a model first")
            return
        self._set_mode(False)
        self._save()
        media_export.run_export(self.viewer, self.values())
