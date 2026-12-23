"""One test for each bug found in the 2026-12 audit, so none of them comes back. No Qt or VTK needed (the two that need the real
Qt are skipped without it)."""
import builtins
import json
import os
import subprocess
import sys
import types

import numpy as np
import pytest

import cli
import comfy_actions
import export_cli
import fileops
import library
import main
import mcp_assets
import mcp_fileops
import mcp_library_write
import mcp_visual
import notes
import viewer as viewer_mod
import visual_index as vi
import visual_index_cli
from mcp_core import Config, ToolError

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def put(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def lock(monkeypatch, name):
    """Opening `name` for reading fails, as when another program holds it (Windows)."""
    real = builtins.open

    def locked(f, mode="r", *a, **k):
        if os.fspath(f) == str(name) and "r" in mode:
            raise PermissionError(13, "in use", str(f))
        return real(f, mode, *a, **k)
    monkeypatch.setattr(builtins, "open", locked)
    return lambda: monkeypatch.setattr(builtins, "open", real)


def same_clock_tick(monkeypatch):
    """Every file has the same modified time, as two saves within one tick of the file system's clock do."""
    real = os.stat

    class Stat:
        st_mtime_ns, st_mtime = 1, 1.0

        def __init__(self, st):
            self._st = st

        def __getattr__(self, name):
            return getattr(self._st, name)
    monkeypatch.setattr(library.os, "stat", lambda *a, **k: Stat(real(*a, **k)))
    monkeypatch.setattr(library.os.path, "getmtime", lambda p: 1.0)


# ----- notes and library: nothing another copy of the app saved may be lost
def test_a_note_saved_in_the_same_clock_tick_is_kept(tmp_path, monkeypatch):
    m = str(put(tmp_path / "robot.glb"))
    a = notes.NoteStore(m)
    first = a.add("shared")
    b = notes.NoteStore(m)
    same_clock_tick(monkeypatch)
    a.load()
    b.load()
    b.add("from b")
    a.reply(first["id"], "from a")
    assert sorted(n["text"] for n in notes.NoteStore(m).notes) == ["from b", "shared"]


def test_notes_that_could_not_be_read_are_not_overwritten(tmp_path, monkeypatch):
    m = str(put(tmp_path / "robot.glb"))
    notes.NoteStore(m).add("precious")
    unlock = lock(monkeypatch, notes.sidecar_path(m))
    s = notes.NoteStore(m)
    s.add("new")
    assert "Could not save" in s.error
    unlock()
    assert s.save() and sorted(n["text"] for n in notes.NoteStore(m).notes) == ["new", "precious"]


def test_a_damaged_notes_file_survives_more_than_one_save(tmp_path):
    m = str(put(tmp_path / "robot.glb"))
    put(tmp_path / "robot.glb.g3dnotes.json", b"{ not json")
    s = notes.NoteStore(m)
    s.add("one")
    s.add("two")                                                   # this one replaces the ordinary .bak
    kept = [p for p in tmp_path.iterdir() if ".damaged-" in p.name]
    assert len(kept) == 1 and kept[0].read_bytes() == b"{ not json"


def _library(tmp_path, *models):
    lib = library.Library(str(tmp_path / library.LIB_NAME))
    for p in models:
        lib.set_tags(str(p), ["keep"])
    return lib


def test_a_library_saved_in_the_same_clock_tick_is_merged(tmp_path, monkeypatch):
    x, y = put(tmp_path / "x.glb"), put(tmp_path / "y.glb", b"yy")
    _library(tmp_path)
    same_clock_tick(monkeypatch)
    _library(tmp_path, put(tmp_path / "z.glb", b"zzz"))
    a, b = _library(tmp_path), _library(tmp_path)
    b.set_tags(str(x), ["b"])
    a.set_tags(str(y), ["a"])
    fresh = _library(tmp_path)
    assert fresh.get(str(x))["tags"] == ["b"] and fresh.get(str(y))["tags"] == ["a"]


def test_a_locked_library_is_neither_set_aside_nor_overwritten(tmp_path, monkeypatch):
    x, y = put(tmp_path / "x.glb"), put(tmp_path / "y.glb", b"yy")
    path = _library(tmp_path, x).path
    unlock = lock(monkeypatch, path)
    lib = library.Library(path)
    assert lib.error and os.path.isfile(path)
    assert lib.set_tags(str(y), ["new"]) and lib.error             # the change is held, not written over the file
    unlock()
    assert lib.save()
    fresh = library.Library(path)
    assert fresh.get(str(x))["tags"] == ["keep"] and fresh.get(str(y))["tags"] == ["new"]


def test_one_odd_value_does_not_cost_the_whole_library(tmp_path):
    p = put(tmp_path / library.LIB_NAME, json.dumps({"gleek3deek_library": 1, "files": {
        "a.glb": {"tags": ["ok"], "rating": "five"}, "b.glb": {"tags": "single", "rating": 3}}}).encode())
    lib = library.Library(str(p))
    assert not lib.notice and lib.get(str(tmp_path / "a.glb"))["tags"] == ["ok"]
    assert lib.get(str(tmp_path / "b.glb")) == {"tags": ["single"], "color": "", "rating": 3}


@pytest.mark.parametrize("bad", [{"files": [1]}, {"smart_folders": ["x"]}, {"favourite_folders": {"a": 1}}])
def test_a_library_of_the_wrong_shape_is_set_aside_instead_of_stopping_the_app(tmp_path, bad):
    p = put(tmp_path / library.LIB_NAME, json.dumps({"gleek3deek_library": 1, **bad}).encode())
    assert "kept as" in library.Library(str(p)).notice             # was an AttributeError while the window was being made
    assert not p.exists() and any(".damaged-" in q.name for q in tmp_path.iterdir())


def test_failed_library_save_leaves_no_temporary_file(tmp_path, monkeypatch):
    lib = _library(tmp_path)

    def refuse(*a):
        raise PermissionError(13, "in use")
    monkeypatch.setattr(library.os, "replace", refuse)
    lib.set_tags(str(put(tmp_path / "x.glb")), ["t"])
    assert lib.error and not [p for p in tmp_path.iterdir() if p.suffix == ".tmp"]


# ----- moving and copying files
def test_a_move_that_cannot_remove_the_original_leaves_no_half_model_behind(tmp_path, monkeypatch):
    src, dest = tmp_path / "a", tmp_path / "b"
    dest.mkdir()
    put(src / "kit.obj", b"mtllib kit.mtl\n")
    put(src / "kit.mtl", b"newmtl m\n")
    real_rename, real_remove = os.rename, os.remove
    monkeypatch.setattr(fileops.os, "rename", lambda a, b: (_ for _ in ()).throw(OSError("other drive")) if str(a).endswith(".obj") else real_rename(a, b))
    monkeypatch.setattr(fileops.os, "remove", lambda p: (_ for _ in ()).throw(PermissionError("in use")) if str(p) == str(src / "kit.obj") else real_remove(p))
    res = fileops.execute(fileops.plan_transfer([str(src / "kit.obj")], str(dest), move=True))
    assert res.errors and not res.models
    assert sorted(os.listdir(src)) == ["kit.mtl", "kit.obj"] and os.listdir(dest) == []


def test_textures_that_differ_only_in_the_middle_are_different(tmp_path):
    n = fileops._HEAD
    a = put(tmp_path / "a.tga", b"\0" * n + b"A" * n + b"\0" * n)
    b = put(tmp_path / "b.tga", b"\0" * n + b"B" * n + b"\0" * n)
    c = put(tmp_path / "c.tga", a.read_bytes())
    assert not fileops._same_content(str(a), str(b)) and fileops._same_content(str(a), str(c))


def test_moving_a_model_over_mcp_takes_its_labels_and_notes_along(tmp_path):
    src, dest = tmp_path / "in", tmp_path / "models"
    dest.mkdir()
    chair = put(src / "chair.glb", b"c" * 500)
    lib = _library(tmp_path, chair)
    notes.NoteStore(str(chair)).add("check the legs")
    cfg = Config(roots=[str(src), str(dest)], out=str(tmp_path / "out"), library=lib.path, allow_copy=True)
    r = mcp_fileops.copy_models(cfg, [str(chair)], str(dest), dry_run=False, move=True)
    new = dest / "chair.glb"
    assert r["ok"] and "warning" not in r
    assert library.Library(lib.path).get(str(new))["tags"] == ["keep"]
    assert notes.NoteStore(str(new)).notes[0]["text"] == "check the legs"
    assert len(list((tmp_path / "out" / "library-backups").iterdir())) == 1


def test_copying_a_model_over_mcp_leaves_the_library_alone(tmp_path):
    src, dest = tmp_path / "in", tmp_path / "models"
    dest.mkdir()
    chair = put(src / "chair.glb")
    lib = _library(tmp_path, chair)
    before = open(lib.path, "rb").read()
    cfg = Config(roots=[str(src), str(dest)], out=str(tmp_path / "out"), library=lib.path, allow_copy=True)
    assert mcp_fileops.copy_models(cfg, [str(chair)], str(dest), dry_run=False)["ok"]
    assert open(lib.path, "rb").read() == before and not (tmp_path / "out" / "library-backups").exists()


def test_a_renamed_action_is_not_lost_when_the_new_file_cannot_be_written(tmp_path, monkeypatch):
    store = comfy_actions.ActionStore(str(tmp_path))
    act = {"name": "Old", "builtin": "", "workflow": {"1": {}}, "prompt": "p"}
    store.save(act)
    monkeypatch.setattr(comfy_actions.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        store.save({**act, "name": "New"}, replace="Old")
    assert store.get("Old") is not None


# ----- visual index
def _vec(i):
    v = np.zeros(8, np.float32)
    v[i] = 1.0
    return v


def test_an_index_that_could_not_be_read_is_never_overwritten(tmp_path, monkeypatch):
    path = str(tmp_path / "i.json")
    idx = vi.VisualIndex(path)
    idx.set("1:a", _vec(0), "/m/a.glb")
    idx.save()
    unlock = lock(monkeypatch, path)
    again = vi.VisualIndex.load(path)
    assert again.unread == "locked"
    again.set("1:b", _vec(1), "/m/b.glb")
    with pytest.raises(OSError):
        again.save()
    unlock()
    assert set(vi.VisualIndex.load(path).entries) == {"1:a"}


def test_mcp_search_says_when_the_index_is_locked(tmp_path, monkeypatch):
    lib = _library(tmp_path, put(tmp_path / "x.glb"))
    path = vi.visual_index_path(lib.path)
    vi.VisualIndex(path).save()
    lock(monkeypatch, path)
    with pytest.raises(ToolError, match="could not be opened"):
        mcp_visual.find_near_duplicates(Config(roots=[str(tmp_path)], library=lib.path))


def test_a_damaged_index_is_kept_when_a_new_one_is_saved(tmp_path):
    p = put(tmp_path / "i.json", b"{{{")
    idx = vi.VisualIndex.load(str(p))
    idx.set("1:a", _vec(0), "/m/a.glb")
    idx.save()
    assert [q.read_bytes() for q in tmp_path.iterdir() if ".damaged-" in q.name] == [b"{{{"]
    assert len(vi.VisualIndex.load(str(p))) == 1


def test_a_whole_drive_as_the_allowed_folder_contains_its_files(tmp_path):
    root = os.path.splitdrive(str(tmp_path))[0] + os.sep           # "/" here, "D:\\" on Windows
    f = put(tmp_path / "a.glb")
    assert vi.inside_any(str(f), [root]) and vi.inside_any(str(f), [str(tmp_path)]) and vi.inside_any(str(tmp_path), [str(tmp_path)])
    assert not vi.inside_any(str(tmp_path) + "-other/a.glb", [str(tmp_path)])


def test_two_identical_copies_do_not_swap_the_stored_path_on_every_run(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "i.json"))
    idx.set("1:a", _vec(0), "/m/one.glb")
    models = [("/m/one.glb", "1:a"), ("/m/two.glb", "1:a")]
    assert idx.refresh_paths(models) == 0 and idx.entries["1:a"]["path"] == "/m/one.glb"


def test_an_unreadable_model_is_not_indexed_under_an_empty_id(tmp_path, monkeypatch):
    good, bad = put(tmp_path / "good.glb", b"g"), put(tmp_path / "bad.glb", b"b")
    real = library.fingerprint
    monkeypatch.setattr(visual_index_cli.lib_mod, "fingerprint", lambda p: "" if p.endswith("bad.glb") else real(p))
    models, incomplete, saw_all = visual_index_cli._scan_models([str(tmp_path)])
    assert [p for p, _c in models] == [os.path.realpath(good)] and not incomplete and not saw_all and bad.exists()


# ----- scans
def test_a_scan_that_finds_nothing_still_stops_at_its_time_limit(tmp_path):
    for i in range(5):
        (tmp_path / f"d{i}").mkdir()
    assert mcp_assets.scan([str(tmp_path)], True, mcp_assets._is_model, deadline=0) == ([], True)


# ----- command line
def test_a_loader_message_that_is_not_text_does_not_stop_the_batch(tmp_path, monkeypatch):
    script = put(tmp_path / "child.py", b"import sys; sys.stderr.buffer.write(b'bad \\x81\\xff byte'); sys.exit(5)")
    real = subprocess.run
    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, **k: real([sys.executable, str(script)], **k))
    r = cli.audit_isolated("m.glb", [], 60)
    assert r["status"] == "error" and "exit code 5" in r["error"]


