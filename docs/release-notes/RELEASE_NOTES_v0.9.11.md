# Gleek3Deek v0.9.11

A clickable axes gizmo that snaps to the matching standard view, Cut/Copy/Paste added to the Edit menu, and disabled
menu items now actually look disabled instead of staying bright white.

## Added

- **Click an arm of the axes gizmo to snap to that view.** The little X/Y/Z compass in the bottom-left corner (`A` to
  toggle it) was only ever a passive orientation indicator. Clicking one of its arms now jumps the camera to the
  matching standard view -- front, back, left, right, top or bottom -- exactly as if you'd pressed that view's number
  key, so the gizmo doubles as a quick mouse-driven way to snap the view without leaving the keyboard shortcuts in
  the dark.
- **Cut, Copy and Paste in the Edit menu.** `Ctrl+X` / `Ctrl+C` / `Ctrl+V` and the gallery's right-click menu already
  did this; the Edit menu now lists the same three actions too, so they're reachable by mouse and discoverable by a
  screen reader without needing the right-click menu or the shortcuts. Cut and Copy are enabled only while a file is
  selected; Paste is enabled only while the clipboard actually holds files (matching the right-click menu's own
  checks), so the menu's enabled/greyed state always matches what pressing it would do.

## Fixed

- **Disabled menu items now actually look disabled.** Right-click or dropdown menus (the gallery, the folder tree,
  the menu bar) greyed out an unselectable item correctly, but its text stayed the same bright white as every
  selectable item -- the dark stylesheet never set a colour for `QMenu::item:disabled`, so it fell back to the
  theme's normal text colour. Added that rule, so a disabled item's text is now visibly grey everywhere in the app.
