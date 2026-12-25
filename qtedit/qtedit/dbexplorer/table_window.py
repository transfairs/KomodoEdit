"""A table's window (tableDisplay.xul): Full Table (its rows, read a page
at a time, sorted by a clicked column, added, edited, copied and
deleted), Query (any SQL against the database) and Schema (the columns).

Komodo bugs not copied:
- the Query tab added "FROM <table>" to every SELECT, also ones with a
  FROM of their own (its table pattern was built before the table name
  was known); only a SELECT without FROM gets the table;
- Delete Selected Rows used the ranges of a multiple selection only, so
  a single selected row couldn't be deleted from the menu.
"""

import os

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMenu, QPlainTextEdit, QPushButton, QSplitter, QTableView, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget,
)

from qtedit import dbexplorer as dbx
from qtedit.dbexplorer import backends

PAGE = 200  # rows read at a time (the row cache's block)
EOL = "\r\n" if os.name == "nt" else "\n"
FULL, QUERY, SCHEMA = 0, 1, 2


class TableModel(QAbstractTableModel):
    """koDBXTableDumpTreeView with its sparse row cache."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.names = []
        self.info = []
        self.count = 0
        self._pages = {}
        self.converters = {}  # column name -> converter name
        self.sort_column = None
        self.sort_direction = 0
        self.error = None

    def reload(self):
        self.beginResetModel()
        db, table, database = self.window.db, self.window.table, self.window.database
        self._pages = {}
        self.error = None
        try:
            self.info = db.columns(table, database, refresh=True)
            self.names = [c.name for c in self.info]
            self.count = db.row_count(table, database)
        except Exception as exc:  # the driver's errors
            self.error = str(exc)
            self.names = [f"Error: {exc}"]
            self.info = []
            self.count = 0
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.count

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.names)

    def _page(self, number):
        page = self._pages.get(number)
        if page is None:
            db, table, database = self.window.db, self.window.table, self.window.database
            try:
                page = db.rows(table, number * PAGE, PAGE, self.sort_column, self.sort_direction, database)
            except Exception as exc:
                page = [[f"Error: {exc}"] + [""] * (len(self.names) - 1)]
            self._pages[number] = page
        return page

    def raw(self, row):
        page = self._page(row // PAGE)
        index = row % PAGE
        return page[index] if index < len(page) else [None] * len(self.names)

    def text(self, row, column):
        values = self.raw(row)
        if column >= len(values):
            return ""
        type_name = self.info[column].type if column < len(self.info) else ""
        text = backends.display_value(values[column], type_name)
        name = self.names[column]
        converter = dbx.converter(self.converters.get(name)) if name in self.converters else None
        return converter.convert(text) if converter is not None and text != "" else text

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return self.text(index.row(), index.column())
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self.names):
                name = self.names[section]
                if name == self.sort_column and self.sort_direction:
                    return f"{name} {'\u25b2' if self.sort_direction > 0 else '\u25bc'}"
                return name
        if orientation == Qt.Orientation.Vertical and role == Qt.ItemDataRole.DisplayRole:
            return str(section + 1)
        return None

    def cycle_sort(self, column):
        """updateSortIndicators: ascending, descending, unsorted."""
        name = self.names[column]
        if name != self.sort_column:
            self.sort_column, self.sort_direction = name, 1
        elif self.sort_direction == 1:
            self.sort_direction = -1
        elif self.sort_direction == -1:
            self.sort_direction = 0
        else:
            self.sort_direction = 1
        self.beginResetModel()
        self._pages = {}
        self.endResetModel()


class QueryModel(QAbstractTableModel):
    """koDBXTableQueryTreeView."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.names = []
        self.rows = []

    def set_result(self, names, rows):
        self.beginResetModel()
        self.names = list(names)
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.names)

    def text(self, row, column):
        values = self.rows[row]
        return backends.display_value(values[column]) if column < len(values) else ""

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return self.text(index.row(), index.column())
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self.names[section] if section < len(self.names) else None
        return str(section + 1)