def test_a_loader_that_cannot_start_is_reported_per_file(monkeypatch):
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no memory")))
    assert "could not be started" in cli.audit_isolated("m.glb", [], 60)["error"]


def test_export_refuses_to_replace_its_own_source(tmp_path, capsys):
    m = put(tmp_path / "widget.glb", b"the original")
    assert export_cli.run([str(m), "--out", str(tmp_path), "--format", "glb", "--force"]) == 2
    assert m.read_bytes() == b"the original" and "replace the model" in capsys.readouterr().err


def test_a_failed_export_leaves_no_partial_file(tmp_path, monkeypatch):
    import exporters
    import formats
    m = put(tmp_path / "widget.fbx")
    monkeypatch.setattr(formats, "load_scene", lambda p: [types.SimpleNamespace(_name="a", _path=None, _cad=False)])
    monkeypatch.setattr(exporters, "snapshot_export_scene", lambda *a, **k: ([{"name": "p"}], {}))

    def dies(parts, mats, path, want):
        put(tmp_path / "out" / "widget.glb", b"half")
        raise OSError("disk full")
    monkeypatch.setattr(exporters, "write_glb_scene", dies)
    assert export_cli.run([str(m), "--out", str(tmp_path / "out"), "--format", "glb"]) == 3
    assert not (tmp_path / "out" / "widget.glb").exists()          # the next run would have "kept" it as a finished file


