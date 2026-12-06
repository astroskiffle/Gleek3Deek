"""Shared colours for the dark interface, so panels do not each hard-code their own greys."""
BG = "#14181e"          # window and preview backgrounds
BORDER = "#2f3947"      # frames around thumbnails and previews
MUTED = "#8d99a8"       # secondary text
ACCENT = "#6aa8e8"


def frame_style() -> str:
    """A thin border for a picture or preview box."""
    return f"border:1px solid {BORDER}; background:{BG};"
