# Gleek3Deek v0.8.11

(In progress. Entries are added here as each change is made.)

## New

## New

- **Path-traced view (optional, NVIDIA RTX).** *Look → Path-traced view* draws the model with a ray tracer on your graphics card: real reflections, soft panorama light and glowing emissive parts. It is quick and denoised while you move and refines when you stop (grain left in glass shadows is cleaned up in the final picture too). It needs the Mitsuba package (`install_raytracing.bat` or `pip install mitsuba`) and an NVIDIA card; without them nothing changes and the menu item says what is missing. The path-traced view follows the Environment panel: ambient colours or panorama light, the sun with real shadows, the ground floor (a large round sheet with a soft rim), exposure and tone curve, and the skybox or background behind the model (drawn from the panorama at full resolution, with *Sky blur* as in the normal view). See-through parts are real glass in the path-traced view (reflections, light passing through, tint by opacity; closed shells such as bottles bend the light) and cut-out textures keep their edges. The Measure panel's cross-section cuts the model in the path-traced view too (real light inside the cut, with the yellow cut outline when you look at the cut face). *Look → Path-traced quality* (Draft, Good, High, Best: 64 to 512 samples, the same counts as the turntable) lets a slower card stay responsive while you set up the view; Best is the default and the old behaviour. `F9` turns the path-traced view on and off and `N` the denoiser. A *Denoise* switch sits under the quality levels, and a denoiser that cannot run is reported in the status bar (it used to switch itself off silently). Moving the sun or changing the sky no longer rebuilds the whole scene: the light is changed in place, so dragging the sun in the path-traced view is much quicker. Export turntable renders path-traced frames while the view is on (with a quality choice). The path-traced view measures which pixels are model and which are sky, so the background colour, the full-resolution panorama sky with *Sky blur*, and transparent screenshots all work. Save and Copy screenshot capture the path-traced picture while the view is on (256 samples per pixel, 512 when the scene has glass, at the screenshot scale, with a last clean-up pass for stray dots and a grain-only denoise for shadows seen through glass). Parts coloured only by vertex colours (USD display colours, PLY, coloured OBJ) keep those colours in the path-traced view. First version: view only (pins, measure markers and highlights are hidden while it is on), single view and perspective camera only.

## Changed

- Behind the scenes: every on/off setting is now read through one shared helper (`settings_util.setting_bool`) instead of 40 copies of the same line, so a saved value is always interpreted the same way.
- The greys and borders used by the Notes, AI, Environment and MatCap panels now come from one shared `theme.py`, so the panels match each other (the preview and thumbnail frames are now the same colour).
- The main stylesheet now takes its whole colour palette from `theme.py` (the result is identical, so nothing looks different), meaning a future colour change is made in one place.

## Fixed

- **Textures lost after a UV heatmap or test grid.** Putting the colour map and emissive map back after the heatmap or test grid failed silently (VTK only accepts them flagged sRGB at that moment), so DamagedHelmet lost its glow ("no emissive map") and its colour texture until it was reopened. They are now restored correctly, and the same fix covers undoing an AI texture change. A glow wrongly marked as rejected by the GPU while a heatmap is up is also given another try.
