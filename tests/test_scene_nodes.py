"""Placing the meshes of an imported scene from its node tree (numpy only, no importer needed)."""
import math

import numpy as np

import scene_nodes as SN


class Node:
    def __init__(self, name, m=None, meshes=(), children=()):
        self.name = name
        self.transformation = tuple(tuple(float(x) for x in r) for r in (np.eye(4) if m is None else m))
        self.mesh_indices = list(meshes)
        self.children = list(children)


class Mesh:
    def __init__(self, faces):
        self.num_faces = faces


class Scene:
    def __init__(self, root, meshes):
        self.root_node = root
        self.meshes = meshes


def mat(t=(0, 0, 0), rx=0.0, s=(1, 1, 1)):
    c, sn = math.cos(math.radians(rx)), math.sin(math.radians(rx))
    r = np.array([[1, 0, 0], [0, c, -sn], [0, sn, c]]) @ np.diag(s)
    m = np.eye(4)
    m[:3, :3] = r
    m[:3, 3] = t
    return m


def test_parts_that_share_a_frame_are_not_moved():
    frame = mat(rx=90, s=(0.01, 0.01, 0.01))                  # an up-axis and unit frame every part sits in, as the car's body does
    scene = Scene(Node("root", None, children=[Node("a", frame, [0]), Node("b", frame, [1])]), [Mesh(100), Mesh(50)])
    inst = SN.assimp_instances(scene)
    assert inst[0] == [(("a",), None)] and inst[1] == [(("b",), None)]


def test_a_part_the_file_places_elsewhere_moves_relative_to_the_main_frame():
    body = mat(rx=90, s=(0.01, 0.01, 0.01))
    wheel = mat(t=(0.00668, -0.01243, 0.00294), rx=90, s=(0.01, 0.01, 0.01))
    scene = Scene(Node("root", None, children=[Node("body", body, [0]), Node("wheel", wheel, [1])]), [Mesh(5000), Mesh(100)])
    inst = SN.assimp_instances(scene)
    assert inst[0][0][1] is None
    rel = inst[1][0][1]
    assert np.allclose(rel[:3, 3], [0.668, 0.294, 1.243], atol=1e-3)                  # the wheel's place in the body's own frame
    v, nr, f = SN.place(np.array([[0.0, 0.0, 0.0]], np.float32), np.array([[0.0, 0.0, 1.0]], np.float32), np.array([[0, 1, 2]]), rel)
    assert np.allclose(v[0], [0.668, 0.294, 1.243], atol=1e-3) and np.allclose(np.linalg.norm(nr, axis=1), 1)


def test_one_mesh_in_several_nodes_is_placed_once_for_each():
    body = mat()
    nodes = [Node("body", body, [0]), Node("w1", mat(t=(1, 0, 0)), [1]), Node("w2", mat(t=(-1, 0, 0)), [1])]
    inst = SN.assimp_instances(Scene(Node("root", None, children=nodes), [Mesh(900), Mesh(10)]))
    assert [round(float(r[0, 3]), 3) for _p, r in inst[1]] == [1.0, -1.0]
    assert [p for p, _r in inst[1]] == [("w1",), ("w2",)]


def test_a_parent_group_transform_is_carried_down_to_its_children():
    group = Node("grp", mat(t=(0, 0, 5)), children=[Node("child", mat(t=(1, 0, 0)), [1])])
    inst = SN.assimp_instances(Scene(Node("root", None, children=[Node("body", None, [0]), group]), [Mesh(900), Mesh(10)]))
    p, rel = inst[1][0]
    assert p == ("grp", "child") and np.allclose(rel[:3, 3], [1, 0, 5])


def test_the_transposed_layout_is_understood():
    m = mat(t=(3, 4, 5), rx=30)
    n = Node("n")
    n.transformation = tuple(tuple(r) for r in m.T)                                   # translation in the last row
    assert np.allclose(SN.node_matrix(n), m)
    n.transformation = tuple(tuple(r) for r in m)
    assert np.allclose(SN.node_matrix(n), m)


def test_a_mirrored_instance_keeps_its_outside_facing_triangles():
    mirror = np.diag([-1.0, 1, 1, 1])
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
    f = np.array([[0, 1, 2]])
    v2, _nr, f2 = SN.place(v, None, f, mirror)
    assert f2.tolist() == [[2, 1, 0]] and v2[1, 0] == -1.0
    n1 = np.cross(v[1] - v[0], v[2] - v[0])
    n2 = np.cross(v2[f2[0][1]] - v2[f2[0][0]], v2[f2[0][2]] - v2[f2[0][0]])
    assert n1[2] > 0 and n2[2] > 0                                                    # still facing the same way as before


def test_no_node_tree_or_a_broken_one_gives_nothing():
    class Bad:
        root_node = None
        meshes = []
    assert SN.assimp_instances(Bad()) == {}
    assert SN.assimp_instances(Scene(Node("root"), [])) == {}
