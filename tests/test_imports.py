"""Import every module of the program. A missing import or a misspelled name at module level (the kind of mistake
that otherwise only shows when the app is started) fails here. Runs with the stand-ins for Qt and VTK on CI."""
import importlib

import pytest


@pytest.mark.parametrize("name", ["formats", "analysis", "environment", "matcap", "panels", "library", "fileops", "compare",
                                  "gallery", "viewer", "app_info", "viewer_helpers", "viewer_widgets", "viewer_hud", "viewer_shading", "viewer_compare", "viewer_split", "viewer_camera", "viewer_environment", "viewer_ao", "viewer_scene", "viewer_uv", "viewer_uvgen", "viewer_measure", "viewer_analysis", "viewer_maps", "viewer_capture", "main", "cli", "export_cli", "comfy_actions", "uvgen", "trellis_tex", "thumb_env", "procedural_pano", "texture_ai", "ai_panel", "selftest", "gpucheck", "memcheck", "turntable", "media_export"])
def test_module_imports(name):
    importlib.import_module(name)


def test_viewer_does_not_depend_on_main():
    import ast
    import os
    root = os.path.join(os.path.dirname(__file__), "..")
    import glob
    files = glob.glob(os.path.join(root, "viewer*.py")) + [os.path.join(root, "app_info.py")]
    assert len(files) > 10
    for f in files:
        tree = ast.parse(open(f, encoding="utf-8").read())
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
               {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert "main" not in mods, f
