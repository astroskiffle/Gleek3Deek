# Gleek3Deek v0.9.8

(In progress. Entries are added here as each change is made.)

## Fixed

- **Black paint, rubber and plastic no longer look flat in the shaded "PBR materials" view.** The view reflected a small copy of the lighting image that had been squeezed into 0 to 1 and stored in 8 bits, so a studio softbox 450 times brighter than white was no brighter than a white wall. A surface that reflects about 4% of the light (black paint, rubber, plastic) could then never show more than dark grey, while F3D and the path tracer show a bright glint. For a lighting image with a real brightness range (the built-in presets and `.hdr` panoramas), the shader now reads the brightness back out of the reflection map and adds the colourless reflection in linear light, so a softbox gives a white glint and a wall a soft grey sheen. Metals keep their tinted reflection and look as before. Ordinary 0 to 1 pictures (JPG, PNG) have no brightness range to recover and are drawn as before, as are parts with no colour texture, which reflect the soft nine-number sky.
