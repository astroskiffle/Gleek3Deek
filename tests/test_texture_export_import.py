"""Texture export/import (Materials > Textures tab: "Export textures…", "Import texture…").

Qt itself (QImage) is stubbed out on a CI runner with no PySide6 (see conftest.py), so these tests exercise
export_textures()'s own naming/collision/failure logic by faking its two Qt-touching dependencies
(texture_to_array, array_to_qimage) rather than constructing real images. role_slug() is pure and needs no fake."""
import numpy as np
import pytest

ta = pytest.importorskip("texture_ai")


def test_role_slug():
    assert ta.role_slug("Base colour") == "base_colour"
    assert ta.role_slug("Occlusion / roughness / metallic") == "occlusion_roughness_metallic"
    assert ta.role_slug("  Normal Map!! ") == "normal_map"
    assert ta.role_slug("Emissive") == "emissive"


class _FakeImg:
    """A stand-in for the QImage array_to_qimage() would normally return, so export_textures() can be tested
    without a real Qt. .save() writes an empty file, so 'the file now exists' can still be checked."""

    def __init__(self, h, w, ok=True):
        self._h, self._w, self._ok = h, w, ok

    def width(self):
        return self._w

    def height(self):
        return self._h

    def save(self, path, fmt):
        if self._ok:
            open(path, "wb").close()
        return self._ok


def test_export_textures_names_files_by_role_and_size_and_skips_unreadable(tmp_path, monkeypatch):
    good = {"role": "Base colour", "tex": object()}
    bad = {"role": "Normal map", "tex": object()}
    arrs = {id(good["tex"]): np.zeros((2, 4, 3), dtype=np.uint8), id(bad["tex"]): None}
    monkeypatch.setattr("analysis.texture_to_array", lambda tex, max_side: arrs[id(tex)])
    monkeypatch.setattr(ta, "array_to_qimage", lambda arr: _FakeImg(arr.shape[0], arr.shape[1]))

    saved, failed = ta.export_textures([good, bad], str(tmp_path))

    assert saved == ["base_colour_4x2.png"]
    assert failed == ["Normal map: pixels can't be read"]
    assert (tmp_path / "base_colour_4x2.png").exists()


def test_export_textures_never_overwrites_a_same_named_file(tmp_path, monkeypatch):
    e1 = {"role": "Emissive", "tex": object()}
    e2 = {"role": "Emissive", "tex": object()}            # same role and size: would collide on name
    arrs = {id(e1["tex"]): np.zeros((1, 1, 3), np.uint8), id(e2["tex"]): np.ones((1, 1, 3), np.uint8)}
    monkeypatch.setattr("analysis.texture_to_array", lambda tex, max_side: arrs[id(tex)])
    monkeypatch.setattr(ta, "array_to_qimage", lambda arr: _FakeImg(arr.shape[0], arr.shape[1]))

    saved, failed = ta.export_textures([e1, e2], str(tmp_path))

    assert saved == ["emissive_1x1.png", "emissive_1x1_2.png"]
    assert not failed
    assert (tmp_path / "emissive_1x1.png").exists() and (tmp_path / "emissive_1x1_2.png").exists()


def test_export_textures_reports_a_write_failure_without_stopping(tmp_path, monkeypatch):
    fails = {"role": "Base colour", "tex": object()}
    ok = {"role": "Normal map", "tex": object()}
    arrs = {id(fails["tex"]): np.zeros((1, 1, 3), np.uint8), id(ok["tex"]): np.zeros((1, 1, 3), np.uint8)}
    monkeypatch.setattr("analysis.texture_to_array", lambda tex, max_side: arrs[id(tex)])
    order = iter([False, True])                               # export_textures() processes entries in order: fails, then ok
    monkeypatch.setattr(ta, "array_to_qimage", lambda arr: _FakeImg(1, 1, ok=next(order)))

    saved, failed = ta.export_textures([fails, ok], str(tmp_path))

    assert saved == ["normal_map_1x1.png"]
    assert len(failed) == 1 and failed[0].startswith("Base colour: could not write")
