"""IGES / BREP (OpenCASCADE route) and VRML 2.0 (VTK's importer)."""
import sys
import types

import pytest

import formats
import fileinfo
import viewer as viewer_mod

needs_vtk = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real VTK")

VRML2 = """#VRML V2.0 utf8
DEF Body Transform { translation 0 0 0 children [
  Shape { appearance Appearance { material Material { diffuseColor 1 0 0 } } geometry Box { size 2 1 1 } } ] }
Transform { translation 3 0 0 children [
  Shape { appearance Appearance { material Material { diffuseColor 0 1 0 transparency 0.5 } } geometry Sphere { radius 1 } } ] }
"""


def test_the_new_extensions_are_known():
    for e in (".iges", ".igs", ".brep", ".brp"):
        assert e in formats.CAD and e in formats.ALL_EXTS and e in formats.EXT_COLORS
        assert fileinfo.type_info(e)[0] != f"{e[1:].upper()} file"
    for e in (".wrl", ".vrml"):
        assert e in formats.NATIVE and e in formats.VRML and e in formats.ALL_EXTS
        assert "2.0" in fileinfo.type_info(e)[0]
    assert formats.asset_ext("Part.IGS") == ".igs"


def test_vrml_one_point_oh_is_explained(tmp_path):
    p = tmp_path / "old.wrl"
    p.write_text("#VRML V1.0 ascii\nSeparator { Cube { } }\n")
    assert "VRML 1.0" in formats._vrml_version_problem(str(p))
    ok = tmp_path / "new.wrl"
    ok.write_text(VRML2)
    assert formats._vrml_version_problem(str(ok)) == ""
    assert formats._vrml_version_problem(str(tmp_path / "missing.wrl")) == ""


@needs_vtk
def test_vrml_opens_with_colours_and_placement(tmp_path):
    p = tmp_path / "scene.wrl"
    p.write_text(VRML2)
    acts = formats.load_scene(str(p))
    assert len(acts) == 2
    assert acts[0].GetProperty().GetColor()[0] == pytest.approx(1.0)
    assert acts[1].GetProperty().GetOpacity() == pytest.approx(0.5)
    assert acts[1].GetBounds()[0] > 1.9                                   # the ball sits 3 units to the right
    pd = formats.load_any(str(p))                                         # thumbnails and exports use the merged mesh
    assert pd.GetNumberOfPoints() > 100
    old = tmp_path / "old.wrl"
    old.write_text("#VRML V1.0 ascii\nSeparator { Cube { } }\n")
    with pytest.raises(formats.LoadError, match="VRML 1.0"):
        formats.load_any(str(old))


class _FakeShape:
    def __init__(self, tag):
        self.tag = tag

    def tessellate(self, tol, ang):
        P = types.SimpleNamespace
        return [P(x=0, y=0, z=0), P(x=1, y=0, z=0), P(x=0, y=1, z=0)], [(0, 1, 2)]


def _install_fake_cadquery(monkeypatch, calls, iges_ok=True):
    cq = types.ModuleType("cadquery")

    class WP:
        def __init__(self, tag): self.tag = tag
        def vals(self): return [self.tag]

    cq.importers = types.SimpleNamespace(importStep=lambda p: (calls.append(("step", p)), WP("s"))[1],
                                         importBrep=lambda p: (calls.append(("brep", p)), WP("b"))[1])
    cq.Compound = types.SimpleNamespace(makeCompound=lambda shapes: _FakeShape("compound"))
    cq.Shape = types.SimpleNamespace(cast=lambda s: _FakeShape("iges"))
    ocp = types.ModuleType("OCP")
    sel = types.ModuleType("OCP.IFSelect"); sel.IFSelect_RetDone = 1
    ig = types.ModuleType("OCP.IGESControl")

    class Reader:
        def ReadFile(self, p): calls.append(("iges", p)); return 1 if iges_ok else 0
        def TransferRoots(self): calls.append(("roots", None))
        def OneShape(self): return object()
    ig.IGESControl_Reader = Reader
    for name, mod in (("cadquery", cq), ("OCP", ocp), ("OCP.IFSelect", sel), ("OCP.IGESControl", ig)):
        monkeypatch.setitem(sys.modules, name, mod)


@needs_vtk
@pytest.mark.parametrize("name,kind", [("a.brep", "brep"), ("a.brp", "brep"), ("a.iges", "iges"), ("a.igs", "iges"),
                                       ("a.step", "step")])
def test_cad_files_go_to_the_right_reader(monkeypatch, tmp_path, name, kind):
    calls = []
    _install_fake_cadquery(monkeypatch, calls)
    monkeypatch.setattr(formats, "vtkOCCTReader", None)                  # this VTK has no OpenCASCADE: cadquery is used
    pd = formats._load_step(str(tmp_path / name))
    assert pd.GetNumberOfPoints() == 3 and pd.GetNumberOfPolys() == 1
    assert calls[0][0] == kind


