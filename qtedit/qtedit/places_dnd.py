"""Drag and drop in the Places file tree (places.js _finishDrop and
finishFileCopyOperation, koPlaceTreeView.treeOperationWouldConflict):
dropped files and folders move into the folder under the mouse, or are
copied with Ctrl. The dialogs are the main window's; this is the logic.
"""
import os
import re
import shutil
import time

# places.properties
CANT_DROP_ON_ITSELF = "places.doDrop: can't drop directory {} onto itself"
CANT_DROP_ON_PARENT = "places.doDrop: can't drop the item {} onto its parent."
CANT_DROP_ON_DESCENDANT = "places.doDrop: can't drop the item {} onto its descendant {}."
DRAG_ONE = "Drag {} to folder {}?"
DRAG_MANY = "Drag these {} items to folder {}?"
DRAG_TITLE = "Places Drag/Drop in Progress"
DRAG_SUPPRESSED = "Drag/drop suppressed due to Preferences/Places/Drag & Drop"
UNSAVED_ONE = "The file {} has unsaved changes. {} without saving?"
UNSAVED_MANY = "The files {} have unsaved changes. {} without saving?"
SAVE_FIRST_TITLE = "Save changes first?"
FILE_EXISTS_TITLE = "File already exists"
SOURCE_AND_TARGET = "For source file: {},\ntarget file: {}."
OVERWRITE = "Overwrite"
COPY_WITH_NEW_NAME = "Copy with New Name"
CANCEL = "Cancel"
OVERWRITE_PROMPT = "Overwrite file {}?"
NEW_NAME_PROMPT = "Save file {} with a new name, or overwrite?"
NAME_EXISTS = "File {} exists"
NEW_NAME_TITLE = '"Enter a new name for the copied file";'  # sic, places.properties
DIR_EXISTS_TITLE = "Directory already exists"
DIR_EXISTS_PROMPT = "Replacing a directory within Komodo isn't supported"
SAME_DIR_TITLE = "Not moving the file anywhere"
SAME_DIR_PROMPT = "You can't move a file into its own directory"
FOLLOWING_FILES = "For the following files:"
COPIED = "Copied {} to {}"
MOVED = "Moved {} to {}"

ALLOW_PREF = "placesAllowDragDropItemsToFolders"

# koIPlaceTreeView's answers
OK = 0
COPY_FILENAME_CONFLICT = 1
MOVE_SAME_DIR = 2
MOVE_OTHER_DIR_FILENAME_CONFLICT = 3
COPY_MOVE_WOULD_KILL_DIR = 4


def drop_problem(sources, target, copying):
    """_finishDrop's checks: the message for a drop that can't be done,
    else None."""
    target = target.rstrip(os.sep) or os.sep
    for source in sources:
        source = source.rstrip(os.sep) or os.sep
        if source == target:
            return CANT_DROP_ON_ITSELF.format(source)
        if os.path.dirname(source) == target and not copying:
            return CANT_DROP_ON_PARENT.format(source)
        if target.startswith(source.rstrip(os.sep) + os.sep):
            return CANT_DROP_ON_DESCENDANT.format(source, target)
    return None


def first_use(prefs):
    """Bug 98484: the first move sets the prefs to "don't ask, move"."""
    if not prefs.has_local(ALLOW_PREF):
        prefs.set(ALLOW_PREF, False)
        prefs.set("donotask_" + ALLOW_PREF, True)
        prefs.set("donotask_action_" + ALLOW_PREF, "Yes")


def drag_prompt(sources, target):
    if len(sources) == 1:
        return DRAG_ONE.format(os.path.basename(sources[0].rstrip(os.sep)), target)
    return DRAG_MANY.format(len(sources), target)


def unsaved_prompt(paths, copying):
    operation = "Copy" if copying else "Move"
    if len(paths) == 1:
        return UNSAVED_ONE.format(paths[0], operation)
    return UNSAVED_MANY.format(", ".join(paths), operation)


def conflict(source, target, copying):
    """treeOperationWouldConflict: OK or what is in the way."""
    final = os.path.join(target, os.path.basename(source.rstrip(os.sep)))
    if os.path.dirname(source.rstrip(os.sep)) == target.rstrip(os.sep):
        return COPY_FILENAME_CONFLICT if copying else MOVE_SAME_DIR
    if os.path.lexists(final):
        if os.path.isdir(final):
            # Copying a directory merges it; moving one isn't supported.
            return OK if copying else COPY_MOVE_WOULD_KILL_DIR
        return COPY_FILENAME_CONFLICT if copying else MOVE_OTHER_DIR_FILENAME_CONFLICT
    return OK


def format_size(size):
    """_formatNumber: "12,345 bytes"."""
    return f"{size:,} bytes"


def format_file_info(path):
    """_formatFileInfo. (Komodo printed the current time as the
    modification time, `Date(value)` being a string of now.)"""
    try:
        info = os.stat(path)
    except OSError:
        return f"{path}."
    return f"{path}, {format_size(info.st_size)}, modified at {time.strftime('%c', time.localtime(info.st_mtime))}."


def suggested_name(base, target, exists=None):
    """_getNewSuggestedName: "x Copy.txt", "x Copy 2.txt", ... free in
    `target`, with the part to select (start, end)."""
    exists = exists or (lambda name: os.path.lexists(os.path.join(target, name)))
    copy_part = " Copy"
    pattern = re.compile(r"^(.*?)(?:(" + copy_part + r")(?: (\d+))?)?(\..*)?$", re.S)
    match = pattern.match(base)
    for _ in range(1000):
        stem, copy, number, ext = match.group(1), match.group(2), match.group(3), match.group(4) or ""
        if number is not None:
            name = f"{stem}{copy} {int(number) + 1}{ext}"
        elif copy is not None:
            name = f"{stem}{copy} 2{ext}"
        else:
            name = f"{stem}{copy_part}{ext}"
        if not exists(name):
            return name, len(stem), len(name) - len(ext)
        match = pattern.match(name)
    return name, len(stem), len(name) - len(ext)


def following_files(paths):
    """The alert text listing files that were left alone."""
    return FOLLOWING_FILES + ", ".join(
        f"source file: {os.path.basename(p.rstrip(os.sep))}, directory:{os.path.dirname(p.rstrip(os.sep))}"
        for p in paths)


def transfer(source, target, copying, new_path=None):
    """doTreeOperation / doTreeCopyWithDestNameAndURI: the new path."""
    destination = new_path or os.path.join(target, os.path.basename(source.rstrip(os.sep)))
    if copying:
        if os.path.isdir(source) and not os.path.islink(source):
            shutil.copytree(source, destination, symlinks=True, dirs_exist_ok=True)
        else:
            shutil.copy2(source, destination, follow_symlinks=False)
    else:
        if os.path.isdir(destination) and not os.path.isdir(source):
            raise OSError(f"{destination} is a directory")
        os.replace(source, destination) if os.path.isfile(destination) else shutil.move(source, destination)
    return destination
