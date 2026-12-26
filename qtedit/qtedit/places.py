"""Komodo's Places widget (src/modules/places), in its default Komodo 12
layout: places_panel.xul with `places.multiple_project_view` off.

- #placesToolbar (.status-toolbar): #placesRootButton, the current
  place's name with a menu of its parent directories and the recently
  visited places, and #placeView_tools, the gear menu.
- #places-files-tree: the file tree rooted at the current place,
  filtered and sorted like koPlaceTreeView.py.
- #placesSubpanelSplitter: the "Projects" titlebar, which is also the
  splitter, over the projects tree (project_places_SPV.js: the current
  project with its contents, then the recent projects).

The tree's context menu, the clipboard, compare, templates, find and
undo of moves are wired up by the main window (places-files-popup).
"""
import fnmatch
import math
import os

from PySide6.QtCore import (QDir, QPoint, QPointF, QRect, QSize, QSortFilterProxyModel, Qt,
                            Signal)
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QFileSystemModel, QHBoxLayout,
                               QLabel, QMenu,
                               QSizePolicy, QSplitter, QSplitterHandle, QStyle, QStyledItemDelegate,
                               QToolButton, QTreeView, QVBoxLayout, QWidget)

from qtedit import icons, place_views, remote_places, remotefiles
from qtedit.file_associations import suggest_language_for_file
from qtedit.skin import qss
from qtedit.skin.css import komodo_stylesheet, load_colors
from qtedit.statusbar import file_icon
from qtedit.workspace import gecko_baseline

from qtedit.paths import KOMODO_ROOT

TREE_ICONS_DIR = os.path.join(KOMODO_ROOT, "src", "images", "icons")

PLACE_PREF = "places_currentPlace"
# places.js trackCurrentTab_pref (Navigation > Synchronize Current File In Places)
TRACK_CURRENT_TAB_PREF = "places_trackCurrentTab"
SORT_PREF = "places_sortDirection"
SHOW_ICONS_PREF = "places_showFileIcons"
SINGLE_CLICK_PREF = "pref_places_singleClickExpand"
VIEW_PREF = "places_view"
SUBPANEL_HEIGHT_PREF = "places_subpanelHeight"
SUBPANEL_DEFAULT_HEIGHT = 253

# prefs.p.xml import_exclude_matches / import_include_matches: Komodo's
# "Default View". (The Windows default differs only in its order.)
DEFAULT_EXCLUDES = ("*.*~;*.bak;*.tmp;CVS;.#*;*.pyo;*.pyc;.svn;.git;.hg;.bzr;*%*;tmp*.html;"
                    ".DS_Store;*.swp;*.kpf;*.komodoproject;.komodotools;__pycache__")
DEFAULT_INCLUDES = ""

VIEW_DEFAULT = "default"
VIEW_CURRENT_PROJECT = "currentProject"
VIEW_ALL = "all"
VIEW_CUSTOM_PREFIX = "custom:"  # then the custom view's name

# koIPlaceTreeView.SORT_DIRECTION_NAME_*
SORT_NATURAL = 1
SORT_ASCENDING = 2
SORT_DESCENDING = 3

SUBPANEL_LABEL_MARGIN = 4
PLACES_TOOLBAR_CONTENT = 29  # #placesToolbar's buttons, measured (33px bar)
HISTORY_MAX_PREV = 20  # history_maxPrevPlaceSize
RECENT_MENU_THRESHOLD = 5  # addRecentLocations popupThreshold

LABELS = {
    "openDirectory": "Open Directory...",
    "openRemoteDirectory": "Open Remote Directory...",
    "upFolder": "Move Up One Directory",
    "back": "Previous directory in history",
    "forward": "Next directory in history",
    "showIcons": "Show Icons",
    "singleClick": "Click to Expand",
    "defaultView": "Default View",
    "currentProjectView": "Current Project View",
    "viewAll": "View All",
    "sort": "Sort",
    "sortNatural": "Sort Natural",
    "sortAscending": "Sort Ascending",
    "sortDescending": "Sort Descending",
    "manageViews": "Manage Views...",
    "undo": "Undo",
    "projects": "Projects",
    "toolsTooltip": "Directory-related functions",
    "projectToolsTooltip": "Project-related functions",
    "more": "More...",
}


# Extra item roles the delegate understands.
FOLDER_ROLE = Qt.ItemDataRole.UserRole + 40  # draw the skin's folder icon
CONTAINER_ROLE = Qt.ItemDataRole.UserRole + 41  # draw a twisty even before loading children
ELIDE_ROLE = Qt.ItemDataRole.UserRole + 42  # crop="start" trees elide on the left
# A file status mark at the row's right (Publishing's cloud): the skin
# color variable to draw it in, or None.
STATUS_ROLE = Qt.ItemDataRole.UserRole + 43
STATUS_MARK_SIZE = 10
# The scc status color of a file row's name (scc_ui), or None; the same
# role as the projects tree's (projects/tree_model.py).
SCC_COLOR_ROLE = Qt.ItemDataRole.UserRole + 44
STATUS_MARK_PADDING = 18  # padding-right: 18px


def split_patterns(text):
    return [p for p in (text or "").split(";") if p]


def name_passes_filter(name, is_dir, excludes, includes):
    """koPlaceTreeView._namePassesFilter (after
    koProjectImportService._filterFiles):
    1. no excludes, no includes: everything
    2. excludes only: whatever doesn't match one
    3. includes only: every folder, and the files that match one
    4. both: what (3) keeps, minus the excluded."""
    if any(fnmatch.fnmatch(name, p) for p in excludes):
        return False
    if includes and not is_dir:
        return any(fnmatch.fnmatch(name, p) for p in includes)
    return True


def sort_key(name, is_dir, direction):
    """koPlaceTreeView._sortItems: names compared lower-cased; natural
    order puts folders first."""
    if direction == SORT_NATURAL:
        return (0 if is_dir else 1, name.lower())
    return (name.lower(),)


