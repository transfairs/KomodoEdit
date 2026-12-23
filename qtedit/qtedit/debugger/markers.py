"""A file's breakpoints as markers in its editor's symbol margin; a
click there cycles the line's breakpoint (none, enabled, disabled)."""

import os

from PySide6.QtCore import QObject, QTimer

from qtedit import remotefiles
from qtedit.editor import (
    BREAKPOINT_MARKERS,
    MARKER_BREAKPOINT,
    MARKER_BREAKPOINT_COND,
    MARKER_BREAKPOINT_DISABLED,
)


def editor_path(editor):
    """The absolute path breakpoints are kept under, None for an untitled
    or remote buffer."""
    path = getattr(editor, "filepath", None)
    if not path or remotefiles.is_remote(path):
        return None
    return os.path.abspath(path)


def marker_for(bp):
    if not bp.enabled:
        return MARKER_BREAKPOINT_DISABLED
    return MARKER_BREAKPOINT_COND if bp.is_conditional else MARKER_BREAKPOINT


class EditorBreakpoints(QObject):

    def __init__(self, editor, manager):
        super().__init__(editor)
        self.editor = editor
        self.manager = manager
        self._handles = {}  # marker handle -> the breakpoint's line when drawn
        self._syncing = False
        self._sync_pending = False
        self._reset = False
        editor.breakpointClicked.connect(self._on_clicked)
        editor.modified.connect(self._on_modified)
        manager.changed.connect(self._on_changed)
        self.redraw()

    def path(self):
        return editor_path(self.editor)

    def _on_clicked(self, line):
        path = self.path()
        if path is not None:
            self._sync_now()
            self.manager.cycle(path, line + 1)

    def _on_changed(self, path):
        if not self._syncing and path == self.path():
            self.redraw()

    def redraw(self):
        editor = self.editor
        for marker in BREAKPOINT_MARKERS:
            editor.markerDeleteAll(marker)
        self._handles = {}
        path = self.path()
        if path is None:
            return
        last = editor.lineCount()
        for bp in self.manager.for_path(path):
            if 1 <= bp.line <= last:
                handle = editor.markerAdd(bp.line - 1, marker_for(bp))
                self._handles[handle] = bp.line

    def _on_modified(self, _mod_type, _position=0, _length=0, lines_added=0, *_rest):
        # Lines added or removed move the markers. Replacing the whole
        # text (setText, a reload) first empties the buffer, which piles
        # every marker onto line 1: the breakpoints stay where they were.
        if lines_added < 0 and self.editor.textLength() == 0:
            self._reset = True
        if lines_added and self._handles and not self._sync_pending:
            self._sync_pending = True
            QTimer.singleShot(0, self, self._sync_now)

    def _sync_now(self):
        """The markers moved with the text: their breakpoints follow."""
        self._sync_pending = False
        path = self.path()
        if self._reset:
            self._reset = False
            self.redraw()
            return
        if path is None or not self._handles:
            return
        moves = {}
        lost = False
        for handle, line in list(self._handles.items()):
            now = self.editor.markerLineFromHandle(handle)
            if now < 0:
                lost = True
            elif now + 1 != line:
                moves[line] = now + 1
                self._handles[handle] = now + 1
        if moves:
            self._syncing = True
            try:
                self.manager.move_lines(path, moves)
            finally:
                self._syncing = False
        if moves or lost:
            self.redraw()
