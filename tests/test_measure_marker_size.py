import math
from viewer_measure import MARKER_PX, marker_world_size


def test_marker_stays_the_same_size_in_pixels():
    # perspective: the world size grows with the distance, so the pixel size does not change
    a = marker_world_size(MARKER_PX, 1.0, 30.0, 800)
    b = marker_world_size(MARKER_PX, 100.0, 30.0, 800)
    assert math.isclose(b / a, 100.0)
    view_h = 2 * 100.0 * math.tan(math.radians(15))            # world height the window shows at distance 100
    assert math.isclose(b / view_h * 800, MARKER_PX)


def test_parallel_markers_follow_the_scale():
    r = marker_world_size(MARKER_PX, 0.0, 30.0, 500, parallel_scale=10.0)
    assert math.isclose(r / (2 * 10.0) * 500, MARKER_PX)
