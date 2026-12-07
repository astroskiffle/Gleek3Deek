"""Performance check: how long a frame takes with this model on this graphics card, and what that time depends on.

Each variant turns one thing off (or moves the model far away) and times the same camera orbit again. The model far away
covers only a few pixels, so what is left is the cost of the geometry and the draw calls: if the time drops a lot, the
picture is limited by per-pixel work (shaders, anti-aliasing, window size); if it hardly drops, by the number of parts
and triangles."""

from __future__ import annotations

import time

WARMUP_FRAMES = 60          # untimed frames before the first measurement
FRAMES = 36                 # frames timed per variant
ORBIT_STEP = 2.0            # degrees the camera turns between frames


def refresh_capped(rows: dict, refresh: float) -> bool:
    """True when the fastest variant runs at the display's refresh rate: the frames are waiting for the screen (vsync)."""
    times = [v for v in rows.values() if v and v > 0]
    if not times or refresh < 20:
        return False
    interval = 1000.0 / refresh
    return 0.93 * interval <= min(times) <= 1.08 * interval


def perf_verdict(rows: dict, n_actors: int, tris: int, gpu: str = "", refresh: float = 0.0, store_python: bool = False) -> list:
    """Plain-language findings from the timed variants (milliseconds per frame, keyed by variant)."""
    out = []
    base = rows.get("now", 0.0)
    if base <= 0:
        return ["The frame time could not be measured."]
    capped = refresh_capped(rows, refresh)
    if capped:
        out.append(f"The fastest runs stop at {refresh:.0f} fps, which is this screen's refresh rate ({refresh:.0f} Hz): the frames wait for the "
                   "screen, so the graphics card can draw faster than these numbers show. A variant at the limit is not slower, "
                   "just capped; to compare speeds, look at the ones below it.")
    far = rows.get("far")
    if far is not None:
        if far < 0.55 * base:
            out.append("Per-pixel work dominates: when the model is tiny on screen the frames are much faster. "
                       "Shaders, anti-aliasing (MSAA/FXAA) and the window size are what to look at.")
        elif tris < 100_000 and n_actors < 100:
            out.append("The model is light, so the time is a fixed cost per frame (window, overlays, graphics driver), not the model itself.")
        else:
            out.append("Geometry dominates: frames are about as slow when the model covers only a few pixels. "
                       "The number of parts and triangles is what costs time, so simplifying the model or merging parts would help.")
    nofx = rows.get("nofxaa")
    if nofx is not None and nofx < 0.85 * base:
        out.append(f"FXAA costs about {base - nofx:.1f} ms per frame here.")
    extras = rows.get("noextras")
    if extras is not None and extras < 0.85 * base:
        out.append(f"The ground, shadow, grid, axes and info panel together cost about {base - extras:.1f} ms per frame.")
    if n_actors > 300:
        out.append(f"{n_actors} separate parts means that many draw calls per frame; merging parts that share a material would reduce this.")
    weak = any(k in gpu.lower() for k in ("intel", "uhd", "iris", "llvmpipe", "microsoft basic"))
    if tris > 2_000_000 and weak:
        out.append(f"{tris:,} triangles is a lot for an integrated graphics card.")
    if weak and store_python:
        import gpu_pref
        out.append(gpu_pref.STORE_NOTE)
    if weak:
        out.append("If this computer also has a dedicated graphics card (NVIDIA or AMD), Windows may be running Gleek3Deek on the "
                   "integrated one: choose Tools → Use the high-performance graphics card…, then restart the program.")
    if base <= 16.7 and not capped:
        out.append("Already at 60 frames per second or better; any difference to other viewers is not from rendering speed.")
    return out


