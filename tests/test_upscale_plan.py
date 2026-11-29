"""Batch upscaling: what is safe to upscale, normal-map renormalising, UV hints, and never overwriting a file."""
import numpy as np

import analysis as an
import comfy_actions as ca


def test_upscale_factor_from_model_name():
    assert ca.upscale_factor("4x-UltraSharp.pth") == 4 and ca.upscale_factor("RealESRGAN_x2plus.pth") == 2
    assert ca.upscale_factor("8x_NMKD-Superscale.pth") == 8 and ca.upscale_factor("mystery.pth") == 4


def test_plan_upscale_limits():
    ok = ca.plan_upscale(1024, 1024, 4)
    assert ok["ok"] and (ok["out_w"], ok["out_h"]) == (4096, 4096)
    big = ca.plan_upscale(2048, 2048, 4)                         # 8192: exactly at the limit, allowed but flagged heavy
    assert big["ok"] and any("memory" in n for n in big["notes"])
    over = ca.plan_upscale(4096, 2048, 4)
    assert not over["ok"] and "2×" in over["reason"]
    assert not ca.plan_upscale(8192, 8192, 2)["ok"] and not ca.plan_upscale(8, 8, 4)["ok"]
    assert ca.plan_upscale(4096, 2048, 2)["ok"]                  # the 2x model is the way for big textures


def test_plan_upscale_roles():
    n = ca.plan_upscale(512, 512, 4, "Normal map")
    assert n["renormalize"] and any("re-normalised" in x for x in n["notes"])
    d = ca.plan_upscale(512, 512, 4, "Occlusion / roughness / metallic")
    assert not d["renormalize"] and any("data" in x for x in d["notes"])
    assert ca.plan_upscale(512, 512, 4)["notes"] == []


def test_renormalize_normals():
    arr = np.zeros((2, 2, 3), np.uint8)
    arr[...] = (140, 140, 255)                                    # leans over, and is longer than 1
    out = ca.renormalize_normals(arr)
    v = out.astype(np.float32) / 255 * 2 - 1
    assert np.allclose(np.linalg.norm(v, axis=2), 1.0, atol=0.02)
    flat = np.full((1, 1, 3), 128, np.uint8)                      # near-zero vector becomes straight up
    assert tuple(ca.renormalize_normals(flat)[0, 0]) == (128, 128, 255)
    rgba = np.concatenate([arr, np.full((2, 2, 1), 77, np.uint8)], axis=2)
    assert ca.renormalize_normals(rgba).shape == (2, 2, 4) and ca.renormalize_normals(rgba)[0, 0, 3] == 77


def _info(dens, stretch):
    n = len(dens)
    return {"m": {"dens": np.array(dens, float), "stretch": np.array(stretch, float), "area3": np.ones(n),
                  "valid": np.ones(n, bool)}}


def test_texture_uv_stats_and_hint():
    infos = [_info([1, 1, 1, 1], [1, 1, 1, 1]), _info([0.1, 0.1, 1, 1], [3, 3, 3, 1]), None]
    s = an.texture_uv_stats(infos, [1])
    assert s["tris"] == 4 and s["low_pct"] == 50.0 and s["stretched_pct"] == 75.0
    assert an.texture_uv_stats(infos, [2]) is None and an.texture_uv_stats([None], [0]) is None
    assert "stretched" in ca.uv_hint(s, generative=True) and ca.uv_hint(s, generative=False) == ""
    assert "UV tests" in ca.uv_hint(None, generative=True) and ca.uv_hint(None, generative=False) == ""
    ok = an.texture_uv_stats(infos, [0])
    assert ca.uv_hint(ok, generative=True) == ""


def test_unique_path_never_overwrites(tmp_path):
    p1 = ca.unique_path(str(tmp_path), "a.png")
    open(p1, "w").close()
    p2 = ca.unique_path(str(tmp_path), "a.png")
    assert p2 != p1 and p2.endswith("a_2.png")
    open(p2, "w").close()
    assert ca.unique_path(str(tmp_path), "a.png").endswith("a_3.png")


# ---- UV island mask ----------------------------------------------------------------------------------------------

def test_uv_pixel_triangles_orientation_and_wrapping():
    uv = np.array([[0, 0], [1, 0], [0, 1]], float)
    px = ca.uv_pixel_triangles(uv, np.array([[0, 1, 2]]), 100, 50)
    assert px.shape == (1, 3, 2)
    assert np.allclose(px[0], [[0, 50], [100, 50], [0, 0]])       # V up becomes rows counted from the top
    shifted = ca.uv_pixel_triangles(uv + [3, -2], np.array([[0, 1, 2]]), 100, 50)
    assert np.allclose(shifted[0], px[0])                         # tiled UVs wrap back into the texture
    cross = ca.uv_pixel_triangles(np.array([[0.9, 0.1], [1.1, 0.1], [0.9, 0.3]]), np.array([[0, 1, 2]]), 100, 100)
    assert len(cross) == 2                                        # drawn again on the other side of the edge
    assert len(ca.uv_pixel_triangles(uv, np.empty((0, 3), int), 10, 10)) == 0


def test_dilate_fill_spreads_colour_by_steps():
    img = np.zeros((9, 9, 3), np.uint8)
    img[4, 4] = (200, 10, 20)
    filled = np.zeros((9, 9), bool)
    filled[4, 4] = True
    out, f = ca.dilate_fill(img, filled, 2)
    assert f[4, 6] and f[2, 4] and not f[4, 7] and tuple(out[4, 6]) == (200, 10, 20)
    assert not filled[4, 5]                                       # the input is not changed


