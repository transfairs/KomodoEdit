"""Komodo IDE's commit window and the Version Control pane's Commit
Changes tab (scc/commit.xul, commit.js).

The changed files of the paths are listed in two groups: "Committing"
(the files picked for the commit, by double click, Enter or Space)
and "Modified", each name in its status color; the selected file's
diff shows on the right. Untracked files picked are added before the
commit. Past messages come back from the history menu (the last 20,
commit_message_history). With more than scc_commit_max_files changed
files there is no picking: everything listed is committed.

Komodo bugs not copied:
- a failed commit raised a ReferenceError (sccSvc was undefined in the
  error branch) instead of showing the failure;
- a message from the history came back without its lines after the
  first (left over from a summary line with a description box);
- git refused the commit the user had just confirmed without a message
  (it needs --allow-empty-message).
"""

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QPlainTextEdit,
                               QPushButton, QSplitter, QToolButton, QVBoxLayout, QWidget)

from qtedit import dialogs
from qtedit.scc_backends import base
from qtedit.scc_ui import common
from qtedit.scc_ui.service import color_for_var, error_text, run_async

TITLE = "Committing Changes"
NO_CHECKED = "No files have been checked."
NO_MESSAGE = "You have not entered a check-in message. Commit anyway?"
NO_HISTORY = "There are no commit history messages."
MAX_FILES_WARNING = ("Too many files have changed, individual selection and sorting has been disabled. Committing "
                     "will commit all files listed.")
NO_FILES = "No files to commit"
HISTORY_PREF = "commit_message_history"
HISTORY_SIZE = 20
MAX_FILES_PREF = "scc_commit_max_files"
GROUP_STAGED, GROUP_DIRTY = "staged", "dirty"
PATH_ROLE = Qt.ItemDataRole.UserRole + 1
KIND_ROLE = Qt.ItemDataRole.UserRole + 2  # "file", "group", "empty"

# getStatusIdentifier: koISCC status -> (file_scc_status state, label).
STATUS_IDENTIFIERS = {
    base.STATUS_UNKNOWN: ("unknown", "Untracked"),
    base.STATUS_OK: ("ok", "OK"),
    base.STATUS_MODIFIED: ("edit", "Modified"),
    base.STATUS_ADDED: ("added", "Added"),
    base.STATUS_DELETED: ("delete", "Removed"),
    base.STATUS_REPLACED: ("delete", "Replaced"),
    base.STATUS_MODIFIED_PROPERTY: ("edit", "Modified Property"),
    base.STATUS_CONFLICT: ("conflict", "Conflict"),
}
STATE_COLORS = {"ok": "scc-ok", "edit": "scc-modified", "added": "scc-new", "delete": "scc-deleted",
                "conflict": "scc-conflict"}


def status_identifier(status):
    return STATUS_IDENTIFIERS.get(status, ("unknown", "Untracked"))


def remember_message(prefs, message):
    """commit_message_history: the message first, at most 20."""
    history = [m for m in list(prefs.get(HISTORY_PREF) or []) if m != message]
    prefs.set(HISTORY_PREF, ([message] + history)[:HISTORY_SIZE])


def history_label(message):
    return message if len(message) <= 50 else message[:50] + "..."


class _Entry:
    def __init__(self, path, relative_path, status):
        self.path = path
        self.relative_path = relative_path
        self.state, self.label = status_identifier(status)
        self.staged = False


