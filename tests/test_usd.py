"""USD / USDZ reading (usd_reader.py). The pure-numpy helpers run everywhere; the file tests need `pip install usd-core`."""
import sys

import numpy as np
import pytest

import formats
import usd_reader

try:
    import pxr  # noqa: F401
    HAVE_PXR = True
except ImportError:
    HAVE_PXR = False

needs_usd = pytest.mark.skipif(not HAVE_PXR, reason="needs usd-core (pip install usd-core)")
needs_vtk = pytest.mark.skipif(not hasattr(formats, "vtkPolyDataNormals") or formats.vtkPolyData.__module__ == "builtins",
                               reason="needs the real VTK")


def test_tri_fan_cuts_polygons_and_skips_degenerate_ones():
    tris, face = usd_reader._tri_fan([4, 3, 2, 5], 14)
    assert tris.tolist() == [[0, 1, 2], [0, 2, 3], [4, 5, 6], [9, 10, 11], [9, 11, 12], [9, 12, 13]]
    assert face.tolist() == [0, 0, 1, 3, 3, 3]


def test_per_corner_spreads_every_interpolation():
    idx = np.array([0, 1, 2, 0, 2, 3])
    counts = np.array([3, 3])
    vals = np.array([[0.0], [1.0], [2.0], [3.0]])
    assert usd_reader._per_corner(vals, "vertex", idx, counts, 6, 4).ravel().tolist() == [0, 1, 2, 0, 2, 3]
    assert usd_reader._per_corner(np.array([[5.0], [6.0]]), "uniform", idx, counts, 6, 4).ravel().tolist() == [5, 5, 5, 6, 6, 6]
    assert usd_reader._per_corner(np.array([[7.0]]), "constant", idx, counts, 6, 4).ravel().tolist() == [7] * 6
    fv = np.arange(6.0).reshape(6, 1)
    assert usd_reader._per_corner(fv, "faceVarying", idx, counts, 6, 4).ravel().tolist() == list(range(6))


def test_missing_usd_core_gives_the_install_hint(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "pxr", None)                      # makes `from pxr import ...` fail
    p = tmp_path / "a.usda"
    p.write_text("#usda 1.0\n")
    with pytest.raises(formats.LoadError, match="usd-core"):
        formats._usd_actors(str(p))


def _write_scene(tmp_path, up="Y", extra=None):
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, UsdUtils
    from PIL import Image
    Image.fromarray((np.random.RandomState(1).rand(8, 8, 3) * 255).astype("uint8")).save(tmp_path / "tex.png")
    st = Usd.Stage.CreateNew(str(tmp_path / "scene.usda"))
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.z if up == "Z" else UsdGeom.Tokens.y)
    root = UsdGeom.Xform.Define(st, "/Root")
    st.SetDefaultPrim(root.GetPrim())
    mat = UsdShade.Material.Define(st, "/Root/Mat")
    sh = UsdShade.Shader.Define(st, "/Root/Mat/Surf")
    sh.CreateIdAttr("UsdPreviewSurface")
    tx = UsdShade.Shader.Define(st, "/Root/Mat/Tex")
    tx.CreateIdAttr("UsdUVTexture")
    tx.CreateInput("file", Sdf.ValueTypeNames.Asset).Set("tex.png")
    tx.CreateOutput("rgb", Sdf.ValueTypeNames.Float3)
    sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(tx.GetOutput("rgb"))
    mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), "surface")

    def cube(path, at, color=None, material=None, visible=True):
        x = UsdGeom.Xform.Define(st, path)
        x.AddTranslateOp().Set(Gf.Vec3d(*at))
        m = UsdGeom.Mesh.Define(st, path + "/Mesh")
        m.CreatePointsAttr([(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)])
        m.CreateFaceVertexCountsAttr([4] * 6)
        m.CreateFaceVertexIndicesAttr([0, 3, 2, 1, 4, 5, 6, 7, 0, 1, 5, 4, 2, 3, 7, 6, 1, 2, 6, 5, 0, 4, 7, 3])
        if color:
            m.CreateDisplayColorAttr([Gf.Vec3f(*color)])
        UsdGeom.PrimvarsAPI(m).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray,
                                             UsdGeom.Tokens.faceVarying).Set([(0, 0), (1, 0), (1, 1), (0, 1)] * 6)
        if material:
            UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(material)
        if not visible:
            UsdGeom.Imageable(m).MakeInvisible()
    cube("/Root/Red", (0, 0, 0), color=(1, 0, 0))
    cube("/Root/Tex", (4, 0, 0), material=mat)
    cube("/Root/Hidden", (8, 0, 0), visible=False)
    st.GetRootLayer().Save()
    UsdUtils.CreateNewUsdzPackage(str(tmp_path / "scene.usda"), str(tmp_path / "scene.usdz"))
    return tmp_path / "scene.usda", tmp_path / "scene.usdz"


