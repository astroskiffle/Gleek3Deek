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


def test_startup_notice_only_for_integrated_card_with_a_dedicated_one():
    n = gpu_pref.startup_notice("Intel(R) UHD Graphics", ["NVIDIA GeForce RTX 4060 Laptop GPU"], False)
    assert "Intel(R) UHD Graphics" in n and "RTX 4060" in n and "high-performance graphics card" in n and "Microsoft Store" not in n
    assert "Microsoft Store" in gpu_pref.startup_notice("Intel(R) UHD Graphics", ["NVIDIA GeForce RTX 4060"], True)
    assert gpu_pref.startup_notice("NVIDIA GeForce RTX 4060 Laptop GPU/PCIe/SSE2", ["NVIDIA GeForce RTX 4060"], False) == ""
    assert gpu_pref.startup_notice("Intel(R) UHD Graphics", [], False) == ""                  # no dedicated card: nothing to switch to


def test_dedicated_cards_come_from_the_display_adapter_list(monkeypatch):
    m = types.ModuleType("winreg")
    m.HKEY_LOCAL_MACHINE = "HKLM"
    subs = {"0000": "Intel(R) UHD Graphics", "0001": "NVIDIA GeForce RTX 4060 Laptop GPU", "0002": "MuMuPlayer Virtual Display Adapter",
            "0003": "AMD Radeon(TM) Graphics", "0004": "AMD Radeon RX 7600"}

    class Key:
        def __init__(self, name=""): self.name = name
        def __enter__(self): return self
        def __exit__(self, *a): return False

    m.OpenKey = lambda parent, sub: Key(sub)
    m.EnumKey = lambda k, i: list(subs)[i] if i < len(subs) else (_ for _ in ()).throw(OSError())
    m.QueryValueEx = lambda k, name: (subs[k.name], 1)
    monkeypatch.setitem(sys.modules, "winreg", m)
    assert gpu_pref.dedicated_gpu_names() == ["NVIDIA GeForce RTX 4060 Laptop GPU", "AMD Radeon RX 7600"]


def test_notice_is_given_once_per_session(monkeypatch):
    monkeypatch.setattr(gpu_pref.os, "name", "nt")
    monkeypatch.setattr(gpu_pref, "_noticed", False)
    monkeypatch.setattr(gpu_pref, "dedicated_gpu_names", lambda: ["NVIDIA GeForce RTX 4060"])
    monkeypatch.setattr(gpu_pref, "is_store_python", lambda: False)
    assert "Intel" in gpu_pref.notice_once("Intel(R) UHD Graphics")
    assert gpu_pref.notice_once("Intel(R) UHD Graphics") == ""
