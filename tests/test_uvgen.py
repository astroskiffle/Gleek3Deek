"""Automatic UV generation (uvgen): the built-in box method and the xatlas wrapper (against a stand-in module)."""
import sys
import types

import numpy as np
import pytest

import uvgen
import xatlas_worker


@pytest.fixture(autouse=True)
def _xatlas_in_this_process(monkeypatch):
    """The stand-in xatlas module below lives in this process, so these tests run it here; the separate process is
    tested in test_xatlas_process.py."""
    monkeypatch.setattr(uvgen, "run_xatlas",
                        lambda meshes, size, padding, cancel=None: xatlas_worker.run_job(meshes, size, padding))


def cube():
    v = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    f = []
    for q in quads:
        f += [(q[0], q[1], q[2]), (q[0], q[2], q[3])]
    return v, np.array(f)


def sphere(n=24, m=48):
    th = np.linspace(0.1, np.pi - 0.1, n)
    ph = np.linspace(0, 2 * np.pi, m, endpoint=False)
    P = np.array([[np.sin(a) * np.cos(b), np.cos(a), np.sin(a) * np.sin(b)] for a in th for b in ph])
    T = []
    for i in range(n - 1):
        for j in range(m):
            a, b = i * m + j, i * m + (j + 1) % m
            c, d = (i + 1) * m + j, (i + 1) * m + (j + 1) % m
            T += [(a, c, b), (b, c, d)]
    return P, np.array(T)


def uv_area(res):
    t = res["uv"][res["tris"]].astype(float)
    a, b = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    return 0.5 * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])


def check_result(res, pts, tris):
    assert res["tris"].shape == tris.shape
    assert (res["tris"].max() + 1) == len(res["vmap"]) == len(res["uv"])
    assert res["uv"].min() >= 0 and res["uv"].max() <= 1
    # triangle order is kept and every corner still sits at the same place
    assert np.array_equal(res["vmap"][res["tris"]], tris)


def test_box_cube_has_six_islands_no_flips_no_overlap():
    p, t = cube()
    res = uvgen.generate_uvs(p, t, "box", 512, 4)
    check_result(res, p, t)
    assert res["method"] == "box" and res["charts"] == 6
    assert (uv_area(res) > 0).all()                       # none flipped
    assert res["coverage"] < 1.0
    # covered area equals the sum of the triangle areas -> nothing overlaps if it also fits the square
    # raster check: every island is its own rectangle in the packed layout
    n = 512
    grid = np.zeros((n, n), np.int16)
    for tri in res["uv"][res["tris"]]:
        c = tri.mean(0)
        grid[min(int(c[1] * n), n - 1), min(int(c[0] * n), n - 1)] += 1
    assert grid.max() == 1


def test_box_gutter_between_charts():
    p, t = cube()
    res = uvgen.generate_uvs(p, t, "box", 256, 6)
    uv = res["uv"].astype(float) * 256
    # chart rectangles
    boxes = []
    for k in range(0, 12, 2):
        pts = res["uv"][res["tris"][k:k + 2]].reshape(-1, 2).astype(float) * 256
        boxes.append((pts.min(0), pts.max(0)))
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            (a0, a1), (b0, b1) = boxes[i], boxes[j]
            gap_x = max(b0[0] - a1[0], a0[0] - b1[0])
            gap_y = max(b0[1] - a1[1], a0[1] - b1[1])
            assert max(gap_x, gap_y) >= 5.9
    assert uv.min() >= 2.9                                # half a gutter along the border


def test_box_sphere_and_split_vertices_still_join():
    p, t = sphere()
    res = uvgen.generate_uvs(p, t, "box", 1024, 4)
    check_result(res, p, t)
    assert 1 <= res["charts"] <= 12
    # split every vertex (as a mesh with hard normals would be): the charts must not shatter
    p2 = p[t].reshape(-1, 3)
    t2 = np.arange(len(p2)).reshape(-1, 3)
    res2 = uvgen.generate_uvs(p2, t2, "box", 1024, 4)
    assert res2["charts"] == res["charts"]


def test_degenerate_triangles_are_kept_and_reported():
    p, t = cube()
    p = np.vstack([p, [[5, 5, 5]]])
    t = np.vstack([t, [[8, 8, 8], [0, 1, 1]]])
    res = uvgen.generate_uvs(p, t, "box", 512, 4)
    check_result(res, p, t)
    assert res["skipped"] == 2
    assert "zero-area" in uvgen.summary(res)


