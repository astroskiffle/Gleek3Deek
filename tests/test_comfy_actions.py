"""Workflow actions: storage, validation, built-in graphs, running against a fake ComfyUI, pixel helpers."""
import json
import os

import numpy as np
import pytest

import comfy_actions as ca
import comfy_client as cc
from test_comfy_client import FakeComfy, server  # noqa: F401  (the fake server fixture)

KLEIN = os.path.join(os.path.dirname(__file__), "klein_workflow.json")


def _wf():
    return cc.load_template(KLEIN)


def test_describe_workflow_klein():
    d = ca.describe_workflow(_wf())
    assert d["images"] >= 1 and d["has_prompt"] and d["saves"]


def test_make_action_validates():
    a = ca.make_action("  Weather it ", _wf(), "mossy", 2048, True)
    assert a["name"] == "Weather it" and a["max_input"] == 2048 and not a["builtin"]
    with pytest.raises(cc.ComfyError):
        ca.make_action("", _wf())
    with pytest.raises(cc.ComfyError):
        ca.make_action("x", {"1": {"class_type": "SaveImage", "inputs": {}}})        # no Load Image
    with pytest.raises(cc.ComfyError):
        ca.make_action("x", {"1": {"class_type": "LoadImage", "inputs": {"image": "a.png"}}})   # no Save Image


def test_store_round_trip_rename_delete(tmp_path):
    st = ca.ActionStore(str(tmp_path / "actions"))
    assert [a["builtin"] for a in st.list()] == ["upscale", "restyle"]           # built-ins first, nothing saved yet
    a = ca.make_action("Weather it", _wf(), "mossy", 1024, True)
    st.save(a)
    got = st.get("Weather it")
    assert got["prompt"] == "mossy" and got["workflow"] == _wf() and got["keep_size"] is True
    a2 = dict(a, name="Age it")
    st.save(a2, replace="Weather it")                                              # rename moves the file
    assert st.get("Weather it") is None and st.get("Age it") is not None
    assert st.delete("Age it") and not st.delete("Age it")


def test_store_ignores_damaged_and_foreign_files(tmp_path):
    d = tmp_path / "actions"
    d.mkdir()
    (d / "bad.json").write_text("{not json")
    (d / "other.json").write_text(json.dumps({"hello": 1}))
    st = ca.ActionStore(str(d))
    assert len(st.list()) == len(ca.BUILTINS)
    with pytest.raises(cc.ComfyError):
        st.save(dict(ca.BUILTINS[0]))                                              # built-in names are reserved
    with pytest.raises(cc.ComfyError):
        st.save({"name": ca.BUILTINS[1]["name"], "workflow": _wf()})


def test_builtin_graphs():
    up = ca.build_upscale("in.png", "4x.pth")
    assert up["2"]["inputs"]["model_name"] == "4x.pth" and up["3"]["inputs"]["image"] == ["1", 0]
    rs = ca.build_restyle({"checkpoint": "juggernautXL.safetensors", "prompt": "mossy", "negative": "blur", "seed": 3,
                           "denoise": 0.3}, "in.png")
    assert rs["6"]["inputs"]["denoise"] == 0.3 and rs["2"]["inputs"]["text"] == "mossy"
    assert rs["5"]["inputs"]["pixels"] == ["4", 0] and rs["8"]["class_type"] == "SaveImage"


def test_run_builtin_upscale_round_trip(server):
    out = ca.run_action(server, ca.BUILTINS[0], [("texture", b"\x89PNG")], {"upscale_model": "4x.pth"})
    assert out == b"PNGDATA"
    sent = FakeComfy.seen["prompt"]["prompt"]
    assert sent["3"]["class_type"] == "ImageUpscaleWithModel" and sent["1"]["inputs"]["image"] == "up.png"


def test_run_custom_action_uses_default_prompt(server):
    a = ca.make_action("Weather it", _wf(), "covered in moss", 1024, True)
    ca.run_action(server, a, [("texture", b"\x89PNG")], {"prompt": "", "seed": 7, "width": 64, "height": 64})
    texts = [v["inputs"]["text"] for v in FakeComfy.seen["prompt"]["prompt"].values()
             if "text" in v.get("inputs", {}) and isinstance(v["inputs"]["text"], str)]
    assert "covered in moss" in texts


