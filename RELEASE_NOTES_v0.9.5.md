# Gleek3Deek v0.9.5

(In progress. Entries are added here as each change is made.)

## New

- **Cancel now works inside a path-traced frame.** When you exported a path-traced animation and pressed Cancel, nothing happened until the frame being drawn was finished (the clicks were ignored while a picture was being drawn), which at high quality could be a long wait. The picture is now drawn in passes of 32 samples, the export's progress window hears the click between passes, and the export stops within one pass: the frame is dropped, the viewport is put back as it was, and "Animation export cancelled" is shown. A plain path-traced screenshot (no progress window) is unchanged. Only the passes can be interrupted: the denoiser, which runs after the last pass, takes a moment and is not.
- Fixed: **in the packaged program, the shape outline and "Dim outside the outline" did not show when the dimming was ticked** (the outline came back when it was unticked, and the dimming never showed). The packaged program bundles VTK 9.7, which removed the call (`AddActor2D`) the dimming used; the source install, on VTK 9.6, still had it, so only the exe failed, and the error was swallowed. The dimming now uses `AddViewProp`/`RemoveViewProp`, which both versions have. If the dimming ever cannot be drawn again, the outline still shows and the message line says why, and an outline that cannot be drawn is reported too, not hidden. A test now stops the app calling the two removed methods.

- **One VTK version for source and exe.** `requirements.txt` now asks for VTK 9.7.2 (`vtk>=9.7.2,<9.8`). The source install (`run.bat`) had been on 9.6.2 while the exe build used 9.7.2, which is how the dimming bug hid. To bring an existing source install in line: `.venv\Scripts\python.exe -m pip install "vtk>=9.7.2,<9.8"`.

- **USD and CAD files in the packaged program.** New `install_formats_exe.bat` (in the zip beside the other two) adds usd-core (USD) and cadquery (STEP, IGES, BREP) to the `extras` folder; run it with `usd` or `cad` to choose one. Each part is tested inside the program after installing (`Gleek3Deekc.exe formats-check`). In the packaged program, the error for a missing reader now names the script. The program's list of bundled standard-library modules was widened for cadquery (a first check failed with "No module named 'timeit'").
