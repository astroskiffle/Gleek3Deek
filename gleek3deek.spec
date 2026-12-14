# -*- mode: python ; coding: utf-8 -*-
# PyInstaller recipe for Gleek3Deek.
#   build_exe.bat makes the folder build (dist\Gleek3Deek\, starts at once); build_exe.bat onefile makes a single .exe.
#   Run by hand:  pyinstaller --noconfirm --clean gleek3deek.spec         -> single .exe
#                 set GLEEK_ONEDIR=1 first for the folder build
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules

onedir = os.environ.get("GLEEK_ONEDIR") == "1"

datas, binaries, hiddenimports = [], [], []
hiddenimports += collect_submodules("vtkmodules")        # VTK loads its modules lazily
# Our own code only statically references PIL.Image/PIL.ImageDraw, so that's all PyInstaller would normally bundle. But the
# optional visual-search add-on's open_clip/torchvision (installed beside the program, in extras/, invisible to PyInstaller's
# analysis) reach into other PIL submodules (ImageEnhance, ...) at runtime. Bundle all of PIL rather than add them one at a time.
hiddenimports += collect_submodules("PIL")
hiddenimports += ["cli", "render_cli", "selftest", "gpucheck", "memcheck", "turntable", "media_export", "comfy_client", "comfy_actions", "uvgen", "xatlas_worker", "formats_check", "settings_isolation", "trellis_tex", "thumb_env", "procedural_pano", "texture_ai", "ai_panel", "formats", "analysis", "analysis_model", "analysis_audit", "analysis_uv", "analysis_maps", "analysis_tasks", "matcap", "gallery", "environment", "panels", "panels_scene", "panels_dialogs", "panels_materials", "library", "fileops", "folderops", "main_widgets", "main_panes", "main_docks", "main_files", "main_folders", "main_library", "main_nav", "main_viewer", "compare", "viewer", "app_info", "viewer_helpers", "viewer_widgets", "viewer_hud", "viewer_shading", "viewer_compare", "viewer_split", "viewer_camera", "viewer_environment", "viewer_ao", "viewer_scene", "viewer_uv", "viewer_uvgen", "viewer_measure", "viewer_analysis", "viewer_maps", "viewer_capture", "viewer_bloom", "viewer_aa", "viewer_perf", "viewer_explode", "viewer_sharp", "turn", "partinfo", "vrml_parser", "usd_reader", "gpu_pref", "bloom", "filetypes", "preview", "gallery_details", "fileinfo", "mcp_server", "scene_nodes", "mcp_core", "mcp_insight", "mcp_notes", "mcp_tidy", "mcp_assets", "mcp_batch", "mcp_library_write", "part_select", "asset_checks", "cad_materials", "panels_animation", "visual_index", "visual_index_cli", "mcp_visual"]          # cli is only imported when a command-line option is used
# Standard-library modules the optional MCP add-on needs (it is installed beside the program, so PyInstaller never sees its imports).
# Found by importing every module of mcp and its packages and listing the standard-library modules they pulled in, plus the Windows-only ones.
# A missing one shows up as "No module named ..." in `Gleek3Deekc.exe mcp --check`.
MCP_STDLIB = ["_overlapped", "_winapi", "_zoneinfo", "abc", "argparse", "array", "ast", "asyncio", "asyncio.base_events", "asyncio.base_futures", "asyncio.base_subprocess", "asyncio.base_tasks", "asyncio.constants", "asyncio.coroutines", "asyncio.events", "asyncio.exceptions", "asyncio.format_helpers", "asyncio.futures", "asyncio.locks", "asyncio.log", "asyncio.mixins", "asyncio.proactor_events", "asyncio.protocols", "asyncio.queues", "asyncio.runners", "asyncio.selector_events", "asyncio.sslproto", "asyncio.staggered", "asyncio.streams", "asyncio.subprocess", "asyncio.taskgroups", "asyncio.tasks", "asyncio.threads", "asyncio.timeouts", "asyncio.transports", "asyncio.trsock", "asyncio.unix_events", "asyncio.windows_events", "asyncio.windows_utils", "atexit", "base64", "binascii", "bisect", "builtins", "bz2", "calendar", "codecs", "collections", "collections.abc", "colorsys", "concurrent", "concurrent.futures", "concurrent.futures._base", "configparser", "contextlib", "contextvars", "copy", "copyreg", "ctypes", "ctypes._endian", "ctypes.util", "ctypes.wintypes", "dataclasses", "datetime", "decimal", "difflib", "dis", "email", "email._encoded_words", "email._header_value_parser", "email._parseaddr", "email._policybase", "email.base64mime", "email.charset", "email.contentmanager", "email.encoders", "email.errors", "email.feedparser", "email.generator", "email.header", "email.headerregistry", "email.iterators", "email.message", "email.parser", "email.policy", "email.quoprimime", "email.utils", "encodings", "enum", "errno", "fnmatch", "fractions", "functools", "getopt", "gettext", "glob", "hashlib", "heapq", "hmac", "html", "html.entities", "http", "http.client", "http.cookiejar", "http.cookies", "importlib", "importlib._abc", "importlib._bootstrap", "importlib._bootstrap_external", "importlib.abc", "importlib.machinery", "importlib.metadata", "importlib.metadata._adapters", "importlib.metadata._collections", "importlib.metadata._functools", "importlib.metadata._itertools", "importlib.metadata._meta", "importlib.metadata._text", "importlib.readers", "importlib.resources", "importlib.resources._adapters", "importlib.resources._common", "importlib.resources._functional", "importlib.resources._itertools", "importlib.resources.abc", "importlib.resources.readers", "importlib.util", "inspect", "io", "ipaddress", "itertools", "json", "json.decoder", "json.encoder", "json.scanner", "keyword", "linecache", "locale", "logging", "logging.config", "logging.handlers", "lzma", "marshal", "math", "mimetypes", "msvcrt", "multiprocessing", "multiprocessing.connection", "multiprocessing.context", "multiprocessing.process", "multiprocessing.reduction", "multiprocessing.util", "nt", "ntpath", "numbers", "opcode", "operator", "os", "os.path", "pathlib", "pathlib._abc", "pathlib._local", "pickle", "pkgutil", "platform", "pprint", "queue", "quopri", "random", "re", "re._casefix", "re._compiler", "re._constants", "re._parser", "reprlib", "runpy", "secrets", "select", "selectors", "shlex", "shutil", "signal", "site", "socket", "socketserver", "ssl", "stat", "string", "struct", "subprocess", "sys", "sysconfig", "tarfile", "tempfile", "textwrap", "threading", "time", "token", "tokenize", "traceback", "types", "typing", "tzdata", "unicodedata", "urllib", "urllib.error", "urllib.parse", "urllib.request", "urllib.response", "uuid", "warnings", "weakref", "winreg", "zipfile", "zipfile._path", "zipfile._path.glob", "zipimport", "zlib", "zoneinfo", "zoneinfo._common", "zoneinfo._tzpath", "zoneinfo._zoneinfo"]
hiddenimports += MCP_STDLIB

