# Gleek3Deek v0.8.10

(In progress. Entries are added here as each change is made.)

## New
- **USD files (`.usd` `.usda` `.usdc` `.usdz`) open.** Assimp has no USD reader, so these never opened before. Gleek3Deek's own reader (`usd_reader.py`, using Pixar's `usd-core`: `pip install usd-core`) loads every visible mesh as a part with the scene's transforms, texture coordinates, normals, display colours and the UsdPreviewSurface colour, opacity and colour map, also from inside a .usdz package. Z-up scenes are turned to Y-up. Not read: subdivision, point instancers, curves, skeletons, animation, MaterialX. The `.exe` does not bundle `usd-core`; use a source install for USD.
- **Explode: "Split parts into pieces" is a plain two-state box.** It was three-state (the partly ticked state meant automatic and looked disabled). It now shows what is happening: ticked automatically for models with fewer than 30 parts, and ticking or unticking it chooses for the open model only; the next model starts automatic again.
- **Sharp edges now hide the lines behind the model**, like Edges over shaded. They used to show through the whole model (a depth offset 66000 times the depth buffer's smallest step pulled every line in front of the surfaces). Now each line is nudged toward the camera by a small distance in the world (0.3 % of the model's size), worked out from the clipping range, so only the lines on surfaces you can see are drawn and the model reads as solid. See-through mode still shows every line. A graphics card that refuses the shader falls back to a plain depth offset with a message.
- **Sharp edges follow the cross-section.** The outline is now cut away by the section plane together with the surface (it used to keep drawing the lines of the removed half), and it keeps hiding lines behind the visible surfaces inside the cut.

