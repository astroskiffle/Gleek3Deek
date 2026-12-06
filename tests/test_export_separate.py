"""Saving parts as separate files: names, origin placement, one file per part with shared OBJ textures."""
import os
import numpy as np

from exporters import origin_shift, part_file_stems, write_parts_separately
from tests.test_export_obj import mat, part


def test_origin_shift_modes():
    lo, hi = (2.0, 4.0, 6.0), (4.0, 10.0, 8.0)
    assert list(origin_shift(lo, hi, "keep")) == [0, 0, 0]
    assert list(origin_shift(lo, hi, "centre")) == [3.0, 7.0, 7.0]
    assert list(origin_shift(lo, hi, "base", up=1)) == [3.0, 4.0, 7.0]
    assert list(origin_shift(lo, hi, "base", up=2)) == [3.0, 7.0, 6.0]


def test_file_stems_are_clean_unique_and_case_insensitive():
    s = part_file_stems("My Kit", ["Door", "door", "", "a/b:c", "Door"])
    assert len({x.lower() for x in s}) == 5
    assert all(x.startswith("My_Kit_") for x in s)
    assert not any(c in x for x in s for c in '/\\:*?"<>|')
    assert len(part_file_stems("m", ["x" * 400])[0]) <= 110


def test_reserved_windows_names_are_avoided():
    assert part_file_stems("CON", [""])[0].upper() != "CON"


def test_each_part_gets_its_own_obj_and_shared_textures(tmp_path):
    parts = [part("Door", material=0), part("Lid", material=0, shift=3.0), part("Plain", material=1)]
    mats = {0: mat("Metal"), 1: mat("Paint", tex=False)}
    res = write_parts_separately(parts, mats, str(tmp_path), "Kit", "obj", True)
    assert len(res) == 3
    files = sorted(os.listdir(tmp_path))
    assert "Kit_Door.obj" in files and "Kit_Lid.obj" in files and "Kit_Plain.obj" in files
    assert files.count("Kit_textures") == 1                   # one textures folder for every file
    pngs = os.listdir(tmp_path / "Kit_textures")
    assert len(pngs) == len(set(pngs)) and pngs                # the shared material's images are written once
    door = (tmp_path / "Kit_Door.obj").read_text()
    assert door.count("\no ") + door.startswith("o ") == 1     # only its own object


def test_each_part_gets_its_own_glb(tmp_path):
    parts = [part("A", material=0), part("B", material=0)]
    res = write_parts_separately(parts, {0: mat("Metal")}, str(tmp_path), "Kit", "glb", True)
    assert [os.path.basename(p) for p, _s in res] == ["Kit_A.glb", "Kit_B.glb"]
    for p, st in res:
        assert open(p, "rb").read(4) == b"glTF" and st["objects"] == 1 and st["textures"] > 0
