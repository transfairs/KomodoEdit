"""Detect open files that changed on disk (views.p.js _view_checkDiskFiles
with koDocument.differentOnDisk), and Komodo's "Show Unsaved Changes"
diff (koDocument.getUnsavedChanges).

Like koDocument, a buffer remembers the md5 of the file as last loaded or
saved (``disk_md5``). A check compares it with the file now on disk and
then remembers the new md5, so each change is reported once.
"""
import difflib
import hashlib
import os

from qtedit import eol, remotefiles

# views.properties
RELOAD_TITLE = "Reload Changed Files and Projects"
RELOAD_PROMPT = "Some open files and/or projects have changed on disk, do you want to reload them?"
CLOSE_TITLE = "Close Deleted Files and Projects"
CLOSE_PROMPT = ("The following open files and/or projects have been deleted from disk.  "
                "Do you want to close them?")
CONFLICT_PROMPT = ('The following files and projects have changed on disk and have unsaved '
                   'changes in Komodo.  You can use "Show Unsaved Changes" to view a diff of '
                   'the files, revert or save your changes.')
CONFLICT_TITLE = "Modified files have changed on disk"


def file_md5(path):
    """The md5 of the file's bytes, or None if it can't be read."""
    try:
        with open(path, "rb") as f:
            return hashlib.md5(f.read()).digest()
    except OSError:
        return None


def note_disk_state(editor):
    """koDocument._lastmd5 after a load or save."""
    editor.disk_md5 = file_md5(editor.filepath) if editor.filepath else None


def checkable(editor):
    """Editors backed by a local file (not untitled, not a toolbox
    snippet)."""
    return bool(getattr(editor, "filepath", None)) and getattr(editor, "toolbox_item", None) is None


def classify(editors):
    """_view_checkDiskFiles: (changed, removed, conflicted) editors.
    Changed files have no unsaved changes, conflicted ones do.

    Deliberate deviation: Komodo reports a deleted file again on every
    window focus until its view is closed; here it is reported once (until
    it is saved or comes back)."""
    changed, removed, conflicted = [], [], []
    for editor in editors:
        # Not checked for remote files (Komodo stat'ed them asynchronously).
        if not checkable(editor) or remotefiles.is_remote(editor.filepath):
            continue
        last = getattr(editor, "disk_md5", None)
        if not os.path.exists(editor.filepath):
            if last is not None:
                editor.disk_md5 = None
                removed.append(editor)
            continue
        current = file_md5(editor.filepath)
        if current == last:
            continue
        editor.disk_md5 = current
        (conflicted if editor.modify() else changed).append(editor)
    return changed, removed, conflicted


def unsaved_changes(path, text):
    """koDocument.getUnsavedChanges: a unified diff of the file on disk
    against the buffer, with an "Index:" line so the path can be found."""
    ondisk = eol.read_text(path).splitlines(True)
    inmemory = text.splitlines(True)
    lines = list(difflib.unified_diff(ondisk, inmemory, path, path + " (unsaved)", lineterm="\n"))
    # unified_diff leaves a line without its EOL as is; keep the output
    # one line per line.
    lines = [line if line.endswith("\n") else line + "\n" for line in lines]
    return "".join([f"Index: {path}\n"] + lines)
