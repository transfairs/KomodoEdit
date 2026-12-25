"""The Code Profiler window (profiler.xul) with its two layouts:
Flat (views/flat: every function with its callers, callees and source)
and Hierarchical (views/hierachical: the call tree, opened along the hot
spots).

Komodo bugs not copied:
- the loading page said "Loading history .."; it says what it loads;
- Save without data, and Open of a bad file, gave a bare alert; Open
  failures name the file;
- a caller or callee in the flat layout could not be followed; a double
  click selects it in the function list.
"""

import os
import threading

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMainWindow, QMenu,
    QPushButton, QSizePolicy, QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QStyleOptionProgressBar,
    QTabWidget, QToolBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from qtedit import profiler as prof
from qtedit.prefs import get_global_prefs

GEOMETRY_PREF = "profiler_windowGeometry"
LAYOUT_PREF = "profiler_layout"  # "flat" or "hierachical" (Komodo's spelling)
BUTTON_TEXT_PREF = "profiler_toolbarButtonText"
FLAT_TAB_PREF = "profiler_flatTab"
SPLITTERS_PREF = "profiler_splitterSizes"
OPEN_DIR_PREF = "profiler.openFile"  # ko.filepicker's default directory
TITLE = "Komodo Code Profiler"
LAYOUTS = [("Flat", "flat"), ("Hierarchical", "hierachical")]
SOURCE_MARKER = 20  # ko.markers.MARKNUM_CURRENT_LINE_BACKGROUND
SOURCE_MARKER_COLOR = (0xFF, 0x00, 0x00)  # 0x0000FF (BGR) at alpha 100
SOURCE_MARKER_ALPHA = 100
UNAVAILABLE = "<Source code unavailable>"

DEPTH_LIMIT = 10  # show_hotspots: deepest level opened
HOTSPOT_SHARE = 10  # show_hotspots: opened from 1/10 of the total time down

ROLE_SORT = Qt.ItemDataRole.UserRole + 1
ROLE_PERCENT = Qt.ItemDataRole.UserRole + 2


class _SortItem(QTreeWidgetItem):
    """Sorts by each column's number (ROLE_SORT), else its text."""

    def __lt__(self, other):
        tree = self.treeWidget()
        column = tree.sortColumn() if tree is not None else 0
        mine, theirs = self.data(column, ROLE_SORT), other.data(column, ROLE_SORT)
        if mine is not None and theirs is not None:
            if mine == theirs:
                return (self.data(0, ROLE_SORT + 10) or 0) < (other.data(0, ROLE_SORT + 10) or 0)
            return mine < theirs
        return self.text(column).lower() < other.text(column).lower()


class ChartDelegate(QStyledItemDelegate):
    """The "Chart" column's progressmeter."""

    def paint(self, painter, option, index):
        percent = index.data(ROLE_PERCENT)
        if percent is None:
            return super().paint(painter, option, index)
        bar = QStyleOptionProgressBar()
        bar.rect = option.rect.adjusted(2, 2, -2, -2)
        bar.minimum, bar.maximum = 0, 100
        bar.progress = max(0, min(100, int(percent)))
        bar.textVisible = False
        bar.state = option.state
        style = option.widget.style() if option.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ProgressBar, bar, painter, option.widget)


def _set_cell(item, column, text, sort=None):
    item.setText(column, text)
    if sort is not None:
        item.setData(column, ROLE_SORT, sort)
        item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)


def _make_tree(labels, chart_column=None):
    tree = QTreeWidget()
    tree.setHeaderLabels(labels)
    tree.setRootIsDecorated(False)
    tree.setUniformRowHeights(True)
    tree.setAlternatingRowColors(False)
    header = tree.header()
    header.setSectionsMovable(True)
    header.setStretchLastSection(chart_column is None)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    if chart_column is not None:
        tree.setItemDelegateForColumn(chart_column, ChartDelegate(tree))
        header.resizeSection(chart_column, 120)
    return tree


