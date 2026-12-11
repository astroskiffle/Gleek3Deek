"""The picture comparison, the views sheet and the audit digest behind three MCP tools (mcp_insight): numbers on known pictures
and known audits, and the refusals."""
import pytest

pytest.importorskip("PIL")
pytest.importorskip("numpy")

import numpy as np
from PIL import Image

import mcp_core as core
import mcp_insight as I
from mcp_core import ToolError


def save(tmp_path, name, arr):
    p = tmp_path / name
    Image.fromarray(np.asarray(arr, dtype=np.uint8)).save(p)
    return str(p)


def flat(w=40, h=40, v=100):
    return np.full((h, w, 3), v, np.uint8)


def test_identical_pictures_say_so(tmp_path):
    a = save(tmp_path, "a.png", flat())
    out, img = I.compare_pictures(a, a)
    assert out["verdict"] == "identical" and out["changed_pixels"] == 0 and out["max_difference"] == 0
    assert "changed_box" not in out and img.size == (40, 40)


def test_a_changed_square_is_found_and_boxed(tmp_path):
    b = flat()
    b[10:20, 20:30] = (250, 100, 100)                       # 10 x 10 px = 6.25% of 40 x 40
    out, img = I.compare_pictures(save(tmp_path, "a.png", flat()), save(tmp_path, "b.png", b))
    assert out["changed_pixels"] == 100 and out["changed_pct"] == 6.25
    assert out["changed_box"] == {"x": 20, "y": 10, "width": 10, "height": 10, "of_picture_pct": 6.25}
    assert out["verdict"] == "clear differences"
    assert out["most_changed_areas"][0].startswith("C2 (")      # x 20-29 is column C of 4, y 10-19 is row 2
    px = np.asarray(img)
    assert px[15, 25, 0] > px[15, 25, 2]                        # red where it changed
    assert abs(int(px[2, 2, 0]) - int(px[2, 2, 2])) < 3          # grey elsewhere


def test_the_threshold_decides_what_counts(tmp_path):
    b = flat(v=105)                                         # every pixel is 5 out of 255 different
    a = save(tmp_path, "a.png", flat())
    b = save(tmp_path, "b.png", b)
    assert I.compare_pictures(a, b, threshold=8)[0]["changed_pixels"] == 0
    assert I.compare_pictures(a, b, threshold=8)[0]["verdict"].startswith("visually identical")
    assert I.compare_pictures(a, b, threshold=4)[0]["changed_pct"] == 100.0
    assert I.compare_pictures(a, b, threshold=4)[0]["verdict"] == "very different"


def test_different_sizes_are_refused_unless_asked_to_resize(tmp_path):
    a = save(tmp_path, "a.png", flat(40, 40))
    b = save(tmp_path, "b.png", flat(80, 80))
    with pytest.raises(ToolError, match="differ in size"):
        I.compare_pictures(a, b)
    out, img = I.compare_pictures(a, b, fit="resize")
    assert out["resized_second_to_first"] is True and out["verdict"] == "identical" and img.size == (40, 40)


def test_see_through_pixels_compare_by_what_they_show(tmp_path):
    a = Image.new("RGBA", (10, 10), (255, 0, 0, 0))
    b = Image.new("RGBA", (10, 10), (0, 0, 255, 0))          # both fully see-through: the colour underneath does not matter
    a.save(tmp_path / "a.png")
    b.save(tmp_path / "b.png")
    assert I.compare_pictures(str(tmp_path / "a.png"), str(tmp_path / "b.png"))[0]["verdict"] == "identical"
    c = Image.new("RGBA", (10, 10), (255, 0, 0, 255))
    c.save(tmp_path / "c.png")
    assert I.compare_pictures(str(tmp_path / "a.png"), str(tmp_path / "c.png"))[0]["changed_pct"] == 100.0


def test_bad_inputs_are_refused(tmp_path):
    a = save(tmp_path, "a.png", flat())
    for bad in (-1, 256, True, 1.5, "8"):
        with pytest.raises(ToolError, match="threshold"):
            I.compare_pictures(a, a, threshold=bad)
    with pytest.raises(ToolError, match="fit"):
        I.compare_pictures(a, a, fit="stretch")
    (tmp_path / "junk.png").write_bytes(b"not a picture")
    with pytest.raises(ToolError, match="could not be read"):
        I.compare_pictures(a, str(tmp_path / "junk.png"))


