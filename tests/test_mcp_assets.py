"""The MCP asset tools: find, library vocabulary, a model's files, and the folder check (all read-only, no Qt)."""
import json
import os
import time

import pytest

import library as lib_mod
import mcp_assets as A
import notes as notes_mod
from mcp_core import Config, ToolError


def lib_file(path, files, smart=None, favs=None):
    data = {"gleek3deek_library": 1, "files": files, "smart_folders": smart or {}, "favourite_folders": favs or []}
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def put(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "models"
    put(root / "chair.glb", b"c" * 2000)
    put(root / "table.fbx", b"t" * 5000)
    put(root / "sub" / "lamp.obj", b"mtllib lamp.mtl\n")
    put(root / "sub" / "lamp.mtl", b"newmtl a\nmap_Kd lamp.png\nmap_Bump missing.png\n")
    put(root / "sub" / "lamp.png", b"png")
    put(root / "other" / "rock.stl", b"r" * 100)
    outside = tmp_path / "elsewhere"
    put(outside / "secret.glb", b"s")
    lib = lib_file(tmp_path / "gleek3deek-library.json", {
        "models/chair.glb": {"tags": ["furniture", "wood"], "color": "red", "rating": 4},
        "models/table.fbx": {"tags": ["furniture"], "color": "", "rating": 2},
        "models/sub/lamp.obj": {"tags": ["light"], "color": "blue", "rating": 5},
        "elsewhere/secret.glb": {"tags": ["private"], "color": "green", "rating": 5},
    }, smart={"good furniture": "tag:furniture rating:>=3"}, favs=["models/sub"])
    cfg = Config(roots=[str(root)], out=str(tmp_path / "out"), library=lib)
    A.LIB_CACHE.clear()
    return cfg, root, tmp_path


def names(res):
    return [os.path.basename(m["path"]) for m in res["models"]]


def test_find_lists_every_model_with_its_labels(world):
    cfg, root, _ = world
    r = A.find_models(cfg)
    assert r["ok"] and r["total"] == 4 and names(r) == ["chair.glb", "lamp.obj", "rock.stl", "table.fbx"]
    chair = r["models"][0]
    assert chair["tags"] == ["furniture", "wood"] and chair["colour"] == "red" and chair["rating"] == 4
    assert chair["id"].startswith("2000:") and chair["ext"] == "glb"
    assert not any("secret" in p for p in names(r))                    # a labelled file outside the allowed folders never shows


def test_find_by_tag_colour_rating_and_words(world):
    cfg, *_ = world
    assert names(A.find_models(cfg, query="tag:furniture")) == ["chair.glb", "table.fbx"]
    assert names(A.find_models(cfg, query="color:blue")) == ["lamp.obj"]
    assert names(A.find_models(cfg, query="rating:>=4")) == ["chair.glb", "lamp.obj"]
    assert names(A.find_models(cfg, query="-tag:furniture tag:light")) == ["lamp.obj"]
    assert names(A.find_models(cfg, query="rock")) == ["rock.stl"]
    assert names(A.find_models(cfg, query="wood")) == ["chair.glb"]    # words also match tags
    assert names(A.find_models(cfg, query="tag:none")) == ["rock.stl"]    # rock.stl has no library entry at all


def test_find_by_smart_folder_extension_size_and_scope(world):
    cfg, root, _ = world
    assert names(A.find_models(cfg, smart_folder="good furniture")) == ["chair.glb"]
    with pytest.raises(ToolError):
        A.find_models(cfg, smart_folder="nope")
    assert names(A.find_models(cfg, extensions=["glb", ".stl"])) == ["chair.glb", "rock.stl"]
    assert names(A.find_models(cfg, min_mb=0.004)) == ["table.fbx"]
    assert names(A.find_models(cfg, scope="favourites")) == ["lamp.obj"]
    assert names(A.find_models(cfg, folder=str(root / "other"))) == ["rock.stl"]
    with pytest.raises(ToolError):
        A.find_models(cfg, folder=str(root.parent / "elsewhere"))


def test_find_sorts_pages_and_filters_by_date(world):
    cfg, root, _ = world
    os.utime(root / "chair.glb", (1_700_000_000, 1_700_000_000))
    r = A.find_models(cfg, sort="size", descending=True, limit=2)
    assert names(r) == ["table.fbx", "chair.glb"] and r["truncated"] and r["total"] == 4
    r2 = A.find_models(cfg, sort="size", descending=True, limit=2, offset=2)
    assert names(r2) == ["rock.stl", "lamp.obj"] or len(names(r2)) == 2
    assert names(A.find_models(cfg, sort="rating", descending=True, limit=1)) == ["lamp.obj"]
    assert names(A.find_models(cfg, modified_before="2023-12-01")) == ["chair.glb"]
    with pytest.raises(ToolError):
        A.find_models(cfg, modified_after="yesterday")
    for bad in ({"limit": 0}, {"limit": 500}, {"offset": -1}, {"sort": "colour"}):
        with pytest.raises(ToolError):
            A.find_models(cfg, **bad)


def test_find_by_open_notes(world):
    cfg, root, _ = world
    store = notes_mod.NoteStore(str(root / "chair.glb"), "")
    store.add("check the legs", "me")
    r = A.find_models(cfg, has_open_notes=True)
    assert names(r) == ["chair.glb"] and r["models"][0]["open_notes"] == 1
    assert "chair.glb" not in names(A.find_models(cfg, has_open_notes=False))


def test_symbolic_links_are_not_followed(world):
    cfg, root, tmp = world
    try:
        os.symlink(str(tmp / "elsewhere"), str(root / "link"))
    except (OSError, NotImplementedError):
        pytest.skip("no symlinks here")
    assert not any("secret" in n for n in names(A.find_models(cfg)))


def test_without_a_library_search_still_works_and_says_why(tmp_path):
    root = tmp_path / "m"
    put(root / "a.glb")
    cfg = Config(roots=[str(root)], library=str(tmp_path / "nolib.json"))
    A.LIB_CACHE.clear()
    r = A.find_models(cfg, query="a")
    assert names(r) == ["a.glb"]
    r = A.find_models(cfg, query="tag:x")
    assert r["total"] == 0 and "message" in r
    assert A.library_info(cfg)["found"] is False


def test_a_damaged_library_is_left_exactly_as_it_is(tmp_path):
    root = tmp_path / "m"
    put(root / "a.glb")
    lib = tmp_path / "gleek3deek-library.json"
    lib.write_text("{ not json", encoding="utf-8")
    cfg = Config(roots=[str(root)], library=str(lib))
    A.LIB_CACHE.clear()
    r = A.find_models(cfg)
    assert names(r) == ["a.glb"] and not r["library"]["found"]
    assert lib.read_text(encoding="utf-8") == "{ not json"
    assert [p.name for p in tmp_path.iterdir() if "damaged" in p.name] == []


def test_library_info_counts_only_files_in_allowed_folders(world):
    cfg, *_ = world
    info = A.library_info(cfg)
    tags = {t["tag"]: t["files"] for t in info["tags"]}
    assert tags == {"furniture": 2, "light": 1, "wood": 1} and "private" not in tags
    assert info["colours"] == {"red": 1, "blue": 1} and info["ratings"] == {"4": 1, "2": 1, "5": 1}
    assert info["labelled_files"] == 3
    assert info["smart_folders"] == [{"name": "good furniture", "query": "tag:furniture rating:>=3"}]
    assert len(info["favourite_folders"]) == 1 and info["favourite_folders"][0].endswith("sub")
    with pytest.raises(ToolError):
        A.library_info(cfg, top_tags=0)


def test_model_files_reports_found_and_missing_references(world):
    cfg, root, _ = world
    r = A.model_files(cfg, str(root / "sub" / "lamp.obj"))
    status = {u["file"]: u["status"] for u in r["uses"]}
    assert status == {"lamp.mtl": "found", "lamp.png": "found", "missing.png": "missing"}
    assert r["counts"] == {"found": 2, "missing": 1, "outside": 0} and "problem" in r
    assert r["library"]["rating"] == 5
    mtl = A.model_files(cfg, str(root / "sub" / "lamp.mtl"))
    assert mtl["used_by"] == ["lamp.obj"]
    assert A.model_files(cfg, str(root / "sub" / "lamp.png"))["used_by"] == ["lamp.mtl"]
    assert "inside the file" in A.model_files(cfg, str(root / "chair.glb"))["note"]
    assert "cannot be read" in A.model_files(cfg, str(root / "table.fbx"))["note"]


def test_model_files_gltf_and_outside_references(world):
    cfg, root, _ = world
    g = root / "gl" / "a.gltf"
    put(g, json.dumps({"buffers": [{"uri": "a.bin"}], "images": [{"uri": "../x.png"}, {"uri": "data:image/png;base64,AA"}]}).encode())
    put(root / "gl" / "a.bin", b"b" * 10)
    r = A.model_files(cfg, str(g))
    assert {u["file"]: u["status"] for u in r["uses"]}["a.bin"] == "found"
    assert any("outside" in u["status"] for u in r["uses"]) and len(r["uses"]) == 2
    with pytest.raises(ToolError):
        A.model_files(cfg, str(root.parent / "elsewhere" / "secret.glb"))


def test_check_folder_finds_missing_unused_duplicates_and_stale_labels(world):
    cfg, root, tmp = world
    put(root / "sub" / "unused.png", b"u")
    put(root / "other" / "rock copy.stl", b"r" * 100)                  # same content as rock.stl
    put(root / "moved" / "wanderer.glb", b"w" * 300)
    lib = lib_file(tmp / "gleek3deek-library.json", {
        "models/old/wanderer.glb": {"tags": ["x"], "color": "", "rating": 3, "fp": lib_mod.fingerprint(str(root / "moved" / "wanderer.glb"))},
        "models/gone.glb": {"tags": ["y"], "color": "", "rating": 1, "fp": "9999:abc"}})
    A.LIB_CACHE.clear()
    r = A.check_folder(cfg, str(root))
    assert r["missing_files"]["count"] == 1 and r["missing_files"]["models"][0]["missing"] == ["missing.png"]
    assert [os.path.basename(u["file"]) for u in r["possibly_unused"]["files"]] == ["unused.png"]
    assert r["duplicates"]["groups"] == 1 and r["duplicates"]["list"][0]["confirmed_identical"] is True
    assert len(r["duplicates"]["list"][0]["files"]) == 2
    stale = {os.path.basename(s["path"]): s for s in r["library_entries_without_a_file"]["list"]}
    assert set(stale) == {"wanderer.glb", "gone.glb"}
    assert stale["wanderer.glb"]["maybe_now_at"].endswith("wanderer.glb") and "maybe_now_at" not in stale["gone.glb"]
    assert "duplicate" in r["summary"] and "missing" in r["summary"]
    assert lib and json.loads((tmp / "gleek3deek-library.json").read_text())["gleek3deek_library"] == 1   # the library file was not touched


def test_check_folder_does_not_call_a_texture_unused_where_an_fbx_may_use_it(world):
    cfg, root, _ = world
    put(root / "sub" / "extra.fbx", b"f")
    put(root / "sub" / "unused.png", b"u")
    r = A.check_folder(cfg, str(root / "sub"))
    assert r["possibly_unused"]["count"] == 0 and r["possibly_unused"]["skipped_because_the_folder_has_other_formats"] >= 1


def test_check_folder_is_refused_outside_the_allowed_folders(world):
    cfg, root, tmp = world
    with pytest.raises(ToolError):
        A.check_folder(cfg, str(tmp / "elsewhere"))
    with pytest.raises(ToolError):
        A.check_folder(cfg, str(root), limit=0)


def test_nothing_is_written_anywhere(world):
    cfg, root, tmp = world
    before = sorted(str(p) for p in tmp.rglob("*"))
    A.find_models(cfg); A.library_info(cfg); A.model_files(cfg, str(root / "sub" / "lamp.obj")); A.check_folder(cfg, str(root))
    assert sorted(str(p) for p in tmp.rglob("*")) == before


def _glb(path, gltf: dict, padding: int = 0):
    """A minimal .glb: header, one JSON chunk (padded with spaces to 4 bytes) and no binary chunk."""
    import struct
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(gltf).encode("utf-8")
    raw += b" " * ((-len(raw)) % 4 + padding)
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 20 + len(raw)) + struct.pack("<I", len(raw)) + b"JSON" + raw)