class PerfMixin:
    """Methods of Viewer: Performance check"""

    def _perf_counts(self):
        from formats import _face_count, _mapper_data
        tris = 0
        for a in self.actors:
            try:
                tris += _face_count(_mapper_data(a.GetMapper()))
            except Exception:
                pass
        return len(self.actors), tris

    def _perf_time(self, frames: int = FRAMES) -> float:
        """Milliseconds per frame for a short camera orbit, waiting for the graphics card to finish each frame."""
        cam = self.renderer.GetActiveCamera()
        self.rw.Render()                                         # warm-up: shaders compiled, buffers uploaded
        t0 = time.perf_counter()
        for _ in range(frames):
            cam.Azimuth(ORBIT_STEP)
            self.rw.Render()
            try:
                self.rw.GetPixelData(0, 0, 0, 0, 1)               # reading one pixel waits until the frame is really drawn
            except Exception:
                pass
        return (time.perf_counter() - t0) * 1000.0 / frames

    def perf_check(self):
        from PySide6.QtWidgets import QApplication, QMessageBox
        if not self.actors:
            self.message.emit("Open a model first, then run the performance check")
            return
        cam = self.renderer.GetActiveCamera()
        saved = (cam.GetPosition(), cam.GetFocalPoint(), cam.GetViewUp(), cam.GetParallelScale(), cam.GetViewAngle())
        extras = [p for p in self._perf_props() if p not in self.actors]
        was_visible = [(p, p.GetVisibility()) for p in extras]
        was_fxaa = bool(self.renderer.GetUseFXAA())
        bloom_state = getattr(self, "_bloom_busy", False)
        rows = {}
        QApplication.setOverrideCursor(Qt_WaitCursor())
        try:
            self._bloom_busy = True                              # keep the halo from being recalculated while we time frames
            self._perf_time(WARMUP_FRAMES)                       # a laptop graphics card needs a moment to leave its idle clock speed
            rows["now"] = self._perf_time()
            if was_fxaa:
                self.renderer.SetUseFXAA(False)
                rows["nofxaa"] = self._perf_time()
                self.renderer.SetUseFXAA(True)
            for p in extras:
                p.SetVisibility(0)
            rows["noextras"] = self._perf_time()
            for p, v in was_visible:
                p.SetVisibility(v)
            cam.Dolly(0.04)                                      # far away: the model covers a few pixels
            self.renderer.ResetCameraClippingRange()
            rows["far"] = self._perf_time()
        finally:
            for p, v in was_visible:
                p.SetVisibility(v)
            self.renderer.SetUseFXAA(was_fxaa)
            cam.SetPosition(*saved[0])
            cam.SetFocalPoint(*saved[1])
            cam.SetViewUp(*saved[2])
            cam.SetParallelScale(saved[3])
            cam.SetViewAngle(saved[4])
            self.renderer.ResetCameraClippingRange()
            self._bloom_busy = bloom_state
            QApplication.restoreOverrideCursor()
            self.rw.Render()
        n, tris = self._perf_counts()
        gpu = self._perf_gpu()
        size = tuple(self.rw.GetSize())
        lines = [f"Model: {n} parts, {tris:,} triangles.",
                 f"Window: {size[0]} × {size[1]} pixels, MSAA {self.msaa_running or 'off'}, FXAA {'on' if was_fxaa else 'off'}.",
                 f"Graphics: {gpu}", ""]
        labels = (("now", "As shown now"), ("nofxaa", "FXAA off"), ("noextras", "Ground, shadow, grid, axes, info hidden"),
                  ("far", "Model far away (few pixels)"))
        for key, label in labels:
            if key in rows:
                ms = rows[key]
                lines.append(f"{label}: {ms:.1f} ms per frame ({1000.0 / ms:.0f} fps)" if ms > 0 else f"{label}: not measured")
        lines.append("")
        import gpu_pref
        lines += perf_verdict(rows, n, tris, gpu, self._perf_refresh(), gpu_pref.is_store_python())
        QMessageBox.information(self.window(), "Performance check", "\n".join(lines))

    def gpu_prefer_high_performance(self):
        """Tools menu: register this program with Windows as one that wants the high-performance graphics card."""
        import os
        from PySide6.QtWidgets import QMessageBox
        import gpu_pref
        if os.name != "nt":
            QMessageBox.information(self.window(), "High-performance graphics card",
                                    "This setting exists only on Windows. On Linux, start the program with DRI_PRIME=1 (or "
                                    "__NV_PRIME_RENDER_OFFLOAD=1 for NVIDIA).")
            return
        paths = gpu_pref.candidate_paths()
        store = gpu_pref.is_store_python()
        if store and gpu_pref.already_high(paths):                  # saved, yet not honoured: the Store copy of Python is the likely reason
            QMessageBox.information(self.window(), "High-performance graphics card",
                                    "Windows holds the high-performance setting for this program, but " + gpu_pref.STORE_NOTE[0].lower()
                                    + gpu_pref.STORE_NOTE[1:])
            return
        if store:
            QMessageBox.information(self.window(), "High-performance graphics card", gpu_pref.STORE_NOTE)
        if gpu_pref.already_high(paths):
            QMessageBox.information(self.window(), "High-performance graphics card",
                                    "Windows is already set to use the high-performance graphics card for this program. If the "
                                    "Performance check still names the integrated card, restart the program; if it still does, "
                                    "open Settings > System > Display > Graphics and check the entry for it.")
            return
        text = ("Windows picks one graphics card per program, and on a laptop with two it often gives the integrated one to "
                "programs it has not seen. This asks Windows to use the high-performance card (NVIDIA or AMD) for:\n\n"
                + "\n".join(paths)
                + "\n\nIt is the same per-user setting as Settings > System > Display > Graphics > High performance, needs no "
                  "administrator rights, and can be changed there later. It applies the next time the program starts.")
        if QMessageBox.question(self.window(), "High-performance graphics card", text) != QMessageBox.Yes:
            return
        try:
            gpu_pref.set_high_performance(paths)
        except Exception as e:
            QMessageBox.warning(self.window(), "High-performance graphics card", f"Windows did not accept the setting: {e}")
            return
        QMessageBox.information(self.window(), "High-performance graphics card",
                                "Done. Close Gleek3Deek and start it again, then run Tools > Performance check to see which "
                                "graphics card is used.")

    def _perf_refresh(self) -> float:
        """Refresh rate in Hz of the screen the window is on (0 when unknown)."""
        try:
            return float(self.screen().refreshRate())
        except Exception:
            return 0.0

    def _perf_props(self):
        props = self.renderer.GetViewProps()
        return [props.GetItemAsObject(i) for i in range(props.GetNumberOfItems())]

    def _log_gpu_once(self):
        if getattr(self, "_gpu_logged", False):
            return
        self._gpu_logged = True
        from formats import log_note
        try:
            lines = [x.strip() for x in self.rw.ReportCapabilities().splitlines()
                     if x.strip().startswith(("OpenGL vendor", "OpenGL renderer", "OpenGL version"))]
            log_note("graphics: " + "; ".join(lines))
        except Exception:
            pass
        try:
            import gpu_pref
            note = gpu_pref.notice_once(self._perf_gpu())
            if note:
                log_note(note)
                self.message.emit(note)
        except Exception:
            pass

    def _perf_gpu(self) -> str:
        try:
            for line in self.rw.ReportCapabilities().splitlines():
                if "renderer string" in line.lower():
                    return line.split(":", 1)[1].strip()
        except Exception:
            pass
        return "unknown"


def Qt_WaitCursor():
    from PySide6.QtCore import Qt
    return Qt.WaitCursor
