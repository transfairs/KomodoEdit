"""The Qt side of remote files: Komodo's login dialog
(dialogs/authenticate.xul), the remote file browser
(dialogs/filebrowser/filebrowser.xul with filebrowser.js and
filebrowseview.js) and the Servers pref panel's script (pref-servers.js).
"""
import os
import posixpath
import re
import time

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStyle,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from qtedit import icons, remotefiles
from qtedit.dialogs import prompt as prompt_dialog
from qtedit.remotefiles import PROTOCOLS, RemoteError, ServerInfo

KOMODO_IMAGES = os.path.join(icons.KOMODO_ROOT, "src", "chrome", "komodo", "skin", "images")

MODE_OPEN, MODE_SAVE, MODE_FOLDER = "open", "save", "folder"

# filebrowser.properties
FILE_LIST_SEP = "; "
URL_MUST_BEGIN = ("Url must begin with one of: %s : //\nExample: ftp://ftp.activestate.com/"
                  % "://, ".join(PROTOCOLS))


def _wait_cursor():
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)


def _normal_cursor():
    QApplication.restoreOverrideCursor()


# Login --------------------------------------------------------------------------


class AuthenticateDialog(QDialog):
    """authenticate.xul: a question icon, the prompt, the server, user
    name and password, and Login / Cancel."""

    def __init__(self, title, server, username="", prompt="Please enter the username and password",
                 parent=None):
        super().__init__(parent)
        self.setObjectName("dialog-authenticate")
        self.setWindowTitle(title or "Login As")
        self.setMinimumWidth(420)
        self.resize(640, self.sizeHint().height())
        layout = QHBoxLayout(self)
        icon = QLabel()
        icon.setPixmap(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxQuestion).pixmap(32, 32))
        icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addWidget(icon)
        body = QVBoxLayout()
        layout.addLayout(body, 1)
        text = QLabel(prompt)
        text.setWordWrap(True)
        body.addWidget(text)
        grid = QGridLayout()
        grid.setColumnMinimumWidth(0, 70)
        if server:
            grid.addWidget(QLabel("Server:"), 0, 0)
            grid.addWidget(QLabel(server), 0, 1)
        self.username = QLineEdit(username or "")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        user_label = QLabel("&User Name:")
        user_label.setBuddy(self.username)
        password_label = QLabel("&Password:")
        password_label.setBuddy(self.password)
        grid.addWidget(user_label, 1, 0)
        grid.addWidget(self.username, 1, 1)
        grid.addWidget(password_label, 2, 0)
        grid.addWidget(self.password, 2, 1)
        body.addLayout(grid)
        body.addStretch(1)
        buttons = QDialogButtonBox()
        login = buttons.addButton("&Login", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("&Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        login.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        body.addWidget(buttons)
        (self.password if username else self.username).setFocus()

    def ask(self):
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        return self.username.text(), self.password.text()


class QtRemoteUI(remotefiles.NoUI):
    """RemoteService.ui for the application: the questions as dialogs
    over the active window."""

    def _parent(self):
        return QApplication.activeWindow()

    def _ask(self, run):
        # A wait cursor may be up while connecting.
        restore = QApplication.overrideCursor() is not None
        if restore:
            _normal_cursor()
        try:
            return run()
        finally:
            if restore:
                _wait_cursor()

    def ask_login(self, title, server, username):
        return self._ask(lambda: AuthenticateDialog(title, server, username, parent=self._parent()).ask())

    def confirm_host_key(self, host, key_type, fingerprint):
        text = (f"The authenticity of host '{host}' can't be established.\n\n"
                f"{key_type} key fingerprint is {fingerprint}.\n\n"
                "Do you want to trust this host and continue connecting? The key will be "
                "remembered.")
        return self._ask(lambda: QMessageBox.question(
            self._parent(), "Unknown Host Key", text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes)

    def ask_passphrase(self, key_path):
        def run():
            text, ok = QInputDialog.getText(self._parent(), "Private Key Passphrase",
                                            f"Enter the passphrase for the key '{key_path}':",
                                            QLineEdit.EchoMode.Password)
            return text if ok else None
        return self._ask(run)

    def confirm_certificate(self, host, error):
        text = (f"The TLS certificate of '{host}' could not be verified:\n{error}\n\n"
                "Connect anyway? The connection may not be secure.")
        return self._ask(lambda: QMessageBox.question(
            self._parent(), "Untrusted Certificate", text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes)


def install_ui():
    """Lets remote connections ask the user."""
    service = remotefiles.service()
    if not isinstance(service.ui, QtRemoteUI):
        service.ui = QtRemoteUI()
    return service


# The file browser -----------------------------------------------------------------


def _icon_button(kind, name, tip, slot):
    """.button-toolbar-a: a bare icon."""
    button = QToolButton()
    button.setIcon(icons.ko_svg(kind, name, 16, QGuiApplication.palette().text().color().name()))
    button.setIconSize(QSize(16, 16))
    button.setFixedSize(QSize(22, 22))
    button.setAutoRaise(True)
    button.setToolTip(tip)
    button.setStyleSheet("QToolButton { padding: 0; margin: 0 0 0 2px; border: none; }")
    button.clicked.connect(slot)
    return button


def filter_regex(patterns):
    """filebrowseview.setFilter: "*.py; *.pyw" as a case-insensitive
    regex ("*.*" matches everything). Like Komodo, it isn't anchored."""
    parts = []
    for pattern in re.split(r";[ ]*", patterns or "*.*"):
        if pattern == "*.*":
            parts.append(".*")
        else:
            parts.append(pattern.replace(".", "\\.").replace("*", ".*"))
    return re.compile("|".join(f"({p})" for p in parts), re.IGNORECASE)


def format_date(mtime):
    """formatDate: the short date and the time with seconds."""
    if mtime > 4000000000:
        return "(Unknown date)"
    if not mtime:
        return ""
    return time.strftime("%x %X", time.localtime(mtime))


class _Item(QTreeWidgetItem):
    """A row; directories stay above files whatever the sort."""

    def __init__(self, info):
        super().__init__([info.name, "" if info.is_dir else str(info.size), format_date(info.mtime)])
        self.info = info

    def __lt__(self, other):
        tree = self.treeWidget()
        column = tree.sortColumn() if tree else 0
        ascending = tree is None or tree.header().sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
        if self.info.is_dir != other.info.is_dir:
            # Folders first in either direction.
            return self.info.is_dir == ascending
        if column == 1:
            return self.info.size < other.info.size
        if column == 2:
            return self.info.mtime < other.info.mtime
        return self.info.name < other.info.name


class RemoteFileDialog(QDialog):
    """filebrowser.xul: pick remote files to open, a file name to save
    as, or a folder. `selected_uris` holds the result."""

    def __init__(self, service, mode=MODE_OPEN, title=None, default_uri="", default_name="",
                 filters=None, open_server_prefs=None, open_help=None, parent=None):
        super().__init__(parent)
        self.setObjectName("openremote-window")
        self.service = service
        self.mode = mode
        self.filters = filters or [("All Files", "*.*")]
        self.open_server_prefs = open_server_prefs
        self.open_help = open_help
        self.connection = None
        self.location = None
        self.current_dir = None
        self.selected_uris = []
        self.resize(560, 400)
        self.setWindowTitle(title or {MODE_OPEN: "Open Files", MODE_SAVE: "Save File As",
                                      MODE_FOLDER: "Open Remote Folder"}[mode])
        self._build()
        self._servers = []
        self.refresh_server_menu()
        if default_uri:
            QApplicationLater.call(self, lambda: self._start(default_uri))
        self.text_input.setFocus()

    # Layout ------------------------------------------------------------

    def _build(self):
        layout = QVBoxLayout(self)
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        server_label = QLabel("Server:")
        self.server_combo = QComboBox()
        self.server_combo.setEditable(True)
        self.server_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        server_label.setBuddy(self.server_combo)
        self.server_combo.activated.connect(self._server_activated)
        self.server_combo.lineEdit().returnPressed.connect(
            lambda: self.on_server_changed(self.server_combo.currentText()))
        accounts = _icon_button("fontawesome", "cog", "Accounts", self.go_server_prefs)
        grid.addWidget(server_label, 0, 0)
        grid.addWidget(self.server_combo, 0, 1)
        grid.addWidget(accounts, 0, 2)

        look_in = QLabel("Look in:")
        self.look_in = QComboBox()
        look_in.setBuddy(self.look_in)
        self.look_in.activated.connect(lambda i: self.goto_directory(self.look_in.itemText(i)))
        nav = QHBoxLayout()
        nav.setSpacing(0)
        self.back_button = _icon_button("fontawesome", "arrow-left",
                                        "Go to the last visited Directory", self.go_last)
        self.up_button = _icon_button("icomoon", "folder-upload", "Go up one Directory", self.go_up)
        self.mkdir_button = _icon_button("icomoon", "folder-plus", "Create Directory", self.do_mkdir)
        self.refresh_button = _icon_button("fontawesome", "refresh", "Refresh List", self.do_refresh)
        for button in (self.back_button, self.up_button, self.mkdir_button, self.refresh_button):
            nav.addWidget(button)
        grid.addWidget(look_in, 1, 0)
        grid.addWidget(self.look_in, 1, 1)
        grid.addLayout(nav, 1, 2)
        layout.addLayout(grid)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Name", "Size", "Last Modified"])
        self.tree.setRootIsDecorated(False)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection
                                   if self.mode == MODE_OPEN else
                                   QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.itemSelectionChanged.connect(self.on_select)
        self.tree.itemDoubleClicked.connect(lambda *_: self.open_selected())
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        backspace = QShortcut(QKeySequence(Qt.Key.Key_Backspace), self.tree)
        backspace.setContext(Qt.ShortcutContext.WidgetShortcut)
        backspace.activated.connect(self.go_up)
        refresh = QShortcut(QKeySequence(Qt.Key.Key_F5), self)
        refresh.activated.connect(self.do_refresh)
        layout.addWidget(self.tree, 1)
        self._folder_icon = QIcon(os.path.join(KOMODO_IMAGES, "folder-closed.png"))
        self._file_icon = QIcon(os.path.join(KOMODO_IMAGES, "file_icon.png"))

        bottom = QGridLayout()
        bottom.setColumnStretch(1, 1)
        self.name_label = QLabel("Folder name:" if self.mode == MODE_FOLDER else "File name:")
        self.text_input = QLineEdit()
        self.name_label.setBuddy(self.text_input)
        self.text_input.textEdited.connect(lambda _: self.do_enabling())
        self.text_input.returnPressed.connect(self.text_input_ok)
        bottom.addWidget(self.name_label, 0, 0)
        bottom.addWidget(self.text_input, 0, 1)
        self.filter_combo = QComboBox()
        if self.mode != MODE_FOLDER:
            types = QLabel("Files of type:")
            types.setBuddy(self.filter_combo)
            for title, patterns in self.filters:
                self.filter_combo.addItem(f"{title} ({patterns})", patterns)
            self.filter_combo.currentIndexChanged.connect(lambda _: self.fill_tree())
            bottom.addWidget(types, 1, 0)
            bottom.addWidget(self.filter_combo, 1, 1)
        layout.addLayout(bottom)

        row = QHBoxLayout()
        self.status = QLabel("")
        self.status.setStyleSheet("color: red;")
        row.addWidget(self.status, 1)
        self.ok_button = QPushButton(self.ok_action())
        self.ok_button.setDefault(True)
        self.ok_button.setEnabled(False)
        self.ok_button.clicked.connect(self.do_ok)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        help_button = QPushButton("&Help")
        help_button.clicked.connect(self.go_help)
        for button in (self.ok_button, cancel, help_button):
            button.setAutoDefault(False)
            row.addWidget(button)
        self.ok_button.setDefault(True)
        layout.addLayout(row)

    # Servers -----------------------------------------------------------

    def refresh_server_menu(self, select_alias=None):
        """setupServerMenuList: a blank entry, the servers, "Add Server"."""
        current = self.server_combo.currentText()
        self._servers = self.service.servers()
        self.server_combo.blockSignals(True)
        self.server_combo.clear()
        self.server_combo.addItem("", None)
        for server in self._servers:
            self.server_combo.addItem(server.alias, server.alias)
        self.server_combo.addItem("Add Server", "#add")
        font = self.server_combo.font()
        font.setBold(True)
        self.server_combo.setItemData(self.server_combo.count() - 1, font, Qt.ItemDataRole.FontRole)
        index = self.server_combo.findData(select_alias) if select_alias else -1
        if index >= 0:
            self.server_combo.setCurrentIndex(index)
        else:
            self.server_combo.setCurrentIndex(0)
            self.server_combo.setEditText(current)
        self.server_combo.blockSignals(False)

    def _server_activated(self, index):
        data = self.server_combo.itemData(index)
        if data == "#add":
            self.server_combo.setCurrentIndex(0)
            self.go_server_prefs()
            return
        self.on_server_changed(self.server_combo.itemText(index))

    def go_server_prefs(self):
        if self.open_server_prefs is not None:
            self.open_server_prefs(self)
        self.refresh_server_menu(self.location.alias if self.location else None)

    def go_help(self):
        if self.open_help is not None:
            self.open_help("opening_remote_files")

    def _error(self, message):
        if message != "Login cancelled by user.":
            QMessageBox.warning(self, "Komodo", f"Error: '{message}'")

    def _start(self, uri):
        """filebrowserLoad with a default directory: connect, then go to
        the URI's directory (or the file's)."""
        location = self.service.parse(uri)
        if location is None:
            return
        self.server_combo.setEditText(location.alias or location.base_uri())
        if location.alias:
            index = self.server_combo.findData(location.alias)
            if index >= 0:
                self.server_combo.setCurrentIndex(index)
        if self.connect(location):
            self.set_initial_directory(location.path or location.server_path or None)

    def on_server_changed(self, text):
        """onServerChanged: an alias from the list, or a typed URI."""
        self.close_connection()
        self.status.setText("")
        self.tree.clear()
        self.look_in.clear()
        text = (text or "").strip()
        if not text:
            return
        server = next((s for s in self._servers if s.alias == text), None)
        if server is not None:
            location = self.service.parse(f"{server.scheme}://{server.alias}")
        else:
            location = self.service.parse(text)
            if location is None:
                QMessageBox.warning(self, "Komodo", URL_MUST_BEGIN)
                return
        if self.connect(location):
            self.set_initial_directory(location.path or None)

    def connect(self, location):
        """connectToServer."""
        _wait_cursor()
        try:
            self.connection = self.service.connect(location)
        except RemoteError as exc:
            _normal_cursor()
            self._error(str(exc))
            return False
        _normal_cursor()
        self.location = location
        return True

    def close_connection(self):
        """closeFTP: the connection stays in the service's cache."""
        self.connection = None
        self.location = None
        self.current_dir = None

    def set_initial_directory(self, path):
        """setInitialDirectory: the path, its parent if it is a file, or
        the home directory."""
        self.look_in.clear()
        _wait_cursor()
        try:
            path = self.connection.fix_path(path or "~")
            info = self.connection.stat(path)
            if info is not None and not info.is_dir:
                if self.mode == MODE_SAVE and not self.text_input.text():
                    self.text_input.setText(info.name)
                path = remotefiles.parent_path(path) or "/"
            elif info is None:
                path = self.connection.home()
        except RemoteError as exc:
            _normal_cursor()
            self._error(str(exc))
            return
        _normal_cursor()
        self.goto_directory(path)

    # Directories --------------------------------------------------------

    def goto_directory(self, path, refresh=False):
        """gotoDirectory: list it, add it to the history, show "(Cached
        at: ...)" for a listing older than 5 seconds."""
        if self.connection is None:
            return False
        _wait_cursor()
        try:
            entries = self.connection.list(path, refresh=refresh)
        except RemoteError as exc:
            _normal_cursor()
            QMessageBox.warning(self, "Komodo", f"Cannot change directory: {exc}")
            return False
        _normal_cursor()
        self.current_dir = self.connection.fix_path(path)
        self._entries = entries
        self.fill_tree()
        if self.mode != MODE_SAVE:
            self.text_input.clear()
        self.do_enabling()
        self.add_to_history(self.current_dir)
        listed = self.connection.listed_at(self.current_dir)
        if listed and listed < time.time() - 5:
            self.status.setText("(Cached at: %s)" % time.strftime("%H:%M:%S", time.localtime(listed)))
        else:
            self.status.setText("")
        return True

    def fill_tree(self):
        """filterFiles: folders always, files matching the filter (none
        when picking a folder)."""
        self.tree.clear()
        pattern = filter_regex(self.filter_combo.currentData()) if self.mode != MODE_FOLDER else None
        items = []
        for info in getattr(self, "_entries", []):
            if not info.is_dir and (pattern is None or not pattern.search(info.name)):
                continue
            item = _Item(info)
            item.setIcon(0, self._folder_icon if info.is_dir else self._file_icon)
            items.append(item)
        self.tree.addTopLevelItems(items)
        self.tree.sortItems(self.tree.sortColumn(), self.tree.header().sortIndicatorOrder())

    def add_to_history(self, path):
        """addToHistory: the current directory first."""
        index = self.look_in.findText(path)
        if index >= 0:
            self.look_in.removeItem(index)
        self.look_in.insertItem(0, path)
        self.look_in.setCurrentIndex(0)

    def go_last(self):
        """goLast: the previous directory; the current one moves last."""
        if self.look_in.count() > 1:
            current = self.look_in.itemText(0)
            target = self.look_in.itemText(1)
            self.look_in.removeItem(0)
            self.look_in.addItem(current)
            self.goto_directory(target)

    def go_up(self):
        if self.current_dir:
            parent = remotefiles.parent_path(self.current_dir)
            if parent:
                self.goto_directory(parent)

    def do_refresh(self):
        if self.current_dir:
            self.goto_directory(self.current_dir, refresh=True)

    def do_mkdir(self):
        if not self.current_dir:
            return
        name = prompt_dialog("Enter the name for the new directory", parent=self)
        if not name:
            return
        try:
            self.connection.mkdir(remotefiles.join(self.current_dir, name))
        except RemoteError as exc:
            QMessageBox.warning(self, "Komodo", f"Cannot make new directory: {exc}")
            return
        self.goto_directory(self.current_dir, refresh=True)

    def _context_menu(self, pos):
        if not self.tree.selectedItems():
            return
        menu = QMenu(self)
        menu.addAction("Delete", self.do_delete)
        menu.addAction("Rename", self.do_rename)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def do_rename(self):
        items = self.tree.selectedItems()
        if not items:
            return
        info = items[0].info
        new_name = prompt_dialog("Enter the new name for the file or directory", info.name, parent=self)
        if not new_name or new_name == info.name:
            return
        try:
            self.connection.rename(info.path, remotefiles.join(self.current_dir, new_name))
        except RemoteError as exc:
            QMessageBox.warning(self, "Komodo", f"Unable to rename file. {exc}")
        self.goto_directory(self.current_dir, refresh=True)

    def do_delete(self):
        items = self.tree.selectedItems()
        if not items:
            return
        if QMessageBox.question(self, "Komodo", "Are you sure you want to delete the selected files?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        for item in items:
            info = item.info
            try:
                if info.is_dir and not info.is_link:
                    answer = QMessageBox.question(
                        self, "Directory deletion",
                        f"The file '{info.name}' is a Directory. This will delete all the contents "
                        "of this folder as well.",
                        QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
                    if answer != QMessageBox.StandardButton.Ok:
                        continue
                    self.connection.remove_tree(info.path)
                else:
                    self.connection.remove(info.path)
            except RemoteError as exc:
                QMessageBox.warning(self, "Komodo", f"Unable to remove '{info.path}'\n {exc}")
        self.goto_directory(self.current_dir, refresh=True)

    # Selection and OK ----------------------------------------------------

    def ok_action(self, info=None):
        """getOKAction."""
        if info is not None and info.is_dir and self.mode != MODE_FOLDER:
            return "Open"
        return {MODE_FOLDER: "Select", MODE_OPEN: "Open", MODE_SAVE: "Save"}[self.mode]

    def _selected_infos(self):
        """getSelectedFiles: one directory, or files only."""
        items = self.tree.selectedItems()
        current = self.tree.currentItem()
        if current is not None and current.isSelected() and current.info.is_dir:
            return [current.info]
        files = [item.info for item in items if not item.info.is_dir]
        if files:
            return files
        return [items[0].info] if items else []

    def on_select(self):
        """onSelect: the names into the text field."""
        infos = self._selected_infos()
        text, last = "", None
        for info in infos:
            last = info
            if info.is_dir:
                if self.mode == MODE_FOLDER:
                    text = info.name
                break
            if self.mode != MODE_FOLDER:
                text = text + FILE_LIST_SEP + info.name if text else info.name
        if text:
            self.ok_button.setText(self.ok_action(last))
            self.text_input.setText(text)
        self.ok_button.setEnabled(bool(self.text_input.text()))

    def do_enabling(self):
        enable = bool(self.text_input.text())
        if not enable and self.mode == MODE_FOLDER and self.current_dir:
            enable = True
        self.ok_button.setEnabled(enable)
        if not self.tree.selectedItems():
            self.ok_button.setText(self.ok_action())

    def open_selected(self):
        """openSelectedFile: into a directory, or OK for files."""
        infos = self._selected_infos()
        if not infos:
            return
        if infos[0].is_dir:
            self.goto_directory(infos[0].path)
            return
        self.do_ok()

    def text_input_ok(self):
        if self.text_input.text():
            self.tree.blockSignals(True)
            self.tree.clearSelection()
            self.tree.blockSignals(False)
            self.do_ok()

    def _path_for(self, name):
        if name.startswith(("~", "/")):
            return self.connection.fix_path(name)
        return remotefiles.join(self.current_dir, name)

    def do_ok(self):
        """onOK."""
        if self.connection is None or self.current_dir is None:
            return
        infos = self._selected_infos()
        names = [n for n in self.text_input.text().split(FILE_LIST_SEP)]
        if self.text_input.text() and self.mode == MODE_SAVE:
            infos = []
        chosen = list(infos)
        _wait_cursor()
        try:
            for name in names:
                if not name:
                    if self.mode == MODE_FOLDER:
                        chosen.append(self.connection.stat(self.current_dir))
                    continue
                path = self._path_for(name)
                if any(c is not None and c.path == path for c in chosen):
                    continue
                info = self.connection.stat(path)
                if info is None:
                    if self.mode != MODE_SAVE:
                        _normal_cursor()
                        QMessageBox.warning(self, "Komodo", f"File path does not exist: {path}")
                        _wait_cursor()
                        continue
                    info = remotefiles.RemoteInfo(name=posixpath.basename(path), path=path,
                                                  mode=0)
                    info.missing = True
                chosen.append(info)
        except RemoteError as exc:
            _normal_cursor()
            self._error(str(exc))
            return
        _normal_cursor()
        chosen = [c for c in chosen if c is not None]
        if not chosen:
            return
        first = chosen[0]
        if self.mode == MODE_OPEN:
            if first.is_dir:
                self.goto_directory(first.path)
                self.text_input.clear()
                self.do_enabling()
                return
            self.selected_uris = [self.location.uri_for(c.path) for c in chosen if not c.is_dir]
        elif self.mode == MODE_SAVE:
            if getattr(first, "missing", False):
                parent = remotefiles.parent_path(first.path) or "/"
                if parent != self.current_dir:
                    try:
                        parent_info = self.connection.stat(parent)
                    except RemoteError:
                        parent_info = None
                    if parent_info is None or not parent_info.is_dir:
                        QMessageBox.warning(
                            self, f"Error saving {first.path}",
                            f"Path {parent} doesn't exist, can't save {first.path}")
                        return
            elif first.is_dir:
                self.goto_directory(first.path)
                return
            else:
                answer = QMessageBox.question(
                    self, "Komodo", f"{first.path} already exists.\nDo you want to replace it?",
                    QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
                if answer != QMessageBox.StandardButton.Ok:
                    return
            self.selected_uris = [self.location.uri_for(first.path)]
        else:
            path = first.path if first.is_dir else self.current_dir
            self.selected_uris = [self.location.uri_for(path)]
        self.accept()


class QApplicationLater:
    """A single-shot call once the dialog is on screen (filebrowserLoad's
    setTimeout(setInitialDirectory, 0))."""

    @staticmethod
    def call(widget, func):
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, widget, func)


_last_remote_location = ""


def browse(parent, mode, default_uri="", default_name="", title=None, open_server_prefs=None,
           open_help=None, filters=None):
    """ko.filepicker.remoteFileBrowser: the chosen URIs (empty if
    cancelled). Without a default, the last remote location of this
    session."""
    global _last_remote_location
    service = install_ui()
    dialog = RemoteFileDialog(service, mode, title, default_uri or _last_remote_location,
                              default_name, filters, open_server_prefs, open_help, parent)
    if default_name:
        dialog.text_input.setText(default_name)
        dialog.do_enabling()
    try:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return []
        uris = dialog.selected_uris
    finally:
        dialog.deleteLater()
    if uris and mode != MODE_FOLDER:
        _last_remote_location = uris[0].rsplit("/", 1)[0]
    return uris


# The Servers pref panel --------------------------------------------------------------


class ServersPanelScript:
    """pref-servers.js: edit the list of remote accounts; OK saves it if
    it changed (asking first about an entry with unsaved edits)."""

    def __init__(self, panel):
        self.panel = panel
        e = panel.elements
        self.e = e
        names = ("serversList", "buttonClear", "buttonDelete", "server_types", "ftp_passive_mode",
                 "alias", "hostname", "port", "username", "password", "privatekey", "path",
                 "anonymousCheckbox", "buttonAdd")
        self.ok_widgets = all(name in e for name in names)
        if not self.ok_widgets:
            return
        self.servers = remotefiles.load_servers()
        self.original = [ServerInfo(**vars(s)) for s in self.servers]
        self.current = -1
        for name in names + ("ssh_browse_keyfile_button",):
            widget = e.get(name)
            if widget is not None:
                widget.setEnabled(True)
                widget.setToolTip(widget.toolTip() if widget.toolTip() != "Not supported by qtedit yet"
                                  else "")
        e["password"].setEchoMode(QLineEdit.EchoMode.Password)
        # <textbox id="privatekey" flex="1">: takes the row's free width.
        # (size="30" gave it a maximum width; flex wins in Gecko.)
        e["privatekey"].setMaximumWidth(16777215)
        e["privatekey"].setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row = e["privatekey"].parentWidget()
        if row is not None and row.layout() is not None:
            row.layout().setStretchFactor(e["privatekey"], 1)
        e["buttonClear"].clicked.connect(self.on_clear)
        e["buttonDelete"].clicked.connect(self.on_delete)
        e["buttonAdd"].clicked.connect(self.on_add)
        e["anonymousCheckbox"].toggled.connect(self.on_anonymous)
        e["serversList"].activated.connect(
            lambda i: self.load_entry(e["serversList"].itemText(i)))
        e["server_types"].currentIndexChanged.connect(lambda _: self.check_add_button())
        e["ftp_passive_mode"].currentIndexChanged.connect(lambda _: self.check_add_button())
        for name in ("alias", "hostname", "port", "username", "password", "privatekey", "path"):
            e[name].textEdited.connect(lambda _: self.check_add_button())
        if "ssh_browse_keyfile_button" in e:
            e["ssh_browse_keyfile_button"].clicked.connect(self.browse_key)
        self._passive_box = e.get("ftp_passive_mode_vbox", e["ftp_passive_mode"])
        self._key_box = e.get("ssh_privatekey_vbox", e["privatekey"])
        e["buttonDelete"].setEnabled(False)
        e["buttonAdd"].setEnabled(False)
        self.set_menu_list(None)
        self.check_add_button()

    def loaded(self):
        pass

    # pref-servers.js ------------------------------------------------------

    def protocol_label(self):
        return self.e["server_types"].currentText()

    def set_menu_list(self, alias):
        """_setMenuList."""
        combo = self.e["serversList"]
        combo.blockSignals(True)
        combo.clear()
        for server in self.servers:
            combo.addItem(server.alias)
        combo.blockSignals(False)
        if self.servers:
            index = combo.findText(alias) if alias else -1
            if index < 0:
                index = 0
            combo.setCurrentIndex(index)
            self.load_entry(combo.itemText(index))

    def toggle_settings(self):
        """togglePassiveFTPSettings and toggleSshPrivatekeySettings."""
        ftp = self.e["server_types"].currentIndex() <= 1
        self._passive_box.setVisible(ftp)
        self._key_box.setVisible(self.protocol_label() in ("SFTP", "SCP"))

    def check_add_button(self):
        """checkAddButtonStatus."""
        alias = self.e["alias"].text()
        hostname = self.e["hostname"].text().strip()
        self.e["buttonAdd"].setEnabled(bool(alias and hostname))
        self.toggle_settings()

    def alias_index(self, alias):
        return next((i for i, s in enumerate(self.servers) if s.alias == alias), -1)

    def load_entry(self, alias):
        """loadServerEntryWithAlias."""
        index = self.alias_index(alias)
        if index < 0:
            return
        server = self.servers[index]
        e = self.e
        types = e["server_types"]
        types.blockSignals(True)
        types.setCurrentIndex(max(0, types.findText(server.protocol.upper())))
        types.blockSignals(False)
        e["alias"].setText(server.alias)
        e["hostname"].setText(server.hostname)
        e["port"].setText("" if server.port < 0 else str(server.port))
        e["path"].setText(server.path)
        e["username"].setText(server.username)
        e["password"].setText(remotefiles.server_password(server))
        e["ftp_passive_mode"].blockSignals(True)
        e["ftp_passive_mode"].setCurrentIndex(1 if server.passive else 0)
        e["ftp_passive_mode"].blockSignals(False)
        e["privatekey"].setText(server.privatekey)
        self.current = index
        e["buttonDelete"].setEnabled(True)
        e["buttonAdd"].setEnabled(False)
        e["buttonAdd"].setText("Update")
        e["anonymousCheckbox"].blockSignals(True)
        e["anonymousCheckbox"].setChecked(server.username == "anonymous")
        e["anonymousCheckbox"].blockSignals(False)
        self.toggle_settings()

    def on_add(self):
        """onAddServerEntry: add, or update the loaded entry."""
        e = self.e
        protocol = self.protocol_label()
        alias = e["alias"].text()
        hostname = e["hostname"].text().strip()
        port_text = e["port"].text().strip()
        try:
            port = int(port_text) if port_text else -1
        except ValueError:
            port = -1
        username = e["username"].text()
        if not alias or not hostname or not username:
            QMessageBox.warning(self.panel, "Servers",
                                "Missing a required field. Name, Host Name and User Name are "
                                "required fields.")
            return False
        if (protocol in ("SFTP", "SCP") and port == 21) or (protocol == "FTP" and port == 22):
            answer = QMessageBox.question(
                self.panel, "WARNING: Incorrect port?",
                "You may have specified the wrong port. FTP uses port 21 by default. SFTP and SCP "
                "use port 22 by default. Do you wish to keep this setting?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return False
        info = ServerInfo(protocol=protocol, alias=alias, hostname=hostname, port=port,
                          username=username, password=e["password"].text(), path=e["path"].text(),
                          passive=e["ftp_passive_mode"].currentIndex(),
                          privatekey=e["privatekey"].text())
        if self.current > -1:
            info.guid = self.servers[self.current].guid
            self.servers[self.current] = info
            combo = e["serversList"]
            combo.setItemText(combo.currentIndex(), alias)
        else:
            if self.alias_index(alias) > -1:
                QMessageBox.warning(self.panel, "Servers", "The entry name must be unique, please "
                                    "correct this.")
                return False
            self.servers.append(info)
            self.servers.sort(key=lambda s: s.alias)
            self.set_menu_list(alias)
        e["buttonAdd"].setEnabled(False)
        return True

    def on_delete(self):
        """onDeleteServerEntry."""
        if self.current > -1:
            del self.servers[self.current]
            self.on_clear()
            self.set_menu_list(None)
        self.toggle_settings()

    def on_clear(self):
        """onClearServerEntry: a blank entry for a new server."""
        e = self.e
        e["server_types"].setCurrentIndex(0)
        e["serversList"].setCurrentIndex(-1)
        for name in ("alias", "hostname", "port", "path", "username", "password", "privatekey"):
            e[name].setText("")
        e["ftp_passive_mode"].setCurrentIndex(1)
        self.current = -1
        e["buttonDelete"].setEnabled(False)
        e["buttonAdd"].setEnabled(False)
        e["buttonAdd"].setText("Add")
        e["anonymousCheckbox"].blockSignals(True)
        e["anonymousCheckbox"].setChecked(False)
        e["anonymousCheckbox"].blockSignals(False)
        self.toggle_settings()

    def on_anonymous(self, checked):
        """fillAnonymous (Komodo fills it in whichever way the box goes)."""
        self.e["username"].setText("anonymous")
        self.e["password"].setText("user@anon.org")
        self.check_add_button()

    def browse_key(self):
        """browseForSSHKeyfile: from the key's folder, or ~/.ssh."""
        current = self.e["privatekey"].text()
        start = os.path.dirname(current) if current and os.path.exists(os.path.dirname(current)) else ""
        if not start:
            ssh_dir = os.path.join(os.path.expanduser("~"), ".ssh")
            start = ssh_dir if os.path.exists(ssh_dir) else ""
        path, _ = QFileDialog.getOpenFileName(self.panel, "Select File", start)
        if path:
            self.e["privatekey"].setText(path)
            self.check_add_button()

    # OK -------------------------------------------------------------------------

    def ok(self):
        """OnPreferencePageOK."""
        if not self.ok_widgets:
            return True
        if self.e["buttonAdd"].isEnabled():
            answer = QMessageBox.question(
                self.panel, "Server preferences",
                f"Do you wish to save changes to server '{self.e['alias'].text()}'?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes)
            if answer == QMessageBox.StandardButton.Yes and not self.on_add():
                return False
        timeout = self.e.get("remotefiles_defaultConnectionTimeout")
        if timeout is not None:
            try:
                valid = int(timeout.text()) > 0
            except ValueError:
                valid = False
            if not valid:
                QMessageBox.warning(self.panel, "Komodo", "Servers: The default connection timeout "
                                    "field must be an integer greater than zero.")
                return False
        if self._key(self.servers) != self._key(self.original):
            remotefiles.save_servers(self.servers)
            self.original = [ServerInfo(**vars(s)) for s in self.servers]
        return True

    @staticmethod
    def _key(servers):
        """areServerListsEquivalent: everything but the ids."""
        return [(s.protocol, s.alias, s.hostname, s.port, s.path, s.passive, s.username,
                 s.password, s.privatekey) for s in servers]


def register_panel_script():
    from qtedit.prefs_panels import PANEL_SCRIPTS, SUPPORTED_PREFS
    PANEL_SCRIPTS["pref-servers.xul"] = ServersPanelScript
    SUPPORTED_PREFS.add("remotefiles_defaultConnectionTimeout")


register_panel_script()
