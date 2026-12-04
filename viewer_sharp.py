"""Sharp edges: an outline drawn along the creases and open borders of the model, with its own colour and crease angle.

Not the same as "Edges over shaded" (Shift+W), which draws every triangle edge. This draws only the edges where the surface
bends by more than the chosen angle, plus open borders, so a model reads clearly without the mesh clutter. The lines are
built from the same welded-edge helper the control maps use (`_feature_line_actors`)."""
from __future__ import annotations

import time

import numpy as np
from PySide6.QtCore import QTimer
from vtkmodules.vtkCommonDataModel import vtkPolyData

from formats import _log_size, _mapper_data, _shader_error_since
from viewer_maps import feature_edges_of

SYNC_FACES = 150_000        # a model with fewer new faces than this is outlined on the spot; bigger ones a few parts at a time
SLICE_SECONDS = 0.04     # a big model is outlined a few parts at a time, this long between visits to the event loop


FADE_VERTEX_DEC = "//VTK::PositionVC::Dec\nout float gkSharpW;\n"
FADE_VERTEX_IMPL = "//VTK::PositionVC::Impl\ngkSharpW = gl_Position.w;\n"
FADE_FRAG_DEC = "//VTK::Light::Dec\nin float gkSharpW;\n"
# Distance from the camera: for a perspective view the clip-space w is exactly that; for an orthographic one it is rebuilt from the
# depth and the clipping range. The line is darkened from nothing at the nearest point of the model to `uK` at the farthest.
FADE_FRAG_IMPL = """
  float gkD = uOrtho > 0.5 ? uNear + gl_FragCoord.z * (uFar - uNear) : gkSharpW;
  float gkT = clamp((gkD - uD0) / max(uD1 - uD0, 1e-6), 0.0, 1.0);
  fragOutput0 = vec4((ambientColor + diffuseColor) * (1.0 - uK * gkT), opacity);
"""

DEFAULT_ANGLE = 30
DEFAULT_FADE = 60
DEFAULT_COLOR = "#14161a"


