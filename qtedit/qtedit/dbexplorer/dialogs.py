"""The Database Explorer's dialogs: Add/Modify a Database Connection
(addConnection.xul), Add/Edit Row (editRow.xul) and the index and
trigger windows (indexDisplay.xul, triggerDisplay.xul).

Komodo bugs not copied:
- a cancelled "create anyway" still left the new password in the login
  manager (it is stored only for a saved connection);
- the edit dialog's string test compared "varchar" with a list entry
  instead of the column type, so VARCHAR columns got one-line boxes.
"""

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from qtedit import dbexplorer as dbx
from qtedit.dbexplorer import backends

EMPTY = "The specified database is empty"
CONNECT_ERROR = "Komodo hit an error condition when trying to connect to this database: {}"
ANYWAY = "Create the entry anyway?"
NOT_AVAILABLE = "The database adapter {} currently isn't available: {}"


class ConnectionDialog(QDialog):
    """addConnection.xul: operation "add" or "modify" (with the info)."""

    def __init__(self, prefs, info=None, parent=None):
        super().__init__(parent)
        self.prefs = prefs
        self.original = info
        self.modify = info is not None
        self.result_info = None
        self.result_password = ""
        self.setWindowTitle("Add a Database Connection" if not self.modify else "Modify a Database Connection")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Database Type"))
        self.db_types = QComboBox()
        self.db_types.setObjectName("db_types")
        self._drivers = backends.sorted_drivers()
        for index, driver in enumerate(self._drivers):
            self.db_types.addItem(driver.display_name, driver.display_name)
            if not driver.is_enabled():
                self.db_types.setItemData(index, QColor("red"), Qt.ItemDataRole.ForegroundRole)
                self.db_types.setItemData(index, NOT_AVAILABLE.format(driver.display_name, driver.disabled_reason),
                                          Qt.ItemDataRole.ToolTipRole)
        layout.addWidget(self.db_types)
        self.error_box = QFrame()
        self.error_box.setObjectName("errorMessageBox")
        self.error_box.setStyleSheet("QFrame#errorMessageBox { border: 1px solid red; }")
        error_layout = QHBoxLayout(self.error_box)
        self.error_message = QLabel()
        self.error_message.setWordWrap(True)
        error_layout.addWidget(self.error_message, 1)
        hide = QPushButton("Hide")
        hide.clicked.connect(self.error_box.hide)
        error_layout.addWidget(hide)
        self.error_box.hide()
        layout.addWidget(self.error_box)
        self.deck = QStackedWidget()
        # File based.
        file_page = QWidget()
        file_layout = QVBoxLayout(file_page)
        file_layout.setContentsMargins(0, 10, 0, 0)
        file_layout.addWidget(QLabel("Database File"))
        row = QHBoxLayout()
        self.dbPath = QLineEdit()
        self.dbPath.setObjectName("dbPath")
        self.dbPath.textChanged.connect(self._check_ok)
        row.addWidget(self.dbPath, 1)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        file_layout.addLayout(row)
        file_layout.addStretch(1)
        self.deck.addWidget(file_page)
        # Connection based.
        server_page = QWidget()
        grid = QGridLayout(server_page)
        grid.setContentsMargins(0, 10, 0, 0)
        self.hostname = QLineEdit("localhost")
        self.port = QLineEdit()
        self.port.setToolTip("If no port is given, the default DB connection port will be used.")
        self.username = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.socket = QLineEdit()
        self.socket.setToolTip("Optional field for specifying an alternative socket.")
        for row_index, (label, edit, name) in enumerate((
                ("Host Name", self.hostname, "hostname"), ("Port Number", self.port, "port"),
                ("User Name", self.username, "username"), ("Password", self.password, "password"),
                ("Socket", self.socket, "socket"))):
            edit.setObjectName(name)
            grid.addWidget(QLabel(label), row_index, 0)
            grid.addWidget(edit, row_index, 1)
        self.hostname.textChanged.connect(self._check_ok)
        self.username.textChanged.connect(self._check_ok)
        self.password.textChanged.connect(self._password_changed)
        checks = QHBoxLayout()
        self.hasPassword = QCheckBox("Has Password")
        self.hasPassword.setObjectName("hasPassword")
        self.hasPassword.clicked.connect(self._has_password_clicked)
        self.showPassword = QCheckBox("Show Password")
        self.showPassword.setObjectName("showPassword")
        self.showPassword.toggled.connect(self._show_password)
        checks.addWidget(self.hasPassword)
        checks.addWidget(self.showPassword)
        checks.addStretch(1)
        grid.addLayout(checks, 5, 1)
        grid.setRowStretch(6, 1)
        self.deck.addWidget(server_page)
        layout.addWidget(self.deck, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText("Update" if self.modify else "Add")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._orig_has_password = False
        self._current_type = None
        self.db_types.currentIndexChanged.connect(self._type_changed)
        self._load(info)
        self.resize(460, 340)

    # Setup ------------------------------------------------------------------------

    def _type_index(self, name):
        index = self.db_types.findData(name)
        return index if index >= 0 else self.db_types.findData("SQLite3")

    def _load(self, info):
        if info is not None:
            index = self._type_index(info.db_type)
            self.db_types.setCurrentIndex(index)
            self._current_type = self.db_types.currentData()
            if info.file_based:
                self.dbPath.setText(info.dbPath)
            else:
                self.hostname.setText(info.hostname)
                self.port.setText(info.port)
                self.username.setText(info.username)
                self.socket.setText(info.socket)
                self._orig_has_password = info.hasPassword
                self.hasPassword.setChecked(info.hasPassword)
                if info.hasPassword:
                    self.password.setText(dbx.load_password(info))
                    self.showPassword.setChecked(info.showPassword)
        else:
            last = dbx.last_db_type(self.prefs)
            index = self._type_index(last)
            driver = self._drivers[index]
            if not driver.is_enabled():
                index = self._type_index("SQLite3")
            self.db_types.setCurrentIndex(index)
            self._current_type = self.db_types.currentData()
        self._update_deck()
        self._password_changed()
        self._check_ok()

    def driver(self):
        return backends.driver(self.db_types.currentData())

    def _type_changed(self, _index):
        driver = self.driver()
        if driver is not None and not driver.is_enabled():
            from qtedit import dialogs
            dialogs.alert(self.prefs, NOT_AVAILABLE.format(driver.display_name, driver.disabled_reason),
                          parent=self)
            self.db_types.blockSignals(True)
            self.db_types.setCurrentIndex(self._type_index(self._current_type))
            self.db_types.blockSignals(False)
            return
        self._current_type = self.db_types.currentData()
        self._update_deck()
        self._check_ok()

    def _update_deck(self):
        driver = self.driver()
        self.deck.setCurrentIndex(0 if driver is not None and driver.file_based else 1)
        if driver is not None and driver.default_port:
            self.port.setPlaceholderText(driver.default_port)
        # The socket field: MySQL's socket, PostgreSQL's socket directory,
        # Oracle's service name.
        self.socket.setPlaceholderText({"Oracle": "service name (XE)", "PostgreSQL": "socket directory"}
                                       .get(self.db_types.currentData(), ""))

    def browse(self):
        start = os.path.dirname(self.dbPath.text()) or os.path.expanduser("~")
        path, _filter = QFileDialog.getOpenFileName(self, "Database File", start)
        if path:
            self.dbPath.setText(path)
        return path

    def _check_ok(self):
        """checkAddButtonStatus."""
        if self.deck.currentIndex() == 0:
            ok = bool(self.dbPath.text().strip())
        else:
            ok = bool(self.hostname.text().strip() and self.username.text().strip())
        self.ok_button.setEnabled(ok)

    def _has_password_clicked(self, checked):
        self._orig_has_password = checked

    def _show_password(self, on):
        self.password.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)

    def _password_changed(self, _text=None):
        """updateOnPassword: a typed password means it has one."""
        has_text = bool(self.password.text())
        self.showPassword.setEnabled(has_text)
        if has_text:
            self.hasPassword.setEnabled(False)
            self.hasPassword.setChecked(True)
        else:
            self.hasPassword.setEnabled(True)
            self.hasPassword.setChecked(self._orig_has_password)

    def show_error(self, message):
        self.error_message.setText(message)
        self.error_box.show()

    # Result -----------------------------------------------------------------------

    def info(self):
        driver = self.driver()
        if driver.file_based:
            path = os.path.abspath(os.path.expanduser(self.dbPath.text().strip()))
            return dbx.ConnectionInfo(db_type=driver.display_name, dbPath=path)
        return dbx.ConnectionInfo(
            db_type=driver.display_name, hostname=self.hostname.text().strip(), port=self.port.text().strip(),
            username=self.username.text().strip(), socket=self.socket.text().strip(),
            hasPassword=self.hasPassword.isChecked(), showPassword=self.showPassword.isChecked(),
            password=self.password.text() if self.hasPassword.isChecked() else "")

    def test(self, info):
        """testConnection: None when fine, else the question's text."""
        try:
            if info.file_based and not os.path.exists(info.dbPath):
                return EMPTY
            database = info.database()
            parts = database.list_databases() if database.has_databases else database.list_tables()
        except Exception as exc:  # whatever the driver raises
            return CONNECT_ERROR.format(exc)
        return None if parts else EMPTY

    def accept(self):
        from qtedit import dialogs
        info = self.info()
        if self.modify and not self._settings_changed(info):
            self.result_info = info
            self.result_password = info.password
            return super().accept()
        existing = dbx.connection(self.prefs, info.uri)
        if existing is not None and (not self.modify or info.uri != self.original.uri):
            self.show_error(f"There is a connection to {info.display_name} already.")
            return None
        problem = self.test(info)
        if problem is not None:
            message = problem.rstrip(".") + ". " + ANYWAY
            if dialogs.yes_no(self.prefs, message, parent=self) != "Yes":
                return None
        self.result_info = info
        self.result_password = info.password
        return super().accept()

    def _settings_changed(self, info):
        old = self.original
        if old is None or old.db_type != info.db_type:
            return True
        if info.file_based:
            return info.dbPath != old.dbPath
        return (info.hostname, info.port, info.username, info.socket, info.hasPassword,
                info.password) != (old.hostname, old.port, old.username, old.socket, old.hasPassword,
                                   dbx.load_password(old) if old.hasPassword else "")


