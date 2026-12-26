"""Komodo's Open Files widget (src/modules/openfiles).

panel.xul: an "Open Files: N" label with a close-all button and a gear
menu over a list of the open views, grouped (by language by default)
and sorted (by name by default). Each row shows the file icon, the title,
"*" when dirty, the folder (only when another open file has the same
name) and, on hover, a close button; group rows close their whole group.

Ordering follows openfiles.js sortItem(): a view is placed when it opens
(or its title, folder or language changes) by moving it up past the views
it sorts before; the list is only re-sorted as a whole when the options
change or on "Re-Sort List". Usage counts and open times therefore don't
reshuffle the list behind the user's back, as in Komodo.

With the editor split, the views of the second pane follow those of the
first below a dashed divider (groupers.bySplit, the "split-item" rows);
Komodo's list has no drag and drop either.
"""
import os
import re
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QMimeData, QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QListWidget, QListWidgetItem,
                               QMenu, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from qtedit import icons
from qtedit.places import GeckoLabel, ToolbarMenuButton, status_toolbar
from qtedit.skin.css import komodo_stylesheet
from qtedit.workspace import gecko_baseline

LABEL = "Open Files"  # openfiles.dtd openFiles.label

# openfiles.js pref names.
PREF_GROUPING = "openfiles_grouping"
PREF_TAB_SORTING = "openfiles_tab_sorting"
PREF_GROUPING_TYPE = "openfiles_grouping_type"
PREF_SORTING_TYPE = "openfiles_sorting_type"
PREF_SORTING_DIR = "openfiles_sorting_direction"
PREF_SHOW_TAB_BAR = "openfiles_show_tab_bar"

GROUP_OPTIONS = [  # (id, menu label)
    ("byLanguage", "Group By Language"),
    ("byExt", "Group By Extension"),
    ("byFolder", "Group By Folder"),
    ("byLocation", "Group By Location"),
    ("byPattern", "Group By Pattern"),
]
SORT_OPTIONS = [
    ("byName", "Sort By Name"),
    ("byIndex", "Sort By Tab Index"),
    ("byLastOpen", "Sort By Last Opened"),
    ("byAccessNo", "Sort By Usage"),
]
MENU_LABELS = {
    "grouping": "Group Open Files",
    "tabSorting": "Sort Tabs",
    "ASC": "Sort Ascending",
    "DESC": "Sort Descending",
    "reSort": "Re-Sort List",
    "closeFile": "Close File",
    "closeFiles": "Close Files",
}

# groupers.byPattern.patterns
PATTERNS = [
    ("Model", re.compile(r"/(?:model|models)(?:/|$)", re.I)),
    ("View", re.compile(r"/(?:view|views)(?:/|$)", re.I)),
    ("Controller", re.compile(r"/(?:controller|controllers)(?:/|$)", re.I)),
    ("Vendor", re.compile(r"/vendor(?:/|$)", re.I)),
    ("Public", re.compile(r"/public(?:/|$)", re.I)),
    ("Config", re.compile(r"/config(?:/|$)", re.I)),
    ("Locale", re.compile(r"/locale(?:/|$)", re.I)),
    ("Lang", re.compile(r"/lang(?:/|$)", re.I)),
    ("Skin", re.compile(r"/skin(?:/|$)", re.I)),
    ("Module", re.compile(r"/(?:module|modules)(?:/|$)", re.I)),
    ("Component", re.compile(r"/(?:component|components)(?:/|$)", re.I)),
]


@dataclass(eq=False)
class OpenView:
    """What openfiles.js reads from an editorView."""

    widget: object
    title: str
    path: str = ""  # koDoc.file.path, "" for untitled buffers
    language: str = ""
    is_editor: bool = True
    dirty: bool = False
    last_opened: float = field(default_factory=time.time)
    access_no: int = 0
    split: int = 0  # editorView.parentView: the editor pane the view is in

    @property
    def dirname(self):
        return os.path.dirname(self.path) if self.path else ""


def _locale_compare(a, b):
    """String.localeCompare, close enough: case-insensitive first."""
    ka, kb = (a.casefold(), a), (b.casefold(), b)
    return (ka > kb) - (ka < kb)


def _ext(view):
    """byExt: koDoc.file.ext (".py"), else what follows the title's first dot."""
    if view.path:
        return os.path.splitext(view.path)[1]
    match = re.match(r".*?(?:\.([a-zA-Z0-9]*)|$)", view.title)
    return match.group(1) or ""


