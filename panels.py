"""Gleek3Deek side panels and dialogs: materials and parts (textures, UV, mesh, measure, LOD), model info, scene and display options, export.

The code lives in panels_scene, panels_dialogs and panels_materials; this module re-exports all of it, so `from panels import ...` keeps working.
"""
from __future__ import annotations

from panels_scene import (
    InfoPanel,
    PartsList,
    SHOT_SCALES,
    ScenePanel,
    VIEW_CHANNELS)
from panels_dialogs import (
    BakeDialog,
    BatchRenameDialog,
    ExportDialog,
    LibraryCleanupDialog,
    TagsDialog,
    TransferDialog,
    UVGenDialog)
from panels_materials import (
    MaterialsPanel,
    TexturePreview,
    _px,
    _rgb_to_qimage,
    uv_need_text)