@needs_vtk
def test_a_failed_iges_read_and_a_missing_backend_are_explained(monkeypatch, tmp_path):
    calls = []
    _install_fake_cadquery(monkeypatch, calls, iges_ok=False)
    monkeypatch.setattr(formats, "vtkOCCTReader", None)
    with pytest.raises(formats.LoadError, match="IGES reader could not read"):
        formats._load_step(str(tmp_path / "bad.igs"))
    for name in ("cadquery", "OCP", "OCP.IFSelect", "OCP.IGESControl"):
        monkeypatch.setitem(sys.modules, name, None)                      # not installed
    with pytest.raises(formats.LoadError, match=r"(?s)BREP .*needs an OpenCASCADE backend"):
        formats._load_step(str(tmp_path / "a.brep"))
    with pytest.raises(formats.LoadError, match=r"(?s)IGES .*pip install cadquery"):
        formats._load_step(str(tmp_path / "a.iges"))


LINES = """#VRML V2.0 utf8
Shape { appearance Appearance { material Material { diffuseColor 1 0.8 0 } }
  geometry IndexedLineSet { coord Coordinate { point [0 0 0, 1 0 0, 1 1 0] } coordIndex [0 1 2 -1] } }
"""


@needs_vtk
def test_a_lines_only_vrml_is_drawn_flat_and_gets_no_shader(tmp_path):
    p = tmp_path / "lines.wrl"
    p.write_text(LINES)
    acts = formats.load_scene(str(p))
    assert len(acts) == 1 and acts[0]._unlit and acts[0]._faces == 0
    assert not acts[0].GetProperty().GetLighting()
    import thumb_env
    env = thumb_env.ThumbEnv.__new__(thumb_env.ThumbEnv)                 # the lighting step must pass the actor by
    env.code_for = lambda a, up: (_ for _ in ()).throw(AssertionError("a flat line part must not get a lighting shader"))
    env._set_lights = lambda ren, up: None
    env.apply(None, acts, "Y")
    assert acts[0].GetShaderProperty().GetNumberOfShaderReplacements() == 0


@needs_vtk
def test_a_missing_picture_leaves_no_empty_texture(tmp_path):
    p = tmp_path / "tex.wrl"
    p.write_text(VRML2.replace("material Material { diffuseColor 1 0 0 }", "texture ImageTexture { url \"gone.png\" } material Material { diffuseColor 1 0 0 }"))
    acts = formats.load_scene(str(p))
    assert acts and all(a.GetTexture() is None for a in acts)


@needs_vtk
def test_vrml_parser_crash_is_contained(tmp_path, monkeypatch):
    """A native crash inside VTK's VRML parser must only fail that file, never the app."""
    import sys
    if formats.vtkVRMLImporter is None:
        pytest.skip("no VRML reader")
    p = tmp_path / "x.wrl"
    p.write_text("#VRML V2.0 utf8\nShape{geometry Box{}}\n")
    monkeypatch.setattr(formats, "_vrml_cmd", lambda path, out: [sys.executable, "-c", "import os; os._exit(139)"])
    with pytest.raises(formats.LoadError):
        formats._vrml_actors(str(p))


@needs_vtk
def test_vrml_importer_index_scalars_do_not_leak(tmp_path):
    """The importer's index array (no Color node) must not colour the lines through a default table; a Color node becomes RGB."""
    if formats.vtkVRMLImporter is None:
        pytest.skip("no VRML reader")
    lines = tmp_path / "l.wrl"
    lines.write_text("#VRML V2.0 utf8\nShape{appearance Appearance{material Material{emissiveColor 1 0.8 0}} geometry IndexedLineSet{"
                     "coord Coordinate{point[0 0 0, 1 0 0, 1 1 0]} coordIndex[0 1 2 -1]}}\n")
    a = formats._vrml_actors(str(lines))[0]
    ds = formats._mapper_data(a.GetMapper())
    assert not a.GetMapper().GetScalarVisibility() and ds.GetPointData().GetNumberOfArrays() == 0
    col = tmp_path / "c.wrl"
    col.write_text("#VRML V2.0 utf8\nShape{geometry IndexedFaceSet{coord Coordinate{point[0 0 0, 1 0 0, 1 1 0]} coordIndex[0 1 2 -1]"
                   "color Color{color[1 0 0, 0 1 0, 0 0 1]} colorPerVertex TRUE}}\n")
    a = formats._vrml_actors(str(col))[0]
    sc = formats._mapper_data(a.GetMapper()).GetPointData().GetScalars()
    assert a.GetMapper().GetScalarVisibility() and sc.GetNumberOfComponents() == 3 and sc.GetTuple3(0) == (255.0, 0.0, 0.0)
