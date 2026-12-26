"""The Version Control pane of the bottom panel (scc/widget.xul,
widget.js): Commit Changes, Project History and File History of the
repository of the SCC context, and the Log of the SCC commands' output
(log.xul). Outside version control it offers to check out or clone a
repository. It reloads when shown, when the Places directory or the
current file changes and after SCC commands.
"""

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QPushButton, QStackedWidget, QTabWidget, QVBoxLayout, QWidget

from qtedit.scc_ui import common
from qtedit.scc_ui.commit import CommitView
from qtedit.scc_ui.history import HistoryView

WIDGET_ID = "scc-widget"
LABEL = "Version Control"
NOT_UNDER_VC = "Current Places directory does not appear to be under version control"
TABS = ["commit", "history", "historyFile", "log"]


class VersionControlWidget(QWidget):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.current_root = None
        self.enabled = False
        self.loaded = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.deck = QStackedWidget()
        self.deck.setObjectName("deck")
        layout.addWidget(self.deck)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("scc-tabs")
        self.tabs.setDocumentMode(True)
        self.commit = CommitView(controller, embedded=True)
        self.history = HistoryView(controller, embedded=True)
        self.history_file = HistoryView(controller, embedded=True, single_file=True)
        self.log = QPlainTextEdit()
        self.log.setObjectName("scin-sccoutput")
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.log.setPlainText(common.scc_log().text)
        common.scc_log().appended.connect(self._append_log)
        for widget, label in ((self.commit, "Commit Changes"), (self.history, "Project History"),
                              (self.history_file, "File History"), (self.log, "Log")):
            self.tabs.addTab(widget, label)
        self.tabs.currentChanged.connect(lambda _i: self.reload_tab())
        self.deck.addWidget(self.tabs)
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.addStretch(1)
        description = QLabel(NOT_UNDER_VC)
        description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        description.setWordWrap(True)
        page_layout.addWidget(description)
        self.checkout_button = QPushButton("Checkout/Clone a Repository")
        self.checkout_button.clicked.connect(lambda: controller.do_command("cmd_SCCcheckout"))
        page_layout.addWidget(self.checkout_button, 0, Qt.AlignmentFlag.AlignCenter)
        self.retry_button = QPushButton("Retry")
        self.retry_button.clicked.connect(self.retry)
        page_layout.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignCenter)
        page_layout.addStretch(1)
        self.deck.addWidget(page)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(100)  # widget.js debounces its reload
        self._timer.timeout.connect(lambda: self.reload(force=False))

    def _append_log(self, chunk):
        self.log.moveCursor(self.log.textCursor().MoveOperation.End)
        self.log.insertPlainText(chunk)
        self.log.moveCursor(self.log.textCursor().MoveOperation.End)

    def shown(self):
        return self.isVisible()

    def schedule_reload(self):
        self._timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.schedule_reload()

    def retry(self):
        """Retry: cmd_refreshStatus, then look again."""
        window = self.controller.window
        if hasattr(window, "_refresh_status"):
            window._refresh_status()
        self.current_root = None
        QTimer.singleShot(0, lambda: self.reload(force=True))

    def reload(self, force=False):
        """widget.js reload: only while shown; the tabs follow another
        repository root."""
        if not self.shown():
            return
        root = self.controller.repository_root()
        self.enabled = self.controller.current_backend() is not None and bool(root)
        self.deck.setCurrentIndex(0 if self.enabled else 1)
        if root == self.current_root and not force:
            self.reload_tab(only_file=True)
            return
        self.current_root = root
        self.loaded = {}
        if self.enabled:
            self.reload_tab()

    def reload_tab(self, only_file=False):
        """The selected tab's content (shouldReload)."""
        if not self.enabled or not self.shown():
            return
        name = TABS[self.tabs.currentIndex()]
        if name == "commit" and not only_file:
            self.commit.reload()
        elif name == "history" and not only_file:
            self.history.controller_reload()
        elif name == "historyFile":
            path = self.controller.current_file()
            if self.loaded.get("historyFile") != path:
                self.loaded["historyFile"] = path
                self.history_file.controller_reload()

    def status_changed(self, directories):
        """file_status: something below the root changed."""
        root = self.current_root
        if root and any(d == os.path.normcase(os.path.normpath(root))
                        or d.startswith(os.path.normcase(os.path.normpath(root)).rstrip(os.sep) + os.sep)
                        for d in directories):
            if self.shown() and TABS[self.tabs.currentIndex()] == "commit":
                self.commit.reload()
        elif root is None and self.shown():
            self.schedule_reload()
