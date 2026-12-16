"""Exporting one embedded glTF/GLB animation clip (media_export.export_gltf_animation / run_gltf_export).

The guard clauses (no such clip, no WebP encoder, no ffmpeg) run everywhere -- they raise before touching the
viewport. The full render round-trip needs the real Qt and VTK (a real vtkGLTFImporter posing a real animated
file), so it's gated like the rest of this file's export tests and skipped under the headless stand-ins."""
import json
import base64

import numpy as np
import pytest

import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


class _StubViewer:
    """Just enough of a Viewer for export_gltf_animation's guard clauses: they must raise before anything else runs."""

    def __init__(self, clips):
        self._clips = clips
        self.path = ""
        self.shot_transparent = False

    def gltf_animation_clips(self):
        return self._clips


def test_export_gltf_animation_rejects_an_unknown_clip_index(tmp_path):
    import media_export
    with pytest.raises(RuntimeError):
        media_export.export_gltf_animation(_StubViewer([]), 0, {"fmt": "gif", "frames": 4, "fps": 12},
                                           str(tmp_path / "out.gif"))


def test_export_gltf_animation_rejects_webp_without_an_encoder(tmp_path, monkeypatch):
    import media_export
    monkeypatch.setattr(media_export, "webp_supported", lambda: False)
    clips = [{"name": "Spin", "start": 0.0, "duration": 1.0}]
    with pytest.raises(RuntimeError, match="WebP"):
        media_export.export_gltf_animation(_StubViewer(clips), 0, {"fmt": "webp", "frames": 4, "fps": 12},
                                           str(tmp_path / "out.webp"))


def test_export_gltf_animation_rejects_mp4_without_ffmpeg(tmp_path, monkeypatch):
    import media_export
    monkeypatch.setattr(media_export.T, "find_ffmpeg", lambda: "")
    clips = [{"name": "Spin", "start": 0.0, "duration": 1.0}]
    with pytest.raises(RuntimeError, match="ffmpeg"):
        media_export.export_gltf_animation(_StubViewer(clips), 0, {"fmt": "mp4", "frames": 4, "fps": 12},
                                           str(tmp_path / "out.mp4"))


def _write_spinning_triangle_gltf(path):
    """A one-triangle glTF with a one-second node-rotation animation (no skinning needed to exercise the pipeline)."""
    positions = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype="<f4")
    indices = np.array([0, 1, 2], dtype="<u2")
    times = np.array([0.0, 1.0], dtype="<f4")
    ang = np.pi / 2
    rotations = np.stack([np.array([0, 0, 0, 1], dtype="<f4"),
                          np.array([0, 0, np.sin(ang / 2), np.cos(ang / 2)], dtype="<f4")])
    buf = b""

    def add(arr):
        nonlocal buf
        off = len(buf)
        buf += arr.tobytes()
        buf += b"\x00" * ((-len(buf)) % 4)
        return off, len(arr.tobytes())

    pos_off, pos_len = add(positions)
    idx_off, idx_len = add(indices)
    time_off, time_len = add(times)
    rot_off, rot_len = add(rotations)
    doc = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "Triangle"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "animations": [{"name": "Spin", "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}],
                        "samplers": [{"input": 2, "interpolation": "LINEAR", "output": 3}]}],
        "buffers": [{"byteLength": len(buf)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": pos_off, "byteLength": pos_len, "target": 34962},
            {"buffer": 0, "byteOffset": idx_off, "byteLength": idx_len, "target": 34963},
            {"buffer": 0, "byteOffset": time_off, "byteLength": time_len},
            {"buffer": 0, "byteOffset": rot_off, "byteLength": rot_len},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "max": [1, 1, 0], "min": [0, 0, 0]},
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
            {"bufferView": 2, "componentType": 5126, "count": 2, "type": "SCALAR", "max": [1.0], "min": [0.0]},
            {"bufferView": 3, "componentType": 5126, "count": 2, "type": "VEC4"},
        ],
    }
    doc["buffers"][0]["uri"] = "data:application/octet-stream;base64," + base64.b64encode(buf).decode("ascii")
    path.write_text(json.dumps(doc))


@needs_qt
def test_export_gltf_animation_round_trip(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import formats
    import media_export
    app = QApplication.instance() or QApplication([])
    gltf_path = tmp_path / "spin.gltf"
    _write_spinning_triangle_gltf(gltf_path)
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 300)
        app.processEvents()
        actors = formats.load_scene(str(gltf_path))
        clips = getattr(actors[0], "_gltf_anim_clips", None)
        if not clips:
            pytest.skip("this VTK build did not report the embedded clip")
        v.show_model(actors, "spin", str(gltf_path))
        out = str(tmp_path / "frames")
        opts = {"fmt": "png", "frames": 4, "fps": 12, "long_side": 64}
        media_export.export_gltf_animation(v, 0, opts, out)
        assert len(list((tmp_path / "frames").glob("*.png"))) == 4
        assert v._gltf_anim_live is False                      # put back to rest pose afterwards
    finally:
        v.close()
