"""Shared colours for the dark interface, so panels do not each hard-code their own greys."""
BG = "#14181e"          # window and preview backgrounds
BORDER = "#2f3947"      # frames around thumbnails and previews
MUTED = "#8d99a8"       # secondary text
ACCENT = "#6aa8e8"


def frame_style() -> str:
    """A thin border for a picture or preview box."""
    return f"border:1px solid {BORDER}; background:{BG};"


# the rest of the palette used by the main stylesheet
PANEL = "#1b2028"
TEXT = "#d5dbe3"
SELECT_EDGE = "#34506f"
RAISED = "#252d38"
WELL = "#10141a"
HOVER = "#1c232c"
SELECT_BG = "#27486b"
DEEP = "#0b0e12"
TEXT_SOFT = "#aeb8c4"
LINK = "#4da3ff"
ACCENT_DARK = "#3d6fa5"
WELL_DARK = "#0e1116"
TEXT_BRIGHT = "#e6ebf1"
MUTED_2 = "#9aa5b2"
TEXT_BLUE = "#8fa8c6"
DANGER_BG = "#8e2a2a"
DISABLED = "#7c8794"
STEEL = "#6f86a3"
DISABLED_2 = "#5c6672"
BORDER_HI = "#3a4656"
PRESS = "#2f7de1"
RAISED_2 = "#232932"
BAR = "#161a20"
WHITE = "#ffffff"
DANGER_TEXT = "#f0b4b2"
TEXT_2 = "#e0e6ed"
TEXT_3 = "#c3cad4"
DANGER = "#c0504d"
MUTED_3 = "#9aa6b2"
BORDER_2 = "#3a424e"
BORDER_3 = "#2c3542"
RAISED_3 = "#1f2630"


def fill(qss: str) -> str:
    """Replace @NAME@ tokens in a stylesheet with the palette colours above."""
    for name, value in globals().items():
        if name.isupper() and isinstance(value, str) and value.startswith("#"):
            qss = qss.replace(f"@{name}@", value)
    return qss
