# Gleek3Deek quick start

A short guide for people who just want to look at, sort and compare their 3D models. Everything here is covered in more detail in the [full guide](GUIDE.md), and each heading links to the right section.

## 1. Open your models

- Use **File → Open folder…** (`Ctrl+O`), or type or paste a folder path in the address bar and press Enter.
- You see a **gallery of thumbnails**. **Double-click** a model to open it; press `←` and `→` to step to the previous or next model in the folder, and `Esc` (or the ✕ button) to close the model and go back to the gallery.
- The slider at the top right changes the size of the cards. The **Details** button switches to a list (name, size, date) instead.

**Moving around a model:** left-drag to orbit, right-drag or scroll to zoom, middle-drag to pan. `F` fits the model in view, `1`–`7` jump to front, back, sides, top, bottom and iso views, and `O` turns it slowly like a turntable.  ([All controls](GUIDE.md#controls))

## 2. Find things and keep them tidy

| I want to… | Do this |
|---|---|
| Search by name | Type in the search box. Part of a name is enough |
| Search this folder and everything inside it | Right-click an empty spot → **Search this folder and its sub-folders…** |
| Rate, colour-label or tag a model | Select it, then `Ctrl+1`…`5` for stars, or right-click → **Colour label** / **Tags…** (`Ctrl+T`) |
| Find all my 5-star props | Search `rating:5 tag:prop`, then **Library ▾ → Save this search as a smart folder…** |
| Bookmark a folder | Right-click it → **Add to favourites** (favourites are gold) |
| Make a new folder | Right-click an empty spot → **New folder…** (`Ctrl+Shift+N`) |
| Copy or move to another folder | Right-click → **Copy to…** / **Move to…**, or drag onto a folder |
| Make a copy beside the original | Select → `Ctrl+D` (**Duplicate here**) |
| Show a file in Explorer | Right-click → **Show in Explorer** |
| Undo a move, rename or new folder | `Ctrl+Z` |
| See two folders side by side | `F3` |

Your tags, ratings and labels are kept in one small file next to the program. **Nothing is ever written into your models**, and deleting always goes to the Recycle Bin.  ([Tags and ratings](GUIDE.md#tags-colour-labels-ratings-and-smart-folders) · [Managing files](GUIDE.md#managing-files-from-the-gallery))

## 3. Look at a model properly

- **How the surface is drawn:** `V` cycles shaded, albedo (colour only), normals and emissive. `W` is wireframe, `P` points, `M` cycles clay-style **MatCaps**, and `D` splits the view so one side is a MatCap and the other normal shading.
- **Background and light:** `B` cycles backgrounds, `L` turns the sky lighting on and off, and the **Look** menu has lighting presets, shadows and transparency.
- **Textures and parts:** `Shift+M` opens a panel that lists the materials and parts, so you can hide or isolate a piece.
- **Facts about the model:** `I` shows triangle count, size, textures and warnings.
- **The model looks lying on its side?** Press `U` (Z-up fix); it is remembered for that file.

([Materials and textures](GUIDE.md#material-views-textures-and-parts) · [Environment](GUIDE.md#environment-sky-lighting-shadow))

## 4. Compare two models

Select two models in the gallery and press `Ctrl+K`, or press `K` while one is open and the next model in the folder appears beside it (use the ‹ › buttons on the right-hand view to pick another). To compare models from different folders, turn on two panes (`F3`), select one in each and press `Ctrl+K`. They appear side by side; `Shift+K` links or unlinks the two cameras so they move together.  ([Compare](GUIDE.md#compare-two-models-side-by-side))

## 5. Save and share what you see

- `F12` saves a screenshot (large, without the axes gizmo); `Ctrl+C` copies it to the clipboard.
- **File → Export animation…** opens the Scene panel's Animation tab: a turntable, an explode, or both, with a preview, saved as a GIF, WebP, video or image sequence.
- **File → Contact sheet of the shown models…** makes one picture of many thumbnails, handy for sending a folder's contents to someone.

([Turntable and contact sheet](GUIDE.md#turntable-and-contact-sheet))

## When something is not right

- **A model will not open:** the error box says exactly why. The most common cause is a missing helper package; see [Troubleshooting](GUIDE.md#troubleshooting).
- **The view is slow:** if you have two graphics cards, set Gleek3Deek to use the faster one (**Look → Use the high-performance graphics card…**), and try **Look → Performance check…**. On Windows, run Gleek3Deek on Python from python.org rather than the Microsoft Store's Python: Windows often ignores the graphics-card setting for Store programs (the Performance check and the graphics-card message say so when that is the case; `use_pythonorg.bat` switches the environment over; `run.bat` also prefers a python.org Python when it builds a new environment, and the program tells you at start-up if it is drawing on the integrated card although the computer has a dedicated one).
- **A thumbnail looks wrong or is missing:** select the model and press `F5` to draw it again.
- **Not sure what a key does:** the menus show most shortcuts, and the full table is in [Controls](GUIDE.md#controls).

Found a problem? Please open an [issue on GitHub](https://github.com/astroskiffle/Gleek3Deek/issues) and include the exact text of any error box.