def parent_directories(path):
    """init_popup_parent_directories: (label, path) from the place itself
    up to the filesystem root."""
    path = os.path.normpath(path)
    result = []
    while True:
        head, tail = os.path.split(path)
        result.append((tail or path, path))
        if head == path or not tail:
            return result
        path = head


class PlaceHistory:
    """ko.places.manager's history_prevPlaces / history_forwardPlaces."""

    def __init__(self):
        self.prev = []
        self.forward = []

    def push(self, anchor, destination):
        """pushHistoryInfo: about to leave `anchor` for `destination`."""
        if anchor in self.prev:
            self.prev.remove(anchor)
        if anchor in self.forward:
            self.forward.remove(anchor)
        if destination in self.prev:
            self.prev.remove(destination)
            if destination in self.forward:
                self.forward.remove(destination)
        elif self.forward:
            index = (self.forward.index(destination) if destination in self.forward
                     else len(self.forward))
            self.prev.extend(self.forward[:index])
            del self.forward[:index + 1]
        if anchor:
            self.prev.append(anchor)
        del self.prev[:max(0, len(self.prev) - HISTORY_MAX_PREV)]

    def back(self, current):
        """goPreviousPlace: the place to go to, or None."""
        if not self.prev:
            return None
        if current:
            self.forward.insert(0, current)
        return self.prev.pop()

    def go_forward(self, current):
        """goNextPlace."""
        if not self.forward:
            return None
        if current:
            self.prev.append(current)
        return self.forward.pop(0)

    def go_selected(self, block, index, current):
        """goSelectedPlace for a recent-places menu entry: block "B"
        (history_prevPlaces) or "F" (history_forwardPlaces)."""
        if block == "B":
            target = self.prev.pop(index)
            shifted = self.prev[index:]
            del self.prev[index:]
            if current:
                shifted.append(current)
            self.forward = shifted + self.forward
        else:
            target = self.forward.pop(index)
            if current:
                self.prev.append(current)
            self.prev.extend(self.forward[:index])
            del self.forward[:index]
        return target

    def recent_entries(self, current):
        """addRecentLocations: (block, index, path), newest first per
        block: forward places, the current one ("C"), previous places."""
        entries, seen = [], set()
        for block, places in (("F", self.forward), ("C", [current] if current else []),
                              ("B", self.prev)):
            for index in range(len(places) - 1, -1, -1):
                path = places[index]
                if not path or path in seen:
                    continue
                seen.add(path)
                if not os.path.isdir(path):
                    continue
                entries.append((block, index, path))
        return entries


class PlacesFilterModel(QSortFilterProxyModel):
    """koPlaceTreeView's view filters and sort order over a
    QFileSystemModel, plus the data KoTreeDelegate draws from."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._excludes = split_patterns(DEFAULT_EXCLUDES)
        self._includes = split_patterns(DEFAULT_INCLUDES)
        self._direction = SORT_NATURAL
        self.status_provider = None  # path -> color variable or None
        self.scc_color_provider = None  # path -> QColor or None (scc_ui)
        self.setDynamicSortFilter(True)

    def set_filters(self, excludes, includes):
        self.beginFilterChange()
        self._excludes, self._includes = split_patterns(excludes), split_patterns(includes)
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    def set_direction(self, direction):
        self._direction = direction
        self.invalidate()
        self.sort(0, Qt.SortOrder.DescendingOrder if direction == SORT_DESCENDING
                  else Qt.SortOrder.AscendingOrder)

    def direction(self):
        return self._direction

    def filterAcceptsRow(self, row, parent):
        model = self.sourceModel()
        index = model.index(row, 0, parent)
        # Only entries below the place are filtered, never its ancestors.
        root = model.rootPath().rstrip("/") + "/"
        if not model.filePath(index).startswith(root):
            return True
        return name_passes_filter(model.fileName(index), model.isDir(index),
                                  self._excludes, self._includes)

    def lessThan(self, left, right):
        model = self.sourceModel()
        return (sort_key(model.fileName(left), model.isDir(left), self._direction)
                < sort_key(model.fileName(right), model.isDir(right), self._direction))

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == STATUS_ROLE:
            if self.status_provider is None:
                return None
            return self.status_provider(self.sourceModel().filePath(self.mapToSource(index)))
        if role == SCC_COLOR_ROLE:
            source = self.mapToSource(index)
            if self.scc_color_provider is None or self.sourceModel().isDir(source):
                return None
            return self.scc_color_provider(self.sourceModel().filePath(source))
        if role == FOLDER_ROLE:
            return self.sourceModel().isDir(self.mapToSource(index))
        if role == Qt.ItemDataRole.DecorationRole:
            source = self.mapToSource(index)
            if self.sourceModel().isDir(source):
                return None
            # sdk/icons.js: places rows get the language's file icon.
            return file_icon(suggest_language_for_file(self.sourceModel().fileName(source))
                             or "Text")
        return super().data(index, role)


_mark_colors = {}


def status_mark_icon(color_var):
    """filestatus/cloud.svg in the scheme's scc color."""
    from qtedit import icons
    if color_var not in _mark_colors:
        try:
            from qtedit.skin.css import load_colors
            _mark_colors[color_var] = load_colors().get(color_var)
        except Exception:
            _mark_colors[color_var] = None
    color = _mark_colors[color_var]
    fallback = {"scc-ok": "#8bc34a", "scc-new": "#cddc39", "scc-modified": "#03a9f4",
                "scc-conflict": "#ff9800"}
    return icons.ko_svg("icomoon", "cloud", STATUS_MARK_SIZE, color or fallback.get(color_var, "#888888"))


def _svg_pixmap(path, size, color, opacity=1.0, dx=0.0):
    """A skin SVG through koicon://...?scheme-color=...: recoloured, then
    the CSS opacity applied. `dx` shifts the drawing by a fraction of a
    pixel where Gecko's rasterisation lands elsewhere than Qt's."""
    renderer = QSvgRenderer(path)
    # The twisties' viewBox is 5x14 / 9x14: Gecko keeps the aspect ratio.
    renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.translate(dx, 0)
    renderer.render(painter)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    tint = QColor(color)
    tint.setAlphaF(opacity)
    painter.fillRect(pixmap.rect(), tint)
    painter.end()
    return pixmap