class SourcePanel(QWidget):
    """The source view: Path, Open in Editor and the file at the
    function's line (profiler_load_source_in_scintilla)."""

    def __init__(self, open_location=None, parent=None):
        super().__init__(parent)
        self.open_location = open_location
        self.item = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        bar = QHBoxLayout()
        bar.setContentsMargins(4, 2, 4, 2)
        bar.addWidget(QLabel("Path:"))
        self.path_label = QLabel()
        font = self.path_label.font()
        font.setBold(True)
        self.path_label.setFont(font)
        self.path_label.setMinimumWidth(0)
        self.path_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.path_label, 1)
        self.open_button = QPushButton("Open in Editor")
        self.open_button.setToolTip("Opens this file in the main Komodo editor window.")
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self.open_in_editor)
        bar.addWidget(self.open_button)
        layout.addLayout(bar)
        from qtedit.editor import CodeEditor
        self.view = CodeEditor(self)
        self.view.setScrollWidth(1)
        self.view.setScrollWidthTracking(True)
        self.view.set_komodo_language("Text")
        self.view.markerDefine(SOURCE_MARKER, 22)  # SC_MARK_BACKGROUND
        self.view.setYCaretPolicy(0x04 | 0x08 | 0x01, 2)  # CARET_STRICT | CARET_EVEN | CARET_SLOP
        layout.addWidget(self.view, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide_path()

    def _elide_path(self):
        path = self.path_label.property("fullPath") or ""
        metrics = self.path_label.fontMetrics()
        self.path_label.setText(metrics.elidedText(path, Qt.TextElideMode.ElideMiddle,
                                                   max(self.path_label.width(), 40)))
        self.path_label.setToolTip(path)

    def _marker_colour(self):
        """Red at Komodo's alpha 100 over the view's background."""
        from PySide6.QtGui import QColor
        back = QColor(self.view.styleBack(32))
        alpha = SOURCE_MARKER_ALPHA / 255
        mixed = [int(m * alpha + c * (1 - alpha))
                 for m, c in zip(SOURCE_MARKER_COLOR, (back.red(), back.green(), back.blue()))]
        return QColor(*mixed)

    def _set_text(self, text, language="Text"):
        view = self.view
        view.setReadOnly(False)
        view.markerDeleteAll(SOURCE_MARKER)
        view.set_komodo_language(language or "Text")
        view.setText(text)
        view.emptyUndoBuffer()
        view.setSavePoint()
        view.setReadOnly(True)

    def show_item(self, profile, item):
        """True when the source was loaded."""
        self.item = item
        path = item.path if item is not None else ""
        self.path_label.setProperty("fullPath", path)
        self._elide_path()
        loaded = False
        language = getattr(profile, "language", "") or ""
        if not path:
            self._set_text(UNAVAILABLE)
        elif path == "~" and language.startswith("Python"):
            self._set_text("<Source code unavailable - binary Python module>")
        elif path.startswith("php:") and language == "PHP":
            self._set_text("<Source code unavailable - internal PHP method>")
        elif os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    raw = f.read()
                from qtedit import file_encoding
                text = file_encoding.detect(raw, get_global_prefs())[0]
            except (OSError, UnicodeError) as exc:
                self._set_text(f"<Source code unavailable - {exc}>")
            else:
                file_language = prof._language_for_path(path) or language or "Text"
                self._set_text(text, file_language)
                line = max(item.line - 1, 0)
                self.view.markerSetBack(SOURCE_MARKER, self._marker_colour())
                self.view.markerAdd(line, SOURCE_MARKER)
                self.view.gotoLine(line)
                loaded = True
        else:
            self._set_text(UNAVAILABLE)
        self.open_button.setEnabled(loaded)
        return loaded

    def open_in_editor(self):
        if self.item is not None and self.open_location is not None:
            self.open_location(self.item.path, self.item.line)


class FlatView(QWidget):
    """views/flat: all functions by own time, with Calls and Source Code."""

    name = "flat"
    COLUMNS = ["Function", "Num Calls", "Cumulative Time", "Own Time", "Chart"]
    CHART = 4

    def __init__(self, prefs, open_location=None, parent=None):
        super().__init__(parent)
        self.prefs = prefs
        self.profile = None
        self.items = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.tree = _make_tree(self.COLUMNS, self.CHART)
        self.tree.setObjectName("profiler_flat_tree")
        self.tree.setSortingEnabled(True)
        self.tree.header().sortIndicatorChanged.connect(self._sort_changed)
        self.tree.currentItemChanged.connect(self._selected)
        self.splitter.addWidget(self.tree)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("profiler_flat_tabbox")
        calls = QWidget()
        calls_layout = QHBoxLayout(calls)
        calls_layout.setContentsMargins(2, 2, 2, 2)
        self.callers = self._call_tree(calls_layout, "Called By", "profiler_callers_flat_tree")
        self.callees = self._call_tree(calls_layout, "Functions Called", "profiler_callees_flat_tree")
        self.tabs.addTab(calls, "Calls")
        self.source = SourcePanel(open_location)
        self.tabs.addTab(self.source, "Source Code")
        tab = prefs.get(FLAT_TAB_PREF, 0)
        self.tabs.setCurrentIndex(tab if tab in (0, 1) else 0)
        self.tabs.currentChanged.connect(lambda i: prefs.set(FLAT_TAB_PREF, i))
        self.splitter.addWidget(self.tabs)
        self.splitter.setSizes([300, 250])
        layout.addWidget(self.splitter)

    def _call_tree(self, layout, caption, name):
        box = QGroupBox(caption)
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(2, 2, 2, 2)
        tree = _make_tree(["Function", "Num Calls", "CPU Time"])
        tree.setObjectName(name)
        tree.header().setStretchLastSection(False)
        tree.itemDoubleClicked.connect(self._follow)
        box_layout.addWidget(tree)
        layout.addWidget(box, 1)
        return tree

    def _sort_changed(self, column, order):
        if column == self.CHART:
            # Sorting on the chart sorts by cumulative time (cycleHeader).
            self.tree.sortItems(2, order)

    def load(self, profile):
        self.profile = profile
        self.tree.setSortingEnabled(False)
        self.tree.clear()
        self.items = profile.all_items()
        rows = []
        for index, item in enumerate(self.items):
            row = _SortItem()
            _set_cell(row, 0, item.name)
            row.setData(0, ROLE_SORT + 10, index)
            _set_cell(row, 1, prof.calls_text(item.total_num_calls), item.total_num_calls)
            _set_cell(row, 2, prof.nice_number(item.cumulative_cpu_time), item.cumulative_cpu_time)
            _set_cell(row, 3, prof.nice_number(item.own_cpu_time), item.own_cpu_time)
            row.setData(self.CHART, ROLE_PERCENT, item.own_cpu_percentage)
            row.setData(self.CHART, ROLE_SORT, item.cumulative_cpu_time)
            row.setToolTip(0, f"{item.path}:{item.line}" if item.path else item.name)
            row.profile_item = item
            rows.append(row)
        self.tree.addTopLevelItems(rows)
        # Unsorted (by own time) until a column is clicked.
        self.tree.header().setSortIndicator(-1, Qt.SortOrder.DescendingOrder)
        self.tree.setSortingEnabled(True)
        self.show_hotspots()

    def show_hotspots(self):
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def selected_item(self):
        row = self.tree.currentItem()
        return getattr(row, "profile_item", None) if row is not None else None

    def _selected(self, current, _previous):
        item = getattr(current, "profile_item", None) if current is not None else None
        if item is None:
            return
        for tree, items in ((self.callers, item.all_callers()), (self.callees, item.all_callees())):
            tree.clear()
            for entry in items:
                row = _SortItem()
                _set_cell(row, 0, entry.name)
                _set_cell(row, 1, prof.calls_text(entry.total_num_calls), entry.total_num_calls)
                _set_cell(row, 2, prof.nice_number(entry.own_cpu_time), entry.own_cpu_time)
                row.profile_item = entry
                tree.addTopLevelItem(row)
            tree.resizeColumnToContents(1)
        self.source.show_item(self.profile, item)

    def _follow(self, row, _column):
        entry = getattr(row, "profile_item", None)
        if entry is None:
            return
        for index in range(self.tree.topLevelItemCount()):
            candidate = self.tree.topLevelItem(index)
            if candidate.profile_item.key == entry.key:
                self.tree.setCurrentItem(candidate)
                self.tree.scrollToItem(candidate)
                return

    def splitter_sizes(self):
        return self.splitter.sizes()

    def set_splitter_sizes(self, sizes):
        if len(sizes) == self.splitter.count():
            self.splitter.setSizes(sizes)


class HierarchicalView(QWidget):
    """views/hierachical: the call tree from the top functions, opened
    where the time goes."""

    name = "hierachical"
    COLUMNS = ["Function", "Num Calls", "Own Time", "Total Calls", "Cumulative Time", "Chart"]
    CHART = 5

    def __init__(self, prefs, open_location=None, parent=None):
        super().__init__(parent)
        self.prefs = prefs
        self.profile = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.tree = _make_tree(self.COLUMNS, self.CHART)
        self.tree.setObjectName("profiler_hierachical_tree")
        self.tree.setRootIsDecorated(True)
        self.tree.setSortingEnabled(True)
        self.tree.header().sortIndicatorChanged.connect(self._sort_changed)
        self.tree.itemExpanded.connect(self._expand)
        self.tree.currentItemChanged.connect(self._selected)
        self.splitter.addWidget(self.tree)
        self.source = SourcePanel(open_location)
        self.splitter.addWidget(self.source)
        self.splitter.setSizes([300, 250])
        layout.addWidget(self.splitter)

    def _sort_changed(self, column, order):
        if column == self.CHART:
            self.tree.sortItems(4, order)

    def _row(self, item, index):
        row = _SortItem()
        _set_cell(row, 0, item.name)
        row.setData(0, ROLE_SORT + 10, index)
        _set_cell(row, 1, prof.calls_text(item.num_calls), item.num_calls)
        _set_cell(row, 2, prof.nice_number(item.own_cpu_time), item.own_cpu_time)
        _set_cell(row, 3, prof.calls_text(item.total_num_calls), item.total_num_calls)
        _set_cell(row, 4, prof.nice_number(item.cumulative_cpu_time), item.cumulative_cpu_time)
        row.setData(self.CHART, ROLE_PERCENT, item.cumulative_cpu_percentage)
        row.setData(self.CHART, ROLE_SORT, item.cumulative_cpu_time)
        row.setToolTip(0, f"{item.path}:{item.line}" if item.path else item.name)
        row.profile_item = item
        row.populated = False
        if item.has_children:
            row.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        return row

    def load(self, profile):
        self.profile = profile
        self.tree.clear()
        rows = [self._row(item, i) for i, item in enumerate(profile.hierarchical_items())]
        self.tree.addTopLevelItems(rows)
        self.tree.sortItems(4, Qt.SortOrder.DescendingOrder)
        self.show_hotspots()

    @staticmethod
    def _is_recursive(row, item):
        parent = row
        while parent is not None:
            if parent.profile_item.key == item.key:
                return True
            parent = parent.parent()
        return False

    def _expand(self, row):
        if row.populated:
            return
        row.populated = True
        children = []
        for index, child in enumerate(row.profile_item.children()):
            child_row = self._row(child, index)
            if self._is_recursive(row, child):
                # The same function above: stop here (\u21b0 marks it).
                child_row.setText(0, f"\u21b0 {child.name} (recursion)")
                child_row.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)
                child_row.populated = True
            children.append(child_row)
        row.addChildren(children)
        if not children:
            row.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)

    def show_hotspots(self):
        """Open every function taking a tenth of the time or more, down
        to ten levels, and select the deepest row of the first chain."""
        total = self.profile.total_cpu_time if self.profile is not None else 0
        minimum = total / HOTSPOT_SHARE

        def open_hot(row, depth):
            if row.profile_item.cumulative_cpu_time < minimum or depth >= DEPTH_LIMIT:
                return
            if row.childIndicatorPolicy() == QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator and \
                    row.populated:
                return
            row.setExpanded(True)
            for index in range(row.childCount()):
                open_hot(row.child(index), depth + 1)

        for index in range(self.tree.topLevelItemCount()):
            open_hot(self.tree.topLevelItem(index), 0)
        if self.tree.topLevelItemCount():
            row = self.tree.topLevelItem(0)
            while row.isExpanded() and row.childCount():
                row = row.child(0)
            self.tree.setCurrentItem(row)

    def selected_item(self):
        row = self.tree.currentItem()
        return getattr(row, "profile_item", None) if row is not None else None

    def _selected(self, current, _previous):
        item = getattr(current, "profile_item", None) if current is not None else None
        if item is not None:
            self.source.show_item(self.profile, item)

    def splitter_sizes(self):
        return self.splitter.sizes()

    def set_splitter_sizes(self, sizes):
        if len(sizes) == self.splitter.count():
            self.splitter.setSizes(sizes)


