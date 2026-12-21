"""Playing an embedded glTF/GLB animation in the shaded view (the Animation tab's preview).

formats.py keeps the vtkGLTFImporter that loaded the current model alive (on self.actors[0], as `_gltf_anim_rig`
and `_gltf_anim_clips`) whenever the file has embedded animations, since VTK's own importer already knows how to
pose a clip at any time (vtkImporter.UpdateAtTimeValue) -- there is no skinning or keyframe math to do here, only
plumbing: pose, render, and put the mesh back to a plain static one when the preview isn't running (VTK mappers are
told StaticOn at load, for speed, which would otherwise hide every pose change).

A clip that moves a skeleton ("skinned") can't be played this way: the importer moves the joints but never
re-skins the mesh to follow them. For those, formats.py may have also built a `_gltf_skin_bridge` (a second,
experimental VTK reader that computes the real deformation -- see formats.py's long comment above
`_build_gltf_skin_bridge` for what it is and what's still unverified about it); if it built one, this module poses
through that instead of through the importer, for a skinned clip only. If it didn't (couldn't match the file's
parts with confidence), skinned clips still just don't move, exactly as before this existed."""
from __future__ import annotations

from formats import pose_gltf_skin_bridge, restore_gltf_skin_bridge


class GltfAnimationMixin:
    """Methods of Viewer: preview an embedded glTF/GLB animation clip (preview only -- no export)."""

    def gltf_animation_clips(self) -> list:
        """The embedded clips of the current model: [{"name", "start", "duration"}, ...] (empty for everything else)."""
        if not self.actors:
            return []
        return list(getattr(self.actors[0], "_gltf_anim_clips", None) or [])

    def _gltf_rig(self):
        """(importer, render window, renderer) kept alive by formats.py, or None for a model with no embedded clips."""
        return getattr(self.actors[0], "_gltf_anim_rig", None) if self.actors else None

    def _gltf_skin_bridge(self):
        """The experimental skin-deform bridge formats.py built for this model, or None (no skinned clips, or no
        confident match was found -- see formats.py's comment on `_build_gltf_skin_bridge`)."""
        return getattr(self.actors[0], "_gltf_skin_bridge", None) if self.actors else None

    def gltf_skin_bridge_available(self) -> bool:
        """Whether a skinned clip of the current model can actually be previewed (see _gltf_skin_bridge)."""
        return self._gltf_skin_bridge() is not None

    def preview_gltf_animation(self, clip_index: int, t: float):
        """Pose the model's embedded clip at time t (seconds from the clip's own start) and show it."""
        rig = self._gltf_rig()
        clips = self.gltf_animation_clips()
        if rig is None or not (0 <= clip_index < len(clips)):
            return
        imp, _rw, _ren = rig
        actors = getattr(self.actors[0], "_gltf_anim_actors", None) or self.actors
        skinned = bool(clips[clip_index].get("skinned"))
        bridge = self._gltf_skin_bridge() if skinned else None
        if skinned and bridge is None:
            return                                      # no confident bridge for this file: stay disabled, as before
        if not getattr(self, "_gltf_anim_live", False):
            for a in actors:
                try:
                    a.GetMapper().StaticOff()          # the pose is about to change every frame: let the mapper notice
                except Exception:
                    pass
            self._gltf_anim_live = True
        if skinned:
            if not pose_gltf_skin_bridge(bridge, clip_index, float(t)):
                return
            self._gltf_anim_clip_index = clip_index
            self._gltf_anim_skinned = True
        else:
            if getattr(self, "_gltf_anim_clip_index", None) != clip_index or getattr(self, "_gltf_anim_skinned", False):
                try:                                    # only one clip plays at a time: leaving an old one enabled
                    for i in range(len(clips)):          # would blend its pose into the one just chosen
                        if i != clip_index and imp.IsAnimationEnabled(i):
                            imp.DisableAnimation(i)
                    if not imp.IsAnimationEnabled(clip_index):
                        imp.EnableAnimation(clip_index)
                except Exception:
                    pass
                self._gltf_anim_clip_index = clip_index
                self._gltf_anim_skinned = False
            try:
                imp.UpdateAtTimeValue(clips[clip_index]["start"] + float(t))
            except Exception:
                return
        self.rw.Render()

    def end_gltf_preview(self):
        """Put the model back to its rest pose and plain static mapper (called when the preview stops or the model changes)."""
        if not getattr(self, "_gltf_anim_live", False):
            return
        self._gltf_anim_live = False
        rig = self._gltf_rig()
        idx = getattr(self, "_gltf_anim_clip_index", None)
        was_skinned = getattr(self, "_gltf_anim_skinned", False)
        self._gltf_anim_clip_index = None
        self._gltf_anim_skinned = False
        if was_skinned:
            try:
                restore_gltf_skin_bridge(self._gltf_skin_bridge())
            except Exception:
                pass
        elif rig is not None:
            imp, _rw, _ren = rig
            clips = self.gltf_animation_clips()
            try:
                if idx is not None and 0 <= idx < len(clips):
                    imp.UpdateAtTimeValue(clips[idx]["start"])
                    if imp.IsAnimationEnabled(idx):
                        imp.DisableAnimation(idx)
            except Exception:
                pass
        actors = getattr(self.actors[0], "_gltf_anim_actors", None) if self.actors else None
        for a in actors or self.actors:
            try:
                a.GetMapper().StaticOn()
            except Exception:
                pass
        try:
            self.rw.Render()
        except Exception:
            pass
