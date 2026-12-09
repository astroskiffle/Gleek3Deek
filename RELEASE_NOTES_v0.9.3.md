# Gleek3Deek v0.9.3

(In progress. Entries are added here as each change is made.)

## New

- **MCP server for AI assistants** (`python main.py mcp --allow FOLDER --out FOLDER`). An AI assistant such as Claude can now find models, read their audit, and make screenshots, control maps, reference sheets and animations on your computer, and see the results. Tools: `gleek_version`, `gleek_list_models`, `gleek_inspect`, `gleek_render`, `gleek_animate`. It runs over standard input and output only (no network), reads models only from the folders you allow, writes pictures only into the output folder (a new sub-folder per call, nothing replaced), cannot move, edit or delete anything, and runs one render at a time. It uses the render command underneath, so it needs a desktop session and, for path tracing, an NVIDIA RTX card. Needs the optional `mcp` package; runs from source or the `.venv` (not in the packaged .exe yet). See the guide's "AI assistant access" section for the config entry.
