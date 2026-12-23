"""IGES / BREP (OpenCASCADE route) and VRML 2.0 (Gleek3Deek's own reader)."""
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

    def BoundingBox(self):
        return types.SimpleNamespace(DiagonalLength=1.4)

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
    pd = formats._load_step_inprocess(str(tmp_path / name))
    assert pd.GetNumberOfPoints() == 3 and pd.GetNumberOfPolys() == 1
    assert calls[0][0] == kind


@needs_vtk
def test_a_failed_iges_read_and_a_missing_backend_are_explained(monkeypatch, tmp_path):
    calls = []
    _install_fake_cadquery(monkeypatch, calls, iges_ok=False)
    monkeypatch.setattr(formats, "vtkOCCTReader", None)
    with pytest.raises(formats.LoadError, match="IGES reader could not read"):
        formats._load_step_inprocess(str(tmp_path / "bad.igs"))
    for name in ("cadquery", "OCP", "OCP.IFSelect", "OCP.IGESControl"):
        monkeypatch.setitem(sys.modules, name, None)                      # not installed
    with pytest.raises(formats.LoadError, match=r"(?s)BREP .*needs an OpenCASCADE backend"):
        formats._load_step_inprocess(str(tmp_path / "a.brep"))
    with pytest.raises(formats.LoadError, match=r"(?s)IGES .*pip install .*cadquery"):
        formats._load_step_inprocess(str(tmp_path / "a.iges"))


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




SAMPLE = """#VRML V2.0 utf8
Viewpoint { description "x" position 0 0 9 centerOfRotation 1 2 3 }
Group { children [
  Transform { translation 2 0 0 children DEF Leg Shape { appearance Appearance { material Material { diffuseColor 1 0 0 transparency 0.25 } }
    geometry Cylinder { radius .1 height 1 } } }
  Transform { translation -2 0 0 scale 2 2 2 children USE Leg }
  Shape { appearance Appearance { material Material { emissiveColor 1 0.8 0 } }
    geometry IndexedLineSet { coord Coordinate { point [0 0 0, 1 0 0, 1 1 0] } coordIndex [0 1 2 -1] } }
  Shape { geometry IndexedFaceSet { coord Coordinate { point [0 0 0, 1 0 0, 1 1 0] } coordIndex [0 1 2 -1]
    color Color { color [1 0 0, 0 1 0, 0 0 1] } colorPerVertex TRUE } }
  Shape { geometry Box { size 2 4 6 } }
  Shape { geometry Text { string ["hi"] } }
] }
"""


def test_own_vrml_parser_reads_shapes_transforms_and_colours():
    import numpy as np
    import vrml_parser
    sh = vrml_parser.parse_text(SAMPLE)
    assert len(sh) == 5                                         # Text and Viewpoint are skipped, USE is placed again
    a, b, line, tri, box = sh
    assert abs(a["points"][:, 0].mean() - 2) < 1e-6 and abs(b["points"][:, 0].mean() + 2) < 1e-6      # the instance is placed again
    assert abs(b["points"][:, 1].max() - 1.0) < 1e-6            # the scale of 2 applies to the half-height of 0.5
    assert a["color"] == (1.0, 0.0, 0.0) and abs(a["opacity"] - 0.75) < 1e-9
    assert line["lines"] == [[0, 1, 2]] and line["emissive"] == (1.0, 0.8, 0.0) and not line["polys"]
    assert tri["colors"].shape == (3, 3) and tuple(tri["colors"][2]) == (0, 0, 255)
    assert np.allclose(box["points"].max(0), (1, 2, 3)) and len(box["polys"]) == 6


def test_own_vrml_parser_primitives_face_outwards():
    import numpy as np
    import vrml_parser
    for kind in ("Box { }", "Sphere { }", "Cylinder { }", "Cone { }"):
        (s,) = vrml_parser.parse_text("#VRML V2.0 utf8\nShape { geometry %s }" % kind)
        vol = 0.0
        for p in s["polys"]:
            for k in range(1, len(p) - 1):
                vol += float(np.dot(s["points"][p[0]], np.cross(s["points"][p[k]], s["points"][p[k + 1]])))
        assert vol > 0, kind


def test_vrml_parser_rejects_other_files_and_survives_junk():
    import vrml_parser
    assert vrml_parser.parse_text("") == []
    assert vrml_parser.parse_text("Shape { geometry IndexedFaceSet { coordIndex [0 1 2 -1] } }") == []
    assert vrml_parser.parse_text("Group { children [ ") == []


