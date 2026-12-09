# -*- mode: python ; coding: utf-8 -*-
# PyInstaller recipe for Gleek3Deek.
#   Single .exe (default):   pyinstaller --noconfirm --clean gleek3deek.spec
#   Folder build (faster start-up):  set GLEEK_ONEDIR=1 first
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules

onedir = os.environ.get("GLEEK_ONEDIR") == "1"

datas, binaries, hiddenimports = [], [], []
hiddenimports += collect_submodules("vtkmodules")        # VTK loads its modules lazily
hiddenimports += ["cli", "render_cli", "selftest", "gpucheck", "memcheck", "turntable", "media_export", "comfy_client", "comfy_actions", "uvgen", "xatlas_worker", "settings_isolation", "trellis_tex", "thumb_env", "procedural_pano", "texture_ai", "ai_panel", "formats", "analysis", "analysis_model", "analysis_audit", "analysis_uv", "analysis_maps", "analysis_tasks", "matcap", "gallery", "environment", "panels", "panels_scene", "panels_dialogs", "panels_materials", "library", "fileops", "folderops", "main_widgets", "main_panes", "main_docks", "main_files", "main_folders", "main_library", "main_nav", "main_viewer", "compare", "viewer", "app_info", "viewer_helpers", "viewer_widgets", "viewer_hud", "viewer_shading", "viewer_compare", "viewer_split", "viewer_camera", "viewer_environment", "viewer_ao", "viewer_scene", "viewer_uv", "viewer_uvgen", "viewer_measure", "viewer_analysis", "viewer_maps", "viewer_capture", "viewer_bloom", "viewer_aa", "viewer_perf", "viewer_explode", "viewer_sharp", "turn", "partinfo", "vrml_parser", "usd_reader", "gpu_pref", "bloom", "filetypes", "preview", "gallery_details", "fileinfo", "mcp_server", "mcp_core", "part_select", "cad_materials", "panels_animation"]          # cli is only imported when a command-line option is used
for pkg in ("assimp_py", "DracoPy", "meshoptimizer"):                               # optional; skipped if not installed
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

# Keep the bundle smaller: nothing here uses these.
excludes = [
    "tkinter", "matplotlib", "scipy", "pandas", "IPython", "pytest", "cadquery",
    "mcp",       # optional: added beside the program by install_mcp_exe.bat (a half-bundled copy here would shadow the good one)
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.Qt3DCore",
    "PySide6.Qt3DRender", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtPdf",
    "PySide6.QtPdfWidgets", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtBluetooth",
    "PySide6.QtNetworkAuth", "PySide6.QtSensors", "PySide6.QtSerialPort",
]

icon = "assets/gleek3deek.ico" if os.path.exists("assets/gleek3deek.ico") else None

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

# Two programs from the same code: Gleek3Deek.exe (windowed: double-click, no console) and Gleek3Deekc.exe (console: for the
# command line, so a terminal waits for it, output can be redirected and the exit code can be read). Set GLEEK_NO_CONSOLE_EXE=1
# to build only the windowed one (the single-file build then needs half the disk space).
want_console = os.environ.get("GLEEK_NO_CONSOLE_EXE") != "1"

if onedir:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Gleek3Deek",
              console=False, upx=False, icon=icon)
    exes = [exe]
    if want_console:
        exes.append(EXE(pyz, a.scripts, [], exclude_binaries=True, name="Gleek3Deekc",
                        console=True, upx=False, icon=icon))
    coll = COLLECT(*exes, a.binaries, a.datas, name="Gleek3Deek", upx=False)
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="Gleek3Deek",
              console=False, upx=False, icon=icon)
    if want_console:
        exe_c = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="Gleek3Deekc",
                    console=True, upx=False, icon=icon)
