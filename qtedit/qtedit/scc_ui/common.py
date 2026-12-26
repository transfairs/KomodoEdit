"""What the SCC windows share: the output logger (ko.scc.logger), the
embedded diff view of the commit and history windows (their
diff.xul browser) and small helpers.

The logger adds a notification per command (tags "scc" and the
system's name, its severity from the result), appends the command and
its output to the Version Control pane's Log tab, and offers to show
the Notifications widget ("Show SCC Output Messages?", which the
Source Code Control preferences answer for good).
"""

import os
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QWidget

from qtedit import dialogs
from qtedit.diff_view import DiffWindow

SUCCESS, ABORTED, FAILURE = "success", "aborted", "failure"
LOG_SEPARATOR = "\n" + "-" * 67 + "\n"


def display_path(path):
    if not path:
        return ""
    from qtedit import remotefiles
    return path if remotefiles.is_remote(path) else os.path.normpath(path)


def prefs():
    from qtedit.prefs import get_global_prefs
    return get_global_prefs()


class SCCLog(QObject):
    """The text of the Log tab (scin-sccoutput), shared by the windows."""

    appended = Signal(str)

    def __init__(self):
        super().__init__()
        self.text = ""

    def append(self, text):
        text = (text or "").strip()
        if not text:
            return
        chunk = LOG_SEPARATOR + text
        self.text += chunk
        self.appended.emit(chunk)


_log = None


def scc_log():
    global _log
    if _log is None:
        _log = SCCLog()
    return _log


def add_message(name, severity, title, details):
    """logger.addMessage: a notification and the Log tab's text."""
    from qtedit import notify
    notification = notify.notifications().add(
        name or "SCC", ["scc", name or ""], f"scc-message-{time.time_ns()}", severity=severity,
        description=title or "", details=details or "", progress=100, max_progress=100)
    scc_log().append(details or title)
    return notification


def report(window, backend, command, paths, text, result, extra=""):
    """logger.reportSCCAction: "<cmd>[ aborted| failure] on <path>[, ...
    (N files/directories)].", the executable, the command, the paths and
    the output in the details; then show()."""
    from qtedit import notify
    severity = {SUCCESS: notify.P_INFO, ABORTED: notify.P_WARNING, FAILURE: notify.P_ERROR}[result]
    description = command + {SUCCESS: "", ABORTED: " aborted", FAILURE: " failure"}[result]
    paths = list(paths) or [""]
    title = f"{description} on {display_path(paths[0])}"
    if len(paths) > 1:
        title += f", ... ({len(paths)} files/directories)"
    title += f"{extra}."
    executable = "SCC"
    if backend is not None:
        executable = getattr(backend, "executable", None) or backend.name
    output = f"{executable} {command}\n" + "".join(f"    {p}\n" for p in paths) + (text or "")
    message = add_message(backend.name if backend is not None else "SCC", severity, title, output)
    if window is not None:
        show(window, message)
    return message


def widget_shown(window, widget_id):
    """ko.uilayout.isTabShown."""
    try:
        pane = window.pane_with(widget_id)
    except (KeyError, AttributeError):
        return False
    return pane.isVisible() and pane.current_widget_id() == pane.tab_of(widget_id)


def show(window, message=None):
    """logger.show: ask to show the Notifications widget, then focus
    the message there."""
    from qtedit import notifications_pane
    widget_id = notifications_pane.WIDGET_ID
    shown = widget_shown(window, widget_id)
    if not shown:
        if dialogs.yes_no(prefs(), "Show SCC Output Messages?", "Yes", do_not_ask_pref="show_scc_tab",
                          parent=window) == "Yes":
            shown = True
            window.pane_with(widget_id).show_widget(widget_id)
    if shown and message is not None:
        widget = getattr(window, "_notifications", None)
        if widget is not None:
            QTimer.singleShot(0, lambda: widget.focus_notification(message))


class DiffPane(DiffWindow):
    """diff.xul inside another window: loadDiffResult(diff, cwd)."""

    def __init__(self, parent=None):
        super().__init__("", parent=parent)
        self.setWindowFlags(Qt.WindowType.Widget)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        # Esc closes the dialog around it, not this view.
        for action in list(QWidget.actions(self)):
            self.removeAction(action)
        # F7, F8 and F9 only while the pane has the focus: it sits in the
        # main window too (the Version Control pane).
        for action in self.actions.values():
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.addAction(action)

    def load_diff(self, diff, cwd=None):
        self.cwd = cwd
        self.view.setReadOnly(False)
        self.view.setText(diff or "")
        self.view.setReadOnly(True)
        self.view.emptyUndoBuffer()
        self.view.gotoPos(0)

    def text(self):
        return self.view.getText().rstrip("\0")

    def move_to_editor(self):
        self.moveToEditorRequested.emit("\n".join(self._lines()))


def connect_diff_pane(pane, window):
    """Reveal and Move to Editor act in the main window."""
    if window is not None and hasattr(window, "_connect_diff_window"):
        window._connect_diff_window(pane)