# Standard-library modules the optional visual-search add-on (install_visual_search_exe.bat: torch, open-clip-torch) needs,
# that nothing else in the frozen program imports, so PyInstaller never bundles them on its own. Found the same way as
# MCP_STDLIB: run `Gleek3Deekc.exe visual-index --search x` (or gleek_visual_search) and add whatever "No module named ..."
# names next.
VISUAL_STDLIB = ["modulefinder"]
hiddenimports += VISUAL_STDLIB

# Standard-library modules the optional USD / CAD add-on (install_formats_exe.bat) needs. cadquery and the packages it brings (scipy, numba,
# casadi, ezdxf, trame, ...) are installed beside the program, so PyInstaller never sees their imports. Found by reading every import
# in the installed packages (the ones inside functions too) and keeping the standard-library names; the packages are collected whole.
# A missing one shows up as "No module named ..." in `Gleek3Deekc.exe formats-check cad`.
CAD_STDLIB = ['_socket', '_ssl', '_thread', 'abc', 'argparse', 'array', 'ast', 'atexit', 'base64', 'bdb', 'binascii', 'bisect', 'bz2', 'cProfile', 'calendar', 'cmath', 'code', 'codecs', 'colorsys', 'configparser', 'contextlib', 'contextvars', 'copy', 'copyreg', 'csv', 'dataclasses', 'datetime', 'decimal', 'difflib', 'dis', 'doctest', 'enum', 'errno', 'faulthandler', 'filecmp', 'fnmatch', 'fractions', 'functools', 'gc', 'getopt', 'getpass', 'gettext', 'glob', 'graphlib', 'gzip', 'hashlib', 'heapq', 'hmac', 'inspect', 'io', 'ipaddress', 'itertools', 'keyword', 'linecache', 'locale', 'marshal', 'math', 'mimetypes', 'mmap', 'netrc', 'numbers', 'opcode', 'operator', 'optparse', 'os', 'pdb', 'pickle', 'pickletools', 'pkgutil', 'platform', 'plistlib', 'pprint', 'profile', 'pstats', 'pyclbr', 'pydoc', 'queue', 'random', 're', 'reprlib', 'runpy', 'secrets', 'select', 'selectors', 'shlex', 'shutil', 'signal', 'site', 'socket', 'socketserver', 'ssl', 'stat', 'statistics', 'string', 'struct', 'subprocess', 'sysconfig', 'tarfile', 'tempfile', 'textwrap', 'threading', 'time', 'timeit', 'tokenize', 'traceback', 'tracemalloc', 'types', 'typing', 'unicodedata', 'uuid', 'warnings', 'weakref', 'webbrowser', 'zipfile', 'zlib', 'msvcrt', 'winreg', '_winapi', '_overlapped']
CAD_STDLIB_PACKAGES = ['asyncio', 'concurrent.futures', 'ctypes', 'email', 'html', 'http', 'importlib', 'json', 'logging', 'multiprocessing', 'unittest', 'urllib', 'xml', 'zoneinfo']
hiddenimports += CAD_STDLIB
for _p in CAD_STDLIB_PACKAGES:
    try:
        hiddenimports += collect_submodules(_p)
    except Exception:
        pass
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
    "pxr", "OCP",   # optional: USD and CAD, added beside the program by install_formats_exe.bat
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