def test_blend_into_islands():
    orig = np.zeros((20, 20, 3), np.uint8)
    res = np.full((20, 20, 3), 255, np.uint8)
    mask = np.zeros((20, 20), bool)
    mask[8:12, 8:12] = True
    out = ca.blend_into_islands(orig, res, mask, 3)
    assert (out[8:12, 8:12] == 255).all()                         # inside: edited
    assert (out[8:12, 12:15] == 255).all()                        # gutter: continues the edit
    assert (out[8:12, 15:] == 0).all() and (out[:5] == 0).all()   # beyond the gutter: the original, untouched
    assert (orig == 0).all()                                      # inputs not modified
    with np.testing.assert_raises(ValueError):
        ca.blend_into_islands(orig, res, mask[:5], 3)


def test_default_gutter():
    assert ca.default_gutter(512, 512) == 4 and ca.default_gutter(2048, 1024) == 8 and ca.default_gutter(4096, 4096) == 16


def test_collect_textures_sees_texture_held_by_uv_heatmap():
    class Tex:
        def GetInput(self):
            return None

    class Prop:
        def GetTexture(self, name):
            return None

    class Actor:
        def __init__(self, tex):
            self.t = tex

        def GetTexture(self):
            return self.t

        def GetProperty(self):
            return Prop()

    base = Tex()
    a = Actor(None)                                   # the heatmap removed the actor's texture
    assert an.collect_textures([a]) == []
    found = an.collect_textures([a], {id(a): base})
    assert len(found) == 1 and found[0]["role"] == "Base colour" and found[0]["tex"] is base and found[0]["parts"] == [0]


# ---- tiled edits --------------------------------------------------------------------------------------------------

def test_tile_grid_covers_everything():
    for (w, h, t, o) in [(4096, 4096, 1024, 128), (2048, 1024, 1024, 128), (1500, 700, 1024, 128), (512, 512, 1024, 128),
                         (1025, 1025, 1024, 128)]:
        cover = np.zeros((h, w), int)
        for x0, y0, x1, y1 in ca.tile_grid(w, h, t, o):
            assert 0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h and (x1 - x0) <= t and (y1 - y0) <= t
            cover[y0:y1, x0:x1] += 1
        assert cover.min() >= 1
    assert len(ca.tile_grid(2048, 2048, 1024, 128)) == 9 and len(ca.tile_grid(512, 512, 1024, 128)) == 1


def test_tile_window_ramps_only_toward_neighbours():
    w = ca.tile_window((0, 0, 100, 100), (300, 100), 10)          # left tile of a row: edge left/top/bottom, neighbour right
    assert w[50, 0] == 1 and w[0, 50] == 1 and w[50, 99] < 1 and w[50, 50] == 1
    mid = ca.tile_window((100, 0, 200, 100), (300, 100), 10)
    assert mid[50, 0] < 1 and mid[50, 99] < 1 and mid.min() > 0


def test_box_blur():
    a = np.zeros((9, 9, 1), np.float32)
    a[4, 4] = 81
    b = ca.box_blur(a, 1, passes=1)
    assert abs(float(b.sum()) - 81) < 1e-3 and b[4, 4, 0] == 9 and b[0, 0, 0] == 0
    flat = np.full((6, 7, 3), 5, np.float32)
    assert np.allclose(ca.box_blur(flat, 3), 5, atol=1e-4)           # edges repeat, so a flat picture stays flat


def test_assemble_identity_keeps_detail():
    rng = np.random.default_rng(1)
    img = rng.integers(0, 255, (96, 128, 3), dtype=np.uint8)
    grid = ca.tile_grid(128, 96, 64, 16)
    tiles = [(b, img[b[1]:b[3], b[0]:b[2]]) for b in grid]
    out = ca.assemble_tiles(img, tiles, 16, 8)
    assert np.abs(out.astype(int) - img.astype(int)).max() <= 1


def test_assemble_removes_seams_between_tiles():
    ref = np.full((64, 128, 3), 100, np.uint8)                       # the overview: even grey
    grid = ca.tile_grid(128, 64, 64, 16)
    tiles = [(b, np.full((b[3] - b[1], b[2] - b[0], 3), 60 if i == 0 else 160, np.uint8)) for i, b in enumerate(grid)]
    out = ca.assemble_tiles(ref, tiles, 16, 16)                       # each tile alone is far from the overview
    assert out.std() < 2 and abs(float(out.mean()) - 100) < 2


def test_assemble_untouched_tiles_use_the_overview():
    ref = np.full((64, 128, 3), 77, np.uint8)
    grid = ca.tile_grid(128, 64, 64, 16)
    out = ca.assemble_tiles(ref, [(b, None) for b in grid], 16, 8)
    assert (out == 77).all()


def test_tile_needed():
    mask = np.zeros((100, 100), bool)
    mask[10, 10] = True
    assert ca.tile_needed((0, 0, 50, 50), mask, 0) and not ca.tile_needed((60, 60, 100, 100), mask, 0)
    assert ca.tile_needed((20, 0, 50, 50), mask, 12) and not ca.tile_needed((20, 0, 50, 50), mask, 5)


def test_box_blur_wrap_mode():
    a = np.zeros((1, 8, 1), np.float32)
    a[0, 0, 0] = 8
    b = ca.box_blur(a, 1, passes=1, mode="wrap")
    assert b[0, 7, 0] > 0 and abs(float(b.sum()) - 8) < 1e-3          # the blur wraps round to the other side