@needs_vtk
def test_vrml_file_becomes_actors(tmp_path):
    p = tmp_path / "s.wrl"
    p.write_text(SAMPLE)
    acts = formats._vrml_actors(str(p))
    assert len(acts) == 5
    cyl, _c2, line, tri, _box = acts
    assert cyl.GetProperty().GetOpacity() == 0.75 and cyl._faces > 0
    ds = formats._mapper_data(line.GetMapper())
    assert getattr(line, "_unlit", False) and ds.GetNumberOfLines() == 1 and line._faces == 0
    sc = formats._mapper_data(tri.GetMapper()).GetPointData().GetScalars()
    assert tri.GetMapper().GetScalarVisibility() and sc.GetNumberOfComponents() == 3


@needs_vtk
def test_cad_mesh_is_welded_with_smooth_normals():
    """Per-face copies of the same edge point are merged and a round surface gets shared normals."""
    import numpy as np
    n = 24
    ang = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ring = np.c_[np.cos(ang), np.sin(ang)]
    v, t = [], []
    for k in range(n):                              # each strip of a cylinder wall brings its own four corners
        a, b = ring[k], ring[(k + 1) % n]
        base = len(v)
        v += [(*a, 0), (*b, 0), (*b, 1), (*a, 1)]
        t += [(base, base + 1, base + 2), (base, base + 2, base + 3)]
    pd = formats.smooth_cad_mesh(formats.arrays_to_polydata(np.array(v, np.float32), np.array(t, np.int64)))
    assert pd.GetNumberOfPoints() == 2 * n          # welded: two rings of n points
    assert pd.GetPointData().GetNormals() is not None


@needs_vtk
def test_cad_reading_runs_in_a_child_process(tmp_path, monkeypatch):
    """A crash or a refusal in the child becomes a LoadError; the app itself is never touched."""
    import sys
    p = tmp_path / "big.igs"
    p.write_text("x")
    monkeypatch.setattr(formats, "_cad_cmd", lambda path, out: [sys.executable, "-c", "import os; os._exit(139)"])
    with pytest.raises(formats.LoadError, match="stopped unexpectedly"):
        formats._load_step(str(p))
    code = "import sys; open(sys.argv[1] + '.err', 'w').write('IGES nope'); sys.exit(2)"
    monkeypatch.setattr(formats, "_cad_cmd", lambda path, out: [sys.executable, "-c", code, out])
    with pytest.raises(formats.LoadError, match="IGES nope"):
        formats._load_step(str(p))


@needs_vtk
def test_cad_cache_reuses_prunes_and_clears(tmp_path, monkeypatch):
    import sys
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkPolyData
    monkeypatch.setattr(formats, "CAD_CACHE_DIR", tmp_path / "cache")
    src = tmp_path / "plane.igs"
    src.write_text("x")
    runs = tmp_path / "runs"
    code = ("import sys; open(%r, 'a').write('x'); from vtkmodules.vtkCommonCore import vtkPoints; "
            "from vtkmodules.vtkCommonDataModel import vtkPolyData, vtkCellArray; "
            "from vtkmodules.vtkIOXML import vtkXMLPolyDataWriter; p=vtkPoints(); "
            "[p.InsertNextPoint(*c) for c in ((0,0,0),(1,0,0),(0,1,0))]; d=vtkPolyData(); d.SetPoints(p); "
            "c=vtkCellArray(); c.InsertNextCell(3,[0,1,2]); d.SetPolys(c); w=vtkXMLPolyDataWriter(); "
            "w.SetFileName(sys.argv[1]); w.SetInputData(d); w.Write()") % str(runs)
    monkeypatch.setattr(formats, "_cad_cmd", lambda path, out: [sys.executable, "-c", code, out])
    assert formats._load_step(str(src)).GetNumberOfPoints() == 3
    assert formats._load_step(str(src)).GetNumberOfPoints() == 3
    assert runs.read_text() == "x"                       # the second open came from the cache
    assert formats.cad_cache_size() > 0
    src.write_text("changed file")                        # a different size misses the cache
    formats._load_step(str(src))
    assert runs.read_text() == "xx"
    monkeypatch.setattr(formats, "CAD_CACHE_MAX_BYTES", 1)
    formats._prune_cad_cache()
    assert len(list(formats.cad_cache_dir().glob("*.vtp"))) == 0
    monkeypatch.setattr(formats, "CAD_CACHE_MAX_BYTES", 2 * 1024 ** 3)
    formats._load_step(str(src))
    assert formats.clear_cad_cache() > 0 and formats.cad_cache_size() == 0
