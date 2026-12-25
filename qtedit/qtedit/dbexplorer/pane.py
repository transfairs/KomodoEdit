"""The left pane's "Databases" widget (pane.xul with dbexplorer.js and
koDatabaseExplorerTreeView): the connections, opened down to databases,
tables, indexes, triggers and columns, each level read in a thread.

Komodo bugs not copied:
- an SQLite connection showed as "SQLite3//path" (its URI cut), and an
  SQLite file opened twice was refused with an alert as "should already
  be loaded"; the existing connection is selected;
- a refreshed connection lost which of its nodes were open.
"""

import os
import threading

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from qtedit import dbexplorer as dbx

IMAGES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "images")
ICONS = {"connection": "database_connect.png", "database": "database.png", "table": "database_table.png",
         "index": "table_gear.png", "trigger": "table_lightning.png", "column": "text_columns.png",
         "error": "exclamation.png", "busy": "hourglass.png"}
ROLE_KIND = Qt.ItemDataRole.UserRole + 1
ROLE_URI = Qt.ItemDataRole.UserRole + 2
ROLE_NAME = Qt.ItemDataRole.UserRole + 3
ROLE_CONNECTION = Qt.ItemDataRole.UserRole + 4
ROLE_DATABASE = Qt.ItemDataRole.UserRole + 5
ROLE_TABLE = Qt.ItemDataRole.UserRole + 6
PLACEHOLDER = "<no tables yet>"
CONTAINERS = ("connection", "database", "table")


def icon(kind):
    return QIcon(os.path.join(IMAGES, ICONS[kind]))


def children_of(info, kind, database=None, table=None):
    """getChildren: [(name, kind)] under a node."""
    db = info.database()
    if kind == "connection" and db.has_databases:
        return [(name, "database") for name in db.list_databases()]
    if kind in ("connection", "database"):
        return ([(n, "table") for n in db.list_tables(database)] + [(n, "index") for n in db.list_indexes(database)]
                + [(n, "trigger") for n in db.list_triggers(database)])
    if kind == "table":
        return [(c.name, "column") for c in db.columns(table, database, refresh=True)]
    return []


class _Loader(QObject):
    loaded = Signal(int, object, object)  # request id, children, error

    def start(self, request, function):
        def run():
            try:
                result = function()
            except Exception as exc:  # the driver's errors
                self.loaded.emit(request, None, str(exc))
            else:
                self.loaded.emit(request, result, None)
        thread = threading.Thread(target=run, name="DBX TreeView", daemon=True)
        thread.start()
        return thread