def edit_connection(prefs, info=None, parent=None):
    """The dialog; saves and returns the new URI, or None."""
    dialog = ConnectionDialog(prefs, info, parent)
    try:
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.result_info is None:
            return None
        return dbx.save_connection(prefs, dialog.result_info, old_uri=info.uri if info is not None else None,
                                   password=dialog.result_password)
    finally:
        dialog.deleteLater()


# Rows -----------------------------------------------------------------------------


class RowDialog(QDialog):
    """editRow.xul: a field per column; cells are dicts with name, type,
    nullable, is_primary_key, is_blob and value (text)."""

    def __init__(self, table_name, cells, editing, parent=None):
        super().__init__(parent)
        self.cells = cells
        self.editing = editing
        self.setWindowTitle(("Editing Table {}" if editing else "Adding Row to Table {}").format(table_name))
        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        holder = QWidget()
        grid = QGridLayout(holder)
        self.fields = []
        for row, cell in enumerate(cells):
            label = QLabel(f"{cell['name']} ({cell['type']}):")
            grid.addWidget(label, row, 0, Qt.AlignmentFlag.AlignTop)
            value = cell.get("value") or ""
            if backends.type_is_string(cell["type"]) and cell["type"]:
                field = QPlainTextEdit(value)
                lines = min(max(value.count("\n") + 1, 1), 4)
                field.setFixedHeight(field.fontMetrics().lineSpacing() * (lines + 1) + 10)
            else:
                field = QLineEdit(value)
            field.setObjectName(cell["name"])
            if (editing and cell.get("is_primary_key")) or cell.get("is_blob"):
                field.setEnabled(False)
            grid.addWidget(field, row, 1)
            self.fields.append(field)
        grid.setColumnStretch(1, 4)
        scroll.setWidget(holder)
        layout.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(520, min(120 + 40 * len(cells), 640))

    def values(self):
        result = []
        for field in self.fields:
            result.append(field.toPlainText() if isinstance(field, QPlainTextEdit) else field.text())
        return result


