"""The zip file for a GitHub release, made by build_exe.bat: the program, and nothing that the program saved beside itself.

    python release_zip.py list FOLDER LIST        write down which files a fresh build consists of (before any data is put back)
    python release_zip.py zip FOLDER LIST ZIP     put exactly those files in ZIP, inside one folder named after FOLDER

The list decides, not a set of names to leave out: a library, an index, notes or add-ons that are put back after the build are not on it,
and neither is any kind of file the program may start to save one day.
"""
from __future__ import annotations

import os
import sys
import zipfile

PERSONAL = ("gleek3deek-library.json", "notes/", "library-backups/", "extras/")        # never in a release, whatever the list says


def program_files(folder: str) -> list:
    """The files under `folder`, relative to it, with forward slashes."""
    out = []
    for root, _dirs, names in os.walk(folder):
        out += [os.path.relpath(os.path.join(root, n), folder).replace(os.sep, "/") for n in names]
    return sorted(out)


def personal(files) -> list:
    return [f for f in files if f.lower().startswith(PERSONAL)]


def write_list(folder: str, list_path: str) -> int:
    files = program_files(folder)
    if not files:
        raise ValueError(f"no files in {folder}")
    if personal(files):
        raise ValueError("this is not a fresh build, it holds saved data: " + ", ".join(personal(files)[:5]))
    os.makedirs(os.path.dirname(os.path.abspath(list_path)), exist_ok=True)
    with open(list_path, "w", encoding="utf-8") as f:
        f.write("\n".join(files) + "\n")
    return len(files)


def write_zip(folder: str, list_path: str, zip_path: str) -> int:
    with open(list_path, encoding="utf-8") as f:
        files = [ln for ln in f.read().split("\n") if ln]
    if not files or personal(files):
        raise ValueError(f"{list_path} is not the list of a fresh build")
    top, part = os.path.basename(os.path.abspath(folder)), zip_path + ".part"
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
            for f in files:
                z.write(os.path.join(folder, *f.split("/")), f"{top}/{f}")
        os.replace(part, zip_path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return len(files)


def main(argv: list) -> int:
    try:
        if len(argv) == 3 and argv[0] == "list":
            write_list(argv[1], argv[2])
        elif len(argv) == 4 and argv[0] == "zip":
            n = write_zip(argv[1], argv[2], argv[3])
            print(f"Release zip: {argv[3]} ({n} files, {os.path.getsize(argv[3]) / 1e6:.0f} MB)")
        else:
            print(__doc__)
            return 2
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        print(f"release zip: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
