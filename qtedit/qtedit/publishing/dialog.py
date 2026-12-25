"""The Publishing dialog (publish-dialog.xul / publish-dialog.js): a
configuration's settings on one page; on the other the changes between
its local and remote folder, which ones to transfer, conflicts to
resolve, and Synchronize (the downloads first, then the uploads)."""

import os
import shutil
import tempfile

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMenu, QProgressBar, QPushButton, QStackedWidget, QToolButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from qtedit import dialogs, icons, publishing, remotefiles
from qtedit.publishing import ops

P = publishing
TITLE = "Publishing"

STATE_INITIAL = 0
STATE_FETCHING_CHANGES = 1
STATE_DISPLAYING_CHANGES = 2
STATE_DIFF_DOWNLOADING = 3
STATE_DOWNLOADING = 4
STATE_UPLOADING = 5
STATE_FINISHED = 6

TRANSFER_PENDING = 0
TRANSFER_RUNNING = 1
TRANSFER_DOWNLOADED = 2
TRANSFER_COMPLETED = 3
TRANSFER_FAILED = 4

LOG_INFO, LOG_WARN, LOG_ERROR = "info", "warn", "error"

COL_CHECK, COL_STATE, COL_TYPE, COL_TRANSFER, COL_PATH, COL_ACTION = range(6)
ITEM_ROLE = Qt.ItemDataRole.UserRole

ACTION_TEXTS = {
    P.SYNC_REMOTE_DIR_ADDED: "Remote folder was added, so will copy it locally",
    P.SYNC_REMOTE_DIR_REMOVED: "Remote folder was removed, so local folder will be removed",
    P.SYNC_REMOTE_FILE_ADDED: "Remote file added, so will copy it locally",
    P.SYNC_REMOTE_FILE_MODIFIED: "Remote file modified, so will copy it locally",
    P.SYNC_REMOTE_FILE_REMOVED: "Remote file was removed, so local file will be removed",
    P.SYNC_LOCAL_DIR_ADDED: "Local folder was added, so will copy to remote location",
    P.SYNC_LOCAL_DIR_REMOVED: "Local folder was removed, so remote folder will be removed",
    P.SYNC_LOCAL_FILE_ADDED: "Local file was added, so will copy it remotely",
    P.SYNC_LOCAL_FILE_MODIFIED: "Local file was modified, so will copy to remote location",
    P.SYNC_LOCAL_FILE_REMOVED: "Local file was removed, so remote file will be removed",
    P.SYNC_CONFLICT_BOTH_MODIFIED: "Remote and Local are modified.  Resolve conflict.",
    P.SYNC_CONFLICT_REMOVED_LOCALLY_MODIFIED_REMOTELY: "Local was deleted.  Remote was modified.  Resolve conflict.",
    P.SYNC_CONFLICT_REMOVED_REMOTELY_MODIFIED_LOCALLY: "Remote was deleted.  Local was modified.  Resolve conflict.",
    P.SYNC_CONFLICT_RESOLVED_UPLOAD: "Forcing Upload",
    P.SYNC_CONFLICT_RESOLVED_DOWNLOAD: "Forcing Download",
}
ADDED = (P.SYNC_REMOTE_DIR_ADDED, P.SYNC_REMOTE_FILE_ADDED, P.SYNC_LOCAL_DIR_ADDED, P.SYNC_LOCAL_FILE_ADDED)
REMOVED = (P.SYNC_REMOTE_DIR_REMOVED, P.SYNC_LOCAL_DIR_REMOVED, P.SYNC_REMOTE_FILE_REMOVED,
           P.SYNC_LOCAL_FILE_REMOVED)
MODIFIED = (P.SYNC_REMOTE_FILE_MODIFIED, P.SYNC_LOCAL_FILE_MODIFIED)
REMOTE_REMOVED = (P.SYNC_REMOTE_DIR_REMOVED, P.SYNC_REMOTE_FILE_REMOVED)
LOCAL_REMOVED = (P.SYNC_LOCAL_DIR_REMOVED, P.SYNC_LOCAL_FILE_REMOVED)

HELP = ("You must configure both a local path and remote path in order to synchronize. When synchronizing "
        "Komodo will first examine these locations for any file differences and present the changes for your "
        "inspection. Check the files you wish to be transfered and then triggering the synchronize action will "
        "copy the files between the local and remote file systems. Synchronization operations can be aborted "
        "at any time by pressing the stop botton.")
FORCE_UP_TIP = "Force Sync Action to Upload"
FORCE_DOWN_TIP = "Force Sync Action to Download"
FORCE_UP_DISABLED_TIP = "No force download with ADDED local files or DOWNLOAD action already set"
FORCE_DOWN_DISABLED_TIP = "No force upload with ADDED remote files or UPLOAD action already set"