def test_errors_and_cancel():
    with pytest.raises(uvgen.UVGenError):
        uvgen.generate_uvs(np.zeros((3, 3)), np.empty((0, 3), int))
    with pytest.raises(uvgen.UVGenError):
        uvgen.generate_uvs(np.zeros((3, 3)), np.array([[0, 1, 2]]))      # all degenerate
    p, t = cube()
    with pytest.raises(uvgen.UVGenError, match="cancelled"):
        uvgen.generate_uvs(p, t, "box", cancel=lambda: True)
    with pytest.raises(ValueError):
        uvgen.generate_uvs(p, t, "nonsense")


def test_pack_uses_one_scale_and_fits():
    sizes = np.array([[2.0, 1.0], [1.0, 1.0], [0.5, 3.0], [1.0, 0.2]])
    s, pos = uvgen.pack_charts(sizes, 256, 4)
    assert s > 0
    ext = pos + sizes * s
    assert ext.max() <= 256 and pos.min() >= 2 - 1e-9


def test_xatlas_missing_falls_back_with_a_note(monkeypatch):
    monkeypatch.setitem(sys.modules, "xatlas", None)                    # import raises ImportError
    p, t = cube()
    res = uvgen.generate_uvs(p, t, "xatlas", 256, 4)
    assert res["method"] == "box" and "not installed" in res["note"]
    res = uvgen.generate_uvs(p, t, "auto", 256, 4)
    assert res["method"] == "box" and res["note"] == ""


def _fake_xatlas(reorder=False, texel_units=False):
    m = types.ModuleType("xatlas")

    class Opt:
        pass

    class Atlas:
        def __init__(self):
            self.width = self.height = 64
            self.chart_count = 3

        def add_mesh(self, pos, idx):
            self.pos, self.idx = pos, np.asarray(idx)

        def generate(self, chart_options=None, pack_options=None, verbose=True):
            self.opts = pack_options

        def get_mesh(self, i):
            # every triangle gets its own three vertices, laid out on a grid
            idx = self.idx[::-1] if reorder else self.idx
            n = len(idx)
            vmap = idx.reshape(-1).astype(np.uint32)
            ni = np.arange(n * 3, dtype=np.uint32).reshape(n, 3)
            u = (np.arange(n * 3) % 7) / 8.0
            uv = np.stack([u, u[::-1]], 1).astype(np.float32)
            if texel_units:
                uv = uv * 64
            return vmap, ni, uv
    m.Atlas, m.ChartOptions, m.PackOptions = Atlas, Opt, Opt
    return m


def test_xatlas_wrapper(monkeypatch):
    monkeypatch.setitem(sys.modules, "xatlas", _fake_xatlas())
    p, t = cube()
    res = uvgen.generate_uvs(p, t, "auto", 256, 4)
    check_result(res, p, t)
    assert res["method"] == "xatlas" and res["charts"] == 3 and res["note"] == ""


def test_xatlas_texel_units_are_normalised(monkeypatch):
    monkeypatch.setitem(sys.modules, "xatlas", _fake_xatlas(texel_units=True))
    p, t = cube()
    res = uvgen.generate_uvs(p, t, "xatlas", 256, 4)
    assert res["method"] == "xatlas" and res["uv"].max() <= 1.0


def test_xatlas_trouble_falls_back(monkeypatch):
    monkeypatch.setitem(sys.modules, "xatlas", _fake_xatlas(reorder=True))
    p, t = cube()
    res = uvgen.generate_uvs(p, t, "auto", 256, 4)
    assert res["method"] == "box" and "reordered" in res["note"]
    check_result(res, p, t)


def test_components_without_scipy(monkeypatch):
    """The packaged exe leaves scipy out, so the plain-Python connected-components path must give the same answer."""
    p, t = sphere(12, 24)
    with_scipy = uvgen.generate_uvs(p, t, "box", 512, 4)["charts"]
    monkeypatch.setitem(sys.modules, "scipy", None)
    monkeypatch.setitem(sys.modules, "scipy.sparse", None)
    monkeypatch.setitem(sys.modules, "scipy.sparse.csgraph", None)
    lab, k = uvgen._labels_from_edges(6, np.array([0, 1, 3]), np.array([1, 2, 4]))
    assert k == 3 and lab[0] == lab[1] == lab[2] and lab[3] == lab[4] and lab[5] not in (lab[0], lab[3])
    assert uvgen.generate_uvs(p, t, "box", 512, 4)["charts"] == with_scipy


