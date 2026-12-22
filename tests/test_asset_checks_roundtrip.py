"""check_roundtrip: comparing a model before and after it went through another tool (e.g. Blender), for things a
picture diff alone would miss. Plain .gltf JSON files, since none of these checks read buffer/accessor data --
only top-level JSON (materials, nodes, skins, animations, and an accessor's own 'count')."""
import json

import asset_checks as A


def _gltf(path, doc):
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path)


def _base_doc(**extra):
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [{"mesh": 0, "name": "thing"}],
           "meshes": [{"name": "thing", "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]}],
           "materials": [{"name": "mat"}],
           "accessors": [{"componentType": 5126, "type": "VEC3", "count": 4}, {"componentType": 5125, "type": "SCALAR", "count": 6}]}
    doc.update(extra)
    return doc


def test_dropped_skin_and_animation_is_flagged(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc(
        skins=[{"joints": [0, 1, 2]}],
        animations=[{"channels": [{"target": {"node": 0, "path": "rotation"}}] * 3}]))
    after = _gltf(tmp_path / "after.gltf", _base_doc())
    out = A.check_roundtrip(before, after)
    checks = {f["check"] for f in out["findings"]}
    assert "roundtrip_animation_dropped" in checks
    f = next(f for f in out["findings"] if f["check"] == "roundtrip_animation_dropped")
    assert f["level"] == "warn" and f["details"]["before"]["joints"] == 3


def test_animation_present_both_sides_is_not_flagged(tmp_path):
    anim = {"skins": [{"joints": [0]}], "animations": [{"channels": [{"target": {"node": 0, "path": "rotation"}}]}]}
    before = _gltf(tmp_path / "before.gltf", _base_doc(**anim))
    after = _gltf(tmp_path / "after.gltf", _base_doc(**anim))
    out = A.check_roundtrip(before, after)
    assert not any(f["check"].startswith("roundtrip_animation") for f in out["findings"])


def test_animation_shrinking_a_lot_is_flagged_as_info(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc(
        skins=[{"joints": [0]}], animations=[{"channels": [{"target": {"node": 0, "path": "rotation"}}] * 10}]))
    after = _gltf(tmp_path / "after.gltf", _base_doc(
        skins=[{"joints": [0]}], animations=[{"channels": [{"target": {"node": 0, "path": "rotation"}}] * 2}]))
    out = A.check_roundtrip(before, after)
    f = next(f for f in out["findings"] if f["check"] == "roundtrip_animation_shrunk")
    assert f["level"] == "info"


def test_dropped_texture_channel_is_flagged(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc(materials=[{"name": "mat", "normalTexture": {"index": 0}}]))
    after = _gltf(tmp_path / "after.gltf", _base_doc(materials=[{"name": "mat"}]))
    out = A.check_roundtrip(before, after)
    f = next(f for f in out["findings"] if f["check"] == "roundtrip_texture_channel_dropped")
    assert f["level"] == "warn" and f["details"]["lost"] == ["normal"]


def test_same_channels_both_sides_is_not_flagged(tmp_path):
    mats = [{"name": "mat", "normalTexture": {"index": 0}}]
    before = _gltf(tmp_path / "before.gltf", _base_doc(materials=mats))
    after = _gltf(tmp_path / "after.gltf", _base_doc(materials=mats))
    out = A.check_roundtrip(before, after)
    assert not any(f["check"] == "roundtrip_texture_channel_dropped" for f in out["findings"])


def test_a_duplicated_material_is_flagged(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc(materials=[{"name": "wood"}]))
    after = _gltf(tmp_path / "after.gltf", _base_doc(materials=[{"name": "wood"}, {"name": "wood.001"}]))
    out = A.check_roundtrip(before, after)
    f = next(f for f in out["findings"] if f["check"] == "roundtrip_material_count_jump")
    assert f["details"]["before"] == 1 and f["details"]["after"] == 2


def test_a_big_triangle_count_change_is_flagged(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc())            # indices accessor count=6 -> 2 triangles
    after_doc = _base_doc()
    after_doc["accessors"][1]["count"] = 6000                        # 2000 triangles: a 1000x jump
    after = _gltf(tmp_path / "after.gltf", after_doc)
    out = A.check_roundtrip(before, after)
    f = next(f for f in out["findings"] if f["check"] == "roundtrip_triangle_count_outlier")
    assert f["details"]["before"] == 2 and f["details"]["after"] == 2000


def test_a_modest_triangle_count_change_is_not_flagged(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc())
    after_doc = _base_doc()
    after_doc["accessors"][1]["count"] = 12                           # 2 -> 4 triangles: well under the 20x threshold
    after = _gltf(tmp_path / "after.gltf", after_doc)
    out = A.check_roundtrip(before, after)
    assert not any(f["check"] == "roundtrip_triangle_count_outlier" for f in out["findings"])


def test_a_new_root_rotation_is_flagged(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc())
    after_doc = _base_doc()
    after_doc["nodes"][0]["rotation"] = [0.7071068, 0.0, 0.0, 0.7071068]   # a 90 degree rotation
    after = _gltf(tmp_path / "after.gltf", after_doc)
    out = A.check_roundtrip(before, after)
    f = next(f for f in out["findings"] if f["check"] == "roundtrip_orientation_changed")
    assert f["details"]["before_degrees"] == 0.0 and round(f["details"]["after_degrees"]) == 90


def test_the_same_orientation_is_not_flagged(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc())
    after = _gltf(tmp_path / "after.gltf", _base_doc())
    out = A.check_roundtrip(before, after)
    assert not any(f["check"] == "roundtrip_orientation_changed" for f in out["findings"])


def test_alpha_mode_and_double_sided_changes_are_flagged(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc(materials=[{"name": "glass", "alphaMode": "OPAQUE", "doubleSided": False}]))
    after = _gltf(tmp_path / "after.gltf", _base_doc(materials=[{"name": "glass", "alphaMode": "BLEND", "doubleSided": True}]))
    out = A.check_roundtrip(before, after)
    checks = {f["check"] for f in out["findings"]}
    assert "roundtrip_alpha_mode_changed" in checks and "roundtrip_double_sided_changed" in checks


def test_an_unnamed_material_cannot_be_matched_and_is_not_flagged(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc(materials=[{"alphaMode": "OPAQUE"}]))
    after = _gltf(tmp_path / "after.gltf", _base_doc(materials=[{"alphaMode": "BLEND"}]))
    out = A.check_roundtrip(before, after)
    assert not any(f["check"].startswith("roundtrip_alpha") or f["check"].startswith("roundtrip_double") for f in out["findings"])


def test_a_non_gltf_file_is_skipped(tmp_path):
    before = tmp_path / "before.obj"
    before.write_text("v 0 0 0\n")
    after = _gltf(tmp_path / "after.gltf", _base_doc())
    out = A.check_roundtrip(str(before), after)
    assert "skipped" in out and "before" in out["skipped"]


def test_an_unreadable_file_is_skipped_not_raised(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc())
    after = tmp_path / "after.glb"
    after.write_bytes(b"not a real glb")
    out = A.check_roundtrip(before, str(after))
    assert "skipped" in out and "after" in out["skipped"]


def test_ran_lists_every_check_when_nothing_is_wrong(tmp_path):
    before = _gltf(tmp_path / "before.gltf", _base_doc())
    after = _gltf(tmp_path / "after.gltf", _base_doc())
    out = A.check_roundtrip(before, after)
    assert out["findings"] == []
    assert set(out["ran"]) == {"animation", "texture_channels", "counts", "orientation", "alpha_doublesided"}
    assert "could_not_run" not in out
