# Gleek3Deek v0.9.4

(In progress. Entries are added here as each change is made.)

## New

- `build_exe.bat` now checks, before it does anything, whether a program in the `dist` folder is running. Windows will not let a build replace a running program, and Claude Desktop keeps `dist\Gleek3Deekc.exe` running as the MCP server, so the build used to fail with "Access is denied" at the very end. It now stops straight away, lists the running processes and says to quit Claude completely (also from the system tray) first. Only copies inside `dist` count, so an installed copy elsewhere does not stop a build.
- `--white-backdrop` on the render command (and `white_backdrop` on `gleek_render` and `gleek_animate`): a plain white background with no sky and no floor, the same as `--no-skybox --no-floor --background white`. A sky, floor or background you give yourself still wins, so `--white-backdrop --floor` keeps the floor.
- A warning for a GIF that is likely to be very large. The Animation tab shows it under the length line when the chosen size and frames could come to roughly 60 MB or more at worst (a GIF keeps every frame in full), suggesting WebP or MP4 or a smaller size. On the command line, a finished GIF over 25 MB prints a note with the same advice.
- The Animation tab's frame outline can now **dim what the pictures leave out**: a **Dim outside the outline** tick under Shape (on by default, remembered) darkens the rest of the viewport, in the normal view and in the path-traced picture. It is drawn inside the 3D view (a see-through window cannot be laid over it), so it never appears in a screenshot or an export, and it goes with the outline when you leave the tab.
- Fixed: **Zoom out** and **Frame the fully exploded model** fitted the model to the whole viewport and the Shape was cut afterwards, so a narrow shape (9:16 or 4:5 in a wide viewport, or 16:9 in a tall one) could cut off parts of the fully exploded model. They now fit the model into the part the outline keeps, in the preview, the export and the path-traced frames.
