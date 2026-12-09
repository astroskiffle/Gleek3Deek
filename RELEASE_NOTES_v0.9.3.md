# Gleek3Deek v0.9.3

(In progress. Entries are added here as each change is made.)

## New

- **MCP server for AI assistants** (`python main.py mcp --allow FOLDER --out FOLDER`). An AI assistant such as Claude can now find models, read their audit, and make screenshots, control maps, reference sheets and animations on your computer, and see the results. Tools: `gleek_version`, `gleek_list_models`, `gleek_inspect`, `gleek_render`, `gleek_animate`. It runs over standard input and output only (no network), reads models only from the folders you allow, writes pictures only into the output folder (a new sub-folder per call, nothing replaced), cannot move, edit or delete anything, and runs one render at a time. It uses the render command underneath, so it needs a desktop session and, for path tracing, an NVIDIA RTX card. Needs the optional `mcp` package; runs from source or the `.venv` (not in the packaged .exe yet). See the guide's "AI assistant access" section for the config entry.
- Changed: the default **bead-blasted aluminium** looks like matte metal in both views. In the path-traced view it is less metallic and rougher (it was close to dark steel), and in the plain views it uses its own, less metallic and blurrier setting (it was close to polished chrome with hard black reflection bands). Other materials are unchanged.
- MCP server: an animation now comes back as its first, middle and last frames instead of only the first, so an explode can be checked end to end; a refused call is answered with the reason (`ok: false` and a message) instead of a generic tool error.
- Audit: new `--parts` section (CLI) listing every part with its number, name, place in the file, size, centre, faces, colour, maps and visibility; the MCP `gleek_inspect` tool takes it as `sections: ["parts"]`, so an assistant can see what a model is made of before exploding or rendering it.
- MCP `gleek_inspect`: parts and textures come back as one line each, with `parts_limit` (default 100) and `parts_sort` (file order, faces or size), so a model with hundreds of parts does not flood the conversation.
- Render command: `--show-parts` and `--hide-parts` choose which parts appear in a picture or animation, by number (as in the Parts tab), range or name (a name also matches a folder in the file). The MCP tools `gleek_render` and `gleek_animate` take them as `show_parts` and `hide_parts`.
