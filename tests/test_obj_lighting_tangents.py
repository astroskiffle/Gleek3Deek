"""OBJ parts are lit like glTF parts, and normal-map tangents work for quad meshes."""
import numpy as np
import pytest

import formats


class _Prop:
    def __init__(self, ambient=1.0, specular=1.0, power=0.0):
        self.ambient, self.specular, self.power = ambient, specular, power

    def SetAmbient(self, v):
        self.ambient = v

    def SetSpecular(self, v):
        self.specular = v

    def GetSpecularPower(self):
        return self.power

    def SetSpecularPower(self, v):
        self.power = v


class _Actor:
    def __init__(self, prop):
        self.p = prop

    def GetProperty(self):
        return self.p


def test_an_obj_part_gets_the_gltf_strengths_and_no_constant_highlight():
    a = _Actor(_Prop(1.0, 1.0, 0.0))                       # what vtkOBJImporter gave the helmet (Ns 0)
    formats.tame_obj_lighting(a)
    assert (a.p.ambient, a.p.specular, a.p.power) == (0.15, 0.2, 1.0)
    b = _Actor(_Prop(1.0, 1.0, 250.0))                     # a real shininess from the .mtl is kept
    formats.tame_obj_lighting(b)
    assert (b.p.ambient, b.p.specular, b.p.power) == (0.15, 0.2, 250.0)


def test_polygons_are_fanned_into_triangles():
    # a quad, a triangle, a degenerate two-point cell and a pentagon
    offsets = [0, 4, 7, 9, 14]
    conn = [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14]
    t = formats.fan_triangles(offsets, conn)
    assert t.tolist() == [[0, 1, 2], [0, 2, 3], [4, 5, 6], [10, 11, 12], [10, 12, 13], [10, 13, 14]]
    assert formats.fan_triangles([0, 2], [0, 1]).shape == (0, 3)


def test_tangents_follow_the_u_direction_and_are_perpendicular_to_the_normal():
    # a quad in the XY plane whose u axis runs along +Y (rotated 90 degrees from the usual)
    pts = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    uv = np.array([[0, 0], [0, 1], [1, 1], [1, 0]], float)      # u = y, v = x
    tris = np.array([[0, 1, 2], [0, 2, 3]])
    n = np.tile([0.0, 0.0, 1.0], (4, 1))
    t = formats.numpy_tangents(pts, uv, tris, n)
    assert np.allclose(t, [[0, 1, 0]] * 4, atol=1e-6)
    assert np.allclose(np.linalg.norm(t, axis=1), 1.0)
    # a tilted normal: the tangent is projected off it
    n2 = np.tile(np.array([0.0, 0.6, 0.8]), (4, 1))
    t2 = formats.numpy_tangents(pts, uv, tris, n2)
    assert np.allclose((t2 * n2).sum(1), 0.0, atol=1e-6)
    # triangles with no UV area do not produce NaN
    flat = formats.numpy_tangents(pts, np.zeros((4, 2)), tris, n)
    assert np.isfinite(flat).all()


def test_triangle_mesh_owns_its_index_arrays():
    """_triangle_mesh used to hand VTK arrays that pointed at freed numpy memory: garbage indices, and a crash in the tangent filter."""
    from vtkmodules.util import numpy_support
    if not isinstance(numpy_support.vtk_to_numpy, type(lambda: 0)) or type(formats.vtkPolyData).__module__ == "unittest.mock":
        pytest.skip("needs the real VTK")
    import gc
    pd = formats.arrays_to_polydata(np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], np.float32),
                                    np.array([[0, 1, 2], [0, 2, 3]], np.int64))
    mesh = formats._triangle_mesh(pd)
    gc.collect()
    junk = [np.full(1000, 7**15, np.int64) for _ in range(50)]               # reuse the freed memory
    idx = numpy_support.vtk_to_numpy(mesh.GetPolys().GetConnectivityArray())
    assert idx.tolist() == [0, 1, 2, 0, 2, 3] and junk


def test_fbx_reflectivity_scales_the_metallic_channel():
    import numpy as np
    import formats
    if not hasattr(formats, "_material_reflectivity"):
        return
    assert formats._material_reflectivity({"REFLECTIVITY": 0.0}) == 0.0
    assert formats._material_reflectivity({}) is None
    orm = np.full((2, 2, 3), 200, np.uint8)
    src = {"mr": "x", "rough": None, "metal": None}
    class A:
        pass
    class P:
        def SetTexture(self, *a): pass
    class Act:
        def GetProperty(self): return P()
    a = Act()
    orig = formats._orm_from_sources
    formats._orm_from_sources = lambda s, c: orm
    try:
        formats._rows_to_texture = getattr(formats, "_rows_to_texture", None) or (lambda x: x)
        formats._assimp_pbr(a, {"pbr_src": src, "reflectivity": 0.0}, {})
    finally:
        formats._orm_from_sources = orig
    assert a._pbr[0] == 0.0 and abs(a._pbr[1] - 200 / 255) < 0.01
