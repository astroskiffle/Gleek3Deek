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