class SyncItem:
    """koSyncFileItem, koSyncLoadingItem and koSyncLogItem."""

    FILE, LOADING, LOG = "file", "loading", "log"

    def __init__(self, kind, relpath="", sync_type=0, level=None, op=None):
        self.kind = kind
        self.relpath = relpath
        self.sync_type = sync_type
        self.checked = kind == self.FILE
        self.transfer = TRANSFER_PENDING
        self.status = ""
        self.had_conflict = 0
        self.level = level
        self.op = op
        self.aborted = False

    def has_conflict(self):
        return self.kind == self.FILE and self.sync_type in P.CONFLICTS

    def resolve_conflict(self, resolution):
        if resolution == "local wins":
            self.had_conflict = self.sync_type
            self.sync_type = P.SYNC_LOCAL_FILE_MODIFIED
        else:
            self.sync_type = P.SYNC_REMOTE_FILE_MODIFIED

    def can_force_upload(self):
        return (self.kind == self.FILE and self.sync_type not in P.UPLOAD_STATES
                and self.sync_type not in (P.SYNC_REMOTE_DIR_ADDED, P.SYNC_REMOTE_FILE_ADDED))

    def can_force_download(self):
        return (self.kind == self.FILE and self.sync_type not in P.DOWNLOAD_STATES
                and self.sync_type not in (P.SYNC_LOCAL_DIR_ADDED, P.SYNC_LOCAL_FILE_ADDED))

    def force_upload(self):
        if self.has_conflict():
            self.resolve_conflict("local wins")
        self.sync_type = P.SYNC_CONFLICT_RESOLVED_UPLOAD

    def force_download(self):
        if self.has_conflict():
            self.resolve_conflict("remote wins")
        self.sync_type = P.SYNC_CONFLICT_RESOLVED_DOWNLOAD

    def abort(self):
        if not self.aborted:
            self.aborted = True
            if self.op is not None:
                self.op.stop()


def _scc_colors():
    try:
        from qtedit.skin.css import load_colors
        colors = load_colors()
    except Exception:
        colors = {}
    return {"new": colors.get("scc-new", "#cddc39"), "modified": colors.get("scc-modified", "#03a9f4"),
            "deleted": colors.get("scc-deleted", "#f44336"), "conflict": colors.get("scc-conflict", "#ff9800"),
            "ok": colors.get("scc-ok", "#8bc34a"), "icons": colors.get("icons", None)}


