# Gleek3Deek v0.9.2

(In progress. Entries are added here as each change is made.)

## New

- **The animation settings moved into the side panel.** *File → Export animation…* now opens the **Animation** tab of the Scene panel (the existing scene controls are on its **View** tab) instead of a floating window, so the viewport stays clear while you preview. Settings are remembered between sessions and the sections fold away. The **Preview** slider has a **Play** button that loops the preview at the frame rate; touching the viewport, leaving the tab or opening another model puts the view back. Export is a button on the tab.

- **Export animation: animated WebP.** A new format beside GIF, MP4 and PNG frames. It keeps smooth shading without GIF's 256-colour banding, makes a much smaller file, can hold a transparent background, and needs neither ffmpeg nor an extra package (it uses the WebP encoder that comes with Qt). Command line: `--animate webp`.
- **Export animation: length in seconds.** The dialog has a *Length* box tied to *Frames* and *Frames per second*: change any one and the others follow (within 8 to 360 frames). Command line: `--duration SEC`.
- **Export animation: time estimate for path-traced exports.** The dialog shows roughly how long the render will take, worked out from how fast earlier path-traced exports ran on your computer (it appears after your first one), and the progress bar shows the time left.
- Fixed: the animation preview now honours *Frame the fully exploded model* (only the export did before), so the preview matches the export.
- Fixed: dragging the preview slider off its start position no longer flashes the fully exploded picture for a moment (the first picture was measuring the end framing on screen).
- New: **Shape** for animations (16:9, 4:3, 1:1, 4:5, 9:16). The pictures are cut from the middle of the viewport, and an outline over the viewport shows what is kept, so the exported shape no longer depends on the side panel's width. Command line: `--aspect`.
- New: **Start view / End view** in the Animation tab. Set the camera, press Set, and the animation flies between the two views (round the model, not through it), along with the explode and camera turn. Replaces Zoom out when used.
- Fixed: the frame outline (and any running preview) now goes away when you switch to another panel such as Materials or Environment, not only when you leave the Animation tab.
- Changed: the Animation tab's explode *Direction* now starts as **As in the Parts panel**, so the two agree until you choose a direction for the animation. The Parts panel points to the Animation tab, and using its explode controls ends a running preview instead of fighting it.
- Changed: the Animation tab has two explicit modes, **Your view** and **Preview**, instead of a slider that could be "off". It opens in Your view, where the viewport is yours and you compose the start and end views; Preview shows a frame of the animation (button, slider or Play) and gives your view back when you touch the viewport, use the Parts explode controls, or leave the tab. The frame you last chose is remembered, and **Set** for the start/end views is only available in Your view, so it always takes the camera you can see. (This replaces the short-lived "preview is never off" behaviour, which hid your own framing while you were trying to set the start view.)
