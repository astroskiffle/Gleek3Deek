# Gleek3Deek v0.9.12

(In progress. Entries are added here as each change is made.)

## Fixed

- **Exported GLB/OBJ files lost glass transparency and double-sided materials.** The viewport and the Mitsuba
  path tracer both already render a part's glass/cutout transparency (via a shader effect) and double-sided
  lighting correctly, using `_alpha_mode` and `_double_sided` flags the glTF/GLB loader records on each part at
  import time -- but the exporter never looked at either flag, so re-exporting a model (as GLB or OBJ) silently
  turned every glass, window or alpha-cutout part opaque and single-sided, even though it still looked correct
  inside Gleek3Deek itself. `material_from_actor` now carries both flags through, and `write_glb_scene` writes
  `alphaMode`/`doubleSided` from them (falling back to the old reduced-opacity heuristic only when a part has no
  such flag at all, e.g. non-glTF sources). Verified against a real 58-material glTF model with glass and
  alpha-cutout parts: every BLEND/MASK and double-sided material now round-trips through export correctly.
