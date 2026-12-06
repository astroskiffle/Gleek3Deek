import numpy as np
from analysis_uv import uv_grid_rgb, UV_HEAT_MODES


def test_grid_image_shape_and_square_count():
    img = uv_grid_rgb(8, 256)
    assert img.shape == (256, 256, 3) and img.dtype == np.uint8
    # alternating squares differ in brightness: the centres of neighbouring squares are not the same colour
    a, b = img[16, 16], img[16, 48]
    assert not np.array_equal(a, b)
    # the grid changes with the number of squares
    assert not np.array_equal(uv_grid_rgb(4, 256), img)


def test_grid_is_a_heat_mode_and_count_is_clamped():
    assert "grid" in dict(UV_HEAT_MODES)
    assert uv_grid_rgb(0, 64).shape[0] == 64 and uv_grid_rgb(500, 64).shape[0] >= 64
