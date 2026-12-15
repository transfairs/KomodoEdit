"""The Syntax Checking Status pane: a port of the klint module
(src/modules/klint: klintPane.xul, klintPane.js, klintTreeview.js).

The current view's lint results as Line Number / Type / Description,
sorted by a column (click a header: again for the other direction),
filtered by type (Errors, Warnings, Show All, Hide All) and by a text in
the description. Filter and sort are the view's own (__klintInfo__).
Double-click goes to the result. The refresh button lints again.

As in klint, the type filter is a bit mask over the severities, so
results of severity Info (0) never show. Not ported: the "disable
syntax checking by file pattern" button, whose lintFilters pref klint
never applied.
"""
import functools
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from qtedit import icons
from qtedit.lint import SEV_ERROR, SEV_INFO, SEV_WARNING

INFO, WARNING, ERROR = SEV_INFO, SEV_WARNING, SEV_ERROR
ALL = INFO | ERROR | WARNING
NONE = -1
FILTERS = [("Errors", ERROR), ("Warnings", WARNING), ("Show All", ALL), ("Hide All", NONE)]
MESSAGES = {INFO: "Info", ERROR: "Error", WARNING: "Warning"}
COUNT_LABEL = "{} Error(s), {} Warning(s)"
COLUMNS = ("klint-linenum", "klint-messageType", "klint-message")
_ICON_DIR = os.path.join(os.path.dirname(__file__), "skin", "komodo12", "klint")
_ICON_FILES = {INFO: "icon_check_info.png", ERROR: "icon_check_error.png", WARNING: "icon_check_warning.png"}


def _sorter(column, direction):
    """KlintInfo._sortInfo: `direction` (1 or -1) reverses the column's
    order, not its ties."""
    def by_line(a, b):
        return direction * (a.line_start - b.line_start)

    def by_type(a, b):
        if a.severity == b.severity:
            return a.line_start - b.line_start
        return direction * (a.severity - b.severity)

    def by_message(a, b):
        da, db = a.description.lower(), b.description.lower()
        if da == db:
            if a.line_start == b.line_start:
                return a.severity - b.severity
            return a.line_start - b.line_start
        return direction * (-1 if da < db else 1)
    return {"klint-messageType": by_type, "klint-message": by_message}.get(column, by_line)


class KlintInfo:
    """A view's filter and sort."""

    def __init__(self):
        self.filter_type = ALL
        self.filter_pattern = ""
        self.sort_column = "klint-linenum"
        self.ascending = {column: True for column in COLUMNS}

    def change_sort_column(self, column):
        if column == self.sort_column:
            self.ascending[column] = not self.ascending[column]
        else:
            self.sort_column = column

    def is_visible(self, result):
        if not result.severity & self.filter_type:
            return False
        return not self.filter_pattern or self.filter_pattern.lower() in result.description.lower()

    def visible(self, results):
        if self.filter_type == NONE:
            return []
        items = [r for r in results if self.is_visible(r)]
        direction = 1 if self.ascending[self.sort_column] else -1
        items.sort(key=functools.cmp_to_key(_sorter(self.sort_column, direction)))
        return items


def info_for(editor):
    info = getattr(editor, "_klint_info", None)
    if info is None:
        info = editor._klint_info = KlintInfo()
    return info


