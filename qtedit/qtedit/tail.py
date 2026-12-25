"""The Watch File Viewer (tail/tail.xul): a read-only editor on a file
that reloads it when it changes on disk and stays at its end. Used by
Tools > Watch File... and Help > Troubleshooting > View Log File."""
import os
import sys

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QVBoxLayout, QWidget)

from qtedit import eol

POLL_MS = 200  # window.setInterval('CheckFile()', 200)
LOG_NAME = "pystderr.log"


def log_path():
    """<userDataDir>/pystderr.log: here beside prefs.json."""
    from qtedit.prefs import _prefs_file_path
    return os.path.join(os.path.dirname(_prefs_file_path()), LOG_NAME)


class _Tee:
    """stderr that also goes to the log file (Komodo redirects its
    stderr to pystderr.log)."""

    def __init__(self, stream, log):
        self._stream = stream
        self._log = log

    def write(self, text):
        if self._stream is not None:
            self._stream.write(text)
        try:
            self._log.write(text)
            self._log.flush()
        except (OSError, ValueError):
            pass
        return len(text)

    def flush(self):
        if self._stream is not None:
            self._stream.flush()

    def __getattr__(self, name):
        return getattr(self._stream, name)


def start_log(path=None):
    """Truncates the log (one per session, as Komodo's) and tees stderr
    and Qt's messages into it. Returns the path, None if it can't be
    written."""
    from PySide6.QtCore import qInstallMessageHandler
    path = path or log_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        log = open(path, "w", encoding="utf-8")
    except OSError:
        return None
    sys.stderr = _Tee(sys.stderr, log)

    def qt_message(_mode, _context, message):
        sys.stderr.write(message + "\n")
    qInstallMessageHandler(qt_message)
    return path


class TailWindow(QDialog):
    """tail.xul: "Watch: name (dir)", the path, the file in a read-only
    editor scrolled to the end, and Close."""

    def __init__(self, path, parent=None):
        super().__init__(parent)
        from qtedit.editor import CodeEditor
        self.path = path
        self.setWindowFlag(Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(f"Watch: {os.path.basename(path)} ({os.path.dirname(path)})")
        self.resize(600, 400)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("File Path: "))
        header = QLineEdit(path)
        header.setReadOnly(True)
        row.addWidget(header, 1)
        layout.addLayout(row)
        layout.addSpacing(8)  # <separator />
        self.view = CodeEditor(self)
        self.view.setReadOnly(True)
        self.view.set_lexer_for_filename(path)
        self.view.usePopUp(0)  # SC_POPUP_NEVER: build_context_menu instead
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._context_menu)
        layout.addWidget(self.view, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setIcon(QIcon())  # XUL buttons have none
        layout.addWidget(buttons)
        self._stamp = None
        self.check_file()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.check_file)
        self._timer.start(POLL_MS)

    def _context_menu(self, pos):
        menu = self.build_context_menu()
        menu.exec(self.view.mapToGlobal(pos))
        menu.deleteLater()

    def build_context_menu(self):
        """Copy, Select All and (share/sources/logs.js) Share, on the
        selection or the whole file."""
        from PySide6.QtWidgets import QMenu
        from qtedit import share
        menu = QMenu(self)
        copy = menu.addAction("Copy", self.view.copy)
        copy.setEnabled(not self.view.selectionEmpty())
        menu.addAction("Select All", self.view.selectAll)
        if share.MODULES:
            menu.addSeparator()
            share.add_menu(menu, "Share", lambda: share.editor_content(self.view),
                           lambda: {"title": self.windowTitle(), "language": "text"}, self)
        return menu

    def _disk_stamp(self):
        try:
            st = os.stat(self.path)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def check_file(self):
        """CheckFile: reload when it differs on disk, then go to the end."""
        stamp = self._disk_stamp()
        if stamp == self._stamp:
            return
        self._stamp = stamp
        try:
            text = eol.read_text(self.path)
        except (OSError, UnicodeDecodeError):
            text = ""
        self.view.setReadOnly(False)
        self.view.setText(text)
        self.view.setReadOnly(True)
        self._go_to_end()

    def _go_to_end(self):
        self.view.gotoLine(self.view.lineCount() - 1)  # scimoz.gotoLine(lineCount-1)
        self.view.scrollCaret()

    def showEvent(self, event):
        super().showEvent(event)
        QWidget.setFocus(self.view)  # ScintillaEdit.setFocus is SCI_SETFOCUS
        # Scrolled again once the view has its height.
        QTimer.singleShot(0, self, self._go_to_end)


def watch_file(path, parent=None):
    window = TailWindow(path, parent)
    window.show()
    return window


def view_error_log(parent=None, path=None):
    """ko.help.viewErrorLog: the open log window, else a new one."""
    path = path or log_path()
    for window in (parent.findChildren(TailWindow) if parent is not None else []):
        if window.path == path and window.isVisible():
            window.raise_()
            window.activateWindow()
            return window
    if not os.path.exists(path):
        QMessageBox.warning(parent, "Komodo", f"The log file does not exist: '{path}'")
        return None
    sys.stderr.flush()
    return watch_file(path, parent)
