"""Gleek3Deek folder operations: copying and moving whole folders (no Qt, so it can be tested without a screen).

The same rules as for files hold: nothing is ever overwritten (a folder whose name is taken gets a number), local drives
only, and a move that fails half way puts nothing back in a worse state: the original is only removed once the copy is
complete, and a half-made copy is cleaned up."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field

import fileops


@dataclass
class FolderPlan:
    items: list = field(default_factory=list)        # (source folder, destination path)
    skipped: list = field(default_factory=list)      # (source folder, reason)


def plan_folder_transfer(folders, dest: str, move: bool, protected=lambda p: False) -> FolderPlan:
    """What copying or moving `folders` into `dest` would do, and what is left alone and why."""
    plan = FolderPlan()
    dest = os.path.abspath(dest)
    if not os.path.isdir(dest):
        for f in folders:
            plan.skipped.append((f, "the destination is not a folder"))
        return plan
    taken: set = set()
    for src in folders:
        src = os.path.abspath(src)
        name = os.path.basename(src.rstrip("\\/")) or src
        if any(os.path.normcase(src) == os.path.normcase(p) for p, _d in plan.items):
            continue
        if not os.path.isdir(src):
            plan.skipped.append((src, "it is not a folder any more"))
        elif not (fileops.is_local(src) and fileops.is_local(dest)):
            plan.skipped.append((src, "only local drives are supported"))
        elif fileops._inside(dest, src) or os.path.normcase(dest) == os.path.normcase(src):
            plan.skipped.append((src, "a folder cannot be put inside itself"))
        elif os.path.normcase(os.path.dirname(src)) == os.path.normcase(dest):
            plan.skipped.append((src, "it is already in that folder"))
        elif move and protected(src):
            plan.skipped.append((src, "this folder cannot be moved from here"))
        else:
            target = fileops.unique_path(dest, name, "number", taken)
            taken.add(fileops._nc(target))
            plan.items.append((src, target))
    return plan


def copy_folder(src: str, dst: str):
    """Copy a folder tree to `dst` (which must not exist). Links are copied as links, not followed. A partial copy is removed."""
    if os.path.exists(dst):
        raise OSError(f"{dst} already exists")
    try:
        shutil.copytree(src, dst, symlinks=True)
    except Exception:
        shutil.rmtree(dst, ignore_errors=True)
        raise


def move_folder(src: str, dst: str):
    """Move a folder to `dst` (which must not exist): a rename on the same drive, otherwise a copy and then removal of the
    original. If anything fails before the copy is complete the original is untouched and the partial copy is removed."""
    if os.path.exists(dst):
        raise OSError(f"{dst} already exists")
    try:
        os.rename(src, dst)
        return
    except OSError:
        pass                                          # another drive (or a lock): fall through to copy and remove
    copy_folder(src, dst)
    try:
        shutil.rmtree(src)
    except OSError:
        # the copy is complete but the original could not be fully removed (something in it is open): say so
        raise OSError(f"The folder was copied to {dst}, but the original could not be removed completely (a file in it may be open)")
