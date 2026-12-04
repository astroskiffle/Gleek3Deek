"""Turn model: a per-file quarter-turn (90°) about X, Y or Z, for models saved with another up axis.

The turn is a signed permutation matrix (9 small integers) kept per file next to the Y-up / Z-up choice. It is applied
to the loaded actors through their user matrix, about the centre of the model, so the viewer, the thumbnails and the
exporters-from-view all see the same orientation. The file itself is never changed."""
import hashlib
import os

IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1)
AXES = ("X", "Y", "Z")


def quarter(axis: str, k: int = 1) -> tuple:
    """Rotation by k quarter-turns (counter-clockwise looking down the axis towards the origin)."""
    k %= 4
    r = IDENTITY
    for _ in range(k):
        r = mul(_step(axis), r)
    return r


def _step(axis: str) -> tuple:
    if axis == "X":
        return (1, 0, 0, 0, 0, -1, 0, 1, 0)
    if axis == "Y":
        return (0, 0, 1, 0, 1, 0, -1, 0, 0)
    return (0, -1, 0, 1, 0, 0, 0, 0, 1)


def mul(a: tuple, b: tuple) -> tuple:
    """a · b for 3×3 matrices stored row by row."""
    return tuple(sum(a[i * 3 + k] * b[k * 3 + j] for k in range(3)) for i in range(3) for j in range(3))


def parse(text) -> tuple:
    try:
        v = tuple(int(x) for x in str(text).split(","))
    except ValueError:
        return IDENTITY
    if len(v) != 9 or any(x not in (-1, 0, 1) for x in v):
        return IDENTITY
    for r in range(3):                                   # a real turn has exactly one ±1 in every row and column
        if sum(abs(v[r * 3 + c]) for c in range(3)) != 1 or sum(abs(v[c * 3 + r]) for c in range(3)) != 1:
            return IDENTITY
    return v


def encode(rot: tuple) -> str:
    return ",".join(str(x) for x in rot)


def about_centre(rot: tuple, centre) -> list:
    """The 4×4 (row-major, 16 numbers) that turns by `rot` about `centre`."""
    out = []
    for i in range(3):
        t = centre[i] - sum(rot[i * 3 + j] * centre[j] for j in range(3))
        out += [float(rot[i * 3 + j]) for j in range(3)] + [float(t)]
    return out + [0.0, 0.0, 0.0, 1.0]


def apply_to_actors(actors, rot: tuple, centre=None):
    """Compose the turn in front of every actor's user matrix (and of its remembered file placement)."""
    if rot == IDENTITY or not actors:
        return
    from vtkmodules.vtkCommonMath import vtkMatrix4x4
    if centre is None:
        lo = [1e300] * 3
        hi = [-1e300] * 3
        for a in actors:
            b = a.GetBounds()
            if b is None or b[0] > b[1]:
                continue
            for i in range(3):
                lo[i] = min(lo[i], b[2 * i])
                hi[i] = max(hi[i], b[2 * i + 1])
        if lo[0] > hi[0]:
            return
        centre = [(lo[i] + hi[i]) / 2.0 for i in range(3)]
    flat = about_centre(rot, centre)
    t = vtkMatrix4x4()
    for i in range(4):
        for j in range(4):
            t.SetElement(i, j, flat[i * 4 + j])
    for a in actors:
        old = a.GetUserMatrix()
        new = vtkMatrix4x4()
        vtkMatrix4x4.Multiply4x4(t, old if old is not None else vtkMatrix4x4(), new)
        a.SetUserMatrix(new)
        base = getattr(a, "_orig_um", None)
        if base is not None:
            m = vtkMatrix4x4()
            for i in range(4):
                for j in range(4):
                    m.SetElement(i, j, base[i * 4 + j])
            n2 = vtkMatrix4x4()
            vtkMatrix4x4.Multiply4x4(t, m, n2)
            a._orig_um = [n2.GetElement(i, j) for i in range(4) for j in range(4)]


class TurnStore:
    """Remembers each file's turn, keyed by path like the up-axis choice."""

    def __init__(self, settings_fn):
        self._fn = settings_fn

    @staticmethod
    def _key(path: str) -> str:
        return "turn/" + hashlib.sha1(os.path.normcase(path).encode("utf-8", "replace")).hexdigest()[:20]

    def get(self, path: str) -> tuple:
        return parse(self._fn().value(self._key(path), "")) if path else IDENTITY

    def set(self, path: str, rot: tuple):
        if rot == IDENTITY:
            self._fn().remove(self._key(path))
        else:
            self._fn().setValue(self._key(path), encode(rot))