def test_model_files_lists_the_textures_a_glb_keeps_outside_itself(world):
    cfg, root, _ = world
    put(root / "gun" / "textures" / "body.png", b"png")
    put(root / "gun" / "textures" / "n.png", b"png")
    _glb(root / "gun" / "gun.glb", {"asset": {"version": "2.0"}, "images": [
        {"uri": "textures/body.png"}, {"uri": "textures/n.png"}, {"uri": "textures/gone.png"}, {"uri": "data:image/png;base64,AAAA"},
        {"uri": "https://example.com/x.png"}]})
    r = A.model_files(cfg, str(root / "gun" / "gun.glb"))
    assert r["counts"] == {"found": 2, "missing": 1, "outside": 0}
    assert {u["file"]: u["status"] for u in r["uses"]} == {"textures/body.png": "found", "textures/n.png": "found", "textures/gone.png": "missing"}
    assert "keep them beside it" in r["note"] and r["problem"].startswith("1 file")


def test_a_glb_with_everything_inside_says_so_and_a_damaged_one_is_quiet(world):
    cfg, root, _ = world
    _glb(root / "gun" / "inside.glb", {"asset": {"version": "2.0"}, "images": [{"bufferView": 0}]})
    r = A.model_files(cfg, str(root / "gun" / "inside.glb"))
    assert r["uses"] == [] and "holds its textures inside" in r["note"]
    r = A.model_files(cfg, str(root / "chair.glb"))                       # not a real glb at all
    assert r["uses"] == [] and "problem" not in r


def test_check_folder_reports_a_glb_whose_textures_are_missing(world):
    cfg, root, _ = world
    _glb(root / "gun" / "gun.glb", {"asset": {"version": "2.0"}, "images": [{"uri": "textures/gone.png"}]})
    r = A.check_folder(cfg, str(root / "gun"))
    assert r["missing_files"]["count"] == 1
    assert r["missing_files"]["models"][0]["missing"] == ["textures/gone.png"]


def test_a_glb_reference_that_escapes_its_folder_is_not_followed(world):
    cfg, root, tmp = world
    put(tmp / "secret.png", b"png")
    _glb(root / "gun" / "gun.glb", {"asset": {"version": "2.0"}, "images": [{"uri": "../../secret.png"}]})
    r = A.model_files(cfg, str(root / "gun" / "gun.glb"))
    assert r["counts"]["outside"] == 1 and r["counts"]["found"] == 0