def test_a_grid_lays_tiles_out_in_rows(tmp_path):
    tiles = [(n, save(tmp_path, f"{n}.png", flat(60, 40, v))) for n, v in (("front", 50), ("back", 100), ("left", 150), ("right", 200), ("top", 250))]
    out = I.contact_grid(tiles, str(tmp_path / "g.png"), cols=3)
    assert out["columns"] == 3 and out["rows"] == 2
    with Image.open(tmp_path / "g.png") as g:
        assert g.size == (out["width"], out["height"])
        assert g.width >= 3 * 60 and g.height >= 2 * 40
    with pytest.raises(ToolError):
        I.contact_grid([], str(tmp_path / "x.png"))


def audit(**k):
    base = {"info": {"tris": 1000, "texs": 2},
            "mesh": {"tris": 1000, "tests": {"boundary": 0, "nonman": 0, "degen": 0, "winding": 0, "inverted": 0, "dupface": 0}},
            "uv": {"has_uv": True, "tris": 1000, "tests": {"oob": 0, "flip": 0, "zero": 0, "overlap": 0, "stack": 0, "mirror": 0},
                   "density_low": 0, "density_high": 0, "stretched": 0, "island_tests_ran": True},
            "textures": {"entries": [], "largest_side": 1024}, "measure": {"open_parts": 0, "closed_parts": 3}}
    for key, val in k.items():
        section, _, name = key.partition("__")
        if name:
            if name in base[section].get("tests", {}):
                base[section]["tests"][name] = val
            else:
                base[section][name] = val
        else:
            base[key] = val
    return base


def test_a_clean_model_has_no_findings():
    out = I.issues_digest(audit())
    assert out["issues"] == [] and out["verdict"].startswith("no problems found") and out["counts"] == {"high": 0, "medium": 0, "low": 0}
    assert set(out["checked"]) == {"mesh", "uv", "textures", "measure"}


def test_findings_are_ranked_high_first_then_by_share():
    out = I.issues_digest(audit(mesh__nonman=30, mesh__boundary=900, mesh__degen=2, uv__overlap=500, uv__stack=10))
    names = [f["what"] for f in out["issues"]]
    assert names[0] == "Non-manifold edges"                 # high comes before anything else, however few
    assert names.index("Open (boundary) edges") < names.index("Zero-area triangles")      # 90% beats 0.2% within medium
    assert names[-1] == "Stacked islands"                    # low last
    top = out["issues"][0]
    assert top["count"] == 30 and top["of"] == 1000 and top["share_pct"] == 3.0 and top["detail"] == "30 of 1,000 triangles"
    assert out["counts"] == {"high": 1, "medium": 3, "low": 1} and out["verdict"] == "1 high, 3 medium, 1 low"


def test_textures_without_uvs_are_flagged_and_big_or_repeated_textures_counted():
    a = audit(uv={"has_uv": False, "tris": 0, "tests": {}}, textures={"largest_side": 8192, "entries": [
        {"very_large": True, "non_power_of_two": True}, {"very_large": False, "non_power_of_two": False, "repeat_of_earlier_entry": True},
        {"very_large": False, "non_power_of_two": False}]})
    names = {f["what"]: f for f in I.issues_digest(a)["issues"]}
    assert names["Textures but no UVs"]["severity"] == "high"
    assert names["Very large textures"]["count"] == 1 and "8192" in names["Very large textures"]["why"]
    assert names["Repeated textures"]["severity"] == "low" and names["Textures that are not a power of two"]["count"] == 1


def test_limit_and_missing_sections():
    a = audit(mesh__nonman=1, mesh__winding=1, mesh__dupface=1, mesh__degen=1, mesh__boundary=1)
    out = I.issues_digest(a, limit=2)
    assert len(out["issues"]) == 2 and "left out" in out["more"]
    with pytest.raises(ToolError):
        I.issues_digest(a, limit=0)
    empty = I.issues_digest({"info": {"tris": 5}})
    assert empty["verdict"] == "nothing to judge" and "nothing" in empty["checked"][0]


def test_picture_checks_follow_the_same_folder_rules(tmp_path):
    models = tmp_path / "models"
    out = tmp_path / "out"
    models.mkdir()
    out.mkdir()
    cfg = core.Config(roots=[str(models)], out=str(out))
    good = save(models, "a.png", flat())
    assert str(core.check_picture(cfg, good)).endswith("a.png")
    made = save(out, "b.png", flat())                       # the server's own output folder is readable too
    assert core.check_picture(cfg, made)
    elsewhere = save(tmp_path, "c.png", flat())
    for bad, why in ((elsewhere, "outside"), ("relative.png", "absolute"), (str(models / "gone.png"), "no such file")):
        with pytest.raises(ToolError, match=why):
            core.check_picture(cfg, bad)
    (models / "note.txt").write_text("x")
    with pytest.raises(ToolError, match="not a picture"):
        core.check_picture(cfg, str(models / "note.txt"))