class _Loader(QObject):
    """koProfilerService's async loading: parses in a thread."""

    finished = Signal(object, object)  # profile or None, error text

    def start(self, function, *args):
        def run():
            try:
                result = function(*args)
            except (prof.InvalidProfileData, OSError, ValueError) as exc:
                self.finished.emit(None, str(exc))
            except Exception as exc:  # anything the data trips over
                self.finished.emit(None, f"{type(exc).__name__}: {exc}")
            else:
                self.finished.emit(result, None)
        thread = threading.Thread(target=run, name="qtedit profile loader", daemon=True)
        thread.start()
        return thread


class ProfilerWindow(QMainWindow):
    """profiler.xul."""

    DECK_VIEW, DECK_LOADING, DECK_EMPTY = 0, 1, 2

    def __init__(self, prefs=None, open_location=None, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.prefs = prefs if prefs is not None else get_global_prefs()
        self.open_location = open_location
        self.profile = None
        self.view = None
        self._loader = _Loader(self)
        self._loader.finished.connect(self._loaded)
        self._load_thread = None
        self._pending_name = ""
        self.setWindowTitle(TITLE)
        self.addToolBar(self._build_toolbar())
        self.deck = QStackedWidget()
        self.view_holder = QStackedWidget()
        self.flat = FlatView(self.prefs, self._open_location)
        self.hierarchical = HierarchicalView(self.prefs, self._open_location)
        self.view_holder.addWidget(self.flat)
        self.view_holder.addWidget(self.hierarchical)
        self.deck.addWidget(self.view_holder)
        loading = QWidget()
        loading_layout = QVBoxLayout(loading)
        loading_layout.addStretch(1)
        self.loading_label = QLabel("Loading profile data ..")
        self.loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loading_layout.addWidget(self.loading_label)
        loading_layout.addStretch(1)
        self.deck.addWidget(loading)
        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.addStretch(1)
        label = QLabel("Please Load a profile")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(label)
        self.empty_open = QPushButton(self.action_open.icon(), "")
        self.empty_open.setToolTip(self.action_open.toolTip())
        self.empty_open.clicked.connect(self.open_file)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.empty_open)
        row.addStretch(1)
        empty_layout.addLayout(row)
        empty_layout.addStretch(1)
        self.deck.addWidget(empty)
        self.deck.setCurrentIndex(self.DECK_EMPTY)
        self.setCentralWidget(self.deck)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self.close)
        self._restore_state()

    # Toolbar ------------------------------------------------------------------

    def _build_toolbar(self):
        from qtedit.toolbar import Button, icon_for
        self.toolbar = QToolBar()
        self.toolbar.setObjectName("profiler_toolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setIconSize(QSize(16, 16))
        self.toolbar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.toolbar.customContextMenuRequested.connect(self._toolbar_menu)
        self.action_open = QAction(icon_for(Button("profiler_open", None, ".native_open_icon:before", "", "")),
                                   "&Open", self)
        self.action_open.setObjectName("profiler_open_toolbarbutton")
        self.action_open.setToolTip("Open an existing code profile data file.")
        self.action_open.triggered.connect(self.open_file)
        self.action_save = QAction(icon_for(Button("profiler_save", None, ".native-save-icon:before", "", "")),
                                   "&Save", self)
        self.action_save.setObjectName("profiler_save_toolbarbutton")
        self.action_save.setToolTip("Save the code profile data to a file.")
        self.action_save.triggered.connect(self.save_file)
        self.toolbar.addAction(self.action_open)
        self.toolbar.addAction(self.action_save)
        self.toolbar.addSeparator()
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(4, 0, 4, 0)
        label = QLabel("&Layout:")
        row.addWidget(label)
        self.layout_combo = QComboBox()
        self.layout_combo.setObjectName("profiler_view_menulist")
        for text, value in LAYOUTS:
            self.layout_combo.addItem(text, value)
        label.setBuddy(self.layout_combo)
        row.addWidget(self.layout_combo)
        self.toolbar.addWidget(holder)
        saved = self.prefs.get(LAYOUT_PREF, "flat")
        index = self.layout_combo.findData(saved)
        self.layout_combo.setCurrentIndex(index if index >= 0 else 0)
        self.layout_combo.currentIndexChanged.connect(self._layout_changed)
        self.set_button_text(bool(self.prefs.get(BUTTON_TEXT_PREF, False)))
        return self.toolbar

    def set_button_text(self, on):
        """cmd_profiler_toggleButtonText."""
        self.button_text = on
        self.toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if on
                                        else Qt.ToolButtonStyle.ToolButtonIconOnly)

    def _toolbar_menu(self, pos):
        menu = QMenu(self)
        action = menu.addAction("Button Text")
        action.setCheckable(True)
        action.setChecked(self.button_text)
        action.toggled.connect(self._toggle_button_text)
        menu.exec(self.toolbar.mapToGlobal(pos))

    def _toggle_button_text(self, on):
        self.set_button_text(on)
        self.prefs.set(BUTTON_TEXT_PREF, on)

    def layout_name(self):
        return self.layout_combo.currentData()

    def _layout_changed(self, _index):
        self.prefs.set(LAYOUT_PREF, self.layout_name())
        self._show_view()

    def _show_view(self):
        view = self.hierarchical if self.layout_name() == "hierachical" else self.flat
        self.view_holder.setCurrentWidget(view)
        self.view = view
        if self.profile is not None and view.profile is not self.profile:
            view.load(self.profile)

    # Loading ------------------------------------------------------------------

    def load_profile(self, profile):
        """loadProfilerInstance."""
        self.profile = profile
        self.flat.profile = self.hierarchical.profile = None
        self.setWindowTitle(f"Code Profiler, total time: {prof.total_time_text(profile.total_cpu_time)} seconds")
        self.deck.setCurrentIndex(self.DECK_VIEW)
        self._show_view()

    def _start_loading(self, function, *args):
        self.deck.setCurrentIndex(self.DECK_LOADING)
        self._load_thread = self._loader.start(function, *args)

    def load_file(self, path):
        self._pending_name = path
        self._start_loading(prof.load_from_file, path)

    def load_data(self, data, name="Remote profile"):
        self._pending_name = name
        self._start_loading(prof.load_from_bytes, name, data)

    def wait_loaded(self, timeout=10.0):
        """Tests: until the loader thread has finished and its result is in."""
        if self._load_thread is not None:
            self._load_thread.join(timeout)
        QApplication.processEvents()

    def _loaded(self, profile, error):
        self._load_thread = None
        if profile is None:
            self.deck.setCurrentIndex(self.DECK_VIEW if self.profile is not None else self.DECK_EMPTY)
            from qtedit import dialogs
            dialogs.alert(self.prefs, "Unable to load profile data - unexpected data format.",
                          text=f"{self._pending_name}: {error}" if error else self._pending_name,
                          title="Load Error", parent=self)
            return
        self.load_profile(profile)

    def _default_dir(self):
        directory = self.prefs.get(OPEN_DIR_PREF, "") or ""
        return directory if directory and os.path.isdir(directory) else os.path.expanduser("~")

    def open_file(self):
        """cmd_profiler_open."""
        path, _filter = QFileDialog.getOpenFileName(self, "Open Profile", self._default_dir())
        if path:
            self.prefs.set(OPEN_DIR_PREF, os.path.dirname(path))
            self.load_file(path)
        return path

    def save_file(self):
        """cmd_profiler_save."""
        from qtedit import dialogs
        if self.profile is None:
            dialogs.alert(self.prefs, "No profile data has been loaded.", title="Save Error", parent=self)
            return None
        path, _filter = QFileDialog.getSaveFileName(self, "Save Profile", self._default_dir())
        if not path:
            return None
        self.prefs.set(OPEN_DIR_PREF, os.path.dirname(path))
        try:
            self.profile.save(path)
        except OSError as exc:
            dialogs.alert(self.prefs, "Unable to save profile data.", text=str(exc), title="Save Error",
                          parent=self)
            return None
        return path

    def _open_location(self, path, line):
        if self.open_location is not None:
            self.open_location(path, line)

    # State --------------------------------------------------------------------

    def _restore_state(self):
        geometry = self.prefs.get(GEOMETRY_PREF, None)
        if isinstance(geometry, list) and len(geometry) == 2:
            self.resize(int(geometry[0]), int(geometry[1]))
        else:
            self.resize(800, 600)
        sizes = self.prefs.get(SPLITTERS_PREF, None)
        if isinstance(sizes, dict):
            for view in (self.flat, self.hierarchical):
                value = sizes.get(view.name)
                if isinstance(value, list):
                    view.set_splitter_sizes([int(v) for v in value])
        self._show_view()

    def save_state(self):
        self.prefs.set(GEOMETRY_PREF, [self.width(), self.height()])
        self.prefs.set(SPLITTERS_PREF, {v.name: v.splitter_sizes() for v in (self.flat, self.hierarchical)})

    def closeEvent(self, event):
        self.save_state()
        super().closeEvent(event)


