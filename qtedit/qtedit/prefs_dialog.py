"""Komodo's Preferences window (pref/pref.xul, pref.js, koPrefWindow.js).

The category tree and every panel come from Komodo's own XUL (see
prefs_panels.py). As in Komodo, panels edit a copy: OK and Apply write
the changed prefs, Cancel drops them.
"""
import os
import re

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QStyle,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qtedit import icons
from qtedit.places import KoTreeDelegate
from qtedit.prefs import get_global_prefs
from qtedit.prefs_panels import Panel, load_ui, node_text, transparent
from qtedit.skin.css import komodo_stylesheet

PREF_WINDOW_LESS = os.path.join(icons.KOMODO_ROOT, "src", "chrome", "komodo", "skin", "prefs",
                                "pref-window.less")
FONTAWESOME_DIR = os.path.join(icons.KOMODO_ROOT, "src", "modules", "fontawesome", "content")
_ROW_HEIGHT_RE = re.compile(r"#prefWindow\s*\{.*?::-moz-tree-row\s*\{\s*height:\s*(\d+)px", re.S)
_ICON_RE = re.compile(r"moz-tree-cell\((\w+)\)\s*\{\s*background-image:\s*url\(\"koicon://ko-svg/"
                      r"chrome/fontawesome/skin/([\w-]+)\.svg")
URL_ROLE = Qt.ItemDataRole.UserRole


def _pref_window_less():
    try:
        with open(PREF_WINDOW_LESS, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def category_icons():
    """pref-window.less: tree item id -> FontAwesome icon name."""
    return dict(_ICON_RE.findall(_pref_window_less()))


def category_row_height(default=24):
    match = _ROW_HEIGHT_RE.search(_pref_window_less())
    return int(match.group(1)) if match else default


def svg_icon(name, size=16, color="#ffffff"):
    """koicon://ko-svg/...?size=16: the SVG in the icon color."""
    path = os.path.join(FONTAWESOME_DIR, f"{name}.svg")
    renderer = QSvgRenderer(path)
    if not renderer.isValid():
        return QIcon()
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor(color))
    painter.end()
    return QIcon(pixmap)


class PrefsTreeDelegate(KoTreeDelegate):
    """#prefWindow's category tree: the 16px icon is the cell's background
    (`background-position: 16px`) and the text is padded past it
    (`padding-left: 18px`); child rows have no icon and are shifted by
    `margin-left: 16px` instead. Offsets measured in Komodo 12.10: twisty
    glyph centred at 11.5px, icon at 20px, text at 40px; a child's text
    at 52px. Containers' labels are dimmed (-moz-tree-cell-text(container))."""

    TWISTY_X = 4
    IMAGE_X = 20
    IMAGE = 16
    TEXT_X = 40
    CHILD_TEXT_X = 36  # plus 16px per level

    def __init__(self, view):
        super().__init__(view)
        self.row_height = category_row_height()

    def paint(self, painter, option, index):
        painter.save()
        rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            painter.fillRect(rect, self._selected_bg)
        container = index.model().hasChildren(index)
        depth = self.depth(index)
        if container:
            painter.drawPixmap(self.twisty_rect(rect, index).topLeft(),
                               self._twisty[self._view.isExpanded(index)])
        if depth == 0:
            icon = index.data(Qt.ItemDataRole.DecorationRole)
            if isinstance(icon, QIcon) and not icon.isNull():
                top = rect.top() + (rect.height() - self.IMAGE) // 2
                icon.paint(painter, QRect(rect.left() + self.IMAGE_X, top, self.IMAGE, self.IMAGE))
            x = rect.left() + self.TEXT_X
        else:
            x = rect.left() + self.CHILD_TEXT_X + depth * self.INDENT
        painter.setFont(option.font)
        painter.setPen(self._container_color if container and not selected else self._text_color)
        text_rect = QRect(x, rect.top(), rect.right() - x, rect.height())
        text = painter.fontMetrics().elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "",
                                                Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()