def test_run_action_messages(server):
    with pytest.raises(cc.ComfyError):
        ca.run_action(server, ca.BUILTINS[0], [("t", b"x")], {})                    # no upscale model chosen
    with pytest.raises(cc.ComfyError):
        ca.run_action(server, ca.BUILTINS[1], [("t", b"x")], {"checkpoint": "a.safetensors"})   # no prompt
    with pytest.raises(cc.ComfyError):
        ca.run_action(server, ca.BUILTINS[1], [], {})


def test_keep_alpha_and_fit_input():
    rgb = np.full((4, 4, 3), 200, np.uint8)
    old = np.zeros((2, 2, 4), np.uint8)
    old[:, :, 3] = [[255, 0], [0, 255]]
    out = ca.keep_alpha(rgb, old)
    assert out.shape == (4, 4, 4) and out[0, 0, 3] == 255 and out[0, 3, 3] == 0 and out[3, 3, 3] == 255
    assert ca.keep_alpha(rgb, np.zeros((2, 2, 1), np.uint8)).shape == (4, 4, 1)
    assert ca.keep_alpha(rgb, np.zeros((2, 2, 3), np.uint8)).shape == (4, 4, 3)
    assert ca.fit_input(2048, 1024, 1024) == (1024, 512) and ca.fit_input(512, 512, 1024) == (512, 512)
    assert ca.fit_input(4096, 4096, 0) == (4096, 4096)


def test_slug():
    assert ca.slug("Weather it!") == "Weather_it" and ca.slug("///") == "action"


# ---- progress ----------------------------------------------------------------------------------------------------

def test_format_progress():
    assert "step 7/20" in cc.format_progress(7, 20, 12, 0, 21).replace("Sampling s", "s")
    assert "35%" in cc.format_progress(7, 20, 12, 0, 21) and "21 s left" in cc.format_progress(7, 20, 12, 0, 21)
    assert cc.format_progress(0, 0, 75).startswith("Working") and "1:15" in cc.format_progress(0, 0, 75)
    assert "stuck" in cc.format_progress(3, 20, 200, idle=90)


def _ws_frame(obj, opcode=1):
    import struct
    data = json.dumps(obj).encode() if not isinstance(obj, bytes) else obj
    n = len(data)
    head = bytes([0x80 | opcode]) + (bytes([n]) if n < 126 else b"\x7e" + struct.pack(">H", n))
    return head + data


def test_progress_watcher_reads_websocket_frames():
    import base64, hashlib, socket, threading, time as _t
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def serve():
        c, _ = srv.accept()
        req = b""
        while b"\r\n\r\n" not in req:
            req += c.recv(1024)
        key = [l.split(b": ")[1] for l in req.split(b"\r\n") if l.lower().startswith(b"sec-websocket-key")][0]
        acc = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  b"Sec-WebSocket-Accept: " + acc + b"\r\n\r\n")
        c.sendall(_ws_frame(b"\x01\x02preview", opcode=2))                          # binary preview frames are skipped
        c.sendall(_ws_frame({"type": "progress", "data": {"value": 3, "max": 20, "node": "6", "prompt_id": "other"}}))
        c.sendall(_ws_frame({"type": "progress", "data": {"value": 4, "max": 20, "node": "6", "prompt_id": "p1"}}))
        _t.sleep(0.2)
        c.sendall(_ws_frame({"type": "progress", "data": {"value": 8, "max": 20, "node": "6", "prompt_id": "p1"}}))
        _t.sleep(1.5)
        c.close()

    threading.Thread(target=serve, daemon=True).start()
    w = cc.ProgressWatcher(f"http://127.0.0.1:{port}")
    w.prompt_id = "p1"
    w.start()
    for _ in range(40):
        if w.snapshot()["value"] == 8:
            break
        _t.sleep(0.05)
    snap = w.snapshot()
    assert snap["value"] == 8 and snap["max"] == 20 and snap["eta"] is not None and w.ok
    w.stop()
    w.join(3)
    srv.close()


def test_progress_watcher_without_websocket_is_harmless(server):
    w = cc.ProgressWatcher(server)                                                  # the fake server has no /ws
    w.start()
    w.join(3)
    assert not w.ok and w.snapshot()["max"] == 0