def _location(view, project_dir):
    """byLocation._getPath: the folder, relative to the project's."""
    if not view.path:
        return "/"
    path = view.dirname
    if project_dir and path.startswith(project_dir):
        path = path[len(project_dir):]
    return path or "/"


def _pattern_path(view, project_dir):
    if not view.path:
        return "/"
    path = view.path
    if project_dir and path.startswith(project_dir):
        path = path[len(project_dir):]
    return path or "/"


def _pattern(view, project_dir):
    path = _pattern_path(view, project_dir)
    if path != "/":
        for name, pattern in PATTERNS:
            if pattern.search(path):
                return name
    return view.language or "None"


def group_name(option, view, project_dir=None):
    """groupers.*.group(editorView).name"""
    if option == "byExt":
        if view.path and os.path.splitext(view.path)[1]:
            return os.path.splitext(view.path)[1]
        match = re.match(r".*(\..*)", view.title)
        return match.group(1) if match else "none"
    if option == "byFolder":
        return os.path.basename(view.dirname) if view.path else "(root)"
    if option == "byLocation":
        return _location(view, project_dir)
    if option == "byPattern":
        return _pattern(view, project_dir)
    return view.language if view.is_editor else "Other"


def group_compare(option, current, previous, project_dir=None):
    """groupers.*.sort(current, previous): >0 when current goes above."""
    if option == "byExt":
        return _locale_compare(_ext(previous).lower(), _ext(current).lower())
    if option == "byFolder":
        return _locale_compare(group_name("byFolder", previous), group_name("byFolder", current))
    if option == "byLocation":
        cur, prev = _location(current, project_dir), _location(previous, project_dir)
        return _locale_compare(prev, cur) or (1 if cur == "/" else -1)
    if option == "byPattern":
        return _locale_compare(_pattern(previous, project_dir), _pattern(current, project_dir))
    return _locale_compare(previous.language if previous.is_editor else "",
                           current.language if current.is_editor else "")


def sort_compare(option, current, previous, tab_index):
    """sorters.*(current, previous): >0 when current goes above."""
    if option == "byIndex":
        return tab_index(previous) - tab_index(current)
    if option == "byLastOpen":
        return (current.last_opened > previous.last_opened) - (current.last_opened < previous.last_opened)
    if option == "byAccessNo":
        return current.access_no - previous.access_no
    return _locale_compare(previous.title.lower(), current.title.lower())


class OpenFilesOrder:
    """The list's order of views and the sortItem() algorithm."""

    def __init__(self, tab_index):
        self.views = []
        self.tab_index = tab_index
        self.grouping = True
        self.group_option = "byLanguage"
        self.sort_option = "byName"
        self.direction = "ASC"
        self.project_dir = None

    def _goes_above(self, view, previous):
        by_sort = sort_compare(self.sort_option, view, previous, self.tab_index)
        by_group = (group_compare(self.group_option, view, previous, self.project_dir)
                    if self.grouping else 0)
        # groupers.bySplit.sort: the first pane's views go above.
        by_split = (previous.split > view.split) - (previous.split < view.split)
        if self.direction == "DESC":
            by_sort, by_group = -by_sort, -by_group
        return ((by_sort > 0 and by_group >= 0 and by_split >= 0)
                or (by_group > 0 and by_split >= 0) or by_split > 0)

    def insert(self, view):
        """addItem + sortItem: append, then move up while it sorts first."""
        index = len(self.views)
        while index > 0 and self._goes_above(view, self.views[index - 1]):
            index -= 1
        self.views.insert(index, view)
        return index

    def remove(self, view):
        if view in self.views:
            self.views.remove(view)

    def resort(self):
        """sort(): every item through sortItem again, in list order."""
        views, self.views = self.views, []
        for view in views:
            self.insert(view)

    def rows(self):
        """drawGroups: ("group", name, [views]) headers when grouping, and
        ("file", view) rows, with a ("split",) divider where the next
        editor pane's views start (Komodo hides the first one)."""
        rows, current, members, split = [], None, None, None
        for view in self.views:
            if view.split != split:
                if split is not None:
                    rows.append(("split",))
                    current = None
                split = view.split
            if self.grouping:
                name = group_name(self.group_option, view, self.project_dir)
                if name != current:
                    current, members = name, []
                    rows.append(("group", name, members))
                members.append(view)
            rows.append(("file", view))
        return rows

    def duplicates(self):
        """createListItem: views whose title another open view, in another
        folder, shares ("duplicate-name" shows the folder)."""
        by_title = {}
        for view in self.views:
            by_title.setdefault(view.title, set()).add(view.dirname)
        return {view for view in self.views if len(by_title[view.title]) > 1}


