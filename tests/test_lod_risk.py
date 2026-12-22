"""lod_risk: a heads-up, from the mesh and uv sections' own numbers, for how evenly a model is likely to hold
together under decimation/LOD reduction -- the predictive check for the "BeachGirl holds up, BeachGirl_repaired
breaks apart" case. Plain dicts in, no VTK needed."""
from analysis_tasks import lod_risk


def _mesh(**over):
    base = {"tris": 100000, "watertight": True, "nonman_edges": 0, "tests": {"dupface": 0}}
    base.update(over)
    return base


def _uv(**over):
    base = {"has_uv": True, "islands": 0}
    base.update(over)
    return base


def test_a_clean_mesh_with_no_uv_is_low_risk():
    # BeachGirl_01.glb's own numbers: watertight, no non-manifold/duplicate geometry, no UVs at all.
    out = lod_risk(_mesh(tris=599464, watertight=True, nonman_edges=0, tests={"dupface": 0}), _uv(has_uv=False, islands=0))
    assert out["level"] == "low"


def test_messy_geometry_alone_is_flagged_medium():
    out = lod_risk(_mesh(watertight=False, nonman_edges=9, tests={"dupface": 16}), _uv(has_uv=False, islands=0))
    assert out["level"] == "medium"
    assert "non-manifold" in out["message"]
    assert out["details"]["nonman_edges"] == 9 and out["details"]["duplicate_faces"] == 16


def test_many_small_islands_alone_is_flagged_medium():
    out = lod_risk(_mesh(tris=325076, watertight=True, nonman_edges=0, tests={"dupface": 0}),
                    _uv(has_uv=True, islands=403))
    assert out["level"] == "medium"
    assert "UV islands" in out["message"]


def test_both_messy_geometry_and_many_islands_is_flagged_high():
    # BeachGirl_02_zremesh_repaired.glb's own numbers: this is the exact real case this check was built for.
    out = lod_risk(_mesh(tris=325076, watertight=False, nonman_edges=9, tests={"dupface": 16}),
                    _uv(has_uv=True, islands=403))
    assert out["level"] == "high"


def test_a_few_large_islands_is_not_flagged():
    # plenty of triangles per island: not the fragmented-seam situation this check looks for.
    out = lod_risk(_mesh(tris=100000, watertight=True, nonman_edges=0, tests={"dupface": 0}),
                    _uv(has_uv=True, islands=10))                 # 10,000 tris/island, well above the threshold
    assert out["level"] == "low"


def test_few_islands_below_the_minimum_is_not_flagged_even_if_tiny():
    # below LOD_RISK_MIN_ISLANDS: not enough seam fragmentation to call out, however small each one is.
    out = lod_risk(_mesh(tris=1000, watertight=True, nonman_edges=0, tests={"dupface": 0}),
                    _uv(has_uv=True, islands=5))
    assert out["level"] == "low"


def test_missing_mesh_or_uv_data_returns_none():
    assert lod_risk({}, _uv()) is None
    assert lod_risk(_mesh(), None) is None
