# Gleek3Deek v0.9.2

(In progress. Entries are added here as each change is made.)

## New

- **Export animation: animated WebP.** A new format beside GIF, MP4 and PNG frames. It keeps smooth shading without GIF's 256-colour banding, makes a much smaller file, can hold a transparent background, and needs neither ffmpeg nor an extra package (it uses the WebP encoder that comes with Qt). Command line: `--animate webp`.
- **Export animation: length in seconds.** The dialog has a *Length* box tied to *Frames* and *Frames per second*: change any one and the others follow (within 8 to 360 frames). Command line: `--duration SEC`.
- **Export animation: time estimate for path-traced exports.** The dialog shows roughly how long the render will take, worked out from how fast earlier path-traced exports ran on your computer (it appears after your first one), and the progress bar shows the time left.
