<div align="center">
<img src="images/logo.jpg" alt="Gleek3Deek" width="700">

# Gleek3Deek

**A fast, minimalist 3D asset manager, viewer and auditor.**

Browse a folder of models as a thumbnail gallery, open any of them in an interactive 3D viewer,<br>
and find out what's wrong with it, all in a small native app.<br>
No Electron, no web view: just Python, Qt and VTK.

[![Tests](https://github.com/astroskiffle/Gleek3Deek/actions/workflows/tests.yml/badge.svg)](https://github.com/astroskiffle/Gleek3Deek/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/astroskiffle/Gleek3Deek)](https://github.com/astroskiffle/Gleek3Deek/releases)
[![Python 3.10–3.13](https://img.shields.io/badge/python-3.10--3.13-blue.svg)](#run-from-source)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[**Download**](#download-windows-no-python-needed) ·
[**Quick start**](QUICKSTART.md) ·
[**User guide**](GUIDE.md) ·
[**Release notes**](docs/release-notes/) ·
[**Report an issue**](https://github.com/astroskiffle/Gleek3Deek/issues)

</div>
<br>

> [!NOTE]
> **Status: early release.** Expect rough edges, and please report them in the Issues tab.

---

## Why Gleek3Deek?

You have a folder full of models from a dozen sources and you want to *see* them, sort them and trust them, without opening a heavyweight 3D package — Substance 3D Viewer, Sketchfab's web viewer, a full DCC tool — for each one. Gleek3Deek gives you a visual library, a viewer that opens instantly, and checks that tell you whether a model is ready to use.

---

## Highlights

### 📁 Browse and organise

<p align="center">
  <img src="images/dualpane.webp" alt="File Manager Dual Pane" width="85%">
  <br>
  <sub><i>File Manager: single/dual pane and preview</i></sub>
</p>

- **Folder tree + thumbnail gallery** with real rendered thumbnails, cached on disk so revisiting a folder is instant.
- **Star ratings, colour labels and tags**, plus **smart folders** (saved searches such as `tag:prop rating:>=4`). Stored in one small JSON file next to the app, never inside your model files.
- **Favourite and recent folders**, search, sort, card-size slider, and rename / copy / move / delete from the gallery.

### 👁️ View

- **Opens instantly** on double-click, with the camera fitted to the model. Previous/next browsing with the arrow keys.
- **Material views:** albedo, normals, texture inspector with channel previews, and a parts list to hide or isolate pieces.
- **MatCap shading** with five ZBrush-style procedural materials, a live MatCap editor and **split compare** against normal shading.

<p align="center">
  <img src="images/MatcapAnim.webp" alt="MatCap shading with split compare" width="85%">
  <br>
  <sub><i>MatCap shading with split compare against normal shading</i></sub>
</p>

- **Environment lighting:** panorama sky, sun, soft shadow, **panorama irradiance** (diffuse light from the sky image), **PBR materials** (metallic/roughness look; glossy surfaces reflect the loaded panorama) and **Fake AO**, tuned to stay fast on low-end machines.
- **Scene tools:** ground grid, field of view, saved camera views, orthographic mode, auto-orbit, screenshots up to 4× with a transparent background.

### 🔍 Inspect

- **UV inspection** with a layout view that flags overlaps, flipped and out-of-bounds UVs.

<p align="center">
  <img src="images/heatmap.webp" alt="UV inspection heatmaps" width="85%">
  <br>
  <sub><i>UV inspection: heatmaps for overlaps, flipped and out-of-bounds UVs</i></sub>
</p>

- **Generate UVs:** make UVs for models that have none (STL, PLY, scans), with the built-in box method or xatlas if installed, check them with the UV tests, bake vertex colours into a texture, and export to a new file.
- **Texture audit and mesh diagnostics:** oversized or non-power-of-two textures, holes, non-manifold edges, flipped faces and more.
- **Measurements and cross-section** for checking real-world scale.

<p align="center">
  <img src="images/Measure2.webp" alt="Measurements and cross-section" width="85%">
  <br>
  <sub><i>Measurements and cross-section for checking real-world scale</i></sub>
</p>
  
- **Review notes and pins:** write notes on a model, pin them to points on its parts, resolve them, and export an HTML report with a picture of each pin's view. Notes sit in a small JSON file beside the model, never inside it. See the [guide](GUIDE.md#review-notes-and-pins).
- **LOD preview** to see how a model looks at a fraction of its faces.

### 🔄 Convert and automate

- **Export** to STL, OBJ or PLY, optionally simplified to a percentage of the faces, or one file per selected part (kitbash extraction, nothing simplified).
- **Reference sheets** for AI 3D tools: several views of a model on one image, ready for Meshy, Tripo, Rodin and similar tools.
- **Command-line mode** that audits whole folders and writes reports, read-only by design.
- **AI assistant access (MCP):** an optional local server (`python main.py mcp`, or `Gleek3Deekc.exe mcp` in the packaged program) that lets an AI assistant such as Claude Desktop list, inspect and render your models and animations. Read-only on your models, limited to folders you allow, no network. See [AI assistant access](GUIDE.md#ai-assistant-access-mcp-server). For assistants other than Claude there is a one-page briefing: [MCP_AI_GUIDE.md](MCP_AI_GUIDE.md).
- **Render mode** (`python main.py render model.glb --out renders`) that makes depth, normal, Canny, line and part-ID maps for AI image tools, reference sheets and screenshots from the command line, for one model or a whole folder.
- **AI render via ComfyUI:** send a depth, normal, Canny, line or part-ID map of the current view to your own ComfyUI server (SDXL Turbo, ControlNet and so on) and get a picture back, from the AI panel (`Ctrl+Shift+F12`) or the command line. Nothing is bundled and nothing leaves your network.

<p align="center">
  <img src="images/comfyui_car2.webp" alt="AI render via ComfyUI" width="85%">
  <br>
  <sub><i>AI render via ComfyUI, driven by a map of the current view</i></sub>
</p>

- **AI texture editing:** edit a texture with a prompt, or upscale many at once, using your ComfyUI server. Saved actions, UV-island masking, tiled edits for big textures, upscale limits and UV-stretch warnings, a progress bar, and Revert. See the [guide](GUIDE.md#ai-actions-and-texture-editing).
- **Visual search (optional):** find a model by what it looks like ("mossy rock", "red toy bicycle") even when nothing in its name, tags or notes says so, using a small on-device image model. Nothing leaves your machine. `python main.py visual-index FOLDER` builds the index, `--search "..."` searches it; an AI assistant can use the same index through the MCP server. See [Visual search](GUIDE.md#visual-search).

### 📦 Works with what you have

glTF/GLB (including Draco and Meshopt compressed), OBJ, STL, PLY, FBX, DAE, USD, 3MF, STEP, IGES, BREP, VRML 2.0, `.blend` (with Blender installed) and dozens more through Assimp. See [Supported formats](GUIDE.md#supported-formats).

<p align="center">
  <img src="https://github.com/astroskiffle/Gleek3Deek/blob/main/images/crab_anim.webp" alt="Measurements and cross-section" width="85%">
  <br>
  <sub><i>Play back embedded rigged (skinned) glTF/GLB animations</i></sub>
</p>

---

## Download (Windows, no Python needed)

Go to the **[Releases](https://github.com/astroskiffle/Gleek3Deek/releases)** page, download the zip file, **unzip it** anywhere (do not run the exe from inside the zip), and double-click `Gleek3Deek.exe` in the unzipped folder. Nothing to install.

### What's in the zip

The zip holds one folder, which contains:

| File | What it is |
|---|---|
| `Gleek3Deek.exe` | The program. Double-click it, no console window appears. |
| `Gleek3Deekc.exe` | The same program for the command line. A terminal waits for it, so output can be redirected and the exit code read. Use it for the `render` and `audit` modes, for example `Gleek3Deekc.exe render model.glb --out renders --screenshot`. See [Render mode](GUIDE.md#render-mode-command-line). |
| `_internal/` | The program's libraries. Keep it beside the exes. |
| `install_*_exe.bat`, `exe_python.txt` | The four optional add-ons (below) and the Python version they need: `install_raytracing_exe.bat`, `install_mcp_exe.bat`, `install_formats_exe.bat`, `install_visual_search_exe.bat`. |

### Optional add-ons

All add-ons need **Python 3.13 from python.org** (not the Microsoft Store copy). Run the matching `.bat` from the unzipped folder.

| Add-on | What it gives you | How to install |
|---|---|---|
| **Path tracing** (NVIDIA RTX card) | A ray tracer, added in an `extras` folder beside the exe (a few minutes, about 150 MB). Restart Gleek3Deek and press **F9**. Keep `extras` beside the exe; without it everything else works as before. | `install_raytracing_exe.bat` |
| **AI assistant access (MCP)** | Lets an AI app such as Claude Desktop or LM Studio list, inspect and render your models. It only reads the folders you allow and only writes pictures into one output folder. Add `Gleek3Deekc.exe mcp ...` as a server in your AI app. See [AI assistant access](GUIDE.md#ai-assistant-access-mcp-server) for the settings entry. | `install_mcp_exe.bat` |
| **USD and CAD files** (STEP, IGES, BREP) | The packaged program does not read these on its own. USD is about 50 MB; CAD is several hundred MB. Each part is tested after it installs. | `install_formats_exe.bat` for both, or `install_formats_exe.bat usd` / `install_formats_exe.bat cad` for one |
| **Visual search** | Find models by what they look like instead of by name (CPU only, a few hundred MB). See [Visual search](GUIDE.md#visual-search). | `install_visual_search_exe.bat` |

<table align="center">
  <tr>
    <td align="center" width="50%">
      <img src="images/NvidiaOptix_Gleek3Deek.jpg" alt="Path tracing with NVIDIA OptiX" width="100%">
      <br>
      <sub><i>Path tracing with NVIDIA OptiX (F9)</i></sub>
    </td>
    <td align="center" width="50%">
      <img src="images/Gleek3DeekMCP2.webp" alt="AI assistant access through MCP" width="100%">
      <br>
      <sub><i>AI assistant access through MCP</i></sub>
    </td>
  </tr>
</table>

### Good to know

- Keep the whole unzipped folder together: `Gleek3Deek.exe` needs the files beside it. It starts at once. (A single-file exe, from `build_exe.bat onefile`, takes a few seconds on every launch because it unpacks itself to a temporary folder.)

> [!TIP]
> The exe is not code-signed, so Windows SmartScreen may say "Windows protected your PC". Choose **More info → Run anyway**. Some antivirus tools also flag PyInstaller programs by mistake; you can always run from source instead.

---

## Run from source

You need **Python 3.10 – 3.13**.

| Platform | Command |
|---|---|
| **Windows** | Double-click `run.bat` |
| **macOS / Linux** | `./run.sh` (on a Wayland desktop the script switches Qt to X11 for you; to force a platform yourself, set `QT_QPA_PLATFORM`) |

On first launch the script creates a private `.venv`, installs the dependencies and starts the app. You can also pass a folder or a model file, for example `./run.sh path/to/models`. Manual install steps are in the [guide](GUIDE.md#quick-start-from-source).

---

## Essential shortcuts

| Key | Action |
|---|---|
| Double-click | Open a model in the viewer |
| `M` | Cycle MatCap materials |
| `D` | Split compare (MatCap vs normal shading) |
| `K` | Compare two models side by side |
| `Shift+W` | Edges over shaded |
| `Ctrl+1`…`5` / `Ctrl+0` | Rate the selected files / clear the rating |
| `Ctrl+T` | Edit tags |
| Arrow keys | Previous / next model in the viewer |
| `Ctrl+B` | Hide / show the side panels |
| `F` / `Home` | Frame the selection or measurement / the whole model |
| `Esc` | Back out one step (measure mode, pin placement, selection), then close the viewer |

The complete list is under [Controls](GUIDE.md#controls).

---

## Documentation

New here? Read the **[quick start](QUICKSTART.md)** (about five minutes). The **[user guide](GUIDE.md)** covers everything in detail: the library, every panel and tool, the command-line mode, supported formats, building the exe and troubleshooting. What changed in each version is in the [release notes](docs/release-notes/); the notes for the version being prepared sit at the top level.

## Contributing

Issues and pull requests are welcome. When reporting a model that won't open, please include the file format, the exact text of the error box, and (if you can share it) a small sample file. To run the tests: `pip install pytest` then `pytest` (see the [guide](GUIDE.md#running-the-tests)).

## License

Gleek3Deek is released under the MIT License (see `LICENSE`). It depends on [PySide6](https://doc.qt.io/qtforpython/) (LGPL), [VTK](https://vtk.org/) (BSD), [NumPy](https://numpy.org/) (BSD) and, optionally, [assimp-py](https://pypi.org/project/assimp-py/) / [Assimp](https://github.com/assimp/assimp) (BSD), [DracoPy](https://pypi.org/project/DracoPy/) / [Draco](https://github.com/google/draco) (Apache-2.0), [meshoptimizer](https://pypi.org/project/meshoptimizer/) / [meshoptimizer](https://github.com/zeux/meshoptimizer) (MIT) and [CadQuery](https://github.com/CadQuery/cadquery) (Apache-2.0), each under its own license.
