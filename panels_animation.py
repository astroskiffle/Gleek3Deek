"""The Animation tab of the Scene panel: settings for an exploding and/or turning animation, a preview in the viewport, and Export.

It replaces the floating "Export animation" dialog. The window-free parts (schedules, encoders) are in turntable.py; the preview
and the rendering loop are in media_export.py. Every setting is remembered between sessions.
"""
from __future__ import annotations

import json

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDockWidget, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QSlider, QSpinBox, QVBoxLayout, QWidget, QFrame)

import media_export
import theme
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
        self._pv = None                                           # the picture shown in the viewport while the slider is used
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
        row.addWidget(QLabel("Preview"))
        self.pv_slider = QSlider(Qt.Horizontal)
        self.pv_slider.setRange(0, 72)
        self.pv_slider.setToolTip("Drag to see a frame of the animation in the viewport (0 = your own view). Touching the viewport, "
                                  "or leaving this tab, puts the view back.")
        self.pv_text = QLabel("off")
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
        for key, label in viewer_explode.STYLES:
            self.ex_style.addItem(label, key)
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
        self.dim = QCheckBox("Dim outside the outline")
        self.dim.setChecked(True)
        self.dim.setToolTip("Darken the part of the viewport that the pictures will leave out. It is only a guide: it never appears in "
                            "a picture or an export.")
        f.addRow("", self.dim)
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
        self._pull_shape()
        try:
            viewer._shot_listeners.append(self._pull_shape)
        except Exception:
            pass
        self._set_length(self.frames.value() / float(self.fps.value()))
        self._rebuild_preset()
        self._sync_pt_defaults(force=True)
        self._loading = False
        self._preset_enable()
        self._wire()
        self.aspect.currentIndexChanged.connect(self._push_shape)
        self.dim.toggled.connect(self._push_shape)
        self._update()
        for sig in (getattr(viewer, "animation_context_changed", None),):
            if sig is not None:
                sig.connect(self.on_context_changed)
        style = getattr(viewer, "style", None)
        if style is not None:
            style.AddObserver("StartInteractionEvent", lambda *a: self._interaction())

    # ----- wiring -------------------------------------------------------------------------------------------------
    def _wire(self):
        self.pv_slider.valueChanged.connect(self._preview)
        self.duration.valueChanged.connect(self._length_changed)
        self.frames.valueChanged.connect(self._frames_changed)
        self.fps.valueChanged.connect(self._length_changed)
        self.preset.currentIndexChanged.connect(self._preset_changed)
        for w in (self.turn, self.ex_from, self.ex_to, self.ex_hold, self.ex_stagger, self.size):
            w.valueChanged.connect(self._update)
        for w in (self.ex_style, self.ex_ease, self.ex_order, self.direction, self.fmt, self.aspect):
            w.currentIndexChanged.connect(self._update)
        for w in (self.ex_back, self.ex_fit, self.ex_zoom, self.ex_ground, self.follow, self.transparent, self.dim):
            w.toggled.connect(self._update)
        self.ex_zoom.toggled.connect(lambda *_: self._preset_enable())
        for w in (self.pt_spp, self.pt_den):
            w.currentIndexChanged.connect(self._pt_touch)
            w.currentIndexChanged.connect(self._update)

    def _pt_touch(self, *_):
        if not self._loading:
            self._pt_touched = True

    # ----- remembered settings ------------------------------------------------------------------------------------
    _CHECKS = ("ex_back", "ex_fit", "ex_zoom", "ex_ground", "follow", "transparent")      # shape and dimming are the viewer's (shared with screenshots)
    _SPINS = ("ex_from", "ex_to", "ex_hold", "ex_stagger", "turn", "frames", "fps", "size")
    _COMBOS = ("ex_style", "ex_ease", "ex_order", "direction", "fmt")

    def _state(self) -> dict:
        d = {"preset": self._pref_preset, "duration": self.duration.value()}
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
                i = d[n] if n == "direction" and isinstance(d[n], int) else w.findData(d[n])
                if isinstance(i, int) and 0 <= i < w.count():
                    w.setCurrentIndex(i)
        if isinstance(d.get("duration"), (int, float)):
            self.duration.setValue(float(d["duration"]))
        if d.get("preset") in dict(PRESETS):
            self._pref_preset = d["preset"]
        else:                                                 # first time: the explode direction the viewport has now
            try:
                self.ex_style.setCurrentIndex(max(0, self.ex_style.findData(self.viewer._explode_style())))
            except Exception:
                pass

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

    def _gltf_clips(self) -> list:
        try:
            return self.viewer.gltf_animation_clips()
        except Exception:
            return []

    def _skin_bridge_available(self) -> bool:
        """Whether formats.py found a confident reader-based deform bridge for this model's skinned clip(s) --
        see viewer_gltfanim.py / formats.py's _build_gltf_skin_bridge. Experimental: false by default for any
        file where the bridge couldn't match its parts, which keeps the old "can't preview here" behaviour."""
        try:
            return bool(self.viewer.gltf_skin_bridge_available())
        except Exception:
            return False

    def _rebuild_preset(self):
        can = self._can_explode()
        self.preset.blockSignals(True)
        self.preset.clear()
        for key, label in PRESETS:
            if key == "turn" or can:
                self.preset.addItem(label, key)
        bridge_ok = self._skin_bridge_available()
        for i, clip in enumerate(self._gltf_clips()):
            rigged = bool(clip.get("skinned")) and not bridge_ok
            tag = " (rigged, experimental)" if bool(clip.get("skinned")) and bridge_ok else \
                  (" (rigged -- can't preview here)" if rigged else "")
            label = f"Embedded: {clip['name']}" + tag
            self.preset.addItem(label, f"gltf:{i}")
            if rigged:
                idx = self.preset.count() - 1
                item = self.preset.model().item(idx)
                item.setEnabled(False)
                item.setForeground(QColor(theme.DISABLED))    # a disabled item keeps the combo's normal (light) text colour otherwise
                self.preset.setItemData(idx, "This clip moves a skeleton. Gleek3Deek's preview (via VTK's glTF "
                                        "importer) can only play back plain node animation, not re-skin a rigged "
                                        "mesh to follow its bones.", Qt.ToolTipRole)
            elif bool(clip.get("skinned")):
                idx = self.preset.count() - 1
                self.preset.setItemData(idx, "This clip moves a skeleton. Gleek3Deek matched its parts to an "
                                        "experimental deformation reader, so a preview is offered -- but this path "
                                        "hasn't been verified on a wide range of rigged files yet, so double-check "
                                        "it looks right.", Qt.ToolTipRole)
        want = self._pref_preset if self.preset.findData(self._pref_preset) >= 0 else "turn"
        want_idx = max(0, self.preset.findData(want))
        if want_idx >= 0 and self._is_gltf_kind(self.preset.itemData(want_idx)):
            clips = self._gltf_clips()
            i = int(self.preset.itemData(want_idx).split(":", 1)[1])
            if 0 <= i < len(clips) and clips[i].get("skinned") and not bridge_ok:
                want_idx = max(0, self.preset.findData("turn"))
        self.preset.setCurrentIndex(want_idx)
        self.preset.blockSignals(False)

    def _is_gltf_kind(self, kind=None) -> bool:
        kind = self.preset.currentData() if kind is None else kind
        return isinstance(kind, str) and kind.startswith("gltf:")

    def _preset_enable(self):
        kind = self.preset.currentData()
        gltf = self._is_gltf_kind(kind)
        ex = kind in ("explode", "both")
        for w in self._ex_rows:
            w.setEnabled(ex)
        if ex and self.ex_zoom.isChecked():
            self.ex_fit.setEnabled(False)
        self.turn.setEnabled(kind != "explode" and not gltf)
        self.direction.setEnabled(kind != "explode" and not gltf)
        self.export_btn.setToolTip("Exports the shaded view only; the path-traced view isn't supported for embedded animations yet."
                                   if gltf else "")

    def _preset_changed(self, *_):
        if self._loading:
            return
        kind = self.preset.currentData()
        self._pref_preset = kind
        self._preset_enable()
        if self._is_gltf_kind(kind):
            self._update()
            return
        if kind == "explode":
            self.turn.setValue(0)
        elif kind == "turn":
            self.turn.setValue(360)
        elif self.turn.value() == 0:
            self.turn.setValue(360)
        self._update()

    def on_context_changed(self):
        """A model was opened, or the path-traced view or the explode direction changed."""
        if self._pv is not None:                              # the preview belonged to the old scene: drop it without putting anything back
            self._stop_play()
            self._pv.discard()
            self._pv = None
            self._set_slider(0)
        self._loading = True
        self._rebuild_preset()
        self._loading = False
        self._sync_pt_defaults()
        self._preset_enable()
        self._update()

    def showEvent(self, e):
        self._rebuild_preset()
        self._sync_pt_defaults()
        self._preset_enable()
        self._update()
        self._hook_dock()
        self._sync_guide(True)
        super().showEvent(e)

    def hideEvent(self, e):
        self.end_preview()
        self._sync_guide(False)
        self._save()
        super().hideEvent(e)

    # ----- the shape guide and the saved views --------------------------------------------------------------------
    def _pull_shape(self):
        """Show the shape and dimming the viewer holds (the Scene panel's screenshot settings are the same ones)."""
        v = self.viewer
        for w, setter in ((self.aspect, lambda: self.aspect.setCurrentIndex(max(0, self.aspect.findData(getattr(v, "shot_aspect", "view"))))),
                          (self.dim, lambda: self.dim.setChecked(bool(getattr(v, "shot_dim", True))))):
            w.blockSignals(True)
            setter()
            w.blockSignals(False)

    def _push_shape(self, *_):
        if not self._loading:
            self.viewer.set_shot_options(aspect=self.aspect.currentData(), dim=self.dim.isChecked())

    def _sync_guide(self, visible=None):
        """The outline of the picture shape over the viewport: the viewer keeps it for as long as a shape is chosen."""
        self.viewer.apply_shot_guide()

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
        shown = bool(visible) and self.isVisible()
        if not shown:
            self.end_preview()
        self._sync_guide(shown)
        if visible:                                           # once the dock has finished showing, whether this tab is the one in front
            QTimer.singleShot(0, self._sync_guide)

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

    def gif_text(self) -> str:
        """A warning when the chosen GIF is likely to be very large (empty for the other formats)."""
        if self.fmt.currentData() != "gif":
            return ""
        v = self.viewer
        vw, vh = (v.width(), v.height()) if hasattr(v, "width") else (1280, 720)
        w, h = T.frame_size(max(1, vw), max(1, vh), T.aspect_ratio(self.aspect.currentData()), self.size.value())
        n = T.gif_size_note(w, h, self.frames.value())
        return ("  " + n) if n else ""

    def _update(self, *_):
        if self.pv_slider.maximum() != self.frames.value():
            self.pv_slider.setMaximum(self.frames.value())
        alpha_ok = self.fmt.currentData() in ("png", "webp")
        self.transparent.setEnabled(alpha_ok)                 # GIF and MP4 cannot hold transparency: they show the background
        self.transparent.setToolTip("" if alpha_ok else "GIF and MP4 cannot hold transparency, so they are drawn with the background")
        self.transparent.blockSignals(True)
        self.transparent.setChecked(self._transparent_choice and alpha_ok)
        self.transparent.blockSignals(False)
        kind = self.preset.currentData()
        if self._is_gltf_kind(kind):
            clips = self._gltf_clips()
            i = int(kind.split(":", 1)[1]) if isinstance(kind, str) else -1
            dur = clips[i]["duration"] if 0 <= i < len(clips) else 0.0
            self.info.setText(f"{dur:.2f} seconds, embedded in the file ({self.frames.value()} frames). "
                              "Export renders the shaded view only.")
            if self._play_timer.isActive():
                self._play_timer.setInterval(max(30, int(1000 / max(1, self.frames.value() / max(dur, 0.05)))))
            if not self._loading:
                self._save_timer.start()
            if self.pv_slider.value() > 0:
                self._preview()
            return
        secs = self.frames.value() / float(self.fps.value())
        note = "  GIF frame rates are rounded to hundredths of a second." if self.fmt.currentData() == "gif" else ""
        self.info.setText(f"{secs:.1f} seconds long ({self.frames.value()} frames).{note}{self.estimate_text()}{self.gif_text()}")
        self._pt_sec.setVisible(self._pt_on())                # the quality choices only matter while the path-traced view is on
        self._sync_guide()
        if self._play_timer.isActive():
            self._play_timer.setInterval(max(30, int(1000 / max(1, self.fps.value()))))
        if not self._loading:
            self._save_timer.start()
        if self.pv_slider.value() > 0:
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
        if kind in ("explode", "both"):
            out.update(explode_from=self.ex_from.value() / 100.0, explode_to=self.ex_to.value() / 100.0,
                       explode_style=self.ex_style.currentData(), ease=self.ex_ease.currentData(), hold=self.ex_hold.value(),
                       pingpong=self.ex_back.isChecked(), fit_exploded=self.ex_fit.isChecked(), zoom_out=self.ex_zoom.isChecked(),
                       stagger=self.ex_stagger.value() / 100.0, stagger_order=self.ex_order.currentData(),
                       ground_fixed=self.ex_ground.isChecked())
        return out

    # ----- preview ------------------------------------------------------------------------------------------------
    def _set_slider(self, v: int):
        self.pv_slider.blockSignals(True)
        self.pv_slider.setValue(v)
        self.pv_slider.blockSignals(False)
        self.pv_text.setText("off" if v <= 0 else f"{v} / {self.frames.value()}")

    def _preview(self, *_):
        i = self.pv_slider.value()
        kind = self.preset.currentData()
        try:
            if i <= 0 or not self.viewer.actors:
                self.end_preview()
                return
            if self._is_gltf_kind(kind):
                self.pv_text.setText(f"{i} / {self.frames.value()}")
                self._preview_gltf(kind, i)
                return
            if self._pv is None:
                self._pv = media_export.AnimationPreview(self.viewer)
            self.pv_text.setText(f"{i} / {self.frames.value()}")
            self._pv.show(self.values(), i - 1)
        except Exception as e:                                    # a preview must never get in the way of exporting
            self.pv_text.setText("n/a")
            self.pv_text.setToolTip(str(e)[:200])
            self._stop_play()
            try:
                if self._pv is not None:
                    self._pv.end()
            except Exception:
                pass
            self._pv = None
            self._set_slider(0)
            self.pv_text.setText("n/a")

    def _preview_gltf(self, kind: str, i: int):
        clips = self._gltf_clips()
        idx = int(kind.split(":", 1)[1])
        if not (0 <= idx < len(clips)):
            self.end_preview()
            return
        if clips[idx].get("skinned") and not self._skin_bridge_available():
            self.end_preview()
            return
        n = max(1, self.frames.value())
        t = clips[idx]["duration"] * (i - 1) / max(1, n - 1)
        self.viewer.preview_gltf_animation(idx, t)

    def end_preview(self):
        """Put the viewport back as it was before the preview, and stop playing."""
        self._stop_play()
        try:
            if self._pv is not None:
                self._pv.end()
        except Exception:
            pass
        self._pv = None
        try:
            self.viewer.end_gltf_preview()
        except Exception:
            pass
        self._set_slider(0)

    def _interaction(self):
        """The person grabbed the viewport: the preview must not fight them, so the view goes back first."""
        if self._pv is not None or self.pv_slider.value() > 0:
            self.end_preview()

    # ----- playing ------------------------------------------------------------------------------------------------
    def _toggle_play(self):
        if self._play_timer.isActive():
            self._stop_play()
            return
        if not self.viewer.actors:
            self.viewer.message.emit("Open a model first")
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
        kind = self.preset.currentData()
        if self._is_gltf_kind(kind):
            clip_index = int(kind.split(":", 1)[1])
            clips = self._gltf_clips()
            if not (0 <= clip_index < len(clips)) or clips[clip_index].get("skinned"):
                self.viewer.message.emit("This clip moves a skeleton: export isn't supported for it yet, even where "
                                         "the viewport preview is (see the Animation tab's clip list)")
                return
            self.end_preview()
            self._save()
            media_export.run_gltf_export(self.viewer, clip_index, self.values())
            return
        self.end_preview()
        self._save()
        media_export.run_export(self.viewer, self.values())
