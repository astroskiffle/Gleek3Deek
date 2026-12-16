"""Embedded glTF/GLB animation: enumerating clips from the importer (formats.py), and previewing one in the
viewport (viewer_gltfanim.py). Both run against a plain fake importer -- no real VTK needed, since vtkGLTFImporter's
animation API (GetNumberOfAnimations/GetAnimationName/GetTemporalInformation/UpdateAtTimeValue/...) is duck-typed
here exactly as formats.py and viewer_gltfanim.py call it."""
import json
from unittest.mock import MagicMock

import formats
from viewer_gltfanim import GltfAnimationMixin


class _FakeImporter:
    """Stands in for vtkGLTFImporter: just the animation methods, with named (name, start, duration) clips."""

    def __init__(self, clips=(("Walk", 0.0, 2.0), ("Idle", 0.0, 1.5))):
        self._clips = clips
        self._enabled = set()
        self.poses = []                                   # every UpdateAtTimeValue(t) call, in order

    def GetNumberOfAnimations(self):
        return len(self._clips)

    def GetAnimationName(self, i):
        return self._clips[i][0]

    def GetTemporalInformation(self, i, time_range, _nb_ref, _time_steps):
        _name, start, dur = self._clips[i]
        time_range[0], time_range[1] = start, start + dur
        return True

    def EnableAnimation(self, i):
        self._enabled.add(i)

    def DisableAnimation(self, i):
        self._enabled.discard(i)

    def IsAnimationEnabled(self, i):
        return i in self._enabled

    def UpdateAtTimeValue(self, t):
        self.poses.append(t)
        return True


# ----- formats.py: enumerating clips and deciding whether to keep the importer alive -------------------------------
def test_gltf_animation_clips_reads_name_and_duration():
    clips = formats._gltf_animation_clips(_FakeImporter())
    assert [c["name"] for c in clips] == ["Walk", "Idle"]
    assert clips[0]["duration"] == 2.0
    assert clips[1]["duration"] == 1.5


def test_gltf_animation_clips_is_empty_for_an_importer_with_no_animations():
    assert formats._gltf_animation_clips(_FakeImporter(clips=())) == []


def test_attach_gltf_animation_stashes_clips_and_rig_on_the_first_actor():
    actors = [MagicMock(), MagicMock()]
    imp = _FakeImporter()
    rw, ren = MagicMock(), MagicMock()
    formats._attach_gltf_animation(actors, imp, rw, ren, "")
    assert [c["name"] for c in actors[0]._gltf_anim_clips] == ["Walk", "Idle"]
    assert actors[0]._gltf_anim_rig == (imp, rw, ren)
    assert actors[0]._gltf_anim_actors == actors


def test_attach_gltf_animation_stashes_nothing_for_a_model_with_no_embedded_clips():
    actors = [MagicMock(), MagicMock()]
    del actors[0]._gltf_anim_clips                        # a MagicMock auto-creates attributes; start with none set
    formats._attach_gltf_animation(actors, _FakeImporter(clips=()), MagicMock(), MagicMock(), "")
    assert not hasattr(actors[0], "_gltf_anim_clips")


# ----- viewer_gltfanim.py: posing the model from the Animation tab's preview ----------------------------------------
class _V(GltfAnimationMixin):
    """Just enough of a Viewer: an importer-backed model (or a plain one with no embedded clips)."""

    def __init__(self, clips=(("Walk", 0.0, 2.0), ("Idle", 0.0, 1.5)), with_rig=True):
        self.imp = _FakeImporter(clips)
        actors = [MagicMock(), MagicMock()]
        if with_rig:
            formats._attach_gltf_animation(actors, self.imp, MagicMock(), MagicMock(), "")
        else:
            del actors[0]._gltf_anim_clips
            del actors[0]._gltf_anim_rig
            del actors[0]._gltf_anim_actors
        self.actors = actors
        self.rw = MagicMock()


def test_gltf_animation_clips_reflects_the_current_model():
    v = _V()
    assert [c["name"] for c in v.gltf_animation_clips()] == ["Walk", "Idle"]
    v2 = _V(with_rig=False)
    assert v2.gltf_animation_clips() == []


