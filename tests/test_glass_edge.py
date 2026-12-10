"""The glass edge glow (a pale rim on see-through parts): what its shader code does and does not do. The code itself runs on
a GPU, so these tests pin down the rules in its text; the pictures were checked on the lantern model (flame cards and
soot-dark glass) that showed the faults."""
import re

import formats as F


def _code(op=1.0):
    return F.GLASS_EDGE_CODE % {"op": op}


def test_the_rim_judges_a_face_by_how_edge_on_it_is_not_by_which_way_it_points():
    code = _code()
    assert "abs(dot(geN, geV))" in code
    assert "gl_FrontFacing" not in code                  # a face whose normal points away must not read as always edge-on


def test_the_rim_fades_out_on_dark_glass():
    code = _code()
    m = re.search(r"geF \*= smoothstep\(([0-9.]+), ([0-9.]+), dot\(fragOutput0\.rgb, vec3\(", code)
    assert m, "the rim strength must be scaled by the brightness of the glass colour"
    lo, hi = float(m.group(1)), float(m.group(2))
    assert 0.0 < lo < hi <= 0.5                          # black glass gets no rim; ordinary clear glass gets all of it
    assert code.index("geF *= smoothstep") < code.index("fragOutput0.a = max(")       # before the opacity floor and the tint
    assert code.index("geF *= smoothstep") < code.index("mix(fragOutput0.rgb")


def test_the_parts_own_opacity_is_still_applied_first():
    assert _code(0.25).lstrip().startswith("{\n    fragOutput0.a *= 0.2500;")


def test_glowing_parts_are_left_out_of_the_rim():
    import inspect
    import viewer_shading
    src = inspect.getsource(viewer_shading)
    sync = src[src.index("def _glass_sync"):src.index("def set_glass_edge")]
    assert "emissive_expr(a) is None" in sync
