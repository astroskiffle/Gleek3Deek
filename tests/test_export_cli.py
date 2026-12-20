"""export_cli.py: converting a model to STL/OBJ/GLB/PLY from the command line, no window. The actual scene/mesh writers
are exercised elsewhere (test_export_obj.py, test_export_separate.py); here the loader and writers are stand-ins, so
these tests are about export_cli's own argument handling, routing and output, not about VTK itself."""
import io
import json
import types
from contextlib import redirect_stderr, redirect_stdout

import pytest

import analysis_model
import exporters
import export_cli
import formats


def actor(name, path=None, cad=False):
    return types.SimpleNamespace(_name=name, _path=path, _cad=cad)


def go(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = export_cli.run(argv)
        except SystemExit as e:                     # argparse itself refuses (e.g. an unknown --format choice)
            code = e.code
    return code, out.getvalue(), err.getvalue()


def last_json(out):
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    return None


@pytest.fixture
def model(tmp_path):
    m = tmp_path / "widget.glb"
    m.write_bytes(b"x")
    return m


@pytest.fixture
def stub(monkeypatch):
    """A scene with two named parts, and writers that just drop a small file and report made-up stats."""
    calls = {}

    def load_scene(path):
        return [actor("Body"), actor("Lid")]
    monkeypatch.setattr(formats, "load_scene", load_scene)

    def snapshot_export_scene(actors, only=None, origin="keep", up=1, full_textures=False):
        calls["scene"] = dict(only=only, origin=origin, up=up, full_textures=full_textures)
        n = len(actors) if only is None else len(only)
        return ([{"name": "p"}] * n, {0: {"name": "m"}} if n else {})
    monkeypatch.setattr(exporters, "snapshot_export_scene", snapshot_export_scene)

    def write_glb_scene(parts, materials, path, write_materials=True):
        calls["write_materials"] = write_materials
        open(path, "wb").write(b"glTF")
        return {"objects": len(parts), "faces": 10 * len(parts), "materials": len(materials) if write_materials else 0,
                "textures": 1 if write_materials and materials else 0, "uvs": True, "colors": False}
    monkeypatch.setattr(exporters, "write_glb_scene", write_glb_scene)

    def write_obj_scene(parts, materials, path, write_materials=True, **kw):
        calls["write_materials"] = write_materials
        open(path, "w").write("o p\n")
        return {"objects": len(parts), "faces": 10 * len(parts), "materials": len(materials) if write_materials else 0,
                "textures": 0, "uvs": True, "colors": False}
    monkeypatch.setattr(exporters, "write_obj_scene", write_obj_scene)

    def snapshot_export_parts(actors, only=None, origin="keep", up=1):
        n = len(actors) if only is None else len(only)
        return [{"name": "p"}] * n
    monkeypatch.setattr(analysis_model, "snapshot_export_parts", snapshot_export_parts)

    def build_export_polydata(parts, keep, normals=False, keep_layout=False):
        n_in = 100 * len(parts)
        n_out = n_in if keep is None else max(1, int(n_in * keep))
        return ("mesh", n_in, n_out)
    monkeypatch.setattr(analysis_model, "build_export_polydata", build_export_polydata)

    def write_mesh(mesh, path, kind, binary):
        open(path, "wb" if binary else "w").write(b"m" if binary else "m")
    monkeypatch.setattr(analysis_model, "write_mesh", write_mesh)

    return calls


def test_no_such_model_is_refused(tmp_path):
    code, _out, err = go([str(tmp_path / "missing.glb"), "--out", str(tmp_path / "o"), "--format", "stl"])
    assert code == 2 and "no such file" in err


def test_bad_format_is_refused(model, tmp_path):
    code, _out, err = go([str(model), "--out", str(tmp_path / "o"), "--format", "fbx"])
    assert code == 2


def test_simplify_out_of_range_is_refused(model, tmp_path):
    code, _out, err = go([str(model), "--out", str(tmp_path / "o"), "--format", "stl", "--simplify", "0"])
    assert code == 2 and "1 to 100" in err
    code, _out, err = go([str(model), "--out", str(tmp_path / "o"), "--format", "stl", "--simplify", "150"])
    assert code == 2


def test_glb_rejects_simplify(model, tmp_path):
    code, _out, err = go([str(model), "--out", str(tmp_path / "o"), "--format", "glb", "--simplify", "50"])
    assert code == 2 and "glb" in err and "simplify" in err


def test_glb_uses_the_scene_writer_with_materials_by_default(model, tmp_path, stub):
    out_dir = tmp_path / "o"
    code, out, _err = go([str(model), "--out", str(out_dir), "--format", "glb"])
    assert code == 0
    info = last_json(out)
    assert info["ok"] and info["format"] == "glb" and info["objects"] == 2 and info["materials"] == 1
    assert stub["write_materials"] is True
    assert (out_dir / "widget.glb").is_file()


def test_no_materials_flag_reaches_the_writer(model, tmp_path, stub):
    code, out, _err = go([str(model), "--out", str(tmp_path / "o"), "--format", "glb", "--no-materials"])
    assert code == 0 and stub["write_materials"] is False
    assert last_json(out)["materials"] == 0


def test_obj_without_simplify_uses_the_scene_writer(model, tmp_path, stub):
    code, out, _err = go([str(model), "--out", str(tmp_path / "o"), "--format", "obj"])
    assert code == 0
    assert "scene" in stub and last_json(out)["objects"] == 2


def test_obj_with_simplify_falls_back_to_the_geometry_writer_and_loses_materials(model, tmp_path, stub):
    code, out, _err = go([str(model), "--out", str(tmp_path / "o"), "--format", "obj", "--simplify", "50"])
    assert code == 0
    assert "scene" not in stub                          # the geometry-only path was used, not the scene writer
    info = last_json(out)
    assert info["faces_before"] > info["faces"] and info.get("materials") == 0
    assert (tmp_path / "o" / "widget_simplified.obj").is_file()


def test_stl_always_uses_the_geometry_writer_even_without_simplify(model, tmp_path, stub):
    code, out, _err = go([str(model), "--out", str(tmp_path / "o"), "--format", "stl"])
    assert code == 0 and "scene" not in stub
    assert last_json(out)["path"].endswith("widget.stl")


def test_ply_ascii_writes_the_right_extension(model, tmp_path, stub):
    code, out, _err = go([str(model), "--out", str(tmp_path / "o"), "--format", "ply-ascii"])
    assert code == 0 and last_json(out)["path"].endswith("widget.ply")


def test_custom_name_overrides_the_default_stem(model, tmp_path, stub):
    code, _out, _err = go([str(model), "--out", str(tmp_path / "o"), "--format", "stl", "--name", "final_part"])
    assert code == 0 and (tmp_path / "o" / "final_part.stl").is_file()


def test_existing_output_is_kept_unless_forced(model, tmp_path, stub):
    out_dir = tmp_path / "o"
    out_dir.mkdir()
    (out_dir / "widget.stl").write_bytes(b"old")
    code, out, _err = go([str(model), "--out", str(out_dir), "--format", "stl"])
    assert code == 0
    info = last_json(out)
    assert info["skipped"] is True and (out_dir / "widget.stl").read_bytes() == b"old"
    code, out, _err = go([str(model), "--out", str(out_dir), "--format", "stl", "--force"])
    assert code == 0 and last_json(out)["skipped"] is False
    assert (out_dir / "widget.stl").read_bytes() != b"old"


def test_parts_spec_narrows_the_export(model, tmp_path, stub):
    code, out, _err = go([str(model), "--out", str(tmp_path / "o"), "--format", "obj", "--parts", "Lid"])
    assert code == 0
    assert stub["scene"]["only"] == {1}
    assert last_json(out)["objects"] == 1


def test_unknown_part_name_is_refused(model, tmp_path, stub):
    code, _out, err = go([str(model), "--out", str(tmp_path / "o"), "--format", "obj", "--parts", "Nope"])
    assert code == 2 and "error" in err.lower()


def test_empty_scene_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(formats, "load_scene", lambda path: [])
    m = tmp_path / "empty.glb"
    m.write_bytes(b"x")
    code, _out, err = go([str(m), "--out", str(tmp_path / "o"), "--format", "stl"])
    assert code == 3 and "no parts" in err


def test_load_failure_is_reported(tmp_path, monkeypatch):
    def boom(path):
        raise ValueError("bad glTF")
    monkeypatch.setattr(formats, "load_scene", boom)
    m = tmp_path / "broken.glb"
    m.write_bytes(b"x")
    code, _out, err = go([str(m), "--out", str(tmp_path / "o"), "--format", "stl"])
    assert code == 3 and "could not load" in err
