"""The Windows graphics-card preference, with a fake registry."""
import sys
import types

import gpu_pref


def _fake_winreg(store):
    m = types.ModuleType("winreg")
    m.HKEY_CURRENT_USER, m.REG_SZ = "HKCU", 1

    class Key:
        def __enter__(self): return self
        def __exit__(self, *a): return False

    m.CreateKey = lambda root, sub: Key()
    m.OpenKey = lambda root, sub: Key()
    m.SetValueEx = lambda k, name, r, t, v: store.__setitem__(name, v)

    def query(k, name):
        if name not in store:
            raise FileNotFoundError(name)
        return store[name], 1
    m.QueryValueEx = query
    return m


def test_candidates_include_the_interpreter_and_its_windowless_twin(monkeypatch):
    monkeypatch.setattr(gpu_pref, "running_exe", lambda: r"C:\Py\python.exe")
    monkeypatch.setattr(sys, "executable", r"D:\app\.venv\Scripts\python.exe")
    c = gpu_pref.candidate_paths()
    assert r"C:\Py\python.exe" in c and r"D:\app\.venv\Scripts\python.exe" in c
    assert any(p.endswith("pythonw.exe") for p in c) and len(c) == len(set(c))


def test_writes_and_reads_the_high_performance_value(monkeypatch):
    store = {}
    monkeypatch.setitem(sys.modules, "winreg", _fake_winreg(store))
    paths = [r"C:\a\python.exe", r"C:\a\pythonw.exe"]
    assert not gpu_pref.already_high(paths)
    assert gpu_pref.set_high_performance(paths) == paths
    assert store[paths[0]] == "GpuPreference=2;"
    assert gpu_pref.already_high(paths) and gpu_pref.current_preference(r"C:\none.exe") == ""


def test_other_systems_write_nothing(monkeypatch):
    monkeypatch.setitem(sys.modules, "winreg", None)             # import fails like on Linux
    assert gpu_pref.set_high_performance(["x"]) == [] and not gpu_pref.already_high(["x"])


def test_store_python_is_recognised(monkeypatch):
    monkeypatch.setattr(gpu_pref.os, "name", "nt")
    monkeypatch.setattr(gpu_pref, "running_exe", lambda: r"C:\Program Files\WindowsApps\PythonSoftwareFoundation.Python.3.13_x64__q\python3.13.exe")
    monkeypatch.setattr(sys, "executable", r"D:\app\.venv\Scripts\python.exe")
    assert gpu_pref.is_store_python()
    monkeypatch.setattr(gpu_pref, "running_exe", lambda: r"C:\Users\me\AppData\Local\Programs\Python\Python313\python.exe")
    monkeypatch.setattr(sys, "_base_executable", r"C:\Users\me\AppData\Local\Programs\Python\Python313\python.exe", raising=False)
    assert not gpu_pref.is_store_python()
    monkeypatch.setattr(gpu_pref.os, "name", "posix")
    monkeypatch.setattr(gpu_pref, "running_exe", lambda: r"C:\WindowsApps\python.exe")
    assert not gpu_pref.is_store_python()                                                  # only Windows has this problem
