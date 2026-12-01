"""The GPU check's picture comparison (numpy only; the rendering itself needs a graphics card and is run by hand)."""
import numpy as np

import gpucheck


def _pic(seed=0, h=60, w=80):
    rng = np.random.default_rng(seed)
    base = rng.integers(40, 200, size=(h, w, 3)).astype(np.uint8)
    return base


def test_identical_pictures_match():
    a = _pic()
    r = gpucheck.compare_images(a, a.copy())
    assert r["ok"] and r["mean"] == 0 and r["frac"] == 0


def test_tiny_noise_is_allowed():
    a = _pic()
    b = np.clip(a.astype(np.int16) + np.random.default_rng(1).integers(-2, 3, a.shape), 0, 255).astype(np.uint8)
    assert gpucheck.compare_images(a, b)["ok"]


def test_a_changed_region_fails():
    a = _pic()
    b = a.copy()
    b[10:40, 10:50] = 255 - b[10:40, 10:50]
    r = gpucheck.compare_images(a, b)
    assert not r["ok"] and "differs" in r["reason"]


def test_a_uniform_shift_fails_on_the_mean():
    a = _pic()
    b = np.clip(a.astype(np.int16) + 12, 0, 255).astype(np.uint8)
    assert not gpucheck.compare_images(a, b)["ok"]


def test_size_mismatch_is_reported():
    r = gpucheck.compare_images(_pic(h=60), _pic(h=61))
    assert not r["ok"] and "size differs" in r["reason"]


def test_blank_detection():
    assert gpucheck.is_blank(np.full((20, 20, 3), 30, np.uint8))
    assert not gpucheck.is_blank(_pic())


def test_diff_image_is_three_panels_wide():
    a, b = _pic(), _pic(1)
    d = gpucheck.diff_image(a, b)
    assert d.shape == (60, 240, 3)
    assert gpucheck.diff_image(a, _pic(1, h=50, w=70)).shape == (50, 210, 3)


def test_case_names_are_unique_and_have_setups():
    names = [c[0] for c in gpucheck.CASES]
    assert len(names) == len(set(names)) and all(callable(c[2]) for c in gpucheck.CASES)


def test_thumbnail_cases_are_listed():
    names = [c[0] for c in gpucheck.CASES]
    assert {"thumb_studio", "thumb_plain", "thumb_opaque"} <= set(names)