class KoTreeDelegate(QStyledItemDelegate):
    """One ::-moz-tree-row the way Komodo's skin lays it out: the 14px
    twisty (`margin-top: 3px`), the 14px image, then the text with 2px
    padding. Indentation is 18px per level (measured in Komodo 12.10;
    the toolkit's ::-moz-tree-indentation). The row is `::-moz-tree-row { min-height:
    1.6rem }`, which Gecko rounds up (24px at 14.67px).

    The horizontal offsets are measured in Komodo 12.10 (the cell's 4px
    margin, the twisty's -5px margin and the toolkit's twisty padding add
    up to these): twisty box at 1px, image box at 19px."""

    INDENT = 18
    TWISTY = 14
    TWISTY_X = 1
    TWISTY_TOP = 3  # treechildren::-moz-tree-twisty { margin-top: 3px }
    IMAGE_X = 19
    IMAGE = 14
    TEXT_PADDING = 2

    def __init__(self, view):
        super().__init__(view)
        self._view = view
        css = komodo_stylesheet()
        colors = load_colors()
        self.show_icons = True
        self._text_color = QColor(css.value("tree.bg_transparent ::-moz-tree-cell-text", "color",
                                            "#ffffff"))
        self._container_color = QColor(
            css.value("treechildren::-moz-tree-cell-text(container)", "color", "#b3b3b3")
            .replace("!important", "").strip())
        self._selected_bg = QColor(css.value("treechildren::-moz-tree-row(selected)", "background",
                                             "#3f8aff"))
        icon_color = QColor(colors.get("icons", "#ffffff"))
        # The skin gives the twisty `opacity: 0.6`, but Gecko's tree
        # pseudo-elements don't apply opacity: Komodo draws it opaque, and
        # half a pixel right of Qt's centring.
        folder_opacity = float(css.value(
            "tree:not(.twisty-only) treechildren::-moz-tree-image(folder_closed)", "opacity", 0.6))
        self._twisty = {
            False: _svg_pixmap(os.path.join(TREE_ICONS_DIR, "trees", "twisty-right.svg"),
                               self.TWISTY, QColor("#ffffff"), dx=0.5),
            # Measured against Komodo 12.10: its open twisty lands 2px
            # further right than the closed one's offset gives.
            True: _svg_pixmap(os.path.join(TREE_ICONS_DIR, "trees", "twisty-down.svg"),
                              self.TWISTY, QColor("#ffffff"), dx=2.5),
        }
        self._folder = {
            False: _svg_pixmap(os.path.join(TREE_ICONS_DIR, "folder_closed.svg"),
                               self.IMAGE, icon_color, folder_opacity),
            True: _svg_pixmap(os.path.join(TREE_ICONS_DIR, "folder_open.svg"),
                              self.IMAGE, icon_color, folder_opacity),
        }
        self.row_height = math.ceil(
            float(css.value("::-moz-tree-row", "min-height", "1.6rem").rstrip("rem")) * qss.rem_px())

    def depth(self, index):
        depth, parent = 0, index.parent()
        root = self._view.rootIndex()
        while parent.isValid() and parent != root:
            depth += 1
            parent = parent.parent()
        return depth

    def twisty_rect(self, option_rect, index):
        x = option_rect.left() + self.depth(index) * self.INDENT + self.TWISTY_X
        return QRect(x, option_rect.top() + self.TWISTY_TOP, self.TWISTY, self.TWISTY)

    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        if self.row_height:
            hint.setHeight(self.row_height)
        return hint

    def paint(self, painter, option, index):
        painter.save()
        rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            painter.fillRect(rect, self._selected_bg)
        model = index.model()
        is_container = model.hasChildren(index) or bool(index.data(CONTAINER_ROLE))
        expanded = self._view.isExpanded(index)
        twisty = self.twisty_rect(rect, index)
        if is_container:
            painter.drawPixmap(twisty.topLeft(), self._twisty[expanded])
        x = twisty.left() - self.TWISTY_X + self.IMAGE_X
        if self.show_icons:
            icon = index.data(Qt.ItemDataRole.DecorationRole)
            image_top = rect.top() + (rect.height() - self.IMAGE) // 2
            if index.data(FOLDER_ROLE):
                painter.drawPixmap(x, image_top, self._folder[expanded])
            elif isinstance(icon, QIcon) and not icon.isNull():
                icon.paint(painter, QRect(x, image_top, self.IMAGE, self.IMAGE))
            x += self.IMAGE
        x += self.TEXT_PADDING
        font = index.data(Qt.ItemDataRole.FontRole) or option.font
        painter.setFont(font)
        color = self._text_color
        if is_container and not selected and index.data(FOLDER_ROLE):
            color = self._container_color
        scc_color = index.data(SCC_COLOR_ROLE)
        if isinstance(scc_color, QColor) and not index.data(FOLDER_ROLE):
            color = scc_color  # scc.css: the file's status
        painter.setPen(color)
        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        right = rect.right()
        mark = index.data(STATUS_ROLE)
        if mark:
            right -= STATUS_MARK_PADDING
        text_rect = QRect(x, rect.top(), right - x, rect.height())
        elided = painter.fontMetrics().elidedText(
            text, index.data(ELIDE_ROLE) or Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         elided)
        if mark:
            # The cloud right after the name (background-position: right
            # center of the cell text).
            end = min(x + painter.fontMetrics().horizontalAdvance(elided), right)
            icon = status_mark_icon(mark)
            top = rect.top() + (rect.height() - STATUS_MARK_SIZE) // 2
            icon.paint(painter, QRect(end + 4, top, STATUS_MARK_SIZE, STATUS_MARK_SIZE))
        painter.restore()


