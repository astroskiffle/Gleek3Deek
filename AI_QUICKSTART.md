# AI quick-start (no ComfyUI experience needed)

Gleek3Deek's AI features turn a view of your 3D model into a picture, and can repaint or enlarge its textures. The AI itself is done by **ComfyUI**, a free separate program that runs on your own computer. Nothing is uploaded anywhere. Gleek3Deek works fully without any of this; you only need it if you want the AI panel, **Edit with AI**, **Upscale textures** or **Texture with TRELLIS.2**.

## 1. What you need

- A Windows PC with a recent **NVIDIA graphics card** (8 GB of video memory is a comfortable minimum for the built-in workflow). AMD and Intel work with ComfyUI too but are slower or fiddlier. Without a GPU it will run, but very slowly.
- About **15-20 GB of free disk space** for ComfyUI and the models.

## 2. Install ComfyUI (pick one)

**Option A: Comfy Desktop (easiest).** Download the installer from [comfy.org/download](https://www.comfy.org/download), run it, open the app, tick the licence box and press **Install**. When the build shows *Running*, ComfyUI is ready. Models go in `%LOCALAPPDATA%\Comfy-Desktop\ComfyUI-Shared`. ([Install guide](https://docs.comfy.org/installation/desktop/windows))

**Option B: Portable (no installer).** Download the package for your GPU from the [ComfyUI releases](https://github.com/comfyanonymous/ComfyUI/releases), unpack it with 7-Zip, and double-click `run_nvidia_gpu.bat`. When the black window says *To see the GUI go to: http://127.0.0.1:8188*, it is running. Keep that window open while you use it. ([Portable guide](https://docs.comfy.org/installation/comfyui_portable_windows))

## 3. Download the models

ComfyUI is only the engine; it needs model files, which are big. For Gleek3Deek's **Built-in** workflow you need two kinds:

| What | Put it in the models folder | Notes |
|---|---|---|
| An **SDXL checkpoint** | `checkpoints` | The picture-making model. Optionally add an SDXL *Turbo* checkpoint for the **Fast** quality setting. |
| An **SDXL ControlNet** (depth or Canny) | `controlnet` | Lets the AI follow the shape of your model. Use the one matching the map you send. |
| An **upscale model** (optional) | `upscale_models` | Only for **Upscale textures** / the Upscale action. Names like `4x-...` tell Gleek3Deek the factor. |

Download from [Hugging Face](https://huggingface.co) or [Civitai](https://civitai.com) (search "SDXL" and "SDXL ControlNet depth"). Restart ComfyUI afterwards so it sees the new files. In Comfy Desktop the models folder is under the path in step 2; in the portable version it is `ComfyUI\models`.

## 4. Connect Gleek3Deek

1. Make sure ComfyUI is running.
2. In Gleek3Deek press `Ctrl+Shift+F12` (or **Panels -> AI**) and open the **Settings** tab.
3. Check the address. The portable version uses `http://127.0.0.1:8188` (the default). Comfy Desktop may use a different port; if **Connect** fails, look at the address ComfyUI shows (in its window or browser tab) and type that instead.
4. Press **Connect**. You should see the ComfyUI version and your GPU, and your checkpoints and ControlNets appear in the lists. Pick one of each.

## 5. Your first picture

1. Load a model and frame it the way you want.
2. In the AI panel's **Generate** tab, leave the workflow on **Built-in**, tick one map (**Depth** is a good start) and keep quality on **Balanced**.
3. Type a **Prompt** (for example "worn bronze statue, museum lighting") and press **Generate**.
4. The first run is slow because ComfyUI loads the models; later ones are quicker (about 45 seconds at 768 px on an 8 GB card). The picture appears in the **Result** tab; click it to save or copy.

Move the camera and press **Generate** again for a new view.

## 6. Texture tools (Textures tab)

- **Edit with AI...** repaints a texture from a prompt. Lower **Denoise** keeps more of the original. Nothing on disk is changed; **Revert** restores the model.
- **Upscale textures...** enlarges many textures at once with an upscale model and saves them in an `<model>_upscaled` folder.

## 7. Texture with TRELLIS.2 (optional, heavier)

This paints a whole part from a reference photo. It needs extra setup:

- ComfyUI must run **on the same computer** as Gleek3Deek.
- Install the [ComfyUI-Trellis2](https://github.com/visualbruno/ComfyUI-Trellis2) node pack (Comfy Desktop: use its Manager / custom nodes; portable: put it in `ComfyUI\custom_nodes` and follow its readme), then restart ComfyUI.
- The TRELLIS.2 model downloads itself on the first run (several GB), so the first run takes a while. It was tested on an 8 GB card with the FP8 model.

Start with the built-in workflow first, and add this later.

## 8. Going further: your own workflows (Flux and other models)

The Built-in workflow is just a starting point. Gleek3Deek can run **any ComfyUI workflow you make or download**, so you can use newer, more capable models such as Flux.3 Klein for sharper results at higher resolutions.

1. Build or open a workflow in ComfyUI and check it works there.
2. Save it with **Save (API Format)** (the normal save will be rejected).
3. In the AI panel, **Generate** tab, choose **Load workflow...** and pick the file.
4. Tick the maps to send. They fill the workflow's Load Image nodes in order, your prompt replaces its positive prompt, and the seed is set for you. Everything else stays as saved.

A working example is included: `examples/Gleek3Deek_Flux3_image_edit.json` (Flux.3 Klein image edit). It needs the [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF) node pack and the model files named inside it (GGUF model, text encoder, VAE), which ComfyUI will report as missing until you download them. Saved workflows can also be added to the **Actions** tab for reuse.

## If something goes wrong

- **Connect fails:** ComfyUI is not running yet, or the address/port is wrong (see step 4).
- **A "missing model" or "missing node" message:** that is ComfyUI's own wording; download the named model into the right folder and restart ComfyUI.
- **Out of memory:** use fewer maps, a smaller output size, **Fast** quality, or **Edit in tiles** for textures.
- **Very slow first run:** normal; models are loading.
- **Still stuck:** the full details are in the AI sections of `GUIDE.md`.
