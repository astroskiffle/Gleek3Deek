"""Keeps the program's layers from growing into each other.

Gleek3Deek is a flat folder of modules, so nothing but this test stops a "no windows" module from quietly importing
Qt or VTK, or two modules from importing each other. Only imports that run when a module is loaded count (those at the
top of the file, in a `try`, an `if`, or in a class body). Imports inside functions are deliberate late imports and are
ignored, which is how the program already avoids loading Qt where it is not needed.
"""
import ast
import glob
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAVY = {"PySide6", "shiboken6", "vtk", "vtkmodules"}

# Modules that must load without Qt or VTK, directly or through anything they import when loaded. They are the ones the
# command line, the MCP server, the workers and the tests rely on in places that have no display or no GUI packages.
MUST_STAY_PURE = [
    "analysis_maps", "app_info", "asset_checks", "bloom", "cad_materials", "cli_info", "comfy_actions", "comfy_client", "compare",
    "exporters", "extras_path", "fileops", "filetypes", "folderops", "formats_check", "gpu_pref", "ground_material",
    "library", "mcp_assets", "mcp_batch", "mcp_core", "mcp_insight", "mcp_library_write", "mcp_notes", "mcp_server", "mcp_visual", "scene_nodes", "mcp_tidy", "mitsuba_probe", "mitsuba_worker", "notes", "notes_report", "part_select",
    "procedural_pano", "pt_backend", "pt_core", "render_cli", "render_look", "settings_util", "theme", "trellis_tex",
    "turn", "turntable", "usd_reader", "uvgen", "visual_index", "visual_index_cli", "vrml_parser",
]


def _modules():
    return {os.path.basename(p)[:-3]: p for p in glob.glob(os.path.join(ROOT, "*.py"))}


def _load_time_imports(path):
    """The top-level names this file imports when it is loaded (not those inside a function)."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), path)
    names = set()

    def walk(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(child, ast.Import):
                names.update(a.name.split(".")[0] for a in child.names)
            elif isinstance(child, ast.ImportFrom) and child.module and not child.level:
                names.add(child.module.split(".")[0])
            walk(child)

    walk(tree)
    return names


def _graph():
    mods = _modules()
    return {name: sorted(n for n in _load_time_imports(path) if n in mods or n in HEAVY) for name, path in mods.items()}


def _path_to_heavy(graph, start):
    """The chain of module names from `start` to the first Qt or VTK import it reaches, or None."""
    seen, queue = {start}, [[start]]
    while queue:
        chain = queue.pop(0)
        for nxt in graph.get(chain[-1], []):
            if nxt in HEAVY:
                return chain + [nxt]
            if nxt not in seen:
                seen.add(nxt)
                queue.append(chain + [nxt])
    return None


def test_the_modules_meant_to_have_no_windows_load_without_qt_or_vtk():
    graph = _graph()
    missing = [m for m in MUST_STAY_PURE if m not in graph]
    assert not missing, f"listed here but not found in the project folder: {missing}"
    bad = {}
    for name in MUST_STAY_PURE:
        chain = _path_to_heavy(graph, name)
        if chain:
            bad[name] = " -> ".join(chain)
    assert not bad, "these now reach Qt or VTK when loaded (move the import into the function that needs it): " + str(bad)


def test_no_two_modules_import_each_other_when_they_load():
    graph = _graph()
    mods = set(_modules())
    # Tarjan's algorithm: any group of more than one module that can all reach each other is a cycle
    index, low, on, stack, groups, counter = {}, {}, set(), [], [], [0]

    def visit(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w in graph.get(v, []):
            if w not in mods:
                continue
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            group = []
            while True:
                w = stack.pop()
                on.discard(w)
                group.append(w)
                if w == v:
                    break
            groups.append(sorted(group))

    import sys
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, 5000))
    try:
        for m in sorted(mods):
            if m not in index:
                visit(m)
    finally:
        sys.setrecursionlimit(old)
    loops = [g for g in groups if len(g) > 1] + [[m] for m in mods if m in graph.get(m, [])]
    assert not loops, "modules that import each other when loaded (make one of the imports late, inside a function): " + str(loops)


def test_the_checker_finds_what_it_is_meant_to_find(tmp_path):
    """The scan itself: a late import is ignored, a top-level, try-wrapped or class-body one is found."""
    f = tmp_path / "m.py"
    f.write_text(
        "import os\n"
        "try:\n    import vtk\nexcept ImportError:\n    vtk = None\n"
        "from PySide6.QtCore import Qt\n"
        "class C:\n    import shiboken6\n"
        "def late():\n    import vtkmodules\n    from PySide6 import QtGui\n",
        encoding="utf-8",
    )
    assert _load_time_imports(str(f)) == {"os", "vtk", "PySide6", "shiboken6"}
    assert _path_to_heavy({"a": ["b"], "b": ["c"], "c": ["vtk"]}, "a") == ["a", "b", "c", "vtk"]
    assert _path_to_heavy({"a": ["b"], "b": []}, "a") is None
