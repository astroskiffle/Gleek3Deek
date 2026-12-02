import diag_obj


def test_the_mtl_numbers_are_read_per_material(tmp_path):
    obj = tmp_path / "a.obj"
    obj.write_text("o x\n")
    (tmp_path / "a.mtl").write_text("newmtl Red\nKa 1 1 1\nKd 0.8 0 0\nKs 0.5 0.5 0.5\nNs 250\nd 1\nnewmtl Blue\nKd 0 0 1\n")
    m = diag_obj.mtl_numbers(str(obj))
    assert m["Red"]["ka"] == "1 1 1" and m["Red"]["ns"] == "250" and m["Blue"] == {"kd": "0 0 1"}
    assert diag_obj.mtl_numbers(str(tmp_path / "none.obj")) is None
    assert diag_obj.f3((1, 0.5, 0.25)) == "(1.00, 0.50, 0.25)"
