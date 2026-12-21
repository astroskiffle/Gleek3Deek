"""The experimental skin-deform bridge, including the rest-pose rigid-alignment fix (`_rigid_align`): real rigged
files tested against this bridge came back correctly deformed but mis-oriented by a fixed rotation, because
vtkGLTFReader and vtkGLTFImporter turned out to disagree about the mesh's base orientation -- see _rigid_align's
own docstring for why a one-time best-fit rotation+translation, computed from the two rest poses the bridge
already has on hand, is the fix rather than a hand-picked correction matrix. (formats.py's `_build_gltf_skin_bridge`/`pose_gltf_skin_bridge`/
`restore_gltf_skin_bridge`, wired into viewer_gltfanim.py's preview): vtkGLTFImporter moves a skeleton's joints on
playback but never re-skins the mesh to follow them, so for a "skinned" clip this runs a second VTK reader
(vtkGLTFReader, which does compute the deformation) and swaps its deformed points/normals onto the actors the
importer already built, so materials/textures stay put. See formats.py's long comment above
_build_gltf_skin_bridge for what's unverified about this on a real rigged file (no real VTK/pxr in this sandbox).

Everything here runs against small duck-typed fakes rather than real VTK -- composite-vs-leaf detection and mapper
input are both ducked the same way formats.py's own code ducks them (GetNumberOfBlocks/GetBlock, GetInput)."""
import types
from unittest.mock import MagicMock

import numpy as np
import pytest

import formats
from viewer_gltfanim import GltfAnimationMixin


# ----- fakes ----------------------------------------------------------------------------------------------------
class FakePoints:
    def __init__(self, n=3):
        self.n = n
        self.deep_copies_from = []

    def GetNumberOfPoints(self):
        return self.n

    def DeepCopy(self, other):
        self.deep_copies_from.append(other)
        self.n = other.n

    def Modified(self):
        pass


class FakeNormals:
    def __init__(self, n=3, tag="rest"):
        self.n = n
        self.tag = tag
        self.deep_copies_from = []

    def GetNumberOfTuples(self):
        return self.n

    def DeepCopy(self, other):
        self.deep_copies_from.append(other.tag)
        self.tag = other.tag

    def Modified(self):
        pass

    def NewInstance(self):
        return FakeNormals(self.n, self.tag)


class FakePointData:
    def __init__(self, normals=None):
        self._normals = normals

    def GetNormals(self):
        return self._normals


class FakePolyData:
    """A leaf: no GetNumberOfBlocks/GetBlock, so _iter_polydata_blocks treats it as a polydata."""

    def __init__(self, n_points=3, normals=None):
        self._points = FakePoints(n_points)
        self._point_data = FakePointData(normals)
        self.deep_copies_from = []

    def GetNumberOfPoints(self):
        return self._points.GetNumberOfPoints()

    def GetPoints(self):
        return self._points

    def GetPointData(self):
        return self._point_data

    def Modified(self):
        pass

    def NewInstance(self):
        return FakePolyData()

    def DeepCopy(self, other):
        self.deep_copies_from.append(other)
        self._points = FakePoints(other.GetNumberOfPoints())
        self._points.deep_copies_from.append(other.GetPoints())
        self._point_data = other._point_data


class FakeMultiBlock:
    """A composite: has GetNumberOfBlocks/GetBlock/GetMetaData, nested blocks allowed."""

    def __init__(self, blocks, names=None):
        self._blocks = blocks
        self._names = names or [None] * len(blocks)

    def GetNumberOfBlocks(self):
        return len(self._blocks)

    def GetBlock(self, i):
        return self._blocks[i]

    def GetMetaData(self, i):
        name = self._names[i]
        if name is None:
            return None
        return _FakeMeta(name)


class _FakeMeta:
    def __init__(self, name):
        self._name = name

    def Has(self, _key):
        return True

    def Get(self, _key):
        return self._name


class FakeMapper:
    def __init__(self, pd):
        self._pd = pd

    def GetInput(self):
        return self._pd


class FakeActor:
    def __init__(self, pd):
        self._mapper = FakeMapper(pd)

    def GetMapper(self):
        return self._mapper


