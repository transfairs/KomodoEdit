"""Blame in the editor: who last changed each line, in a margin of its
own.

Komodo Edit has no source control; this follows the usual blame view:
the commit, date and author on the first line of each run of lines from
the same commit, the commit's subject as the tooltip, and a click
showing the commit. The blame is of the buffer as it is (git blame
--contents -), so unsaved lines show as not committed and the margin
follows edits after a short pause.
"""
import datetime

from PySide6.QtCore import QEvent, QObject, QProcess, QTimer, Signal
from PySide6.QtWidgets import QToolTip
from pyside6_scintilla import Scintilla

from qtedit import environ, vcs

# ISciMoz's unused fifth margin (MARGIN_UNUSED).
BLAME_MARGIN = 4
REFRESH_DELAY_MS = 800
AUTHOR_WIDTH = 16  # characters of the author's name shown
NOT_COMMITTED = "Not Committed Yet"  # git blame's own words for these lines
_TEXT_CHANGES = Scintilla.ModificationFlags.InsertText | Scintilla.ModificationFlags.DeleteText


def describe(line):
    """The margin text for a BlameLine."""
    if not line.committed:
        return NOT_COMMITTED
    date = datetime.datetime.fromtimestamp(line.author_time).strftime("%Y-%m-%d")
    author = line.author if len(line.author) <= AUTHOR_WIDTH else line.author[:AUTHOR_WIDTH - 1] + "\u2026"
    return f"{line.short_hash[:7]} {date} {author}"


def tooltip(line):
    if not line.committed:
        return NOT_COMMITTED
    when = datetime.datetime.fromtimestamp(line.author_time).strftime("%Y-%m-%d %H:%M")
    return f"{line.short_hash}  {line.author}, {when}\n{line.summary}"


class Blame(QObject):
    """The blame margin of one editor; stop() takes it away."""

    commitRequested = Signal(str)  # a full hash: the user clicked its line
    failed = Signal(str)  # git's message when there's nothing to blame
    updated = Signal()

    def __init__(self, editor, root, path):
        super().__init__(editor)
        self.editor = editor
        self.root = root
        self.path = path
        self.lines = []  # [BlameLine], one per line of the buffer
        self._process = None
        self._pending = False
        self._timer = QTimer(self, singleShot=True, interval=REFRESH_DELAY_MS)
        self._timer.timeout.connect(self.refresh)
        editor.setMarginTypeN(BLAME_MARGIN, Scintilla.MarginType.Text)
        editor.setMarginSensitiveN(BLAME_MARGIN, True)
        editor.setMarginMaskN(BLAME_MARGIN, 0)
        editor.modified.connect(self._on_modified)
        editor.marginClicked.connect(self._on_margin_clicked)
        editor.viewport().installEventFilter(self)
        self.refresh()

    def stop(self):
        self._timer.stop()
        if self._process is not None:
            self._process.finished.disconnect()
            self._process.kill()
            self._process.waitForFinished(1000)
            self._process = None
        editor = self.editor
        editor.modified.disconnect(self._on_modified)
        editor.marginClicked.disconnect(self._on_margin_clicked)
        editor.viewport().removeEventFilter(self)
        editor.marginTextClearAll()
        editor.setMarginWidthN(BLAME_MARGIN, 0)
        editor.setMarginSensitiveN(BLAME_MARGIN, False)
        self.deleteLater()

    def refresh(self):
        """Blame the buffer again (once the running blame is done)."""
        if self._process is not None:
            self._pending = True
            return
        self._pending = False
        process = QProcess(self)
        process.setWorkingDirectory(self.root)
        process.setProcessEnvironment(environ.process_environment())
        process.finished.connect(lambda *_a, p=process: self._finished(p))
        self._process = process
        process.start("git", vcs.blame_args(vcs.relative_path(self.root, self.path)))
        process.write(self.editor.current_text().encode("utf-8"))
        process.closeWriteChannel()

    def is_busy(self):
        return self._process is not None or self._pending or self._timer.isActive()

    def _finished(self, process):
        self._process = None
        out = bytes(process.readAllStandardOutput()).decode("utf-8", "replace")
        err = bytes(process.readAllStandardError()).decode("utf-8", "replace")
        ok = process.exitStatus() == QProcess.ExitStatus.NormalExit and process.exitCode() == 0
        process.deleteLater()
        if self._pending:
            self.refresh()
            return
        if not ok:
            self.lines = []
            self._show()
            self.failed.emit(err.strip() or process.errorString())
            return
        self.lines = vcs.parse_blame(out)
        self._show()
        self.updated.emit()

    def _show(self):
        editor = self.editor
        editor.marginTextClearAll()
        style = Scintilla.StylesCommon.LineNumber
        widest = ""
        previous = None
        for index, line in enumerate(self.lines):
            if line.commit != previous:
                text = describe(line)
                editor.marginSetText(index, text)
                editor.marginSetStyle(index, style)
                if len(text) > len(widest):
                    widest = text
            previous = line.commit
        width = editor.textWidth(style, widest or NOT_COMMITTED) + 10
        editor.setMarginWidthN(BLAME_MARGIN, width)

    def line_at(self, index):
        if 0 <= index < len(self.lines):
            return self.lines[index]
        return None

    def _on_modified(self, mod_type, *_rest):
        if int(mod_type) & int(_TEXT_CHANGES):
            self._timer.start()

    def _on_margin_clicked(self, position, _modifiers, margin):
        if margin != BLAME_MARGIN:
            return
        line = self.line_at(self.editor.lineFromPosition(position))
        if line is not None and line.committed:
            self.commitRequested.emit(line.commit)

    def _margin_left(self):
        return sum(self.editor.marginWidthN(m) for m in range(BLAME_MARGIN))

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.ToolTip:
            x = event.pos().x()
            left = self._margin_left()
            if left <= x < left + self.editor.marginWidthN(BLAME_MARGIN):
                editor = self.editor
                visible = editor.firstVisibleLine() + event.pos().y() // max(1, editor.textHeight(0))
                line = self.line_at(editor.docLineFromVisible(visible))
                if line is not None:
                    QToolTip.showText(event.globalPos(), tooltip(line), editor)
                    return True
        return False
