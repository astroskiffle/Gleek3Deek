"""OBJ files that switch material very often (a terrain written tile by tile): joined into few parts, each with its own points only."""
import numpy as np
import pytest

try:
    from vtkmodules.util import numpy_support
    from vtkmodules.vtkIOImport import vtkOBJImporter
    REAL = isinstance(vtkOBJImporter, type) and vtkOBJImporter.__module__.startswith("vtkmodules")
except Exception:
    REAL = False
needs_vtk = pytest.mark.skipif(not REAL, reason="needs the real VTK")


def _tiles(tmp_path, n, line="", normals=False, loose=0, mats=3):
    """n separate squares; the material changes at every one. `line` is a pattern for an 'o' or 'g' line before each."""
    out = ["mtllib t.mtl"]
    for i in range(n):
        x = 2 * i
        if line:
            out.append(line % i)
        for k, (u, v) in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
            out += [f"v {x + u} {v} {i % 5}", f"vt {u} {v}"] + ([f"vn 0 {k % 2} {1 - k % 2}"] if normals else [])
        out.append(f"usemtl M{i % mats}")
        c = [4 * i + k for k in (1, 2, 3, 4)]
        out.append("f " + " ".join("/".join([str(q)] * (3 if normals else 2)) for q in c))
    out += [f"v 0 0 {50 + i}\nvt 0 0" + ("\nvn 0 0 1" if normals else "") for i in range(loose)]
    (tmp_path / "t.obj").write_text("\n".join(out) + "\n")
    (tmp_path / "t.mtl").write_text("".join(f"newmtl M{i}\nKd {0.2 * (i + 1):.1f} 0.5 0.5\n" for i in range(mats)))
    return str(tmp_path / "t.obj")


def _pd(a):
    return a.GetMapper().GetInput()


def _corners(actors):
    """Every face as (material colour, its corners with texture coordinate and normal), in no order: what is drawn."""
    faces = []
    for a in actors:
        pd, col = _pd(a), tuple(round(c, 3) for c in a.GetProperty().GetColor())
        P = numpy_support.vtk_to_numpy(pd.GetPoints().GetData())
        extra = [numpy_support.vtk_to_numpy(x) for x in (pd.GetPointData().GetTCoords(), pd.GetPointData().GetNormals()) if x is not None]
        off = numpy_support.vtk_to_numpy(pd.GetPolys().GetOffsetsArray())
        con = numpy_support.vtk_to_numpy(pd.GetPolys().GetConnectivityArray())
        for s, e in zip(off[:-1], off[1:]):
            faces.append((col, tuple(tuple(np.concatenate([P[i]] + [x[i] for x in extra]).round(4).tolist()) for i in con[s:e])))
    return sorted(faces)


def _load(path, monkeypatch=None, untouched=False):
    import formats
    if untouched:
        monkeypatch.setattr(formats, "tidy_obj_parts", lambda actors, *a, **k: actors)
    return formats.load_scene(path)


@needs_vtk
@pytest.mark.parametrize("normals", [False, True])
def test_many_switches_are_joined_and_nothing_else_changes(tmp_path, monkeypatch, normals):
    path = _tiles(tmp_path, 300, normals=normals)
    new = _load(path)
    assert len(new) == 3
    assert sum(a._faces for a in new) == 300 and sum(a._verts for a in new) == 1200
    assert all((_pd(a).GetPointData().GetNormals() is not None) == normals for a in new)
    old = _load(path, monkeypatch, untouched=True)
    assert len(old) == 300 and sum(a._verts for a in old) == 300 * 1200          # what the importer does by itself
    assert _corners(new) == _corners(old)


@needs_vtk
def test_a_few_switches_stay_apart_but_count_their_own_points(tmp_path):
    parts = _load(_tiles(tmp_path, 6))
    assert [(a._faces, a._verts) for a in parts] == [(1, 4)] * 6


@needs_vtk
@pytest.mark.parametrize("line", ["o tile%d", "g tile%d"])
def test_named_objects_are_never_joined(tmp_path, line):
    parts = _load(_tiles(tmp_path, 300, line=line))
    assert [(a._faces, a._verts) for a in parts] == [(1, 4)] * 300


@needs_vtk
def test_loose_points_are_kept_once(tmp_path):
    parts = _load(_tiles(tmp_path, 300, loose=7))
    assert sorted(a._verts for a in parts) == [400, 400, 407]


@needs_vtk
def test_the_materials_maps_still_find_their_parts(tmp_path):
    path = _tiles(tmp_path, 300)
    (tmp_path / "t.mtl").write_text("newmtl M0\nKd 1 0 0\nPr 0.25\nnewmtl M1\nKd 0 1 0\nPr 0.5\nnewmtl M2\nKd 0 0 1\nPr 0.75\n")
    got = {tuple(round(c) for c in a.GetProperty().GetColor()): a._pbr[1] for a in _load(path)}
    assert got == {(1, 0, 0): 0.25, (0, 1, 0): 0.5, (0, 0, 1): 0.75}


def test_switches_know_their_object():
    from formats import obj_part_switches
    assert obj_part_switches(b"usemtl A\r\no x\ng q\nusemtl B c\r\nf 1 2 3\no y\nusemtl A\n") == [(0, "A"), (1, "B c"), (2, "A")]
    assert obj_part_switches(b"g x\nusemtl A\ng y\nusemtl A") == [(1, "A"), (2, "A")]


@pytest.mark.parametrize("face,ok", [
    (b"f 1/1 2/2 3/3", True), (b"f  1/1/1 2/2/2 3/3/3 \r", True), (b"f 1/1/ 2/2/ 3/3/", True), (b"f 1/1 2/2 3", False),
    (b"f 1//1 2//2 3//3", False), (b"f 1 2 3", False), (b"f -3/-3 -2/-2 -1/-1", False), (b"f 1/1 2//2 3/3\r", False)])
def test_the_quick_look_for_faces_without_texture_coordinates(face, ok):
    from formats import _obj_faces_all_have_uv
    good = b"\nf 1/1 2/2 3/3"
    assert _obj_faces_all_have_uv(b"v 0 0 0" + good + b"\n" + face + good + b"\n") is ok
    assert _obj_faces_all_have_uv(b"v 0 0 0" + good * 90000 + b"\n" + face) is ok            # past the first 1 MB piece