class FakeReader:
    """Stands in for vtkGLTFReader: records Enable/Disable/UpdateTimeStep calls and returns whatever
    output_sequence says for the current time (one block-set per call, so tests can vary the deformation)."""

    def __init__(self, output):
        self.output = output
        self.enabled = set()
        self.times = []
        self.file_name = None
        self.deform_on = False
        self.frame_rate = None

    def SetFileName(self, p):
        self.file_name = p

    def ApplyDeformationsToGeometryOn(self):
        self.deform_on = True

    def SetFrameRate(self, fr):
        self.frame_rate = fr

    def Update(self):
        pass

    def EnableAnimation(self, i):
        self.enabled.add(i)

    def DisableAnimation(self, i):
        self.enabled.discard(i)

    def UpdateTimeStep(self, t):
        self.times.append(t)

    def GetOutputDataObject(self, _port):
        return self.output


# ----- _rigid_align: the rest-pose coordinate-frame fix (pure numpy, no VTK involved) ------------------------------
def test_rigid_align_recovers_a_known_rotation_and_translation():
    rng = np.random.default_rng(0)
    pts = rng.normal(size=(8, 3))
    theta = np.pi / 2
    r_true = np.array([[1, 0, 0], [0, np.cos(theta), -np.sin(theta)], [0, np.sin(theta), np.cos(theta)]])
    t_true = np.array([1.0, -2.0, 0.5])
    dst = pts @ r_true.T + t_true
    fit = formats._rigid_align(pts, dst)
    assert fit is not None
    r, t = fit
    assert np.allclose(r, r_true, atol=1e-6)
    assert np.allclose(t, t_true, atol=1e-6)


def test_rigid_align_is_the_identity_when_the_points_already_agree():
    rng = np.random.default_rng(1)
    pts = rng.normal(size=(6, 3))
    r, t = formats._rigid_align(pts, pts)
    assert np.allclose(r, np.eye(3), atol=1e-6)
    assert np.allclose(t, 0, atol=1e-6)


def test_rigid_align_returns_none_for_too_few_points():
    assert formats._rigid_align(np.zeros((2, 3)), np.zeros((2, 3))) is None


def test_rigid_align_returns_none_for_mismatched_shapes():
    assert formats._rigid_align(np.zeros((5, 3)), np.zeros((4, 3))) is None


def test_rigid_align_never_returns_a_reflection():
    """A reflection would turn the mesh inside out (flipped winding/normals) -- Kabsch must be constrained to a
    proper rotation (det +1), not just any orthogonal matrix."""
    rng = np.random.default_rng(2)
    pts = rng.normal(size=(5, 3))
    mirrored = pts.copy()
    mirrored[:, 0] *= -1                             # a genuine reflection: no rigid rotation can reproduce this
    r, _t = formats._rigid_align(pts, mirrored)
    assert np.linalg.det(r) == pytest.approx(1.0, abs=1e-6)


# ----- _iter_polydata_blocks --------------------------------------------------------------------------------------
def test_iter_blocks_yields_a_bare_leaf_as_itself():
    pd = FakePolyData()
    assert list(formats._iter_polydata_blocks(pd)) == [(None, pd)]


def test_iter_blocks_walks_a_flat_multiblock():
    a, b = FakePolyData(3), FakePolyData(5)
    mb = FakeMultiBlock([a, b], names=["Arm", "Leg"])
    assert list(formats._iter_polydata_blocks(mb)) == [("Arm", a), ("Leg", b)]


def test_iter_blocks_walks_nested_multiblocks_and_falls_back_to_the_parent_name():
    leaf = FakePolyData(7)
    inner = FakeMultiBlock([leaf], names=[None])            # the leaf itself carries no name
    outer = FakeMultiBlock([inner], names=["Body"])
    assert list(formats._iter_polydata_blocks(outer)) == [("Body", leaf)]


def test_iter_blocks_skips_none_blocks_and_tolerates_missing_metadata():
    mb = FakeMultiBlock([None, FakePolyData(2)], names=[None, None])
    assert list(formats._iter_polydata_blocks(mb)) == [(None, mb.GetBlock(1))]