@needs_usd
@needs_vtk
@pytest.mark.parametrize("which", [0, 1])
def test_usd_and_usdz_parts_places_colours_and_textures(tmp_path, which):
    path = _write_scene(tmp_path)[which]
    acts = formats._usd_actors(str(path))
    assert [a._name for a in acts] == ["Red", "Tex"]                    # the hidden mesh is left out; /Red/Mesh is called Red
    assert acts[0]._path == ["Root", "Red"] and acts[0]._faces == 6
    assert acts[0].GetBounds()[:2] == pytest.approx((-1, 1)) and acts[1].GetBounds()[:2] == pytest.approx((3, 5))
    assert acts[0].GetTexture() is None and acts[0].GetMapper().GetInput().GetPointData().GetScalars() is not None
    assert acts[1].GetTexture() is not None                              # taken out of the .usdz package when needed
    merged = formats.load_any(str(path))
    assert merged.GetNumberOfPolys() == 24


@needs_usd
@needs_vtk
def test_z_up_stage_is_turned_to_y_up(tmp_path):
    from pxr import Gf, Usd, UsdGeom
    p, _z = _write_scene(tmp_path, up="Z")
    st = Usd.Stage.Open(str(p))
    UsdGeom.Xformable(st.GetPrimAtPath("/Root/Red")).ClearXformOpOrder()
    UsdGeom.Xformable(st.GetPrimAtPath("/Root/Red")).AddTranslateOp().Set(Gf.Vec3d(0, 0, 10))     # 10 units up in a Z-up scene
    st.GetRootLayer().Save()
    red = formats._usd_actors(str(p))[0]
    b = red.GetBounds()
    assert (b[2] + b[3]) / 2 == pytest.approx(10)                        # and up is Y here


@needs_usd
@needs_vtk
def test_usd_without_meshes_says_so(tmp_path):
    from pxr import Usd, UsdGeom
    st = Usd.Stage.CreateNew(str(tmp_path / "empty.usda"))
    UsdGeom.Xform.Define(st, "/A")
    st.GetRootLayer().Save()
    with pytest.raises(formats.LoadError, match="no meshes"):
        formats._usd_actors(str(tmp_path / "empty.usda"))


_SUBSETS = '''#usda 1.0
(
    upAxis = "Y"
)
def Xform "root"
{
    def Mesh "car" (prepend apiSchemas = ["MaterialBindingAPI"])
    {
        int[] faceVertexCounts = [3, 3, 3]
        int[] faceVertexIndices = [0, 1, 2, 0, 2, 3, 0, 3, 4]
        point3f[] points = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (-1, 0, 0)]
        color3f[] primvars:displayColor = [(0.8, 0.8, 0.8)]
        texCoord2f[] primvars:map1 = [(0, 0), (1, 0), (1, 1), (0, 1), (0.5, 0.5)] (
            interpolation = "vertex"
        )
        rel material:binding = </root/mats/grey>
        def GeomSubset "redPart" (prepend apiSchemas = ["MaterialBindingAPI"])
        {
            uniform token elementType = "face"
            uniform token familyName = "materialBind"
            int[] indices = [0, 1]
            rel material:binding = </root/mats/tex>
        }
    }
    def Scope "mats"
    {
        def Material "grey"
        {
            token outputs:surface.connect = </root/mats/grey/s.outputs:surface>
            def Shader "s"
            {
                uniform token info:id = "UsdPreviewSurface"
                color3f inputs:diffuseColor = (0.2, 0.4, 0.6)
                token outputs:surface
            }
        }
        def Material "tex"
        {
            token outputs:surface.connect = </root/mats/tex/s.outputs:surface>
            def Shader "s"
            {
                uniform token info:id = "UsdPreviewSurface"
                color3f inputs:diffuseColor.connect = </root/mats/tex/t.outputs:rgb>
                token outputs:surface
            }
            def Shader "t"
            {
                uniform token info:id = "UsdUVTexture"
                asset inputs:file = @tex.png@
                float4 inputs:scale = (1, 0.5, 0.25, 1)
                vector3f outputs:rgb
            }
        }
    }
}
'''