ROW_KIND = Qt.ItemDataRole.UserRole + 1
ROW_VIEW = Qt.ItemDataRole.UserRole + 2
ROW_GROUP_VIEWS = Qt.ItemDataRole.UserRole + 3
ROW_DUPLICATE = Qt.ItemDataRole.UserRole + 4


class OpenFilesDelegate(QStyledItemDelegate):
    """openfiles.less, measured against Komodo 12.10:

    file row: 27px + `margin-bottom: 2px`; `page.widget richlistitem`
    padding 4px; icon `margin-left: 2px` (x 6); title `margin-left: 3px`
    (x 23); dirty "*"; the folder `margin-right: 10px` after the title,
    `crop="start"`, at `opacity: 0.7` for duplicate names, else hidden;
    the close button (16px glyph, `margin-right: 16px`, `opacity: 0.8`)
    only on hover.
    group row: `margin: 5px 5px 2px` (5px on top: Komodo's hidden first
    split item means no group is the first child), 19px, `border-bottom:
    1px solid rgba(0,0,0,0.1)`, bold 90% text, disabled (`opacity: 0.5`).
    """

    FILE_HEIGHT = 27
    FILE_MARGIN_BOTTOM = 2
    PADDING = 4
    ICON_X = 6
    ICON = 14
    TITLE_X = 23
    PATH_GAP = 10
    CLOSE = 16
    CLOSE_MARGIN = 16
    GROUP_MARGIN = 5
    GROUP_HEIGHT = 19
    GROUP_MARGIN_BOTTOM = 2
    # richlistitem.split-item: height 1px, border-top 1px dashed
    # rgba(0,0,0,0.3), margin 10px 10px 0, padding-bottom 5px.
    SPLIT_MARGIN = 10
    SPLIT_PADDING = 5

    def __init__(self, view, icon_for, color=None):
        super().__init__(view)
        self._view = view
        self._icon_for = icon_for
        css = komodo_stylesheet()
        self.hovered_row = -1
        self._text = QColor(css.value("page.widget", "color", "#ffffff"))
        # path -> QColor or None: the file's scc status color (scc_ui).
        self.color = color
        self._selected_bg = QColor(css.value('richlistitem[selected="true"]', "background", "#3f8aff"))
        self._selected_text = QColor(css.value('richlistitem[selected="true"]', "color", "#ffffff"))
        self._disabled_opacity = float(css.value('[disabled="true"]', "opacity", 0.5))
        self._close_glyph = icons.css_glyph(css.value(".file-close-button:before", "content"))
        self._close_color = QColor(css.value(".file-close-button:before", "color", "#ffffff"))
        self._close_font = QFont(icons.font_family())
        self._close_font.setPixelSize(self.CLOSE)
        # border-bottom rgba(0,0,0,0.1), faded with the disabled row.
        self._separator = QColor(0, 0, 0, round(0.1 * self._disabled_opacity * 255))

    def sizeHint(self, option, index):
        if index.data(ROW_KIND) == "split":
            return QSize(0, self.SPLIT_MARGIN + 1 + self.SPLIT_PADDING)
        if index.data(ROW_KIND) == "group":
            return QSize(0, self.GROUP_MARGIN + self.GROUP_HEIGHT + 1 + self.GROUP_MARGIN_BOTTOM)
        return QSize(0, self.FILE_HEIGHT + self.FILE_MARGIN_BOTTOM)

    def close_rect(self, row_rect, kind):
        """The close button's 16px box."""
        if kind == "group":
            right = row_rect.right() + 1 - self.GROUP_MARGIN
            top = row_rect.top() + self.GROUP_MARGIN + (self.GROUP_HEIGHT - self.CLOSE) // 2
        else:
            right = row_rect.right() + 1 - self.PADDING
            top = row_rect.top() + (self.FILE_HEIGHT - self.CLOSE) // 2
        return QRect(right - self.CLOSE_MARGIN - self.CLOSE, top, self.CLOSE, self.CLOSE)

    def _paint_close(self, painter, rect, kind):
        box = self.close_rect(rect, kind)
        color = QColor(self._close_color)
        color.setAlphaF(0.8)  # richlistitem:hover toolbarbutton.file-close-button
        painter.setFont(self._close_font)
        painter.setPen(color)
        painter.drawText(QPointF(box.left(), gecko_baseline(box.top(), box.height(), self._close_font)),
                         self._close_glyph)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect
        kind = index.data(ROW_KIND)
        hovered = index.row() == self.hovered_row
        if kind == "split":
            pen = QPen(QColor(0, 0, 0, round(0.3 * 255)), 1, Qt.PenStyle.DashLine)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.setPen(pen)
            y = rect.top() + self.SPLIT_MARGIN
            painter.drawLine(rect.left() + self.SPLIT_MARGIN, y, rect.right() - self.SPLIT_MARGIN, y)
            painter.restore()
            return
        if kind == "group":
            font = QFont(option.font)
            font.setBold(True)
            font.setPointSizeF(option.font.pointSizeF() * 0.9)  # font-size: 90%
            color = QColor(self._text)
            color.setAlphaF(self._disabled_opacity)
            top = rect.top() + self.GROUP_MARGIN
            left = rect.left() + self.GROUP_MARGIN
            right = rect.right() + 1 - self.GROUP_MARGIN
            painter.fillRect(QRect(left, top + self.GROUP_HEIGHT, right - left, 1), self._separator)
            painter.setFont(font)
            painter.setPen(color)
            text = QFontMetricsF(font).elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "",
                                                  Qt.TextElideMode.ElideLeft, right - left)
            painter.drawText(QPointF(left, gecko_baseline(top, self.GROUP_HEIGHT, font)), text)
            if hovered:
                self._paint_close(painter, rect, kind)
            painter.restore()
            return

        view = index.data(ROW_VIEW)
        row = QRect(rect.left(), rect.top(), rect.width(), self.FILE_HEIGHT)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            painter.fillRect(row, self._selected_bg)
        icon = self._icon_for(view)
        if icon is not None and not icon.isNull():
            icon.paint(painter, QRect(row.left() + self.ICON_X,
                                      row.top() + (row.height() - self.ICON + 1) // 2,
                                      self.ICON, self.ICON))
        font = option.font
        metrics = QFontMetricsF(font)
        baseline = gecko_baseline(row.top(), row.height(), font)
        painter.setFont(font)
        text_color = self._selected_text if selected else self._text
        scc_color = self.color(view.path) if self.color is not None and view.path else None
        if isinstance(scc_color, QColor):
            text_color = scc_color
        painter.setPen(text_color)
        close_left = self.close_rect(rect, kind).left()
        x = row.left() + self.TITLE_X
        title = metrics.elidedText(view.title, Qt.TextElideMode.ElideRight, close_left - x)
        painter.drawText(QPointF(x, baseline), title)
        x += metrics.horizontalAdvance(title)
        if view.dirty:
            painter.drawText(QPointF(x, baseline), "*")
            x += metrics.horizontalAdvance("*")
        if index.data(ROW_DUPLICATE) and view.dirname:
            x += self.PATH_GAP
            color = QColor(painter.pen().color())
            color.setAlphaF(0.7)
            painter.setPen(color)
            painter.drawText(QPointF(x, baseline), metrics.elidedText(
                view.dirname, Qt.TextElideMode.ElideLeft, max(0, close_left - x)))
        if hovered:
            self._paint_close(painter, rect, kind)
        painter.restore()


