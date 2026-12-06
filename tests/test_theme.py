import theme


def test_frame_style_uses_shared_colours():
    s = theme.frame_style()
    assert theme.BORDER in s and theme.BG in s


def test_stylesheet_has_no_leftover_tokens_and_uses_theme():
    import pytest
    pytest.importorskip("PySide6.QtWidgets")
    import main_widgets
    q = main_widgets.DARK_QSS
    if not isinstance(q, str):
        pytest.skip("mocked Qt")
    assert "@BG@" not in q and "@ACCENT@" not in q and theme.BG in q and theme.BORDER in q