def test_preview_makes_a_small_look_without_path_tracing(tmp_path):
    cfg = core.Config(roots=[str(tmp_path)], out=str(tmp_path / "o"))
    m = tmp_path / "a.glb"
    m.write_bytes(b"x")
    a = core.render_args(cfg, m, tmp_path / "o", {"preview": True, "raytrace": True, "samples": 512, "size": 2048})
    assert "--raytrace" not in a and a[a.index("--size") + 1] == "512"
    default = core.render_args(cfg, m, tmp_path / "o", {"preview": True})
    assert default[default.index("--size") + 1] == "384"
    assert default[default.index("--window") + 1] == "384x288"          # a plain screenshot is the window, so it gets the size
    full = core.render_args(cfg, m, tmp_path / "o", {"raytrace": True, "size": 2048})
    assert "--raytrace" in full and full[full.index("--size") + 1] == "2048"
    an = core.animate_args(cfg, m, tmp_path / "o", {"preview": True, "raytrace": True, "frames": 200, "size": 1440})
    assert "--raytrace" not in an and an[an.index("--turn-size") + 1] == "480" and an[an.index("--frames") + 1] == "24"
    short = core.animate_args(cfg, m, tmp_path / "o", {"preview": True, "duration": 20})
    assert short[short.index("--duration") + 1] == "3.0" and short[short.index("--turn-size") + 1] == "320"
    dflt = core.animate_args(cfg, m, tmp_path / "o", {"preview": True})
    assert dflt[dflt.index("--frames") + 1] == "12"


def test_views_must_be_a_short_list_of_known_different_names():
    assert core.check_views(["front", "iso"]) == ["front", "iso"]
    for bad in (["front"], [], "front", ["front", "front"], ["front", "sideways"], ["front", "back", "left", "right", "top", "bottom", "iso", "iso"]):
        with pytest.raises(ToolError):
            core.check_views(bad)


def test_size_sets_the_window_of_a_screenshot_but_not_of_maps_or_an_explicit_window(tmp_path):
    cfg = core.Config(roots=[str(tmp_path)], out=str(tmp_path / "o"))
    m = tmp_path / "a.glb"
    m.write_bytes(b"x")

    def win(p):
        a = core.render_args(cfg, m, tmp_path / "o", p)
        return a[a.index("--window") + 1] if "--window" in a else None
    assert win({"size": 800}) == "800x600"
    assert win({"size": 4000}) == "2048x1536"                  # the window never goes past 2048
    assert win({"size": 300}) == "300x256"                     # nor below 256 on a side
    assert win({"size": 800, "width": 640, "height": 480}) == "640x480"      # an explicit window wins
    assert win({"size": 800, "kind": "maps"}) is None          # maps use --size as their long side
    assert win({}) is None                                     # nothing asked for: the program's own window


def test_the_issues_note_says_finding_or_findings():
    a = audit(mesh__nonman=1, mesh__winding=1, mesh__dupface=1)
    assert I.issues_digest(a, limit=2)["more"].startswith("1 lower-ranked finding left out")
    b = audit(mesh__nonman=1, mesh__winding=1, mesh__dupface=1, mesh__degen=1)
    assert I.issues_digest(b, limit=2)["more"].startswith("2 lower-ranked findings left out")


def test_a_cad_mesh_is_judged_as_a_generated_mesh_never_high():
    a = audit(mesh__boundary=5200, mesh__winding=3500, mesh__nonman=4)
    a["cad"] = {"note": "A CAD file holds exact surfaces; this mesh was generated from them."}
    a["uv"], a["textures"] = {}, {}                                   # the audit leaves these out for CAD
    a["measure"] = {"open_parts": 1, "closed_parts": 0, "exact": False}
    out = I.issues_digest(a)
    assert out["counts"]["high"] == 0 and out["counts"]["medium"] == 0
    assert all(f["what"].startswith("Generated mesh: ") and f["severity"] == "low" for f in out["issues"] if "mesh" in f["what"].lower())
    assert "cad" in out and "mesh (generated from the CAD surfaces)" in out["checked"] and "uv" not in out["checked"]
    assert {f["what"] for f in out["issues"]} >= {"Generated mesh: open (boundary) edges", "Generated mesh: inconsistent winding"}


def test_an_exact_cad_volume_means_no_open_part_warning():
    a = audit()
    a["cad"] = {"note": "x"}
    a["measure"] = {"open_parts": 0, "closed_parts": 1, "exact": True}
    assert I.issues_digest(a)["issues"] == []
    a["measure"] = {"open_parts": 1, "closed_parts": 0, "exact": True}                     # even if mesh-based counts said open
    assert not any("Open parts" in f["what"] for f in I.issues_digest(a)["issues"])