## USD materials and colours (fix)
USD files that arrived grey now keep their colours and textures:
- A mesh whose faces use different materials (GeomSubset bindings, as 3ds Max and Blender write them) is split into one part per material.
- Texture coordinates are found under any name (`map1`, `UVMap`, …), including the one the material's reader names; UsdTransform2d is applied.
- A colour map's `scale` (multiply tint) is applied; a black-based material with an emissive map shows that map.
- Vertex colours read through a UsdPrimvarReader in the material are used.
- Omniverse OmniPBR (MDL) materials: colour, tint, albedo map, opacity.
- USD built-in shapes (Cube, Sphere, Cylinder, Cone, Capsule, Plane) now load; files made only of these, such as Omniverse scenes, used to report "no meshes".
- USD point clouds (UsdGeomPoints) are drawn as one ball per point, sized by `widths`, in the point's display colour.
- USD point instancers (PointInstancer) are expanded: each prototype is placed once per instance. When the instances would exceed 8 million triangles they are thinned evenly (override with the GLEEK_USD_INSTANCE_TRIS environment variable). Files that are animated are read at their start time.
- FBX: a material's normal map is now used (it was ignored), so FBX surfaces shade like their glTF twins instead of showing banded seams under the environment. Also fixed a latent bug where the mesh given to VTK's tangent filter pointed at freed memory (garbage indices, possible crash) when a normal-mapped OBJ/FBX was loaded.
- FBX: the material's ReflectionFactor (the glTF metallicFactor) now scales the metallic map, so a non-metal such as the glowing mushroom no longer shows patchy reflections under the environment.
- Folder tree: a horizontal scrollbar appears when deeply nested or long names are wider than the panel.
- The folder tree hides itself while a model is open (edge button or Ctrl+Shift+B brings it back; the choice is remembered) and returns in the gallery.
- UV tab: a new Heatmap choice, 'Test grid (squares)', puts a coloured, labelled grid on the model to show stretch, uneven texel density, mirrored or rotated islands and seams; the square count is adjustable, with an option for equal physical size on every part.
- MatCaps now show the pure material: the colour map no longer tints them (its transparency still cuts out), normal maps still apply, and Look > 'Tint MatCaps with the colour map' brings the old look back.
- Transparent surfaces (glass) get a faint Fresnel edge glow so they can be seen; Look > 'Edge glow on transparent surfaces' (on by default). Fully transparent FBX glass shows its rim.
- Export: save the selected parts (or every part) as separate files, one per part, from the Export dialog or the Parts list's right-click menu. Nothing is simplified; materials and full-size textures are kept (GLB embeds them, OBJ files share one textures folder); parts can stay in place, be centred, or stand on the origin. Exploded views are exported at rest.
- OBJ import: the empty first part that vtkOBJImporter opens before a file's first 'usemtl' is no longer shown (it had no faces).
- Measure markers keep one size on screen (10 px across) however far you zoom or how big the model is, so they no longer swamp small objects.
- F now frames what you are working on: the measure points while measuring, else the selected parts, else the whole model. Home (or Shift+F) always frames the whole model; both are in the View menu.
- Esc now backs out one level: it leaves Measure mode first, then unselects the selected parts, and only then returns to the gallery.
- Ctrl+Z while measuring takes the last measure point away (the Edit menu says 'Undo measure point'); otherwise it undoes file changes as before.
- The numeric views (1-7: front, back, left, right, top, bottom, iso) now frame what you are working on, like F: the measurement, else the selected parts, else the whole model. R always shows the whole model from the front.
- Auto-orbit (O) turns at a steady rate in real time (it sped up and slowed down when a frame was slow) and, with the horizon locked, keeps the horizon level so the spin cannot drift into a tilt.
- Notes (phase 1): the Materials panel has a new Notes tab for review comments on the open model. Add a note (optionally about the selected part, which is re-selected when you click the note), reply in a thread, resolve or reopen, edit and delete; filter Open / Resolved / All. Notes are kept in a plain JSON file beside the model (`robot.glb.g3dnotes.json`, or in the library's `notes` folder if the model's folder is read-only); nothing is written into the model. Saving merges by note id, so two copies of a file can both gain notes. Renaming or moving a model in the app moves its notes file with it, and the gallery card shows an orange count badge for open notes (a green tick when all are resolved).
- Materials panel: the UV tab scrolls inside itself, so the panel no longer needs as much height; the Parts buttons (and every other tab's buttons) stay on screen.
- Notes (phase 2): pins. Write a note (or select one), click 'Pin on model', click the model: the note gets a numbered pin (orange = open, green = resolved, blue = the selected note). Pins stay a constant size on screen, stay on their part when parts are exploded, and hide with it. Click a pin in the view to jump to its note; 'Show in view' returns to the camera view the pin was placed from; 'Remove pin' takes it off. Esc cancels pin placement.
- Notes: 'About selected part' no longer blocks adding a note when no part is selected (the note is added without a part).
- Notes tab: you can click parts in the 3D view to select them while the Notes tab is showing (it was Parts-tab only), and the tab shows which part is selected.
- Notes tab: the place to type is now obvious: a 'Write a note' heading, a blue-framed box (brighter when it has the cursor) straight under the list, placeholder 'Type your note here…', an accented Add note button, and the cursor is in the box when the tab opens and after each note. Clicking Add note with nothing typed puts the cursor in the box. The thread view is flat and labelled so it is not mistaken for the input.
- Notes list: each pinned note starts with a round badge showing its pin number (orange open, green resolved), the same number as on the model; notes without a pin have no badge.
- Fix: after clicking a pinned note (which selects its part), Ctrl+click on that part in the view now deselects it, as it does for a part you clicked yourself.
- Fix: Ctrl+click on empty space now also clears a part selection made by clicking a note.
- Show note pins: a View-menu item and a 'Show pins' box in the Notes tab hide or show every pin in the viewport (the notes and numbers are kept; the choice is remembered; placing a new pin turns them back on).
- Notes (phase 3): Export report… in the Notes tab saves the notes as a self-contained HTML page (with a picture of each pin's view, an overview, replies and status; it prints to PDF), as text-only HTML, as Markdown for pasting into a ticket, or as JSON. E-mail… saves the HTML report, opens the folder and a new e-mail with the subject and a short body, ready for you to attach the file. Resolved notes can be left out.
