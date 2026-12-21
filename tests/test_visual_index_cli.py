"""visual-index CLI: mainly the same drop_missing_in_scope regression covered for the MCP tool in
test_mcp_visual.py, but reproduced here since visual_index_cli.py has its own separate (and, until fixed, separately
buggy) copy of the "no pending models" cleanup path."""
import hashlib
import json
import os

import numpy as np
import pytest

import visual_index as vi
import visual_index_cli as cli


def _vec(text: str, dim: int = 8) -> np.ndarray:
    h = hashlib.sha256(text.encode()).digest()
    v = np.frombuffer((h * ((dim // len(h)) + 1))[:dim * 4], dtype=np.uint8).astype(np.float32).reshape(dim, 4).sum(1)
    v = v - v.mean()
    n = np.linalg.norm(v)
    return v / n if n else v


def _model(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_a_folder_scoped_cli_build_does_not_drop_entries_from_other_folders(tmp_path, monkeypatch, capsys):
    root = tmp_path / "models"
    other = _model(root / "other" / "bike.glb", b"b" * 1000)
    sub = _model(root / "sub" / "widget.glb", b"w" * 1000)
    libp = tmp_path / "gleek3deek-library.json"
    libp.write_text(json.dumps({"gleek3deek_library": 1, "files": {}, "smart_folders": {}, "favourite_folders": []}),
                     encoding="utf-8")

    idx = vi.VisualIndex(vi.visual_index_path(str(libp)))
    import library as lib_mod
    idx.set(lib_mod.fingerprint(str(other)), _vec("other"), str(other))
    idx.set(lib_mod.fingerprint(str(sub)), _vec("sub"), str(sub))
    idx.save()
    assert len(idx) == 2

    monkeypatch.setattr(cli.vi, "available", lambda: True)
    code = cli.run([str(root / "sub"), "--library", str(libp)])   # sub's only model is already indexed
    assert code == 0

    reloaded = vi.VisualIndex.load(vi.visual_index_path(str(libp)))
    assert len(reloaded) == 2                                      # "other" must survive, not just "sub"
    assert set(reloaded.entries) == set(idx.entries)
    out = capsys.readouterr().out
    assert "Removed" not in out                                    # nothing was actually stale


def test_cli_build_refreshes_the_path_of_a_renamed_model(tmp_path, monkeypatch, capsys):
    # Regression: a renamed/moved model keeps its content_id, so it was always "already indexed" and excluded from
    # `pending` -- meaning nothing ever refreshed its stored path, even on repeated rebuilds, which then made
    # --search silently drop it (it skips any hit whose stored path is no longer a file).
    import library as lib_mod
    root = tmp_path / "models"
    old = _model(root / "widget_old_name.glb", b"w" * 1000)
    libp = tmp_path / "gleek3deek-library.json"
    libp.write_text(json.dumps({"gleek3deek_library": 1, "files": {}, "smart_folders": {}, "favourite_folders": []}),
                     encoding="utf-8")

    idx = vi.VisualIndex(vi.visual_index_path(str(libp)))
    cid = lib_mod.fingerprint(str(old))
    idx.set(cid, _vec("widget"), str(old))
    idx.save()

    new = root / "widget_new_name.glb"
    os.rename(old, new)                                             # same content, new path -- same content_id

    monkeypatch.setattr(cli.vi, "available", lambda: True)
    code = cli.run([str(root), "--library", str(libp)])
    assert code == 0

    reloaded = vi.VisualIndex.load(vi.visual_index_path(str(libp)))
    assert reloaded.entries[cid]["path"] == str(new)
    out = capsys.readouterr().out
    assert "Updated the stored path of 1 renamed or moved model" in out