class CommitView(QWidget):
    """commit.xul's content; embedded (the pane's tab) or in the dialog."""

    def __init__(self, controller, backend=None, paths=None, message=None, callback=None, embedded=False,
                 parent=None):
        super().__init__(parent)
        self.controller = controller
        self.backend = backend
        self.paths = sorted(paths) if paths else []
        self.callback = callback
        self.embedded = embedded
        self.entries = {}  # path -> _Entry
        self.max_files_reached = False
        self.loading = False
        self.committing = False
        self._build()
        if message:
            self.summary.setPlainText(message)
        self.summary.selectAll()
        if backend is not None and self.paths:
            self.load_list(reset=True)

    def _build(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(4, 4, 4, 4)
        self.selection = QListWidget()
        self.selection.setObjectName("selection")
        self.selection.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.selection.itemSelectionChanged.connect(self.on_select)
        self.selection.itemDoubleClicked.connect(lambda _i: self.toggle_selected())
        self.selection.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.selection.customContextMenuRequested.connect(self._context_menu)
        self.selection.installEventFilter(self)
        left_layout.addWidget(self.selection, 1)
        self.max_files_warning = QLabel(MAX_FILES_WARNING)
        self.max_files_warning.setObjectName("maxFilesWarning")
        self.max_files_warning.setWordWrap(True)
        self.max_files_warning.setVisible(False)
        left_layout.addWidget(self.max_files_warning)
        self.summary = QPlainTextEdit()
        self.summary.setObjectName("commit-summary")
        self.summary.setPlaceholderText("Commit Summary")
        self.summary.setMaximumHeight(90)
        left_layout.addWidget(self.summary)
        buttons = QHBoxLayout()
        self.recent = QToolButton()
        self.recent.setObjectName("recent")
        self.recent.setToolTip("Message History")
        self.recent.setText("\u25be")
        self.recent.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.recent_menu = QMenu(self.recent)
        self.recent_menu.aboutToShow.connect(self.load_recent_menu)
        self.recent.setMenu(self.recent_menu)
        buttons.addWidget(self.recent)
        self.open_dialog = QToolButton()
        self.open_dialog.setObjectName("open-dialog")
        self.open_dialog.setToolTip("Open Dialog")
        self.open_dialog.setText("\u2197")
        self.open_dialog.clicked.connect(self.on_open_dialog)
        self.open_dialog.setVisible(self.embedded)
        buttons.addWidget(self.open_dialog)
        self.reload_button = QToolButton()
        self.reload_button.setToolTip("Reload")
        self.reload_button.setText("\u21bb")
        self.reload_button.clicked.connect(self.reload)
        buttons.addWidget(self.reload_button)
        buttons.addStretch(1)
        self.commit_button = QPushButton("Commit")
        self.commit_button.setObjectName("commit")
        self.commit_button.clicked.connect(self.commit)
        buttons.addWidget(self.commit_button)
        left_layout.addLayout(buttons)
        splitter.addWidget(left)
        self.preview = common.DiffPane()
        self.preview.setObjectName("diff")
        common.connect_diff_pane(self.preview, self.controller.window if self.controller else None)
        splitter.addWidget(self.preview)
        splitter.setSizes([320, 480])

    # -- the list ---------------------------------------------------------------------

    def set_target(self, backend, paths):
        """The pane: another repository."""
        self.backend = backend
        self.paths = sorted(paths)
        self.entries = {}
        self.load_list(reset=True)

    def reload(self):
        if self.embedded and self.controller is not None:
            backend, root = self.controller.current_backend(), self.controller.repository_root()
            if backend is not None and root and ([root] != self.paths or backend is not self.backend):
                self.set_target(backend, [root])
                return
        if self.backend is not None:
            self.load_list()

    def load_list(self, reset=False):
        if self.loading or self.backend is None or not self.paths:
            return
        self.loading = True
        backend, paths = self.backend, list(self.paths)

        def done(result, error):
            self.loading = False
            if backend is not self.backend or paths != self.paths:
                return
            if error is not None:
                self.load_diff(error_text(error))
                return
            self._apply_status(result or [], reset)
        run_async(lambda _o: backend.status(paths, True, ""), done, backend)

    def _apply_status(self, items, reset):
        old = {} if reset else self.entries
        self.entries = {}
        for item in items:
            entry = old.get(item.path)
            if entry is None or status_identifier(item.status)[0] != entry.state:
                staged = entry.staged if entry is not None else False
                entry = _Entry(item.path, item.relative_path, item.status)
                entry.staged = staged
            self.entries[item.path] = entry
        self.sort_list()
        if not self.selected_entries():
            files = self._file_items()
            if files:
                self.selection.setCurrentItem(files[0])
            else:
                self.load_diff(NO_FILES)

    def _file_items(self):
        return [self.selection.item(i) for i in range(self.selection.count())
                if self.selection.item(i).data(KIND_ROLE) == "file"]

    def sort_list(self):
        """sortList: the picked files first, by path; past
        scc_commit_max_files only the files, unsorted."""
        selected = {e.path for e in self.selected_entries()}
        self.selection.blockSignals(True)
        self.selection.clear()
        limit = int(common.prefs().get(MAX_FILES_PREF, 250) or 250)
        self.max_files_reached = len(self.entries) > limit
        self.max_files_warning.setVisible(self.max_files_reached)
        entries = list(self.entries.values())
        if self.max_files_reached:
            for entry in entries:
                self._add_file(entry)
        else:
            entries.sort(key=lambda e: e.path)
            for group, label in ((GROUP_STAGED, "Committing"), (GROUP_DIRTY, "Modified")):
                header = QListWidgetItem(label)
                header.setData(KIND_ROLE, "group")
                header.setFlags(Qt.ItemFlag.NoItemFlags)
                font = QFont(header.font())
                font.setBold(True)
                header.setFont(font)
                self.selection.addItem(header)
                members = [e for e in entries if e.staged == (group == GROUP_STAGED)]
                for entry in members:
                    self._add_file(entry)
                if not members:
                    empty = QListWidgetItem("- empty -")
                    empty.setData(KIND_ROLE, "empty")
                    empty.setFlags(Qt.ItemFlag.NoItemFlags)
                    self.selection.addItem(empty)
        for item in self._file_items():
            if item.data(PATH_ROLE) in selected:
                item.setSelected(True)
                self.selection.setCurrentItem(item)
        self.selection.blockSignals(False)

    def _add_file(self, entry):
        item = QListWidgetItem(entry.relative_path or os.path.basename(entry.path))
        item.setData(PATH_ROLE, entry.path)
        item.setData(KIND_ROLE, "file")
        item.setToolTip(f"{entry.label}: {entry.path}")
        color = color_for_var(STATE_COLORS.get(entry.state))
        if color is not None and entry.state != "ok":
            item.setForeground(QColor(color))
        self.selection.addItem(item)
        return item

    def selected_entries(self):
        return [self.entries[i.data(PATH_ROLE)] for i in self.selection.selectedItems()
                if i.data(KIND_ROLE) == "file" and i.data(PATH_ROLE) in self.entries]

    def staged_paths(self):
        return [e.path for e in self.entries.values() if e.staged]

    def on_select(self):
        """The diff of the selected file."""
        entries = self.selected_entries()
        if not entries or self.backend is None:
            return
        entry, backend = entries[0], self.backend
        self._diff_request = getattr(self, "_diff_request", 0) + 1
        request = self._diff_request

        def done(result, error):
            if self.backend is backend and request == self._diff_request:
                self.load_diff(result if error is None else error_text(error), os.path.dirname(entry.path))
        run_async(lambda _o: backend.diff([entry.path], "", ""), done, backend)

    def load_diff(self, diff, cwd=None):
        self.preview.load_diff(diff, cwd)

    def toggle_selected(self):
        """onDoubleClick: pick or unpick the selected files."""
        for entry in self.selected_entries():
            entry.staged = not entry.staged
        self.sort_list()

    def toggle_all(self):
        entries = list(self.entries.values())
        if entries:
            stage = not entries[0].staged
            for entry in entries:
                entry.staged = stage
        self.sort_list()

    def open_selected(self):
        entries = self.selected_entries()
        if entries and self.controller is not None:
            self.controller.window.open_file(entries[0].path)

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if obj is self.selection and event.type() == QEvent.Type.KeyPress and event.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.toggle_selected()
            return True
        return super().eventFilter(obj, event)

    def _context_menu(self, pos):
        menu = self.build_context_menu()
        menu.exec(self.selection.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def build_context_menu(self):
        menu = QMenu(self)
        for label, slot in (("Toggle Selected", self.toggle_selected), ("Toggle All", self.toggle_all),
                            ("Open File", self.open_selected), ("Reload List", self.reload)):
            action = QAction(label, menu)
            action.triggered.connect(slot)
            menu.addAction(action)
        return menu

    # -- the message history -------------------------------------------------------

    def load_recent_menu(self):
        self.recent_menu.clear()
        history = list(common.prefs().get(HISTORY_PREF) or [])
        for message in history:
            action = self.recent_menu.addAction(history_label(message))
            if len(message) > 50:
                action.setToolTip(message)
            # The whole message: Komodo put only its first line back (left
            # over from a summary line with a description box below it).
            action.triggered.connect(lambda _c=False, m=message: self.summary.setPlainText(m))
        if not history:
            self.recent_menu.addAction(NO_HISTORY)
        self.recent_menu.setToolTipsVisible(True)

    def on_open_dialog(self):
        """The pane's Open Dialog button: cmd_SCCcommit."""
        if self.controller is not None:
            self.controller.do_command("cmd_SCCcommit")

    # -- committing -------------------------------------------------------------------

    def commit(self):
        if self.backend is None or self.committing:
            return False
        if self.max_files_reached:
            chosen = list(self.entries.values())
        else:
            chosen = [e for e in self.entries.values() if e.staged]
        if not chosen:
            dialogs.alert(common.prefs(), NO_CHECKED, parent=self)
            return False
        message = self.summary.toPlainText()
        prefs = common.prefs()
        if not message.strip():
            if prefs.get("donotask_scc_no_commit_message", False) and \
                    prefs.get("donotask_action_scc_no_commit_message", "") == "No":
                prefs.set("donotask_scc_no_commit_message", False)
                prefs.set("donotask_action_scc_no_commit_message", "")
            if dialogs.yes_no(prefs, NO_MESSAGE, "No", do_not_ask_pref="scc_no_commit_message",
                              parent=self) == "No":
                self.summary.selectAll()
                self.summary.setFocus()
                return False
        remember_message(prefs, message)
        paths = [e.path for e in chosen]
        added = [e.path for e in chosen if e.state == "unknown"]
        backend = self.backend

        # git refuses an empty message unless told: the user just said to
        # commit without one (Komodo asked, then failed).
        options = "--allow-empty-message" if backend.name == "git" and not message.strip() else ""

        def work(_output):
            if added:
                backend.add(added)
            return backend.commit(paths, message, options)
        self.committing = True
        self.commit_button.setEnabled(False)
        run_async(work, lambda result, error: self.on_commit_completed(backend, paths, result, error), backend)
        return True

    def on_commit_completed(self, backend, paths, result, error):
        self.committing = False
        self.commit_button.setEnabled(True)
        window = self.controller.window if self.controller is not None else None
        text = getattr(result, "output", "") if error is None else error_text(error)
        common.report(window, backend, "commit", paths, text, common.FAILURE if error else common.SUCCESS)
        if self.controller is not None:
            self.controller.status_changed(paths)
        if error is not None:
            title = f"{backend.name} commit failure"
            dialogs.alert(common.prefs(), text or "Commit could not be completed.", title=title, parent=self)
            return
        if self.controller is not None:
            self.controller.revert_views(paths)
            self.controller._refresh_blames()
        if self.callback is not None:
            self.callback(result, error)
        if self.embedded:
            self.summary.setPlainText("")
            self.load_list(reset=True)
        else:
            dialog = self.window()
            QTimer.singleShot(0, dialog.close)


class CommitDialog(QDialog):
    """commit.xul as its own window."""

    def __init__(self, controller, backend, paths, message=None, callback=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setObjectName("scc_commit_window")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(800, 480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.view = CommitView(controller, backend, paths, message, callback, embedded=False, parent=self)
        layout.addWidget(self.view)
        self.view.summary.setFocus()
