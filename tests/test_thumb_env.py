"""Studio lighting for thumbnails: the look, its cache signature and the shader text."""
import numpy as np

import thumb_env as te


class FakeActor:
    def __init__(self, pbr=None):
        if pbr is not None:
            self._pbr = pbr

    def GetProperty(self):
        class P:
            @staticmethod
            def GetSpecularPower():
                return 30.0
        return P()


def test_studio_env_flags():
    e = te.studio_env("")
    assert e["enabled"] and e["lighting"] and e["pbr"] and not e["skybox"] and not e["shadow"]
    assert e["pano_light"] == 0.0 and e["path"] == ""
    p = te.studio_env("/x/pano.jpg")
    assert p["pano_light"] == 1.0 and p["path"] == "/x/pano.jpg"


def test_pbr_values_defaults_and_material():
    assert te.pbr_values(FakeActor((1.0, 0.2))) == (1.0, 0.2)
    m, r = te.pbr_values(FakeActor())
    assert m == 0.0 and 0.35 <= r <= 1.0


def test_look_signature_changes_with_the_look(tmp_path):
    assert te.look_signature(False, "") == "plain" and te.look_signature(False, "/x") == "plain"
    assert te.look_signature(True, "") == "studio"
    f = tmp_path / "p.jpg"
    f.write_bytes(b"1")
    a = te.look_signature(True, str(f))
    f.write_bytes(b"12")
    assert a.startswith("studio|") and te.look_signature(True, str(f)) != a
    assert te.look_signature(True, str(tmp_path / "gone.jpg")) == "studio"


def test_shader_text_without_a_panorama():
    env = te.ThumbEnv("")
    assert env.pano is None and env.error == ""
    code = env.code_for(FakeActor((1.0, 0.1)), "Y")
    assert "envCol" in code and code.strip()


def test_bad_panorama_falls_back_to_builtin_colours(tmp_path):
    f = tmp_path / "bad.jpg"
    f.write_bytes(b"not an image")
    env = te.ThumbEnv(str(f))
    assert env.pano is None and env.error and env.env["pano_light"] == 0.0


def test_thumbnail_look_changes_cache_key():
    import gallery
    if not isinstance(gallery.ThumbnailManager, type):
        import pytest
        pytest.skip("Qt is replaced by stand-ins here")
    m = object.__new__(gallery.ThumbnailManager)
    m.studio, m.pano_path, m.transparent, m._studio_broken, m._env, m._rw = True, "", True, False, None, None
    a = m._look()
    m.configure(True, "", False)
    assert m._look() != a and not m.transparent
    m.configure(False, "", False)
    assert m._look() == "plain"


def test_bundled_panorama_lookup(tmp_path, monkeypatch):
    (tmp_path / "Panorama").mkdir()
    monkeypatch.setattr(te.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert te.bundled_panorama() == ""                       # nothing there yet
    f = tmp_path / "Panorama" / te.PANORAMA_NAME
    f.write_bytes(b"x")
    assert te.bundled_panorama() == str(f)


def test_photo_studio_preset_is_listed_and_cleans():
    import environment as env
    ov = env.ENV_BUILTIN_PRESETS["Photo Studio"]
    assert ov["pano_bundled"]
    e = env.clean_env({**env.ENV_DEFAULTS, **ov, "path": ""})
    assert e["pbr"] and e["lighting"] and "pano_bundled" not in e


def test_procedural_panoramas_for_every_preset():
    import environment as env
    import procedural_pano as pp
    names = [n for n, ov in env.ENV_BUILTIN_PRESETS.items() if ov.get("pano_proc")]
    assert set(names) == set(pp.MAKERS)
    for n in names:
        a = env.read_panorama(pp.PROC_PREFIX + n)
        assert a.shape == (pp.HEIGHT, pp.WIDTH, 3) and a.dtype == np.float32
        assert np.isfinite(a).all() and a.min() >= 0.0 and a.max() > 0.5
        assert env.pano_available(pp.PROC_PREFIX + n)
    assert not env.pano_available("studio:Nope") and not env.pano_available("")
    sun = env.read_panorama("studio:Midday Sun")
    assert sun.max() > 10.0                                   # a real HDR sun, far above 1.0
    p = env.prepare_panorama(sun)
    assert p["sh"] is not None and p["refl"] is not None


def test_studio_soft_uses_its_own_exposure():
    import environment as env
    soft = env.read_panorama("studio:Studio Soft")
    assert env.tonemap_exposure(soft) == 0.8                  # not keyed to the bright softboxes
    other = env.read_panorama("studio:Overcast")
    assert env.tonemap_exposure(other) != 0.8 and getattr(other, "exposure", None) is None
    p = env.prepare_panorama(soft)
    assert p["sh"] is not None and 0.2 < float(p["disp"].mean()) < 0.9