def _rows_text(model, rows, columns):
    """copyRowContents / copySelectedRows: tab-separated rows."""
    return EOL.join("\t".join(model.text(r, c) for c in columns) for r in rows)


def selected_rows(view):
    return sorted({index.row() for index in view.selectionModel().selectedIndexes()} |
                  {index.row() for index in view.selectionModel().selectedRows()})


class TableWindow(QMainWindow):

    def __init__(self, info, table, database=None, prefs=None, parent=None):
        super().__init__(parent)
        from qtedit.prefs import get_global_prefs
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.prefs = prefs if prefs is not None else get_global_prefs()
        self.info = info
        self.table = table
        self.database = database
        self.db = info.database()
        self.window_id = f"{info.uri}/{database + '/' if database else ''}{table}"
        settings = dbx.window_prefs(self.prefs, self.window_id)
        where = info.dbPath if info.file_based else info.display_name.split(":", 1)[1]
        self.setWindowTitle(f"{info.db_type}://{where}/{(database + '/') if database else ''}{table} "
                            f"- Database Explorer")
        central = QWidget()
        layout = QVBoxLayout(central)
        grid = QGridLayout()
        self.type_edit = self._readonly(info.db_type, "dbx-dbtype-textbox")
        self.connection_edit = self._readonly(info.dbPath if info.file_based else info.display_name,
                                              "dbx-connection-info-textbox")
        self.table_edit = self._readonly(f"{database}.{table}" if database else table, "dbx-current-table")
        grid.addWidget(QLabel("Database Type:"), 0, 0)
        grid.addWidget(self.type_edit, 0, 1)
        grid.addWidget(QLabel("Database File:" if info.file_based else "Connection:"), 1, 0)
        grid.addWidget(self.connection_edit, 1, 1)
        grid.addWidget(QLabel("Table:"), 2, 0)
        grid.addWidget(self.table_edit, 2, 1)
        layout.addLayout(grid)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("dbxtd-tabbox")
        self.tabs.addTab(self._build_full(settings), "Full Table")
        self.tabs.addTab(self._build_query(), "Query")
        self.tabs.addTab(self._build_schema(), "Schema")
        self.tabs.currentChanged.connect(self._tab_selected)
        layout.addWidget(self.tabs, 1)
        self.setCentralWidget(central)
        self.model.converters = dict(settings.get("column-converters") or {})
        self.refresh()
        for name in settings.get("hidden-columns") or []:
            if name in self.model.names:
                self.full_view.setColumnHidden(self.model.names.index(name), True)
        self.resize(820, 560)

    @staticmethod
    def _readonly(text, name):
        edit = QLineEdit(text)
        edit.setReadOnly(True)
        edit.setObjectName(name)
        return edit

    # Building -----------------------------------------------------------------

    def _table_view(self, model, name):
        view = QTableView()
        view.setObjectName(name)
        view.setModel(model)
        view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        view.customContextMenuRequested.connect(lambda pos, v=view: self._context_menu(v, pos))
        view.verticalHeader().setDefaultSectionSize(view.fontMetrics().height() + 6)
        view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        view.horizontalHeader().setStretchLastSection(True)
        view.setWordWrap(False)
        return view

    def _build_full(self, settings):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.model = TableModel(self)
        self.full_view = self._table_view(self.model, "dbx-tableDisplay-dataTree")
        header = self.full_view.horizontalHeader()
        header.setSectionsClickable(True)
        header.sectionClicked.connect(self._sort_clicked)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._column_menu)
        self.full_view.doubleClicked.connect(lambda index: self.edit_row(index.row()))
        layout.addWidget(self.full_view, 1)
        row = QHBoxLayout()
        self.row_count_label = QLabel()
        self.row_count_label.setObjectName("dbx-tableDisplay-rowCountInfo")
        row.addWidget(self.row_count_label)
        row.addStretch(1)
        refresh = QPushButton("Refresh")
        refresh.setToolTip("Refresh contents of the database.")
        refresh.clicked.connect(self.refresh)
        row.addWidget(refresh)
        add = QPushButton("Add New Row...")
        add.setToolTip("Define a new row of values.")
        add.clicked.connect(self.add_row)
        row.addWidget(add)
        self.allow_deletions = QCheckBox("Allow Row Deletions")
        self.allow_deletions.setToolTip(
            "Since row deletions can happen with a slip of the mouse on a right-click, leaving this box "
            "unchecked is a good safety precaution.")
        self.allow_deletions.setChecked(bool(settings.get("allow-row-deletion", False)))
        self.allow_deletions.toggled.connect(lambda _on: self._save_settings())
        row.addWidget(self.allow_deletions)
        layout.addLayout(row)
        return page

    def _build_query(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        splitter = QSplitter(Qt.Orientation.Vertical)
        top = QWidget()
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel("&Query")
        top_layout.addWidget(label)
        self.query_text = QPlainTextEdit()
        self.query_text.setObjectName("panelQueryText")
        label.setBuddy(self.query_text)
        top_layout.addWidget(self.query_text, 1)
        run_row = QHBoxLayout()
        run_row.addStretch(1)
        run = QPushButton("Run")
        run.setObjectName("panelQuerySearch")
        run.clicked.connect(self.run_query)
        run_row.addWidget(run)
        top_layout.addLayout(run_row)
        splitter.addWidget(top)
        self.query_model = QueryModel(self)
        self.query_view = self._table_view(self.query_model, "dbx-tableDisplay-queryDataTree")
        splitter.addWidget(self.query_view)
        splitter.setSizes([140, 300])
        layout.addWidget(splitter, 1)
        row = QHBoxLayout()
        self.query_count_label = QLabel()
        self.query_count_label.setObjectName("dbx-tableDisplay-tab2-rowCountInfo")
        row.addWidget(self.query_count_label)
        row.addStretch(1)
        refresh = QPushButton("Refresh")
        refresh.setToolTip("Refresh contents of the database.")
        refresh.clicked.connect(self.refresh_query)
        row.addWidget(refresh)
        layout.addLayout(row)
        QShortcut(QKeySequence("Ctrl+Return"), self.query_text, self.run_query)
        self._last_query = None
        return page

    def _build_schema(self):
        self.schema_table = QTableWidget(0, len(backends.SCHEMA_COLUMNS))
        self.schema_table.setObjectName("dbx-tableSchema-dataTree")
        self.schema_table.setHorizontalHeaderLabels(backends.SCHEMA_COLUMNS)
        self.schema_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.schema_table.verticalHeader().hide()
        self.schema_table.horizontalHeader().setStretchLastSection(True)
        return self.schema_table

    # Full table ------------------------------------------------------------------

    def refresh(self):
        """refreshTable / _repaintCurrentView."""
        self.model.reload()
        count = self.model.count
        self.row_count_label.setText(f"{count} row" if count == 1 else f"{count} rows")
        self.schema_table.setRowCount(len(self.model.info))
        for row, column in enumerate(self.model.info):
            for index, text in enumerate(column.schema_row()):
                self.schema_table.setItem(row, index, QTableWidgetItem(text))

    def _sort_clicked(self, column):
        if self.model.error is None and column < len(self.model.names):
            self.model.cycle_sort(column)

    def _column_menu(self, pos):
        """initDataTreeColumnPopupMenu, and the column picker."""
        header = self.full_view.horizontalHeader()
        column = header.logicalIndexAt(pos)
        menu = QMenu(self)
        if 0 <= column < len(self.model.info):
            info = self.model.info[column]
            name = info.name
            kinds = []
            if backends.type_is_integer(info.type):
                kinds.append("integer")
            if backends.type_is_real(info.type):
                kinds.append("float")
            current = self.model.converters.get(name)
            applicable = [c for c in dbx.CONVERTERS if c.supported_type in kinds]
            for conv in applicable:
                action = menu.addAction(f"View {name} {conv.label}")
                action.setCheckable(True)
                action.setChecked(current == conv.name)
                action.triggered.connect(lambda _c=False, n=name, c=conv.name: self.set_converter(n, c))
            if applicable:
                action = menu.addAction("No conversion")
                action.setCheckable(True)
                action.setChecked(not current)
                action.triggered.connect(lambda _c=False, n=name: self.set_converter(n, None))
            else:
                action = menu.addAction("Nothing applicable")
                action.setEnabled(False)
            menu.addSeparator()
        for index, name in enumerate(self.model.names):
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(not self.full_view.isColumnHidden(index))
            action.toggled.connect(lambda on, i=index: self.set_column_hidden(i, not on))
        menu.exec(header.mapToGlobal(pos))

    def set_converter(self, name, converter_name):
        if converter_name:
            self.model.converters[name] = converter_name
        else:
            self.model.converters.pop(name, None)
        self.model.layoutChanged.emit()
        self._save_settings()

    def set_column_hidden(self, column, hidden):
        visible = [i for i in range(len(self.model.names)) if not self.full_view.isColumnHidden(i)]
        if hidden and visible == [column]:
            return  # keep one
        self.full_view.setColumnHidden(column, hidden)
        self._save_settings()

    def _save_settings(self):
        hidden = [n for i, n in enumerate(self.model.names) if self.full_view.isColumnHidden(i)]
        dbx.save_window_prefs(self.prefs, self.window_id, {
            "allow-row-deletion": self.allow_deletions.isChecked(),
            "hidden-columns": hidden,
            "column-converters": dict(self.model.converters),
        })

    # Rows -------------------------------------------------------------------------

    def _cells(self, values=None, clear_keys=False):
        cells = []
        for index, column in enumerate(self.model.info):
            value = values[index] if values is not None and index < len(values) else None
            is_blob = backends.type_is_blob(column.type)
            text = "" if value is None else (backends.display_value(value) if is_blob else str(value))
            if clear_keys and column.is_primary_key:
                text = ""
            cells.append({"name": column.name, "type": column.type, "nullable": column.nullable,
                          "is_primary_key": column.is_primary_key, "is_blob": is_blob, "value": text,
                          "raw": value})
        return cells

    def _key_values(self, row):
        keys = self.db.key_columns(self.table, self.database)
        raw = self.model.raw(row)
        names = self.model.names
        return keys, [raw[names.index(k)] for k in keys]

    def _confirm(self, prompt, sql, title):
        from qtedit import dialogs
        return dialogs.yes_no_cancel(self.prefs, prompt, "No", text=sql, title=title, parent=self) == "Yes"

    def add_row(self, values=None):
        """addRow / addNewRowBasedOnSelectedRow (values: the row copied)."""
        from qtedit.dbexplorer.dialogs import RowDialog, typed_value
        cells = self._cells(values, clear_keys=values is not None)
        dialog = RowDialog(self.table, cells, editing=False, parent=self)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
            texts = dialog.values()
        finally:
            dialog.deleteLater()
        names, new_values = [], []
        for cell, text in zip(cells, texts):
            if cell["is_blob"]:
                if values is not None and cell["raw"] is not None:
                    names.append(cell["name"])
                    new_values.append(cell["raw"])
                continue
            if text == "" and (cell["is_primary_key"] or cell["nullable"]):
                continue  # the database's default (an autoincrement key)
            names.append(cell["name"])
            new_values.append(typed_value(cell, text))
        sql = self.db.statement_text("insert", self.table, names, new_values, database=self.database)
        if not self._confirm("Add to the table with the following SQL statement?", sql, "Add Row Confirmation"):
            return False
        return self._run_change(lambda: self.db.insert_row(self.table, names, new_values, self.database),
                                "Adding the row failed")

    def edit_row(self, row):
        """editSelectedRow."""
        from qtedit import dialogs
        from qtedit.dbexplorer.dialogs import RowDialog, typed_value
        if self.model.error is not None or row < 0:
            return False
        keys, key_values = self._key_values(row)
        if not keys:
            dialogs.alert(self.prefs, "Sorry, this table has no keys, and can't be modified.", parent=self)
            return False
        raw = self.db.raw_row(self.table, keys, key_values, self.database)
        if raw is None:
            return False
        cells = self._cells(raw)
        dialog = RowDialog(self.table, cells, editing=True, parent=self)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
            texts = dialog.values()
        finally:
            dialog.deleteLater()
        names, new_values = [], []
        for cell, text in zip(cells, texts):
            if cell["is_blob"] or cell["is_primary_key"] or text == cell["value"]:
                continue
            names.append(cell["name"])
            new_values.append(typed_value(cell, text))
        if not names:
            return False
        sql = self.db.statement_text("update", self.table, names, new_values, keys, key_values, self.database)
        if not self._confirm("Update with the following SQL statement?", sql, "Update Confirmation"):
            return False
        return self._run_change(
            lambda: self.db.update_row(self.table, names, new_values, keys, key_values, self.database),
            "Updating the row failed")

    def _run_change(self, change, failure):
        from qtedit import dialogs
        try:
            change()
        except Exception as exc:  # the database refused
            dialogs.alert(self.prefs, failure, text=str(exc), title="Database Explorer", parent=self)
            return False
        self.refresh()
        return True

    def delete_rows(self, rows):
        """deleteSelectedRows."""
        from qtedit import dialogs
        if not rows or not self.allow_deletions.isChecked():
            return False
        if self.prefs.get(dbx.CONFIRM_DELETIONS_PREF, True):
            prompt = ("Are you sure you want to delete this row?" if len(rows) == 1
                      else f"Are you sure you want to delete these {len(rows)} rows?")
            if dialogs.yes_no(self.prefs, prompt, "No", text="Deleting data can't be undone",
                              title="Last chance before deletion", parent=self) != "Yes":
                return False
        keys = self.db.key_columns(self.table, self.database)
        error = ""
        if not keys:
            error = "No attributes are keys, can't delete"
        else:
            targets = [self._key_values(row)[1] for row in rows]
            for key_values in targets:
                try:
                    if not self.db.delete_row(self.table, keys, key_values, self.database) and not error:
                        error = (f"Failed to delete keys:{', '.join(keys)}, "
                                 f"values:{', '.join(str(v) for v in key_values)}")
                except Exception as exc:
                    error = error or str(exc)
        if error:
            dialogs.alert(self.prefs, "Error trying to delete row(s) " + ", ".join(str(r + 1) for r in rows),
                          text=error, title="Row deletion failed", parent=self)
        self.refresh()
        return not error

    def _context_menu(self, view, pos):
        """initContextMenu."""
        is_query = view is self.query_view
        model = view.model()
        index = view.indexAt(pos)
        rows = selected_rows(view)
        columns = [c for c in range(model.columnCount()) if not view.isColumnHidden(c)]
        menu = QMenu(self)
        copy_cell = menu.addAction("&Copy Cell")
        copy_cell.setEnabled(index.isValid())
        copy_cell.triggered.connect(lambda: QGuiApplication.clipboard().setText(
            model.text(index.row(), index.column())))
        copy_row = menu.addAction("Copy &Row")
        copy_row.setEnabled(index.isValid())
        copy_row.triggered.connect(lambda: QGuiApplication.clipboard().setText(
            _rows_text(model, [index.row()], columns)))
        copy_rows = menu.addAction("Copy &Selected Rows")
        copy_rows.setEnabled(bool(rows))
        copy_rows.triggered.connect(lambda: QGuiApplication.clipboard().setText(_rows_text(model, rows, columns)))
        menu.addSeparator()
        single = len(rows) == 1 and not is_query and self.model.error is None
        edit = menu.addAction("Edit This Row")
        edit.setEnabled(single)
        edit.triggered.connect(lambda: self.edit_row(rows[0]))
        copy_add = menu.addAction("Copy and add as new row")
        copy_add.setEnabled(single)
        copy_add.triggered.connect(lambda: self._copy_and_add(rows[0]))
        menu.addSeparator()
        delete = menu.addAction("Delete Selected Rows")
        delete.setEnabled(bool(rows) and not is_query and self.allow_deletions.isChecked())
        delete.triggered.connect(lambda: self.delete_rows(rows))
        select_all = menu.addAction("Select All")
        select_all.triggered.connect(view.selectAll)
        menu.exec(view.viewport().mapToGlobal(pos))
        return menu

    def _copy_and_add(self, row):
        keys, key_values = self._key_values(row)
        raw = self.db.raw_row(self.table, keys, key_values, self.database) if keys else self.model.raw(row)
        return self.add_row(raw if raw is not None else self.model.raw(row))

    # Query ---------------------------------------------------------------------

    def query_sql(self, text):
        """runCustomAction's FROM: a SELECT without one queries this table."""
        import re
        query = text.strip().rstrip(";")
        if re.match(r"(?is)^\s*select\b", query) and not re.search(r"(?is)\bfrom\b", query):
            table = self.db.qualified(self.table, self.database)
            match = re.match(r"(?is)^(.+?\s+)(where\s+.+)$", query)
            if match:
                return f"{match.group(1)}FROM {table} {match.group(2)}"
            return f"{query} FROM {table}"
        return query

    def run_query(self, text=None):
        from qtedit import dialogs
        query = self.query_sql(self.query_text.toPlainText() if text is None else text)
        if not query:
            return None
        try:
            names, result = self.db.run_query(query, self.database)
        except Exception as exc:  # the driver's error
            dialogs.alert(self.prefs, f"Problems running custom action: {exc}", parent=self)
            return None
        self._last_query = query
        if names is None:
            self.query_count_label.setText(f"{result} rows changed" if result != 1 else "1 row changed")
            self.refresh()
            return result
        self.query_model.set_result(names, result)
        count = len(result)
        self.query_count_label.setText(f"{count} row" if count == 1 else f"{count} rows")
        return result

    def refresh_query(self):
        if self._last_query and self.query_model.names:
            self.run_query(self._last_query)

    def _tab_selected(self, index):
        if index == FULL:
            self.full_view.viewport().update()

    def closeEvent(self, event):
        self._save_settings()
        super().closeEvent(event)


_windows = []


def open_table(info, table, database=None, prefs=None):
    """displayLeaf for a table: its window (an open one comes forward)."""
    window_id = f"{info.uri}/{database + '/' if database else ''}{table}"
    for window in _windows:
        if getattr(window, "window_id", None) == window_id:
            window.show()
            window.raise_()
            window.activateWindow()
            return window
    window = TableWindow(info, table, database, prefs)
    _windows.append(window)
    window.destroyed.connect(lambda *_a, w=window: _windows.remove(w) if w in _windows else None)
    window.show()
    return window


def open_leaf(kind, info, name, database=None):
    """displayLeaf for an index or trigger."""
    from qtedit.dbexplorer.dialogs import LeafWindow
    db = info.database()
    table, sql = db.index_info(name, database) if kind == "index" else db.trigger_info(name, database)
    window = LeafWindow(kind, name, table, sql)
    _windows.append(window)
    window.destroyed.connect(lambda *_a, w=window: _windows.remove(w) if w in _windows else None)
    window.show()
    return window


def windows():
    return list(_windows)


def close_all():
    for window in list(_windows):
        window.close()
