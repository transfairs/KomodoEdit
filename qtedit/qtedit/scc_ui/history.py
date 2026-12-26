"""Komodo IDE's history window and the Version Control pane's Project
History and File History tabs (scc/history.xul, history.js).

The revisions of the selected path (a list of paths shows when there
are several) with message, user, date and, for Perforce, change and
action; the local revision is marked and selected. Selecting a
revision shows its changes; "Diff with local copy" compares it with
the file on disk, "Diff selected revisions" two of them (Enter does
whichever fits the selection). The revision links to the repository's
web service (GitHub, Bitbucket) when there is one. The pane's tabs
show the last scc_history_widget_limit revisions unless filtered.
"""


from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMenu,
                               QPushButton, QSplitter, QStackedWidget, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from qtedit import dialogs
from qtedit.scc_backends import base
from qtedit.scc_ui import common
from qtedit.scc_ui.service import error_text, run_async

COLUMNS = ["Message", "Change", "User", "Date", "Action", "Revision"]
MESSAGE, CHANGE, USER, DATE, ACTION, REVISION = range(6)
NO_HISTORY = "There is no history for the current selection"
LOADING = "Loading history .. "
NO_PREVIOUS = "There are no previous versions to this one."
MAKE_SELECTION = "Make a selection to view the diff"
WIDGET_LIMIT_PREF = "scc_history_widget_limit"
ITEM_ROLE = Qt.ItemDataRole.UserRole + 1
EMPTY_PAGE, LOADING_PAGE, TREE_PAGE = range(3)