class KoTreeView(QTreeView):
    """A XUL <tree class="bg_transparent">: rows painted by KoTreeDelegate,
    Qt's own branch area unused (indentation 0) so the twisty sits where
    Komodo puts it; clicking it toggles the row."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setIndentation(0)
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setExpandsOnDoubleClick(True)
        self.setProperty("koBgTransparent", True)
        self.delegate = KoTreeDelegate(self)
        self.setItemDelegate(self.delegate)
        self.single_click_expand = False

    def set_row_height(self, height):
        self.delegate.row_height = height
        self.doItemsLayout()

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if index.isValid() and event.button() == Qt.MouseButton.LeftButton:
            rect = self.visualRect(index)
            on_twisty = self.delegate.twisty_rect(rect, index).adjusted(0, -4, 4, 4).contains(
                event.position().toPoint())
            if on_twisty or (self.single_click_expand and self.model().hasChildren(index)):
                self.setExpanded(index, not self.isExpanded(index))
                self.setCurrentIndex(index)
                return
        super().mousePressEvent(event)


class PlacesFilesTree(KoTreeView):
    """#places-files-tree with places.js's drag and drop: files dragged
    out carry their URIs (dropped on an editor they open), files dropped
    in go to the folder under the mouse, or the place for empty space
    (doDrop / doDropOnRootNode); Ctrl copies instead of moving."""

    files_dropped = Signal(list, str, bool)  # paths, target folder, copying

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.target_for_index = None  # PlacesPanel: index -> folder (invalid index: the place)

    def startDrag(self, supported_actions):
        super().startDrag(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)

    @staticmethod
    def _local_paths(event):
        mime = event.mimeData()
        if not mime.hasUrls():
            return []
        urls = mime.urls()
        if not all(url.isLocalFile() for url in urls):
            return []
        return [os.path.normpath(url.toLocalFile()) for url in urls]

    def _accept(self, event):
        if not self._local_paths(event) or self.target_for_index is None:
            event.ignore()
            return False
        copying = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        event.setDropAction(Qt.DropAction.CopyAction if copying else Qt.DropAction.MoveAction)
        event.accept()
        return True

    def dragEnterEvent(self, event):
        self._accept(event)

    def dragMoveEvent(self, event):
        if self._accept(event):
            index = self.indexAt(event.position().toPoint())
            if index.isValid():
                self.setCurrentIndex(index)

    def dropEvent(self, event):
        if not self._accept(event):
            return
        paths = self._local_paths(event)
        target = self.target_for_index(self.indexAt(event.position().toPoint()))
        copying = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        # The move is ours to do: Qt mustn't remove the dragged rows.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        if target:
            self.files_dropped.emit(paths, target, copying)


class ToolbarMenuButton(QToolButton):
    """A toolbarbutton type="menu" in a .status-toolbar: a label (or, for
    .project-tools-icon, the 14px IcoMoon gear) followed by the skin's
    `dropmarker:before` glyph."""

    MARKER_GAP = 0  # the dropmarker glyph's own side bearing makes the gap

    def __init__(self, text="", glyph=None, parent=None):
        super().__init__(parent)
        css = komodo_stylesheet()
        self._glyph = glyph
        self._glyph_px = 14
        marker_px = int(css.value("dropmarker", "font-size", "14px").rstrip("px"))
        self._marker = icons.css_glyph(css.value("dropmarker:before", "content"))
        self._marker_font = QFont(icons.font_family())
        self._marker_font.setPixelSize(marker_px)
        self._marker_color = QColor(css.value("dropmarker:before", "color", "#ffffff"))
        self._glyph_color = QColor(css.value(".project-tools-icon:before", "color", "#ffffff"))
        self._padding = 4
        self.setText(text)
        self.setAutoRaise(True)
        # A XUL box stretches its children across the toolbar's height.
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self._menu = None
        self.clicked.connect(self._popup)

    def setMenu(self, menu):
        # Kept here: QToolButton.setMenu would reserve room for Qt's arrow.
        self._menu = menu

    def menu(self):
        return self._menu

    def _content_width(self):
        if self._glyph:
            font = QFont(icons.font_family())
            font.setPixelSize(self._glyph_px)
            return round(QFontMetricsF(font).horizontalAdvance(self._glyph))
        return self.fontMetrics().horizontalAdvance(self.text())

    def _marker_width(self):
        return round(QFontMetricsF(self._marker_font).horizontalAdvance(self._marker))

    def sizeHint(self):
        width = 2 * self._padding + self._content_width() + self.MARKER_GAP + self._marker_width()
        return QSize(width, super().sizeHint().height())

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.underMouse() or self.isDown():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.palette().button())
            painter.drawRoundedRect(self.rect(), 2, 2)
        x = self._padding
        if self._glyph:
            font = QFont(icons.font_family())
            font.setPixelSize(self._glyph_px)
            painter.setFont(font)
            painter.setPen(self._glyph_color)
            painter.drawText(QPointF(x, gecko_baseline(0, self.height(), font)), self._glyph)
        else:
            painter.setPen(self.palette().buttonText().color())
            painter.drawText(QPointF(x, gecko_baseline(0, self.height(), self.font())),
                             self.text())
        x += self._content_width() + self.MARKER_GAP
        painter.setFont(self._marker_font)
        painter.setPen(self._marker_color)
        painter.drawText(QPointF(x, gecko_baseline(0, self.height(), self._marker_font)),
                         self._marker)
        painter.end()

    def _popup(self):
        """position="after_start": below the button, left edges aligned."""
        if self._menu is not None:
            self._menu.exec(self.mapToGlobal(QPoint(0, self.height())))
            self.setDown(False)


class GeckoLabel(QLabel):
    """A one-line XUL <label>: the text on Gecko's baseline (see
    gecko_baseline) rather than QLabel's AlignVCenter."""

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setPen(self.palette().windowText().color())
        rect = self.contentsRect()
        painter.drawText(QPointF(rect.left(), gecko_baseline(rect.top(), rect.height(), self.font())),
                         self.text())
        painter.end()


