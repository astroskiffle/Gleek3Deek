"""Mass from a density, and each closed part's own volume: pure numbers on known shapes, and the refusals."""
import numpy as np
import pytest

import analysis_audit as A
import mcp_core as core
from mcp_core import ToolError


def cube(lo, hi):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    p = np.array([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], float)
    t = np.array([(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6),
                  (3, 0, 4), (3, 4, 7)])
    return p, t


def test_a_preset_or_a_number_gives_a_density_and_anything_else_is_refused():
    assert A.density_from_text("aluminium") == 2.70 and A.density_from_text("  PLA ") == 1.24
    assert A.density_from_text("7.85") == 7.85 and A.density_from_text(2) == 2.0
    assert A.density_from_text(None) is None and A.density_from_text("") is None
    for bad in ("0", "-1", "31", "nan", "inf", "gold-ish", "1,5"):
        with pytest.raises(ValueError):
            A.density_from_text(bad)


def test_mass_is_volume_times_density():
    assert A.mass_g(1.0, 1.0) == 1000.0                       # a litre of water is a kilogram
    assert A.mass_g(0.448, 2.70) == pytest.approx(1209.6)
    assert A.mass_g(None, 2.7) is None and A.mass_g(1.0, None) is None and A.mass_g(1.0, 0) is None


def test_each_closed_part_gets_its_own_volume_and_an_open_part_none():
    a = cube((0, 0, 0), (2, 2, 2))                            # 8
    b = cube((5, 0, 0), (6, 1, 3))                            # 3
    c = (np.array(b[0]), np.array(b[1])[:-2])                 # the same cube with two triangles missing: open
    r = A.measure_model([a, c, b])
    assert r["volumes"] == [pytest.approx(8.0), None, pytest.approx(3.0)]
    assert r["volume"] == pytest.approx(11.0) and r["closed_parts"] == 2 and r["open_parts"] == 1
    assert A.measure_model([a, ([], [])])["volumes"] == [pytest.approx(8.0), None]          # an empty part keeps its place


def test_the_density_for_the_assistant_tool_is_checked_before_it_reaches_the_command_line(tmp_path):
    assert core.check_density(None) == "" and core.check_density("  ") == "" and core.check_density(" Steel ") == "Steel"
    assert core.check_density(7.85) == "7.85" and core.check_density("Stainless steel") == "Stainless steel"
    for bad in (True, ["PLA"], "x" * 41, "PLA; rm -rf /", "$(id)", "a|b"):
        with pytest.raises(ToolError):
            core.check_density(bad)
    args = core.info_args(tmp_path / "m.glb", ("measure",), "Aluminium")
    assert args[-2:] == ["--density", "Aluminium"] and "--measure" in args
    assert "--density" not in core.info_args(tmp_path / "m.glb", ("measure",))