class PublishDialog(QWidget):
    """One Publishing window. kind "new" starts on the settings page for
    a new configuration, "synchronize" on the changes of `settings`."""

    synchronized = Signal()  # files were transferred
    configurations_changed = Signal()

    def __init__(self, window, prefs, settings=None, kind="synchronize", connect=None, parent=None):
        super().__init__(parent if parent is not None else window, Qt.WindowType.Window)
        self.setObjectName("publish_window")
        self.setWindowTitle(TITLE)
        self.setMinimumWidth(400)
        self.resize(640, 480)
        self.window_ = window
        self._prefs = prefs
        self._connect = connect or ops.open_connection
        self.kind = kind
        self.state = STATE_INITIAL
        self.settings = None
        self.settings_list = []
        self.op = None
        self.temp_dir = None
        self._remote_dir = None
        self._items = []
        self._colors = _scc_colors()
        self._loading_item = None
        self._build()
        self.set_sync_settings(settings or P.Settings.new(prefs))
        if kind == "new":
            self.edit_current_settings()
        else:
            self.deck.setCurrentIndex(1)
        self.reload_settings_menu()

    # Layout ----------------------------------------------------------------

    def _icon(self, name, color=None, size=14):
        return icons.ko_svg("icomoon", name, size, color or self._colors.get("icons") or
                            self.palette().color(self.foregroundRole()).name())

    def _build(self):
        layout = QVBoxLayout(self)
        self.deck = QStackedWidget()
        self.deck.setObjectName("publishing_deck")
        layout.addWidget(self.deck)
        self.deck.addWidget(self._build_settings_page())
        self.deck.addWidget(self._build_sync_page())
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self.confirm_close)

    def _build_settings_page(self):
        page = QWidget()
        page.setObjectName("publishing_settings_vbox")
        layout = QVBoxLayout(page)
        box = QGroupBox("Settings:")
        grid = QGridLayout(box)
        self.name_text = QLineEdit()
        self.name_text.setObjectName("publishing_name_textbox")
        self.name_text.textEdited.connect(lambda _t: self.validate("name"))
        self.local_text = QLineEdit()
        self.local_text.setObjectName("publishing_localpath_textbox")
        self.local_text.textEdited.connect(lambda _t: self.validate("localpath"))
        self.remote_text = QLineEdit()
        self.remote_text.setObjectName("publishing_remotepath_textbox")
        self.remote_text.textEdited.connect(lambda _t: self.validate("remotepath"))
        local_browse = QPushButton("Browse...")
        local_browse.clicked.connect(self.browse_local)
        remote_browse = QPushButton("Browse...")
        remote_browse.clicked.connect(self.browse_remote)
        grid.addWidget(QLabel("Name:"), 0, 0)
        grid.addWidget(self.name_text, 0, 1)
        grid.addWidget(QLabel("Local path:"), 1, 0)
        grid.addWidget(self.local_text, 1, 1)
        grid.addWidget(local_browse, 1, 2)
        grid.addWidget(QLabel("Remote path:"), 2, 0)
        grid.addWidget(self.remote_text, 2, 1)
        grid.addWidget(remote_browse, 2, 2)
        layout.addWidget(box)
        self.validation_box = QGroupBox()
        self.validation_box.setObjectName("validation_errors_groupbox")
        validation = QVBoxLayout(self.validation_box)
        self.invalid_labels = {}
        for field, text in (("remotepath", "Missing remote path."), ("localpath", "Missing local path."),
                            ("name", "Missing project name.")):
            label = QLabel(text)
            label.setStyleSheet("color: red;")
            label.hide()
            validation.addWidget(label)
            self.invalid_labels[field] = label
        self.validation_box.hide()
        layout.addWidget(self.validation_box)
        options = QGroupBox("Options")
        form = QVBoxLayout(options)
        form.addWidget(QLabel("Includes:"))
        self.includes_text = QLineEdit()
        self.includes_text.setObjectName("publishing_includes_textbox")
        self.includes_text.setPlaceholderText("(none) - All files will be included")
        self.includes_text.setToolTip("Includes are only used for file matching. Use ';' to separate "
                                      "multiple entries.")
        form.addWidget(self.includes_text)
        form.addWidget(QLabel("Excludes:"))
        self.excludes_text = QLineEdit()
        self.excludes_text.setObjectName("publishing_excludes_textbox")
        self.excludes_text.setPlaceholderText("(none) - No files will be excluded")
        self.excludes_text.setToolTip("Excludes are used for both file and directory matching. Use ';' to "
                                      "separate multiple entries.")
        form.addWidget(self.excludes_text)
        self.autopush_check = QCheckBox("When a file is saved locally, auto-push it to the remote server")
        self.autopush_check.setObjectName("publishing_autopush_on_save_checkbox")
        form.addWidget(self.autopush_check)
        layout.addWidget(options)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        save = QPushButton("Save")
        save.setObjectName("publishing_settings_save")
        save.clicked.connect(self.settings_save)
        buttons.addWidget(save)
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("publishing_settings_cancel")
        cancel.clicked.connect(self.settings_cancel)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return page

    def _tool(self, name, glyph, tooltip, slot):
        button = QToolButton()
        button.setObjectName(name)
        button.setAutoRaise(True)
        button.setIcon(self._icon(glyph))
        button.setToolTip(tooltip)
        button.clicked.connect(lambda _c=False: slot())
        return button

    def _build_sync_page(self):
        page = QWidget()
        page.setObjectName("publishing_sync_vbox")
        layout = QVBoxLayout(page)
        box = QGroupBox("Synchronization")
        grid = QGridLayout(box)
        self.settings_menu = QComboBox()
        self.settings_menu.setObjectName("settings_menulist")
        self.settings_menu.activated.connect(self._on_settings_chosen)
        grid.addWidget(QLabel("Config:"), 0, 0)
        grid.addWidget(self.settings_menu, 0, 1)
        self.change_button = self._tool("change_config_button", "pencil",
                                        "Modify this current synchronization configuration",
                                        self.edit_current_settings)
        self.remove_button = self._tool("remove_config_button", "remove",
                                        "Delete this current synchronization configuration",
                                        self.delete_current_settings)
        grid.addWidget(self.change_button, 0, 2)
        grid.addWidget(self.remove_button, 0, 3)
        self.local_label = QLabel()
        self.local_label.setObjectName("localpath")
        self.local_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.remote_label = QLabel()
        self.remote_label.setObjectName("remotepath")
        self.remote_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(QLabel("Local Path:"), 1, 0)
        grid.addWidget(self.local_label, 1, 1, 1, 3)
        grid.addWidget(QLabel("Remote Path:"), 2, 0)
        grid.addWidget(self.remote_label, 2, 1, 1, 3)
        grid.addWidget(QLabel("Progress:"), 3, 0, Qt.AlignmentFlag.AlignTop)
        progress = QVBoxLayout()
        self.progress_message = QLabel()
        self.progress_message.setObjectName("progress_message")
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("progressmeter")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setMaximumHeight(8)
        progress.addWidget(self.progress_message)
        progress.addWidget(self.progress_bar)
        grid.addLayout(progress, 3, 1)
        self.abort_button = self._tool("abort_synchronizations_button", "cancel-circle",
                                       "Stop the synchronization", self.abort_synchronizations)
        self.reload_button = self._tool("reload_sync_status_button", "loop2", "Reload sync status",
                                        self.refresh)
        grid.addWidget(self.abort_button, 3, 2, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(self.reload_button, 3, 3, Qt.AlignmentFlag.AlignTop)
        grid.setColumnStretch(1, 1)
        layout.addWidget(box)

        self.tree = QTreeWidget()
        self.tree.setObjectName("sync-tree")
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setHeaderLabels(["Sync", "State", "File Type", "Sync Status", "Filepath", "Synchronize Action"])
        tips = ["Whether to include this path in the synchronization.", "The type of change that was detected.",
                "The type of file/folder.", "The transfer status.", "Relative paths that have changed.",
                "This is the synchronize action that will be performed."]
        for column, tip in enumerate(tips):
            self.tree.headerItem().setToolTip(column, tip)
        header = self.tree.header()
        header.setStretchLastSection(True)
        for column in (COL_CHECK, COL_STATE, COL_TYPE, COL_TRANSFER):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_PATH, QHeaderView.ResizeMode.Stretch)
        self.tree.setMinimumHeight(100)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.installEventFilter(self)
        layout.addWidget(self.tree, 1)

        controls = QGridLayout()
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("button_cancel")
        self.cancel_button.clicked.connect(self.cancel)
        controls.addWidget(self.cancel_button, 0, 0)
        controls.setColumnStretch(1, 1)
        self.push_all_button = QPushButton("Force Push All")
        self.push_all_button.setObjectName("push_all_button")
        self.push_all_button.clicked.connect(self.push_all)
        self.pull_all_button = QPushButton("Force Pull All")
        self.pull_all_button.setObjectName("pull_all_button")
        self.pull_all_button.clicked.connect(self.pull_all)
        self.ok_button = QPushButton("Synchronize")
        self.ok_button.setObjectName("button_publish")
        self.ok_button.setDefault(True)
        self.ok_button.clicked.connect(self.ok)
        controls.addWidget(self.push_all_button, 1, 2)
        controls.addWidget(self.pull_all_button, 1, 3)
        controls.addWidget(self.ok_button, 1, 4)
        layout.addLayout(controls)
        return page

    # The tree ---------------------------------------------------------------

    def rows(self):
        return list(self._items)

    def file_items(self):
        return [item for item in self._items if item.kind == SyncItem.FILE]

    def checked_items(self):
        return [item for item in self._items if item.checked]

    def _tree_item(self, item):
        for row in range(self.tree.topLevelItemCount()):
            tree_item = self.tree.topLevelItem(row)
            if tree_item.data(0, ITEM_ROLE) is item:
                return tree_item
        return None

    def append_items(self, items, ensure_visible=False):
        self.tree.blockSignals(True)
        try:
            for item in items:
                self._items.append(item)
                tree_item = QTreeWidgetItem()
                tree_item.setData(0, ITEM_ROLE, item)
                self.tree.addTopLevelItem(tree_item)
                self._render(item, tree_item)
        finally:
            self.tree.blockSignals(False)
        if ensure_visible and items:
            self.tree.scrollToItem(self._tree_item(items[-1]))

    def remove_item(self, item):
        if item in self._items:
            tree_item = self._tree_item(item)
            self._items.remove(item)
            if tree_item is not None:
                self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(tree_item))

    def clear_items(self):
        self._items.clear()
        self.tree.clear()

    def log(self, level, message):
        self.append_items([SyncItem(SyncItem.LOG, str(message), level=level)], ensure_visible=True)

    def invalidate(self, item, ensure_visible=False):
        tree_item = self._tree_item(item)
        if tree_item is None:
            return
        self.tree.blockSignals(True)
        try:
            self._render(item, tree_item)
        finally:
            self.tree.blockSignals(False)
        if ensure_visible:
            self.tree.scrollToItem(tree_item)

    def invalidate_all(self):
        for item in self._items:
            self.invalidate(item)

    def _render(self, item, tree_item):
        """getCellText / getCellProperties."""
        colors = self._colors
        for column in range(6):
            tree_item.setIcon(column, icons.QIcon())
        tree_item.setText(COL_PATH, item.relpath if item.kind != SyncItem.FILE or not item.status
                          else f"{item.relpath}: {item.status}")
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if item.kind == SyncItem.FILE:
            tree_item.setFlags(flags | Qt.ItemFlag.ItemIsUserCheckable)
            tree_item.setCheckState(COL_CHECK, Qt.CheckState.Checked if item.checked else Qt.CheckState.Unchecked)
        else:
            tree_item.setFlags(flags)
            tree_item.setData(COL_CHECK, Qt.ItemDataRole.CheckStateRole, None)
        font = QFont(self.tree.font())
        color = None
        if item.kind == SyncItem.LOADING:
            font.setItalic(True)
            font.setBold(True)
            tree_item.setIcon(COL_STATE, self._icon("spinner2"))
        elif item.kind == SyncItem.LOG:
            glyph = {LOG_ERROR: ("cancel-circle", "#e01b24"), LOG_WARN: ("warning2", None),
                     LOG_INFO: ("info", None)}[item.level]
            tree_item.setIcon(COL_STATE, self._icon(*glyph))
            if item.level == LOG_ERROR:
                color = "red"
                font.setItalic(True)
                font.setBold(True)
        else:
            sync_type = item.sync_type
            if item.has_conflict():
                color = colors["conflict"]
                tree_item.setIcon(COL_STATE, self._icon("warning2", colors["conflict"]))
            else:
                if sync_type in ADDED:
                    color = colors["new"]
                elif sync_type in REMOVED:
                    color = colors["deleted"]
                elif sync_type in MODIFIED:
                    color = colors["modified"]
                state_icon = {
                    P.SYNC_REMOTE_FILE_ADDED: ("file-plus", colors["new"]),
                    P.SYNC_LOCAL_FILE_ADDED: ("file-plus", colors["new"]),
                    P.SYNC_REMOTE_FILE_MODIFIED: ("pencil", colors["modified"]),
                    P.SYNC_LOCAL_FILE_MODIFIED: ("pencil", colors["modified"]),
                    P.SYNC_REMOTE_FILE_REMOVED: ("remove", colors["deleted"]),
                    P.SYNC_LOCAL_FILE_REMOVED: ("remove", colors["deleted"]),
                    P.SYNC_REMOTE_DIR_ADDED: ("folder-plus", colors["new"]),
                    P.SYNC_LOCAL_DIR_ADDED: ("folder-plus", colors["new"]),
                    P.SYNC_REMOTE_DIR_REMOVED: ("remove", colors["deleted"]),
                    P.SYNC_LOCAL_DIR_REMOVED: ("remove", colors["deleted"]),
                }.get(sync_type)
                if state_icon:
                    tree_item.setIcon(COL_STATE, self._icon(*state_icon))
            if color:
                font.setBold(True)
            type_icon = None
            if sync_type in (P.SYNC_REMOTE_DIR_ADDED, P.SYNC_REMOTE_DIR_REMOVED):
                type_icon = "folder-download3"
            elif sync_type in (P.SYNC_REMOTE_FILE_ADDED, P.SYNC_REMOTE_FILE_MODIFIED, P.SYNC_REMOTE_FILE_REMOVED,
                               P.SYNC_CONFLICT_RESOLVED_DOWNLOAD):
                type_icon = "file-download2"
            elif sync_type in (P.SYNC_LOCAL_DIR_ADDED, P.SYNC_LOCAL_DIR_REMOVED):
                type_icon = "folder-upload2"
            elif sync_type:
                type_icon = "file-upload"
            if type_icon:
                tree_item.setIcon(COL_TYPE, self._icon(type_icon))
            if item.transfer == TRANSFER_RUNNING:
                tree_item.setIcon(COL_TRANSFER, self._icon("spinner2"))
            elif item.transfer == TRANSFER_COMPLETED:
                tree_item.setIcon(COL_TRANSFER, self._icon("checkmark-circle"))
            elif item.transfer == TRANSFER_FAILED:
                color = "red"
                font.setItalic(True)
                tree_item.setIcon(COL_TRANSFER, self._icon("cancel-circle", "#e01b24"))
            tree_item.setText(COL_ACTION, ACTION_TEXTS.get(sync_type, ""))
            action_font = QFont(font)
            action_font.setItalic(True)
            tree_item.setFont(COL_ACTION, action_font)
        tree_item.setFont(COL_PATH, font)
        brush = QBrush(QColor(color)) if color else QBrush()
        tree_item.setForeground(COL_PATH, brush)
        tree_item.setForeground(COL_ACTION, brush)
        tree_item.setToolTip(COL_PATH, tree_item.text(COL_PATH))
        tree_item.setToolTip(COL_ACTION, tree_item.text(COL_ACTION))

    def _on_item_changed(self, tree_item, column):
        item = tree_item.data(0, ITEM_ROLE)
        if column == COL_CHECK and item is not None and item.kind == SyncItem.FILE:
            item.checked = tree_item.checkState(COL_CHECK) == Qt.CheckState.Checked
            self.update_ui_state()

    def selected_items(self):
        return [tree_item.data(0, ITEM_ROLE) for tree_item in self.tree.selectedItems()]

    def eventFilter(self, obj, event):
        """on_keypress: Space toggles the selected rows' checkboxes."""
        from PySide6.QtCore import QEvent
        if obj is self.tree and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space:
            for item in self.selected_items():
                if item.kind == SyncItem.FILE:
                    item.checked = not item.checked
                    self.invalidate(item)
            self.update_ui_state()
            return True
        return super().eventFilter(obj, event)

    # The context menu ---------------------------------------------------------

    def _context_menu(self, pos):
        items = self.selected_items()
        if not items:
            return
        menu = QMenu(self)
        menu.setObjectName("publishing_tree_context_menu")
        self.fill_context_menu(menu, items)
        menu.exec(self.tree.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def fill_context_menu(self, menu, items):
        """ContextPopupShowing."""
        menu.addAction("Diff", self.diff_selected_items).setObjectName("context_menu_diff")
        if items and all(item.kind == SyncItem.LOADING for item in items):
            menu.addAction("Stop", self.stop_selected_items).setObjectName("context_menu_stop")
        resolve = menu.addMenu("Resolve Conflict")
        resolve.setObjectName("context_menu_conflict_resolve")
        resolve.addAction("Upload the local file", lambda: self.resolve_selected("local wins"))
        resolve.addAction("Download the remote file", lambda: self.resolve_selected("remote wins"))
        resolve.setEnabled(any(item.has_conflict() or item.had_conflict for item in items))
        menu.addSeparator()
        menu.addAction("Check", lambda: self.set_checked(self.selected_items(), True))
        menu.addAction("Uncheck", lambda: self.set_checked(self.selected_items(), False))
        menu.addAction("Check All", lambda: self.set_checked(self._items, True))
        menu.addAction("Uncheck All", lambda: self.set_checked(self._items, False))
        menu.addSeparator()
        up = menu.addAction("Force Upload", self.force_upload_selected)
        up.setObjectName("context_menu_upload")
        up.setEnabled(any(item.can_force_upload() for item in items))
        up.setToolTip(FORCE_UP_TIP if up.isEnabled() else FORCE_UP_DISABLED_TIP)
        down = menu.addAction("Force Download", self.force_download_selected)
        down.setObjectName("context_menu_download")
        down.setEnabled(any(item.can_force_download() for item in items))
        down.setToolTip(FORCE_DOWN_TIP if down.isEnabled() else FORCE_DOWN_DISABLED_TIP)
        menu.setToolTipsVisible(True)

    def set_checked(self, items, checked):
        for item in items:
            if item.kind == SyncItem.FILE:
                item.checked = checked
                self.invalidate(item)
        self.update_ui_state()

    def stop_selected_items(self):
        for item in self.selected_items():
            if item.kind == SyncItem.LOADING:
                item.abort()
                self.remove_item(item)

    def resolve_selected(self, resolution):
        for item in self.selected_items():
            if item.has_conflict() or (item.had_conflict and resolution == "remote wins"):
                item.resolve_conflict(resolution)
                self.invalidate(item)
        self.update_ui_state()

    def force_upload_selected(self, items=None):
        for item in items if items is not None else self.selected_items():
            if item.can_force_upload():
                item.force_upload()
                self.invalidate(item)
        self.update_ui_state()

    def force_download_selected(self, items=None):
        for item in items if items is not None else self.selected_items():
            if item.can_force_download():
                item.force_download()
                self.invalidate(item)
        self.update_ui_state()

    def push_all(self):
        message = ("Force push selected files will overwrite the remote files content even if the remote "
                   "file has changed.  Loss of data is possible.  Are you sure you want to proceed?")
        if self._confirm(message):
            self.tree.selectAll()
            self.force_upload_selected(self.file_items())
        self.activateWindow()

    def pull_all(self):
        message = ("Force pull selected files will overwrite the local files content even if the local file "
                   "has changed.  Loss of data is possible.  Are you sure you want to proceed?")
        if self._confirm(message):
            self.tree.selectAll()
            self.force_download_selected(self.file_items())
        self.activateWindow()

    def _confirm(self, message):
        return dialogs.custom_buttons(self._prefs, message, ["OK", "Cancel"], "OK", parent=self) == "OK"

    # Paths ----------------------------------------------------------------------

    def local_path(self, relpath):
        base = self.settings.local_path
        return os.path.join(base, *relpath.split("/")) if relpath else base

    def remote_path(self, relpath):
        base = self._remote_dir or ops.remote_path_of(self.settings.remote_uri)
        if len(base) > 1:
            base = base.rstrip("/")
        return f"{base.rstrip('/')}/{relpath}" if relpath else base

    def remote_uri(self, relpath):
        base = self.settings.remote_uri.rstrip("/")
        return f"{base}/{relpath}" if relpath else base

    def _open(self):
        """A connection for one operation, or None (the error logged)."""
        try:
            connection, path = self._connect(self.settings.remote_uri)
        except remotefiles.LoginCancelled:
            self.log(LOG_WARN, "Connection cancelled")
            return None
        except Exception as exc:
            self.log(LOG_ERROR, f"Connection failed: {exc}")
            return None
        self._remote_dir = path
        return connection

    def _progress(self, message, value):
        self.progress_message.setText(message)
        if value < 0:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(value)

    # Fetching the changes ----------------------------------------------------------

    def fetch_changes(self):
        """GetSyncStatus."""
        self.state = STATE_FETCHING_CHANGES
        self.clear_items()
        self.update_ui_state()
        connection = self._open()
        if connection is None:
            self.state = STATE_DISPLAYING_CHANGES
            self.update_ui_state()
            return
        op = self.op = ops.Operation(connection, ops.status_job(self.settings, self._remote_dir), self)
        loading = self._loading_item = SyncItem(SyncItem.LOADING, "Loading", op=op)
        self.append_items([loading], ensure_visible=True)
        op.progress.connect(self._progress)
        op.found.connect(lambda batch: self.append_items(
            [SyncItem(SyncItem.FILE, rel, sync_type) for sync_type, rel in batch]))
        op.done.connect(lambda ok, message: self._fetched(op, loading, ok, message))
        op.start()

    def _fetched(self, op, loading, ok, message):
        if op is not self.op:
            return
        self.op = None
        self.state = STATE_DISPLAYING_CHANGES
        self.remove_item(loading)
        self.progress_bar.setRange(0, 100)
        if loading.aborted:
            self.log(LOG_WARN, "Status check aborted")
        elif ok:
            if not self._items:
                self.set_nothing_to_synchronize()
        else:
            self.log(LOG_ERROR, message or "Asynchronous GetSyncStatus() failed.")
        self.update_ui_state()

    def set_nothing_to_synchronize(self):
        self.state = STATE_FINISHED
        self.log(LOG_INFO, "Nothing requires synchronization")

    def refresh(self):
        self.fetch_changes()

    # Synchronizing ---------------------------------------------------------------------

    def ok(self):
        """OK: Close when finished (or nothing to do), else Synchronize."""
        if self.state == STATE_FINISHED or not self._items:
            self.close()
            return True
        self.do_synchronize()
        return False

    def do_synchronize(self):
        for item in self.checked_items():
            if item.has_conflict():
                self.tree.scrollToItem(self._tree_item(item))
                dialogs.alert(self._prefs, "Cannot synchronize while there are unresolved conflicts.",
                              title="Conflict Detected", parent=self)
                return False
        self.do_download()
        return True

    def _triple(self, item):
        return (str(id(item)), self.local_path(item.relpath), self.remote_path(item.relpath))

    def _run_transfer(self, state, job_for, items, removals, then):
        self.state = state
        connection = self._open()
        if connection is None:
            self.state = STATE_FINISHED
            self.update_ui_state()
            return
        by_key = {str(id(item)): item for item in items + removals}
        op = self.op = ops.Operation(connection, job_for(), self)
        op.progress.connect(self._progress)

        def starting(key):
            item = by_key.get(key)
            if item is not None:
                item.transfer = TRANSFER_RUNNING
                self.invalidate(item, ensure_visible=True)

        def completed(key):
            item = by_key.get(key)
            if item is not None:
                item.transfer = TRANSFER_COMPLETED
                self.invalidate(item)

        def failed(key, message):
            item = by_key.get(key)
            if item is not None:
                item.transfer = TRANSFER_FAILED
                item.status = message
                self.invalidate(item)
        op.starting.connect(starting)
        op.completed.connect(completed)
        op.failed.connect(failed)
        op.done.connect(lambda ok, message: self._transferred(op, ok, message, then))
        self._progress("", 0)
        op.start()
        self.update_ui_state()

    def _transferred(self, op, ok, message, then):
        if op is not self.op:
            return
        self.op = None
        self.settings.update_sync_data(op.result)
        if op.result.local or op.result.removed_local or op.result.remote or op.result.removed_remote:
            self._changed_files = True
        if ok:
            then()
            return
        what = "doDownload()" if self.state == STATE_DOWNLOADING else "doUpload()"
        self.log(LOG_ERROR, message or f"Asynchronous {what} failed.")
        self._finish()

    def do_download(self):
        self._changed_files = False
        items = [i for i in self.checked_items() if i.kind == SyncItem.FILE and P.is_download(i.sync_type)]
        if not items:
            self.do_upload()
            return
        downloads = [i for i in items if i.sync_type not in REMOTE_REMOVED]
        removals = [i for i in items if i.sync_type in REMOTE_REMOVED]
        self._run_transfer(STATE_DOWNLOADING, lambda: ops.download_job(
            [self._triple(i) for i in downloads], [self._triple(i) for i in removals]),
            downloads, removals, self.do_upload)

    def do_upload(self):
        items = [i for i in self.checked_items() if i.kind == SyncItem.FILE and P.is_upload(i.sync_type)]
        if not items:
            self._finish()
            return
        uploads = [i for i in items if i.sync_type not in LOCAL_REMOVED]
        removals = [i for i in items if i.sync_type in LOCAL_REMOVED]
        self._run_transfer(STATE_UPLOADING, lambda: ops.upload_job(
            [self._triple(i) for i in uploads], [self._triple(i) for i in removals]),
            uploads, removals, self._finish)

    def _finish(self):
        self.state = STATE_FINISHED
        self.update_ui_state()
        if getattr(self, "_changed_files", False):
            self._changed_files = False
            self.synchronized.emit()

    # Diff -------------------------------------------------------------------------

    def diff_selected_items(self):
        items = [i for i in self.selected_items() if i.kind == SyncItem.FILE]
        if items:
            self.diff_items(items)

    def diff_items(self, items):
        """diffSyncItems: the remote copies downloaded into a temporary
        folder (once), then one diff of them all."""
        if self.temp_dir is None:
            self.temp_dir = tempfile.mkdtemp(prefix="publishing_")
        return_state = self.state
        wanted = [i for i in items if i.transfer == TRANSFER_PENDING
                  and i.sync_type not in (P.SYNC_REMOTE_DIR_REMOVED, P.SYNC_REMOTE_FILE_REMOVED,
                                          P.SYNC_LOCAL_DIR_ADDED, P.SYNC_LOCAL_FILE_ADDED)
                  and not os.path.exists(self._temp_path(i.relpath))]

        def show():
            self.state = return_state
            self.update_ui_state()
            self.show_diff(items)
        if not wanted:
            show()
            return
        self.state = STATE_DIFF_DOWNLOADING
        connection = self._open()
        if connection is None:
            self.state = return_state
            self.update_ui_state()
            return
        triples = [(str(id(i)), self._temp_path(i.relpath), self.remote_path(i.relpath)) for i in wanted]
        op = self.op = ops.Operation(connection, ops.download_job(triples, keep_in_place=False), self)
        op.progress.connect(self._progress)

        def done(ok, message):
            if op is self.op:
                self.op = None
            if ok:
                show()
            else:
                self.log(LOG_ERROR, message or "Asynchronous doDiffDownload() failed.")
                self.state = return_state
                self.update_ui_state()
        op.done.connect(done)
        op.start()
        self.update_ui_state()

    def _temp_path(self, relpath):
        return os.path.join(self.temp_dir, *relpath.split("/")) if relpath else self.temp_dir

    def diff_text(self, items):
        """The upload's changes go from the remote copy to the local file,
        the download's the other way."""
        from qtedit import diff_view
        parts = []
        for item in items:
            if not item.relpath:
                continue
            local = self.local_path(item.relpath)
            copy = self._temp_path(item.relpath)
            remote_display = self.remote_uri(item.relpath)
            if os.path.isdir(local) or os.path.isdir(copy):
                continue
            if P.is_upload(item.sync_type) or item.sync_type in P.CONFLICTS:
                parts.append(diff_view.unified_diff(_read(copy), _read(local), remote_display, local))
            else:
                parts.append(diff_view.unified_diff(_read(local), _read(copy), local, remote_display))
        return "".join(parts)

    def show_diff(self, items):
        text = self.diff_text(items) or "(no changes)"
        title = f"{self.settings.name} Publishing Changes"
        if self.window_ is not None and hasattr(self.window_, "show_diff_window"):
            self.window_.show_diff_window(text, title)
        self.last_diff = text

    # Buttons and state -------------------------------------------------------------------

    def update_ui_state(self):
        settings = self.settings
        self.local_label.setText(settings.local_path if settings and settings.local_uri else "")
        self.remote_label.setText(settings.remote_uri if settings and settings.remote_uri else "")
        state = self.state
        busy = state in (STATE_DIFF_DOWNLOADING, STATE_DOWNLOADING, STATE_UPLOADING)
        if state == STATE_INITIAL:
            self._progress("", 0)
            self.clear_items()
            self._drop_temp_dir()
            self.abort_button.setEnabled(False)
            self.cancel_button.setEnabled(False)
            self.reload_button.setEnabled(False)
            self.ok_button.setEnabled(True)
            self.ok_button.setText("Close")
        elif state == STATE_FETCHING_CHANGES:
            self.abort_button.setEnabled(True)
            self.cancel_button.setEnabled(True)
            self.reload_button.setEnabled(False)
            self.ok_button.setText("Synchronize")
            self.ok_button.setEnabled(False)
        elif state == STATE_DISPLAYING_CHANGES:
            self.abort_button.setEnabled(False)
            self.cancel_button.setEnabled(True)
            self.reload_button.setEnabled(True)
            self.ok_button.setText("Synchronize")
            self.ok_button.setEnabled(any(item.checked for item in self._items))
        elif busy:
            self.reload_button.setEnabled(False)
            self.abort_button.setEnabled(True)
            self.cancel_button.setEnabled(True)
            self.ok_button.setText("Synchronize")
            self.ok_button.setEnabled(False)
        elif state == STATE_FINISHED:
            self.abort_button.setEnabled(False)
            self.cancel_button.setEnabled(False)
            self.reload_button.setEnabled(True)
            self.ok_button.setEnabled(True)
            self.ok_button.setText("Close")
        has_settings = settings is not None and settings in self.settings_list
        self.change_button.setEnabled(True)
        self.remove_button.setEnabled(has_settings)
        files = bool(self.file_items()) and state in (STATE_DISPLAYING_CHANGES, STATE_FINISHED)
        self.push_all_button.setEnabled(files)
        self.pull_all_button.setEnabled(files)

    def _abort_all(self):
        for item in self._items:
            if item.kind == SyncItem.LOADING:
                item.abort()
        if self.op is not None:
            self.op.stop()

    def abort_synchronizations(self):
        self._abort_all()

    def confirm_close(self):
        """Esc."""
        answer = dialogs.yes_no(self._prefs, "Are you sure you want to close the Publishing window?", "Yes",
                                title=TITLE, do_not_ask_pref="publishing_no_confirm_close", parent=self)
        if answer == "Yes":
            self.cancel()

    def cancel(self):
        self.close()

    def closeEvent(self, event):
        self._abort_all()
        self._drop_temp_dir()
        super().closeEvent(event)

    def _drop_temp_dir(self):
        if self.temp_dir is not None:
            shutil.rmtree(self.temp_dir, ignore_errors=True)
            self.temp_dir = None

    # Configurations ----------------------------------------------------------------------

    def reload_settings_menu(self):
        self.settings_list = P.load_configurations(self._prefs)
        for config in self.settings_list:
            if self.settings is not None and config.id == self.settings.id:
                config._sync_data = self.settings._sync_data
                config._data_dir = self.settings._data_dir
        menu = self.settings_menu
        menu.blockSignals(True)
        menu.clear()
        selected = -1
        for index, config in enumerate(self.settings_list):
            menu.addItem(config.name, config.id)
            if self.settings is not None and config.id == self.settings.id:
                selected = index
                self.settings = config
        menu.setCurrentIndex(selected)
        menu.blockSignals(False)
        self.update_ui_state()

    def _on_settings_chosen(self, index):
        config_id = self.settings_menu.itemData(index)
        for config in self.settings_list:
            if config.id == config_id:
                self.set_sync_settings(config)
                break

    def set_sync_settings(self, settings):
        """setSyncSettings: a configuration with both paths is checked
        at once."""
        self._abort_all()
        self.op = None
        self.settings = settings
        self._remote_dir = None
        self._drop_temp_dir()
        self.state = STATE_INITIAL
        self.update_ui_state()
        if settings is not None and settings.local_uri and settings.remote_uri:
            self.fetch_changes()

    def edit_current_settings(self):
        if self.settings is None:
            self.settings = P.Settings.new(self._prefs)
        self.load_settings_form(self.settings)
        self.deck.setCurrentIndex(0)

    def load_settings_form(self, settings):
        self.name_text.setText(settings.name)
        self.local_text.setText(settings.local_path if settings.local_uri else "")
        self.remote_text.setText(settings.remote_uri)
        self.includes_text.setText(settings.includes)
        self.excludes_text.setText(settings.excludes)
        self.autopush_check.setChecked(settings.autopush_on_save)
        for field in self.invalid_labels:
            self._mark(field, True)

    def store_settings_form(self, settings):
        settings.name = self.name_text.text()
        local = self.local_text.text().strip()
        settings.local_uri = P.path_to_uri(os.path.abspath(os.path.expanduser(local))) if local else ""
        settings.remote_uri = self.remote_text.text().strip()
        settings.includes = self.includes_text.text()
        settings.excludes = self.excludes_text.text()
        settings.autopush_on_save = self.autopush_check.isChecked()

    def _mark(self, field, valid):
        text = {"name": self.name_text, "localpath": self.local_text, "remotepath": self.remote_text}[field]
        text.setProperty("invalid", not valid)
        text.setStyleSheet("" if valid else "background-color: #f9d48a;")
        self.invalid_labels[field].setVisible(not valid)
        self.validation_box.setVisible(any(label.isVisibleTo(self.validation_box)
                                           for label in self.invalid_labels.values()))

    def validate(self, field=None):
        values = {"name": self.name_text.text(), "localpath": self.local_text.text().strip(),
                  "remotepath": self.remote_text.text().strip()}
        valid = True
        for name in [field] if field else list(values):
            ok = bool(values[name])
            self._mark(name, ok)
            valid = valid and ok
        return valid

    def settings_save(self):
        if not self.validate():
            return False
        settings = self.settings or P.Settings.new(self._prefs)
        self.store_settings_form(settings)
        configs = [c for c in P.load_configurations(self._prefs) if c.id != settings.id] + [settings]
        P.save_configurations(self._prefs, configs)
        self.configurations_changed.emit()
        if self.kind == "new":
            self.kind = "push"
        self.deck.setCurrentIndex(1)
        self.settings = settings
        self.reload_settings_menu()
        self.set_sync_settings(self.settings)
        return True

    def settings_cancel(self):
        if self.kind == "new":
            self.cancel()
            return
        self.deck.setCurrentIndex(1)
        self.reload_settings_menu()

    def delete_current_settings(self):
        settings = self.settings
        if settings is None or settings not in self.settings_list:
            return False
        answer = dialogs.yes_no(self._prefs, f"Are you sure you wish to delete '{settings.name}'", "No",
                                title="Confirm deletion", parent=self)
        if answer != "Yes":
            return False
        P.save_configurations(self._prefs, [c for c in self.settings_list if c.id != settings.id])
        self.configurations_changed.emit()
        self._abort_all()
        self.settings = None
        self.state = STATE_INITIAL
        self.reload_settings_menu()
        self.update_ui_state()
        return True

    def browse_local(self):
        start = self.local_text.text() or os.path.expanduser("~")
        directory = QFileDialog.getExistingDirectory(self, "Select Local Directory", start)
        if directory:
            self.local_text.setText(directory)
            self.validate("localpath")

    def browse_remote(self):
        from qtedit import remote_ui
        open_prefs = getattr(self.window_, "_open_server_prefs", None)
        uris = remote_ui.browse(self, remote_ui.MODE_FOLDER, self.remote_text.text(), title="Select a directory",
                                open_server_prefs=open_prefs)
        if uris:
            self.remote_text.setText(uris[0])
            self.validate("remotepath")


def _read(path):
    from qtedit import eol
    try:
        return eol.read_text(path)
    except (OSError, UnicodeDecodeError):
        return ""
