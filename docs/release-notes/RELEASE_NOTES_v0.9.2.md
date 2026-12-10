# Gleek3Deek v0.9.2

Version 0.9.2: the Animation tab in the Scene panel (with Shape, WebP and length in seconds), default materials for CAD and other plain meshes, and path-traced fixes for black patches and clamped textures.

## New

- **The animation settings moved into the side panel.** *File → Export animation…* now opens the **Animation** tab of the Scene panel (the existing scene controls are on its **View** tab) instead of a floating window, so the viewport stays clear while you preview. Settings are remembered between sessions and the sections fold away. The **Preview** slider has a **Play** button that loops the preview at the frame rate; touching the viewport, leaving the tab or opening another model puts the view back. Export is a button on the tab.

- **Export animation: animated WebP.** A new format beside GIF, MP4 and PNG frames. It keeps smooth shading without GIF's 256-colour banding, makes a much smaller file, can hold a transparent background, and needs neither ffmpeg nor an extra package (it uses the WebP encoder that comes with Qt). Command line: `--animate webp`.
- **Export animation: length in seconds.** The dialog has a *Length* box tied to *Frames* and *Frames per second*: change any one and the others follow (within 8 to 360 frames). Command line: `--duration SEC`.
- **Export animation: time estimate for path-traced exports.** The dialog shows roughly how long the render will take, worked out from how fast earlier path-traced exports ran on your computer (it appears after your first one), and the progress bar shows the time left.
- Fixed: the animation preview now honours *Frame the fully exploded model* (only the export did before), so the preview matches the export.
- Fixed: dragging the preview slider off its start position no longer flashes the fully exploded picture for a moment (the first picture was measuring the end framing on screen).
- New: **Shape** for animations (16:9, 4:3, 1:1, 4:5, 9:16). The pictures are cut from the middle of the viewport, and an outline over the viewport shows what is kept, so the exported shape no longer depends on the side panel's width. Command line: `--aspect`.
- Fixed: the frame outline (and any running preview) now goes away when you switch to another panel such as Materials or Environment, not only when you leave the Animation tab.
- Fixed: black patches on path-traced CAD models (IGES, BREP, STEP) and on STL and PLY meshes. Surfaces from files with no material are now lit from both sides, so faces that point the wrong way no longer go black, and vertices with no usable normal are repaired.
- New: **Default material** in the Parts tab (and `--default-material` on the command line) for parts that came with no material: bead-blasted aluminium, satin plastic, matte powder-coat and gloss enamel with a clear coat, all chosen to render cleanly with the AI denoiser. CAD files now open as aluminium by default (choose "As loaded" for the old look).
- Fixed: path-traced textures that the file asks to clamp at their edges were tiled instead (the Khronos logo repeating over the back of ChronographWatchAlpha0286.glb, and the clasp label). The path tracer now follows the glTF sampler's wrap mode (clamp or mirror; repeat stays the default).