def test_preview_poses_the_importer_and_turns_the_mapper_non_static_once():
    v = _V()
    v.preview_gltf_animation(0, 0.5)
    assert v.imp.poses == [0.5]
    for a in v.actors:
        a.GetMapper.return_value.StaticOff.assert_called_once()
    v.rw.Render.assert_called()
    v.preview_gltf_animation(0, 0.6)                      # a second frame must not call StaticOff again
    for a in v.actors:
        a.GetMapper.return_value.StaticOff.assert_called_once()


def test_preview_switching_clips_disables_the_previous_one():
    v = _V()
    v.preview_gltf_animation(0, 0.1)
    assert v.imp.IsAnimationEnabled(0) and not v.imp.IsAnimationEnabled(1)
    v.preview_gltf_animation(1, 0.1)
    assert v.imp.IsAnimationEnabled(1) and not v.imp.IsAnimationEnabled(0)


def test_preview_with_an_out_of_range_clip_index_does_nothing():
    v = _V(clips=())
    v.preview_gltf_animation(0, 0.1)
    assert v.imp.poses == []
    v.rw.Render.assert_not_called()


def test_end_preview_returns_to_the_clips_own_start_and_restores_static():
    v = _V()
    v.preview_gltf_animation(0, 1.7)
    v.end_gltf_preview()
    assert v.imp.poses[-1] == 0.0                          # the clip's own start time, not t=0 of the app's clock
    assert not v.imp.IsAnimationEnabled(0)
    for a in v.actors:
        a.GetMapper.return_value.StaticOn.assert_called_once()


def test_end_preview_before_any_preview_is_a_safe_no_op():
    v = _V()
    v.end_gltf_preview()
    v.rw.Render.assert_not_called()
    assert v.imp.poses == []


def test_end_preview_on_a_model_with_no_rig_is_a_safe_no_op():
    v = _V(with_rig=False)
    v.end_gltf_preview()
    v.rw.Render.assert_not_called()


# ----- skinned/rigged clips: VTK's importer moves the joints but can't re-skin the mesh to follow them -------------
def _write_gltf_doc(path, doc):
    path.write_text(json.dumps(doc))


def test_skinned_animation_indices_flags_only_clips_that_drive_a_joint(tmp_path):
    doc = {
        "asset": {"version": "2.0"},
        "nodes": [{"name": "Hips"}, {"name": "Prop"}],
        "skins": [{"joints": [0]}],
        "animations": [
            {"name": "Walk", "channels": [{"target": {"node": 0, "path": "rotation"}}]},
            {"name": "Spin", "channels": [{"target": {"node": 1, "path": "rotation"}}]},
        ],
    }
    p = tmp_path / "rig.gltf"
    _write_gltf_doc(p, doc)
    assert formats._gltf_skinned_animation_indices(str(p)) == {0}


def test_skinned_animation_indices_is_empty_with_no_skin():
    doc = {"asset": {"version": "2.0"}, "nodes": [{"name": "Prop"}],
           "animations": [{"name": "Spin", "channels": [{"target": {"node": 0, "path": "rotation"}}]}]}
    import tempfile, os
    fd, path = tempfile.mkstemp(suffix=".gltf")
    try:
        os.write(fd, json.dumps(doc).encode())
        os.close(fd)
        assert formats._gltf_skinned_animation_indices(path) == set()
    finally:
        os.remove(path)


def test_skinned_animation_indices_is_empty_for_a_missing_or_unreadable_file():
    assert formats._gltf_skinned_animation_indices("/no/such/file.gltf") == set()


def test_gltf_animation_clips_marks_skinned_clips_using_the_path(tmp_path):
    doc = {
        "asset": {"version": "2.0"},
        "nodes": [{"name": "Hips"}, {"name": "Prop"}],
        "skins": [{"joints": [0]}],
        "animations": [
            {"name": "Walk", "channels": [{"target": {"node": 0, "path": "rotation"}}]},
            {"name": "Spin", "channels": [{"target": {"node": 1, "path": "rotation"}}]},
        ],
    }
    p = tmp_path / "rig.gltf"
    _write_gltf_doc(p, doc)
    clips = formats._gltf_animation_clips(_FakeImporter(clips=(("Walk", 0.0, 2.0), ("Spin", 0.0, 1.0))), str(p))
    assert clips[0]["skinned"] is True
    assert clips[1]["skinned"] is False


def test_gltf_animation_clips_without_a_path_assumes_nothing_is_skinned():
    clips = formats._gltf_animation_clips(_FakeImporter())
    assert all(c["skinned"] is False for c in clips)
