# Gleek3Deek v0.8.8

(In progress. Entries are added here as each change is made.)

## New
- **Smoother edges (anti-aliasing options).** The viewport only used 4× MSAA, which smooths polygon outlines but not the edges of cut-out textures (leaves, fences), shader highlights or thin lines. **Look** now has: **Smooth edges (FXAA)** (on by default; a smoothing pass over the finished picture, changes at once, screenshots include it), **Smooth lines** (on by default; wireframe and edge overlays), **Graphics-card anti-aliasing (MSAA)** (Off, 2×, 4×, 8×; the window fixes it when it is made, so a change applies at the next start and the menu says so) and **Test anti-aliasing…**, which draws a test edge off screen at your MSAA level and tells you whether the graphics driver really delivered it. All are remembered; the two compare panes follow the first pane's FXAA and line smoothing. The render check pins FXAA off so its reference pictures stay valid. New module `viewer_aa.py`.

- **Tools → Performance check…** Times the frames of the model on screen (a short camera orbit, each frame waited for), with FXAA off, with the ground, shadow, grid, axes and info panel hidden, and with the model far away so it covers only a few pixels, and reports the part and triangle counts, the graphics card and what the time depends on: per-pixel work (shaders, anti-aliasing, window size) or geometry (parts and triangles). The camera and all settings are put back afterwards. New module `viewer_perf.py`.

## Changed
- **Smoother dragging.** FXAA (a full-screen pass) is left out while you drag the camera and comes back when the view rests, and the model's mappers are marked static, so VTK no longer checks the geometry for changes every frame. Pictures are unchanged (the render check matches all 29 references).