def test_bake_vertex_colours_blend_and_gutter():
    uv = np.array([[0.25, 0.25], [0.75, 0.25], [0.25, 0.75]])
    tris = np.array([[0, 1, 2]])
    col = np.array([[255, 0, 0], [0, 255, 0], [0, 0, 255]], float)
    img, filled = uvgen.bake_colors(uv, tris, vcol=col, size=64)
    assert img.shape == (64, 64, 3) and img.dtype == np.uint8
    assert 0.1 < filled.mean() < 0.14                       # a triangle of area 0.125 of the square
    # near corner 0 (u=.25, v=.25) the colour is mostly red; row 0 is v = 0
    assert img[17, 17, 0] > 200 and img[17, 17, 1] < 60
    assert img[17, 46, 1] > 200                              # near corner 1
    assert img[46, 17, 2] > 200                              # near corner 2 (higher v = higher row)
    # a gutter of the island colour surrounds it; far away it is the average colour
    edge = int(np.nonzero(filled[:, 17])[0].min())            # first covered row in that column
    assert not filled[edge - 2, 17] and img[edge - 2, 17].tolist() == img[edge, 17].tolist()
    assert img[0, 63].tolist() == img[0, 60].tolist()


def test_bake_flat_triangle_colours_and_big_triangles():
    uv = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
    tris = np.array([[0, 1, 2], [1, 3, 2]])
    img, filled = uvgen.bake_colors(uv, tris, tcol=np.array([[200, 0, 0], [0, 0, 200]], float), size=256)
    assert filled.mean() > 0.99                              # larger than the biggest batch class: painted one by one
    assert img[20, 20, 0] > 190 and img[240, 240, 2] > 190


def test_bake_needs_exactly_one_colour_source():
    uv = np.zeros((3, 2))
    with pytest.raises(ValueError):
        uvgen.bake_colors(uv, np.array([[0, 1, 2]]), size=16)


def _grid_of(res_parts, n=256):
    """How many triangle centres land in each texel, over every part."""
    grid = np.zeros((n, n), np.int16)
    for r in res_parts:
        if r is None:
            continue
        for tri in r["uv"][r["tris"]]:
            c = tri.mean(0)
            grid[min(int(c[1] * n), n - 1), min(int(c[0] * n), n - 1)] += 1
    return grid


def test_atlas_shares_one_square_with_even_density():
    p, t = cube()
    small = (p * 1.0, t)
    big = (p * 3.0 + 10.0, t)                       # three times the size, elsewhere in space
    res = uvgen.generate_atlas([small, None, big], "box", 512, 4)
    assert res["parts"][1] is None and res["method"] == "box"
    for r, (pp, tt) in zip((res["parts"][0], res["parts"][2]), (small, big)):
        check_result(r, pp, tt)
        assert (uv_area(r) > 0).all()
    assert _grid_of(res["parts"]).max() == 1        # nothing from either part overlaps
    # one scale for everything: the big cube's islands are 3x as large as the small one's
    a0 = uv_area(res["parts"][0]).sum()
    a2 = uv_area(res["parts"][2]).sum()
    assert a2 / a0 == pytest.approx(9.0, rel=0.05)
    assert res["charts"] == 12
    assert res["coverage"] == pytest.approx(res["parts"][0]["coverage"] + res["parts"][2]["coverage"])


def test_atlas_errors():
    with pytest.raises(uvgen.UVGenError):
        uvgen.generate_atlas([None, None])
    with pytest.raises(uvgen.UVGenError, match="cancelled"):
        p, t = cube()
        uvgen.generate_atlas([(p, t)], "box", cancel=lambda: True)


