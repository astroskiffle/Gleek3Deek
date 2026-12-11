# Gleek3Deek v0.9.6

(In progress. Entries are added here as each change is made.)

## Fixed

- **Models whose colour is stored per vertex as floats were white in the path-traced view.** A glTF `COLOR_0` is normally floats, and the path tracer only read 8-bit colours, so a scan such as "Place de la Nation" rendered white and over-bright with its surface detail missing, while the shaded view looked right. Vertex colours are now read as 8-bit, 16-bit or float.
- **File > Export / convert… failed with "'bool' object is not iterable".** The menu passed Qt's "checked" flag to the export dialog as if it were a list of chosen parts. Exporting from the Parts list was not affected. The menu now opens the dialog normally, and the dialog ignores any stray flag.