def test_iter_blocks_of_none_yields_nothing():
    assert list(formats._iter_polydata_blocks(None)) == []


# ----- _match_gltf_skin_blocks --------------------------------------------------------------------------------
def test_match_pairs_actors_to_blocks_by_point_count():
    actors = [FakeActor(FakePolyData(4)), FakeActor(FakePolyData(9))]
    blocks = [("Leg", FakePolyData(9)), ("Arm", FakePolyData(4))]
    mapping = formats._match_gltf_skin_blocks(actors, blocks)
    assert mapping == {0: 1, 1: 0}


def test_match_leaves_out_an_ambiguous_tie_rather_than_guessing():
    actors = [FakeActor(FakePolyData(4))]
    blocks = [("A", FakePolyData(4)), ("B", FakePolyData(4))]    # two blocks share the actor's point count
    assert formats._match_gltf_skin_blocks(actors, blocks) == {}


def test_match_leaves_out_an_actor_whose_point_count_matches_nothing():
    actors = [FakeActor(FakePolyData(4)), FakeActor(FakePolyData(100))]
    blocks = [("A", FakePolyData(4))]
    assert formats._match_gltf_skin_blocks(actors, blocks) == {0: 0}


def test_match_with_no_actors_or_no_blocks_is_empty():
    assert formats._match_gltf_skin_blocks([], [("A", FakePolyData(4))]) == {}
    assert formats._match_gltf_skin_blocks([FakeActor(FakePolyData(4))], []) == {}


# ----- _build_gltf_skin_bridge ----------------------------------------------------------------------------------
def test_build_bridge_matches_actors_and_records_their_rest_pose(monkeypatch):
    rest_norm = FakeNormals(4, tag="rest")
    actor = FakeActor(FakePolyData(4, normals=rest_norm))
    reader_output = FakeMultiBlock([FakePolyData(4)], names=["Mesh"])
    reader = FakeReader(reader_output)
    monkeypatch.setattr(formats, "vtkGLTFReader", lambda: reader)
    monkeypatch.setattr(formats, "vtkPoints", FakePoints)
    bridge = formats._build_gltf_skin_bridge("/x.glb", [actor])
    assert bridge is not None
    assert bridge["mapping"] == {0: 0}
    assert reader.file_name == "/x.glb" and reader.deform_on and reader.frame_rate == 60
    rest_pd = bridge["rest"][0]
    assert rest_pd.GetNumberOfPoints() == 4
    assert rest_pd.GetPointData().GetNormals().tag == "rest"


def test_build_bridge_returns_none_when_the_reader_cannot_be_constructed(monkeypatch):
    def boom():
        raise RuntimeError("no gltf reader in this VTK build")
    monkeypatch.setattr(formats, "vtkGLTFReader", boom)
    assert formats._build_gltf_skin_bridge("/x.glb", [FakeActor(FakePolyData(4))]) is None


def test_build_bridge_returns_none_when_nothing_matches(monkeypatch):
    reader = FakeReader(FakeMultiBlock([FakePolyData(999)], names=["Mesh"]))
    monkeypatch.setattr(formats, "vtkGLTFReader", lambda: reader)
    bridge = formats._build_gltf_skin_bridge("/x.glb", [FakeActor(FakePolyData(4))])
    assert bridge is None


def test_build_bridge_returns_none_for_empty_reader_output(monkeypatch):
    reader = FakeReader(FakeMultiBlock([], names=[]))
    monkeypatch.setattr(formats, "vtkGLTFReader", lambda: reader)
    assert formats._build_gltf_skin_bridge("/x.glb", [FakeActor(FakePolyData(4))]) is None


# ----- pose_gltf_skin_bridge / restore_gltf_skin_bridge ----------------------------------------------------------
def _bridge_for(actor, deformed_pd):
    reader = FakeReader(FakeMultiBlock([deformed_pd], names=["Mesh"]))
    rest_pd = FakePolyData(actor.GetMapper().GetInput().GetNumberOfPoints())
    return {"reader": reader, "mapping": {0: 0}, "actors": [actor],
            "rest": {0: rest_pd}, "enabled": set()}


