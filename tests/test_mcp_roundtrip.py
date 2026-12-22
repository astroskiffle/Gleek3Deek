"""mcp_roundtrip: the thin MCP-layer glue around asset_checks.check_roundtrip -- path checks and the allowed-folder
rule, no Qt. The checks themselves are covered by tests/test_asset_checks_roundtrip.py."""
import json

import pytest

import mcp_roundtrip as R
from mcp_core import Config, ToolError


def _gltf(path, doc=None):
    base = {"asset": {"version": "2.0"}, "nodes": [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": {}}]}],
            "materials": [{"name": "mat"}], "accessors": []}
    path.write_text(json.dumps(doc or base), encoding="utf-8")
    return path


@pytest.fixture
def world(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    before = _gltf(models / "before.gltf")
    after = _gltf(models / "after.gltf")
    cfg = Config(roots=[str(models)])
    return cfg, before, after


def test_no_permission_flag_needed(world):
    cfg, before, after = world
    out = R.compare_roundtrip(cfg, str(before), str(after))
    assert out["ok"] and out["findings"] == []


def test_needs_no_output_folder_either(world):
    cfg, before, after = world
    assert cfg.out is None                              # unlike gleek_copy_models, this never needs --out
    out = R.compare_roundtrip(cfg, str(before), str(after))
    assert out["ok"]


def test_paths_must_be_inside_allowed_folders(world, tmp_path):
    cfg, before, _after = world
    outside = tmp_path / "outside.gltf"
    _gltf(outside)
    with pytest.raises(ToolError):
        R.compare_roundtrip(cfg, str(before), str(outside))


def test_reports_the_real_paths(world):
    cfg, before, after = world
    out = R.compare_roundtrip(cfg, str(before), str(after))
    assert out["before"] == str(before) and out["after"] == str(after)
