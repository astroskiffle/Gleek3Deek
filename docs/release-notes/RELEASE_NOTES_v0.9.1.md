# Gleek3Deek v0.9.1

Version 0.9.1: Export animation (explode and turntable in one dialog, with a preview slider), path-traced fixes for fringes and tiled textures, and a faster UV view.

## New

- **Export animation** (File menu; replaces "Export turntable"). One dialog for a turntable, an explode, or both at once: explode start and end % (partial ranges), direction (radial, X, Y, Z), ease, still frames at each end, come-back-together loop, camera turn from 0 to 360 degrees, "frame the fully exploded model", frames, fps, size, GIF / MP4 / PNG frames, and the path tracer at Draft to Best with denoise. A **Preview slider** in the dialog shows any frame of the animation in the viewport before you export (the view is put back when the dialog closes). **Stagger parts** makes the parts set off one after another (outer or inner parts first). The **ground stays at its starting level** by default, so the model no longer seems to sink as parts move apart. A "Zoom out" option starts the shot as you have it framed (say, close in) and pulls the camera back as the parts move apart, ending on the fully exploded model. Command line: `--animate gif|mp4|png` with `--explode-from`, `--explode-to`, `--turn`, `--hold`, `--pingpong`, `--ease`, `--explode-style`, `--zoom-out`, `--stagger`, `--stagger-order`, `--moving-ground`. Path-traced explode frames move the parts inside the ray tracer's scene instead of rebuilding it for every picture (models whose parts are cut into pieces for exploding, and the cross-section view, still rebuild each frame).

## Fixed

- **Path-traced view: glTF texture tiling (`KHR_texture_transform`).** Models that tile a map through the extension (SheenWoodLeatherSofa.glb tiles its fabric 5 to 30 times) were drawn with each texture once, stretched. Each map's own tiling, offset and rotation is now applied, and parts that differ only in their tiling are no longer taken for one another or merged.
- **Path-traced view: fringes, leaves and other blended or cut-out parts.** The colour picture's own alpha channel is used for glTF parts marked BLEND or MASK even when the picture is a PBR property texture; the soft edge is made firmer so faint tips no longer add up to a pale band; and such parts are lit from both sides (they were black from behind).
- **Path-traced view: fabrics with no metallic setting are no longer metal.** A glTF fabric (sheen extension) that gives no `metallicFactor` and has no metallic map is treated as non-metal in the path tracer, where the glTF default had made the sofa's fringe a dark mirror of the room.
- **Path-traced view: `KHR_materials_specular` strength** now scales the highlight of plain surfaces (matte fabrics were too shiny).
- **Path-traced view: pale rim around fringes and cut-outs.** The model-versus-sky measurement ended inside a see-through strand, so the background colour (or a transparent PNG's alpha) bled into fringe edges even with a cushion behind. It now looks through to what lies behind.
- **Faster UV view.** The list of unique UV edges is worked out once per part (it was rebuilt on every change and is now about ten times quicker), only the edges and triangles on screen are drawn, dense layouts are drawn without anti-aliasing, and the picture is drawn on a worker thread so zooming and panning no longer block the window.
- **"xatlas – fast" in Generate UVs.** A new method in the dialog runs xatlas without chart rotation, which packs sooner at the cost of a somewhat looser layout. Automatic, xatlas and the box method are unchanged.
- **Test grid removed when the heatmap is switched off.** A part with UVs but no texture kept the test grid after the heatmap was set to Off; its texture is now cleared.
- **Transparent path-traced screenshots** carry no colour under clear pixels.

## Known

- The sofa leather (SheenWoodLeatherSofa.glb) shows a straight seam down the middle of its front panel in the path-traced view. It comes from that part's bump map (it is not the map's repeat or the roughness map) and appears to be caused by the part's very thin texture-coordinate strip there. It does not appear in the standard view.
- The part highlight is not shown in the path-traced view, and turntable frames do not include pins or measure overlays.
- The path tracer ignores a baked ambient occlusion map (it works out real occlusion), so a very dense fringe can look brighter than in the standard view.
- Test switches, off by default: `GLEEK_PT_NO_NORMALMAPS`, `GLEEK_PT_NO_NORMAL_TILING`, `GLEEK_PT_NO_ORM`, `GLEEK_PT_HARD_ALPHA`, `GLEEK_PT_TIMING` (the last also lists each part's transparency details).