def test_atlas_xatlas_wrapper(monkeypatch):
    class Atlas:
        def __init__(self):
            self.width = self.height = 64
            self.chart_count = 5
            self.meshes = []

        def add_mesh(self, pos, idx):
            self.meshes.append(np.asarray(idx))

        def generate(self, chart_options=None, pack_options=None, verbose=True):
            pass

        def get_mesh(self, i):
            idx = self.meshes[i]
            n = len(idx)
            u = (np.arange(n * 3) % 7) / 8.0 + i * 0.01
            return (idx.reshape(-1).astype(np.uint32), np.arange(n * 3, dtype=np.uint32).reshape(n, 3),
                    np.stack([u, u[::-1]], 1).astype(np.float32))
    m = types.ModuleType("xatlas")
    m.Atlas, m.ChartOptions, m.PackOptions = Atlas, type("O", (), {}), type("O", (), {})
    monkeypatch.setitem(sys.modules, "xatlas", m)
    p, t = cube()
    res = uvgen.generate_atlas([(p, t), (p + 5, t)], "auto", 256, 4)
    assert res["method"] == "xatlas" and res["charts"] == 5
    for r, pp in zip(res["parts"], (p, p + 5)):
        check_result(r, pp, t)


def test_bake_two_parts_onto_one_canvas():
    p, t = cube()
    res = uvgen.generate_atlas([(p, t), (p + 5, t)], "box", 128, 3)
    canvas = None
    for k, (r, col) in enumerate(zip(res["parts"], ([255, 0, 0], [0, 0, 255]))):
        tcol = np.tile(np.array(col, float), (len(t), 1))
        canvas = uvgen.bake_colors(r["uv"], r["tris"], tcol=tcol, size=128, canvas=canvas, finish=False)
    img, filled = uvgen.finish_bake(*canvas)
    red = (img[..., 0] > 200) & (img[..., 2] < 50)
    blue = (img[..., 2] > 200) & (img[..., 0] < 50)
    assert red.sum() > 500 and blue.sum() > 500 and not (red & blue).any()


def test_selftest_parser_and_report(capsys):
    import selftest
    a = selftest.build_parser().parse_args(["a.glb", "folder", "--regenerate", "--size", "512"])
    assert a.paths == ["a.glb", "folder"] and a.regenerate and a.size == 512 and a.out == "selftest_out"
    r = selftest.Report()
    r.check("PASS", "one")
    r.check("WARN", "two", "detail")
    r.check("FAIL", "three")
    assert r.counts == {"PASS": 1, "WARN": 1, "FAIL": 1}
    assert r.items[1]["detail"] == "detail" and "[FAIL] three" in capsys.readouterr().out


def test_selftest_wait_stops_when_done_or_timed_out():
    import selftest

    class App:
        def __init__(self):
            self.n = 0

        def processEvents(self):
            self.n += 1
    app = App()
    assert selftest._wait(app, lambda: app.n < 5, 5) is True
    assert selftest._wait(App(), lambda: True, 0.05) is False


def test_orient_charts_mirrors_clockwise_islands():
    import numpy as np
    import uvgen
    # two islands: one counter-clockwise (kept), one clockwise (mirrored about its own box)
    uv = np.array([[0, 0], [.2, 0], [0, .2], [.5, 0], [.5, .2], [.7, 0]], float)
    idx = np.array([[0, 1, 2], [3, 4, 5]])
    out = uvgen._orient_charts(idx, uv)
    a, b, c = out[idx[:, 0]], out[idx[:, 1]], out[idx[:, 2]]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    assert (area > 0).all()
    assert out[3:, 0].min() == 0.5 and out[3:, 0].max() == 0.7


def test_a_non_square_atlas_keeps_the_shape_of_the_surface():
    # xatlas's Python package returns uv / [width, height]: a unit square drawn 200 x 100 px comes back as (1, 1) corners
    px = np.array([[0, 0], [200, 0], [200, 100], [0, 100]], float)
    out = uvgen.square_uvs(px / [200.0, 100.0], 200.0, 100.0)
    assert np.allclose(out, px / 200.0)                                    # 2 : 1 stays 2 : 1, the short side keeps a gap
    assert out.max() == 1.0 and out[:, 1].max() == 0.5
    assert np.allclose(uvgen.square_uvs(px, 200.0, 100.0), px / 200.0)    # builds that return pixels
    assert np.allclose(uvgen.square_uvs(px / 64.0, 0.0, 0.0), px / 64.0)  # no atlas size: left alone


