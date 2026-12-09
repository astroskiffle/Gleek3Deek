# Gleek3Deek v0.9.4

(In progress. Entries are added here as each change is made.)

## New

- `build_exe.bat` now checks, before it does anything, whether a program in the `dist` folder is running. Windows will not let a build replace a running program, and Claude Desktop keeps `dist\Gleek3Deekc.exe` running as the MCP server, so the build used to fail with "Access is denied" at the very end. It now stops straight away, lists the running processes and says to quit Claude completely (also from the system tray) first. Only copies inside `dist` count, so an installed copy elsewhere does not stop a build.