def test_pose_deforms_the_matched_actor_and_enables_the_clip():
    actor = FakeActor(FakePolyData(4))
    deformed = FakePolyData(4)
    bridge = _bridge_for(actor, deformed)
    assert formats.pose_gltf_skin_bridge(bridge, 2, 0.5) is True
    assert bridge["reader"].enabled == {2}
    assert bridge["reader"].times == [0.5]
    assert actor.GetMapper().GetInput().GetPoints().deep_copies_from == [deformed.GetPoints()]


def test_pose_switches_the_enabled_clip_on_a_later_call():
    actor = FakeActor(FakePolyData(4))
    bridge = _bridge_for(actor, FakePolyData(4))
    formats.pose_gltf_skin_bridge(bridge, 0, 0.0)
    assert bridge["reader"].enabled == {0}
    formats.pose_gltf_skin_bridge(bridge, 1, 0.0)
    assert bridge["reader"].enabled == {1}                 # the old clip was disabled, not left enabled alongside


def test_pose_copies_normals_when_tuple_counts_match():
    rest_norm = FakeNormals(4, tag="rest")
    actor = FakeActor(FakePolyData(4, normals=rest_norm))
    deformed_norm = FakeNormals(4, tag="deformed")
    bridge = _bridge_for(actor, FakePolyData(4, normals=deformed_norm))
    formats.pose_gltf_skin_bridge(bridge, 0, 0.1)
    assert rest_norm.tag == "deformed"


def test_pose_skips_a_part_whose_deformed_point_count_disagrees_with_the_rest_pose():
    actor = FakeActor(FakePolyData(4))
    bridge = _bridge_for(actor, FakePolyData(9))           # mismatched: something is off, don't guess
    assert formats.pose_gltf_skin_bridge(bridge, 0, 0.1) is False
    assert actor.GetMapper().GetInput().GetPoints().deep_copies_from == []


def test_pose_of_an_empty_bridge_is_a_safe_no_op():
    assert formats.pose_gltf_skin_bridge(None, 0, 0.0) is False
    assert formats.pose_gltf_skin_bridge({}, 0, 0.0) is False


def test_restore_puts_the_rest_pose_back_and_disables_animations():
    actor = FakeActor(FakePolyData(9))                     # posed to a different count than its own rest pose
    bridge = _bridge_for(actor, FakePolyData(9))
    formats.pose_gltf_skin_bridge(bridge, 3, 0.2)
    assert bridge["reader"].enabled == {3}
    formats.restore_gltf_skin_bridge(bridge)
    assert bridge["reader"].enabled == set()
    assert bridge["enabled"] == set()
    rest_pd = bridge["rest"][0]
    assert actor.GetMapper().GetInput().deep_copies_from[-1] is rest_pd
    assert actor.GetMapper().GetInput().GetNumberOfPoints() == rest_pd.GetNumberOfPoints()


def test_restore_of_an_empty_bridge_is_a_safe_no_op():
    formats.restore_gltf_skin_bridge(None)
    formats.restore_gltf_skin_bridge({})


# ----- attach: a model with a skinned clip gets a bridge; a plain one doesn't -------------------------------------
def test_attach_gltf_animation_builds_a_bridge_only_when_a_clip_is_skinned(monkeypatch):
    reader = FakeReader(FakeMultiBlock([FakePolyData(4)], names=["Mesh"]))
    monkeypatch.setattr(formats, "vtkGLTFReader", lambda: reader)

    class _FakeImp:
        def GetNumberOfAnimations(self):
            return 1

        def GetAnimationName(self, i):
            return "Walk"

        def GetTemporalInformation(self, i, tr, _nb, _ts):
            tr[0], tr[1] = 0.0, 1.0
            return True

    actors = [FakeActor(FakePolyData(4))]
    monkeypatch.setattr(formats, "_gltf_skinned_animation_indices", lambda path: {0})
    formats._attach_gltf_animation(actors, _FakeImp(), MagicMock(), MagicMock(), "/x.glb")
    assert actors[0]._gltf_anim_clips[0]["skinned"] is True
    assert actors[0]._gltf_skin_bridge is not None