class KlintPane(QWidget):
    def __init__(self, relint=None, parent=None):
        super().__init__(parent)
        self._relint = relint
        self._editor = None
        self._items = []
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["Line Number", "Type", "Description"])
        self.tree.header().setSectionsClickable(True)
        self.tree.header().setSortIndicatorShown(True)
        self.tree.header().sectionClicked.connect(self._sort)
        self.tree.header().setStretchLastSection(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.tree.itemDoubleClicked.connect(self._double_clicked)
        self._icons = {sev: QIcon(os.path.join(_ICON_DIR, name)) for sev, name in _ICON_FILES.items()}

        self.filter_type = QComboBox()
        for label, value in FILTERS:
            self.filter_type.addItem(label, value)
        self.filter_type.activated.connect(lambda _i: self._filter_changed())
        refresh = QToolButton()
        refresh.setObjectName("klint-refresh")
        refresh.setToolTip("Refresh")
        refresh.setIcon(icons.ko_svg("icomoon", "loop4", 16, _icon_color()))
        refresh.setAutoRaise(True)
        refresh.clicked.connect(self.refresh_lint)
        self.count = QLabel("")
        self.filter_pattern = QLineEdit()
        self.filter_pattern.setPlaceholderText("Filter By Description")
        self.filter_pattern.setClearButtonEnabled(True)
        self.filter_pattern.textChanged.connect(lambda _t: self._filter_changed())

        bar = QHBoxLayout()
        bar.setContentsMargins(4, 2, 4, 2)
        bar.addWidget(self.filter_type)
        bar.addWidget(refresh)
        bar.addWidget(self.count)
        bar.addStretch(1)
        bar.addWidget(self.filter_pattern, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.tree, 1)
        layout.addLayout(bar)

    def keyPressEvent(self, event):
        # onTextFilterKeypress: Escape empties the filter.
        if event.key() == Qt.Key.Key_Escape and self.filter_pattern.hasFocus():
            self.filter_pattern.clear()
            return
        super().keyPressEvent(event)

    # The current view ---------------------------------------------------

    def set_editor(self, editor):
        """current_view_changed."""
        old = self._editor
        if old is not None and getattr(old, "lint", None) is not None:
            try:
                old.lint.results_changed.disconnect(self.fill)
            except (RuntimeError, TypeError):
                pass
        self._editor = editor
        if editor is not None and getattr(editor, "lint", None) is not None:
            editor.lint.results_changed.connect(self.fill)
        self._update_ui()
        self.fill()

    def _update_ui(self):
        info = info_for(self._editor) if self._editor is not None else KlintInfo()
        index = self.filter_type.findData(info.filter_type)
        self.filter_type.setCurrentIndex(index if index >= 0 else self.filter_type.findData(ALL))
        self.filter_pattern.blockSignals(True)
        self.filter_pattern.setText(info.filter_pattern)
        self.filter_pattern.blockSignals(False)
        column = COLUMNS.index(info.sort_column)
        order = Qt.SortOrder.AscendingOrder if info.ascending[info.sort_column] else Qt.SortOrder.DescendingOrder
        self.tree.header().setSortIndicator(column, order)

    def _results(self):
        lint = getattr(self._editor, "lint", None) if self._editor is not None else None
        return list(lint.results) if lint is not None and lint.results is not None else []

    def fill(self):
        """fillLintTree."""
        results = self._results()
        lint = getattr(self._editor, "lint", None) if self._editor is not None else None
        errors = lint.results.num_errors() if results else 0
        warnings = lint.results.num_warnings() if results else 0
        self.count.setText(COUNT_LABEL.format(errors, warnings))
        self._show(results)

    def _show(self, results):
        info = info_for(self._editor) if self._editor is not None else KlintInfo()
        self._items = info.visible(results)
        self.tree.clear()
        for result in self._items:
            item = QTreeWidgetItem([str(result.line_start), MESSAGES.get(result.severity, ""), result.description])
            item.setIcon(2, self._icons.get(result.severity, QIcon()))
            self.tree.addTopLevelItem(item)

    def _filter_changed(self):
        """filterVisibleItems."""
        if self._editor is None:
            return
        info = info_for(self._editor)
        info.filter_type = self.filter_type.currentData()
        info.filter_pattern = self.filter_pattern.text()
        self._show(self._results())

    def _sort(self, column):
        if self._editor is None:
            return
        info = info_for(self._editor)
        info.change_sort_column(COLUMNS[column])
        self._update_ui()
        self._show(self._results())

    def refresh_lint(self):
        """ko.lint.doRequest."""
        if self._relint is not None:
            self._relint()
        elif self._editor is not None and getattr(self._editor, "lint", None) is not None:
            self._editor.lint.request("klint refresh")

    def _double_clicked(self, item, _column):
        """onDblClick: moveCursorToMessage, then the editor has the focus."""
        editor = self._editor
        index = self.tree.indexOfTopLevelItem(item)
        if editor is None or not 0 <= index < len(self._items):
            return
        result = self._items[index]
        line = result.line_start - 1
        pos = editor.findColumn(line, result.column_start - 1)
        editor.ensureVisibleEnforcePolicy(line)
        editor.gotoPos(pos)
        editor.setEmptySelection(pos)
        QWidget.setFocus(editor)


def _icon_color():
    from qtedit.skin.css import load_colors
    return load_colors().get("icons", "#ffffff")
