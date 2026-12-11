# Gleek3Deek v0.9.6

(In progress. Entries are added here as each change is made.)

## Fixed

- **Models whose colour is stored per vertex as floats were white in the path-traced view.** A glTF `COLOR_0` is normally floats, and the path tracer only read 8-bit colours, so a scan such as "Place de la Nation" rendered white and over-bright with its surface detail missing, while the shaded view looked right. Vertex colours are now read as 8-bit, 16-bit or float.
- **File > Export / convert… failed with "'bool' object is not iterable".** The menu passed Qt's "checked" flag to the export dialog as if it were a list of chosen parts. Exporting from the Parts list was not affected. The menu now opens the dialog normally, and the dialog ignores any stray flag.
- **BREP, STEP and IGES files would not load when running from source (run.bat) once VTK was 9.7.** cadquery's OpenCASCADE package is built for exactly VTK 9.6.2, so it cannot share an environment with the VTK 9.7 the program needs. When cadquery is installed into the `extras` folder (`.venv\Scripts\python -m pip install --upgrade --target extras cadquery`), the CAD reader's separate process now uses it with its own matching VTK. The "needs an OpenCASCADE backend" message now gives that command. The packaged program was not affected.
