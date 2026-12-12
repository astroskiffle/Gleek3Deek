"""Where each mesh of an imported scene sits, from the importer's node tree (no Qt, no VTK: numpy only).

An Assimp scene keeps every mesh in the space of its own node; the matrices that put the nodes in place are in the node tree.
This module turns the tree into one placing matrix per mesh instance, relative to the frame most of the model sits in.
"""
from __future__ import annotations

import numpy as np


def node_matrix(node) -> "np.ndarray":
    """A node's own 4x4 matrix as a column-vector transform (translation in the last column), whichever way the wrapper lays it out."""
    m = np.asarray(node.transformation, dtype=np.float64).reshape(4, 4)
    if np.abs(m[3, :3]).max() > 1e-9 and np.abs(m[:3, 3]).max() <= 1e-9:     # translation in the last row: the transposed layout
        m = m.T
    return m


def assimp_instances(scene) -> dict:
    """Scene mesh number -> [(node path, matrix that places it)] for every node that holds the mesh (a mesh used by several nodes is
    placed once for each). The matrices are relative to the frame most of the model sits in (the one with the most faces), so a
    file whose parts all share one frame (including a unit-scale or up-axis frame on the root) is read exactly as before, and
    only parts that the file places differently (wheels modelled at the origin and moved by their node) move. Empty when the
    importer gives no node tree."""
    try:
        found = []                                # (mesh number, path, world matrix)
        root = scene.root_node
        stack = [(c, (), node_matrix(root)) for c in reversed(list(root.children))]
        while stack:
            n, above, parent = stack.pop()
            here = above + (str(n.name),)
            world = parent @ node_matrix(n)
            for mi in n.mesh_indices:
                found.append((int(mi), here, world))
            stack += [(c, here, world) for c in reversed(list(n.children))]
        if not found:
            return {}
        faces = {i: int(getattr(m, "num_faces", 0) or 0) for i, m in enumerate(scene.meshes)}
        weight: dict = {}
        for mi, _p, w in found:
            key = tuple(np.round(w, 5).ravel())
            weight[key] = weight.get(key, 0) + faces.get(mi, 0)
        ref = np.array(max(weight, key=weight.get), dtype=np.float64).reshape(4, 4)
        inv = np.linalg.inv(ref)
        out: dict = {}
        for mi, p, w in found:
            rel = inv @ w
            out.setdefault(mi, []).append((p, None if np.allclose(rel, np.eye(4), atol=1e-6) else rel))
        return out
    except Exception:
        return {}


def place(v, nr, faces, rel):
    """Vertices, normals and triangles of a mesh instance moved by `rel` (a mirroring matrix turns the triangles inside out, so their order is reversed)."""
    a = rel[:3, :3]
    v = (np.asarray(v, dtype=np.float64) @ a.T + rel[:3, 3]).astype(np.float32)
    if nr is not None:
        try:
            nn = np.asarray(nr, dtype=np.float64) @ np.linalg.inv(a)           # inverse transpose
            ln = np.linalg.norm(nn, axis=1, keepdims=True)
            nr = (nn / np.where(ln > 0, ln, 1)).astype(np.float32)
        except np.linalg.LinAlgError:
            pass
    if np.linalg.det(a) < 0:
        faces = faces[:, ::-1]
    return v, nr, faces