class _CloseAllButton(QAbstractButton):
    """#openFilesCloseAll: the 16px .file-close-button glyph."""

    def __init__(self, parent=None):
        super().__init__(parent)
        css = komodo_stylesheet()
        self._glyph = icons.css_glyph(css.value(".file-close-button:before", "content"))
        self._color = QColor(css.value(".file-close-button:before", "color", "#ffffff"))
        self._font = QFont(icons.font_family())
        self._font.setPixelSize(16)
        self.setToolTip(MENU_LABELS["closeFiles"])
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def sizeHint(self):
        return QSize(round(QFontMetricsF(self._font).horizontalAdvance(self._glyph)), 16)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(self._font)
        painter.setPen(self._color)
        painter.drawText(QPointF(0, gecko_baseline(0, self.height(), self._font)), self._glyph)
        painter.end()


ROW_MIME = "application/x-qtedit-openfiles-row"


class _OpenFilesList(QListWidget):
    """The richlistbox; tracks the hovered row for the close buttons.
    A file row can be dragged onto another row (its tab then goes before
    that row's, in that editor pane), files from elsewhere dropped on
    the list (they open); Komodo's list has neither."""

    close_clicked = Signal(int)  # row
    row_dropped = Signal(int, int)  # dragged row, row it goes before (-1: the end)
    files_dropped = Signal(list)  # paths

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setProperty("koBgTransparent", True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self._drop_row = None  # the row a drop goes before (-1: the end), for the indicator

    # --- drag and drop

    def startDrag(self, _actions):
        item = self.currentItem()
        if item is None or item.data(ROW_KIND) != "file":
            return
        mime = QMimeData()
        mime.setData(ROW_MIME, str(self.row(item)).encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.MoveAction)
        self._set_drop_row(None)

    def drop_target(self, pos):
        """The row a drop at `pos` goes before: a file or group row
        itself (its lower half: the next row), the first row after a pane
        divider; -1 below the last row."""
        index = self.indexAt(pos)
        if not index.isValid():
            return -1
        row = index.row()
        if index.data(ROW_KIND) == "file" and pos.y() > self.visualRect(index).center().y():
            row += 1
        if row < self.count() and self.item(row).data(ROW_KIND) == "split":
            row += 1
        return row if row < self.count() else -1

    def _set_drop_row(self, row):
        if row != self._drop_row:
            self._drop_row = row
            self.viewport().update()

    def _accepts(self, event):
        mime = event.mimeData()
        if mime.hasFormat(ROW_MIME):
            return event.source() is self
        return mime.hasUrls() and any(url.isLocalFile() for url in mime.urls())

    def dragEnterEvent(self, event):
        if self._accepts(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if not self._accepts(event):
            event.ignore()
            return
        if event.mimeData().hasFormat(ROW_MIME):
            self._set_drop_row(self.drop_target(event.position().toPoint()))
        event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._set_drop_row(None)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._set_drop_row(None)
        mime = event.mimeData()
        if mime.hasFormat(ROW_MIME) and event.source() is self:
            self.row_dropped.emit(int(bytes(mime.data(ROW_MIME)).decode()),
                                  self.drop_target(event.position().toPoint()))
        elif mime.hasUrls():
            self.files_dropped.emit([url.toLocalFile() for url in mime.urls() if url.isLocalFile()])
        else:
            event.ignore()
            return
        event.acceptProposedAction()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._drop_row is None or not self.count():
            return
        if self._drop_row < 0:
            y = self.visualItemRect(self.item(self.count() - 1)).bottom()
        else:
            y = self.visualItemRect(self.item(self._drop_row)).top()
        painter = QPainter(self.viewport())
        painter.setPen(QPen(self.palette().highlight().color(), 2))
        painter.drawLine(0, y, self.viewport().width(), y)

    def _set_hovered(self, row):
        delegate = self.itemDelegate()
        if delegate.hovered_row != row:
            delegate.hovered_row = row
            self.viewport().update()

    def mouseMoveEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        self._set_hovered(index.row() if index.isValid() else -1)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._set_hovered(-1)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        if index.isValid() and index.data(ROW_KIND) == "split":
            return
        if index.isValid() and event.button() == Qt.MouseButton.LeftButton:
            rect = self.visualRect(index)
            if self.itemDelegate().close_rect(rect, index.data(ROW_KIND)).contains(pos):
                self.close_clicked.emit(index.row())
                return
            if index.data(ROW_KIND) == "group":
                return  # disabled: not selectable
        super().mousePressEvent(event)


class OpenFilesView(QWidget):
    """The widget. `tabs` is the editor QTabWidget; the main window wires
    close requests and the tab context menu."""

    activated = Signal(int)  # tab index to select
    close_requested = Signal(list)  # tab widgets to close
    close_all_requested = Signal()
    context_menu_requested = Signal(int, object)  # tab index, global pos
    files_dropped = Signal(list)  # paths dropped on the list, to open

    def __init__(self, tabs, prefs, describe, icon_for, project_dir=lambda: None, parent=None, color=None):
        """describe(widget) -> dict(title, path, language, is_editor,
        dirty) for a tab's widget; icon_for(OpenView) -> QIcon; color(path)
        -> QColor or None, a file's source code control status color."""
        super().__init__(parent)
        self.setObjectName("openfilesWrapper")
        self._tabs = tabs
        self._prefs = prefs
        self._describe = describe
        self._project_dir = project_dir
        self._views = {}  # widget -> OpenView
        self._order = OpenFilesOrder(self._tab_index)
        self._drawn_state = None
        self._load_prefs()

        # #openfilesPrefHbox
        bar, bar_layout = status_toolbar("openfilesPrefHbox", OPENFILES_TOOLBAR_CONTENT)
        self._label = GeckoLabel(f"{LABEL}: 0")
        self._label.setObjectName("openFilesPaneLabel")
        self._label.setContentsMargins(LABEL_MARGIN, 0, 0, 0)
        self._close_all = _CloseAllButton()
        self._close_all.setObjectName("openFilesCloseAll")
        self._close_all.clicked.connect(self.close_all_requested)
        self._tools = ToolbarMenuButton(glyph=icons.css_glyph(
            komodo_stylesheet().value("page .cog-icon > .toolbarbutton-text:before",
                                      "content", '"\\f013"')))
        self._tools.setObjectName("openfilesPrefButton")
        self._menu = QMenu(self)
        self._menu.aboutToShow.connect(self._fill_menu)
        self._tools.setMenu(self._menu)
        bar_layout.addWidget(self._label)
        bar_layout.addSpacing(CLOSE_ALL_GAP)
        bar_layout.addWidget(self._close_all, 0, Qt.AlignmentFlag.AlignVCenter)
        bar_layout.addStretch(1)
        bar_layout.addWidget(self._tools)

        self._list = _OpenFilesList()
        self._list.setObjectName("openfilesListbox")
        self._delegate = OpenFilesDelegate(self._list, icon_for, color)
        self._list.setItemDelegate(self._delegate)
        self._list.itemClicked.connect(self._on_item_clicked)
        self._list.close_clicked.connect(self._on_close_clicked)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._on_context_menu)
        self._list.row_dropped.connect(self._on_row_dropped)
        self._list.files_dropped.connect(self.files_dropped)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(bar)
        layout.addWidget(self._list, 1)
        self.refresh()

    # --- prefs

    def _load_prefs(self):
        order, prefs = self._order, self._prefs
        grouping = prefs.get(PREF_GROUPING)
        order.grouping = True if grouping is None else bool(grouping)
        group = prefs.get(PREF_GROUPING_TYPE)
        order.group_option = group if group in dict(GROUP_OPTIONS) else "byLanguage"
        sort = prefs.get(PREF_SORTING_TYPE)
        order.sort_option = sort if sort in dict(SORT_OPTIONS) else "byName"
        order.direction = "DESC" if prefs.get(PREF_SORTING_DIR) == "DESC" else "ASC"
        self._tab_sorting = bool(prefs.get(PREF_TAB_SORTING))

    def _set_pref(self, name, value):
        self._prefs.set(name, value)
        self._load_prefs()
        self.resort()

    # openfiles.js controller: the gear menu's items as commands.
    COMMANDS = {
        "cmd_openfilesGroupByLang": [(PREF_GROUPING_TYPE, "byLanguage")],
        "cmd_openfilesGroupByExt": [(PREF_GROUPING_TYPE, "byExt")],
        "cmd_openfilesGroupByFolder": [(PREF_GROUPING_TYPE, "byFolder")],
        "cmd_openfilesGroupByLocation": [(PREF_GROUPING_TYPE, "byLocation")],
        "cmd_openfilesGroupByPattern": [(PREF_GROUPING_TYPE, "byPattern")],
        "cmd_openfilesSortAlpha": [(PREF_SORTING_TYPE, "byName")],
        "cmd_openfilesSortNatural": [(PREF_SORTING_TYPE, "byIndex")],
        "cmd_openfilesSortLastOpened": [(PREF_SORTING_TYPE, "byLastOpen"), (PREF_SORTING_DIR, "DESC")],
        "cmd_openfilesSortAccessNo": [(PREF_SORTING_TYPE, "byAccessNo"), (PREF_SORTING_DIR, "DESC")],
        "cmd_openfilesSortAscending": [(PREF_SORTING_DIR, "ASC")],
        "cmd_openfilesSortDescending": [(PREF_SORTING_DIR, "DESC")],
    }
    GROUP_COMMANDS = {c for c, settings in COMMANDS.items() if settings[0][0] == PREF_GROUPING_TYPE}

    def run_command(self, command_id):
        """do_cmd_openfiles*."""
        if command_id == "cmd_openfilesGrouping":
            self._set_pref(PREF_GROUPING, not self._order.grouping)
        elif command_id == "cmd_openfilesTabSorting":
            self._set_pref(PREF_TAB_SORTING, not self._tab_sorting)
        elif command_id == "cmd_openfilesReSort":
            self.resort()
        else:
            for name, value in self.COMMANDS[command_id]:
                self._prefs.set(name, value)
            self._load_prefs()
            self.resort()

    def command_enabled(self, command_id):
        """The group options need grouping on."""
        return command_id not in self.GROUP_COMMANDS or self._order.grouping

    def _fill_menu(self):
        """#openfilesPrefPopup."""
        menu, order = self._menu, self._order
        menu.clear()

        def check(label, checked, slot, enabled=True):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(checked)
            action.setEnabled(enabled)
            action.triggered.connect(slot)
            return action

        check(MENU_LABELS["grouping"], order.grouping,
              lambda on: self._set_pref(PREF_GROUPING, on))
        check(MENU_LABELS["tabSorting"], self._tab_sorting,
              lambda on: self._set_pref(PREF_TAB_SORTING, on))
        menu.addSeparator()
        for key, label in GROUP_OPTIONS:
            check(label, order.group_option == key,
                  lambda _c=False, k=key: self._set_pref(PREF_GROUPING_TYPE, k), order.grouping)
        menu.addSeparator()
        for key, label in SORT_OPTIONS:
            check(label, order.sort_option == key,
                  lambda _c=False, k=key: self._set_pref(PREF_SORTING_TYPE, k))
        menu.addSeparator()
        for key in ("ASC", "DESC"):
            check(MENU_LABELS[key], order.direction == key,
                  lambda _c=False, k=key: self._set_pref(PREF_SORTING_DIR, k))
        menu.addSeparator()
        menu.addAction(MENU_LABELS["reSort"]).triggered.connect(self.resort)

    # --- views

    def _tab_index(self, view):
        return self._tabs.indexOf(view.widget)

    def _sync(self):
        """view_opened / view_closed / view_document_attached /
        current_view_language_changed: bring the views in line with the
        tabs. Returns whether anything moved."""
        changed = False
        widgets = [self._tabs.widget(i) for i in range(self._tabs.count())]
        for widget in list(self._views):
            if widget not in widgets:
                self._order.remove(self._views.pop(widget))
                changed = True
        self._order.project_dir = self._project_dir()
        for widget in widgets:
            info = dict(self._describe(widget), split=self._split_of(widget))
            view = self._views.get(widget)
            if view is not None:
                view.dirty = info["dirty"]
                if (view.title, view.path, view.language, view.split) == (
                        info["title"], info["path"], info["language"], info["split"]):
                    continue
                # A renamed or re-languaged view is taken out and re-added.
                self._order.remove(view)
                for key in ("title", "path", "language", "is_editor", "split"):
                    setattr(view, key, info[key])
            else:
                view = OpenView(widget, **info)
                self._views[widget] = view
            self._order.insert(view)
            self._sort_tab(view)
            changed = True
        return changed

    def _split_of(self, widget):
        """The editor pane (split_tabs group) the widget's tab is in."""
        groups = getattr(self._tabs, "groups", None)
        group_of = getattr(self._tabs, "group_of", None)
        if not groups or group_of is None:
            return 0
        group = group_of(widget)
        return groups.index(group) if group in groups else 0

    def _sort_tab(self, view):
        """sortItem with "Sort Tabs": the view's tab moves before the tab
        of the view that now follows it in the list."""
        if not self._tab_sorting or self._order.sort_option == "byIndex":
            return
        views = self._order.views
        position = views.index(view)
        if position + 1 >= len(views):
            return
        source = self._tabs.indexOf(view.widget)
        target = self._tabs.indexOf(views[position + 1].widget)
        if source < 0 or target < 0:
            return
        bar = self._tabs.tabBar()
        if hasattr(self._tabs, "local_index"):  # split_tabs: only within a group
            bar = self._tabs.tabBar(source)
            if self._tabs.tabBar(target) is not bar:
                return
            source, target = self._tabs.local_index(source), self._tabs.local_index(target)
        bar.moveTab(source, target - 1 if source < target else target)

    def note_current(self):
        """current_view_changed: koDoc.fileAccessNo counts selections."""
        view = self._views.get(self._tabs.currentWidget())
        if view is not None:
            view.access_no += 1

    def refresh(self):
        """Called for every tab change, including relayouts: the list is
        only rebuilt when what it shows changed."""
        self._sync()
        state = ([(id(v), v.title, v.dirty, v.path, v.language, v.split) for v in self._order.views],
                 id(self._tabs.currentWidget()), self._order.project_dir)
        if state != self._drawn_state:
            self._draw()
            self._drawn_state = state

    def resort(self):
        self._sync()
        self._order.resort()
        for view in list(self._order.views):
            self._sort_tab(view)
        self._drawn_state = None
        self.refresh()

    def _draw(self):
        lst = self._list
        current_widget = self._tabs.currentWidget()
        duplicates = self._order.duplicates()
        scroll = lst.verticalScrollBar().value()
        lst.blockSignals(True)
        lst.clear()
        for row in self._order.rows():
            item = QListWidgetItem()
            item.setData(ROW_KIND, row[0])
            if row[0] == "split":
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            elif row[0] == "group":
                item.setData(Qt.ItemDataRole.DisplayRole, row[1])
                item.setData(ROW_GROUP_VIEWS, row[2])
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                item.setToolTip(MENU_LABELS["closeFiles"])
            else:
                view = row[1]
                item.setData(ROW_VIEW, view)
                item.setData(ROW_DUPLICATE, view in duplicates)
                # createListItem: tooltip is the folder, or the title.
                item.setToolTip(view.dirname or view.title)
            lst.addItem(item)
            if row[0] == "file" and row[1].widget is current_widget:
                lst.setCurrentItem(item)
        lst.blockSignals(False)
        lst.verticalScrollBar().setValue(scroll)
        self._label.setText(f"{LABEL}: {len(self._order.views)}")
        self._label.update()

    # --- events

    def _on_item_clicked(self, item):
        view = item.data(ROW_VIEW)
        if view is not None:
            self.activated.emit(self._tabs.indexOf(view.widget))

    def _on_close_clicked(self, row):
        item = self._list.item(row)
        if item.data(ROW_KIND) == "group":
            self.close_requested.emit([v.widget for v in item.data(ROW_GROUP_VIEWS)])
        else:
            self.close_requested.emit([item.data(ROW_VIEW).widget])

    def _on_row_dropped(self, row, before_row):
        """A dragged file row: its tab goes before the tab of the view the
        target row starts (a group: its first view), in that view's
        editor pane; dropped below the rows, to the end of the last pane."""
        view = self._list.item(row).data(ROW_VIEW)
        target = None
        if before_row >= 0:
            item = self._list.item(before_row)
            target = item.data(ROW_VIEW) or (item.data(ROW_GROUP_VIEWS) or [None])[0]
        if view is None or target is view:
            return
        split = target.split if target is not None else max(v.split for v in self._order.views)
        self.move_view(view.widget, target.widget if target is not None else None, split)

    def move_view(self, widget, before=None, split=0):
        """The widget's tab moved before `before`'s tab, or to the end of
        editor pane `split`; it stays the current tab."""
        tabs = self._tabs
        groups = getattr(tabs, "groups", None)
        if groups and hasattr(tabs, "move_to_other_group") and split < len(groups):
            if tabs.group_of(widget) is not groups[split]:
                tabs.move_to_other_group(widget)
            bar = groups[split].tabBar()
            source = groups[split].indexOf(widget)
            target = groups[split].indexOf(before) if before is not None else bar.count()
        else:
            bar = tabs.tabBar()
            source = tabs.indexOf(widget)
            target = tabs.indexOf(before) if before is not None else bar.count()
        if source < 0 or target < 0:
            return
        if target > source:
            target -= 1
        if target != source:
            bar.moveTab(source, target)
        tabs.setCurrentWidget(widget)
        # A new tab order shows in the list sorted by tab order.
        self._sync()
        self._order.resort()
        self._drawn_state = None
        self.refresh()

    def _on_context_menu(self, pos):
        """onContextMenu: the editor tab's context menu for the row."""
        item = self._list.itemAt(pos)
        view = item.data(ROW_VIEW) if item is not None else None
        if view is not None:
            self.context_menu_requested.emit(self._tabs.indexOf(view.widget),
                                             self._list.viewport().mapToGlobal(pos))

    def repaint_rows(self):
        """The rows are painted again (a file's scc status changed)."""
        self._list.viewport().update()


# Measured in Komodo 12.10: the header is 32px, 1px taller than
# .status-toolbar's 27px + 2 * 2px, and the label's text sits centred in it.
OPENFILES_TOOLBAR_CONTENT = 28
LABEL_MARGIN = 4
CLOSE_ALL_GAP = 3