class _ClippingBar(QWidget):
    """A toolbar that never forces its pane wider: when the pane is
    narrower than the contents, they keep their size and are cut off on
    the right, as a XUL hbox overflows."""

    def __init__(self):
        super().__init__()
        self.inner = QWidget(self)

    def minimumSizeHint(self):
        return QSize(0, self.inner.minimumSizeHint().height())

    def sizeHint(self):
        return self.inner.sizeHint()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.inner.setGeometry(0, 0, max(self.width(), self.inner.minimumSizeHint().width()),
                               self.height())


def status_toolbar(object_name, content_height=None):
    """.status-toolbar { height: 27px; padding: 2px }, #202024. XUL's
    height is the content box; `content_height` overrides it where the
    toolbar's buttons are taller (#placesToolbar: 29px in Komodo 12.10)."""
    rule = komodo_stylesheet().rule(".status-toolbar")
    padding = int(rule.get("padding", "2px").rstrip("px"))
    height = content_height or int(rule.get("height", "27px").rstrip("px"))
    bar = _ClippingBar()
    bar.setObjectName(object_name)
    # The inner box too: the app's QWidget rule would paint it over the
    # toolbar's colour.
    for widget in (bar, bar.inner):
        widget.setProperty("koStatusToolbar", True)
        widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    bar.setFixedHeight(height + 2 * padding)
    layout = QHBoxLayout(bar.inner)
    layout.setContentsMargins(padding, padding, padding, padding)
    layout.setSpacing(0)
    return bar, layout


class SubpanelHandle(QSplitterHandle):
    """#placesSubpanelSplitter: the "Projects" titlebar is the splitter
    itself; double-clicking it collapses or restores the subpanel."""

    def __init__(self, orientation, splitter):
        super().__init__(orientation, splitter)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # #placesSubpanelSplitterHboxBorder: 1px over the titlebar, which
        # Komodo leaves in the toolbar's colour.
        border = QWidget()
        border.setProperty("koStatusToolbar", True)
        border.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        border.setFixedHeight(1)
        layout.addWidget(border)
        bar, bar_layout = status_toolbar("placesSubpanelSplitterHbox")
        self.label = GeckoLabel(LABELS["projects"])
        self.label.setObjectName("placesSubpanelSplitterProjectLabel")
        # Measured in Komodo 12.10: the label's text starts 4px in.
        self.label.setContentsMargins(SUBPANEL_LABEL_MARGIN, 0, 0, 0)
        self.tools = ToolbarMenuButton(glyph=icons.css_glyph(
            komodo_stylesheet().value(".project-tools-icon > .toolbarbutton-text:before",
                                      "content", '"\\f013"')))
        self.tools.setObjectName("placesSubpanelProjectsTools_SPV")
        self.tools.setToolTip(LABELS["projectToolsTooltip"])
        self.tools.setCursor(Qt.CursorShape.ArrowCursor)
        bar_layout.addWidget(self.label)
        bar_layout.addStretch(1)
        bar_layout.addWidget(self.tools)
        layout.addWidget(bar)

    def sizeHint(self):
        return QSize(super().sizeHint().width(), self.layout().sizeHint().height())

    def mouseDoubleClickEvent(self, _event):
        self.splitter().toggle_subpanel()


class SubpanelSplitter(QSplitter):
    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Vertical, parent)
        self.setChildrenCollapsible(True)
        # placesSubpanelDeck height="250"; XUL's flex gives it 3px more
        # (measured in Komodo 12.10: 253px in a 700px window, 255 at 900).
        self._restore_height = SUBPANEL_DEFAULT_HEIGHT

    def createHandle(self):
        handle = SubpanelHandle(self.orientation(), self)
        self.setHandleWidth(handle.sizeHint().height())
        return handle

    def toggle_subpanel(self):
        """ko.places.projects.toggleSubpanel."""
        sizes = self.sizes()
        if len(sizes) < 2:
            return
        total = sum(sizes)
        if sizes[1]:
            self._restore_height = sizes[1]
            self.setSizes([total, 0])
        else:
            height = min(self._restore_height, total)
            self.setSizes([total - height, height])