# ----- watching the open file
def _watch_window(path, exists):
    files, timers = [], []
    s = types.SimpleNamespace(current_path=path, _watch_on=True, token=0, _tasks={}, pool=types.SimpleNamespace(start=lambda t: None))
    s._watcher = types.SimpleNamespace(files=lambda: list(files), addPath=files.append, removePaths=lambda p: files.clear())
    s._watch_timer = types.SimpleNamespace(start=timers.append)
    s.viewer = object()
    s._on_reloaded = None
    s.stack = types.SimpleNamespace(currentWidget=lambda: s.viewer)
    return s, files, timers


def test_a_file_deleted_and_written_again_is_still_reloaded(tmp_path, monkeypatch):
    p = tmp_path / "robot.glb"
    s, files, timers = _watch_window(str(p), False)
    main.MainWindow._on_watched_file_changed(s, str(p))            # the exporter has just deleted it
    assert timers == [400] and files == []
    main.MainWindow._reload_watched_file(s)                        # still not there: look again
    assert timers == [400, 400] and s.token == 0
    put(p)
    started = []
    s.pool.start = started.append
    signal = types.SimpleNamespace(connect=lambda f: None)
    import main_viewer
    monkeypatch.setattr(main_viewer, "LoadTask", lambda t, q: types.SimpleNamespace(token=t, path=q, signals=types.SimpleNamespace(done=signal, failed=signal)))
    main.MainWindow._reload_watched_file(s)
    assert len(started) == 1 and files == [str(p)]                 # read again, and watched again