_OMNI = '''#usda 1.0
def Mesh "m" (prepend apiSchemas = ["MaterialBindingAPI"])
{
    int[] faceVertexCounts = [3]
    int[] faceVertexIndices = [0, 1, 2]
    point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    rel material:binding = </mat>
}
def Material "mat"
{
    token outputs:mdl:surface.connect = </mat/Shader.outputs:out>
    def Shader "Shader"
    {
        uniform token info:implementationSource = "sourceAsset"
        uniform asset info:mdl:sourceAsset = @OmniPBR.mdl@
        uniform token info:mdl:sourceAsset:subIdentifier = "OmniPBR"
        color3f inputs:diffuse_color_constant = (0.5, 0.25, 1.0)
        float inputs:opacity_constant = 0.5
        bool inputs:enable_opacity = true
        token outputs:out
    }
}
'''


@needs_usd
def test_geom_subsets_get_their_own_material_and_odd_uv_names_work(tmp_path):
    import usd_reader
    (tmp_path / "tex.png").write_bytes(b"x")                          # the reader only needs the file to exist
    p = tmp_path / "s.usda"
    p.write_text(_SUBSETS)
    parts = usd_reader.read(str(p), str(tmp_path))
    assert len(parts) == 2                                           # the subset, and the face no subset covers
    tex = [x for x in parts if x["texture"]]
    flat = [x for x in parts if not x["texture"]]
    assert len(tex) == 1 and len(tex[0]["tris"]) == 2 and tex[0]["uv"] is not None     # "map1" is found
    assert tex[0]["color"] == pytest.approx((1.0, 0.5, 0.25))      # the texture's scale tints it
    assert len(flat) == 1 and len(flat[0]["tris"]) == 1
    assert flat[0]["color"] == pytest.approx((0.2, 0.4, 0.6)) and flat[0]["colors"] is None


@needs_usd
def test_omnipbr_colour_and_opacity(tmp_path):
    import usd_reader
    p = tmp_path / "o.usda"
    p.write_text(_OMNI)
    (part,) = usd_reader.read(str(p), str(tmp_path))
    assert part["color"] == pytest.approx((0.5, 0.25, 1.0))
    assert part["opacity"] == pytest.approx(0.5)


_SHAPES_USDA = '''#usda 1.0
def Xform "w"
{
    def Cube "c"
    {
        double size = 4
        double3 xformOp:translate = (10, 0, 0)
        uniform token[] xformOpOrder = ["xformOp:translate"]
    }
    def Sphere "s"
    {
        double radius = 3
    }
    def Cylinder "y"
    {
        double radius = 1
        double height = 10
        uniform token axis = "X"
    }
    def Capsule "k"
    {
        double radius = 1
        double height = 4
        uniform token axis = "Z"
    }
    def Cone "n"
    {
        double radius = 2
        double height = 6
    }
    def Plane "p"
    {
        double width = 8
        double length = 2
        uniform token axis = "Z"
    }
}
'''


