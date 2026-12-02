"""Bloom: the halo maths (pure numpy) and the viewer's rules for when bloom shows."""
import numpy as np
import pytest
from unittest.mock import MagicMock

import bloom
from test_viewer_logic import make_viewer, needs_stubs


def _glow(h=64, w=96, val=255):
    g = np.zeros((h, w, 3), np.uint8)
    g[24:40, 40:56] = (val, val // 2, 0)               # an orange square on black
    return g


def test_a_black_glow_picture_gives_no_halo():
    halo = bloom.halo_from_glow(np.zeros((64, 96, 3), np.uint8), 8, 1.5)
    assert halo.shape == (16, 24, 3) and halo.max() == 0.0


def test_faint_glow_below_the_threshold_does_not_bloom():
    g = np.full((64, 96, 3), 10, np.uint8)
    assert bloom.halo_from_glow(g, 8, 2.0).max() == 0.0


def test_the_halo_spreads_beyond_the_glowing_part_and_is_brightest_inside():
    g = _glow()
    halo = bloom.halo_from_glow(g, 8, 1.5)
    big = bloom.resize_linear(halo, 64, 96)
    assert big[32, 48].max() > big[32, 20].max() > 0            # centre brighter than 28 pixels outside, which still gets some
    assert big[2, 2].max() < 1.0                                  # far away: nothing
    assert halo.max() <= 255.0


def test_strength_scales_the_halo_and_is_capped_at_white():
    g = _glow()
    weak, strong = bloom.halo_from_glow(g, 8, 0.8), bloom.halo_from_glow(g, 8, 2.5)
    assert strong.max() > weak.max()
    assert bloom.halo_from_glow(g, 8, 1000.0).max() <= 255.0


def test_a_larger_radius_reaches_further():
    g = _glow()
    near = bloom.resize_linear(bloom.halo_from_glow(g, 4, 1.5), 64, 96)
    far = bloom.resize_linear(bloom.halo_from_glow(g, 24, 1.5), 64, 96)
    assert far[32, 8].max() > near[32, 8].max()


def test_apply_halo_only_brightens_and_never_passes_white():
    base = np.full((64, 96, 3), 120, np.uint8)
    halo = bloom.halo_from_glow(_glow(), 8, 2.5)
    out = bloom.apply_halo(base, halo)
    assert out.dtype == np.uint8 and out.shape == base.shape
    assert (out >= base).all()
    assert out[32, 48].max() > 120


def test_apply_halo_with_no_halo_changes_nothing():
    base = (np.arange(64 * 96 * 3) % 251).astype(np.uint8).reshape(64, 96, 3)
    out = bloom.apply_halo(base, np.zeros((16, 24, 3), np.float32))
    assert np.array_equal(out, base)


def test_a_picture_that_is_not_a_multiple_of_four_still_works():
    g = np.zeros((63, 97, 3), np.uint8)
    g[20:30, 40:50] = 255
    halo = bloom.halo_from_glow(g, 8, 1.5)
    assert bloom.apply_halo(np.zeros((63, 97, 3), np.uint8), halo).shape == (63, 97, 3)


def test_the_overlay_is_clear_where_the_part_itself_glows():
    g = _glow()
    rgba = bloom.halo_rgba(bloom.halo_from_glow(g, 8, 2.0), g)
    assert rgba.shape == (64, 96, 4)
    assert rgba[32, 48, 3] == 0                                   # on the lamp: leave the surface alone
    ring = rgba[32, 34:40, 3]                                     # just outside the lamp: light
    assert ring.max() > 0
    assert rgba[2, 2, 3] == 0


def test_the_overlay_without_a_glow_picture_has_the_halos_size():
    halo = bloom.halo_from_glow(_glow(), 8, 1.5)
    assert bloom.halo_rgba(halo).shape == halo.shape[:2] + (4,)


# ---------- the viewer's rules ------------------------------------------------------------------------------
def _bloomy(**kw):
    v = make_viewer("Y")
    v.actors = [MagicMock()]
    v._has_emissive = lambda: True
    v._split_visible = lambda: False
    v.message = MagicMock()
    v.rw = MagicMock()
    v._bloom_actor = MagicMock()
    v.bloom_on, v.emissive_on, v._emis_broken, v.mode = True, True, False, "surface"
    for k, val in kw.items():
        setattr(v, k, val)
    return v


@needs_stubs
def test_bloom_is_off_by_default():
    assert make_viewer("Y").bloom_on is False


@needs_stubs
def test_bloom_shows_only_in_the_shaded_look_of_a_glowing_model():
    assert _bloomy()._bloom_possible()
    assert not _bloomy(bloom_on=False)._bloom_possible()
    assert not _bloomy(emissive_on=False)._bloom_possible()
    assert not _bloomy(_emis_broken=True)._bloom_possible()
    assert not _bloomy(mode="matcap")._bloom_possible()
    assert not _bloomy(mode="emissive")._bloom_possible()
    assert not _bloomy(actors=[])._bloom_possible()
    v = _bloomy()
    v._has_emissive = lambda: False
    assert not v._bloom_possible()
    v = _bloomy()
    v._split_visible = lambda: True
    assert not v._bloom_possible()


@needs_stubs
def test_settings_are_remembered_and_the_halo_is_redrawn():
    v = _bloomy(bloom_on=False)
    v.settings = MagicMock()
    v.set_bloom(True)
    assert v.bloom_on is True
    v.settings.setValue.assert_any_call("bloom_on", "true")
    v.set_bloom_strength(2.5)
    v.set_bloom_size(0.07)
    assert (v.bloom_strength, v.bloom_size) == (2.5, 0.07)
    v.settings.setValue.assert_any_call("bloom_strength", 2.5)
    v.settings.setValue.assert_any_call("bloom_size", 0.07)
    assert v._bloom_shown is None                       # the old halo is dropped, a new one is made when the view rests


@needs_stubs
def test_a_model_without_an_emissive_map_says_so():
    v = _bloomy()
    v._has_emissive = lambda: False
    v.settings = MagicMock()
    v.set_bloom(True)
    assert "no emissive map" in v.message.emit.call_args[0][0]


@needs_stubs
def test_the_halo_is_hidden_when_bloom_stops_being_possible_and_only_made_once_the_view_rests():
    v = _bloomy()
    v._bloom_shown = None
    v._bloom_seen = None
    v._dragging = False
    v._bloom_busy = False
    v._bloom_view_key = lambda: ("a",)
    v._bloom_update = MagicMock()
    v._bloom_tick()                                      # the view just changed: remembered, no halo yet
    v._bloom_update.assert_not_called()
    v._bloom_tick()                                      # still the same a moment later: it rests, so make the halo
    v._bloom_update.assert_called_once()
    v._bloom_shown = ("a",)
    v._bloom_tick()                                      # already shown for this view: nothing to do
    v._bloom_update.assert_called_once()
    v._bloom_view_key = lambda: ("b",)                   # the camera moved
    v._bloom_tick()
    assert v._bloom_shown is None
    v.bloom_on = False
    v._bloom_shown = ("b",)
    v._bloom_tick()
    assert v._bloom_shown is None


@needs_stubs
def test_nothing_is_made_while_the_mouse_is_down():
    v = _bloomy()
    v._bloom_shown, v._bloom_seen, v._dragging, v._bloom_busy = None, ("a",), True, False
    v._bloom_view_key = lambda: ("a",)
    v._bloom_update = MagicMock()
    v._bloom_tick()
    v._bloom_update.assert_not_called()


@needs_stubs
def test_a_screenshot_is_left_alone_when_bloom_is_not_possible():
    v = _bloomy(bloom_on=False)
    arr = np.zeros((4, 4, 3), np.uint8)
    assert v._bloom_in_shot(arr, 1) is arr
