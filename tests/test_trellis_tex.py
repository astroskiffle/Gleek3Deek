"""TRELLIS.2 texturing: the mesh file, the workflow and a full run against a fake ComfyUI."""
import json
import struct
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest

import comfy_client as cc
import trellis_tex as tt


def read_glb(path):
    b = open(path, "rb").read()
    assert b[:4] == b"glTF" and struct.unpack("<I", b[8:12])[0] == len(b)
    n = struct.unpack("<I", b[12:16])[0]
    doc = json.loads(b[20:20 + n])
    return doc, b[20 + n + 8:]


def test_write_glb_round_trip(tmp_path):
    pts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], np.float32)
    uv = np.array([[0.1, 0.2], [0.9, 0.2], [0.1, 0.8], [0.9, 0.8]])
    tris = np.array([[0, 1, 2], [2, 1, 3]])
    p = str(tmp_path / "m.glb")
    info = tt.write_glb(p, pts, uv, tris)
    assert info["triangles"] == 2
    doc, binary = read_glb(p)
    acc = doc["accessors"]
    assert acc[0]["count"] == 4 and acc[0]["min"] == [0, 0, 0] and acc[0]["max"] == [1, 1, 0]
    bv = doc["bufferViews"]
    got_pos = np.frombuffer(binary, np.float32, 12, bv[0]["byteOffset"]).reshape(4, 3)
    got_uv = np.frombuffer(binary, np.float32, 8, bv[1]["byteOffset"]).reshape(4, 2)
    got_idx = np.frombuffer(binary, np.uint32, 6, bv[2]["byteOffset"]).reshape(2, 3)
    assert np.allclose(got_pos, pts)
    assert np.allclose(got_uv[:, 0], uv[:, 0]) and np.allclose(got_uv[:, 1], 1 - uv[:, 1])     # glTF V runs down
    assert (got_idx == tris).all()
    # a material with a texture, so the loader in ComfyUI-Trellis2 keeps the UVs
    assert doc["meshes"][0]["primitives"][0]["material"] == 0 and doc["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["index"] == 0
    img = doc["images"][0]
    png = binary[doc["bufferViews"][img["bufferView"]]["byteOffset"]:][:doc["bufferViews"][img["bufferView"]]["byteLength"]]
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_write_glb_rejects_bad_input(tmp_path):
    with pytest.raises(tt.TrellisError):
        tt.write_glb(str(tmp_path / "a.glb"), np.zeros((3, 3)), np.zeros((2, 2)), np.array([[0, 1, 2]]))
    with pytest.raises(tt.TrellisError):
        tt.write_glb(str(tmp_path / "a.glb"), np.zeros((3, 3)), np.zeros((3, 2)), np.zeros((0, 3)))


def test_to_y_up():
    p = np.array([[1.0, 2.0, 3.0]])
    assert (tt.to_y_up(p, "Y") == p).all()
    assert tt.to_y_up(p, "Z").tolist() == [[1.0, 3.0, -2.0]]


def test_workflow_links_are_consistent():
    wf = tt.build_workflow("D:\\x\\m.glb", "ref.png", {"seed": 5, "resolution": 1536})
    for node in wf.values():
        for v in node["inputs"].values():
            if isinstance(v, list):
                assert v[0] in wf
    t = wf["4"]["inputs"]
    assert t["seed"] == 5 and t["resolution"] == 1536 and t["texture_size"] == 2048
    assert wf["3"]["inputs"]["glb_path"] == "D:\\x\\m.glb" and wf["3"]["inputs"]["only_vertices_and_faces"] is False
    assert wf["1"]["inputs"]["image"] == "ref.png" and t["image"] == ["1", 2]
    assert wf[tt.BASE_NODE]["inputs"]["images"] == ["4", 1] and wf[tt.MR_NODE]["inputs"]["images"] == ["4", 2]
    assert wf["2"]["inputs"]["modelname"] == tt.DEFAULT_MODEL and wf["2"]["inputs"]["backend"] == "sdpa"


def test_is_local():
    assert tt.is_local("http://127.0.0.1:8188") and tt.is_local("localhost:8188")
    assert not tt.is_local("http://192.168.1.5:8188") and not tt.is_local("https://example.com")


def test_orm_conversion():
    a = np.zeros((2, 2, 3), np.uint8)
    a[:, :, 1], a[:, :, 2] = 100, 200
    o = tt.orm_from_metallic_roughness(a)
    assert (o[:, :, 0] == 255).all() and (o[:, :, 1] == 100).all() and (o[:, :, 2] == 200).all()
    assert (a[:, :, 0] == 0).all()                      # the input is not changed


class Fake(BaseHTTPRequestHandler):
    seen = {}
    nodes_ok = True

    def log_message(self, *a):
        pass

    def _send(self, obj, code=200, raw=None):
        body = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = self.path
        if p == "/system_stats":
            self._send({"system": {}, "devices": [{"name": "GPU", "vram_total": 8e9}]})
        elif p.startswith("/object_info/"):
            name = p.split("/")[-1]
            if name == "Trellis2LoadModel":
                self._send({name: {"input": {"required": {"modelname": [["a/m1", "b/m2"]]}}}})
            elif Fake.nodes_ok:
                self._send({name: {"input": {"required": {}}}})
            else:
                self._send({})
        elif p.startswith("/history/"):
            self._send({"pid": {"status": {"status_str": "success", "completed": True}, "outputs": {
                "5": {"images": [{"filename": "base.png", "subfolder": "", "type": "temp"}]},
                "6": {"images": [{"filename": "mr.png", "subfolder": "", "type": "temp"}]}}}})
        elif p == "/queue":
            self._send({"queue_running": [], "queue_pending": []})
        elif p.startswith("/view?"):
            self._send(None, raw=b"BASE" if "base.png" in p else b"MR")
        else:
            self._send({}, 404)

    def do_POST(self):
        data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/upload/image":
            self._send({"name": "up.png"})
        elif self.path == "/prompt":
            Fake.seen["prompt"] = json.loads(data)
            self._send({"prompt_id": "pid"})
        else:
            self._send({}, 404)


@pytest.fixture()
def server():
    Fake.seen, Fake.nodes_ok = {}, True
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_full_run_returns_the_two_maps(server, tmp_path):
    assert tt.check_nodes(server) == ""
    assert tt.model_choices(server) == ["a/m1", "b/m2"]
    base, mr = tt.run(server, str(tmp_path / "m.glb"), b"png", {"seed": 1})
    assert (base, mr) == (b"BASE", b"MR")
    sent = Fake.seen["prompt"]["prompt"]
    assert sent["1"]["inputs"]["image"] == "up.png" and sent["3"]["inputs"]["glb_path"].endswith("m.glb")


def test_missing_nodes_are_reported(server):
    Fake.nodes_ok = False
    assert "ComfyUI-Trellis2" in tt.check_nodes(server)
    with pytest.raises(tt.TrellisError):
        tt.run(server, "m.glb", b"png")


def test_remote_server_is_refused():
    with pytest.raises(tt.TrellisError):
        tt.run("http://203.0.113.5:8188", "m.glb", b"png")


def test_wait_by_node_splits_outputs(server):
    got = cc.wait_for_result(server, "pid", by_node=True)
    assert set(got) == {"5", "6"} and got["5"][0][0] == "base.png"


def test_merge_meshes_moves_indices():
    a = (np.zeros((3, 3)), np.zeros((3, 2)), np.array([[0, 1, 2]]))
    b = (np.ones((4, 3)), np.ones((4, 2)) * 0.5, np.array([[0, 1, 2], [1, 2, 3]]))
    p, uv, t = tt.merge_meshes([a, b])
    assert len(p) == 7 and len(uv) == 7 and t.tolist() == [[0, 1, 2], [3, 4, 5], [4, 5, 6]]
    with pytest.raises(tt.TrellisError):
        tt.merge_meshes([])


def _quad(x0, y0, x1, y1, n=8):
    g = np.linspace(0, 1, n)
    gx, gy = np.meshgrid(g, g)
    uv = np.stack([x0 + gx * (x1 - x0), y0 + gy * (y1 - y0)], -1).reshape(-1, 2)
    t = []
    for j in range(n - 1):
        for i in range(n - 1):
            k = j * n + i
            t += [[k, k + 1, k + n], [k + 1, k + n + 1, k + n]]
    return uv, np.array(t)


def test_uv_overlap_separate_islands_vs_same_space():
    left, right = _quad(0.0, 0.0, 0.45, 1.0), _quad(0.55, 0.0, 1.0, 1.0)
    assert tt.uv_overlap([left, right]) < 0.01
    assert tt.uv_overlap([_quad(0.1, 0.1, 0.9, 0.9), _quad(0.1, 0.1, 0.9, 0.9)]) > 0.5
    assert tt.uv_overlap([left]) == 0.0