@needs_usd
def test_built_in_shapes_are_tessellated_in_place(tmp_path):
    import usd_reader
    p = tmp_path / "shapes.usda"
    p.write_text(_SHAPES_USDA)
    parts = {x["name"]: x for x in usd_reader.read(str(p), str(tmp_path))}
    assert set(parts) == {"c", "s", "y", "k", "n", "p"}
    ext = lambda n: np.ptp(parts[n]["points"], axis=0)
    assert ext("c") == pytest.approx([4, 4, 4])
    assert parts["c"]["points"][:, 0].min() == pytest.approx(8.0)          # placed by its own translation
    assert ext("s") == pytest.approx([6, 6, 6], abs=0.2)
    assert ext("y") == pytest.approx([10, 2, 2], abs=0.05)                 # axis X
    assert ext("k")[2] == pytest.approx(6.0, abs=0.05)                     # a capsule's caps add one radius each end
    assert ext("n") == pytest.approx([4, 4, 6], abs=0.1)                   # axis defaults to Z
    for x in parts.values():                                              # outward winding: normals agree with the triangles
        t = x["points"][x["tris"]]
        gn = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        assert (gn * x["normals"][x["tris"]].mean(axis=1)).sum(axis=1).min() >= -1e-9 or x["name"] == "p"


_POINTS_USDA = '''#usda 1.0
def Points "pts"
{
    point3f[] points = [(0, 0, 0), (10, 0, 0)]
    color3f[] primvars:displayColor = [(1, 0, 0), (0, 0, 1)] (
        interpolation = "vertex"
    )
    float[] widths = [2, 4]
}
'''


@needs_usd
def test_points_are_drawn_as_balls_as_wide_as_their_widths(tmp_path):
    import usd_reader
    p = tmp_path / "pts.usda"
    p.write_text(_POINTS_USDA)
    (part,) = usd_reader.read(str(p), str(tmp_path))
    x = part["points"][:, 0]
    left, right = part["points"][part["colors"][:, 0] > 200], part["points"][part["colors"][:, 2] > 200]
    assert np.ptp(left[:, 0]) == pytest.approx(2.0, abs=0.05)
    assert np.ptp(right[:, 0]) == pytest.approx(4.0, abs=0.05)
    assert left[:, 0].mean() == pytest.approx(0.0, abs=0.1) and right[:, 0].mean() == pytest.approx(10.0, abs=0.1)


_INSTANCER = '''#usda 1.0
(
    startTimeCode = 5
    endTimeCode = 5
    upAxis = "Y"
)
def Xform "root"
{
    def PointInstancer "inst"
    {
        rel prototypes = [</root/inst/Protos/a>, </root/inst/Protos/b>]
        int[] protoIndices.timeSamples = {
            5: [0, 1, 0],
        }
        point3f[] positions.timeSamples = {
            5: [(0, 0, 0), (10, 0, 0), (20, 0, 0)],
        }
        def Scope "Protos"
        {
            def Cube "a"
            {
                double size = 2
            }
            def Sphere "b"
            {
                double radius = 1
            }
        }
    }
}
'''


@needs_usd
def test_point_instancer_places_every_prototype_and_does_not_draw_them_at_the_origin(tmp_path, monkeypatch):
    import usd_reader
    p = tmp_path / "inst.usda"
    p.write_text(_INSTANCER)
    parts = {x["name"]: x for x in usd_reader.read(str(p), str(tmp_path))}      # time-sampled data is read at the start time
    assert set(parts) == {"a x2", "b x1"}
    xs = parts["a x2"]["points"][:, 0]
    assert xs.min() == pytest.approx(-1.0) and xs.max() == pytest.approx(21.0)
    assert (np.abs(xs - 10) > 5).all()                                              # nothing is left at the prototype's own position or the ball's
    assert parts["b x1"]["points"][:, 0].mean() == pytest.approx(10.0, abs=0.1)
    monkeypatch.setattr(usd_reader, "INSTANCE_TRI_BUDGET", 12)                        # too many triangles: instances are thinned, not dropped
    thin = {x["name"]: x for x in usd_reader.read(str(p), str(tmp_path))}
    assert any(" of " in n for n in thin)
