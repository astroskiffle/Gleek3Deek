# Gleek3Deek v0.8.5

## New
- **Occlusion and roughness maps follow the right UVs on tiled glTF materials:** VTK applies a colour map's texture transform (tiling) to the mesh's UVs, so a packed occlusion/roughness/metallic map without its own transform was drawn tiled too. The viewer now gives such maps their original coordinates back (SheenWoodLeatherSofa.glb cushions).
- **glTF parts are matched to their materials by triangle count:** when every material has the same base colour (SheenWoodLeatherSofa.glb), the loader used to pair them by position, but VTK returns the parts in a different order. That gave the sofa's fringe another part's occlusion map and made it solid. Matching by triangle count fixes it.
- **glTF opaque materials stay solid:** a material in OPAQUE mode (the glTF default) now ignores any stray alpha in its colour map, as the format says. Shortland.glb loaded see-through because of one. Cut-out textures and parts with a real opacity are unchanged.
- **Ambient occlusion maps:** a material's occlusion map (glTF `occlusionTexture`, OBJ `map_Ka` / `map_ao`, FBX) now darkens the ambient light of the environment in creases and crevices, and only that: the sun, the glow and reflections are untouched. **Look → Ambient occlusion map** turns it off and on, and Compare follows it. glTF occlusion maps that are a picture of their own were ignored before.
- **Emissive colour without a map:** a material that glows in a plain colour (a flame or an LED: glTF `emissiveFactor`, FBX `EmissiveColor`) now glows, and its strength (`KHR_materials_emissive_strength`) is honoured. Until now only emissive maps were shown. The Emissive view and the Emissive glow menu work for these too.

## Changed
- **Compare (Ctrl+K):** turning the emissive glow off or on, or changing its strength, now applies to both models, as the other look settings already did.

## Fixed
- **Dark glTF models with vertex colours:** a glTF part's vertex colours (`COLOR_0`) are multiplied into its colour map, and many models carry stray or baked ones, so such a model looked far darker than the same model as OBJ. They are now off for parts that have a colour map (**Look → Vertex colours on textured parts** turns them on; Compare follows it).
- **Blend materials that are really opaque:** a glTF material marked blend whose colour map is fully opaque is no longer drawn in the see-through pass, which let its parts show through one another when Respect transparency was on.
- **OBJ emissive maps:** the emissive map of an OBJ (`map_Ke`) was rejected by VTK and never glowed. It is attached properly now.