class SharpMixin:
    def _sharp_init(self):
        self._sharp_actors: list = []
        self._sharp_cache: dict = {}                      # id(actor) -> ((mesh id, points, faces, angle), outline)
        self._sharp_gen = 0
        self._sharp_fade_broken = False
        self._sharp_cam_hooked = None
        self._sharp_pending = None
        self._sharp_poll = QTimer(self)
        self._sharp_poll.setInterval(5)
        self._sharp_poll.timeout.connect(self._sharp_poll_tick)
        self._sharp_timer = QTimer(self)
        self._sharp_timer.setSingleShot(True)
        self._sharp_timer.setInterval(160)               # the angle slider is dragged: rebuild when it rests
        self._sharp_timer.timeout.connect(lambda: self.sharp_update())

    def sharp_on(self) -> bool:
        return str(self.settings.value("sharp_on", "false")).lower() in ("1", "true")

    def sharp_angle(self) -> int:
        try:
            return max(5, min(85, int(self.settings.value("sharp_angle", DEFAULT_ANGLE))))
        except (TypeError, ValueError):
            return DEFAULT_ANGLE

    def sharp_color(self) -> str:
        c = str(self.settings.value("sharp_color", DEFAULT_COLOR))
        return c if len(c) == 7 and c.startswith("#") else DEFAULT_COLOR

    def sharp_fade(self) -> bool:
        return str(self.settings.value("sharp_fade", "false")).lower() in ("1", "true")

    def sharp_fade_strength(self) -> int:
        try:
            return max(5, min(95, int(self.settings.value("sharp_fade_strength", DEFAULT_FADE))))
        except (TypeError, ValueError):
            return DEFAULT_FADE

    def _sharp_clear(self):
        for la in getattr(self, "_sharp_actors", []):
            self.renderer.RemoveActor(la)
        self._sharp_actors = []

    def sync_sharp_ui(self):
        """Bring the menu tick and the Scene panel's tick box in line with the saved switch."""
        for act in (self.act_sharp,):
            if act.isChecked() != self.sharp_on():
                act.blockSignals(True)
                act.setChecked(self.sharp_on())
                act.blockSignals(False)
        if self._scene_panel is not None:
            self._scene_panel.sync()

    def sharp_forget(self):
        """A new model: drop the outlines kept for the old one and stop any build still running."""
        self._sharp_gen += 1
        self._sharp_cache = {}
        self._sharp_pending = None
        self._sharp_poll.stop()

    def _sharp_parts(self):
        out = []
        for a in self.actors:
            if not a.GetVisibility() or a.GetMapper() is None:
                continue
            ds = _mapper_data(a.GetMapper())
            if ds is not None and isinstance(ds, vtkPolyData) and ds.GetNumberOfPolys() > 0:
                out.append((a, ds))
        return out

    def sharp_update(self, render: bool = True):
        """Draw (or remove) the outline for the parts now visible, in their current places. Outlines already built are
        reused (moving or hiding parts costs nothing); a big model is built on worker threads so the window stays alive."""
        had = bool(getattr(self, "_sharp_actors", None))
        self._sharp_clear()
        self._sharp_gen += 1
        self._sharp_pending = None
        self._sharp_poll.stop()
        if self.sharp_on() and self.actors:
            angle = float(self.sharp_angle())
            have, todo = [], []
            for a, ds in self._sharp_parts():
                stamp = (ds.__this__, ds.GetNumberOfPoints(), ds.GetNumberOfPolys(), angle)   # (the render touches the mesh time)
                hit = self._sharp_cache.get(id(a))
                if hit is not None and hit[0] == stamp:
                    have.append((a, hit[1]))
                else:
                    todo.append((a, ds, stamp))
            if not todo:
                self._sharp_show(have)
            elif sum(ds.GetNumberOfPolys() for _a, ds, _s in todo) <= SYNC_FACES:
                for a, ds, stamp in todo:
                    try:
                        edges = feature_edges_of(ds, angle)
                    except Exception:
                        edges = None
                    self._sharp_cache[id(a)] = (stamp, edges)
                    have.append((a, edges))
                self._sharp_show(have)
            else:
                self._sharp_build_async(have, todo, angle)
                return
        if render and (had or self._sharp_actors):
            self._sharp_render()

    def _sharp_show(self, pairs):
        c = self.sharp_color()
        rgb = tuple(int(c[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
        fade = self.sharp_fade() and not getattr(self, "_sharp_fade_broken", False)
        for a, edges in pairs:
            if edges is None:
                continue
            la = self._line_actor(a, edges, 1)
            p = la.GetProperty()
            p.SetColor(*rgb)
            p.SetLineWidth(1.6)
            m = la.GetMapper()
            m.SetResolveCoincidentTopologyToPolygonOffset()
            m.SetRelativeCoincidentTopologyLineOffsetParameters(-1.0, -66000.0)
            la.UseBoundsOff()
            if fade:
                sp = la.GetShaderProperty()
                sp.AddVertexShaderReplacement("//VTK::PositionVC::Dec", True, FADE_VERTEX_DEC, False)
                sp.AddVertexShaderReplacement("//VTK::PositionVC::Impl", True, FADE_VERTEX_IMPL, False)
                sp.AddFragmentShaderReplacement("//VTK::Light::Dec", True, FADE_FRAG_DEC, False)
                sp.AddFragmentShaderReplacement("//VTK::Light::Impl", True, FADE_FRAG_IMPL, False)
            self.renderer.AddActor(la)
            self._sharp_actors.append(la)
        if fade and self._sharp_actors:
            self._sharp_hook_camera()
            self._sharp_fade_update()

    def _sharp_build_async(self, have, todo, angle):
        """A big model: outline it a few parts at a time between visits to the event loop, so the window keeps answering.
        (VTK holds Python's lock while it works, so worker threads would not help; slices do.)"""
        self._sharp_pending = {"gen": self._sharp_gen, "pairs": list(have), "todo": list(todo), "angle": angle,
                               "total": len(todo)}
        self.message.emit(f"Building the sharp edges ({len(todo)} parts) \u2026")
        self._sharp_poll.start()

    def _sharp_poll_tick(self):
        pend = self._sharp_pending
        if pend is None or pend["gen"] != self._sharp_gen or not self.isVisible():
            self._sharp_pending = None
            self._sharp_poll.stop()
            return
        t0 = time.perf_counter()
        while pend["todo"] and time.perf_counter() - t0 < SLICE_SECONDS:
            a, ds, stamp = pend["todo"].pop(0)
            try:
                edges = feature_edges_of(ds, pend["angle"])
            except Exception:
                edges = None
            self._sharp_cache[id(a)] = (stamp, edges)
            pend["pairs"].append((a, edges))
        if pend["todo"]:
            done = pend["total"] - len(pend["todo"])
            self.message.emit(f"Building the sharp edges ({done} of {pend['total']} parts) \u2026")
            return
        self._sharp_poll.stop()
        self._sharp_pending = None
        self._sharp_clear()
        if self.sharp_on():
            self._sharp_show(pend["pairs"])
        self.message.emit("Sharp edges ready")
        self._sharp_render()

    def _sharp_hook_camera(self):
        if getattr(self, "_sharp_cam_hooked", None) is None:
            self._sharp_cam_hooked = self.renderer.GetActiveCamera()
            self._sharp_cam_hooked.AddObserver("ModifiedEvent", lambda *a: self._sharp_fade_update())

    def _sharp_fade_update(self):
        """Hand the shader the nearest and farthest distance of the model from the camera (and the strength). Cheap: a few numbers,
        no rebuilding; it runs whenever the camera moves."""
        if not self._sharp_actors or not self.actors or not self.sharp_fade():
            return
        try:
            cam = self.renderer.GetActiveCamera()
            lo, hi = self._model_bounds()
            pos = np.array(cam.GetPosition())
            fp = np.array(cam.GetFocalPoint())
            d = fp - pos
            n = np.linalg.norm(d)
            if n < 1e-12:
                return
            d /= n
            corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
            depth = (corners - pos) @ d
            near, far = cam.GetClippingRange()
            vals = {"uD0": float(depth.min()), "uD1": float(depth.max()), "uK": self.sharp_fade_strength() / 100.0,
                    "uOrtho": 1.0 if cam.GetParallelProjection() else 0.0, "uNear": float(near), "uFar": float(far)}
            self._sharp_fade_vals = vals                    # (the uniforms cannot be read back from Python)
            for la in self._sharp_actors:
                u = la.GetShaderProperty().GetFragmentCustomUniforms()
                for k, val in vals.items():
                    u.SetUniformf(k, val)
        except Exception:
            pass

    def _sharp_render(self):
        """Render; if the GPU refuses the fade shader, go back to flat lines for good (this session)."""
        pos = _log_size()
        self.rw.Render()
        if self._sharp_actors and self.sharp_fade() and not getattr(self, "_sharp_fade_broken", False) \
                and _shader_error_since(pos):
            self._sharp_fade_broken = True
            self.message.emit("This graphics card refused the distance fade; the sharp edges are drawn flat")
            self.sharp_update()

    def set_sharp_fade(self, on: bool):
        self.settings.setValue("sharp_fade", "true" if on else "false")
        if self.sharp_on():
            self.sharp_update()

    def set_sharp_fade_strength(self, pct: int):
        self.settings.setValue("sharp_fade_strength", int(pct))
        self._sharp_fade_update()
        if self.sharp_on() and self.sharp_fade() and self._sharp_actors:
            self.rw.Render()

    def set_sharp(self, on: bool):
        self.settings.setValue("sharp_on", "true" if on else "false")
        self.sharp_update()

    def set_sharp_angle(self, deg: int):
        self.settings.setValue("sharp_angle", int(deg))
        if self.sharp_on():
            self._sharp_timer.start()

    def set_sharp_color(self, color: str):
        self.settings.setValue("sharp_color", color)
        if self.sharp_on():
            self.sharp_update()
