# Gleek3Deek v0.8.9

(In progress. Entries are added here as each change is made.)

## New
- **Explode slider (Materials & parts → Parts).** Moves the parts of a model apart from its centre so you can look into an assembly; 0 % puts them back together. Works on every part including hidden ones, the selection outline follows, and Measure is turned off while the parts are apart. A **Style** choice (radial, or along X, Y or Z like a technical drawing) and **Keep parts from overlapping** (on by default) push apart parts whose boxes still overlap, using their real sizes, so a small part comes out of the shell around it. Picture only: exports and files are unchanged. New module `viewer_explode.py`.
- **Sharp edges (outline) with its own colour and crease angle** (Look menu, or Scene panel → Display). Draws only the creases and open borders of the model as a line, instead of every triangle edge like Edges over shaded. The angle (5° to 85°) and colour are adjustable and remembered; hidden parts are left out and the outline follows the explode view. New module `viewer_sharp.py`. The switch is not kept between models: every model opens without the outline (building it could freeze the app on a very dense model), while the angle and colour are remembered.
- **Outline only view modes** (View menu / Materials view combo). *See-through* discards the surface so only the sharp edges show; *Hidden lines* fills it with the background colour so back edges are hidden. Sharp edges follow the mode automatically and the fill follows background changes.
- **Turn model** (View menu). Quarter-turns about X, Y or Z for models saved with another up axis; remembered per file, followed by thumbnails and carried along by move, rename and copy. New module `turn.py`.
- **Part tree** in the Parts panel: parts hang under the file's own nodes (glTF/GLB, FBX, OBJ groups, Collada, ...), with group tick boxes, group selection and Expand/Collapse all. Flat files stay a plain list.
