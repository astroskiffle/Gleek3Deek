"""Exploded view: the parts of a model move apart from the model's centre, so an assembly can be looked into.

Each part moves along the line from the centre of the whole model to the centre of that part, by the same fraction of
that distance. The offset is kept in the actor's position, which is applied before its user matrix (the Z-up fix and
moved parts), so the parts separate the same way in either orientation. The mesh data is never touched."""
from __future__ import annotations

EXPLODE_REACH = 1.5            # at 100 % a part's distance from the centre has grown by this much (1.0 = doubled)


def explode_offsets(centres, factor: float, reach: float = EXPLODE_REACH) -> list:
    """The offset of every part for an explode `factor` of 0..1: (centre of the part - centre of the model) * factor * reach.
    `centres` are the part centres; the model centre is the mean of the extremes (the middle of the box around them all)."""
    if not centres:
        return []
    lo = [min(c[i] for c in centres) for i in range(3)]
    hi = [max(c[i] for c in centres) for i in range(3)]
    mid = [(lo[i] + hi[i]) / 2.0 for i in range(3)]
    k = float(factor) * reach
    return [tuple((c[i] - mid[i]) * k for i in range(3)) for c in centres]


class ExplodeMixin:
    def _explode_init(self):
        self.explode = 0.0

    def _part_centres(self) -> list:
        """The centre of each part in the model's own coordinates (before any position or matrix)."""
        out = []
        for a in self.actors:
            try:
                b = a.GetMapper().GetBounds()
                out.append(((b[0] + b[1]) / 2.0, (b[2] + b[3]) / 2.0, (b[4] + b[5]) / 2.0))
            except Exception:
                out.append((0.0, 0.0, 0.0))
        return out

    def can_explode(self) -> bool:
        return len(self.actors) > 1

    def set_explode(self, factor: float, render: bool = True):
        """Move the parts apart (0 = together, 1 = fully apart). Works on every part, hidden ones included."""
        factor = max(0.0, min(1.0, float(factor)))
        if not self.can_explode():
            factor = 0.0
        if factor > 0 and getattr(self, "measure_on", False):
            self.set_measure_mode(False)              # distances would be measured between moved parts
            self.message.emit("Measure turned off: it measures the model as it is, not exploded")
        self.explode = factor
        offs = explode_offsets(self._part_centres(), factor)
        for a, o in zip(self.actors, offs or [(0, 0, 0)] * len(self.actors)):
            a.SetPosition(*o)
        self._sync_ground()
        self._sync_floor()
        self._sync_shadow()
        self._pwire_update(render=False)
        if render:
            self.rw.Render()
