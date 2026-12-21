"""Watch open file for changes (File menu, off by default). Reloads the model in place (keeping camera and shading,
see viewer.show_model's reload=True path) when the file open in the viewer changes on disk -- for anyone iterating
in Blender/Substance/etc. alongside Gleek3Deek. Most of these tests exercise the plain-Python wiring in
main_viewer.py (MainWindow mixin methods) with fakes standing in for the watcher, the task pool and the viewer, and
do not need real Qt; the one at the bottom checks viewer.show_model's own reload=True behaviour and does."""
import os
import types

import pytest

from fakes import patch_main

import main
import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


class FakeWatcher:
    def __init__(self):
        self._files = []

    def files(self):
        return list(self._files)

    def removePaths(self, paths):
        self._files = [p for p in self._files if p not in paths]

    def addPath(self, path):
        if path not in self._files:
            self._files.append(path)


class FakePool:
    def __init__(self):
        self.started = []

    def start(self, task):
        self.started.append(task)


class FakeTask:
    """Stands in for gallery.LoadTask: records what it was built with instead of actually loading a file."""
    created = []

    def __init__(self, token, path):
        self.token, self.path = token, path
        self.signals = types.SimpleNamespace(done=_Signal(), failed=_Signal())
        FakeTask.created.append(self)


class _Signal:
    def __init__(self):
        self._slot = None

    def connect(self, slot):
        self._slot = slot

    def emit(self, *args):
        self._slot(*args)


def _window(current_path="/models/thing.glb", watch_on=False, in_viewer=True, isfile=True):
    s = types.SimpleNamespace()
    s.current_path = current_path
    s._watch_on = watch_on
    s._watcher = FakeWatcher()
    s._watch_timer = types.SimpleNamespace(start=lambda ms: setattr(s, "_timer_started_ms", ms))
    s.token = 0
    s._tasks = {}
    s.pool = FakePool()
    s.stack = types.SimpleNamespace(currentWidget=lambda: (s.viewer if in_viewer else object()))
    s.viewer = types.SimpleNamespace(show_model=lambda *a, **k: calls.setdefault("show_model", []).append((a, k)),
                                      show_error=lambda msg: calls.setdefault("show_error", []).append(msg))
    s.settings = types.SimpleNamespace(setValue=lambda k, v: calls.setdefault("settings", {}).__setitem__(k, v))
    s.statusBar = lambda: types.SimpleNamespace(showMessage=lambda msg, ms=0: calls.setdefault("status", []).append(msg))
    s._say_missing_textures = lambda actors: None
    s._watch_path = lambda path: main.MainWindow._watch_path(s, path)
    s._on_reloaded = lambda token, actors, path: main.MainWindow._on_reloaded(s, token, actors, path)
    return s


calls = {}


def setup_function(_):
    calls.clear()
    FakeTask.created.clear()


def test_watch_path_replaces_whatever_was_watched(monkeypatch):
    s = _window()
    s._watcher.addPath("/old/file.glb")
    monkeypatch.setattr(os.path, "isfile", lambda p: True)
    main.MainWindow._watch_path(s, "/new/file.glb")
    assert s._watcher.files() == ["/new/file.glb"]


def test_watch_path_none_clears_without_adding_anything(monkeypatch):
    s = _window()
    s._watcher.addPath("/old/file.glb")
    main.MainWindow._watch_path(s, None)
    assert s._watcher.files() == []


def test_watch_path_skips_a_path_that_is_not_a_file(monkeypatch):
    monkeypatch.setattr(os.path, "isfile", lambda p: False)
    s = _window()
    main.MainWindow._watch_path(s, "/gone.glb")
    assert s._watcher.files() == []


def test_turning_watch_on_arms_it_only_while_a_model_is_open_in_the_viewer(monkeypatch):
    monkeypatch.setattr(os.path, "isfile", lambda p: True)
    s = _window(in_viewer=True)
    main.MainWindow._set_watch(s, True)
    assert s._watch_on is True
    assert s._watcher.files() == [s.current_path]
    assert calls["settings"]["watch_on"] == "true"


def test_turning_watch_on_while_on_the_gallery_page_does_not_arm_it(monkeypatch):
    monkeypatch.setattr(os.path, "isfile", lambda p: True)
    s = _window(in_viewer=False)
    main.MainWindow._set_watch(s, True)
    assert s._watcher.files() == []


def test_turning_watch_off_clears_it(monkeypatch):
    monkeypatch.setattr(os.path, "isfile", lambda p: True)
    s = _window(watch_on=True, in_viewer=True)
    s._watcher.addPath(s.current_path)
    main.MainWindow._set_watch(s, False)
    assert s._watch_on is False
    assert s._watcher.files() == []