def test_attach_gltf_animation_builds_no_bridge_for_an_unskinned_model(monkeypatch):
    built = []
    monkeypatch.setattr(formats, "_build_gltf_skin_bridge", lambda path, actors: built.append(1) or None)

    class _FakeImp:
        def GetNumberOfAnimations(self):
            return 1

        def GetAnimationName(self, i):
            return "Spin"

        def GetTemporalInformation(self, i, tr, _nb, _ts):
            tr[0], tr[1] = 0.0, 1.0
            return True

    actors = [FakeActor(FakePolyData(4))]
    monkeypatch.setattr(formats, "_gltf_skinned_animation_indices", lambda path: set())
    formats._attach_gltf_animation(actors, _FakeImp(), MagicMock(), MagicMock(), "/x.glb")
    assert built == []
    assert not hasattr(actors[0], "_gltf_skin_bridge")


# ----- end to end: build + pose actually correct a real orientation mismatch between reader and importer ----------
class _NpPoints:
    """A points object whose data is a real numpy array, so _rigid_align's fit is exercised for real (through the
    real formats.numpy_support, not a mock) rather than skipped the way the duck-typed Fake* classes above skip it."""

    def __init__(self, arr):
        self.arr = np.asarray(arr, dtype=np.float32)

    def GetNumberOfPoints(self):
        return self.arr.shape[0]

    def GetData(self):
        return self.arr

    def SetData(self, arr):
        self.arr = np.asarray(arr)

    def DeepCopy(self, other):
        self.arr = np.array(other.GetData() if hasattr(other, "GetData") else other, copy=True)

    def Modified(self):
        pass


class _NpNormals:
    def __init__(self, arr):
        self.arr = np.asarray(arr, dtype=np.float32)

    def GetNumberOfTuples(self):
        return self.arr.shape[0]

    def DeepCopy(self, other):
        self.arr = np.array(other.arr if hasattr(other, "arr") else other, copy=True)

    def Modified(self):
        pass

    def NewInstance(self):
        return _NpNormals(self.arr)


class _NpPolyData:
    def __init__(self, points_arr, normals_arr=None):
        self._points = _NpPoints(points_arr)
        self._normals = None if normals_arr is None else _NpNormals(normals_arr)

    def GetNumberOfPoints(self):
        return self._points.GetNumberOfPoints()

    def GetPoints(self):
        return self._points

    def GetPointData(self):
        return types.SimpleNamespace(GetNormals=lambda: self._normals)

    def Modified(self):
        pass

    def NewInstance(self):
        return _NpPolyData(self._points.arr)

    def DeepCopy(self, other):
        self._points = _NpPoints(np.array(other.GetPoints().arr, copy=True))
        other_norm = other.GetPointData().GetNormals()
        self._normals = None if other_norm is None else _NpNormals(np.array(other_norm.arr, copy=True))


def _identity_numpy_support(monkeypatch):
    """The real vtkmodules.util.numpy_support is stubbed out in this sandbox (no real VTK), so vtk_to_numpy /
    numpy_to_vtk are mocks that ignore their input -- fine for the rest of this file (alignment is skipped there,
    see this module's docstring), but this test needs the real round trip to prove the fix actually fires. The
    _NpPoints/_NpNormals fakes above already store and hand back plain numpy arrays, so the "conversion" is just
    returning the array unchanged either way.

    Important: this swaps the *name* `formats.numpy_support` to point at a throwaway namespace for the duration of
    this test, rather than patching attributes onto the real (stubbed) `vtkmodules.util.numpy_support` module
    object. That module is a single MagicMock shared and auto-vivified across the whole pytest session (see
    conftest.py), and setting attributes directly on it -- even via monkeypatch, which is supposed to undo itself --
    was observed to sometimes leave it with vtk_to_numpy/numpy_to_vtk explicitly deleted after this test's teardown
    (a MagicMock remembers an explicit delattr forever, including one monkeypatch performs during its own undo when
    it decides the attribute "didn't previously exist"), which then broke other, unrelated tests that access that
    same shared mock later in the same test session. Patching the module *reference* instead touches nothing shared."""
    monkeypatch.setattr(
        formats,
        "numpy_support",
        types.SimpleNamespace(
            vtk_to_numpy=lambda a: np.asarray(a),
            numpy_to_vtk=lambda a, deep=True: np.asarray(a),
        ),
    )


