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
import threading
import time

from PySide6.QtCore import QObject, Signal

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


_MISSING = object()


def remote_state(uri, service=None):
    """A remote file's (mtime, size) as koRemoteFileInfo has them (Komodo
    compares those for remote files rather than reading them again), None
    for no file there, _MISSING when the server can't be asked."""
    try:
        info = (service or remotefiles.service()).stat(uri)
    except (OSError, remotefiles.RemoteError):
        return _MISSING
    return None if info is None else ("remote", info.mtime, info.size)


def note_disk_state(editor, check_network=False):
    """koDocument._lastmd5 after a load or save; for a remote file, its
    stats, when checkNetworkDiskFile (`check_network`) is on."""
    if editor.filepath and remotefiles.is_remote(editor.filepath):
        editor.disk_noted_at = time.monotonic()
        state = remote_state(editor.filepath) if check_network else None
        editor.disk_md5 = None if state is _MISSING else state
        return
    editor.disk_md5 = file_md5(editor.filepath) if editor.filepath else None


class RemoteStats(QObject):
    """koFileStatusService's background look at remote files: their
    stats come from a worker thread, so a slow or unreachable server
    never holds up the window; the check on focus compares with what it
    found last.

    The worker has its own connections and never asks anything (no
    login or host key prompts): it logs in with what the window's
    connections were given this session, else the server's saved
    password, else gives up on that server until the next time."""

    finished = Signal()
    _done = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.states = {}  # uri -> (monotonic time asked, state)
        self._running = False
        self._service = None
        self._done.connect(self._on_done)

    def is_running(self):
        return self._running

    def start(self, uris):
        """Stat these remote files in the background (once at a time)."""
        uris = sorted(set(uris))
        if self._running or not uris:
            return False
        main = remotefiles.service()
        if self._service is None:
            self._service = remotefiles.RemoteService(servers_file=main.servers_file)
        self._service.timeout, self._service.expiry = main.timeout, main.expiry
        self._service._sessions.update(main._sessions)
        self._running = True
        threading.Thread(target=self._run, args=(self._service, uris), daemon=True,
                         name="qtedit-remote-stats").start()
        return True

    def _run(self, service, uris):
        results = {}
        for uri in uris:
            asked = time.monotonic()
            results[uri] = (asked, remote_state(uri, service))
        self._done.emit(results)

    def _on_done(self, results):
        self._running = False
        self.states.update(results)
        self.finished.emit()

    def state_for(self, editor):
        """What the last look found for the editor's file since it was
        loaded or saved: a state, or _MISSING."""
        asked, state = self.states.get(editor.filepath, (None, _MISSING))
        if asked is None or asked < getattr(editor, "disk_noted_at", 0):
            return _MISSING
        return state

    def differs(self, editors):
        """Whether the last look found a change for one of the editors."""
        for editor in editors:
            state = self.state_for(editor)
            if state is not _MISSING and state != getattr(editor, "disk_md5", None):
                return True
        return False


def checkable(editor):
    """Editors backed by a local file (not untitled, not a toolbox
    snippet)."""
    return bool(getattr(editor, "filepath", None)) and getattr(editor, "toolbox_item", None) is None


def classify(editors, check_network=False, remote_stats=None):
    """_view_checkDiskFiles: (changed, removed, conflicted) editors.
    Changed files have no unsaved changes, conflicted ones do. Remote
    files only with checkNetworkDiskFile (`check_network`), from what
    `remote_stats` (RemoteStats) found in the background; without it
    they are stat'ed here and now.

    Deliberate deviation: Komodo reports a deleted file again on every
    window focus until its view is closed; here it is reported once (until
    it is saved or comes back)."""
    changed, removed, conflicted = [], [], []
    for editor in editors:
        if not checkable(editor):
            continue
        last = getattr(editor, "disk_md5", None)
        if remotefiles.is_remote(editor.filepath):
            if not check_network:
                continue
            current = (remote_stats.state_for(editor) if remote_stats is not None
                       else remote_state(editor.filepath))
            if current is _MISSING:
                continue
            if last is None and current is not None:
                editor.disk_md5 = current  # first look (the pref was off)
                continue
            if current is None:
                if last is not None:
                    editor.disk_md5 = None
                    removed.append(editor)
                continue
        elif not os.path.exists(editor.filepath):
            if last is not None:
                editor.disk_md5 = None
                removed.append(editor)
            continue
        else:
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
