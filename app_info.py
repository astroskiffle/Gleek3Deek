"""Application name and the About-box wording. Everything the About dialog shows comes from ABOUT."""

from __future__ import annotations




APP_NAME = "Gleek3Deek"


# ---------------------------------------------------------------------------
# About dialog text. EDIT FREELY: everything the About dialog shows comes from this block.
# ---------------------------------------------------------------------------
ABOUT = {
    "app_name": APP_NAME,
    "tagline": "A fast, minimal 3D asset viewer and manager.",
    "version": "0.9.5",                       # shown in the About dialog; update it for each release (leave empty to hide)
    # --- who made it
    "author_heading": "Created by",
    "author_name": "Mark Billson",
    "author_alias": "Astroskiffle",
    "author_note": "https://github.com/astroskiffle",                  # optional extra line, e.g. a website or contact address
    # --- legal
    "legal_heading": "Legal",
    "copyright": "Copyright (c) 2026 Mark Billson (Astroskiffle)",
    "legal_notice": "Provided as is, without warranty.",
    # --- licence and attributions
    "licence_heading": "Licence",
    "licence_intro": f"{APP_NAME} is open-source software released under the MIT Licence.",
    "licence_text": (
        "{copyright}\n\n"
        "Permission is hereby granted, free of charge, to any person obtaining a copy of this "
        "software and associated documentation files (the \"Software\"), to deal in the Software "
        "without restriction, including without limitation the rights to use, copy, modify, merge, "
        "publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons "
        "to whom the Software is furnished to do so, subject to the following conditions:\n\n"
        "The above copyright notice and this permission notice shall be included in all copies or "
        "substantial portions of the Software.\n\n"
        "THE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, "
        "INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR "
        "PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE "
        "FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR "
        "OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER "
        "DEALINGS IN THE SOFTWARE."),
    "third_party_heading": "Open-source attributions",
    "third_party_intro": f"{APP_NAME} is built with the following open-source projects:",
    # (name, licence, website). Check each against the version you ship.
    "third_party": [
        ("PySide6 / Qt for Python", "LGPL-3.0", "https://doc.qt.io/qtforpython-6/"),
        ("VTK (Visualization Toolkit)", "BSD-3-Clause", "https://vtk.org/"),
        ("NumPy", "BSD-3-Clause", "https://numpy.org/"),
        ("Assimp, via assimp-py (optional)", "BSD-3-Clause", "https://github.com/assimp/assimp"),
        ("Draco, via DracoPy (optional)", "Apache-2.0", "https://github.com/google/draco"),
        ("meshoptimizer, via the meshoptimizer package (optional)", "MIT", "https://github.com/zeux/meshoptimizer"),
        ("CadQuery (optional)", "Apache-2.0", "https://github.com/CadQuery/cadquery"),
    ],
    "third_party_note": "Each project remains under its own licence; see its website for the full terms.",
    "close_label": "Close",
}