def test_a_rotated_rest_pose_is_corrected_and_the_correction_follows_into_posed_frames(monkeypatch):
    _identity_numpy_support(monkeypatch)
    base = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1]], dtype=np.float64)
    theta = np.pi / 2                                 # the exact kind of 90-degree mismatch reported against a real file
    rot = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=np.float64)
    reader_rest = base @ rot.T                        # the reader's rest pose: correct geometry, wrong orientation
    actor_rest = base                                 # the importer's rest pose: the orientation everything else uses
    actor = FakeActor(_NpPolyData(actor_rest, normals_arr=base))
    reader_output = FakeMultiBlock([_NpPolyData(reader_rest)], names=["Mesh"])
    reader = FakeReader(reader_output)
    monkeypatch.setattr(formats, "vtkGLTFReader", lambda: reader)

    bridge = formats._build_gltf_skin_bridge("/x.glb", [actor])
    assert bridge is not None and 0 in bridge["align"]

    deformed = base + np.array([0.2, 0.0, 0.0])       # some arbitrary skin deformation, still in reader-space
    reader.output = FakeMultiBlock([_NpPolyData(deformed @ rot.T)], names=["Mesh"])
    assert formats.pose_gltf_skin_bridge(bridge, 0, 0.5) is True
    posed = actor.GetMapper().GetInput().GetPoints().arr
    assert np.allclose(posed, deformed, atol=1e-4)    # back in the importer's orientation, not the reader's


# ----- viewer_gltfanim.py: routing a skinned clip's preview through the bridge instead of the importer -------------
class _SkinViewer(GltfAnimationMixin):
    def __init__(self, bridge):
        actor = MagicMock()
        actor._gltf_anim_clips = [{"name": "Walk", "start": 0.0, "duration": 2.0, "skinned": True}]
        actor._gltf_anim_rig = (MagicMock(), MagicMock(), MagicMock())
        actor._gltf_anim_actors = [actor]
        actor._gltf_skin_bridge = bridge
        self.actors = [actor]
        self.rw = MagicMock()


def test_preview_of_a_skinned_clip_uses_the_bridge_when_one_was_built(monkeypatch):
    calls = []
    monkeypatch.setattr("viewer_gltfanim.pose_gltf_skin_bridge",
                        lambda bridge, idx, t: calls.append((bridge, idx, t)) or True)
    bridge = object()
    v = _SkinViewer(bridge)
    v.preview_gltf_animation(0, 0.3)
    assert calls == [(bridge, 0, 0.3)]
    v.rw.Render.assert_called()


def test_preview_of_a_skinned_clip_with_no_bridge_does_nothing():
    v = _SkinViewer(None)
    v.preview_gltf_animation(0, 0.3)
    v.rw.Render.assert_not_called()


def test_gltf_skin_bridge_available_reflects_whether_one_was_built():
    assert _SkinViewer(object()).gltf_skin_bridge_available() is True
    assert _SkinViewer(None).gltf_skin_bridge_available() is False


def test_end_preview_restores_through_the_bridge_for_a_skinned_clip(monkeypatch):
    restored = []
    monkeypatch.setattr("viewer_gltfanim.pose_gltf_skin_bridge", lambda bridge, idx, t: True)
    monkeypatch.setattr("viewer_gltfanim.restore_gltf_skin_bridge", lambda bridge: restored.append(bridge))
    bridge = object()
    v = _SkinViewer(bridge)
    v.preview_gltf_animation(0, 0.3)
    v.end_gltf_preview()
    assert restored == [bridge]
    v.actors[0].GetMapper.return_value.StaticOn.assert_called_once()
