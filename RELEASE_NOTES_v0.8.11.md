# Gleek3Deek v0.8.11

(In progress. Entries are added here as each change is made.)

## New

## Changed

- Behind the scenes: every on/off setting is now read through one shared helper (`settings_util.setting_bool`) instead of 40 copies of the same line, so a saved value is always interpreted the same way.
- The greys and borders used by the Notes, AI, Environment and MatCap panels now come from one shared `theme.py`, so the panels match each other (the preview and thumbnail frames are now the same colour).
- The main stylesheet now takes its background, border, muted-text and accent colours from `theme.py` too (the result is identical, so nothing looks different), meaning a future colour change is made in one place.

## Fixed