def typed_value(cell, text):
    """A typed-in text as the value for its column: empty means NULL for
    a nullable column, numbers for numeric columns."""
    if text == "" and cell.get("nullable"):
        return None
    if backends.type_is_integer(cell["type"]):
        try:
            return int(text)
        except ValueError:
            return text
    if backends.type_is_real(cell["type"]):
        try:
            return float(text)
        except ValueError:
            return text
    return text


# Index and trigger windows ----------------------------------------------------


class LeafWindow(QMainWindow):
    """indexDisplay.xul / triggerDisplay.xul."""

    def __init__(self, kind, name, table, sql, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Database Explorer")
        central = QWidget()
        layout = QVBoxLayout(central)
        grid = QGridLayout()
        self.name_edit = QLineEdit(name)
        self.name_edit.setReadOnly(True)
        self.table_edit = QLineEdit(table)
        self.table_edit.setReadOnly(True)
        grid.addWidget(QLabel("Index name" if kind == "index" else "Trigger name"), 0, 0)
        grid.addWidget(self.name_edit, 0, 1)
        grid.addWidget(QLabel("Table name"), 1, 0)
        grid.addWidget(self.table_edit, 1, 1)
        layout.addLayout(grid)
        if kind == "trigger":
            layout.addWidget(QLabel("SQL:"))
        self.sql = QPlainTextEdit(sql)
        self.sql.setReadOnly(True)
        self.sql.setObjectName("dbx-indexDisplay" if kind == "index" else "dbx-triggerDisplay")
        layout.addWidget(self.sql, 1)
        self.setCentralWidget(central)
        self.resize(560, 300)
