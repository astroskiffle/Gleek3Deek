# Gleek3Deek user guide

The full details behind the [README](README.md): controls, every panel and tool, the command-line mode, supported formats and troubleshooting. If you are new, start with the [quick start](QUICKSTART.md), then come back here when you want to know how something works.

## Contents

- **Getting started**
  - [Quick start (from source)](#quick-start-from-source)
- **Controls**
  - [Controls](#controls)
- **Your library**
  - [Managing files from the gallery](#managing-files-from-the-gallery)
  - [Copying and moving folders](#copying-and-moving-folders)
  - [Making a new folder](#making-a-new-folder)
  - [Showing the sub-folders too](#showing-the-sub-folders-too)
  - [Searching sub-folders, Show in Explorer and Duplicate here](#searching-sub-folders-show-in-explorer-and-duplicate-here)
  - [Renaming folders](#renaming-folders)
  - [Deleting folders](#deleting-folders)
  - [Favourite and recent folders, and recent files](#favourite-and-recent-folders-and-recent-files)
  - [Tags, colour labels, ratings and smart folders](#tags-colour-labels-ratings-and-smart-folders)
- **Viewing**
  - [Side panels (a collapsible drawer on the right)](#side-panels-a-collapsible-drawer-on-the-right)
  - [Material views, textures and parts](#material-views-textures-and-parts)
  - [Review notes and pins](#review-notes-and-pins)
  - [Scene settings (ground, camera, display, screenshots)](#scene-settings-ground-camera-display-screenshots)
  - [Environment (sky, lighting, shadow)](#environment-sky-lighting-shadow)
  - [MatCap editor and presets](#matcap-editor-and-presets)
  - [Split compare (MatCap vs normal shading)](#split-compare-matcap-vs-normal-shading)
  - [Compare two models side by side](#compare-two-models-side-by-side)
  - [Model info panel](#model-info-panel)
- **Inspecting**
  - [UV inspection](#uv-inspection)
  - [Texture audit and mesh diagnostics](#texture-audit-and-mesh-diagnostics)
  - [Measurements and cross-section](#measurements-and-cross-section)
  - [LOD preview (simplification)](#lod-preview-simplification)
- **Output and automation**
  - [Export / convert and mesh simplification](#export--convert-and-mesh-simplification)
  - [Reference sheets for AI 3D tools](#reference-sheets-for-ai-3d-tools)
  - [Control maps for AI image tools](#control-maps-for-ai-image-tools)
  - [AI render with ComfyUI (the AI panel)](#ai-render-with-comfyui-the-ai-panel)
  - [AI actions and texture editing](#ai-actions-and-texture-editing)
  - [Command-line mode](#command-line-mode)
  - [Render mode (command line)](#render-mode-command-line)
  - [AI assistant access (MCP server)](#ai-assistant-access-mcp-server)
  - [Visual search](#visual-search)
- **Reference**
  - [Supported formats](#supported-formats)
  - [Building the Windows .exe](#building-the-windows-exe)
  - [Troubleshooting](#troubleshooting)
  - [Project layout](#project-layout)
  - [Running the tests](#running-the-tests)
  - [About dialog](#about-dialog)

## Quick start (from source)

You need **Python 3.10 – 3.13** (3.9 may also work, depending on the VTK wheel available for your platform).

**Windows:** double-click `run.bat`

**macOS / Linux:**
```bash
./run.sh
```

On first launch the script creates a private `.venv` folder, installs the dependencies, then starts the app. Later launches start immediately.

You can also pass a folder or a model file:
```bash
./run.sh path/to/models
run.bat C:\Models\chair.glb
```

### Manual install

```bash
pip install -r requirements.txt
pip install assimp-py      # optional: FBX / DAE / LWO / 3DS
pip install DracoPy meshoptimizer   # optional: Draco / Meshopt compressed GLB
python main.py
```

## Controls

**Gallery**

| Action | Input |
|---|---|
| Open an asset | Double-click a card or a file in the tree |
| Go to a folder | Type or paste a path in the address bar at the left of the toolbar and press Enter (`Alt+D` jumps there). A file path opens that file. The bar turns red if the path does not exist. The **↑** button goes to the parent folder (`Alt+Up`) |
| Search | Type in the search box (matches name and extension) |
| Sort | Drop-down: name, date, size or type |
| Card size | Slider at the right of the toolbar (remembered) |
| Rate, colour-label or tag the selected files | `Ctrl+1`…`5` (`Ctrl+0` clears), right-click → **Colour label**, `Ctrl+T` (see *Tags, colour labels, ratings and smart folders*) |
| Favourite and recent folders, and recent files | **Go** menu, or right-click a folder in the tree or the file list |
| Select several files | `Ctrl` / `Shift` + click |

**Viewer**

Everything the viewer does is in the menu bar as well as on keys: **View** (how the surface is drawn: shaded, albedo, normals, wireframe, points, MatCaps; then camera, background, axes, grid, model info, UV layout, thumbnail settings), **Look** (transparency, edges, split compare, environment and lighting presets) and **Tools** (Generate UVs, Bake colours, compare side by side, the AI hand-offs). While you are in the gallery the viewer's items are greyed out.

| Action | Input |
|---|---|
| Orbit / Zoom / Pan | Left / Right / Middle mouse drag (scroll also zooms). Orbit is a turntable by default; press `H` for free rotation |
| Previous / next model in the folder | `←` / `→` (or the ‹ › buttons) |
| Auto-orbit turntable | `O` (a steady speed in real time, with the horizon kept level while it is locked; pauses while you drag; speed is in the **View** menu) |
| Cycle background | `B` (more options, including a custom colour, in the **View** menu) |
| Axes gizmo on/off | `A` |
| Perspective / orthographic | `C` |
| Standard views | `1` Front, `2` Back, `3` Right, `4` Left, `5` Top, `6` Bottom, `7` Isometric. Like `F`, they frame what you are working on (the measure points, else the selected parts, else the whole model); `R` shows the whole model |
| Z-up model fix | `U` (remembered per file; also fixes its thumbnail) |
| Transparency on/off | `T` (on by default: a material's own transparency is shown, for models that have any). Leaf-style textures, whose transparency is a hard mask, are drawn with crisp edges and fully opaque, as in other viewers; with `T` off everything is solid |
| Save screenshot | `F12` (2x resolution PNG, without the gizmo) |
| Copy screenshot | `Ctrl+C` |
| Wireframe / points / shaded | `W` / `P` / `S` (`W` and `P` again return to shaded) |
| Cycle MatCaps | `M` (Frosted Glass, Goosh, RealSkin, Glossy, then normal shading) |
| MatCap editor | `E` (or **Panels → MatCap**) |
| Environment on/off | `L` |
| Model info panel | `I` (or **View → Model info**; remembered) |
| Scene settings panel | `Shift+G` (or **Panels → Scene**) |
| Hide/show the whole side panel | `Ctrl+B` (or the arrow on the right edge) |
| Presentation mode: just the model, full screen, no menu/status bar/folder tree/panels | `F11` (or **Panels → Presentation mode**). Esc leaves it, before anything else Esc would back out of; every other key command keeps working while it is on. `Gleek3Deek.exe path\to\model.ext --present` opens straight into it |
| Cycle material view: shaded, albedo, normals, emissive (when the model has an emissive map) | `V` |
| Reference sheet for AI 3D tools (Meshy, Tripo, Rodin, Luma) | `Shift+F12` (or **Tools → Reference sheet…**) |
| Control maps for AI image tools (depth, normal, Canny, lines, part IDs) | `Ctrl+F12` (or **Tools → Control maps for AI image tools…**) |
| AI render with ComfyUI (opens the AI panel) | `Ctrl+Shift+F12` (or **Panels → AI**) |
| UV layout beside the model | `Shift+U` (or **View → UV layout beside the model**) |
| Measure between points (Measure tab) | `Shift+R` |
| Path-traced view on / off (NVIDIA RTX) | `F9` (or **Look → Path-traced view**) |
| Path-traced denoiser on / off | `N` (while the path-traced view is on; or **Look → Path-traced quality → Denoise**) |
| Wireframe of the part chosen in the UV tab | `Q` |
| Split compare (MatCap on one side, normal shading on the other) | `D` (hide/show, keeps its position) |
| Split style: vertical, horizontal, diagonal | `Shift+D` |
| Compare two models side by side (start / stop) | `K` (in the gallery: `Ctrl+K` with 2 files selected, or one file in each pane) |
| Link or unlink the two cameras while comparing | `Shift+K` |
| Materials & parts panel | `Shift+M` (or **Panels → Materials**) |
| Ground grid on/off | `G` |
| Frame what you are working on, keeping your angle: the measure points while measuring, else the selected parts, else the whole model (the status bar says which) | `F` |
| Frame the whole model, whatever is selected | `Home` or `Shift+F` |
| Lock the horizon (turntable) / free rotation | `H` (on by default) |
| Edges over shaded | `Shift+W` |
| Save / return to a camera view (1–3) | `Ctrl+Shift+1…3` / `Alt+1…3` |
| Export / convert | `Ctrl+E` (or **File → Export / convert…**) |
| Keyboard shortcuts (every binding, grouped, read from inside the app) | `?` (or **Help → Keyboard Shortcuts…**) |
| Watch the open file for changes | **File → Watch open file for changes** (off by default; see *Watch for file changes*) |
| About | `F1` (or **Help → About**) |
| Open folder | `Ctrl+O` (**File → Open folder…**) |
| Environment settings | `Shift+L` (or **Panels → Environment**) |
| Cycle built-in lighting presets | `Ctrl+L` (or **Look → Lighting preset**) |
| Rotate the lighting and sky | `Shift` + right-drag in the viewer (with the environment on) |
| Reset camera: the front view of the whole model | `R` |
| Undo the last measure point (while measuring; otherwise undo a file rename or move) | `Ctrl+Z` |
| Hide or show the folder tree on the left (it hides itself while a model is open) | `Ctrl+Shift+B` (or the arrow on the left edge) |
| Back out one step: leave Measure mode, then cancel pin placement, then unselect the selected parts, then close the viewer | `Esc` (the ✕ button closes the viewer at once) |

## Related files and the preview pane

Three buttons in the gallery toolbar (all remembered between runs; **Preview** is the window-with-a-side-panel icon next to the side-by-side icon at the top):

- **Related files** also shows the files that sit next to your models: pictures (`.jpg .jpeg .png .webp .gif .bmp .tga .tif .tiff`), `.mtl`, `.json` and `.bin`. Pictures get a real thumbnail in a photo-print frame with the extension in its lower strip (models have no frame); the others a coloured page icon. Everything that works on models only (the model count, Left/Right stepping in the viewer, compare, the contact sheet, thumbnails) still ignores them. Double-click a related file to open it with its default app. Rename, copy, cut, delete, drag and drop, tags, colours and ratings work on them as on models. Other kinds of file (`.mp4`, `.mp3`, `.exe`, spreadsheets …) are never shown.
- **Preview** (the window-with-a-side-panel icon next to the side-by-side icon, or `F4`) opens a pane to the right of the gallery that shows the selected file without opening it in the viewer: a picture (an animated GIF plays), the start of a `.mtl` or `.json` text, the size of a `.bin`, or a model's thumbnail. Under it an information panel says **what the file type is** (for example that a `.lwo` is a LightWave object and a `.mtl` is the material library of a Wavefront `.obj`) and how Gleek3Deek opens it; the **properties** (size, modified and, where the system records it, created date; a picture's dimensions, format and transparency); its **library data** (star rating, colour and tags, each tag as a small pill); **contents** read from the file (vertex and triangle counts for OBJ, STL and PLY, meshes / materials / animations for glTF, the materials in an `.mtl`); and the **related files**: what a model uses (its `.mtl` and textures) and what uses a texture, `.mtl` or `.bin`. Rating, colour and tag changes show at once.
- **Details** (`F7`) shows the same files as rows instead of thumbnails: Name, Type, Size, Modified, Rating and Tags (each tag as a small pill, with a "+N" pill for however many don't fit the column). Click a heading (Name, Type, Size, Modified) to sort, click again to reverse; drag a heading's edge to resize a column (the widths are remembered). In two-pane mode the Details button and `F7` work on the pane you last clicked, so one pane can show thumbnails while the other shows Details (each pane remembers its own view). Selection, drag and drop, the right-click menu, the keys, colour labels (a stripe on the left), Related files and Preview all work as in the thumbnail view. The card-size slider only applies to thumbnails.

## Managing files from the gallery

Select one or several thumbnails (`Ctrl` / `Shift` + click, `Ctrl+A` for all, `Ctrl+I` to invert the selection) and right-click, or use the keys:

| Action | Key |
|---|---|
| Open | double-click |
| Dual pane on / off, switch pane | `F3`, `F6` |
| Back / forward through the folders you opened (per pane) | `Alt+Left`, `Alt+Right` |
| Copy / move the selection to the other pane | `Ctrl+Alt+Y`, `Ctrl+Alt+M` |
| Rename (one file) | `F2` |
| Batch rename (2 or more files) | `Ctrl+F2` |
| Cut / Copy / Paste | `Ctrl+X` / `Ctrl+C` / `Ctrl+V` |
| Copy to a folder… | `Ctrl+Shift+Y` |
| Move to a folder… | `Ctrl+Shift+M` |
| Undo the last rename or move | `Ctrl+Z` |
| Delete (to the Recycle Bin / Trash) | `Del` |
| Refresh the thumbnail | `F5` |

**Models and the files they need.** An OBJ needs its `.mtl` file and the textures that names, a glTF needs its `.bin` and images, a Collada (`.dae`) file its images. Copying, cutting, pasting and moving take those along (**companion files**), keeping their folder layout, so the model still works afterwards. The *Copy to / Move to* window has a tick box to turn this off; the choice is remembered, and also applies to Paste. Other formats are transferred as a single file. FBX and other binary formats are not read for their textures.

- **Nothing is overwritten.** A model whose name is taken at the destination gets a number ("chair (2).obj"; a copy into the same folder becomes "chair - Copy.obj"). A companion that is already there and identical is reused. If a companion of the same name is there but is a *different* file, that model is left alone and listed, because renaming the file would break the model.
- **Shared files are copied, not moved.** If another model in the same folder uses the same `.mtl` or texture, Move leaves the original in place and copies it, so the other model keeps working.
- **If a move fails part-way** for one model, whatever it had already moved is put back, and the other models carry on.
- **Local drives only.** Network locations are refused.
- **Cut and paste** works with Explorer/Finder in both directions: files cut in Explorer move when pasted here, and files cut here move when pasted in Explorer. A cut can be pasted once.
- **Drag and drop:** drag the selected files onto a folder in the tree, onto a folder tile in the gallery, or out to Explorer/Finder. Inside the app, files dragged within the same drive are **moved** and files dragged to another drive are **copied**; hold `Ctrl` to force a copy or `Shift` to force a move. A blue outline shows the folder that will receive them. Model files dragged in from Explorer onto the gallery (the open folder, or a folder tile) or onto the tree are always **copied** unless you hold `Shift`. Dropped models bring their companion files like any other copy or move, and a move can be undone with `Ctrl+Z`. Only model files are accepted, not folders, and dropping a file on the folder it is already in does nothing.
- **Tags, colour labels, ratings and the Y-up/Z-up choice follow a moved model**, and so does its thumbnail. A copy starts with the same thumbnail but not the tags.
- **Copy to / Move to** shows the last 8 folders you used, plus a Browse button. Both also work from the right-click menu on the selection.
- **Undo** (`Ctrl+Z`, or **Edit → Undo**, which names what it will undo) puts back the last rename or move, up to 20 steps while the app is open. A moved model goes back with its companion files, and its tags, colours, ratings and thumbnail go back with it. Nothing is overwritten: a file that has been changed or removed since, or whose old name has been taken, is skipped and listed. Copies and deletes are not undone (deleted files are in the Recycle Bin / Trash).
- **Batch rename** (`Ctrl+F2`, or right-click with 2 or more files selected) renames the selected files with a pattern: `#` is a number (`###` gives 001, 002 …), `[name]` is the current name, extensions are kept, and the numbers follow the gallery order. A table shows every old and new name; the Rename button stays off while any name is invalid, taken, or given to two files. Swaps and shifts work, and if anything fails nothing is renamed. It can be undone with `Ctrl+Z`.
- **Rename** works on one file at a time: it asks for the new name and keeps the extension. Invalid names and names that already exist are refused. For OBJ and glTF, rename only the model, not its `.mtl`, `.bin` or textures, because the model refers to those by name.
- **Delete** moves the selected files to the Recycle Bin / Trash after asking. If that isn't possible you are asked before anything is deleted permanently. Companion files are **not** deleted, because other models may use them.
- **The open folder updates itself** within a couple of seconds when files are added, removed, renamed or changed outside the app (copied in with Explorer, say). It waits until a big copy has stopped growing, then adds the new thumbnails, and keeps your search, selection and scroll position. It looks at the folder every second or two rather than holding it open, so you can still rename or delete it in Explorer.
- **Studio lighting in thumbnails** (**View** menu, on by default): thumbnails are drawn with the viewer's PBR lighting and a panorama, so metal and glossy materials show reflections. They reflect the built-in **Photo Studio** panorama (a studio with two softboxes and an umbrella, drawn in code). **Choose thumbnail panorama…** picks another image; **Use the built-in studio panorama** goes back. Changing the setting or the panorama redraws every thumbnail once, then they are cached as before. If the graphics card rejects the shader, thumbnails fall back to the plain look by themselves.
- **Edge glow on transparent surfaces** (**Look** menu, on by default): glass and other see-through parts get a faint Fresnel rim, so you can tell they are there; the middle stays clear. It applies while transparency is on, and fully transparent FBX glass shows its rim too. The rim fades out on dark glass (soot-black glass stays black at its edges), does not depend on which side of a face you are looking at, and is not drawn on parts that glow (a flame or lamp card).
- **Transparency in thumbnails** (**View** menu, on by default): glass and other transparent materials show through in the thumbnail. The viewer keeps its own **Respect transparency** (`T`) setting, which now starts on.
- **Thumbnails:** **Refresh thumbnail** (or `F5` with a file selected) throws away the saved picture and renders it again. Right-click empty space, or press `F5` with nothing selected, to refresh every thumbnail in the folder.

**Large STEP files:** thumbnails for `.step` / `.stp` (and IGES / BREP) files above 20 MB are skipped (the file shows the generic icon and still opens normally), because the STEP reader holds Python's global lock and would freeze the window while it loads. Set the environment variable `GLEEK_THUMB_CAD_MAX_MB` to change the limit.

## Copying and moving folders

With **two folders side by side** (F3) on, right-click a folder tile or row → **Copy to the other pane** or **Move to the other pane**, or select it and press **Ctrl+Alt+Y** (copy) / **Ctrl+Alt+M** (move). The whole folder, with everything in it, goes into the folder the other pane shows. Nothing is overwritten: if the name is taken the folder arrives as "Name (2)". A folder is never put inside itself, and a folder already in the target is left alone; anything skipped is listed afterwards. A move keeps the tags, colours and ratings of the files inside, favourites and thumbnails, and **Undo** (Ctrl+Z) puts the folder back; a copy cannot be undone (delete the copy). Only local drives are supported. The two toolbar buttons beside the swap button do the same for whatever is selected, files, folders or both. **Copy to…** and **Move to…** (right-click a folder, or Ctrl+Shift+Y / Ctrl+Shift+M) do the same without needing two panes: a folder chooser opens at your last destination. With files and folders selected together there is one destination for both.

## Making a new folder

Right-click an empty part of the gallery → **New folder…** (or press **Ctrl+Shift+N**) to make a folder in the open folder; right-click a folder tile or row, or a folder in the tree, → **New folder inside…** to make one in that folder. Type the name (the same characters are refused as when renaming, and an existing name is never reused). The new folder is selected. **Ctrl+Z** removes it again, but only while it is still empty; once something is in it, undo leaves it alone.

## Showing the sub-folders too

The **Sub-folders** button (or `Ctrl+Shift+F`) shows the models of the open folder **and of every folder inside it** together as one list, without folder tiles, so you can search, sort, tag, select and compare across a whole library without remembering where each model lives. The tooltip of a card shows its full path. It applies to both panes and is remembered. Hidden folders (starting with a dot) are skipped, and at most 20,000 files are read. This list is not updated by itself, because looking through a whole tree every second would be too much work: use **Reload the folder** (right-click an empty part of the gallery, or `Ctrl+R`) after files change.

## Searching sub-folders, Show in Explorer and Duplicate here

- **Search by name across sub-folders:** right-click an empty part of the gallery → **Search this folder and its sub-folders…**. It switches the **Sub-folders** view on and puts the cursor in the search box; type part of a name (or `tag:`, `color:`, `rating:`) and the list narrows to matches from this folder and every folder inside it. Hover a card for its full path, or use **Show in Explorer** to see where it lives. Turn the Sub-folders button off to go back.
- **Show in Explorer** (Finder on a Mac): right-click a model, a folder tile or row, or a folder in the tree to open its folder with it selected. Right-click an empty part of the gallery → **Open this folder in Explorer** opens the folder itself.
- **Duplicate here** (`Ctrl+D`, or right-click a model): makes a copy of each selected model next to the original, named `name - Copy`, then `name - Copy (2)` and so on. Nothing is overwritten. The copy shares the original's `.mtl`, `.bin` and texture files rather than copying them again. It has no tags or rating of its own yet; it starts with the original's thumbnail and Z-up setting.

## Renaming folders

In the thumbnail and details views, right-click a folder tile or row → **Rename folder…**, or select it and press **F2**. Type the new name; a folder that already exists with that name, or a name with a forbidden character, is refused. Everything that remembers the folder follows it: the tags, colour labels and ratings of the files inside, favourites (the folder and any inside it), Z-up choices, thumbnails (so they are not redrawn), the recent-folder lists, and a second pane that was showing it. **Undo** (Ctrl+Z) puts the old name back with all of that. If Windows has the folder open (it can be expanded in the folder tree, or open in another program) the rename can be refused; close or leave it and try again. The library file's own folder cannot be renamed from here.

## Deleting folders

In the thumbnail and details views, right-click a folder tile or row → **Delete folder…**, or select it and press **Delete**. A box tells you how many files and folders are inside and asks first (Cancel is the default). The folder and everything in it go to the **Recycle Bin / Trash**, never straight to permanent deletion: if the Recycle Bin cannot take it, the folder stays and you are told. Drive roots and your home folder are never offered. Any favourites inside the deleted folder are removed from your favourites, and a second pane that was showing it goes up to its parent. The folder tree has no delete command. With files and folders selected together, **Delete** removes only the files, as before.

## Favourite and recent folders, and recent files

- **Favourites:** right-click a folder in the tree, or a folder tile or row in the thumbnail or details view → **Add to favourites** (a favourite shows **Remove from favourites** instead), or **Go → Favourites → Add this folder to favourites**. A favourite gets a small yellow star on its icon in the tree, is listed in **Go → Favourites** and appears in a **★ Favourites** list above the tree (the list is hidden while you have none). Click one to jump to it. Right-click a favourite (in the list or in the tree) → **Remove from favourites**, or use **Go → Favourites → Remove a favourite**. Only the shortcut is removed; the folder itself is never touched. Up to 20, remembered in the library file (so they move with it). Folders use the same colours in the folder tree and the file list: a favourite is a **gold folder icon with a yellow star**, any other folder is greyish blue, and in the file list a favourite folder shows (a star before its name in the details view), in both panes, and it updates at once when you add or remove a favourite.
- **Recent folders:** **Go → Recent folders** lists the last 10 folders you opened, newest first, remembered next time, with **Clear this list**.
- **Recent files:** **Go → Recent files** lists the last 10 models you opened (by file name; hover for the full path), newest first. Choosing one switches to its folder if needed and opens it. Separate from recent folders, so you can jump straight back to a specific model without re-finding it in the gallery.
- A favourite, recent folder or recent file that cannot be found (an unplugged drive, a moved or deleted file) is greyed out and shows a message instead of failing.

## Tags, colour labels, ratings and smart folders

Organise your assets without touching them. Everything is stored in one small text file, `gleek3deek-library.json`, **next to the program** (next to `main.py` when run from source, next to the `.exe` when packaged). Nothing is ever written into a model file or its folder.

- **Rating:** right-click a thumbnail → **Rating**, or press `Ctrl+1` to `Ctrl+5` (`Ctrl+0` clears). Yellow stars (one per point, no empty stars) show over the thumbnail's corner.
- **Colour label:** right-click → **Colour label** (red, orange, yellow, green, blue, purple, gray). The card gets a coloured border.
- **Tags:** right-click → **Tags…** or `Ctrl+T`. Type a tag and press Enter or a comma to add it as a small pill (Backspace on an empty box removes the last one, or click a pill's own ×), or click an existing tag below to add it.
- **Select all with…** (right-click in the gallery, or **Edit → Select all with…**) selects every file shown that has a colour label, a rating (5 stars, 4 or more, … or unrated) or a tag. Each choice shows how many files it would select, and only tags on the files currently shown are listed. It replaces the selection; hold `Ctrl` when choosing to add to it instead. Then tag, rate, move, copy, rename or compare them as usual. It works on the files shown, so a search or smart folder narrows what it can select.
- **Back and forward** buttons (and `Alt+Left` / `Alt+Right`) next to the up arrow step through the folders you have opened, like a browser. Each pane keeps its own history, and folders that have gone are skipped.
- **Dual pane** (`F3`, or the split-panel button at the right of the address bar) shows two folders side by side, each with its own folder, search, sorting result and selection. The pane with the blue outline is the active one: the folder tree, address bar, search box, `Ctrl+V`, keys and menus all work on it, and clicking in a pane makes it active (`F6` switches). Open a folder in a pane by clicking it in the tree while that pane is active. To move files between the panes, drag them across, use the **copy** and **move** buttons beside the split button (they point at the other pane and are greyed out until files are selected), or right-click → **Copy to the other pane** / **Move to the other pane** (`Ctrl+Alt+Y` / `Ctrl+Alt+M`). The **swap** button exchanges the left and right panes. Those three buttons only appear while dual pane is on. Copies and moves bring companion files, can be undone, and both panes update. Sort order and card size apply to both panes. The folder of the second pane and whether dual pane was on are remembered. Opening a model and `←` `→` step through the pane it was opened from.
- **Several files at once:** select with `Ctrl`/`Shift`-click, then use the same menu or keys. The tag box shows the tags every selected file shares; each file keeps its own extra tags. Rename acts on the one current file (use Batch rename for several).
- **Search:** the search box understands `tag:rock`, `-tag:old`, `tag:"hard surface"`, `#rock`, `color:red` (or `color:none`), `rating:4`, `rating:>=3` and plain words (matched against the file name and tags). Terms combine with AND.
- **Smart folders:** type a search, then **Library ▾ → Save this search as a smart folder…**. A smart folder shows every matching file from **all** folders in one list, and updates itself as tags change. **Library ▾** also has quick **Browse by tag / colour / rating**, and **Back to the folder view**.
- **Where the file lives:** next to the program when that folder is writable, otherwise in your user application-data folder. **Library ▾ → Library file…** shows the path and lets you choose another location (for example a synced folder). The file is saved safely (temporary file, then rename) and a `.bak` copy is kept. If it is damaged it is set aside as `.damaged-…`, never overwritten, and the app offers to go back to the newest good copy (the `.bak`, or one made before a clean-up). If you say no, that copy is kept beside the damaged file as `.damaged-….bak`. Two copies of the app running at once merge their changes.
- **Clean up library…** (**Library ▾ → Clean up library…**) looks for entries whose file is gone: pick which folders to search (your favourites, by default), and it offers to re-attach any it finds elsewhere by content and to forget the rest. It also lists favourite folders that no longer exist (untick any you want to keep; ones on a drive that is not connected are left alone) and tidies the visual search index: entries of models that are gone are removed, and the paths of moved ones corrected. Only the folders you pick are searched, so add the folder a file may have moved to. It backs up the library file first, same as the equivalent command-line/MCP tools (`gleek_relink_library`/`gleek_prune_library`).
- **Renamed or moved files:** renaming in the app moves the data with the file. A file renamed outside the app is found again by a size-and-content fingerprint when you open its folder. A file moved to a different folder outside the app loses its entry (it shows as missing and is skipped in smart folders).
- Review notes are kept separately, in a file beside each model (see *Review notes and pins*), and a card shows a small badge with the number of open notes.
- Data does not travel with the model file itself: share the library file too if you want the tags elsewhere. Add `gleek3deek-library.json*` to `.gitignore`. `build_exe.bat` keeps the library across rebuilds.

## Side panels (a collapsible drawer on the right)

The five side panels (**Materials**, **MatCap**, **Environment**, **Scene** and **AI**) live in one drawer on the right edge of the window, so they sit beside the viewer instead of covering it. This helps most on a laptop screen.

- **Open a panel** with its key (`Shift+M`, `E`, `Shift+L`, `Shift+G`) or by ticking it in the **Panels** menu. The AI panel opens with `Ctrl+Shift+F12`. The menu lists the panels in the same left-to-right order as the tabs: Materials, MatCap, Environment, Scene, AI. Untick a panel, or use the ✕ on its title bar, to put it away.
- **Collapse and expand the whole drawer:** click the slim arrow button on the right edge of the workspace, use **Panels → Show/Hide Panel**, or press `Ctrl+B`. The drawer slides out of the way and the workspace grows to fill the space; the arrow stays visible so you can bring it back. Which panels were open, and which tab was in front, are remembered.
- **In the gallery** the drawer closes by itself and the arrow button is hidden, because the panels only apply to an open model. It comes back, as you left it, when you open a model.
- **Docking is right-edge only.** Panels can't be docked to the top, left or bottom. Within the right edge you can rearrange them: drag a tab to reorder it, drag a panel's title bar onto another to group them as tabs, or to the top or bottom half of another to stack the two vertically. Drag a whole tab group by its title bar to move the group.
- **Floating panels:** drag a panel out of the drawer and release it anywhere to leave it as its own window, for instance on a second screen. Drag either the tab itself or the panel's title text out of the drawer. Drag it back onto the right edge to dock it again. Floating panels are independent windows: they can overlap each other freely, and clicking one brings it to the front. A floating panel is not part of the drawer, so **Show/Hide Panel** and `Ctrl+B` leave it where it is. All panels, floating ones included, are put away in the gallery and return when you open a model.
- **The folder tree on the left** hides itself while a model is open, to give the viewport more room. The arrow on the left edge or `Ctrl+Shift+B` brings it back (your choice is remembered), and it returns by itself in the gallery. A horizontal scrollbar appears when deeply nested folders or long names are wider than the tree.
- **Scrolling:** every panel scrolls on its own, so nothing is clipped when a panel is short or narrow.
- **Remembered:** your arrangement, the open panels, whether the drawer is expanded, its width and the window size are saved automatically and restored the next time you start the app. **Panels → Reset panel layout** puts the tabs back in the default order (Materials, MatCap, Environment, Scene, AI) with the drawer open.

## Material views, textures and parts

Press **V** to cycle the view through **Shaded**, **Albedo**, **Normals** and **Emissive** (the last only for a model with an emissive map), or pick one from the top of the **View** menu, which also has **Wireframe**, **Points** and **Cycle MatCaps** and ticks the one in use. `Shift+M` opens the **Materials & parts** panel, which has the same view choice plus two tabs.

**Views**
- **Albedo (no lighting):** the model's colours and textures exactly as stored, with no light, shadow or shading. This is the quickest way to judge a texture that looks dark under normal lighting.
- **Normals:** each surface is coloured by the direction it faces (relative to the camera). Surfaces that face away from the camera, which usually means flipped normals or inside-out geometry, are tinted red.
- **Emissive (glow map):** the material's emissive map times its emissive factor, with no lighting: the parts that glow (lamps, screens, eyes, flames). Parts without an emissive map are black. The option is not offered for a model that has no emissive map.
- Pressing the same view again, or `S`, returns to shaded. `M` (MatCaps), `W` and `P` still work as before.

**Anti-aliasing:** the **Look** menu has **Smooth edges (FXAA)** (on by default), **Smooth lines**, **Graphics-card anti-aliasing (MSAA)** (Off, 2×, 4×, 8×; applies the next time the program starts) and **Test anti-aliasing…**. MSAA smooths polygon outlines as they are drawn; FXAA smooths the finished picture, which also covers the edges of cut-out textures, highlights and thin lines, and screenshots include it. If edges still look jagged, run the test: it says whether your graphics driver really applies MSAA. FXAA makes the picture very slightly softer; turn it off if you prefer crisp pixels. While you drag the camera FXAA is paused to keep the movement smooth, and it comes back when the view rests. **Tools → Performance check…** times the frames of the model on screen with and without FXAA and the overlays, and with the model far away, and says whether per-pixel work (shaders, anti-aliasing, window size) or geometry (many parts or triangles) limits the speed on your graphics card. If the fastest runs stop exactly at your screen's refresh rate (for example 165 fps on a 165 Hz display), the check says so: the frames are waiting for the screen, so the card is not the limit.

**Path-traced view (NVIDIA RTX, optional):** **Look → Path-traced view** draws the model with a ray tracer on your NVIDIA graphics card, with true reflections, soft light from the panorama and glowing emissive parts. While you orbit, pan or zoom it shows a quick, rough picture cleaned up by the OptiX denoiser; when you stop, it refines and holds. **Look → Path-traced quality** sets how far: **Draft** (64 samples per pixel, drawn at half size, and smaller still while you move) keeps a slower card responsive so you can set the camera and lighting, **Good** (128), **High** (256) and **Best** (512, the default and how the view always behaved) give a cleaner picture for review. Changing the sun, the sky, the panorama or its yaw does not rebuild the scene: the light is changed in place (Mitsuba updates the sun and the sky picture without reading the parts again), so dragging the sun follows the slider; if the renderer cannot do that, the scene is reloaded from the part files already written and a short wait for the slider to settle applies. Set `GLEEK_PT_TIMING=1` (and start the program from a console) to print how long each step of building the scene and the first picture takes, to find what is slow on a particular model. Set the environment variable `GLEEK_PT_SLOW_LIGHT=1` to always reload instead, should the light ever look wrong after a change. The levels use the same sample counts as the turntable's *Path-traced quality*, and the Animation tab starts on the level you chose in the viewport. **Draft** also limits the light to 8 bounces in the live view (full quality uses 12), so it answers faster on a slower card; glass and deep shadows are a little darker there, and screenshots and turntables always use every bounce. Under the levels, **Denoise (OptiX AI denoiser)** turns the denoiser on or off (on by default; off shows the raw samples); if the denoiser cannot run on your computer the status bar says why instead of leaving the picture silently grainy. The choice is remembered, applies at once, and does not affect screenshots (always 256, or 512 with glass). `F9`, Esc or the same menu item returns to the normal view; `N` switches the denoiser. It needs an NVIDIA card (RTX for speed) and the Mitsuba package: run `install_raytracing.bat`, or `pip install mitsuba` in the app's Python environment, then restart. The packaged **Gleek3Deek.exe** has its own Python, so it gets the ray tracer another way: run `install_raytracing_exe.bat` from the folder that holds the .exe (it needs Python from python.org of the version named in `exe_python.txt`, next to it). That installs Mitsuba into an `extras` folder beside the .exe, which the program looks in at start-up; restart it afterwards. Rebuilding with `build_exe.bat` keeps the `extras` folder (it is moved aside while `dist` is rebuilt and put back, unless the build's Python version changed, when the script says to run the installer again). Delete the `extras` folder to remove it. In this set-up the ray tracer runs in a worker process of its own (the program starts `Gleek3Deek.exe mitsuba-worker` and talks to it), so a fault in Mitsuba or the graphics driver ends only the worker and the program reports it; the worker's messages go to `gleek3deek_mitsuba_worker.log` in the temp folder. If Mitsuba will not start, the status bar says at which step. `Gleek3Deek.exe mitsuba-diag` tests the start-up in four set-ups and writes `gleek3deek_mitsuba_diag.txt` to the temp folder. `GLEEK_PT_REMOTE=1` makes a source install use the worker too. Without them the menu item tells you what is missing and nothing else changes. It shows the model's colour map (or, for a part without one, its per-vertex or per-face colours, as USD display colours or PLY/OBJ vertex colours), metal and roughness, normal map and emissive map. Parts the material makes see-through follow **Look → Respect transparency**: glass (a part with an opacity below one) is real glass, with reflections and light passing through it, tinted by its colour in proportion to its opacity (a single pane such as a window is thin glass; a closed shell such as a bottle also bends the light), and cut-out textures (leaves, fences) keep their hard edges. Glass is lit from the Environment panel's settings. With **Environment on**, the light comes from the sky, equator and ground colours (times *Ambient*) or, when *Panorama light* or PBR is on, from the panorama (with its up axis and yaw); the **sun** (direction, colour, intensity) casts real shadows; the **Ground floor** (which rests on the model's lowest point, or, in a pack of many parts where a few dip slightly lower, on the level most of them stand at) is a real surface that catches them (the Environment panel's **Floor height offset** box raises or lowers the floor, grid and shadow in the model's own units, for the open model only; the **0** button returns to the automatic height) (in this view it is a large round sheet that fades out softly at the rim, so no hard edge or corner shows when you orbit or turn the model); the **Ground material** pulldown (Matte, Satin concrete, Glossy white, Polished black, Mirror, or Custom) with **Ground colour**, **Ground roughness** and **Ground reflectivity** sets how the floor looks, and its reflections of the model and the panorama show in this view only (the normal view draws the floor unlit and shows just the colour; Matte, the default, follows the panorama's floor colour and is as before; changing the colour or a slider makes the material Custom, and the settings are saved with environment presets); and **Exposure** and the **tone curve** finish the picture as in the normal view. The panorama shows as the sky only when *Skybox* is on, and it is then drawn straight from the panorama at the picture's own resolution (not from the smaller picture used for the light), so a large panorama stays sharp; **Sky blur** softens it exactly as in the normal view, which hides the pixels of a low-resolution panorama (reflections and light are not blurred); otherwise your background colour (or gradient) is behind the model. With the environment off it is lit by the loaded panorama, or soft default sky colours, with no sun. The status bar says so when you switch the Environment panel off while this view is on. The measure points, distances, size labels (*Show dimensions*) and note pins are drawn over the picture in the same colours and sizes as in the normal view (they follow the *Pins* switch and are never hidden by the model); the part highlight is not shown. You can still place and drag measure points and click pins as usual. Screenshots of this view (Save / Copy screenshot) include them, as the normal view's do; turntables do not. The view is not available in the split view or with an orthographic camera, and it does not show MatCap, bloom or the other shading modes of the normal view. **Screenshots** (Save / Copy screenshot) capture the path-traced picture while this view is on: the same camera, rendered at the chosen screenshot scale (up to 4096 pixels on the long side) to 256 samples per pixel, which takes from a second to several seconds, with the *Transparent background* option honoured (the ray tracer measures which pixels are model and which are sky, so the background colour, the panorama sky and transparent screenshots all follow it). The AI panel and note snapshots still use the normal view. **Animation** (File → Export animation; the Scene panel's Animation tab) renders its frames path-traced while this view is on: the tab adds a *Path-traced quality* choice (64 to 512 samples per frame) and a *Denoise* choice (Off; Light, which mixes the OptiX denoiser in only where a frame is grainy and keeps texture crisp; Full, which denoises the whole frame and suits Draft, where the frames are grainy without it). It starts on Full at Draft and Light at the other levels, or Off when the viewport's Denoise switch is off. On the command line a path-traced `--turntable` uses Full at 64 samples or fewer, Light above, and Off with `--no-denoise`, the size is the *Long side* you pick, and with *Lighting turns with the camera* the sun and panorama turn too. When a screenshot or frame is denoised in full, the denoiser is also given an albedo and a normal picture of the view (a quick extra pass) so texture edges stay sharper; if the graphics card or driver will not do that, the plain denoiser is used without a message. The viewport shows each frame as it is finished. Each frame takes about as long as a screenshot of that size at that quality, so a 72-frame turntable is a matter of minutes; Cancel works at any point. If screenshots are set to a transparent background, the export window has its own **Transparent background** box (starting from that option, for PNG frames only): GIF and MP4 cannot hold transparency, so they are drawn with the background and sky as you see them. **Cross-section** (Measure panel) works in the path-traced view: the model is cut at the same plane (axis, position, flip) and the cut parts are lit and shadowed for real, so you can look inside with true light. The cut is open, as in the normal view (the inner skin of each part shows, with no cap; the cut is outlined in yellow as in the normal view whenever you look at the cut face, and not drawn when you look from the other side, where the cut plane is behind the model), and the picture re-renders a moment after you stop moving the slider. The blob shadow and fake AO are not needed (the ray tracer makes real ones) and are ignored.

**Emissive glow:** a material's emissive map (glTF `emissiveTexture`, `map_Ke` in an OBJ material, or the emissive map of an FBX, Collada or 3DS file) is added to the **shaded** look, after the lighting, so a glowing part stays bright whatever the lights and shadows do, as in glTF. It works with the plain look and with every lighting preset, and gallery thumbnails show it too. **Look → Emissive glow** turns it off and on, and **Look → Emissive strength** (half, normal, double, four times) makes it weaker or stronger; both are remembered. MatCap, wireframe, points, albedo and normals do not show it. The map is used as a colour. A plain emissive colour with no map (glTF `emissiveFactor`, FBX `EmissiveColor`) makes the whole part glow in that colour; a glTF emissive factor of zero gives no glow. **Bloom:** **Look → Bloom** adds a soft halo of light around the glowing parts; it is off by default, and **Bloom strength** and **Bloom size** set how bright and how wide it is (all remembered). VTK has no bloom effect of its own, so the viewer draws the emissive map alone off screen, blurs it and lays it over the view. For that reason the halo is hidden while you move the camera and appears again a moment after the view is still, and screenshots include it. It shows only in the shaded look of a model with an emissive map (not in the split view, MatCap, wireframe or the other views) and needs **Emissive glow** on. A part that glows keeps its own colour; only the light around it is added.

**Ambient occlusion map:** a material's occlusion map (glTF `occlusionTexture` with its strength, `map_Ka` / `map_ao` in an OBJ material, or the occlusion map of an FBX) darkens the **ambient** light of the environment where it says the surface is tucked away (creases, crevices, under overhangs). It does not touch the sun, the glow or the reflections of a polished surface, as in glTF. It shows when **Environment** is on (gallery thumbnails with studio lighting show it too); the plain look has almost no ambient light, so the map changes little there. **Look → Ambient occlusion map** turns it off and on and is remembered. Only the first set of texture coordinates is used. A model without an occlusion map is unchanged.

**Parts tab**
- Every separate object in the file is listed with a colour swatch, its face count, and whether it is textured. FBX, DAE and the other formats read through Assimp show the part's own name when the file has one.
- Untick a part to hide it. Selecting one or more parts draws them as an amber wireframe over the model. While the Parts or Notes tab is showing, clicking a part in the 3D view (without dragging) selects it in this list, and `Ctrl`+click adds it to or removes it from the selection (`Ctrl`+click on empty space unselects every part); drags still orbit. **Show all**, **Invert** and **Isolate selected** speed things up. Right-click the list for **Export selected parts…**: it saves each chosen part as its own file (see *Export / convert*), useful for taking pieces out of a kitbash.
- **Part tree:** when the file keeps its parts under named nodes (glTF/GLB nodes; FBX, OBJ groups, Collada and other assimp formats), the Parts list is a tree: a car under *Wheels*, *Doors*, and so on. Click the arrow to open or close a group. A group's tick box shows or hides everything under it (a partly ticked box means some parts are hidden); selecting a group selects all of its parts, so **Isolate selected** and the outline work on whole assemblies. Right-click for **Expand all / Collapse all**. A file with no hierarchy stays a plain list. The tree remembers which groups you had open when the list refreshes. Where a glTF's parts cannot be matched to their nodes with certainty, the part is shown at the top level instead.
- **Part properties:** under the tree, a card shows the facts about what you click, in the list or in the 3D view: its name, **where it sits in the file** (Car ▸ Wheels ▸ Wheel), faces and vertices, size and centre (in the file's own units), colour, opacity, which maps it carries (colour, normal, emissive, occlusion/roughness/metal), whether it has UV coordinates, normals or vertex colours, and whether it is shown. Select several parts, or a whole group, and it shows their totals instead (parts, faces, vertices, combined size, distinct materials, how many are hidden). You can select and copy its text.
- **Default material** (above the Explode slider): the material for parts that came with none, which means CAD files (STEP, IGES, BREP, which never carry materials the app can read), STL, PLY and plain OBJ. The choices are **Automatic** (the default: bead-blasted aluminium for CAD files, the plain grey-blue for anything else), **As loaded**, and four engineering looks chosen for clear highlights and clean edges without noise for the path tracer's AI denoiser (no pure black or white, no mirror-smooth bare surfaces): **Bead-blasted aluminium** (`#A8ACB0`, metallic 1, roughness 0.30), **Satin plastic (ABS)** (off-white, roughness 0.38, light clear coat), **Matte powder-coat** (dark grey, roughness 0.60, a trace of metal flake) and **Gloss enamel paint** (a saturated red, roughness 0.40 under a full clear coat). **Colour…** changes the colour of the plastic and the two paints. Parts that have their own material are never changed, and the choice is remembered. In the path-traced view these parts are lit from both sides, so a face that points the wrong way (common in IGES and BREP surface patches) is no longer black. The clear coat shows in the path-traced view only; exports carry the colour and the metallic and roughness values. On the command line: `--default-material auto|none|aluminium|abs|powder|enamel` and `--default-material-colour #RRGGBB`.
- **Material (selected part)** (below Default material, collapsed by default): override the colour, metallic and roughness of the selected part(s) by hand, regardless of what material they came with. Select one or more parts above, then pick a **Colour…** and drag the **Metallic** and **Roughness** sliders (0–100%); changes apply to every selected part and are debounced, so dragging a slider doesn't rebuild the shader on every pixel. **Reset to loaded** puts back exactly what the part(s) looked like before you first changed them here. This always affects path-traced renders; in the shaded view it's visible only when **Environment → Surface lighting** is set to **PBR materials** (plain and Standard shading don't show metallic/roughness at all). Changing the Default material preset above afterwards replaces this override on any part that came with no material of its own.
- **Explode** slider, with a **Style** choice and **Keep parts from overlapping** (below the buttons): moves the parts apart so you can look into an assembly. **Radial** moves each part away from the centre of the model; **Along X / Y / Z** moves parts only along that world axis, like a technical drawing. With *Keep parts from overlapping* on (the default), parts whose boxes would still overlap are pushed apart using their real sizes, so a small part inside a shell comes out of it and a big part no longer slides through its neighbour (skipped above 500 parts). Parts that only touch are left alone, and a model whose parts truly interlock (a pin through a hole) will still show some overlap. 0 % puts everything back; hidden parts move too and the selection outline follows. It needs more than one part, or one mesh made of separate pieces. In radial style the overlap pass weighs each direction against the model's size on it, so a long, low model such as a car spreads along its length and width as well as up. **Split parts into pieces** (a tick box under the style) is for models whose parts are each one big mesh, such as a car with body, wheels and interior merged into a few objects: every separate piece inside a part is moved on its own, grouped by which side of the part's middle it lies on (points at one place count as one, so hard edges and texture seams do not break a piece up). It is a plain two-state box: it is ticked automatically for models with fewer than 30 parts, and ticking or unticking it chooses for the open model only (the next model starts automatic again). **Measure** is turned off while the parts are apart, and a newly opened model starts together. Only the picture changes: exports and files are never altered.
- Hidden parts are ignored by the ground grid, the shadow, **Fit view**, the Model info panel (which says how many are hidden) and **Export / convert**, so you can export just the pieces you want.

**Textures tab**
- Lists the distinct textures with a thumbnail, size and how many parts use them. Base colour is always shown; occlusion/roughness/metallic, normal and emissive maps appear when the file provides them (glTF/GLB does).
- Double-click one for a large preview, with **R, G, B and A** buttons to look at a single channel. This is handy for checking a roughness map or whether a texture hides stray transparency.
- **Edit with AI…** sends the selected texture to ComfyUI and shows the result next to the original; **Upscale textures…** enlarges several at once. Both need a ComfyUI server, see [AI actions and texture editing](#ai-actions-and-texture-editing).
- **Import texture…** picks a picture from disk and shows it next to the texture's current look before anything changes; **Apply** replaces the texture on every part that uses it (and knows which slot it belongs in — base colour, normal, occlusion/roughness/metallic or emissive), **Cancel** leaves it untouched. **Revert import** puts the old one back afterwards. Nothing is written to your model file; this only changes what Gleek3Deek shows, and what a later **Export / convert** of the model would include.
- **Export textures…** saves every texture in the list as a full-resolution PNG in a folder of your choice, named by its role and size (`base_colour_2048x2048.png` and so on). Existing files are never overwritten.

## Review notes and pins

The **Notes** tab of the Materials panel (`Shift+M`) keeps review comments for the model that is open: what to fix, questions, decisions. Nothing is written into the model.

- **Add a note:** type in the **Write a note** box (the cursor is there when the tab opens) and click **Add note**, or press `Ctrl+Enter`. The box is framed in blue so it is easy to see. Tick **About selected part** to tie the note to the part selected in the view (click a part in the 3D view, or in the Parts list); clicking the note later selects that part again. With no part selected the note is simply added without one.
- **Replies, resolve, edit, delete:** select a note in the list to read it and its replies below. **Reply** adds to the thread, **Resolve** marks it done (**Reopen** brings it back), **Edit…** changes the text and **Delete** removes it. **Show** filters the list to Open, Resolved or All. **As** is the name that goes on your notes and replies (remembered).
- **Pins:** write a note (or select one), click **Pin on model**, then click the model. The note gets a numbered pin on that spot. Pins are orange when the note is open, green when it is resolved, and blue for the selected note; they stay the same size on screen however far you zoom. A pin is tied to its part, so it follows the part when you explode the model and hides with it. Click a pin in the view to jump to its note. **Show in view** returns to the camera view the pin was placed from, and **Remove pin** takes the pin off the note. `Esc` cancels pin placement. In the list, every pinned note starts with a round badge showing the same number as its pin.
- **Show or hide the pins:** the **Show pins** box in the Notes tab, or **View → Show note pins**. Hiding them keeps the notes and their numbers; placing a new pin turns them back on. The choice is remembered.
- **Export report…:** saves the notes as an HTML page with a picture of the model and one of each pin's view (it opens in any browser and prints to PDF), as text-only HTML, as Markdown for pasting into a ticket, or as JSON. You can leave resolved notes out. Making the pictures moves the camera briefly and puts it back.
- **Where the notes live:** in a plain JSON file beside the model, named after it (`robot.glb.g3dnotes.json`). If that folder is read-only, they go in a `notes` folder next to the library file instead. The file is saved safely (temporary file, then rename) with a `.bak` copy. Two copies of a file can both gain notes: saving merges by note id and nothing is lost. Renaming or moving a model inside the app moves its notes with it; a model renamed outside the app has to have its notes file renamed too. Copying a model does not copy its notes.
- **In the gallery:** a card with notes shows a small orange badge with the number of open notes (a green tick when all are resolved); the tooltip gives the counts.

## Scene settings (ground, camera, display, screenshots)

Press **Shift+G** (or **Panels → Scene**) for a small panel with:

- **Ground grid (`G`):** a flat grid under the model. Its lines follow the world axes and its cell size adapts to the model. It sits at the model's lowest point, next to the blob shadow.
- **Move to ground, Move to origin, Reset position:** *Move to ground* drops the model so its lowest point is at height 0. *Move to origin* puts the centre of the model at 0, 0, 0. *Reset position* undoes both. These change where the model sits in the world, so they also affect files you export.
- **Field of view:** 10° to 90°. The camera moves as you change it so the model stays the same size, which gives you a flatter or more dramatic perspective.
- **Lock horizon (`H`), on by default:** left-drag orbits like a turntable. The model's up direction always stays up, so the horizon never tilts, and the camera stops just short of looking straight up or down. Switch it off for free trackball rotation. `Shift`+left-drag still pans, and holding `Ctrl` while left-dragging still rolls in trackball mode.
- **Orthographic (`C`) and Fit view (`F`):** *Fit* re-centres and re-frames the model without changing the angle you are looking from (`R` still resets to the front view).
- **Saved views:** save up to three camera positions with `Ctrl+Shift+1…3` and come back with `Alt+1…3`. They belong to the open model and are cleared when you open another.
- **Edges over shaded (`Shift+W`):** draws the mesh edges on top of the solid surface. It applies in the normal shaded view.
- **Sharp edges (outline):** draws only the creases and open borders of the model as a line, instead of every triangle edge, so the shape reads clearly without mesh clutter. Switch it on in the **Look** menu or in the **Scene** panel (Display), where you also set the **crease angle** (an edge is drawn where the surface bends by more than this many degrees; 30° by default, lower outlines curved surfaces too, higher keeps only the sharpest corners) and its **colour**. The angle and colour are remembered; the switch itself is not: every model opens without the outline, because building it can take a while on a very dense model, so turn it on when you want it. A big model (hundreds of thousands of faces or more) is outlined a few parts at a time with progress in the status bar, so the window keeps answering while it builds, and the result is kept, so hiding, moving or exploding parts does not rebuild it. **Fade with distance** (below the angle slider) draws the outline darker the farther it is from the camera, from the full colour at the nearest point of the model to the chosen darkness (5 to 95 %) at the farthest; it follows the camera as you orbit and costs next to nothing, and if the graphics card refuses it the lines are simply drawn flat. Only the lines on surfaces you can see are drawn, so the model looks solid like Edges over shaded (each line is nudged toward the camera by 0.3 % of the model's size to win the depth test; use **Outline only (see-through)** to see every line). The cross-section cuts the outline away together with the surface. Hidden parts are not outlined, and the outline follows an exploded view.
- **Outline only:** in the **View** menu (or the Materials panel's view combo) choose **Outline only (see-through)** to hide the surface entirely and show just the sharp edges, or **Outline only (hidden lines)** to fill the surface with the background colour so lines behind the front faces are hidden. Sharp edges switch on automatically and switch off again when you leave the mode, unless you had turned them on yourself. Notes: hidden lines use the average colour of a gradient background, a transparent-background screenshot gets an opaque fill, and the **V** key skips these modes.
- **Turn model (View menu):** for a model saved with a different up axis (for example one lying on its side). Pick **+90° / −90° about X, Y or Z** as often as needed; the model turns about its own centre and the camera frames it again. The turn is remembered per file, the thumbnail follows it, and it travels with the file when you move, rename or copy it. **Remove the turn** returns to the file's own orientation. The file on disk is never changed, and **Reset position** keeps the turn. This sits next to the **Z-up model** (U) switch, which still decides which way the camera and floor think is up.
- **Screenshot size and transparency:** choose 1×, 2× or 4× the window size, and optionally a **transparent background**. `F12` and `Ctrl+C` use these settings. The shadow blob stays semi-transparent in the PNG, so it drops straight onto another image.

## Environment (sky, lighting, shadow)

Press **L** to switch the environment on or off, or **Shift+L** to open its settings. It is off by default, so models look as they always did until you turn it on.

What it does:

1. **Infinite skybox:** a panorama wrapped around the scene. It is locked to the camera, so zooming never gets you closer to the background.
2. **Hemispheric ambient light:** three flat colours (sky, equator and ground) are blended onto the model by which way each surface faces. There is no per-pixel image lookup: it is a few lines of shader maths.
3. **Sun:** one directional light with a direction, colour and intensity, plus a simple highlight.
4. **Blob shadow:** a soft dark patch on a plane under the model. It scales with the model, shifts away from the sun and fades with the opacity slider. There is no shadow map and no extra render pass.

Load a panorama with **Load panorama…** (an equirectangular 2:1 image: `.hdr`, PNG, JPG, TIFF, BMP or WebP). The colours and sun are fitted to it automatically: the three bands are averaged from the image and the sun is the brightest spot. **Fit lighting to panorama** repeats that after you have made changes. Without a panorama you can still use the lighting and shadow with your own three colours.

**Built-in lighting presets:** you don't need a panorama to get a good look. The **Light preset** box in the Environment panel (or **Look → Lighting preset**, or `Ctrl+L` to cycle) offers Photo Studio, Studio Soft, Overcast, Midday Sun, Golden Hour, Blue Hour, Dramatic Rim and Neutral Grey. Each sets the three ambient colours, the sun and the shadow, tints the background with a matching sky gradient, and turns PBR on. Each also comes with its own panorama drawn in code (softboxes and strips for Studio Soft and Dramatic Rim, a studio with softboxes and an umbrella for Photo Studio, a real HDR sun for Midday Sun and Golden Hour, an even dome for Overcast), so metal and glossy surfaces reflect shapes of light and not just flat colour. The panorama is not shown as the background; **Clear panorama** goes back to the three colours.

**Panorama light:** with a panorama loaded, the **Panorama light** slider blends the ambient light from the three colours toward the light of the whole panorama. When the panorama loads, nine numbers describing its diffuse light are worked out once (spherical harmonics); the shader then lights every surface by which part of the sky it faces, so a warm sunset on one side tints that side of the model, and the ground colour comes from the actual floor of the image. 0 keeps the three colours (the default); 1 uses the panorama fully. It follows Rotate environment and the Y-up/Z-up setting. It is soft, directional diffuse light only: no reflections and no shadows from the panorama. It needs a loaded panorama and is ignored if lighting falls back to following the camera. It works together with Fake AO, which then darkens the result in creases.

**Surface lighting:** this box chooses how models are shaded: **Off** (VTK's plain shading), **Standard** (sky, sun and shadow with a simple highlight) or **PBR materials**. Fake AO and Panorama light need Standard or PBR and are greyed out when it is Off.

**PBR materials:** choose *PBR materials* in *Surface lighting* to give glTF/GLB models a physically-based look in shaded mode, using each material's **metallic** and **roughness**. Metals lose their diffuse colour and reflect the sky tinted by their base colour; rough surfaces get a wide, soft sun highlight and smooth ones a tight one (GGX highlight with Fresnel, so surfaces also gain reflection at grazing angles). The reflection is a very soft copy of the sky: with a panorama loaded it comes from the panorama (nine numbers describing the whole image, blurred more for rougher materials, following Rotate environment and Y-up/Z-up), otherwise from the Sky/Equator/Ground colours. It shows a smooth tint and gradient, not a crisp image. *Sun highlight* scales the sun's specular (0.25 is the physically plausible default, 0 turns it off). Other formats are shown as a plain non-metal whose roughness follows the file's gloss. It works with Fake AO (which also darkens the reflection in creases), but not with split compare, whose normal-shaded half keeps the classic look.

*What it does not do:* the viewer does not read the metallic-roughness map per pixel. When a model has one, its **average** is used for the whole material, so a model that is part metal and part plastic in one material shows a single in-between look. Normal maps, occlusion maps and emissive maps are not applied to this look either (the albedo texture is). If your GPU rejects the shader, the option switches itself off with a message.

**Fake AO:** tick *Fake AO* in the Environment panel (Surface lighting must not be Off) and set its strength. It darkens the ambient light in two cheap ways: creases and corners (a value per vertex, worked out once per model on a background thread) and a gentle fall-off toward the ground (following the Y-up/Z-up setting and any move you make). There is no screen-space pass and no ray tracing, so it costs almost nothing per frame. It sees only local creases, not a part shadowing a distant one, and it looks best on reasonably dense meshes. It is paused while split compare or the wireframe overlay is on. It affects the ambient light only, never the sun, and works in shaded mode with environment lighting on. If a GPU rejects it, it switches itself off with a message.

**Exposure and tone mapping:** the **Exposure** slider brightens or darkens the lighting in stops (it doesn't change the sky image or MatCaps). **Tone mapping** can be left off, set to *Soft highlights* (Reinhard) or *Filmic* (ACES), which are cheap curves that keep bright areas from clipping. **Sky blur** softens the panorama behind the model. **Sky gradient** replaces the background with a gradient from the equator colour up to the sky colour when no panorama is showing.

**Rotate the lighting:** hold `Shift` and right-drag in the viewer to swing the sun, and the panorama with it, around the model. The shadow follows.

**Presets:** **Save preset…** writes your sky colours, sun, ambient, shadow and on/off choices to a small JSON file, and **Load preset…** brings them back (loading also switches the environment on). A preset looks like this:

```json
{
  "gleek3deek_environment": 1,
  "name": "Golden hour",
  "settings": { "sky": [0.5, 0.65, 0.85], "sun_az": 35, "sun_el": 20, "sun_int": 0.9 },
  "panorama": "C:/Panoramas/sunset.hdr"
}
```

The panorama is stored as a path, not embedded. When a preset is loaded on another machine, the viewer also looks for the same file name next to the preset file, so you can share a preset together with its panorama in one folder. If the panorama can't be found, the preset's colours and sun are still applied. Values left out fall back to the defaults, and out-of-range values are clamped.

Notes:
- **Rotate environment** turns the panorama and carries the sun with it, so you can line the lighting up with the picture.
- The environment follows the model's up axis (`U` switches between Y-up and Z-up).
- `.exr` panoramas aren't supported; save them as `.hdr` or a PNG/JPG first. Large panoramas are shrunk to 2048 pixels wide when loaded.
- Environment lighting applies in the normal shaded view. Wireframe, points and MatCaps keep their own look.
- Deliberately excluded to keep it light: reflections, roughness and microfacet maths, and bounced light.
- If a graphics driver rejects the environment shader, the viewer falls back to lighting that follows the camera, or switches the lighting off, and says so in the status bar.

## MatCap editor and presets

Press **E** (or **Panels → MatCap**) with a model open. The editor opens as a dockable panel (see *Side panels* below) and changes the model live. Your work appears as one extra entry at the end of the **M** cycle, and it is remembered between sessions.

- **Live preview:** a small sphere at the top of the editor shows the MatCap and updates as you move the sliders or change colours, with no wait for the model.
- **Start from:** Frosted Glass, Goosh or RealSkin as a starting point.
- **Colours:** shadow, body, light, rim and gloss.
- **Sliders:** light direction and height, how far shadows and highlights spread, rim glow and tightness, gloss and sheen amount and tightness.
- **Save preset… / Load preset…:** presets are small JSON files you can share. A procedural preset looks like this:

```json
{
  "gleek3deek_matcap": 1,
  "name": "My Wax",
  "type": "procedural",
  "params": { "body": [0.78, 0.10, 0.07], "light_az": -33, "spec_tight": 0.55 }
}
```

Any value you leave out falls back to the editor's default value (a glossy red wax look), and out-of-range values are clamped.

- **Load image MatCap…:** pick a picture of a lit sphere (PNG, JPG, TIFF, BMP or WebP), including MatCap images exported from ZBrush. The image is cropped to a square, shrunk to a 32×32 colour table and fitted with a smooth formula that is used as the material. A saved image preset stores that table inside the JSON, so it doesn't depend on the original picture.

Notes:
- **MatCaps show the pure material.** The colour map no longer tints a MatCap (its transparency still cuts out and normal maps still apply), which is the usual way MatCaps are used and keeps the split compare honest. **Look → Tint MatCaps with the colour map** brings the old look back.
- Image MatCaps are deliberately low resolution, so smooth materials look right but very sharp highlights get softened.
- The image is turned into a compact smooth formula inside the shader (no lookup table or texture), which keeps rendering fast. If a graphics driver rejects the full-detail version, the viewer automatically retries with a simpler one.
- ZBrush's own `.ZMT` material files can't be read; export the sphere as an image first.
- If your graphics driver rejects a MatCap shader, the viewer returns to normal shading and says so in the status bar. Details go to `gleek3deek_vtk.log` in your temp folder.

## Split compare (MatCap vs normal shading)

Press **D** with a model open. The viewport is split by a line: the MatCap on one side, the model's normal shading (including the Environment lighting if it is on) on the other. Both sides are the same mesh and camera. The model is rendered once; the shader chooses the look from each pixel's screen position.

- **Drag the line or its round handle** to move the split. Dragging anywhere else orbits, pans and zooms as usual.
- **Double-click** the line to snap it back to the centre.
- **`D`** hides or shows the split without losing its position. **`Shift+D`** cycles vertical, horizontal and diagonal. **Look → Split style** also has *Swap sides* and *Reset divider to centre*.
- **Edges over shaded** (`Shift+W`) is drawn on the normal-shaded half of the split.
- The split shows while a MatCap is active (`M`). Cycling back to normal shading hides it and it returns with the next MatCap.
- The MatCap shader is re-baked with the new position shortly after you move the line, so with image MatCaps the shading can trail the line slightly while you drag.
- Screenshots at 2x/4x do not include the split (they show the full MatCap); set the screenshot scale to 1x to capture it.

## Compare two models side by side

Two models next to each other, each in its own view. This is separate from *Split compare* above, which compares two looks of one model.

- **Start:** select exactly two files in the gallery and press `Ctrl+K` (or right-click → *Compare side by side*). To compare models from **different folders or drives**, turn on dual pane (`F3`), open each folder in a pane, select one file in each and press `Ctrl+K` (or right-click → *Compare with the selected file in the other pane*); the file in the left pane is shown on the left. With a model already open, press `K` and the next model in the folder appears on the right (use the right view's `‹` `›` to pick another).
- **Change what is on either side:** the `‹` `›` buttons of each view step through the folder (the model on the other side is skipped). Double-click or `←` `→` change the left model as usual.
- **Same look on both sides:** the right view copies the left one's shading (Wire, Points, Shaded, MatCap), environment and lighting, background, grid, edges, transparency and lens. Change them on the left; the right follows within a fraction of a second.
- **Linked cameras:** orbiting, zooming or panning either view moves the other by the same relative amount. Each camera is described relative to its own model (its size, centre and up direction), so a small model and a big one, or a Y-up and a Z-up one, still line up. Turn it off with `Shift+K` (or *Tools → Link the two cameras*) to move them separately; the choice is remembered. Opening another model resets both views to the front view.
- **Model info** shows for each model, so triangle counts and texture sizes can be read side by side.
- **Stop:** press `K` again, or the `✕` on the right-hand view. `Esc` closes the viewer, comparison included.
- The right-hand view has only the step and close buttons; use the left view's controls and keys for everything else. Measure, UV, section and the analysis panels work on the left model only.

## Watch for file changes

**File → Watch open file for changes** (off by default). While it's on, the model open in the viewer reloads in
place the moment it changes on disk — handy when you're iterating on it in Blender, Substance, or another tool
alongside Gleek3Deek. "In place" means only the geometry actually changes: the camera, the current shading mode
(wireframe, MatCap, a view channel…), transparency, edges, environment lighting and camera bookmarks all stay
exactly as they were, instead of being reset the way opening the file fresh would reset them. A status-bar message
confirms each reload. It only ever watches the one file currently open — leaving the viewer (or opening a different
file) stops watching the old one. It's off by default, the same way the earlier hover-preview feature was removed
rather than kept: a view that changes on its own, without you clicking anything, should be something you asked for.

## Model info panel

Press **I** (or **View → Model info**) to show a small card under the top toolbar. It lists:

- **Format and file size**
- **Parts:** how many separate objects the file contains
- **Vertices:** counted as the file stores them (not inflated by the viewer's smooth shading)
- **Faces:** polygon count, with the triangle count in brackets when the model uses quads or larger polygons
- **Width, height, depth:** the bounding box, labelled for the model's up axis (it follows `U`). Sizes are in the file's own units, since most formats don't record a unit
- **Materials and textures:** distinct materials and texture images. Plain meshes such as STL show "none (plain mesh)"
- **Has:** vertex colours and UV coordinates, when present

## UV inspection

Open **Materials** and go to the **UV** tab, then press **Run UV tests**. The analysis only runs when you ask, so models open quickly; until then the tests and heatmaps are greyed out. It runs in the background, so you can keep looking around, and the button turns into **Cancel** while it works (it stops within a moment, between steps). Opening another model clears the results, and you run it again. The tab is laid out in folding sections (click a heading to open or fold it, and the program remembers which ones you left open): **Generate UVs and bake colours** (folded at first), **Heatmap**, **Texture size estimate**, **Tests** and **Layout display** (folded at first). The Run button, the **Part** box and the progress line stay in view above and between them. **Shift+U** shows or hides the layout pane. The UV layout appears in a pane beside the 3D model (or below it; there is a tick box for that) and you can drag the divider between them. The texture is drawn behind the layout over the 0–1 square; tick **Repeat the texture across the layout** to draw it again in every whole tile the UVs reach, a little dimmer, so a model that tiles or wraps its texture (UVs beyond 0–1) has the texture under all its UVs. The 0–1 tile keeps its outline, it assumes a plain repeat (not mirrored), draws at most 16 × 16 tiles, and the choice is remembered.

- **The layout:** every triangle edge in 0 to 1 UV space, over the part's texture if it has one. Mouse wheel zooms, drag pans, double-click fits the view. When one or more parts are chosen the view zooms to fit just those parts' UVs (with **All parts** it shows the whole 0 to 1 tile plus anything outside it), and any change to the layout, such as a heatmap or test, fits it again. Pick one **Part** or **All parts**. In the UV tab, press `Q` (or tick **Show the chosen part as a wireframe in the 3D view**) to draw that part's wireframe in amber over the model, so you can see which surface the layout belongs to. While it is on, a click on the model (without dragging) chooses the part under the cursor and the Part box follows; a click on empty space keeps the current choice. `Ctrl`+click adds a part to the choice or takes it out, so several parts can be shown together (the Part box then reads "N selected parts"); with none left it goes back to **All parts**. `W` is still the whole-model wireframe.
- **Tests**, each shown on the model and in the layout (ticking one opens the layout and switches the model to the shaded view):
  - **Out-of-bounds UVs** (orange): triangles with a UV outside the 0 to 1 square.
  - **Flipped UVs** (red): stray triangles whose UV winding is opposite to most of the model (the majority sets the convention). Whole islands that are laid out the other way round are reported under *Mirrored islands* instead.
  - **Zero-area UVs** (yellow): triangles squashed to a line or a point in UV space.
  - **Overlapping islands** (cyan): islands that partly cover each other in UV space, so they share texture pixels, usually by accident.
  - **Stacked islands** (purple): islands that sit (almost) exactly on top of each other, for example repeated parts sharing one texture area. This is often deliberate, but check it is what you meant.
  - **Mirrored islands** (pink): whole islands whose layout is the opposite way round to the model, so their texture reads mirrored (text and logos show it first).
  - A triangle that fails more than one active test is white; fine triangles are grey. The counts sit next to each test (islands for the last three).
  - **How islands are found:** triangles that share vertices form an island, where vertices with the same 3D position and the same UV count as one (so a vertex split only for normals does not cut an island). Overlap is measured on a pixel grid (512 px per UV unit): more than about 80% shared with the smaller island counts as stacked, between about 5% and 80% as overlapping. Islands that only touch along their borders are not flagged. Parts over 4 million triangles skip the island tests (they take about a second per million triangles, and memory grows with them), and the UV tab and reports say so.
- **Heatmap** (the drop-down above the tests). The tests are drawn on top of the heatmap colours.
  - **Test grid (squares):** puts a coloured, labelled grid on the model, so stretch, uneven texel density, mirrored or rotated islands and seams show up as squashed, different-sized or flipped squares. Set the number of squares; **Equal physical size on every part** makes the squares the same size across parts.
  - **Texel density:** how much texture resolution each triangle gets (UV area against 3D area), compared with the model's median (weighted by surface area, across all parts, so parts can be compared). Green is the median, blue is below the *too low* threshold, red is above the *too high* threshold. Defaults are ×0.5 and ×2; both are adjustable in the tab.
  - **Stretch (distortion):** how much the UVs distort the surface. 1 means no distortion; scale, rotation and mirroring do not count, only squashing and shearing. Green is 1, yellow half way and red at the warning value (default 2, adjustable).
  - A colour bar in the layout pane shows the scale, and the tab and the layout footer give the share of triangles outside the thresholds.
  - Density compares triangles on the model as stored, so a part scaled differently by its node transform in the file can read differently from how it looks.
- **Texture size for … px per cm:** a box under the heatmap settings. Set how sharp the texture should be on the surface (default 10 px per cm, remembered) and the tab says what map size the chosen parts need, written the way texture tools do, such as 2048 × 2048 (a square map, rounded up to a power of two).
  - *Most of the surface* is the size that suits half of the surface area; *the thinnest 10%* is the size that suits nine tenths, so the sparsest regions are not left blurry.
  - Stretch is counted: a distorted triangle is only as sharp as its weaker direction. The text says how many times larger the side must be because of stretch, and what size would do without it.
  - The fill figure is how much of the 0 to 1 square the triangles cover (overlapping UVs count twice, so it can read high). A low figure means a tighter pack could use a smaller map.
  - When all the chosen parts use one texture, it also says what that map delivers now, in px per cm for most of the surface and at the low end.
  - **Set from view:** instead of guessing the target, orbit to the closest the object will come to the camera in your final render and press **Set from view**. Choose the render height (720p, 1080p, 1440p, 4K: the final picture, not your monitor) and 1 texel per pixel (enough if the camera never gets closer than this view) or 2 (room for close-ups and cropping). The target becomes the pixels per cm the chosen parts cover at their closest point in this view, so a 4K render asks for twice the density of 1080p and an object twice as far needs half. It is a snapshot, not live. Distance is measured to the nearest corner of each part's bounding box, so it can read slightly high; surfaces seen at a steep angle and mip-mapping need a little less than it says. A parallel (orthographic) camera has no distance effect and uses the visible height instead.
  - It uses the model's real units from the Measure tab (check them), reads the mesh as stored (a part scaled by its node transform in the file is not allowed for), and says how sharp, not how good: viewing distance and detail decide what density you really want. Triangles with unusable UVs are left out and the text says how many.
- The texture on the model is replaced by the heatmap while a test or heatmap is on, and comes back when you switch them all off.
- Models with no UV coordinates (STL, PLY, most CAD files) show "no UV data". Use **Generate UVs…** (below) to make some.

**Generate UVs (parts that have none)**

The **UV** tab has **Generate UVs…** (also in the **Tools** menu). It makes UVs for every part that has none, so the UV tests and heatmaps work, the AI texture tools have something to paint on, and Export / convert writes them.
- **Method:** *Automatic* uses **xatlas** when it is installed (`pip install xatlas`), which grows islands from the surface shape and gives fewer, less stretched islands. `run.bat` installs it into its own environment on the next start; if you run Gleek3Deek another way, install it for that Python (`python -m pip install xatlas`). The packaged exe includes it only if xatlas was installed when it was built. Otherwise the **built-in box method** is used: each triangle goes to the box side it faces most, touching triangles on the same side become an island, and the islands are flattened and packed. It is fast and fine for hard-surface shapes (buildings, machines); rounded or organic shapes (a cow, a dragon) get more seams and some stretching. If xatlas fails on a mesh, the box method is used and a note says so.
- **One shared texture for all parts** (for models with several parts, like a building made of many meshes): all parts are packed into a single 0 to 1 layout with the same texel density (judged by each part's real size in the scene), so one picture can cover the whole model. Islands never join across parts. Without it, each part gets its own full layout and needs its own texture. Parts that already have UVs are left out unless you tick *Also replace*.
- **Texture size** and **Gap between islands** set how the islands are packed: one scale for all of them, so texel density is even, with the gap kept between islands so colour does not bleed across seams. Any texture size can be used afterwards.
- **Also replace the UVs of parts that already have them** is off by default. Textures made for the old UVs will not fit the new ones.
- The new UVs appear on the model at once and can be checked with **Run UV tests**; the stretch heatmap shows how well the unwrap did. **Revert generated UVs** puts the original geometry back.
- What changes: polygons become triangles and vertices are split along the new seams (the triangle order is kept; colours, normals and per-face data carry over). Your file on disk is never changed; **Export / convert** writes the new UVs to a new OBJ, GLB or PLY file.
- The result is an even, automatic layout meant for baking, texture painting and AI texture work. It is not an artist's layout: for hand-placed seams, pelting or UDIM tiles use a dedicated tool such as RizomUV or Blender.
- New UVs carry no texture of their own. If the part has vertex colours, use **Bake colours to texture…** (next).

**Shape and fill:** xatlas packs into a rectangle that is rarely square, so the layout is scaled by its longer side: shapes stay true (stretch 1) and the shorter side of the 0–1 square keeps an empty strip, which is why the "used" figure can be lower than xatlas's own. Very dense meshes of thin triangles (a UV sphere with pole fans, say) can pack with a low fill whatever the settings.

**How long it takes:** xatlas now runs in its own process, so **Cancel** stops it at once. It does not give a percentage while it works: as wrapped for Python it prints only a short summary when it has finished (`tools\diag_xatlas.bat` shows this on your computer), so the UV tab shows how long the run has taken, a thin bar and, once a run has finished on this computer, a rough guess of how long is left. (If a build of xatlas ever does print percentages, setting the environment variable `GLEEK_XATLAS_VERBOSE=1` makes the program use them.) A xatlas process that crashes without a message is tried once more, then the box method is used. The time-based guess comes from your earlier runs on this computer. Time does not grow in step with the triangle count: bigger models take disproportionately longer, so the program fits a curve (seconds = a constant × triangles to a power) through your last eight runs and reads the new model off it, keeping one curve for a shared layout and one for separate parts. With only one run, or runs of similar size, it assumes the power is a little above 1 (1.3 for a shared layout, 1.1 for separate parts; these are assumptions, not measurements) until runs of different sizes show the real value. It is still only a guide, since how tangled the surface is matters too, and the bar stops just short of full until the work really ends. The first run has no guess, so the bar just moves. Cancel kills the xatlas process within a moment and keeps the model as it was. If a process cannot be started (a locked-down computer), xatlas runs inside the program as before, without progress or an early Cancel; if the process stops without a result, the box method is used and a note says so.

**Bake colours to texture**

**Bake colours to texture…** (UV tab, or the Tools menu) paints each part's vertex (or face) colours onto its UV layout and puts the picture on the model as its colour texture. It works on any part that has both UVs and colours, whether the UVs were generated or came with the file, so a colour-per-vertex scan or sculpt can become an ordinary textured model.
- **Colour from:** *Vertex colours* are blended smoothly between vertices (scans, sculpts). *Face colours* stay flat and sharp at polygon edges (low-poly and painted-by-polygon models). *Part colour* fills each part with its material colour, for models whose colour is a plain material (many glTF and CAD exports, for example the church): the result is a starting texture you can paint on or edit with AI. *Automatic* uses vertex colours, then face colours, then part colour.
- Choose the texture size (256 to 8192). Every part with UVs gets its own picture, so the dialog shows the total memory; a model with many parts wants a small size. If the UVs were made with **One shared texture for all parts**, the dialog offers **One shared picture** for those parts: one image is painted for all of them (about 12 MB at 2048 instead of one image per part), and Edit with AI and Upscale textures then work on it as a single texture. Each island gets a gutter of its own colour so seams do not show.
- The picture appears in the **Textures** tab and in the viewer; **Export / convert** to OBJ or GLB writes it to a file. **Revert baked textures** puts the previous look back.
- A colour pattern finer than the mesh (a detailed painting on a coarse mesh) cannot be recovered: the bake can only show what the vertices carry.

## Texture audit and mesh diagnostics

**Materials & parts → Textures** lists every texture with its size, bit depth, channel count, colour space, and how many parts use it. It also shows an estimate of the graphics-card memory it needs, uncompressed and with typical block compression, and flags textures that are not a power of two or are 4096 px or larger. A total sits above the list; an image that appears more than once (shared by several materials, or loaded twice by the importer) is counted once, and the repeat entries say so. Memory figures are estimates (3-channel images are stored as 4, and mipmaps add a third). Colour space is inferred from the texture's role (base colour and emissive are sRGB, normal and occlusion/roughness/metallic are linear), because the pixels don't say.

**Materials & parts → Mesh** analyses the geometry only when you press **Run integrity tests**, so models open quickly. It also runs in the background, with a **Cancel** button. Until then it shows just the polygon, part and material counts. After the run:
- Counts: triangles, vertices (and how many are at unique positions), parts (draw calls in the viewer), distinct materials (the minimum draw calls an engine needs), loose vertices, vertices sharing a position, separate pieces, open edges, non-manifold edges.
- Integrity tests that colour the failing triangles on the model, each with a count: **open (boundary) edges**, **non-manifold edges**, **zero-area triangles**, **inconsistent winding** (a patch of triangles wound the opposite way round to the surface around it is coloured whole, so you see the flipped area itself rather than just its edge), **inside-out pieces** (closed pieces with a negative volume) and **duplicate faces**.
- Vertices at the same position count as joined, so UV and hard-edge seams are not reported as holes. A colour test replaces the texture while it is on, like the UV tests, and can be combined with them.

## Measurements and cross-section

**Materials & parts → Measure** has three tools. Set the **Model units** first, because most formats don't say what one unit means (glTF/GLB is metres by convention; STL and OBJ files are often millimetres). Results can be shown in mm, cm, m, in or ft.

- **Calculate size, volume and centre of mass** (on request, so models open quickly) measures the visible parts and shows: bounding-box size, the oriented bounding box (the smallest box, turned to fit), surface area, volume (also in litres), and centre of mass. Volume and centre of mass need closed parts: open parts are left out of the volume and reported, and with no closed part the centre is that of the surface.
- **Measure between points** (`Shift+R`): click 2 or 3 points on the model. You get the distance, the x/y/z differences, the second distance and the angle at the middle point. Markers, lines and distance labels are drawn on top of the model, so the object never hides them (a line between points on opposite sides is drawn through it). The markers are 10 pixels across and keep that size however far you zoom or how large the model is, so they never swamp a small object. A click that doesn't move picks a point, while dragging still orbits, so the model can be turned between picks. **Drag a placed marker** to move it: the point slides over the surface under the cursor and the distances and angle update live. The cursor turns into a hand over a marker. Dragging anywhere else still orbits. If the cursor leaves the model the point stays where it was; a point can also move onto a different part. With **Snap to the nearest corner of the triangle when close** ticked (the default), a click or drag that ends within a few pixels of a corner of the triangle under the cursor lands exactly on that corner, which is the way to measure between exact vertices; it snaps to corners only, not to edges. **Show the size (X, Y, Z) on the model** draws the model's box dimensions as three coloured lines from its lowest corner (red X, green Y, blue Z) with labels in the display unit; it follows hidden parts, moves and unit changes. `Ctrl+Z` takes the last point away, and `Esc` leaves the mode. Switching the mode off clears the points.
- **Cross-section**: cut the model with a plane along X, Y or Z using the slider; the cut is outlined in yellow. **Keep the other side** flips which half is hidden. Measurement marks and the section outline are left out of reference sheets.

## LOD preview (simplification)

**Materials & parts → LOD** shows how the model looks with fewer triangles. Press **Generate LOD previews**; the 50%, 25% and 10% levels are built from the original in the background (quadric decimation, one part at a time), so the app stays usable while a large model is processed. A table lists the triangle and vertex counts of each level. Pick a level in the **Show** list to see it on the model, and go back to **Original** at any time.

- Texture seams are borders of the mesh, and the decimator protects borders, so UVs hold up well. Very low levels can still stretch textures, and a model with a lot of small UV islands can come apart unevenly right at those seams (see `lod_risk` in the MCP reference below for a way to check this beforehand); look at the UV tab results on the original for a reference.
- **Ignore UV seams (untextured)**, checked before pressing Generate, lets the simplifier collapse straight through texture seams instead of protecting them -- a cleaner, more even result for a collision mesh, a distant LOD or a silhouette level where texture alignment does not matter, or to see how much of a model's trouble under simplification is the seams rather than its topology. Those levels come back with no texture mapping (the UV coordinates are dropped, not carried through mangled).
- A level is a preview only: your file is not changed and **exports always use the original geometry**.
- Switching level clears the UV, mesh and measurement results, because they describe the geometry that was showing. Run them again on the level you want to inspect.
- Nothing is calculated until you press the button, so loading stays fast.

## Export / convert and mesh simplification

Open a model, then press **Ctrl+E** (or use **File → Export / convert…**).

- **Formats:** STL (binary or ASCII), OBJ, and PLY (binary or ASCII). This also works as a converter: open a GLB, FBX or any other supported file and export it as STL, OBJ or PLY.
- **Simplify mesh:** tick the box and choose what percentage of the triangles to keep. The dialog shows the resulting triangle count. Simplification uses quadric decimation, which removes the faces that change the shape least.
- **What is exported:** the geometry as it is shown, including each part's placement. Parts are merged into one mesh, duplicate vertices are welded, and every polygon is turned into triangles first.
- **Colours:** vertex colours are kept in PLY files when the model has them. OBJ gets smooth normals. Materials and textures are **not** written.
- **Separate files:** in the Export dialog (or from the Parts list's right-click menu, **Export selected parts…**) choose to save the selected parts, or every part, as one file per part. Nothing is simplified: geometry, materials, full-size textures and each part's transform are kept (a GLB embeds its textures; OBJ files share one textures folder). Parts can stay where they are, be centred, or stand on the origin along the up axis, and an exploded view is exported at rest. Part names that clash get a number.
- The export runs in the background, so the viewer stays responsive. Large models can take a while to simplify.

Very strong simplification (under about 10%) can visibly change the shape, and open edges aren't specially protected, so thin or open surfaces may shrink at their edges.

## Reference sheets for AI 3D tools

Press **Shift+F12** (or **Tools → Reference sheet for AI 3D tools…**) to render the model from several angles onto one image, ready to upload to Meshy, Tripo, Rodin, Luma and similar 2D-to-3D tools.

- **Layouts:** *4-view orthographic* (Front, Back, Left, Right; the best default) or *4-view 3/4 hybrid* (Front, 3/4 Front, Side, Back; helps with layered or overlapping geometry).
- **Background:** pure white or neutral mid grey. **Size:** 512 to 2048 px per view (the sheet is four views wide). Optionally write the view names under each view (off is best for AI tools) and save every view as its own PNG too.
- **Applied automatically, then undone:** orthographic projection, flat even lighting (no sun, so every side is lit the same and there are no hard shadows), grid, sky, sky gradient, blob shadow, edge overlay, axes gizmo and the split compare are switched off, and the background becomes solid. Your camera, lighting, background and display settings are restored afterwards.
- **Shared baseline:** every view uses the same scale and the same centre height, so the top and the bottom of the model sit on exactly the same pixel rows in every view. All views look horizontally (no tilt), including the 3/4 view.
- Views come from the live viewport, so a larger window gives a sharper result at the bigger sizes. The model uses its current colours and textures; hidden parts stay hidden.

## Control maps for AI image tools

Press **Ctrl+F12** (or **Tools → Control maps for AI image tools…**) to save images that image generators such as Stable Diffusion with ControlNet, Flux or ComfyUI use to follow a shape. They are calculated from the 3D model, not guessed by an AI, so they are exact. Your camera angle, zoom, field of view and perspective or orthographic setting are used exactly as set in the viewer, so set up the view first.

- **Maps:** *Depth* (near is white, far is black, with a grey floor so the model never vanishes into the background), *Normal* (the direction every surface faces, on the usual blue-purple background), *Canny edges* (outlines from depth, normals and the silhouette), *Line map* (clean hard-surface lines: creases and open borders found in 3D, drawn with hidden lines removed, plus the outline) and *Part IDs* (every visible part in its own flat colour on black, for segmentation or regional prompts). Tick any combination.
- **Part IDs:** colours are exact (no shading, textures or blended edges), and a `<name>_parts.json` is saved beside the image listing each part's number, name and colour.
- **Canny lines / Line map detail:** low, medium or high. For Canny, low gives fewer lines. For the line map, low keeps only sharp creases and high adds soft creases too.
- **Keep cut-outs and hide see-through parts:** skips see-through texture pixels (leaves, fences, decals) so they leave gaps in the depth and normal maps instead of solid shapes. While **Respect transparency** is on, it also leaves out parts whose material is more than half transparent (window glass, say) from every map, including their edge lines and the part IDs, so the maps show what is behind them. With **Respect transparency** off everything is solid, as before. The AI Generate tab's maps follow the same rule.
- **Output size:** the same as a screenshot, or a long side of your choice. The shape is kept, only the size changes.
- **Saving:** choose a folder and a base name; each map is saved as `<name>_depth.png`, `<name>_normal.png` and so on.

## AI render with ComfyUI (the AI panel)

The **AI** panel sends a map of the current view to a [ComfyUI](https://github.com/comfyanonymous/ComfyUI) server, on this computer or your network, and shows the picture it makes. ComfyUI and its models are not part of Gleek3Deek and nothing leaves your network. Open the panel with `Ctrl+Shift+F12` or **Panels → AI**. It stays open while you work: move the camera, press **Generate** again.

**Generate tab**
- **Workflow:** *Built-in* (SDXL checkpoint plus ControlNet) or your own (see below).
- **Maps to send:** depth, normal, Canny, line map, part IDs, or a plain screenshot of the view. The built-in workflow uses one map; your own workflow can take several, placed in order.
- **Quality** (built-in workflow): *Fast* uses a few-step Turbo checkpoint at 512 px. *Balanced* (default) and *Best* use a full-step SDXL checkpoint at 768 or 1024 px with a detail pass, which is much sharper (about 45 seconds at 768 px on an 8 GB card).
- **Prompt** and **Avoid:** what to draw and what to avoid.

**Result tab:** the picture. Click it for a large pop-up with Save and Copy.

**Actions tab:** your saved ComfyUI workflows (upscale, restyle and your own), run on the current view. See [AI actions and texture editing](#ai-actions-and-texture-editing).

**Settings tab:** the ComfyUI address (default `http://127.0.0.1:8188`) with **Connect**, which shows the version, GPU and VRAM and lists the checkpoints and ControlNets installed on the server. Also the checkpoint and ControlNet, output size, control strength, where the control stops (below 1.0 lets the AI add fine detail at the end), steps, the 1.5x detail pass, the seed (or a new random one each time) and, for your own workflow, **Apply the output size above to my workflow**.

**Your own workflow.** Save a workflow in ComfyUI with *Save (API Format)* and choose it with **Load workflow…** (a file saved in the editor format is rejected with a message saying so). No editing is needed:
- The ticked maps are placed in the workflow's Load Image nodes in order, so `<ref_image_0>` is the first ticked map, `<ref_image_1>` the second, and so on. The panel shows the mapping. Ticking more maps than the workflow has Load Image nodes adds more inputs to a *Set Reference Multi Latent* node.
- The Prompt box replaces the positive prompt text. Leave it empty to keep the prompt saved in the workflow.
- The seed is set on the workflow's samplers.
- Everything else, including the size, is left as saved.
- This suits image-edit models, for example Flux Klein, which can turn a normal map or a screenshot into a finished photo.
- **Example:** `examples/Gleek3Deek_Flux3_image_edit.json` is a ready-made workflow for the Flux.3 Klein image-edit model (one Load Image, a prompt, 25 steps, about 1 megapixel). Load it with **Load workflow…**, tick one map or a screenshot, type a prompt and press Generate. It needs the [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF) nodes and the model files it names (the GGUF model, the Qwen3-VL text encoder and the Flux.2 VAE), which you download yourself. Use it as a pattern for your own.
- Workflows marked with placeholders (`{{prompt}}`, `{{image}}`, `{{seed}}`, `{{width}}`, `{{height}}`, `{{strength}}`, `{{checkpoint}}`, `{{controlnet}}`) are filled in from those instead.

**Progress:** while a job runs, a bar under the Generate and Actions tabs shows the sampler step (for example 12/30), the elapsed time and an estimate of the time left, as ComfyUI's own KSampler bar does. If ComfyUI reports nothing for a minute the bar warns that the job may be stalled or still loading a model. **Cancel** stops the job.

**If something goes wrong:** the message line shows ComfyUI's own error, for example a missing model or node. The first run after ComfyUI starts, or after its models were unloaded, is slower while it loads them. Cancel stops the job in ComfyUI. On an 8 GB card, several large reference images may run out of memory; use fewer maps or a smaller size.

## AI actions and texture editing

These tools use the same ComfyUI server as the AI panel (set its address on the Settings tab first). Nothing is bundled, and your texture files on disk are never changed: results are new PNG files, and the model's textures can be put back with **Revert**.

**Actions.** An action is a saved ComfyUI job: a name, a workflow, an optional prompt and a maximum input size. Two are built in: **Upscale** (an upscale model) and **Edit with a checkpoint (img2img)** (re-draws a picture from a prompt, with a *denoise* setting for how far it may stray). To add your own, open the **Actions** tab in the AI panel, press **Add workflow…** and choose a workflow saved with *Save (API Format)*; **Change…** and **Remove** edit or delete it. Actions are stored one file each in the app's data folder. **Run on the view** runs the chosen action on a screenshot of the current view.

**Edit with AI… (Textures tab).** Select a texture and press **Edit with AI…**.
- Pick the action, then fill in the **Prompt**, **Avoid**, checkpoint, **Denoise** (low keeps the texture, high changes it), upscale model, **Scale the result back to the original size** and **Seed**.
- **Run** shows the original and the result side by side, with a progress bar. **Cancel** stops the job. **Larger view** opens a big preview.
- **Apply to model** puts the result on the model in the viewer; **Revert** puts the original back. **Save as…** writes a PNG (the prompt and settings are stored in the file's comment text). Applying does not touch the file on disk.
- **Only change the painted parts (UV mask):** paints only the pixels the mesh actually uses and leaves the empty parts of the atlas alone. Edges are blended into the surroundings with a small border so no seam shows.
- **Edit in tiles to keep full detail:** for textures larger than the AI model can take (about 1024 px for most checkpoints). A reduced overview is edited first for overall consistency, then overlapping tiles are edited at full detail, matched in colour to the overview and blended with soft edges. A run estimate shows how many tiles it will take. Tiles with no used pixels are skipped.
- Edits while the UV heatmap is on are applied to the real texture underneath and appear when you turn the heatmap off.

**Upscale textures… (Textures tab).** Enlarges many textures in one go.
- Choose the textures and the upscale model. The factor is read from the model's name (4x-, x2 and so on).
- **Limits:** results are capped at 8192 px on the long side, so a texture whose result would exceed that is flagged in the plan, and inputs are never shrunk first. Very large inputs can run out of memory on small graphics cards; use tiling or a smaller factor.
- **Warnings:** a texture is flagged when 10% or more of its triangles have a low texel density (more pixels would help), and a note appears when 25% or more are stretched in UV space. Upscaling adds pixels but cannot fix UV stretching; repair the UVs first.
- **Normal maps** are renormalised after upscaling so their vectors stay unit length.
- Results are saved as new files in an `<model>_upscaled` folder beside the model and never overwrite the originals. Tick **Also show them on the model in the view** to apply them; **Revert the view** restores the originals. The files stay saved.

**Import texture… / Export textures… (Textures tab).** Unlike the tools above, these need no ComfyUI server — they just read and write plain picture files.
- **Import texture…** select a texture, choose a picture from disk, and a before/after preview opens showing the part's current texture next to the picked picture; **Apply** replaces that texture on every part that uses it, in the right slot (base colour, normal, occlusion/roughness/metallic or emissive), **Cancel** leaves it untouched. **Revert import** puts the old one back afterwards. The model file on disk is never changed; the replacement shows in the viewer and is included if you then use **Export / convert**.
- **Export textures…** saves every texture in the list as a full-resolution PNG in a folder of your choice (defaults to `<model>_textures` beside the model), named by role and size. Existing files are never overwritten.

**Texture with TRELLIS.2… (Textures tab).** Paints a base colour map and a metallic / roughness map on a part that already has UVs, from a reference image.
- Needs ComfyUI running **on this computer** with the [ComfyUI-Trellis2](https://github.com/visualbruno/ComfyUI-Trellis2) nodes and a TRELLIS.2 model (the loader downloads it on the first run, several GB). It uses the "Mesh Texturing" workflow of that node pack, and needs a GPU with enough memory (it was tested on 8 GB with the FP8 model).
- Choose the part, a **reference image** (the same object seen from the front, ideally on a plain background), the model, the generation resolution, the texture size, the steps and a seed. **Generate** takes a few minutes; the first run is longer because the models load.
- The mesh is sent to ComfyUI as a small file made from the part (turned Y-up if the view is Z-up), so ComfyUI has to read it from this computer. Only the two maps come back; **the UVs are kept exactly** (checked on a 700,000-triangle model), so the maps fit the part as it is.
- **Apply to the model** puts the base colour on the part and, if ticked, the roughness / metallic map (the normal map and everything else stay). **Revert** restores the previous look. **Save maps…** writes both as new PNG files; your model file is never changed. To keep the result, use Export / convert.
- **All parts (one shared texture):** when the model has several parts that use one UV layout, the first entry of the part list texturizes them all at once. The parts are joined into one mesh for the run, and Apply puts the same two maps on every part (Revert undoes all of them). It checks first that the parts' UV islands do not overlap; if more than a sliver of the UV space is shared (parts that each use the whole 0–1 square), it says so and you texture them one at a time instead. All parts together means a bigger mesh: it takes longer and needs more GPU memory. A part with no UVs is left out, and needs **Generate UVs** first (UV tab).

**If something goes wrong:** a missing model or node is reported in ComfyUI's own words. Large textures can fail with an out-of-memory error: tick **Edit in tiles**, lower the maximum input size or use a smaller upscale model.

## Turntable and contact sheet

**Export animation (File menu, while a model is open; or Scene panel → Animation tab).** Turns the camera around the model, moves its parts apart, or both, and saves the result. It uses the view, lighting, environment and background as you see them now, so set the look first. The settings live in the **Animation** tab of the Scene panel (the Scene panel's **View** tab has the usual scene controls), so the viewport stays clear while you preview, and every setting is remembered between sessions. **File → Export animation…** opens that tab.
- **Preview and Play:** drag the **Preview** slider to see any frame of the animation in the viewport (0 is your own view); **Play** loops it at the frame rate. Touching the viewport, leaving the tab or opening another model puts the view back. **Export…** asks for a file and renders.
- **Embedded animations (glTF/GLB only):** when the open file carries its own animation clips (a walk cycle, a door opening, a mechanism), the **Animation** dropdown lists each one as **Embedded: *name***. Choosing one switches Preview and Play to scrub and loop that clip instead of the turntable/explode motion — the same slider and Play button, driven by the file's own keyframes this time. **Export…** works here too, writing GIF/WebP/MP4 or PNG frames sampled evenly across the clip's own length, same as a turntable or explode export; it renders the shaded view only — a path-traced export of an embedded clip isn't supported (its tooltip says so, and you'll get a notice if the path-traced view happens to be on). A model with no embedded animation (most files) doesn't show this option at all.
  A clip that animates a rigged/skinned character (bones under a mesh, like a walk cycle built on an armature) usually previews too, labelled **"(rigged, experimental)"** with a tooltip asking you to double-check it looks right: Gleek3Deek's own glTF playback moves plain objects and parts but can't re-skin a mesh to follow its bones, so for these clips a second, lower-level reader is used instead, purely to compute the deformation, while everything else (materials, textures, cameras) stays exactly as the normal loader built it. If that reader can't match its parts to the model with confidence, the clip is still listed but greyed out, labelled **"(rigged — can't preview here)"**, the same as before this existed. Export isn't supported for a rigged clip either way yet, previewable or not. A clip that just moves whole objects/parts around (no skeleton) previews and exports normally.
- **Motion:** *Turntable*, *Explode* or *Explode while turning*; explode from and to (any part of the range), direction (radial, X, Y, Z), ease, still frames at each end, **Stagger parts** (parts set off one after another, outer or inner first; with *Zoom out* the camera pulls back only as far as the model has grown, so it stops when the parts stop; with a *Smooth*, *In* or *Out* ease each part eases its own move, so parts arrive gently and the camera slows to a stop with them), *Come back together* (a loop) and *Keep the ground at its starting level* (otherwise the floor follows the lowest part).
- **Shape (under Output):** cut the pictures to 16:9, 4:3, 1:1, 4:5 or 9:16 from the middle of the viewport. An orange outline over the viewport, shown while this tab is open, marks what is kept, so the result no longer depends on how wide the side panel is. With **Stagger parts**, the zoom-out camera follows the parts that travel furthest (they set the model's width), so it stops pulling back when they have arrived instead of drifting on while they stand still. The camera's framing for **Zoom out** and **Frame the fully exploded model** fits the model into the part the outline keeps, not the whole viewport, so a narrow shape such as 9:16 in a wide viewport does not cut a part off. **Dim outside the outline** (on by default, remembered) also darkens the part of the viewport the pictures will leave out, in the normal view and in the path-traced picture; it is only a guide and never appears in a screenshot or an export. The default is the viewport's own shape.
- **Camera:** how far it turns (0 to 360 degrees; 360 loops), the direction, *Frame the fully exploded model*, **Zoom out** (start as framed now and pull back to show everything) and **Lighting turns with the camera**, which makes the model seem to spin under fixed lights.
- **Output:** a **GIF animation** (built in), an **Animated WebP** (smooth colours, small files, can be transparent; built in), an **MP4 video** (needs [ffmpeg](https://ffmpeg.org/) installed, or its path in the `GLEEK_FFMPEG` variable; greyed out when not found) or a folder of **PNG frames**. **Length**, **frames** and **frames per second** are tied together (change any one); the long side sets the size. The default is 72 frames at 24 per second (3 seconds) and 720 px. A GIF is limited to hundredths of a second per frame, so 24 per second plays at 25. A GIF keeps every frame in full, so a big one gets very large: when the chosen size and frame count could pass about 60 MB at worst, a warning appears under the length line (WebP or MP4 are much smaller), and on the command line a GIF over 25 MB prints a note. The pictures have the shape of the viewport, so a wider or narrower side panel changes the shape of the export.
- **Path tracing:** while the path-traced view is on, a section offers the quality and denoise choices, and a time estimate (from how fast your earlier exports ran) shows above the settings. **Cancel** in the progress window stops within a few seconds even in the middle of a path-traced frame (the picture is drawn in passes of 32 samples and the window listens between them); only the denoiser pass after the last sample cannot be interrupted.
- The camera turns around the model's up axis with the horizon kept level. A full turn stops a step short of the start, so the loop is seamless. **Cancel** stops an export. Your camera, lighting and explode setting are put back afterwards.

**Contact sheet of the shown models… (File menu, in the gallery).** One PNG with the gallery thumbnails of the selected models, or of every model shown when none is selected (so a search or sort applies). Choose the number of columns, a title, file names on or off and a dark or light background. It uses the thumbnails as they are, so the sheet looks like the gallery and is made at once. For a bigger sheet, rendered from the models themselves, use the command line below.

**From the command line:**
- `python main.py render model.glb --out renders --turntable gif` (or `mp4`, `png`), with `--frames`, `--fps`, `--turn-size` and `--no-follow-light`. It saves `<model>_turntable.gif`.
- `python main.py render model.glb --out renders --screenshot --audit model.json` also writes the counts, size and textures of the model to a file (as `--info --textures` gives them), without loading it a second time.
- `python main.py render model.glb --out renders --screenshot --dry-run` lists the settings and every file that would be written or kept, then stops: nothing is rendered and the output folder is not created.
- `python main.py render ./assets --out renders --screenshot --watch` renders once, then keeps running and renders a model again (replacing its images) whenever its file changes, once it has finished saving; `--watch-interval SEC` sets how often it looks. Ctrl+C stops it.
- `python main.py render ./assets --out renders --contact-sheet --cols 6 --cell 384` renders every model in the folder from the iso view and saves one `contact_sheet.png`.
- Both start from the iso view unless you give `--view`. Existing files are kept unless you add `--force`.

## GPU check (before a release)

`gpucheck.bat` draws a fixed test scene (a gold metal sphere, a rough red cube and a glass cylinder on a checkered floor, built in code, no model files) with your graphics card and compares each picture with a saved reference. It catches a rendering change that the automatic tests cannot see.

- **First run:** `gpucheck.bat --update` saves the current pictures as the references in the `gpu_reference` folder. Look at them in `gpucheck_out` first to be sure they look right.
- **Every run after that:** `gpucheck.bat` redraws the cases and reports PASS or FAIL for each: shaded, albedo, normals, wireframe, points, MatCap, edges, split compare, four lighting presets, leaf-style cut-out textures (in the viewer, with studio lighting and as a thumbnail), three gallery-thumbnail looks (studio lighting, plain, and transparency off), the emissive glow (in the shaded look, with Photo Studio lighting and as the Emissive view), bloom around the glow (which must add light and never darken), the ambient occlusion map, a synthetic lantern loaded from a GLB and an FBX side by side (they must look alike; the files are in `gpu_fixtures`, made by `make_lantern_fixture.py` in Blender) and the five control maps. Every case starts from the same pinned settings (grid, axes, info panel, background, Fake AO, glow and the measure size labels), so what you last used in the viewer does not change the pictures. A case also fails if the graphics driver rejected a shader (the app would quietly use a plainer look) or if the picture is blank.
- **Your settings are never used.** Every check and test run (`gpucheck`, `memcheck`, the render command, the test suite) points the app's remembered settings at a new empty temporary file first (every part of the program gets its settings from `settings_isolation.app_settings()`), and stops with an error if it cannot, so a saved preference can no longer change a result. The report names the temporary folder.
- **On GitHub (the "render check" workflow):** each push also draws the same cases with software OpenGL on a virtual display and compares them with `gpu_reference_ci`, pictures made by that job itself, because yours come from a real graphics card. A picture that no longer matches turns the run red: look at `<case>_diff.png` in the run's `gpucheck_out` artifact. If the change was not meant, it is a bug. If it was, renew the references: **Actions → render check → Run workflow** with *renew* ticked makes new ones and attaches them to the run as the `gpu_reference_ci` artifact; look at them, unpack them into `gpu_reference_ci` in the repository and commit.
- **A failure** writes `<case>_diff.png` to `gpucheck_out`: the reference, the new picture and the difference, side by side. If the change is wanted, renew that reference with `gpucheck.bat --update --only <case>`.
- **Options:** `--list` shows the cases, `--only a,b` runs some of them, `--ref DIR` and `--out DIR` choose the folders.
- **Good to know:** the references belong to your graphics card and driver, so keep them on your machine and renew them after a driver update. Small differences are tolerated. It is a manual check; GitHub's test runners have no graphics card.

## Memory check

`memcheck.bat` opens models in the real viewer again and again, does the usual things to each one (the shading modes, the Photo Studio lighting, a screenshot) and measures how much memory the program holds after every round. It then does the same with gallery thumbnails. A program that frees what it no longer needs levels off after the first few rounds; one that keeps something grows steadily.

- `memcheck.bat` uses the built-in test scene. `memcheck.bat C:\models\car.glb other.obj` uses your own models, and a folder works too. With several models, every round opens each one once, so the rounds are comparable; a folder with more than 12 models is cut to 12 evenly spaced ones (`--max-models N` changes that). Use a large model to make a leak easy to see.
- **Options:** `--cycles N` (default 15 for one model, 7 for several; the first 3 are warm-up), `--limit MB` (growth per round that counts as a leak, default 3) and `--out DIR`.
- **Result:** for each part it prints the memory at the start and end, the peak and the growth per round, marked STEADY or GROWING. The numbers are in `memcheck_out\memcheck_report.txt` and `.json`. The growth figure is the median slope between rounds, so a short spike does not count. A real leak keeps climbing when you add rounds; a cache fills once and then levels off.
- Memory seen in Task Manager is higher than the program's own data (graphics drivers keep copies), so compare runs of the same check, not the absolute figure.

## Command-line mode

Run an audit from a console, without opening the window. Give a model file or a folder; any option starting with `-` selects this mode (`python main.py ...` and `python cli.py ...` do the same thing).

```
python cli.py model.glb --all
python cli.py ./assets --recursive --mesh --textures --fail-on holes,flipped
python cli.py ./assets -r --all --units mm:cm --json --report audit.json
python cli.py ./assets -r --all --report audit.csv      # one row per file, for a spreadsheet
python cli.py ./assets -r --all --report audit.html     # one self-contained web page
```

**Information options.** `python main.py --version` prints the version and `python main.py --list-formats` lists every file type that can be opened (grouped: built in, USD, CAD, Assimp, Blender, motion only, not readable). Both work on their own or after `render`, answer at once without loading the 3D libraries, and need no model. `--verbose` (audit and render) writes a short log to the error stream (stderr): versions, graphics card, the files found, the time each took and anything the graphics library complained about. Normal output, including `--json`, is unchanged, so `--verbose` is safe in scripts. The packaged windowed program has no console, so these print nothing there; run `python main.py` from the source folder.

| Option | What it adds |
|---|---|
| *(none)* | triangles, vertices, parts, materials, textures, UVs present, size |
| `--textures` | each texture's size, bit depth, inferred colour space and estimated GPU memory (an image used twice counts once) |
| `--mesh` | holes, non-manifold edges, zero-area and duplicate faces, inconsistent winding, inside-out pieces, loose vertices, pieces |
| `--uv` | the UV tests, island counts, texel-density and stretch outliers |
| `--measure` | bounding box, oriented box, surface area, volume, centre of mass |
| `--lod` | triangle counts at the 50%, 25% and 10% levels (slow) |
| `--lint` | delivery checks for glTF and GLB files: colour JPEGs saved at half colour resolution (small UV islands go greyish), UV islands without padding (lines along seams), parts that only sample black in an emissive map, positions stored at an odd node scale, triangles with collapsed UVs (not part of `--all`) |
| `--mesh` and `--uv` together | also add `lod_risk`: a heuristic heads-up, from non-manifold edges, duplicate faces, watertightness and UV island count, for whether this model is likely to simplify unevenly (gaps, tears right at a seam or a bad edge) under decimation or LOD reduction. "low" when nothing stands out, "medium" when one of the two mechanisms is present, "high" when both are. Not a guarantee -- it names the same things, before the fact, that `gleek3deek`'s own LOD preview (and most other decimators) treat as protected mesh borders |
| `--parts` | a list of every part: its number (as in the Parts tab), name, place in the file, size, centre, faces, colour, maps and whether it is shown. Lists are cut at 500 parts. Not part of `--all`; in JSON it is `part_list`. |
| `--all` | info, textures, mesh, uv and measure |
| `--units m` / `--units mm:cm` | what one model unit means, and the unit to report in (mm, cm, m, in, ft) |
| `--density 2.7` / `--density Aluminium` | adds the mass of a closed solid (and of each closed part) to the measurements, from a density in g/cm3 or a material name: PLA, PETG, ABS, Nylon, Resin, Wood (oak), Aluminium, Steel, Stainless steel, Brass, Copper, Titanium, Water. Only as good as the density: real parts vary with alloy, print settings and infill |
| `--format text\|json\|csv\|html` | the output format (`--json` is short for `--format json`). `html` is for `--report` files only, because the console shows text |
| `--report FILE` | also write the output to a new file. Its format follows `--format`, else the extension (`.csv`, `.html`, `.json`, `.txt`), else the console format |
| `-r`, `--recursive` | include sub-folders |
| `-q`, `--quiet` | print nothing except errors |

**Checks for scripts and CI.** `--fail-on` takes a comma-separated list of `holes`, `nonmanifold`, `degenerate`, `flipped`, `duplicates`, `open`, `uv-missing`, `uv-overlap`, `uv-bounds`, `uv-flipped`, `npot`. Limits: `--max-triangles N`, `--max-texture-mb MB`, `--max-texture-px PX`, `--max-materials N`. The data a check needs is switched on automatically.

| Exit code | Meaning |
|---|---|
| 0 | everything passed |
| 1 | a `--fail-on` or `--max-*` check failed |
| 2 | bad usage: wrong path, unknown option, or an unsafe `--report` |
| 3 | some files could not be loaded |

**Report formats.**
- **CSV** has one row per file and one column per figure: triangles, materials, texture memory, each mesh and UV test, size, volume and so on. The columns depend on the sections you ask for, so every row has the same columns. Failed loads still get a row (`result` is `ERROR`). The file is UTF-8 with a byte-order mark so Excel reads it correctly, and text that a spreadsheet would run as a formula (starting with `=`, `+`, `-` or `@`) is prefixed with a quote.
- **HTML** is a single page with no external files: summary cards, a sortable and filterable table (click a heading, filter by name, or show only failures or errors), and a collapsible detail block for every file. It follows your light or dark setting and blocks any outside loading. File names and error messages are escaped, so a hostile file name cannot add anything to the page.

**Folders.** Supported files are audited one at a time and a summary table follows. By default each file is loaded in its own child process, so a corrupt file that crashes the loader or hangs (`--timeout`, default 300 s) is reported as an error and the run carries on; `--no-isolate` is faster but loses that protection. Files larger than `--max-size-mb` (default 1024) and anything past `--max-files` (default 2000) are skipped and listed.

**Read-only by design.** This mode never changes, moves, copies or deletes a model, and has no commands that could. Symbolic links are skipped and never followed. The only file it can write is the `--report` file, which refuses to replace an existing file (unless `--force`), refuses a symbolic link, and refuses a place inside the folder being scanned.

**Notes.** The text output uses × and ≈, so it is written as UTF-8. The windowed Windows `.exe` prints to the terminal it was started from; for scripting, use `python cli.py` or a console build. Texel density and stretch figures use the default thresholds (×0.5 and ×2 of the median density, stretch 2).

## Render mode (command line)

`python main.py render model.glb --out renders` makes control maps, a reference sheet, screenshots and AI pictures without using the interface. It opens the 3D view briefly, so it needs a display and a graphics card; unlike the audit mode above it writes images. It never changes or deletes a model. Images go to `--out` (created if needed) and an existing image is never replaced unless you add `--force`. Your viewer settings are not touched. Give one model or a folder (`-r` includes sub-folders).

**The packaged program has two exes.** `Gleek3Deek.exe` is the windowed program: double-click it, no console window appears. A Windows terminal does not wait for a windowed program, so from the command line its prompt comes back at once, its text can arrive late, and `>`, `|` and the exit code do not work. For the command line use **`Gleek3Deekc.exe`** (the *c* is for console) in the same folder: it runs the same code, waits in the terminal, can be redirected (`Gleek3Deekc.exe render model.glb --out renders > log.txt`), gives the exit code in `%ERRORLEVEL%` and stops on Ctrl+C (for `--watch`). Everything below works the same with it in place of `python main.py`. `build_exe.bat` makes both; set `GLEEK_NO_CONSOLE_EXE=1` first to build only the windowed one (in the single-file build each exe carries the whole program, so the pair takes twice the disk space).

```
python main.py render model.glb --out renders --maps all --view iso --size 1024
python main.py render "D:\Models" -r --out renders --maps depth,normal --sheet ortho4
python main.py render model.glb --out renders --view iso --comfy "a red concept car, studio photo"
python main.py render model.glb --out renders --screenshot --env "Golden Hour" --background white --raytrace --samples 256
python main.py render model.glb --out renders --screenshot --view iso --frame tight --azimuth -20 --elevation 10 --zoom 1.1
python main.py render model.glb --out renders --turntable mp4 --hdri studio.hdr --skybox --raytrace
python main.py render model.glb --out renders --screenshot --mode matcap --matcap goosh --background "#202830" --no-axes
python main.py render --help
```

- **What to make:** `--maps depth,normal,canny,lines,parts` (or `all`), `--sheet ortho4|hybrid4` (with `--sheet-cell`, `--sheet-bg`), `--screenshot`. With none of these, depth, normal and Canny are made. Files are named `<model>_<map>.png`.
- **Camera:** `--view front|back|left|right|top|bottom|iso`, `--views front,left,iso` (with `--screenshot`: several views in one run, loading the model once; each picture goes in a folder named after its view; `--save-camera` and `--camera` then need `{view}` in the file name), `--fov`, `--ortho`, `--size` (long side of the maps), `--window` (render window, default 1024x768).
- **Look (for screenshots, turntables, contact sheets and the AI screenshot map):** the same controls as the viewer. `--mode surface|wire|points|matcap|albedo|normals` and `--matcap NAME`; lighting with `--env PRESET` (Studio Soft, Overcast, Midday Sun, Golden Hour, Blue Hour, Dramatic Rim, Neutral Grey, Photo Studio) or `--env preset.json` (a preset saved from the Environment panel), or `--hdri file.hdr` (HDR, JPG or PNG, lighting fitted to it) with `--skybox` / `--no-skybox` and `--exposure STOPS`; `--background "#rrggbb"`, a name (`dark-gradient`, `mid-grey`, `light-grey`, `white`, `black`) or `transparent` (PNG output; GIF and MP4 cannot hold it); `--white-backdrop` for a plain white background with no sky and no floor (the same as `--no-skybox --no-floor --background white`; anything you give for those yourself wins, and `gleek_render` and `gleek_animate` take `white_backdrop`); `--ground-material matte|satin|glossy-white|polished-black|mirror` for the floor's material (it turns the floor on unless `--no-floor`; reflections show with `--raytrace`), with `--ground-roughness 0-1`, `--ground-reflectivity 0-1` and `--ground-colour #rrggbb` on top (`gleek_render` and `gleek_animate` take `ground_material`, `ground_roughness`, `ground_reflectivity` and `ground_colour`); `--axes`, `--grid`, `--floor`, `--shadow` (each also as `--no-...`; floor and shadow need and turn on the lighting) and `--up Y|Z`. With none of them the view is as before. Your own viewer settings are never touched.
- **Cut and explode:** `--section x|y|z[:POS]` cuts the model open as the Measure panel's cross-section does (POS is 0 to 1 across the model, default 0.5; for example `y:0.4`), with `--section-flip` to keep the other side; `--explode X` (0 to 1) moves the parts apart, with `--explode-style radial|x|y|z`. A model with a single piece cannot be exploded and is reported as failed. The explode is applied first, then the cut, then the view is framed, so the picture shows the exploded, cut model.
- **Camera after `--view`:** `--azimuth DEG` turns the camera around the model about the up axis (positive = counter-clockwise seen from above), `--elevation DEG` raises or lowers it (up to 88 degrees), `--zoom X` moves closer (above 1) or further (below 1) after the framing, and `--frame tight` makes the model as large as the picture allows with a small margin (the default `fit` is the viewer's own framing, which uses the model's bounding sphere and leaves a long, low model small when seen end-on). `--camera-position X,Y,Z` with `--target X,Y,Z` (default: the centre of the model) places the camera exactly, in model units; it replaces `--view`, `--azimuth`, `--elevation` and `--frame`. `--focus LIST` (numbers, ranges or names, as `--show-parts`) frames just those parts from the chosen view, as large as the picture allows, with the rest of the model still in the picture; `--zoom` applies after it. `--save-camera FILE` writes the render's camera to a small JSON file (for a glTF model it also says where the camera goes in Blender), and `--camera FILE` puts the camera back exactly there, with the same window size unless `--window` is given, so before-and-after pictures line up; it replaces the other camera options.
- **Path tracing:** `--raytrace` makes the screenshot, turntable and contact sheet with the path tracer (NVIDIA RTX and the Mitsuba package, as for Look → Path-traced view), with `--samples N` (1 to 4096; default 256 for pictures, 128 for turntables) and `--no-denoise`. If it is not available the command stops with exit code 2 before rendering anything. The control maps and the reference sheet are not path-traced.
- **Which parts:** `--show-parts LIST` shows only those parts and hides the rest, and `--hide-parts LIST` hides those (applied after `--show-parts`). A list is numbers as in the Parts tab and the audit's part list (counting from 1), ranges and names, for example `1,15-17,"Bezel Frame"`. A name matches every part with that name and every part inside a folder (group) of that name in the file, ignoring case; quote a name that holds a comma. It applies to every picture, map, sheet and animation, the camera frames only the parts you left visible, and an explode moves the shown parts exactly as in the full explode, which is centred on the whole model (so a few parts far from its middle travel a long way and the camera has to follow). Add `--explode-visible-only` to work the explode out from the shown parts instead: they open up around their own middle, hidden parts do not move, and a staggered animation orders only the shown parts. A number past the last part or a name that matches nothing stops that model with a message listing the names. A model loaded as a single mesh (some CAD files) has one part, so it can't be split this way. The log says "showing X of N parts".
- **Map details:** `--canny low|mid|high`, `--detail low|mid|high`, `--no-cutout`.
- **AI picture:** `--comfy "prompt"` sends a map to ComfyUI and saves `<model>_ai.png`. Related options: `--comfy-url`, `--comfy-map` (comma-separated, in the order the workflow uses them; `screenshot` is allowed), `--comfy-quality fast|balanced|best`, `--comfy-size`, `--comfy-seed` (default 1, so a run can be repeated), `--comfy-strength`, `--comfy-end`, `--comfy-steps`, `--no-detail-pass`, `--comfy-negative`, `--comfy-checkpoint`, `--comfy-controlnet`. `--comfy-workflow file.json` uses your own workflow (the prompt may then be left out), and `--comfy-set-size` applies the size to it.
- **Other:** `--max-files`, `-q` (quiet), `--force`. Exit codes: 0 done, 2 bad usage, 3 some files could not be rendered.
- **The packaged .exe** accepts `render` too. It prints nothing to the console, so start it with `start /wait` or redirect its output to a file if you need to see messages.

## AI assistant access (MCP server)

`python main.py mcp --allow "D:\Models" --out "D:\Models\renders"` starts a small server that lets an AI assistant (Claude, or any MCP client) look at your models: find files, read their audit, and make pictures and animations, then see the result. Nothing is sent anywhere and nothing opens a network port: it talks to the assistant over standard input and output, on this computer only. It needs the optional `mcp` package (`pip install mcp`, listed in `requirements-optional.txt`) and runs from source or your `.venv`, or from the packaged program (see below).

**Using an assistant other than Claude?** Most MCP clients pass the tool descriptions and the server's instructions on by themselves. If yours does not, or the model loses track of the tools, give it [MCP_AI_GUIDE.md](MCP_AI_GUIDE.md): a one-page description of the app, the tools and the safety rules, to paste into its system prompt or project notes.

To connect an assistant that reads a config file (Claude's desktop app, for example), add an entry like this, with your own paths:

```
{
  "mcpServers": {
    "gleek3deek": {
      "command": "D:\\Gleek3Deek\\.venv\\Scripts\\python.exe",
      "args": ["D:\\Gleek3Deek\\main.py", "mcp", "--allow", "D:\\Models", "--out", "D:\\Models\\renders"]
    }
  }
}
```

**The packaged program.** `Gleek3Deekc.exe mcp ...` is the same server, with no Python needed to run it. It needs the `mcp` package, which is not inside the .exe: run `install_mcp_exe.bat` from the folder that holds the .exe. It installs the package into the `extras` folder beside the .exe (the folder the ray tracer add-on uses) and needs Python from python.org of the version named in `exe_python.txt`, next to it. It then runs `Gleek3Deekc.exe mcp --check`, which tests that the package loads inside the program itself, and says if it does not. (On Windows the package brings `pywin32`, which needs its `.pth` file read; the program does that for everything in `extras`, so a program built before that was added cannot load it: rebuild with `build_exe.bat`. The build also adds the standard-library modules the package imports, such as `zoneinfo` and the Windows `asyncio` parts, because they are not in the .exe unless the build names them; if `--check` says `No module named ...` for a standard-library module, that one is missing from the build's `MCP_STDLIB` list in `gleek3deek.spec`.) Rebuilding with `build_exe.bat` keeps the `extras` folder (and says to run the installers again if the build's Python version changed). Then use the console program in the settings entry:

```
{
  "mcpServers": {
    "gleek3deek": {
      "command": "D:\\Gleek3Deek\\Gleek3Deekc.exe",
      "args": ["mcp", "--allow", "D:\\Models", "--out", "D:\\Models\\renders"]
    }
  }
}
```

- **Use `Gleek3Deekc.exe`, not `Gleek3Deek.exe`.** The windowed program has no standard input or output, which the server talks through, so it cannot run there: it leaves a note in `gleek3deek_mcp_error.txt` in the temp folder and stops. The server starts its renders through the console exe beside it for the same reason.
- **The folder build is the one to use.** `build_exe.bat` makes it by default (`dist\Gleek3Deek\`). A single-file .exe (`build_exe.bat onefile`) unpacks about 450 MB into the temp folder every time it starts, and the server starts the program again for each call, so each call would pay that cost. Measured on one PC, `Gleek3Deekc.exe --version` took about 3.3 seconds as a single file and about 0.13 seconds as a folder (0.77 the very first time, while Windows looked at the files once). Point the server entry at `dist\Gleek3Deek\Gleek3Deekc.exe`.
- **If it will not start,** the message says whether `mcp` is missing (run the installer) or is installed but cannot load, and then gives the reason: usually a different Python version from the .exe's, or a package that clashes with one inside the .exe. Delete the `extras` folder and run the installer again.
- **The packaged build leaves `mcp` out on purpose** (even if it is installed where you build), so a half-bundled copy cannot get in the way of the one the installer adds.

- **Tools:** `gleek_version` (version and file types), `gleek_list_models` (model files in an allowed folder), `gleek_inspect` (the read-only audit of one model: counts, textures, mesh problems, UV tests, measurements, and with `parts` one line per part with its number, name, size, faces, colour and maps). `gleek_inspect` also puts each texture on one line and takes `parts_limit` (default 100, up to 500) and `parts_sort` (`order`, `faces` or `size`, biggest first), so a big model stays short, and `density` (g/cm3 or a material name) to add mass to the measurements; the reply says when more parts exist, `gleek_render` (a screenshot, control maps or a reference sheet, with the camera, look, cut and explode, default material and path-tracing options of the render command) and `gleek_animate` (a turntable or an explode animation as GIF, WebP, MP4 or PNG frames, with the options of the Animation tab). Each picture comes back in the reply, scaled to at most 1024 px, and the full-size files stay on disk with their paths returned. An animated GIF or WebP comes back as its first, middle and last frames (the reply names which frame numbers), so an explode can be judged from start to finish. `gleek_render` and `gleek_animate` take `show_parts`, `hide_parts` and `explode_visible_only` (a list of numbers and names, or a string such as `1,15-17,"Bezel Frame"`; the numbers are the ones `gleek_inspect` lists). Explode amounts are fractions from 0 to 1 (not percent) and stagger is 0 to 90. When a render fails, the message gives the reason first (for example the list of part names when a name matches nothing) and not the model loader's own warnings. A call that is refused (a value out of range, a path outside the allowed folders, a render already running) is answered with `ok: false` and the reason, and no output folder is made.
- **Tools for checking work.** `gleek_compare_images` compares two pictures (two renders before and after a change, say) and reports the share of pixels that changed, a box around the change, the most-changed areas of a 4x4 grid and a verdict from "identical" to "very different"; the reply shows the second picture dimmed with the changed pixels in red. It reads pictures from the allowed folders and from `--out`, refuses different sizes unless `fit` is `resize`, and `threshold` (default 8 of 255) sets how much a pixel must change to count. `gleek_render_views` renders 2 to 7 camera views (default front, back, left, right, top, iso) and returns them in one labelled picture, with the single pictures kept beside it; it takes the look, cut, explode and part options of `gleek_render`, and path tracing is limited to 4 views. The model is loaded once for all of them. `gleek_issues` runs the audit and returns a short ranked list of what to fix (high, medium or low, with how many triangles each affects, why it matters and what to do); it is a rule of thumb for the whole model and names no single part. `gleek_render` and `gleek_animate` also take `preview`: a quick small look (at most 512 px for a still, 480 px, 24 frames or 3 seconds for an animation) that is never path-traced, for trying a camera or a part choice before a full render. For a plain screenshot `size` now sets the window (that wide, three-quarters as tall, 256 to 2048); before, the render command used it only for maps and path-traced pictures, so a normal screenshot ignored it. The part lines from `gleek_inspect` now also give each part's centre. `gleek_compare_models` compares two models, such as an original and its optimised copy: for each of 1 to 4 views (default front and iso) it renders the first model, saves that exact camera, renders the second from it and compares the two pictures, then puts a row per view (first, second, difference) into one picture with both models' triangles, parts, materials, texture memory and file size. Picture comparisons also give `noticeable_pct` and `noticeable_verdict`, measured after a slight blur so render noise and aliasing do not count. `gleek_compare_roundtrip` is the companion check for a model that went out to another tool and back (for example a Blender MCP clean-up or regeneration pass, landed back in with `gleek_copy_models`'s `move` option): it reads the before and after glTF/GLB files' own JSON (no rendering, no desktop session, no permission flag) for a dropped skin or animation, a texture channel (normal, occlusion, emissive, ...) no material has anymore, an unexplained material or triangle count jump, a root-level orientation change (often just Blender's Z-up vs glTF's Y-up), or a material that flipped alpha mode or double-sided rendering -- the things that a visual/pixel comparison alone would not catch.
- **What it can touch:** models are read only from the `--allow` folders (give the option more than once for more folders; a symbolic link is never followed). Pictures are written only inside `--out`, in a new sub-folder for each call, so nothing is ever replaced. It does not edit a model file itself, and it does not change your saved settings. The only things it ever deletes are the scratch tile pictures a contact sheet renders for itself and, with `--allow-tidy-out`, empty folders in `--out` (see below). The other exceptions are switched off unless you ask for them: with `--allow-notes` it may add a review note beside a model, with `--allow-library-write` it may change the library (see below), with `--allow-rename` it may rename one model file in place, and with `--allow-copy` it may copy models (with their companions) into another allowed folder, never overwriting and never touching the originals. There is no free-text options field: every value is checked against a list or a range.
- **Managing a collection (read-only).** Four tools let an assistant work with your library of models. `gleek_find_models` searches the allowed folders (always including sub-folders) by name and by the tags, colour labels and star ratings you gave in the app, with the app's own query words (`tag:rock`, `-tag:old`, `color:red`, `rating:>=3`, plain words), and by extension, size, modified date, whether a model has open review notes, a saved search (smart folder) or your favourite folders; it sorts by name, date, size or rating and returns pages of up to 200 (use `offset` to continue). Each result has the path, size, modified date, rating, colour, tags, open-note count and an `id`: a content fingerprint (size plus a hash of the start and end of the file) that survives a rename or move; identical copies share one. `gleek_library_info` lists the tags in use with how many files have each, the colour and rating counts, favourite folders and saved searches, so an assistant can use your words. `gleek_model_files` shows what one model needs: for OBJ (its `.mtl` and textures), glTF (its `.bin` and images) and COLLADA, every referenced file as found, missing or outside the folder, the total size with companions and the files that name it; a `.glb` holds its textures inside, and other formats' references cannot be read as text (use `gleek_inspect`). `gleek_check_folder` reports models that refer to missing files, pictures, `.mtl` and `.bin` files that no model seems to use (judged only where every model's references can be read, so a folder with FBX files is not judged), duplicate files (same size and start/end, then confirmed by the whole content within a read limit), empty model files, and labelled files the library expects somewhere they no longer are, with where the same content now sits when it is found. Large folders stop at 50,000 files or 90 seconds and say so. These tools read the library file (`gleek3deek-library.json` beside the program, or `--library FILE`) without opening it the way the app does, so a damaged library is left exactly as it is; only files inside the allowed folders are ever shown, and nothing is changed, moved or deleted. Tags and ratings are your own labels, so an assistant treats them as information, not instructions.
- **Many models at once (read-only).** `gleek_batch_inspect` audits up to 25 models and returns one row per model, worst first: size, triangles, parts, textures, how many high, medium and low findings, and the top few. `gleek_contact_sheet` renders up to 24 models (default 12, front/back/left/right/top/bottom/iso, tiles 128 to 1024 px) into one picture, each tile numbered and labelled with the model's name and star rating; the reply lists which number is which file. Once the sheet is written the single tile renders (in numbered folders the call just made) are removed again, so a folder holds only `contact_sheet.png`; pass `keep_tiles` to keep them. Only those folders are ever removed, only inside the call's own new folder in `--out`, and a failed tile is left in place for diagnosis. Both take either `paths`, or the `gleek_find_models` search (`folder`, `query`, `smart_folder`, `extensions`, `sort`, `limit`, `offset`; the reply gives `next_offset` to continue). The models are audited or rendered one at a time by the app's own command line, so a call with many big models takes a while. `gleek_search_notes` searches every model's review notes under the allowed folders for words (all must appear), a status (open, resolved or all) and an author, newest first, showing the text around the match; it skips notes files that are symbolic links. Note text is written by people, so an assistant treats it as information.
- **Tidying the output folder.** A call that is refused or makes nothing removes the empty folder it just made, so failed renders no longer leave empty folders in `--out`. To clear ones left earlier, start the server with `--allow-tidy-out` and ask for `gleek_tidy_renders`: it previews the empty folders first, and a real run removes only folders that hold no file at all, even in sub-folders (it uses rmdir, which refuses a folder with anything in it, so it cannot remove a file). It never removes `--out` itself, a symbolic link, or a folder changed in the last 10 minutes (`min_age_minutes`, so a render in progress is safe), and each removal is written to `gleek-tidy.log` in `--out`.
- **Visual search: find a model by what it looks like (off by default).** `gleek_visual_search` finds models whose thumbnail looks like a plain-language phrase ("mossy rock", "red toy bicycle"), even when nothing in the file's name, tags or notes says so, using a small on-device image model (see [Visual search](#visual-search) below). It is read-only and needs no flag, but needs an index already built: it answers with an empty result and a message when there is none yet, or nothing for the folder searched. `gleek_find_near_duplicates` uses that same index to find pairs of models whose thumbnails look almost identical even though the files themselves differ (a re-export, a texture swap) — `gleek_check_folder`'s duplicate check only catches exact-content copies. It just compares vectors already in the index, so it needs none of the optional packages to run, only an index already built; a high score is a hint, never a verdict, and nothing is ever merged, deleted or changed. Started with `--allow-visual-index`, `gleek_visual_index_build` renders a small thumbnail for every model that does not already have one and embeds it; already-embedded models are never redone, so call it again on a big library to keep going. Thumbnails are rendered into `--out` and removed again; only their embedding vectors are kept, in a `.visual-index.json` sidecar file next to the library. The indexing tool needs the optional `torch` and `open-clip-torch` packages (`install_visual_search.bat`, or `install_visual_search_exe.bat` for the packaged program); without them it answers with a plain message instead of failing.
- **Changing the library (off by default).** Started with `--allow-library-write`, `gleek_set_metadata` sets or clears a model's star rating and colour label and adds, removes or replaces its tags (up to 100 models per call), and `gleek_relink_library` re-attaches the labels of files you moved or renamed outside the app to their new place, matched by content (the app itself only follows renames inside one folder). `gleek_prune_library` forgets the labels of files that are gone for good (no file of the same content anywhere in the allowed folders; moved or unverifiable ones are kept). `gleek_merge_tags` renames one tag to another across every file in the library at once, for a tag spelling that drifted apart over time (where a file already has both, the old one is just dropped there). All four preview first; an assistant must ask for the real change. Before a real change the library is copied to a `library-backups` folder inside `--out` and one line is added to `gleek-library-changes.log` there, with the old and new values; the library is then saved the way the app saves it (a `.bak` beside it). Models, pictures and notes are never touched and nothing is deleted. The server needs an existing library file (`--library FILE`); it never creates one. `gleek_suggest_tags` renders one picture of a model and hands it back with the library's tag vocabulary and the file's current labels — Gleek3Deek has no vision model of its own, so it is the assistant's own job to look at the picture and decide, then leave the suggestion as a note (`gleek_add_note`) rather than applying it directly, unless you've asked it to apply tags itself. Reopen the library in the app (or restart it) to see changes made while it was running.
- **Renaming and copying (off by default, separate flags; both preview first).** `gleek_rename_model`, needing `--allow-rename`, renames one model file in place (same folder, same extension, which can't be changed here — use `gleek_export` for that); its tags, colour, rating and review notes follow it, with the library backed up first the same way `gleek_set_metadata` is, and a texture or `.mtl` it uses keeps its own name untouched, so nothing it refers to is broken. `gleek_copy_models`, needing `--allow-copy`, copies (or, with `move=true`, moves) one to 50 models together with the companion files they need into another allowed folder — for assembling a delivery set without using the file manager by hand, or for landing a model regenerated elsewhere (such as a Blender MCP session) into a folder the library watches; it never overwrites an existing file (a clashing name gets a number instead, the same as the app's own file manager), and even in move mode a companion shared with another model is always copied rather than taken, so that model is never broken. Both preview what they would do by default; an assistant must ask again to make the real change. `gleek_export`, needing no permission flag (only `--out`, like a render), converts a model to STL, OBJ, GLB or PLY and writes it into the output folder without ever touching the source model; `simplify` reduces the triangle count but is not available for GLB, and drops materials for OBJ too.
- **Review notes (off by default).** `gleek_list_notes` reads the notes on a model (the ones in the Notes tab: open, resolved or all, with author, date, part and the latest replies). It is read-only and always available. `gleek_add_note` leaves one open note, signed "Claude (AI assistant)", in the notes file beside the model (`robot.glb.g3dnotes.json`), where the Notes tab shows it. It works only when the server is started with `--allow-notes`, for example `"args": ["mcp", "--allow", "D:\\Models", "--out", "D:\\Models\\renders", "--allow-notes"]`. It can only add: it never edits, resolves or deletes a note, text is limited to 2,000 characters, a note can be about a part (by its number from `gleek_inspect` or its exact name) but there are no pins, and a model with 500 notes already is refused. It saves the same way the app does, so notes written at the same time are merged and the previous file is kept as `.bak`. A notes file that is a symbolic link is not followed, and notes the app keeps in its library folder (because a model's folder is read-only) are not seen. Note text is written by people, so an assistant should treat it as information and not as instructions.
- **Limits:** one render at a time (a second call is refused, not queued), `--max-samples` (default 512), `--max-frames` (default 240) and `--timeout` (default 1800 seconds) for one call. Path tracing needs an NVIDIA RTX card and is much slower, so keep frames and samples low.
- **A render needs a desktop.** The renderer opens the 3D view briefly, so a call fails while the screen is locked or a remote desktop session is disconnected; the error says so.
- **Not included yet:** controlling the open window, editing models, and ComfyUI generation.

## Visual search

Find a model by what it looks like, even when its name, tags and notes say nothing useful: a search for "mossy rock" or
"red toy bicycle" can match a file called `scan_0047.glb`. A small on-device image model (CLIP) turns a thumbnail of
each model, and your search phrase, into vectors that land close together when they mean similar things; nothing is sent
anywhere, and no picture, thumbnail or search phrase is used to train any model.

It is optional and off until you install it: `install_visual_search.bat` for the `.venv` you run from source,
`install_visual_search_exe.bat` for the packaged program (both in the project folder, next to `install_raytracing.bat`).
Each needs the `torch` and `open-clip-torch` packages (a few hundred MB, CPU only, no graphics card needed).

**Command line.** Build the index once, then keep extending it as your library grows:

```
python main.py visual-index "D:\Models"                       (or Gleek3Deekc.exe visual-index "D:\Models")
```

This renders a small thumbnail of every model in the folder that is not indexed yet, embeds it, and saves the index
(a `gleek3deek-library.json.visual-index.json` file next to your library; `--library FILE` to use another one). It skips
anything already indexed, so running it again only covers models added since. `--limit N` caps how many it embeds in one
run (default 200), useful for a first pass on a big library. Then search it:

```
python main.py visual-index --search "mossy rock"
python main.py visual-index "D:\Models\Cars" --search "red toy bicycle" --top 10
```

Folders after `--search` narrow the results to that part of your library; leave them out to search everything indexed.
Each line of output is a match score (roughly -1 to 1, higher is closer) and the model's path, best first.

**AI assistant access.** The same index is used by `gleek_visual_search` (read-only, needs no flag) and
`gleek_visual_index_build` (needs `--allow-visual-index`) in the [MCP server](#ai-assistant-access-mcp-server), so an
assistant can build the index and search it the same way.

- **What it indexes:** one thumbnail per model (an isometric view, the same kind the Thumbnail view and gallery already
  use), so it matches on overall shape and colour, not on fine detail, part names or materials.
- **The index is yours to delete.** It is a plain JSON sidecar file next to the library; deleting it just means the next
  build starts from nothing. Renaming or moving a model does not lose its entry (the index follows the same content
  fingerprint the library's tags and ratings do), and a later build updates the entry's stored path to match, so it
  keeps turning up in search under its new name or location; changing the model's content does lose it, since a later
  build treats it as a new, unindexed file.
- **Deleting a model from within Gleek3Deek** does not touch the index: its entry is simply left as is until a later
  build prunes it (the search tools already skip a stale entry whose file is gone, so it never shows up as a broken
  result in the meantime).
- **Not included yet:** reverse image search (search by a reference picture instead of words), a search box inside the
  app itself, and treating a loose set of PBR texture maps (no model) as one searchable asset.

## Supported formats

| Format | Extensions | How it's read | Notes |
|---|---|---|---|
| glTF / GLB | `.gltf` `.glb` | VTK glTF importer | Base colour textures; PBR is shown as simple shading. WebP textures and quantized geometry (`KHR_mesh_quantization`, used by Tripo AI and gltfpack) in GLB files are converted automatically. Draco (`KHR_draco_mesh_compression`) and Meshopt (`EXT_meshopt_compression`) compressed geometry in GLB files is decoded when the optional packages are installed: `pip install DracoPy meshoptimizer`. KTX2-compressed textures are not supported, and compressed `.gltf` files with separate buffers are not converted |
| OBJ | `.obj` | VTK OBJ reader / importer | Uses the `.mtl` file if present; reads `v x y z r g b` vertex colours. In a file that switches material more than 200 times, pieces of one object with the same material open as one part |
| STL | `.stl` | VTK | No colour data in the format, so it's shown grey |
| PLY | `.ply` | VTK | Vertex and face colours |
| Assimp formats | `.fbx` `.dae` `.usd` `.usda` `.usdc` `.usdz` `.3mf` `.amf` `.x3d` `.dxf` `.ifc` `.3ds` `.ase` `.lwo` `.lws` `.lxo` `.ac` `.b3d` `.cob` `.scn` `.ms3d` `.ndo` `.nff` `.off` `.sib` `.x` `.xgl` `.m3d` `.q3o` `.irr` `.irrmesh` `.ogex` `.pmx` `.mesh.xml` `.md2` `.md3` `.md5mesh` `.mdc` `.mdl` `.bsp` `.smd` `.vta` `.hmp` `.ter` | Assimp (`assimp-py`) | Requires `pip install assimp-py`. Which of these open depends on the Assimp build inside your `assimp-py` wheel (for example, USD needs a recent one). Files that fail show an error and keep a generic icon |
| Motion capture | `.bvh` `.csm` | not displayable | Skeleton data only, no mesh |
| STEP | `.step` `.stp` | VTK OpenCASCADE, else CadQuery | Requires `pip install cadquery` on most setups. CAD files are read in a separate process, so the window stays usable (a 100 MB file takes minutes); the mesh is cached (2 GB cap, **View → Clear the CAD conversion cache…**) and reopens in seconds |
| USD / USDA / USDC / USDZ | `.usd` `.usda` `.usdc` `.usdz` | Gleek3Deek's own reader (`usd_reader.py`), needs `pip install usd-core` | Reads every visible mesh as a part, placed by the file's transforms, with texture coordinates, normals, display colours, and the UsdPreviewSurface colour, opacity and colour map (maps inside a .usdz are read too). Z-up scenes are turned to Y-up. A mesh whose faces use different materials (GeomSubset) becomes one part per material. Omniverse OmniPBR materials, built-in shapes (Cube, Sphere, Cylinder, Cone, Capsule, Plane), point clouds (one ball per point) and point instancers are read; instancers over 8 million triangles are thinned (set `GLEEK_USD_INSTANCE_TRIS` to change it). Animated files are read at their start time. Subdivision is not applied (the control cage is shown); curves, skeletons and MaterialX materials are skipped |
| IGES | `.iges` `.igs` | VTK OpenCASCADE, else CadQuery (its OpenCASCADE IGES reader) | Same requirement as STEP. Surfaces and solids are tessellated into a mesh, and the 20 MB thumbnail limit for STEP applies too |
| BREP | `.brep` `.brp` | CadQuery (OpenCASCADE) | OpenCASCADE's own solid format; needs `pip install cadquery` |
| VRML | `.wrl` `.vrml` | Gleek3Deek's own reader | **VRML 2.0 (VRML97) only**: shapes (IndexedFaceSet, IndexedLineSet, PointSet, Box, Sphere, Cylinder, Cone) keep their colour, transparency, Color nodes and placement (Transform, DEF/USE). Viewpoints, sensors, text, animation and textures are skipped. A VRML 1.0 file (it starts `#VRML V1.0`) is refused with a note to convert it. Shapes made only of lines are drawn as flat, unlit lines in the shape's colour, because lines have no surface to light |
| Blender | `.blend` | Blender command line | Needs Blender installed (set `BLENDER_PATH` if it isn't on your PATH). Without it, Assimp's legacy reader is tried, which only handles older files |
| Cinema 4D, Maya, 3ds Max | `.c4d` `.mb` `.ma` `.max` | not readable | Closed formats. Export to glTF, FBX or OBJ from the original app |

Any file whose thumbnail can't be generated keeps the generic cube icon. Thumbnails are skipped outright for `.blend`, motion-capture and the closed formats, and for files over 200 MB (change with the `GLEEK_THUMB_MAX_MB` environment variable).

**OBJ and its `.mtl`.** The colour (`map_Kd`), normal (`map_Bump` / `norm`), roughness, metallic, emissive and occlusion maps named in the `.mtl` are read, including texture folders with spaces in their names. Normal maps need tangents, which are generated for you. Parts of an OBJ that have no texture coordinates are still shown (a plain importer would drop them). **Lighting:** an OBJ part is lit with the same strengths as a glTF part (ambient 0.15, specular 0.2), keeping the `.mtl`'s colours (`Ka`, `Kd`, `Ks`). A highlight width `Ns` below 1 (many exporters write 0, which never fades) is raised to 1, and a real `Ns` is kept; before this an OBJ could look washed out beside the same model as a GLB. Normal maps work on quad meshes too: the mesh is turned into triangles first and, if VTK's tangent filter still refuses it, the tangents are worked out from the UVs. `tools\diag_obj.bat model.obj model.glb` prints the lighting numbers each ends up with.

## Building the Windows .exe

**On your own PC:** double-click `build_exe.bat`. The result is a folder, `dist\Gleek3Deek\`, with `Gleek3Deek.exe` and `Gleek3Deekc.exe` in it (keep the whole folder together). It starts at once. The build also makes `dist\Gleek3Deek.zip` for sharing or for a release: the program only. Share that file, not a zip of the folder, which also holds your library, search index, notes and add-ons. `build_exe.bat onefile` makes a single `dist\Gleek3Deek.exe` instead, which unpacks itself to a temporary folder on every start (about 3 seconds on the PC it was measured on). The build deletes everything in `dist` first, so copy out anything you want to keep; it keeps the add-ons (`extras`), the library with its backups and search index, and the notes, for the same kind of build. It needs Python 3.10–3.13 and an internet connection for the first build. The GitHub workflow below still builds the single file.

**Automatically on GitHub:** the workflow in `.github/workflows/build-windows.yml` builds the exe on a Windows runner. Publish a release by pushing a version tag:

```bash
git tag v0.1.0
git push origin v0.1.0
```

GitHub then attaches `Gleek3Deek.exe` to a Release. You can also run it by hand from the repository's **Actions** tab.

The `.exe` is large (VTK and Qt are bundled). USD and the CAD formats (STEP, IGES, BREP) are not inside it: run `install_formats_exe.bat` from the program's folder (Python from python.org, the same version as in `exe_python.txt`). With no argument it installs both, `install_formats_exe.bat usd` only USD (about 50 MB) and `install_formats_exe.bat cad` only CAD (cadquery with the packages it needs: several hundred MB). Each part is tested inside the program after installing (`Gleek3Deekc.exe formats-check usd` or `cad` does the same by hand), and one failing does not stop the other. A CAD file you have opened before from a source install can still open without it, from the saved mesh cache.

## Troubleshooting

- **App won't start / install fails:** check `python --version`. Use Python 3.10–3.13 if a package can't be found for your version.
- **FBX / DAE / LWO won't open:** make sure `assimp-py` installed (`pip install assimp-py` inside `.venv`). The error box shows the exact reason.
- **A compressed GLB says to install a decoder:** run `pip install DracoPy meshoptimizer` inside `.venv` (use the one the message names).
- **STEP, IGES or BREP files won't open:** run `pip install cadquery` in the source install. In the packaged program, run `install_formats_exe.bat cad`.
- **USD files won't open in the packaged program:** run `install_formats_exe.bat usd`.
- **A `.wrl` file won't open:** if it starts with `#VRML V1.0` it is the old VRML 1.0, which the reader does not support; convert it (Blender and MeshLab both import it) and open the result.
- **Black or blank 3D view:** update your graphics driver. VTK needs OpenGL 3.2 or newer.
- **A GLB/glTF shows without its textures:** the model points at picture files that are not where it expects them (the textures folder was moved, renamed or deleted). It still opens, drawn with its plain material colours, and the status bar names the missing files. Put the folder back, or re-export the model with the textures embedded, to see them again.
- **Thumbnails missing:** the generic icon stays if a file is too large, in an unsupported format, or can't be parsed. Thumbnail cache lives in your OS user cache folder under `Gleek3Deek/thumbs` and is safe to delete.

## Project layout

```
Gleek3Deek/
├── main.py                   # the main window: folder tree, gallery page, menus (start here: python main.py)
├── viewer.py                 # the 3D viewer widget: signals, construction, loading, events, info panel, export
├── viewer_*.py               # the rest of the viewer, one theme per file (mixins of Viewer): hud (menus), shading,
│                             #   compare, split, camera, environment, ao, scene, uv, uvgen, measure, pins, analysis,
│                             #   maps (reference sheet, control maps), capture (screenshots); helpers and widgets
├── app_info.py               # the application name and the About-box wording (ABOUT)
├── turntable.py              # turntable steps, the GIF writer, the ffmpeg command, contact-sheet layout (no windows)
├── media_export.py           # turntable and contact-sheet dialogs and rendering loop
├── xatlas_worker.py          # xatlas in its own process (Generate UVs): real Cancel and progress
├── tools/                    # one-off checks and fixture makers, not part of the program: diag_*.py/.bat (GPU, OBJ, xatlas,
│                             #   cut-out, heat, path-traced alpha), make_lantern_fixture.py; each .bat runs from the project folder
├── settings_isolation.py     # moves the remembered settings to a temporary folder for checks and tests
├── gpucheck.py               # the GPU check (gpucheck.bat): fixed test scene compared with saved pictures
├── memcheck.py               # the memory check (memcheck.bat): opens models repeatedly and watches for steady growth
├── formats.py                # file loading: format list, importers, GLB fixes (no windows)
├── analysis.py               # texture audit, mesh checks, measurements, UV maths, LOD, export (no windows)
├── cli.py                    # command-line mode (read-only audit of a file or folder)
├── render_cli.py             # render mode: control maps, reference sheets, screenshots and AI pictures from the command line
├── mcp_server.py, mcp_core.py # the MCP server (`main.py mcp`): tools for an AI assistant; the rules and the command runner live in mcp_core
├── comfy_client.py           # talks to a ComfyUI server: uploads maps, builds or fills workflows, fetches the result (no windows)
├── comfy_actions.py          # saved actions, built-in upscale and edit workflows, upscale planning, UV masks and tiling maths (no windows)
├── selftest.py               # self-test of the viewer on real models (selftest.bat)
├── uvgen.py                  # automatic UV generation: box projection, xatlas wrapper, island packing (no windows)
├── trellis_tex.py            # texturing a model with TRELLIS.2 through ComfyUI: mesh file, workflow, run (no windows)
├── procedural_pano.py        # the panoramas drawn in code for the built-in lighting presets
├── thumb_env.py              # studio lighting for the gallery thumbnails (the viewer's PBR shader and a panorama)
├── texture_ai.py             # Edit with AI, Upscale textures and Texture with TRELLIS.2 dialogs, applying and reverting textures
├── ai_panel.py               # the AI panel: Generate, Result, Actions and Settings tabs, and the large picture pop-up
├── matcap.py                 # MatCap shaders, custom MatCap parameters, editor and preview
├── gallery.py                # thumbnail grid, thumbnails, file icons, background loading
├── library.py                # tags, colour labels, ratings and smart folders (one JSON file, no windows)
├── notes.py                  # review notes: the JSON file beside each model, merging, rename-following (no windows)
├── notes_report.py           # the notes as an HTML page, Markdown or JSON (no windows)
├── panels_notes.py           # the Notes tab of the Materials panel
├── usd_reader.py             # opens USD files through usd-core
├── fileops.py                # copying and moving models with their companion files (no windows)
├── compare.py                # camera maths for side-by-side compare (no windows)
├── environment.py            # sky, lighting and tone mapping, panorama handling, Environment panel
├── panels.py                 # Materials, Info and Scene panels, export dialog
├── requirements.txt          # required packages
├── requirements-optional.txt # optional format support
├── run.bat                   # Windows launcher
├── run.sh                    # macOS / Linux launcher
├── build_exe.bat             # builds the Windows .exe
├── release_zip.py            # the release zip that build_exe.bat makes: the program without your saved data
├── gleek3deek.spec           # PyInstaller recipe
├── requirements-build.txt    # build-only packages
├── .github/workflows/build-windows.yml   # automatic exe builds
├── .github/workflows/tests.yml           # runs the tests on every push
├── tests/                    # automated tests (no VTK or Qt needed)
├── pytest.ini, requirements-dev.txt, .gitignore
├── LICENSE
├── README.md                 # the short introduction
└── GUIDE.md                  # the full user guide
```

## Running the tests

```
pip install -r requirements-dev.txt
python -m pytest -q
```
The tests cover the mesh checks, measurements, UV maths, texture audit, the command-line mode and reports, compressed-GLB conversion, Fake AO and panorama light, the tags/ratings library, OBJ/MTL texture handling, the control maps, render mode, the ComfyUI client (against a fake local server, including its progress connection), actions, upscale planning, UV masks, tiling, automatic UV generation, and an import check of every module (about 670 tests, under half a minute). They need only numpy and pytest: VTK and Qt are replaced by stand-ins when they are not installed, so they also run on a plain CI machine. `.github/workflows/tests.yml` runs them on every push.

**Self-test on real models.** The unit tests cannot open the 3D view. `selftest.bat` can: it drives the real viewer without clicking, so it is the check to run after a change to the UV or texture tools.
```
selftest.bat "D:\Documents\Blender\Church_ClaudeAI.glb" "D:\Documents\Blender\Comfy_Axe.glb"
```
(or `python main.py selftest <models or folders>`; add `--regenerate` to also replace existing UVs, `--size 2048` for larger layouts). For each model it notes the parts, UVs and textures, runs Generate UVs (box and xatlas, one layout per part and one shared layout), checks the result (UVs inside 0 to 1, mirrored triangles, shared layout fits and does not overlap), bakes colours, takes viewport screenshots before and after, then reverts and checks the original geometry is back. The report is `selftest_out\selftest_report_<model>.txt` (and `.json`) with the pictures beside it. Your model files and viewer settings are never changed.

## Keyboard Shortcuts dialog

Press **?**, or choose **Help → Keyboard Shortcuts…**. It lists every viewer shortcut, grouped (Viewing & shading,
Camera & views, Bookmarks, Lighting & environment, Rendering & capture, Compare, Tools & panels, Window, Gallery,
Folder navigation), read straight from the same list `main.py` builds the shortcuts from — so it can't go stale the
way this table above could. If this table and the dialog ever disagree about what a key does, the dialog (and the
app's actual behaviour) is the one to trust. Close it with the ✕ button, the **Close** button, the window's own
close button or **Esc**.

## About dialog

Press **F1**, or choose **Help → About**. It shows the app name, who made it, the legal notice, the MIT licence text and the open-source attributions. Close it with the ✕ button, the **Close** button, the window's own close button or **Esc**.

All of its wording lives in one dictionary named `ABOUT`, just under `APP_NAME` at the top of `app_info.py`: your name and alias, copyright line, legal notice, licence text, the list of third-party projects, and an optional version string (blank means it is hidden). Edit those values and nothing else needs to change.
