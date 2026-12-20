"""gleek_export against the stand-in main.py (no VTK, no window): argument validation happens in mcp_export.py itself,
and a real-looking export is simulated by the fake 'export' subcommand in test_mcp_server.FAKE."""
import json
import os

import pytest

pytest.importorskip("mcp")
pytest.importorskip("PIL")

import mcp_export as export_tools
from mcp_core import ToolError
from tests.test_mcp_server import call, setup, texts  # noqa: F401  (the fixture and helpers)


def js(app, name, args):
    return json.loads(texts(call(app, name, args)))


def test_exports_a_model_and_reports_counts(setup):
    app, cfg, models = setup
    r = js(app, "gleek_export", {"path": str(models / "a.glb"), "format": "obj"})
    assert r["ok"] and r["format"] == "obj" and r["objects"] == 2 and r["faces"] == 100
    assert r["path"].endswith("a.obj") and os.path.isfile(r["path"])
    assert str(cfg.out) in r["path"]                   # written inside the output folder, in its own new sub-folder


def test_no_materials_is_passed_through(setup):
    app, cfg, models = setup
    r = js(app, "gleek_export", {"path": str(models / "a.glb"), "format": "glb", "materials": False})
    assert r["ok"] and r["materials"] == 0 and r["textures"] == 0


def test_custom_name_and_format_choose_the_extension(setup):
    app, cfg, models = setup
    r = js(app, "gleek_export", {"path": str(models / "a.glb"), "format": "stl", "name": "converted"})
    assert r["ok"] and r["path"].endswith("converted.stl")


def test_bad_format_is_refused(setup):
    app, cfg, models = setup
    with pytest.raises(ToolError, match="format"):
        export_tools.export_model(cfg, str(models / "a.glb"), "fbx")


def test_glb_refuses_simplify(setup):
    app, cfg, models = setup
    r = js(app, "gleek_export", {"path": str(models / "a.glb"), "format": "glb", "simplify": 50})
    assert r["ok"] is False and "glb" in r["message"] and "simplify" in r["message"]


def test_simplify_out_of_range_is_refused(setup):
    app, cfg, models = setup
    assert js(app, "gleek_export", {"path": str(models / "a.glb"), "format": "obj", "simplify": 0})["ok"] is False
    assert js(app, "gleek_export", {"path": str(models / "a.glb"), "format": "obj", "simplify": 101})["ok"] is False


def test_bad_origin_is_refused(setup):
    app, cfg, models = setup
    with pytest.raises(ToolError, match="origin"):
        export_tools.export_model(cfg, str(models / "a.glb"), "obj", origin="sideways")


def test_path_outside_allowed_folders_is_refused(setup, tmp_path):
    app, cfg, models = setup
    outside = tmp_path / "outside.glb"
    outside.write_bytes(b"x")
    r = js(app, "gleek_export", {"path": str(outside), "format": "obj"})
    assert r["ok"] is False and "allowed" in r["message"]


def test_a_failing_export_is_reported(setup):
    app, cfg, models = setup
    (models / "fail.glb").write_bytes(b"x")
    r = js(app, "gleek_export", {"path": str(models / "fail.glb"), "format": "stl"})
    assert r["ok"] is False and "could not be exported" in r["message"]


def test_parts_accepts_a_list_and_rejects_nonsense(setup):
    app, cfg, models = setup
    r = js(app, "gleek_export", {"path": str(models / "a.glb"), "format": "obj", "parts": [1, "Lid"]})
    assert r["ok"]
    with pytest.raises(ToolError):
        export_tools.export_model(cfg, str(models / "a.glb"), "obj", parts=[{"x": 1}])


def test_name_must_be_a_plain_stem(setup):
    app, cfg, models = setup
    r = js(app, "gleek_export", {"path": str(models / "a.glb"), "format": "obj", "name": "../evil"})
    assert r["ok"] is False and "name" in r["message"]