_windows = []


def _opener(main_window):
    """Open in Editor: opener.ko.open.URIAtLine."""
    if main_window is None or not hasattr(main_window, "open_uri_at_line"):
        return None

    def open_location(file_path, line):
        main_window.open_uri_at_line(file_path, line)
        main_window.raise_()
        main_window.activateWindow()
    return open_location


def open_profiler(main_window=None, prefs=None, path=None, data=None, name="Remote profile"):
    """open_profiler_dialog: a new Code Profiler window, loading a file
    or data when given."""
    open_location = _opener(main_window)
    window = ProfilerWindow(prefs=prefs, open_location=open_location)
    _windows.append(window)
    window.destroyed.connect(lambda *_a, w=window: _windows.remove(w) if w in _windows else None)
    window.show()
    if path:
        window.load_file(path)
    elif data is not None:
        window.load_data(data, name)
    return window


def open_saved_profile(main_window=None, prefs=None):
    """ko.profiler.openSavedProfile: pick a file, then the window."""
    prefs = prefs if prefs is not None else get_global_prefs()
    directory = prefs.get(OPEN_DIR_PREF, "") or os.path.expanduser("~")
    path, _filter = QFileDialog.getOpenFileName(main_window, "Open Profile", directory)
    if not path:
        return None
    prefs.set(OPEN_DIR_PREF, os.path.dirname(path))
    return open_profiler(main_window, prefs, path=path)


def windows():
    return list(_windows)


def close_all():
    for window in list(_windows):
        window.close()
