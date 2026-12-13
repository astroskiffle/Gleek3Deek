# Gleek3Deek v0.9.8

(In progress. Entries are added here as each change is made.)

## Fixed

- **Black paint and dark steel get a visible sun highlight in the shaded "PBR materials" view.** The shader added the sun's highlight to display values, so the 4% a black surface reflects showed as barely anything, where the path tracer and F3D show a clear soft highlight. For a surface that reflects little (its reflectivity below about 0.15, fading out by 0.45) the highlight is now added in linear light, as a real display shows it. Bright metals keep the plain sum and look as before.

- **Dark painted parts no longer look flat in the shaded "PBR materials" view.** VTK multiplies the finished colour of a part with a colour map by that map, after the lighting. The sky reflection and the sun highlight were multiplied too, so on black paint (colour about 0.1) they came out ten times too dim, and on a grey metal about half. The PBR shader now reads the colour map itself and uses it as the material's colour, and VTK's own multiply is dropped for those parts. Reflections and highlights on black parts are now as bright as the lighting says; light-coloured parts look as before.
- **Developer aid:** a file `pbr_debug.txt` beside the program (or the variable `GK_PBR_DEBUG`) with a value such as `sunlit`, `refl` or `nl` makes the shaded PBR view paint that one internal value. Nothing happens without it.

- **Depth, normal and similar control maps now keep cut-outs (leaves, fences, decals).** The code that skips see-through texture pixels named the colour map's sampler wrongly (`texture_0`; this VTK calls it `actortexture`), so the shader failed to compile and the maps quietly fell back to leaving cut-outs solid.

- **A path-traced screenshot can be cancelled.** A screenshot or copy of the path-traced view at a high sample count now shows a progress window (after the first 0.7 seconds) with the samples done, the time left and a Cancel button; Escape works too. Cancelling stops the render at the end of the current pass, saves nothing, and shows no save dialog. A single pass cannot be interrupted, so with a very heavy scene the stop can take a moment.

- **No more black patches in the path-traced view of glTF models with open ends.** A glTF material marked "double sided" (the telegraph pole's cross-arms have open ends you can see into) was rendered one-sided by the path tracer, so any back face you could see, such as the inside of the open end, came out black, but only from some angles. The path tracer now lights both sides for those materials, as the shaded view always did. Parts of a double-sided material are still merged, so big models stay quick to load.

- **Parts that share one material keep their own names.** A glTF/GLB split into named parts that all use one material (a scan cut into pieces, for example) showed every part with the first part's name and folder in the Parts list and the inspector, because parts were matched back to the file by their material. Parts are now told apart by their triangle count when the material is the same.

- **No more black lines along hard edges of glowing, double-sided parts in the path-traced view.** The path tracer gives a glowing double-sided surface a second, back-facing copy so it glows from both sides, and moves the two copies apart a hair. They were moved along each point's own normal, so at a hard edge (where a file keeps one point per face) the copies split open and the dark copy behind showed through as jagged black lines. Points at the same place now move together. Parts that only use black areas of a shared emissive map (a whole model with one material, of which only the sign glows) are no longer doubled at all, which also saves memory and time.