class DatabasesPane(QWidget):
    """ko.dbexplorer.viewManager."""

    def __init__(self, prefs, main_window=None, parent=None):
        super().__init__(parent)
        self.prefs = prefs
        self.main_window = main_window
        self._requests = {}  # request id -> item
        self._threads = []
        self._next_request = 1
        self._restoring = set()
        self._loader = _Loader(self)
        self._loader.loaded.connect(self._loaded)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(4, 2, 2, 2)
        self.label = QLabel(dbx.LABEL)
        self.label.setObjectName("dbexplorer-label")
        bar.addWidget(self.label, 1)
        self.add_button = QToolButton()
        self.add_button.setObjectName("dbx_button_addDatabase")
        self.add_button.setToolTip("Add a Database Connection")
        self.add_button.setAutoRaise(True)
        self.add_button.setIconSize(QSize(16, 16))
        from qtedit.toolbar import Button, icon_for
        glyph = icon_for(Button("dbx_button_addDatabase", None, "#dbx_button_addDatabase:before", "", ""))
        self.add_button.setIcon(glyph if not glyph.isNull() else QIcon(os.path.join(IMAGES, "database_add.png")))
        self.add_button.clicked.connect(self.add_database)
        bar.addWidget(self.add_button)
        layout.addLayout(bar)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(line)
        self.tree = QTreeWidget()
        self.tree.setObjectName("dbexplorer-tree")
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.itemExpanded.connect(self._expanded)
        self.tree.itemCollapsed.connect(lambda _item: self._save_state())
        self.tree.itemActivated.connect(self._activated)
        self.tree.currentItemChanged.connect(lambda *_a: self._save_state())
        layout.addWidget(self.tree, 1)
        self._restore()

    # Building ---------------------------------------------------------------------

    def _item(self, kind, name, uri, connection, database=None, table=None):
        item = QTreeWidgetItem([name])
        item.setIcon(0, icon(kind))
        item.setData(0, ROLE_KIND, kind)
        item.setData(0, ROLE_URI, uri)
        item.setData(0, ROLE_NAME, name)
        item.setData(0, ROLE_CONNECTION, connection)
        item.setData(0, ROLE_DATABASE, database)
        item.setData(0, ROLE_TABLE, table)
        if kind in CONTAINERS:
            item.addChild(QTreeWidgetItem([PLACEHOLDER]))
            item.loaded = False
        else:
            item.loaded = True
        return item

    def _connection_item(self, uri, info):
        item = self._item("connection", info.display_name, uri, uri)
        item.setToolTip(0, info.display_name)
        driver = info.driver
        if driver is None or not driver.is_enabled():
            reason = driver.disabled_reason if driver is not None else f"unknown type {info.db_type}"
            item.setToolTip(0, f"{info.display_name}: {reason}")
        return item

    def _restore(self):
        self._open = dbx.open_nodes(self.prefs)
        selected = dbx.selected_node(self.prefs)
        self.tree.clear()
        for uri, info in dbx.connections(self.prefs):
            item = self._connection_item(uri, info)
            self.tree.addTopLevelItem(item)
            if uri in self._open:
                self._restoring.add(uri)
                item.setExpanded(True)
            if uri == selected:
                self.tree.setCurrentItem(item)
        self._selected_to_restore = selected

    def items(self):
        """Every item, depth first (tests and state)."""
        result = []

        def walk(item):
            result.append(item)
            for i in range(item.childCount()):
                walk(item.child(i))
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))
        return [i for i in result if i.data(0, ROLE_KIND)]

    def find(self, uri):
        return next((i for i in self.items() if i.data(0, ROLE_URI) == uri), None)

    def info_of(self, item):
        return dbx.connection(self.prefs, item.data(0, ROLE_CONNECTION))

    # Loading ----------------------------------------------------------------------

    def _expanded(self, item):
        if not getattr(item, "loaded", True):
            self.load_children(item)
        self._save_state()

    def load_children(self, item):
        info = self.info_of(item)
        if info is None:
            return None
        item.loaded = True
        item.setIcon(0, icon("busy"))
        request = self._next_request
        self._next_request += 1
        self._requests[request] = item
        kind = item.data(0, ROLE_KIND)
        database = item.data(0, ROLE_DATABASE) if kind != "database" else item.data(0, ROLE_NAME)
        table = item.data(0, ROLE_NAME) if kind == "table" else None
        thread = self._loader.start(request, lambda: children_of(info, kind, database, table))
        self._threads = [t for t in self._threads if t.is_alive()] + [thread]
        return thread

    def wait(self, timeout=10.0):
        """Tests: until every load has finished and its children are in."""
        from PySide6.QtCore import QCoreApplication
        import time
        deadline = time.monotonic() + timeout
        while (self._requests or any(t.is_alive() for t in self._threads)) and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.005)
        QCoreApplication.processEvents()

    def _loaded(self, request, children, error):
        item = self._requests.pop(request, None)
        if item is None:
            return
        try:
            kind = item.data(0, ROLE_KIND)
        except RuntimeError:  # removed meanwhile
            return
        item.setIcon(0, icon(kind))
        item.takeChildren()
        uri = item.data(0, ROLE_URI)
        connection = item.data(0, ROLE_CONNECTION)
        database = item.data(0, ROLE_NAME) if kind == "database" else item.data(0, ROLE_DATABASE)
        table = item.data(0, ROLE_NAME) if kind == "table" else None
        if error is not None:
            child = self._item("error", f"Error: {error}", f"{uri}/error", connection, database)
            child.setToolTip(0, error)
            item.addChild(child)
        else:
            for name, child_kind in children:
                part = name if child_kind in ("database", "table", "column") else f"{child_kind}:{name}"
                child = self._item(child_kind, name, f"{uri}/{part}", connection,
                                   database if child_kind != "database" else None, table)
                item.addChild(child)
        for index in range(item.childCount()):
            child = item.child(index)
            child_uri = child.data(0, ROLE_URI)
            if child_uri in self._open and child.data(0, ROLE_KIND) in CONTAINERS:
                child.setExpanded(True)
            if child_uri == getattr(self, "_selected_to_restore", None):
                self.tree.setCurrentItem(child)

    def refresh_connection(self, item=None):
        """ko.dbexplorer.refreshConnection: read the node again, keeping
        what was open."""
        item = item or self.tree.currentItem()
        if item is None:
            return None
        while item.parent() is not None and item.data(0, ROLE_KIND) not in CONTAINERS:
            item = item.parent()
        self._open = self._open_uris()
        item.takeChildren()
        item.addChild(QTreeWidgetItem([PLACEHOLDER]))
        item.loaded = False
        if item.isExpanded():
            return self.load_children(item)
        item.setExpanded(True)
        return None

    # State ------------------------------------------------------------------------

    def _open_uris(self):
        return {i.data(0, ROLE_URI) for i in self.items() if i.isExpanded()}

    def _save_state(self):
        current = self.tree.currentItem()
        selected = current.data(0, ROLE_URI) if current is not None else ""
        opened = self._open_uris()
        # Nodes not loaded yet keep their saved state.
        loaded = {i.data(0, ROLE_URI) for i in self.items()}
        opened |= {u for u in getattr(self, "_open", set()) if u not in loaded}
        self._open = opened
        dbx.save_tree_state(self.prefs, opened, selected)

    # Commands ---------------------------------------------------------------------

    def add_database(self):
        """viewManager.addDatabase."""
        from qtedit.dbexplorer import dialogs
        uri = dialogs.edit_connection(self.prefs, parent=self.window())
        if uri is not None:
            self.add_connection(uri)
        return uri

    def add_connection(self, uri):
        info = dbx.connection(self.prefs, uri)
        if info is None:
            return None
        item = self.find(uri)
        if item is None:
            item = self._connection_item(uri, info)
            self.tree.addTopLevelItem(item)
        self.tree.setCurrentItem(item)
        return item

    def modify_connection(self, item):
        from qtedit.dbexplorer import dialogs
        info = self.info_of(item)
        if info is None:
            return None
        info.password = dbx.load_password(info) if info.hasPassword else ""
        uri = dialogs.edit_connection(self.prefs, info, parent=self.window())
        if uri is None:
            return None
        index = self.tree.indexOfTopLevelItem(item)
        self.tree.takeTopLevelItem(index)
        new = self._connection_item(uri, dbx.connection(self.prefs, uri))
        self.tree.insertTopLevelItem(index, new)
        self.tree.setCurrentItem(new)
        return new

    def remove_connection(self, item):
        uri = item.data(0, ROLE_URI)
        dbx.remove_connection(self.prefs, uri)
        self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(item))
        self._save_state()

    def add_sqlite_file(self, path):
        """addSqliteDatabaseFromURI: True when the file went into the pane."""
        info = dbx.sqlite_connection_for(path)
        if info is None:
            return False
        uri = info.uri
        if dbx.connection(self.prefs, uri) is None:
            dbx.save_connection(self.prefs, info)
        item = self.add_connection(uri)
        if item is not None and not item.isExpanded():
            item.setExpanded(True)
        if self.main_window is not None and hasattr(self.main_window, "show_dbexplorer"):
            self.main_window.show_dbexplorer()
        return True

    def _activated(self, item, _column=0):
        """onDblClick / Return: containers open or close, tables, indexes
        and triggers show."""
        kind = item.data(0, ROLE_KIND)
        if kind in ("table", "index", "trigger"):
            return self.display_leaf(item)
        if kind in CONTAINERS:
            item.setExpanded(not item.isExpanded())
        return None

    def display_leaf(self, item):
        from qtedit import dialogs
        from qtedit.dbexplorer import table_window
        info = self.info_of(item)
        kind = item.data(0, ROLE_KIND)
        try:
            if kind == "table":
                return table_window.open_table(info, item.data(0, ROLE_NAME), item.data(0, ROLE_DATABASE),
                                               self.prefs)
            return table_window.open_leaf(kind, info, item.data(0, ROLE_NAME), item.data(0, ROLE_DATABASE))
        except Exception as exc:  # the database can't be reached
            dialogs.alert(self.prefs, f"Can't show {kind} {item.data(0, ROLE_NAME)}", text=str(exc),
                          title="Database Explorer", parent=self.window())
            return None

    def context_menu(self, item):
        """initContextMenu: the menu for an item."""
        menu = QMenu(self)
        kind = item.data(0, ROLE_KIND) if item is not None else None
        if kind == "connection":
            for label, slot in (("&Refresh", self.refresh_connection), ("&Modify", self.modify_connection),
                                ("R&emove", self.remove_connection)):
                action = menu.addAction(label)
                action.triggered.connect(lambda _c=False, s=slot, i=item: s(i))
        elif kind in ("table", "index", "trigger"):
            name = item.data(0, ROLE_NAME)
            action = menu.addAction(f"view {kind} {name}")
            action.triggered.connect(lambda _c=False, i=item: self.display_leaf(i))
            if kind == "table":
                refresh = menu.addAction("&Refresh")
                refresh.triggered.connect(lambda _c=False, i=item: self.refresh_connection(i))
        elif kind == "database":
            refresh = menu.addAction("&Refresh")
            refresh.triggered.connect(lambda _c=False, i=item: self.refresh_connection(i))
        else:
            action = menu.addAction("no menu items yet")
            action.setEnabled(False)
        return menu

    def _context_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is not None:
            self.tree.setCurrentItem(item)
        self.context_menu(item).exec(self.tree.viewport().mapToGlobal(pos))
