# Gleek3Deek v0.9.7

(In progress. Entries are added here as each change is made.)

## Added

- **Asset-management tools for the MCP server (read-only).** `gleek_find_models` searches by name, tag, colour label, rating, size, date, extension, open review notes, saved search or favourite folders, with paging; `gleek_library_info` lists the tags, colours, ratings, favourites and saved searches in use; `gleek_model_files` lists the textures and other files a model needs and which are missing; `gleek_check_folder` reports missing files, possibly unused files, duplicates, empty models and labelled files that are no longer where the library expects. A new `--library FILE` option points the server at the library file (default: the one beside the program). The library is only read, never changed, and only files inside the allowed folders are shown.