def test_change_event_is_ignored_when_watch_is_off():
    s = _window(watch_on=False)
    main.MainWindow._on_watched_file_changed(s, s.current_path)
    assert not hasattr(s, "_timer_started_ms")


def test_change_event_for_a_different_path_is_ignored():
    s = _window(watch_on=True, current_path="/models/a.glb")
    main.MainWindow._on_watched_file_changed(s, "/models/b.glb")
    assert not hasattr(s, "_timer_started_ms")


def test_change_event_re_arms_the_watch_and_starts_the_debounce(monkeypatch):
    """Some editors save by delete+rewrite, which drops the path from the watcher -- re-adding it on every signal
    (not just the first) means a second save in a row still triggers a reload."""
    monkeypatch.setattr(os.path, "isfile", lambda p: True)
    s = _window(watch_on=True)
    main.MainWindow._on_watched_file_changed(s, s.current_path)
    assert s._watcher.files() == [s.current_path]
    assert s._timer_started_ms == 400


def test_reload_does_nothing_if_watch_was_turned_off_before_the_timer_fired(monkeypatch):
    patch_main(monkeypatch, "LoadTask", FakeTask)
    s = _window(watch_on=False)
    main.MainWindow._reload_watched_file(s)
    assert s.pool.started == []


def test_reload_does_nothing_if_no_longer_on_the_viewer_page(monkeypatch):
    patch_main(monkeypatch, "LoadTask", FakeTask)
    s = _window(watch_on=True, in_viewer=False)
    main.MainWindow._reload_watched_file(s)
    assert s.pool.started == []


def test_reload_starts_a_task_with_a_bumped_token(monkeypatch):
    monkeypatch.setattr(os.path, "isfile", lambda p: True)
    patch_main(monkeypatch, "LoadTask", FakeTask)
    s = _window(watch_on=True)
    main.MainWindow._reload_watched_file(s)
    assert len(s.pool.started) == 1
    task = s.pool.started[0]
    assert task.token == 1 and task.path == s.current_path
    assert s.token == 1


def test_on_reloaded_shows_the_model_in_place_and_re_arms_the_watch(monkeypatch):
    monkeypatch.setattr(os.path, "isfile", lambda p: True)
    s = _window(watch_on=True)
    s.token = 3
    actors = ["a", "b"]
    main.MainWindow._on_reloaded(s, 3, actors, s.current_path)
    (args, kwargs) = calls["show_model"][0]
    assert args[0] == actors and args[2] == s.current_path
    assert kwargs.get("reload") is True or (len(args) > 3 and args[3] is True)
    assert "Reloaded" in calls["status"][0]
    assert s._watcher.files() == [s.current_path]       # re-armed


def test_on_reloaded_ignores_a_stale_token():
    """The user could have navigated to a different model while the re-read was still in flight."""
    s = _window(watch_on=True)
    s.token = 5
    main.MainWindow._on_reloaded(s, 3, ["a"], s.current_path)
    assert "show_model" not in calls


def test_on_reloaded_ignores_a_path_that_is_no_longer_current():
    s = _window(watch_on=True, current_path="/models/a.glb")
    s.token = 1
    main.MainWindow._on_reloaded(s, 1, ["a"], "/models/a.glb was renamed")
    assert "show_model" not in calls


@needs_qt
def test_reload_keeps_the_camera_mode_and_bookmarks_a_fresh_open_would_reset(monkeypatch):
    """The whole point of reload=True: unlike a normal open_asset(), re-showing the same file after an external
    change must not snap the camera back to the front view, switch away from whatever shading mode was showing, or
    throw away saved camera bookmarks -- only the geometry should actually change."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import gpucheck
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300)
        app.processEvents()
        scene = gpucheck.build_emissive_scene()
        v.show_model(scene, "t", "/fake/path.glb")
        v.set_mode("wire")
        v.save_bookmark(1)
        cam = v.renderer.GetActiveCamera()
        cam.Azimuth(37)                                    # move off the fresh-open framing so a reset would be obvious
        moved_pos = cam.GetPosition()
        assert v.mode == "wire" and 1 in v._bookmarks

        v.show_model(gpucheck.build_emissive_scene(), "t", "/fake/path.glb", reload=True)

        assert v.mode == "wire"                             # not reset to "surface"
        assert 1 in v._bookmarks                            # not thrown away
        assert cam.GetPosition() == pytest.approx(moved_pos, abs=1e-6)   # camera untouched
    finally:
        v.close()
