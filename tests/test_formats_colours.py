import numpy as np

import formats


def test_all_black_vertex_colours_are_stray():
    assert formats.colours_all_black(np.zeros((5, 4), np.uint8))
    assert formats.colours_all_black(np.array([[0, 0, 0, 255], [0, 0, 0, 0]], np.uint8))      # whatever the alpha
    assert not formats.colours_all_black(np.array([[0, 0, 0, 255], [0, 3, 0, 255]], np.uint8))
    assert not formats.colours_all_black(np.zeros((0, 4), np.uint8))
    assert not formats.colours_all_black(None)
