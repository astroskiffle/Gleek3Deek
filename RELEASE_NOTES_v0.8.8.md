# Gleek3Deek v0.8.8

(In progress. Entries are added here as each change is made.)

## New
- **Smoother edges (anti-aliasing options).** The viewport only used 4× MSAA, which smooths polygon outlines but not the edges of cut-out textures (leaves, fences), shader highlights or thin lines. **Look** now has: **Smooth edges (FXAA)** (on by default; a smoothing pass over the finished picture, changes at once, screenshots include it), **Smooth lines** (on by default; wireframe and edge overlays), **Graphics-card anti-aliasing (MSAA)** (Off, 2×, 4×, 8×; the window fixes it when it is made, so a change applies at the next start and the menu says so) and **Test anti-aliasing…**, which draws a test edge off screen at your MSAA level and tells you whether the graphics driver really delivered it. All are remembered; the two compare panes follow the first pane's FXAA and line smoothing. The render check pins FXAA off so its reference pictures stay valid. New module `viewer_aa.py`.