class HistoryView(QWidget):
    def __init__(self, controller, backend=None, paths=None, revisions=None, embedded=False, single_file=False,
                 parent=None):
        super().__init__(parent)
        self.controller = controller
        self.backend = backend
        self.paths = list(paths or [])
        self.revisions = list(revisions or ["?"] * len(self.paths))
        self.embedded = embedded
        self.single_file = single_file
        self.items = []  # HistoryItem in the backend's order
        self.local_item = None
        self.local_revision = "?"
        self.cache = {}  # path -> items (the dialog's gSCCHistoryCache)
        self.link_template = None
        self._task = None
        self._build()
        if self.paths:
            self.load()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self.urls = QListWidget()
        self.urls.setObjectName("scc_history_urls_tree2")
        self.urls.currentRowChanged.connect(self.urls_on_selection_change)
        self.urls_box = QWidget()
        box = QVBoxLayout(self.urls_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(QLabel("Files:"))
        box.addWidget(self.urls)
        self.urls_box.setVisible(False)
        layout.addWidget(self.urls_box)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setObjectName("scc_history_items_search_textbox")
        self.search.setPlaceholderText("Filter Entries")
        self.search.textChanged.connect(self.filter)
        top.addWidget(self.search, 1)
        self.view_all = QToolButton()
        self.view_all.setObjectName("view-all")
        self.view_all.setToolTip("View Full Log")
        self.view_all.setText("\u2197")
        self.view_all.clicked.connect(self.open_dialog)
        self.view_all.setVisible(self.embedded)
        top.addWidget(self.view_all)
        reload_button = QToolButton()
        reload_button.setToolTip("Reload")
        reload_button.setText("\u21bb")
        reload_button.clicked.connect(self.reload)
        top.addWidget(reload_button)
        layout.addLayout(top)
        splitter = QSplitter(Qt.Orientation.Vertical)
        layout.addWidget(splitter, 1)
        self.deck = QStackedWidget()
        self.deck.setObjectName("deck")
        for text in (NO_HISTORY, LOADING):
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.addStretch(1)
            label = QLabel(text)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            page_layout.addWidget(label)
            retry = QPushButton("Retry")
            retry.clicked.connect(self.reload)
            page_layout.addWidget(retry, 0, Qt.AlignmentFlag.AlignCenter)
            page_layout.addStretch(1)
            self.deck.addWidget(page)
        tree_page = QWidget()
        tree_layout = QVBoxLayout(tree_page)
        tree_layout.setContentsMargins(0, 0, 0, 0)
        self.tree = QTreeWidget()
        self.tree.setObjectName("scc_history_items_tree2")
        self.tree.setHeaderLabels(COLUMNS)
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setSortingEnabled(False)
        self.tree.itemSelectionChanged.connect(self.history_on_selection_change)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.installEventFilter(self)
        self.tree.setColumnHidden(REVISION, True)
        tree_layout.addWidget(self.tree, 1)
        details = QHBoxLayout()
        self.author_field = QLabel()
        self.author_field.setObjectName("scc_history_author")
        self.uuid_field = QLabel()
        self.uuid_field.setObjectName("scc_history_uuid")
        self.uuid_field.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                                | Qt.TextInteractionFlag.TextSelectableByMouse)
        self.uuid_field.linkActivated.connect(self.on_click_uuid)
        details.addWidget(self.author_field)
        details.addStretch(1)
        details.addWidget(self.uuid_field)
        tree_layout.addLayout(details)
        self.message_field = QLabel()
        self.message_field.setObjectName("scc_history_message")
        self.message_field.setWordWrap(True)
        self.message_field.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tree_layout.addWidget(self.message_field)
        buttons = QHBoxLayout()
        self.buttons = {}
        for key, label, slot in (("selected", "&Diff of Changes", self.diff_selected_revision),
                                 ("local", "Diff with &local copy", self.diff_to_local_version),
                                 ("between", "Diff selected re&visions", self.diff_between_versions)):
            button = QPushButton(label)
            button.clicked.connect(slot)
            buttons.addWidget(button)
            self.buttons[key] = button
        buttons.addStretch(1)
        tree_layout.addLayout(buttons)
        self.deck.addWidget(tree_page)
        splitter.addWidget(self.deck)
        self.diff_pane = common.DiffPane()
        self.diff_pane.setObjectName("diff")
        common.connect_diff_pane(self.diff_pane, self.controller.window if self.controller else None)
        self.diff_pane.load_diff(MAKE_SELECTION)
        splitter.addWidget(self.diff_pane)
        self._update_buttons()

    # -- loading -------------------------------------------------------------------

    def set_target(self, backend, paths, revisions=None):
        self.backend = backend
        self.paths = list(paths)
        self.revisions = list(revisions or ["?"] * len(self.paths))
        self.cache = {}
        self.load()

    def load(self):
        """scc_history_OnLoad."""
        if not self.paths or self.backend is None:
            self.deck.setCurrentIndex(EMPTY_PAGE)
            return
        self.urls.blockSignals(True)
        self.urls.clear()
        for path in self.paths:
            self.urls.addItem(common.display_path(path))
        self.urls.blockSignals(False)
        self.urls_box.setVisible(len(self.paths) > 1)
        p4 = self.backend.name == "p4"
        self.tree.setColumnHidden(ACTION, not p4)
        self.tree.setColumnHidden(CHANGE, not p4)
        self.check_hyperlink_support()
        self.urls.setCurrentRow(0)
        self.urls_on_selection_change(0)

    def reload(self):
        self.cache = {}
        if self.embedded and self.controller is not None:
            self.controller_reload()
            return
        self.load()

    def controller_reload(self):
        """The pane: the repository root, or the current file."""
        controller = self.controller
        if self.single_file:
            path = controller.current_file()
            backend = controller.service.backend_for(path) if path else None
            if backend is None:
                self.backend, self.paths = None, []
                self.deck.setCurrentIndex(EMPTY_PAGE)
                return
            self.set_target(backend, [path])
        else:
            backend, root = controller.current_backend(), controller.repository_root()
            if backend is None or not root:
                self.backend, self.paths = None, []
                self.deck.setCurrentIndex(EMPTY_PAGE)
                return
            self.set_target(backend, [root])

    def check_hyperlink_support(self):
        info = self.controller.web_service(self.paths[0]) if self.controller is not None else None
        self.link_template = info.get("commitTemplate") if info else None

    def urls_on_selection_change(self, row):
        if row < 0 or row >= len(self.paths):
            return
        self.local_revision = self.revisions[row] if row < len(self.revisions) else "?"
        self.load_history_for_url(self.paths[row])

    def current_path(self):
        row = self.urls.currentRow()
        return self.paths[row] if 0 <= row < len(self.paths) else (self.paths[0] if self.paths else None)

    def load_history_for_url(self, path, callback=None):
        self.deck.setCurrentIndex(LOADING_PAGE)
        options = "Li" if self.backend.name == "p4" else ""  # longFormat, follow branches
        limit = -1
        if self.embedded and not self.search.text():
            limit = int(common.prefs().get(WIDGET_LIMIT_PREF, 25) or 25)
        backend = self.backend
        if path in self.cache:
            self._loaded(path, self.cache[path], None, callback)
            return
        if self._task is not None and self._task.running:
            self._task.stop()
        self._task = run_async(lambda _o: backend.history(path, options, limit),
                               lambda result, error: self._loaded(path, result, error, callback, backend), backend)

    def _loaded(self, path, items, error, callback=None, backend=None):
        if backend is not None and backend is not self.backend:
            return
        if error is not None:
            if self._task is not None and self._task.stopped:
                return
            self.deck.setCurrentIndex(EMPTY_PAGE)
            message = error_text(error)
            if self.embedded:
                return  # the pane only logs it (console.warn)
            dialogs.alert(common.prefs(), f"SCC History: {message}" if message else
                          "History could not be retrieved.", parent=self)
            self.window().close()
            return
        items = list(items or [])
        if not self.embedded:
            self.cache[path] = items
        self.items = items
        self._fill(items)
        if not items:
            self.deck.setCurrentIndex(EMPTY_PAGE)
        else:
            self.deck.setCurrentIndex(TREE_PAGE)
            self.mark_revision_as_local(self.local_revision)
            if not self.tree.selectedItems():
                self.tree.topLevelItem(0).setSelected(True)
                self.tree.setCurrentItem(self.tree.topLevelItem(0))
        if self.local_revision == "?":
            title = "History for " + base.path_basename(base.path_norm(path))
        else:
            title = base.path_basename(base.path_norm(path)) + " : local revision is " + self.local_revision
        self.title = title
        if not self.embedded:
            self.window().setWindowTitle(title)
        if callback is not None:
            callback()

    def _fill(self, items):
        self.tree.blockSignals(True)
        self.tree.clear()
        for item in items:
            row = QTreeWidgetItem([item.message.split("\n")[0], item.change, item.author, item.date, item.action,
                                   item.version])
            row.setToolTip(MESSAGE, item.message)
            row.setData(MESSAGE, ITEM_ROLE, item)
            self.tree.addTopLevelItem(row)
        self.tree.blockSignals(False)
        for column in range(len(COLUMNS)):
            if column != MESSAGE:
                self.tree.resizeColumnToContents(column)

    def mark_revision_as_local(self, revision):
        self.local_item = None
        for i in range(self.tree.topLevelItemCount()):
            row = self.tree.topLevelItem(i)
            item = row.data(MESSAGE, ITEM_ROLE)
            if item.version == revision:
                self.local_item = item
                row.setText(REVISION, item.version + " (local revision)")
                self.tree.clearSelection()
                row.setSelected(True)
                self.tree.setCurrentItem(row)
                break

    # -- selection and diffs -------------------------------------------------------------

    def selected_rows(self):
        return sorted(self.tree.indexOfTopLevelItem(r) for r in self.tree.selectedItems())

    def _item(self, index):
        return self.tree.topLevelItem(index).data(MESSAGE, ITEM_ROLE)

    def _current(self):
        row = self.tree.currentItem()
        return row.data(MESSAGE, ITEM_ROLE) if row is not None else None

    def _update_buttons(self):
        count = len(self.tree.selectedItems())
        self.buttons["selected"].setEnabled(count == 1)
        self.buttons["local"].setEnabled(count == 1)
        self.buttons["between"].setEnabled(count == 2)

    def history_on_selection_change(self):
        item = self._current()
        if item is not None and self.tree.selectedItems():
            self.message_field.setText(item.message)
            self.author_field.setText(item.author)
            if self.link_template:
                self.uuid_field.setText(f'<a href="{item.version}">{item.version}</a>')
            else:
                self.uuid_field.setText(item.version)
            self.diff_selected_revision()
        self._update_buttons()

    def on_click_uuid(self, version):
        if not self.link_template:
            return None
        url = self.link_template.replace("%uuid%", version)
        from qtedit import help_menu
        help_menu.open_url(url, common.prefs())
        return url

    def perform_diff(self, path1, version1, path2, version2, filepath, diff_to_local):
        options = ""
        backend = self.backend
        if diff_to_local:
            if backend.name == "p4":
                if self.local_item is not None and self.local_item.path and self.local_item.path != path1:
                    dialogs.alert(common.prefs(), "Cannot perform diff between client file and a depot file on a "
                                  "different branch", parent=self)
                    return None
                path1 = f"{filepath}#{version1}"
            else:
                options = backend.get_value("cmdline_arg_for_diff_revision", version1)

        self._diff_request = getattr(self, "_diff_request", 0) + 1
        request = self._diff_request

        def done(result, error):
            # Only the diff asked for last (a click while one loads).
            if backend is self.backend and request == self._diff_request:
                self.diff_pane.load_diff(result if error is None else error_text(error),
                                         filepath if base.path_isdir(filepath or "") else base.path_dirname(filepath))
        if diff_to_local:
            return run_async(lambda _o: backend.diff([path1], options, ""), done, backend)
        return run_async(lambda _o: backend.diff_revisions(path1, version1, path2, version2, filepath, options, ""),
                         done, backend)

    def diff_selected_revision(self):
        """The changes the selected revision made: it against the one
        before it."""
        item = self._current()
        if item is None:
            return None
        index = self.items.index(item) if item in self.items else -1
        if index < 0:
            return None
        if index >= len(self.items) - 1:
            self._diff_request = getattr(self, "_diff_request", 0) + 1
            self.diff_pane.load_diff(NO_PREVIOUS)
            return None
        previous = self.items[index + 1].version
        return self.perform_diff(item.path or self.current_path(), previous, "", item.version,
                                 self.current_path(), False)

    def diff_to_local_version(self):
        item = self._current()
        if item is None:
            return None
        return self.perform_diff(item.path or self.current_path(), item.version, "", "", self.current_path(), True)

    def diff_between_versions(self):
        rows = self.selected_rows()
        if len(rows) != 2:
            return None
        first, second = self._item(rows[1]), self._item(rows[0])
        return self.perform_diff(first.path or self.current_path(), first.version,
                                 second.path or self.current_path(), second.version, self.current_path(), False)

    def do_default_diff(self):
        count = len(self.tree.selectedItems())
        if count == 1:
            return self.diff_to_local_version()
        if count == 2:
            return self.diff_between_versions()
        return None

    def copy_selected_revision(self):
        item = self._current()
        if item is not None:
            QGuiApplication.clipboard().setText(item.version)

    def eventFilter(self, obj, event):
        if obj is self.tree and event.type() == QEvent.Type.KeyPress and event.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.do_default_diff()
            return True
        return super().eventFilter(obj, event)

    def _context_menu(self, pos):
        menu = self.build_context_menu()
        menu.exec(self.tree.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def build_context_menu(self):
        count = len(self.tree.selectedItems())
        menu = QMenu(self)
        for label, slot, enabled in (("Diff of Changes", self.diff_selected_revision, count == 1),
                                     ("Diff selected revisions", self.diff_between_versions, count == 2),
                                     ("Diff with local copy", self.diff_to_local_version, count == 1),
                                     ("Copy revision number", self.copy_selected_revision, count == 1)):
            action = QAction(label, menu)
            action.setEnabled(enabled)
            action.triggered.connect(slot)
            menu.addAction(action)
        return menu

    # -- filtering -------------------------------------------------------------------

    def filter(self, text):
        """The rows matching the text in any column (the pane loads the
        full history to filter)."""
        def apply():
            needle = text.lower()
            for i in range(self.tree.topLevelItemCount()):
                row = self.tree.topLevelItem(i)
                item = row.data(MESSAGE, ITEM_ROLE)
                haystack = " ".join((item.message, item.change, item.author, item.date, item.action,
                                     item.version)).lower()
                row.setHidden(bool(needle) and needle not in haystack)
        if self.embedded and self.paths and self.backend is not None:
            self.load_history_for_url(self.current_path(), apply)
        else:
            apply()

    def open_dialog(self):
        """The pane's View Full Log: cmd_SCChistory(_File)."""
        if self.controller is not None:
            self.controller.do_command("cmd_SCChistory_File" if self.single_file else "cmd_SCChistory")


class HistoryDialog(QDialog):
    def __init__(self, controller, backend, paths, revisions, parent=None):
        super().__init__(parent)
        self.setObjectName("dialog-scc-history")
        self.setWindowTitle("SCC History")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(760, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.view = HistoryView(controller, backend, paths, revisions, embedded=False, parent=self)
        layout.addWidget(self.view)

    def done(self, result):
        task = self.view._task
        if task is not None and task.running:
            task.stop()  # scc_history_OnUnload
        super().done(result)
