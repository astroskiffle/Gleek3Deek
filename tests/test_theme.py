import theme


def test_frame_style_uses_shared_colours():
    s = theme.frame_style()
    assert theme.BORDER in s and theme.BG in s
