"""glTF sampler edge handling for the path tracer: a texture that is scaled and clamped (the watch back plate) must not tile."""
import numpy as np

import formats
import pt_core
from pt_core import PtMesh


def _doc(wrap_s=None, wrap_t=None):
    sm = {}
    if wrap_s is not None:
        sm["wrapS"] = wrap_s
    if wrap_t is not None:
        sm["wrapT"] = wrap_t
    return {"textures": [{"source": 0, "sampler": 0}, {"source": 1}], "samplers": [sm]}


def _mat(index=0):
    return {"pbrMetallicRoughness": {"baseColorTexture": {"index": index}}}


def test_clamp_and_mirror_are_reported_and_repeat_is_not():
    assert formats.uv_wraps(_mat(), _doc(33071, 33071)) == {"base": "clamp"}
    assert formats.uv_wraps(_mat(), _doc(33648, 33648)) == {"base": "mirror"}
    assert formats.uv_wraps(_mat(), _doc(10497, 10497)) is None
    assert formats.uv_wraps(_mat(), _doc()) is None              # a sampler with no wrap modes: glTF says repeat
    assert formats.uv_wraps(_mat(1), _doc(33071, 33071)) is None  # a texture with no sampler repeats
    assert formats.uv_wraps({}, _doc(33071, 33071)) is None


def test_mixed_modes_fall_back_to_clamp():
    assert formats.uv_wraps(_mat(), _doc(33071, 10497)) == {"base": "clamp"}


def test_bad_documents_do_not_raise():
    assert formats.uv_wraps(_mat(), {}) is None
    assert formats.uv_wraps(_mat(5), _doc(33071, 33071)) is None


def _mesh(**kw):
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
    f = np.array([[0, 1, 2]], np.int32)
    return PtMesh(name="p", verts=v, faces=f, base_rgb=(0.8, 0.8, 0.8), base_tex=np.zeros((4, 4, 3), np.uint8), **kw)


def test_bsdf_passes_wrap_only_where_set():
    calls = []

    def tex(arr, name, mode, raw=False, xf=None, wrap=None):
        calls.append((name, xf, wrap))
        return {"type": "bitmap"}
    pt_core.bsdf_dict(_mesh(uv_wrap={"base": "clamp"}), tex)
    assert calls[0][0] == "base" and calls[0][2] == "clamp"
    calls.clear()
    pt_core.bsdf_dict(_mesh(), lambda arr, name, mode, raw=False, xf=None: calls.append(name) or {"type": "bitmap"})
    assert calls == ["base"]                                      # a tracer that doesn't know `wrap` is still called the old way


def test_wrap_keeps_parts_from_merging():
    a, b = _mesh(uv_wrap={"base": "clamp"}), _mesh()
    out = pt_core.merge_same_material([a, b])
    assert len(out) == 2