def test_the_generated_cube_has_no_stretch_even_from_a_non_square_atlas(monkeypatch):
    # the stand-in atlas lays every triangle out true to its 3D shape (in pixels), side by side in a long thin atlas;
    # only a correct conversion of the UVs it returns (divided by width and height separately) keeps the stretch at 1
    v, f = cube()
    f = np.asarray(f)

    def fake_run(meshes, size, padding, cancel=None):
        pos, idx = meshes[0]
        pos = np.asarray(pos, np.float64)
        n = len(idx)
        ni = np.arange(n * 3, dtype=np.int64).reshape(n, 3)
        vmap = np.asarray(idx).reshape(-1)
        uv = np.zeros((n * 3, 2))
        for k in range(n):
            a, b, c = (pos[i] for i in np.asarray(idx)[k])
            ab, ac = b - a, c - a
            x = float(np.linalg.norm(ab))
            ux = float(np.dot(ab, ac)) / x
            uy = float(np.linalg.norm(np.cross(ab, ac))) / x
            uv[3 * k:3 * k + 3] = (np.array([[0, 0], [x, 0], [ux, uy]]) + [k * 2.0, 0]) * 100.0      # an isometric copy, 100 px per unit
        w, h = 100.0 * 2.0 * n, 100.0 * 1.0                                 # a long thin atlas in pixels
        return {"meshes": [(vmap, ni, uv / [w, h])], "width": w, "height": h, "charts": n}
    monkeypatch.setattr(uvgen, "have_xatlas", lambda: True)                # without this the box method runs where xatlas is not installed
    monkeypatch.setattr(uvgen, "run_xatlas", fake_run)
    res = uvgen.generate_uvs(v, f, "xatlas", 256, 4)
    from analysis import uv_metrics
    m = uv_metrics(v[res["vmap"]], res["uv"], res["tris"])
    assert np.allclose(m["stretch"], 1.0, atol=1e-6)


def test_the_fast_xatlas_method_asks_the_worker_for_no_chart_rotation(monkeypatch):
    seen = []

    def fake_run(meshes, size, padding, cancel=None, env=None):
        seen.append(env)
        pos, idx = meshes[0]
        n = len(idx)
        ni = np.arange(n * 3, dtype=np.int64).reshape(n, 3)
        return {"meshes": [(np.asarray(idx).reshape(-1), ni, np.random.rand(n * 3, 2))], "width": 1.0, "height": 1.0, "charts": 1}
    monkeypatch.setattr(uvgen, "have_xatlas", lambda: True)
    monkeypatch.setattr(uvgen, "run_xatlas", fake_run)
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    f = np.array([[0, 1, 2], [1, 3, 2]])
    assert "xatlas_fast" in uvgen.METHODS
    assert uvgen.generate_uvs(v, f, "xatlas_fast", 256, 4)["method"] == "xatlas"
    assert uvgen.generate_uvs(v, f, "xatlas", 256, 4)["method"] == "xatlas"
    assert seen == [{"GLEEK_XATLAS_FAST": "1"}, None]
    uvgen.generate_atlas([(v, f)], "xatlas_fast", 256, 4)
    assert seen[-1] == {"GLEEK_XATLAS_FAST": "1"}


def test_the_fast_xatlas_method_without_xatlas_falls_back_to_box(monkeypatch):
    monkeypatch.setattr(uvgen, "have_xatlas", lambda: False)
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    res = uvgen.generate_uvs(v, np.array([[0, 1, 2]]), "xatlas_fast", 256, 4)
    assert res["method"] == "box" and res["note"]


def test_the_worker_turns_chart_rotation_off_for_the_fast_run(monkeypatch):
    import sys
    import types
    import xatlas_worker
    seen = {}

    class PackOptions:
        rotate_charts = True
        resolution = 0
        padding = 0
        bilinear = False
        create_image = True

    class Atlas:
        width = height = 1
        chart_count = 1

        def add_mesh(self, *a):
            pass

        def generate(self, chart_options=None, pack_options=None, verbose=False):
            seen["rotate"] = pack_options.rotate_charts

        def get_mesh(self, i):
            return (np.zeros(3), np.zeros((1, 3)), np.zeros((3, 2)))
    fake = types.SimpleNamespace(Atlas=Atlas, ChartOptions=lambda: object(), PackOptions=PackOptions)
    monkeypatch.setitem(sys.modules, "xatlas", fake)
    xatlas_worker.run_job([(np.zeros((3, 3), np.float32), np.zeros((1, 3), np.uint32))], 256, 4, fast=True)
    assert seen["rotate"] is False
    xatlas_worker.run_job([(np.zeros((3, 3), np.float32), np.zeros((1, 3), np.uint32))], 256, 4)
    assert seen["rotate"] is True
