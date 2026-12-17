# Gleek3Deek v0.9.10

Presentation mode for clean full-screen viewing, texture export and import with a before/after preview, hand-tuned
per-part materials, a recent-files list, and preview/export for a model's own embedded glTF/GLB animations —
including flagging clips that animate a skeleton VTK can't re-skin.

## Added

- **Presentation mode (F11): just the model, full screen, no menu bar, status bar, folder tree or side panels.**
  Everything else about the viewer works exactly as before — the HUD and every key command (W/P/S/R, F12
  screenshot, next/previous model, path tracing and so on) still work, since presentation mode only hides the
  app's own chrome and makes the window full screen; it doesn't change the viewer itself. Esc leaves it (before
  anything else Esc would normally back out of), and it's also in the Panels menu for discoverability. Your
  normal panel layout, folder-tree preference and window size are never touched by turning it on or off — it's a
  pure overlay on top of whatever you had open, restored exactly as it was. `Gleek3Deek.exe` only; the console
  build (`Gleek3Deekc.exe`) has no window to present. `Gleek3Deek.exe path\to\model.ext --present` opens that
  model straight into presentation mode — `--present` works in either order with the file path, and is the one
  `-`-looking option that doesn't send the launch to the read-only command-line mode the way every other one does.

- **Export and import textures (Materials > Textures tab), no ComfyUI needed.** "Export textures…" saves every
  texture in the list as a full-resolution PNG in a folder you choose, named by its role and size (existing files
  are never overwritten). "Import texture…" replaces the selected texture with a picture from disk, on every part
  that uses it, in the right slot (base colour, normal, occlusion/roughness/metallic or emissive); "Revert import"
  puts it back. Neither touches your model file — only what Gleek3Deek shows, and what a later Export / convert of
  the model would include.

- **Recent files (Go menu), alongside recent folders.** `Go → Recent files` lists the last 10 models you opened,
  newest first, so you can jump straight back to a specific model without re-finding it in the gallery. Choosing one
  switches folder if needed and opens it; one that has moved or been deleted is greyed out with a message, like a
  missing recent folder.

- **Material (selected part), in the Parts tab.** Override colour, metallic and roughness by hand on one or more
  selected parts, with a Reset button to put back what they looked like as loaded. Always affects path-traced
  renders; in the shaded view it shows only when Environment → Surface lighting is set to "PBR materials". Slider
  changes are debounced so dragging doesn't rebuild the shader on every pixel.

- **Before/after preview on "Import texture…".** Picking a picture no longer applies it straight away — a dialog
  shows the part's current texture next to the picked one first, so a wrong pick is caught before it reaches the
  model. Apply or Cancel; "Revert import" still works afterwards as before.

- **Preview and export embedded glTF/GLB animations (Scene panel → Animation tab).** A file that carries its own
  animation clips (a walk cycle, a mechanism, a door) now lists each one as "Embedded: *name*" in the Animation
  dropdown; choosing one scrubs and plays it with the tab's existing Preview slider and Play button, posed by
  VTK's own glTF importer (no skinning or keyframe math of our own). Export now works for an embedded clip too,
  writing GIF/WebP/MP4/PNG frames the same way turntable and explode exports do — the shaded view only; a
  path-traced export of an embedded clip isn't supported (there's a notice if the path-traced view is on when
  you export). A clip that animates a rigged/skinned character is listed but greyed out instead: VTK's glTF
  importer can move the bones but can't re-skin the mesh to follow them, a real limitation of the library, so
  rather than silently previewing nothing we flag those clips up front. Models without embedded animation are
  unaffected; this doesn't touch FBX, USD or any other format.

## Fixed

- **`Ctrl+Q` (Quit) now works in presentation mode.** Qt only honours a menu action's keyboard shortcut while its
  menu is visible, and presentation mode hides the menu bar, so Quit's shortcut went quietly dead along with it.
  Registering the action on the window itself, not just the File menu, keeps it working either way.
