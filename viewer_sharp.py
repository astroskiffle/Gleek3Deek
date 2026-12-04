"""Sharp edges: an outline drawn along the creases and open borders of the model, with its own colour and crease angle.

Not the same as "Edges over shaded" (Shift+W), which draws every triangle edge. This draws only the edges where the surface
bends by more than the chosen angle, plus open borders, so a model reads clearly without the mesh clutter. The lines are
built from the same welded-edge helper the control maps use (`_feature_line_actors`)."""
from __future__ import annotations

from PySide6.QtCore import QTimer

DEFAULT_ANGLE = 30
DEFAULT_COLOR = "#14161a"


class SharpMixin:
    def _sharp_init(self):
        self._sharp_actors: list = []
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

    def _sharp_clear(self):
        for la in getattr(self, "_sharp_actors", []):
            self.renderer.RemoveActor(la)
        self._sharp_actors = []

    def sharp_update(self, render: bool = True):
        """Draw (or remove) the outline for the parts now visible, in their current places."""
        had = bool(getattr(self, "_sharp_actors", None))
        self._sharp_clear()
        if self.sharp_on() and self.actors:
            c = self.sharp_color()
            rgb = tuple(int(c[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
            try:
                lines = self._feature_line_actors(float(self.sharp_angle()), 1)
            except Exception:
                lines = []
            for la in lines:
                p = la.GetProperty()
                p.SetColor(*rgb)
                p.SetLineWidth(1.6)
                m = la.GetMapper()
                m.SetResolveCoincidentTopologyToPolygonOffset()
                m.SetRelativeCoincidentTopologyLineOffsetParameters(-1.0, -66000.0)
                la.UseBoundsOff()
                self.renderer.AddActor(la)
                self._sharp_actors.append(la)
        if render and (had or self._sharp_actors):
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
