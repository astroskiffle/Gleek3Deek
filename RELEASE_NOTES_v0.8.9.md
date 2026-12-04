# Gleek3Deek v0.8.9

(In progress. Entries are added here as each change is made.)

## New
- **Explode slider (Materials & parts → Parts).** Moves the parts of a model apart from its centre so you can look into an assembly; 0 % puts them back together. Works on every part including hidden ones, the selection outline follows, and Measure is turned off while the parts are apart. A **Style** choice (radial, or along X, Y or Z like a technical drawing) and **Keep parts from overlapping** (on by default) push apart parts whose boxes still overlap, using their real sizes, so a small part comes out of the shell around it. Picture only: exports and files are unchanged. New module `viewer_explode.py`.