def test_the_exact_cad_facts_pack_and_unpack_and_combine():
    import cad_materials as C
    f = C.unpack_facts(C.pack_facts(170962.5, 2.5e6, 1, 40))
    assert f == {"area": 170962.5, "volume": 2.5e6, "solids": 1, "faces": 40, "sewn": False, "sew_tolerance": 0.0}
    assert C.unpack_facts(C.pack_facts(10.0, None, 0, 3))["volume"] is None            # surfaces only: no volume
    assert C.unpack_facts([1.0, 2.0]) is None and C.unpack_facts(None) is None and C.unpack_facts([float("nan")] * 4) is None
    assert C.unpack_facts([-1.0, 1.0, 1.0, 1.0]) is None
    one, two = C.unpack_facts(C.pack_facts(10, 5, 1, 6)), C.unpack_facts(C.pack_facts(20, 7, 2, 12))
    assert C.combine_facts([one, two]) == {"area": 30.0, "volume": 12.0, "solids": 3, "faces": 18, "sewn": False, "sew_tolerance": 0.0}
    assert C.combine_facts([one, None]) is None and C.combine_facts([]) is None
    assert C.combine_facts([one, C.unpack_facts(C.pack_facts(4, None, 0, 1))])["volume"] is None


def test_a_cad_file_with_only_surfaces_says_so_instead_of_staying_silent_about_the_missing_volume():
    a = audit()
    a["cad"] = {"note": "x"}
    a["measure"] = {"open_parts": 1, "closed_parts": 0, "exact": True, "volume": None, "cad_solids": 0}
    out = I.issues_digest(a)
    f = [x for x in out["issues"] if x["what"] == "CAD file has no volume"]
    assert len(f) == 1 and f[0]["severity"] == "low" and "closed solid" in f[0]["why"]
    a["measure"] = {"open_parts": 0, "closed_parts": 1, "exact": True, "volume": 3677.9, "cad_solids": 1}
    assert not any(x["what"] == "CAD file has no volume" for x in I.issues_digest(a)["issues"])


def test_stitching_tolerances_run_from_tight_to_loose_and_scale_with_the_model():
    import cad_materials as C
    lad = C.sew_ladder(288.568)                                         # the fan that needed 0.01 mm
    assert lad == sorted(lad) and len(lad) == 5 and lad[0] == pytest.approx(0.0028857, rel=1e-3) and lad[-1] == pytest.approx(0.1443, rel=1e-3)
    assert any(t >= 0.01 for t in lad)
    tiny = C.sew_ladder(1.0)                                            # a tiny model: never below 0.0001, and no repeats
    assert tiny[0] == 0.0001 and tiny == sorted(set(tiny))
    assert C.sew_ladder(0) == [0.0001] and C.sew_ladder(None) == [0.0001] and C.sew_ladder(float("nan")) == [0.0001]


def test_the_stitched_flag_and_tolerance_travel_with_the_facts():
    import cad_materials as C
    f = C.unpack_facts(C.pack_facts(80001.8, 448078.0, 1, 31, True, 0.002))
    assert f["sewn"] is True and f["sew_tolerance"] == pytest.approx(0.002) and f["volume"] == pytest.approx(448078.0)
    old = C.unpack_facts([10.0, 5.0, 1.0, 6.0])                      # facts stored before stitching existed
    assert old["sewn"] is False and old["sew_tolerance"] == 0.0
    both = C.combine_facts([f, C.unpack_facts(C.pack_facts(1, 1, 1, 1))])
    assert both["sewn"] is True and both["sew_tolerance"] == pytest.approx(0.002)


def test_the_reason_a_cad_file_has_no_volume_names_the_real_cause():
    import cad_materials as C
    assert "holds only surfaces" in C.no_volume_reason(31, False, 0)
    big = C.no_volume_reason(120000, False, 0)
    assert "120,000 faces" in big and f"{C.SEW_MAX_FACES:,}" in big and "not stitched" in big
    assert "stitched together but do not close" in C.no_volume_reason(500, True, 0)
    assert "holds only surfaces" in C.no_volume_reason(None, False, 0) and "holds only surfaces" in C.no_volume_reason("x", None)
    a = audit()
    a["cad"] = {"note": "x"}
    a["measure"] = {"open_parts": 1, "closed_parts": 0, "exact": True, "volume": None, "cad_solids": 0, "cad_faces": 120000, "cad_sewn": False}
    f = [x for x in I.issues_digest(a)["issues"] if x["what"] == "CAD file has no volume"][0]
    assert f["why"].startswith("This CAD file has 120,000 faces") and "no volume" in f["why"]