def test_waiting_for_a_deleted_file_ends(tmp_path):
    s, _files, timers = _watch_window(str(tmp_path / "gone.glb"), False)
    for _ in range(200):
        main.MainWindow._reload_watched_file(s)
    assert len(timers) == main.MainWindow.WATCH_WAITS


# ----- with the real Qt
@needs_qt
def test_render_mode_can_run_twice_in_one_process(tmp_path):
    """--watch and `visual-index` both call run() again; the second application Qt was asked for used to raise."""
    obj = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
    a, b = put(tmp_path / "a.obj", obj), put(tmp_path / "b.obj", obj)
    code = ("import sys, render_cli\n"
            "for m in sys.argv[2:]:\n"
            "    assert render_cli.run([m, '--out', sys.argv[1], '--screenshot', '--window', '256x256']) == 0\n")
    root = os.path.dirname(os.path.abspath(cli.__file__))
    r = subprocess.run([sys.executable, "-c", code, str(tmp_path / "out"), str(a), str(b)], cwd=root, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    assert sorted(os.listdir(tmp_path / "out")) == ["a_screenshot.png", "b_screenshot.png"]


@needs_qt
def test_a_cut_short_thumbnail_is_drawn_again(tmp_path):
    from PySide6.QtWidgets import QApplication
    import gallery
    app = QApplication.instance() or QApplication([])
    t = gallery.ThumbnailManager()
    t.cache_dir = tmp_path
    started = []
    t.pool = types.SimpleNamespace(start=started.append)
    m = put(tmp_path / "a.obj", b"v 0 0 0\n")
    cf = t._cache_file(str(m))
    cf.write_bytes(b"\x89PNG half")
    t.request_batch([str(m)])
    assert app is not None and len(started) == 1 and not cf.exists()


@needs_qt
def test_selecting_by_colour_names_the_colour_that_was_chosen(tmp_path):
    from PySide6.QtWidgets import QApplication, QMenu
    import gallery
    app = QApplication.instance() or QApplication([])
    m = put(tmp_path / "a.obj", b"v 0 0 0\n")
    lib = library.Library(str(tmp_path / library.LIB_NAME))
    lib.set_color([str(m)], "red")
    g = gallery.Gallery()
    g.set_library(lib)
    g.populate(str(tmp_path))
    said = []
    g.notice.connect(said.append)
    menu = QMenu()
    g.fill_select_menu(menu)
    colours = next(a.menu() for a in menu.actions() if a.text() == "Colour label")
    next(a for a in colours.actions() if a.text().startswith("Red")).trigger()
    assert app is not None and said and "with Red" in said[0]        # said "with 1 stars or more"
    g.close()


@needs_qt
def test_a_cancelled_animation_leaves_no_frames_in_the_temp_folder(tmp_path, monkeypatch):
    import media_export
    monkeypatch.setattr(media_export.tempfile, "mkdtemp", lambda prefix="": str(put(tmp_path / "frames" / "x").parent))
    v = types.SimpleNamespace(turntable_state=lambda: None, turntable_restore=lambda s: None, env={}, shot_transparent=False)
    with pytest.raises(media_export.Cancelled):
        media_export.export_animation(v, {"fmt": "png", "frames": 4}, str(tmp_path / "out"), cancelled=lambda: True)
    assert not (tmp_path / "frames").exists()


def test_the_change_log_is_one_function(tmp_path):
    """Four tools had their own copy of the backup and log code."""
    lib = _library(tmp_path, put(tmp_path / "x.glb"))
    cfg = Config(roots=[str(tmp_path)], out=str(tmp_path / "out"), library=lib.path, allow_library_write=True)
    a = mcp_library_write._backup_and_log(cfg, lib, "t", [{"n": 1}])
    b = mcp_library_write._backup_and_log(cfg, lib, "t", [{"n": 2}])
    rows = [json.loads(ln) for ln in open(a["audit_log"], encoding="utf-8")]
    assert a["backup"] != b["backup"] and [r["changes"][0]["n"] for r in rows] == [1, 2]


def test_a_rebuild_keeps_everything_the_program_saved_beside_itself():
    """build_exe.bat deletes dist. It used to put back only the library, so the visual-search index and the notes of models in
    read-only folders were lost at every build."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "build_exe.bat"), "rb") as f:
        raw = f.read()
    text = raw.decode("ascii")
    assert b"\n" not in raw.replace(b"\r\n", b"")
    keep, wipe, build = text.index('call :keep_data "dist\\Gleek3Deek"'), text.index("rmdir /s /q dist"), text.index("-m PyInstaller")
    assert keep < text.index("goto :keepfail", keep) < wipe < build < text.index('call :restore_data ".dist_keep_onedir"')
    part = text[text.index("\r\n:keep_data"):text.index("\r\n:restore_data")]
    assert "gleek3deek-library.json*" in part                      # the library, its .bak and the index beside it
    assert vi.visual_index_path(library.LIB_NAME).startswith(library.LIB_NAME)
    assert "\\notes" in part and "\\library-backups" in part
    assert '\\" /' not in part                                     # a quoted path ending in \ is misread by some Windows programs


def test_a_library_moved_to_another_folder_still_finds_its_files(tmp_path):
    """The library remembers the key of each file it was asked about: the keys follow its folder."""
    m = put(tmp_path / "models" / "a.glb")
    lib = library.Library(str(tmp_path / library.LIB_NAME))
    assert lib.get(str(m))["rating"] == 0
    lib.set_rating([str(m)], 4)
    assert lib.get(str(m))["rating"] == 4
    (tmp_path / "other").mkdir()
    assert lib.move_to(str(tmp_path / "other" / "lib.json")) and lib.get(str(m))["rating"] == 4