class PlacesPanel(QWidget):
    """The Places widget. The main window owns the projects tree's model
    and menus; this panel owns the place, its history and the file tree."""

    file_activated = Signal(str)
    place_changed = Signal(str)
    place_error = Signal(str)  # a remote place that couldn't be opened
    undo_requested = Signal()  # placeView_undo
    files_context_menu = Signal(QMenu, list)  # menu to fill, selected paths

    def __init__(self, prefs, parent=None):
        super().__init__(parent)
        self.setObjectName("placesViewbox_placesWrapper")
        self._prefs = prefs
        self._place = None
        self.history = PlaceHistory()
        self.can_undo = lambda: False  # the main window's last move in Places
        self.remote_service = None  # remotefiles.RemoteService; the application's by default
        self._remote_model = None
        self._project = None
        # Set by the main window: the current project's prefs (get/set,
        # falling back to the global ones), or None.
        self.project_prefs = lambda: None

        # #placesToolbar
        toolbar, toolbar_layout = status_toolbar("placesToolbar", PLACES_TOOLBAR_CONTENT)
        self.root_button = ToolbarMenuButton()
        self.root_button.setObjectName("placesRootButton")
        self._root_menu = QMenu(self)
        self._root_menu.aboutToShow.connect(self._fill_root_menu)
        self.root_button.setMenu(self._root_menu)
        self.tools_button = ToolbarMenuButton(glyph=icons.css_glyph(
            komodo_stylesheet().value(".project-tools-icon > .toolbarbutton-text:before",
                                      "content", '"\\f013"')))
        self.tools_button.setObjectName("placeView_tools")
        self.tools_button.setToolTip(LABELS["toolsTooltip"])
        self._tools_menu = QMenu(self)
        self._tools_menu.aboutToShow.connect(self._fill_tools_menu)
        self.tools_button.setMenu(self._tools_menu)
        toolbar_layout.addWidget(self.root_button)
        toolbar_layout.addStretch(1)
        toolbar_layout.addWidget(self.tools_button)

        # #places-files-tree
        self._fs_model = QFileSystemModel(self)
        self._fs_model.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot
                                 | QDir.Filter.Hidden | QDir.Filter.System)
        self.filter_model = PlacesFilterModel(self)
        self.filter_model.setSourceModel(self._fs_model)
        self.tree = PlacesFilesTree()
        self.tree.setObjectName("places-files-tree")
        self.tree.target_for_index = self.drop_target
        self.tree.setModel(self.filter_model)
        for column in (1, 2, 3):
            self.tree.hideColumn(column)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_files_context_menu)
        self.tree.doubleClicked.connect(self._on_double_clicked)

        top = QWidget()
        top.setObjectName("placesViewbox_places")
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(0)
        top_layout.addWidget(toolbar)
        top_layout.addWidget(self.tree, 1)

        # Projects subpanel
        self.projects_tree = KoTreeView()
        self.projects_tree.setObjectName("placesSubpanelProjects_SPV")
        self.splitter = SubpanelSplitter()
        self.splitter.addWidget(top)
        self.splitter.addWidget(self.projects_tree)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.subpanel_handle = self.splitter.handle(1)
        self.projects_tools_button = self.subpanel_handle.tools
        height = prefs.get(SUBPANEL_HEIGHT_PREF)
        if isinstance(height, int):
            self.splitter._restore_height = height
        self.splitter.splitterMoved.connect(self._save_subpanel_height)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.splitter)

        self._apply_prefs()
        self._sized = False

    def showEvent(self, event):
        super().showEvent(event)
        if not self._sized:
            # placesSubpanelDeck height="250" persist="height".
            self._sized = True
            self.set_subpanel_height(self.splitter._restore_height)

    # --- prefs

    def _apply_prefs(self):
        direction = self._prefs.get(SORT_PREF)
        self.filter_model.set_direction(direction if direction in (
            SORT_NATURAL, SORT_ASCENDING, SORT_DESCENDING) else SORT_NATURAL)
        show_icons = self._prefs.get(SHOW_ICONS_PREF)
        self.set_show_icons(True if show_icons is None else bool(show_icons))
        self.tree.single_click_expand = bool(self._prefs.get(SINGLE_CLICK_PREF))
        self._apply_view()

    def set_show_icons(self, show):
        """cmd_places_showFileIcons: #places-files-tree.hideIcons, whose
        rows indent 10px instead of the toolkit's 18px."""
        self.tree.delegate.show_icons = show
        self.tree.delegate.INDENT = KoTreeDelegate.INDENT if show else 10
        self.tree.viewport().update()

    @property
    def project(self):
        """The current project (has .base_dir), set by the main window."""
        return self._project

    @project.setter
    def project(self, project):
        changed = project is not self._project
        self._project = project
        if changed and self._prefs.get(VIEW_PREF) == VIEW_CURRENT_PROJECT:
            self._apply_view()

    def _filters(self):
        return place_views.stored_filters(self._prefs, DEFAULT_EXCLUDES, DEFAULT_INCLUDES)

    def _project_filter(self):
        prefs = self.project_prefs() if self._project is not None else None
        if prefs is None:
            return None
        return {"exclude_matches": prefs.get("import_exclude_matches") or "",
                "include_matches": prefs.get("import_include_matches") or ""}

    def _apply_view(self):
        """placeView_updateView: the view's filters; an unknown view, or
        the current project's without a project, is the default one."""
        view = self._prefs.get(VIEW_PREF) or VIEW_DEFAULT
        if view == VIEW_ALL:
            self.filter_model.set_filters("", "")
            return
        value = None
        if view == VIEW_CURRENT_PROJECT:
            value = self._project_filter()
        elif isinstance(view, str) and view.startswith(VIEW_CUSTOM_PREFIX):
            value = self._filters().get(view[len(VIEW_CUSTOM_PREFIX):])
        if value is None:
            value = self._filters()[place_views.DEFAULT_NAME]
        self.filter_model.set_filters(value["exclude_matches"], value["include_matches"])

    def current_view_name(self):
        """_getCurrentFilterPrefName, as a filter name."""
        view = self._prefs.get(VIEW_PREF) or VIEW_DEFAULT
        if view == VIEW_ALL:
            return place_views.VIEW_ALL_NAME
        if view == VIEW_CURRENT_PROJECT and self._project is not None:
            return place_views.CURRENT_PROJECT_NAME
        if isinstance(view, str) and view.startswith(VIEW_CUSTOM_PREFIX):
            name = view[len(VIEW_CUSTOM_PREFIX):]
            if name in self._filters():
                return name
        return place_views.DEFAULT_NAME

    def select_view_name(self, name):
        """placeView_updateView by filter name."""
        view = {place_views.DEFAULT_NAME: VIEW_DEFAULT,
                place_views.VIEW_ALL_NAME: VIEW_ALL,
                place_views.CURRENT_PROJECT_NAME: VIEW_CURRENT_PROJECT}.get(name)
        self._set_view(view or VIEW_CUSTOM_PREFIX + name)

    def manage_views(self):
        """cmd_placeView_customView: placeView_customView."""
        filters = self._filters()
        values = {place_views.DEFAULT_NAME: dict(filters[place_views.DEFAULT_NAME], readonly=False),
                  place_views.VIEW_ALL_NAME: {"exclude_matches": "", "include_matches": "",
                                              "readonly": True}}
        project_filter = self._project_filter()
        if project_filter is not None:
            values[place_views.CURRENT_PROJECT_NAME] = dict(project_filter, readonly=False)
        for name in place_views.custom_names(self._prefs):
            values[name] = dict(filters[name], readonly=False)
        current = self.current_view_name()
        dialog = place_views.ManageViewsDialog(self._prefs, values, current, self)
        try:
            if dialog.exec() != dialog.DialogCode.Accepted:
                return False
            self.apply_view_changes(dialog.saves(), dialog.deleted)
            if dialog.saves() or dialog.deleted or dialog.current_name != current:
                self.select_view_name(dialog.current_name)
            return True
        finally:
            dialog.deleteLater()

    def apply_view_changes(self, saves, deleted):
        """manageViewFilters.js wrap_OK: store the changed filters (the
        current project's in the project) and drop the deleted ones."""
        stored = self._prefs.get(place_views.FILTERS_PREF)
        stored = dict(stored) if isinstance(stored, dict) else {}
        for name, (excludes, includes) in saves.items():
            if name == place_views.CURRENT_PROJECT_NAME:
                prefs = self.project_prefs()
                if prefs is not None:
                    prefs.set("import_exclude_matches", excludes)
                    prefs.set("import_include_matches", includes)
            elif name != place_views.VIEW_ALL_NAME:
                stored[name] = {"exclude_matches": excludes, "include_matches": includes}
        for name in deleted:
            stored.pop(name, None)
        self._prefs.set(place_views.FILTERS_PREF, stored)

    def _save_subpanel_height(self, *_args):
        sizes = self.splitter.sizes()
        if len(sizes) == 2 and sizes[1]:
            self._prefs.set(SUBPANEL_HEIGHT_PREF, sizes[1])

    def set_subpanel_height(self, height):
        total = sum(self.splitter.sizes()) or self.height()
        self.splitter.setSizes([max(0, total - height), height])

    # --- the place

    def place(self):
        return self._place

    def is_remote(self):
        return bool(self._place) and remotefiles.is_remote(self._place)

    def _source(self):
        return self.filter_model.sourceModel()

    def _service(self):
        if self.remote_service is None:
            from qtedit import remote_ui
            self.remote_service = remote_ui.install_ui()
        return self.remote_service

    def set_place(self, path, record=True):
        """_setDirURI (record: save=true, entering the old place into the
        history first, as _enterMRU_Place does). A remote place is
        connected to first; place_error says why that failed."""
        if remotefiles.is_remote(path):
            return self._set_remote_place(path, record)
        path = os.path.normpath(os.path.abspath(path))
        if not os.path.isdir(path):
            return False
        self._enter_place(path, record)
        if self._source() is not self._fs_model:
            self.filter_model.setSourceModel(self._fs_model)
            self._drop_remote_model()
        self._fs_model.setRootPath(path)
        self.tree.setRootIndex(self.filter_model.mapFromSource(self._fs_model.index(path)))
        self._show_place_name(os.path.basename(path) or path, path)
        return True

    def _set_remote_place(self, uri, record):
        service = self._service()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            uri = remote_places.resolve(service, uri)
        except remotefiles.RemoteError as exc:
            if not isinstance(exc, remotefiles.LoginCancelled):
                self.place_error.emit(str(exc))
            return False
        finally:
            QApplication.restoreOverrideCursor()
        self._enter_place(uri, record)
        model = remote_places.RemoteFileModel(service, self)
        top = model.setRootPath(uri)
        self.filter_model.setSourceModel(model)
        self._drop_remote_model()
        self._remote_model = model
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            model.fetchMore(top)
        finally:
            QApplication.restoreOverrideCursor()
        self.tree.setRootIndex(self.filter_model.mapFromSource(top))
        self._show_place_name(model.fileName(top), uri)
        return True

    def _drop_remote_model(self):
        if self._remote_model is not None:
            self._remote_model.deleteLater()
            self._remote_model = None

    def _enter_place(self, path, record):
        if record and self._place and self._place != path:
            self.history.push(self._place, path)
        self._place = path

    def _show_place_name(self, label, path):
        self.root_button.setText(label)
        self.root_button.setToolTip(path)
        self.root_button.updateGeometry()
        self._prefs.set(PLACE_PREF, path)
        self.place_changed.emit(path)

    def show_file(self, path):
        """cmd_placeView_showCurrent_TabInPlaces: reveal a file, moving
        the place to its folder when it lies outside the current one."""
        if remotefiles.is_remote(path):
            if not self._place or not path.startswith(self._place.rstrip("/") + "/"):
                parent = remote_places.parent_uri(path)
                if parent is None or not self.set_place(parent):
                    return
        else:
            path = os.path.normpath(os.path.abspath(path))
            if not self._place or not path.startswith(self._place.rstrip(os.sep) + os.sep):
                self.set_place(os.path.dirname(path))
        index = self.filter_model.mapFromSource(self._source().index(path))
        if index.isValid():
            parent = index.parent()
            while parent.isValid() and parent != self.tree.rootIndex():
                self.tree.expand(parent)
                parent = parent.parent()
            self.tree.setCurrentIndex(index)
            self.tree.scrollTo(index)

    def is_folder(self, path):
        if remotefiles.is_remote(path):
            source = self._source()
            return self._remote_model is not None and source.isDir(source.index(path))
        return os.path.isdir(path)

    def parent_place(self):
        """The folder above the place, None at the top."""
        if not self._place:
            return None
        if self.is_remote():
            return remote_places.parent_uri(self._place)
        parent = os.path.dirname(self._place)
        return parent if parent != self._place else None

    def go_up(self):
        """goUpOneFolder."""
        parent = self.parent_place()
        if parent:
            self.set_place(parent)

    def refresh(self, path=None):
        """Lists a remote folder (or a file's folder) again; the local
        tree follows the disk by itself."""
        if self._remote_model is not None:
            self._remote_model.refresh(path or self._place)

    def go_back(self):
        target = self.history.back(self._place)
        if target:
            self.set_place(target, record=False)

    def go_forward(self):
        target = self.history.go_forward(self._place)
        if target:
            self.set_place(target, record=False)

    def open_directory(self):
        """doOpenDirectory: pick a folder, starting at the current place."""
        path = QFileDialog.getExistingDirectory(self, "Select a directory", self._place or "")
        if path:
            self.set_place(path)

    def open_remote_directory(self):
        """doOpenRemoteDirectory: pick a remote folder."""
        from qtedit import remote_ui
        start = self._place if self.is_remote() else ""
        uris = remote_ui.browse(self, remote_ui.MODE_FOLDER, start, title="Select a directory",
                                open_server_prefs=self.open_server_prefs)
        return bool(uris) and self.set_place(uris[0])

    open_server_prefs = None  # set by the main window: the Servers prefs panel

    def path_for_index(self, index):
        path = self._source().filePath(self.filter_model.mapToSource(index))
        # QFileSystemModel's paths have "/" on Windows too: native ones, as
        # everywhere else (a remote place's are URIs).
        return path if self.is_remote() or not path else os.path.normpath(path)

    def drop_target(self, index):
        """doDrop: a folder row, else the folder of the file row (the
        place for a top-level one, and for no row at all)."""
        if self.is_remote():
            return None  # dropping is for local places
        if not index.isValid():
            return self._place
        path = self.path_for_index(index)
        return path if os.path.isdir(path) else os.path.dirname(path)

    def selected_paths(self):
        return [self.path_for_index(i) for i in self.tree.selectionModel().selectedRows()]

    def _on_double_clicked(self, index):
        path = self.path_for_index(index)
        if self.is_remote():
            if not self._source().isDir(self.filter_model.mapToSource(index)):
                self.file_activated.emit(path)
        elif os.path.isfile(path):
            self.file_activated.emit(path)

    # --- menus

    def _fill_root_menu(self):
        """init_popup_parent_directories."""
        menu = self._root_menu
        menu.clear()
        if not self._place:
            menu.addAction("<no parts found>").setEnabled(False)
            return
        parents = (remote_places.parent_directories(self._place) if self.is_remote()
                   else parent_directories(self._place))
        for i, (label, path) in enumerate(parents):
            action = menu.addAction(label)
            if i == 0:
                font = action.font()
                font.setBold(True)  # .primary_menu_item
                action.setFont(font)
            action.triggered.connect(lambda _c=False, p=path: self.set_place(p))
        entries = self.history.recent_entries(self._place)
        if self.history.prev or self.history.forward:
            menu.addSeparator()
            target = menu
            for n, (block, index, path) in enumerate(entries):
                if n == RECENT_MENU_THRESHOLD:
                    target = menu.addMenu(LABELS["more"])
                action = target.addAction(path)
                if block == "C":
                    font = action.font()
                    font.setBold(True)
                    action.setFont(font)
                else:
                    action.triggered.connect(
                        lambda _c=False, b=block, i=index: self._go_selected(b, i))

    def _go_selected(self, block, index):
        self.set_place(self.history.go_selected(block, index, self._place), record=False)

    def _fill_tools_menu(self):
        """#placeView_toolsPopup."""
        menu = self._tools_menu
        menu.clear()
        menu.addAction(LABELS["openDirectory"]).triggered.connect(self.open_directory)
        menu.addAction(LABELS["openRemoteDirectory"]).triggered.connect(self.open_remote_directory)
        up = menu.addAction(LABELS["upFolder"])
        up.triggered.connect(self.go_up)
        up.setEnabled(self.parent_place() is not None)
        back = menu.addAction(LABELS["back"])
        back.triggered.connect(self.go_back)
        back.setEnabled(bool(self.history.prev))
        forward = menu.addAction(LABELS["forward"])
        forward.triggered.connect(self.go_forward)
        forward.setEnabled(bool(self.history.forward))
        menu.addSeparator()
        show_icons = menu.addAction(LABELS["showIcons"])
        show_icons.setCheckable(True)
        show_icons.setChecked(self.tree.delegate.show_icons)
        show_icons.toggled.connect(self._toggle_icons)
        single = menu.addAction(LABELS["singleClick"])
        single.setCheckable(True)
        single.setChecked(self.tree.single_click_expand)
        single.toggled.connect(self._toggle_single_click)
        menu.addSeparator()
        view = self._prefs.get(VIEW_PREF) or VIEW_DEFAULT
        for key, label in ((VIEW_DEFAULT, LABELS["defaultView"]),
                           (VIEW_CURRENT_PROJECT, LABELS["currentProjectView"]),
                           (VIEW_ALL, LABELS["viewAll"])):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(view == key)
            if key == VIEW_CURRENT_PROJECT:
                action.setEnabled(self.project is not None)
            action.triggered.connect(lambda _c=False, k=key: self._set_view(k))
        customs = place_views.custom_names(self._prefs)
        if customs:
            # updateFilterViewMenu: popup_parent_directories:sep:customViews
            menu.addSeparator()
        for name in customs:
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(view == VIEW_CUSTOM_PREFIX + name)
            action.triggered.connect(lambda _c=False, k=VIEW_CUSTOM_PREFIX + name: self._set_view(k))
        menu.addSeparator()
        sort_menu = menu.addMenu(LABELS["sort"])
        for direction, label in ((SORT_NATURAL, LABELS["sortNatural"]),
                                 (SORT_ASCENDING, LABELS["sortAscending"]),
                                 (SORT_DESCENDING, LABELS["sortDescending"])):
            action = sort_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.filter_model.direction() == direction)
            action.triggered.connect(lambda _c=False, d=direction: self._set_sort(d))
        menu.addAction(LABELS["manageViews"]).triggered.connect(self.manage_views)
        # places_undo_separator, placeView_undo (cmd_placeView_undoTreeOperation)
        menu.addSeparator()
        undo = menu.addAction(LABELS["undo"])
        undo.setEnabled(self.can_undo())
        undo.triggered.connect(lambda: self.undo_requested.emit())

    def _toggle_icons(self, show):
        self._prefs.set(SHOW_ICONS_PREF, show)
        self.set_show_icons(show)

    def _toggle_single_click(self, on):
        self._prefs.set(SINGLE_CLICK_PREF, on)
        self.tree.single_click_expand = on

    def _set_view(self, view):
        self._prefs.set(VIEW_PREF, view)
        self._apply_view()

    def _set_sort(self, direction):
        self._prefs.set(SORT_PREF, direction)
        self.filter_model.set_direction(direction)

    def _show_files_context_menu(self, pos):
        menu = QMenu(self)
        self.files_context_menu.emit(menu, self.selected_paths())
        if not menu.isEmpty():
            menu.exec(self.tree.viewport().mapToGlobal(pos))