class PrefsTree(QTreeWidget):
    """The category tree: rows painted by PrefsTreeDelegate, Qt's branch
    area unused; clicking a twisty toggles its row."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setIndentation(0)
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.delegate = PrefsTreeDelegate(self)
        self.setItemDelegate(self.delegate)

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if (index.isValid() and event.button() == Qt.MouseButton.LeftButton
                and self.model().hasChildren(index)):
            twisty = self.delegate.twisty_rect(self.visualRect(index), index).adjusted(-4, -4, 4, 4)
            if twisty.contains(event.position().toPoint()):
                self.setExpanded(index, not self.isExpanded(index))
                return
        super().mousePressEvent(event)


class PreferencesDialog(QDialog):
    def __init__(self, parent=None, prefs=None):
        super().__init__(parent)
        self.setObjectName("prefWindow")
        self.setWindowTitle("Preferences")
        self.resize(700, 700)  # pref.xul width/height
        self._prefs = prefs if prefs is not None else get_global_prefs()
        self._panels = {}  # url -> Panel
        ui = load_ui()
        self._texts = {url: node_text(node).lower() for url, node in ui["panels"].items()}

        self.filter = QLineEdit()
        self.filter.setObjectName("pref-filter-textbox")
        self.filter.setPlaceholderText("")
        self.filter.setClearButtonEnabled(True)
        # <textbox type="search">: the .textbox-search-icons glyph.
        css = komodo_stylesheet()
        search = css.rule(".textbox-search-icons")
        glyph = icons.css_glyph(css.value(".textbox-search-icons:before", "content", '"\\f002"'))
        self.filter.addAction(
            icons.glyph(glyph, 16, QColor(css.value(".textbox-search-icons:before", "color", "#ffffff")),
                        font_px=int(search.get("font-size", "14px").rstrip("px"))),
            QLineEdit.ActionPosition.TrailingPosition)
        self.filter.setToolTip("Filter the preference categories")
        self.filter.textChanged.connect(self._apply_filter)

        self.tree = PrefsTree()
        self.tree.setObjectName("prefsTree")
        icon_names = category_icons()
        self._add_items(self.tree.invisibleRootItem(), ui["tree"], icon_names)
        self.tree.currentItemChanged.connect(self._switch_page)

        left = transparent(QWidget())
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(1)
        left_layout.addWidget(self.filter)
        left_layout.addWidget(self.tree, 1)

        self.stack = transparent(QStackedWidget())
        self.help_button = QPushButton("&Help")
        self.help_button.setEnabled(False)  # Komodo's online help isn't wired
        ok = QPushButton("OK")
        ok.setDefault(True)
        cancel = QPushButton("Cancel")
        apply = QPushButton("Apply")
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        apply.clicked.connect(self.apply)
        buttons = QHBoxLayout()
        buttons.addWidget(self.help_button)
        buttons.addStretch(1)
        for button in (ok, cancel, apply):
            button.setAutoDefault(False)
            buttons.addWidget(button)

        right = transparent(QWidget())
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(self.stack, 1)
        right_layout.addLayout(buttons)

        splitter = transparent(QSplitter())
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([219, 463])
        layout = QHBoxLayout(self)
        # Measured in Komodo 12.10: the tree 6px from the window's edge,
        # a panel's content 15px right of the splitter.
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(splitter)
        self.stack.setContentsMargins(15, 0, 0, 0)

        first = self.tree.topLevelItem(0)
        if first is not None:
            self.tree.setCurrentItem(first)
        self.tree.setFocus()

    def _add_items(self, parent, entries, icon_names):
        for entry in entries:
            if entry.get("hidden"):
                continue
            item = QTreeWidgetItem(parent, [entry["label"]])
            item.setData(0, URL_ROLE, entry.get("url"))
            item.setData(0, Qt.ItemDataRole.UserRole + 1, entry.get("id"))
            name = icon_names.get(entry.get("id") or "")
            if name:
                item.setIcon(0, svg_icon(name))
            self._add_items(item, entry.get("children", []), icon_names)

    def item_for(self, item_id):
        """The tree item with this Komodo id (e.g. "editorItem")."""
        for item in self._items():
            if item.data(0, Qt.ItemDataRole.UserRole + 1) == item_id:
                return item
        return None

    def show_panel(self, item_id):
        """prefs_doGlobalPrefs(panel): open on a given category."""
        item = self.item_for(item_id)
        if item is not None:
            self.tree.setCurrentItem(item)

    def _items(self):
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            item = stack.pop(0)
            yield item
            stack[0:0] = [item.child(i) for i in range(item.childCount())]

    def panel(self, url):
        """The panel for a URL, built and loaded on first use."""
        panel = self._panels.get(url)
        if panel is None:
            panel = Panel(url)
            panel.load(self._prefs)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            transparent(scroll)
            transparent(scroll.viewport())
            scroll.setWidget(panel)
            self.stack.addWidget(scroll)
            self._panels[url] = panel
        return panel

    def _switch_page(self, item, _previous=None):
        if item is None:
            return
        url = item.data(0, URL_ROLE)
        if url:
            self.stack.setCurrentWidget(self.panel(url).parentWidget().parentWidget())

    def _apply_filter(self, text):
        """koFilteredPrefTree: keep the categories whose panel mentions
        every word typed (and their parents)."""
        words = text.lower().split()
        for item in self._items():
            item.setHidden(False)
        if not words:
            return

        def matches(item):
            haystack = item.text(0).lower() + " " + self._texts.get(item.data(0, URL_ROLE), "")
            return all(w in haystack for w in words)

        def visit(item):
            child_visible = False
            for i in range(item.childCount()):
                child_visible |= visit(item.child(i))
            visible = matches(item) or child_visible
            item.setHidden(not visible)
            if child_visible:
                item.setExpanded(True)
            return visible
        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i))
        current = self.tree.currentItem()
        if current is None or current.isHidden():
            first = next((i for i in self._items() if not i.isHidden()), None)
            if first is not None:
                self.tree.setCurrentItem(first)

    def changes(self):
        result = {}
        for panel in self._panels.values():
            result.update(panel.changes(self._prefs))
        return result

    def apply(self):
        """doApply: write the changed prefs."""
        for name, value in self.changes().items():
            self._prefs.set(name, value)
        for panel in self._panels.values():
            panel.load(self._prefs)

    def accept(self):
        self.apply()
        super().accept()
