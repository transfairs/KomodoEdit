"""The XUL <tree>s of Komodo's preference panels.

A tree's columns come from its <treecols> (hidden ones left out); a
treecol type="checkbox" is an editable check column like
koLanguageStatusTreeView's: clicking a row's box toggles it, Space and
double-click toggle the selected rows (koPrefWindow.toggleTreeItems: all
off when they're all on, else all on).

Drawn like Komodo's tree.less: header cells with the treecol color, bold
labels padded 0.5rem 4px, the check column's header a small IcoMoon
check; rows of 24px, cells with margin-left 4px and text padding-left
2px, checkboxes as Font Awesome's square/check-square at 16px in the
icon color.
"""
import os

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QWidget,
)

from qtedit import icons
from qtedit.skin import qss
from qtedit.skin.css import komodo_stylesheet

FONTAWESOME_DIR = os.path.join(icons.KOMODO_ROOT, "src", "modules", "fontawesome", "content")
ROW_HEIGHT = 24
CHECK_COLUMN_WIDTH = 31  # Komodo's fixed checkbox treecol, measured
CHECKBOX_PX = 16
CELL_IMAGE_PX = 16
CELL_IMAGE_GAP = 3  # measured: Komodo's text starts 21px after the image


def svg_icon(name, size=16, color="#ffffff"):
    """koicon://ko-svg/chrome/fontawesome/skin/<name>.svg?size=16: the
    SVG in the icon color."""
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


def _checkbox_pixmap(checked, color):
    return svg_icon("check-square" if checked else "square", CHECKBOX_PX, color).pixmap(CHECKBOX_PX, CHECKBOX_PX)


def _length(value):
    """A CSS length in px, unrounded."""
    value = value.strip()
    if value.endswith("rem"):
        return float(value[:-3]) * qss.rem_px()
    return float(value.rstrip("px") or 0)


def _rule(selector):
    return komodo_stylesheet().rule(selector)


class _Header(QHeaderView):
    def __init__(self, check_columns, parent=None, listbox=False):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._check_columns = check_columns
        self.setSectionsClickable(False)
        self.setHighlightSections(False)
        rem = qss.rem_px()
        pad = _rule("treecol label").get("padding", "0.5rem 4px").split()
        self._pad_v = qss._px(pad[0], rem)
        self._pad_h = qss._px(pad[1] if len(pad) > 1 else pad[0], rem)
        if listbox:
            # listheader {padding: 0.2rem 4px} around its label's padding
            outer = _rule("listheader").get("padding", "0.2rem 4px").split()
            self._pad_v += qss._px(outer[0], rem)
            self._pad_h += qss._px(outer[1] if len(outer) > 1 else outer[0], rem) - self._pad_h
        self._color = _rule("treecol").get("color", "#a0a0a8")
        self._background = _rule("tree:not(.bg_transparent) treecol").get("background", "#3b3b42")
        check = _rule('treecol[type="checkbox"]')
        self._check_px = qss._px(check.get("font-size", "8px"), rem)
        before = _rule('treecol[type="checkbox"]:before')
        self._check_glyph = icons.css_glyph(before.get("content", '"\\ed6f"'))
        self._check_color = before.get("color", "#ffffff")
        self._check_margin = qss._px(before.get("margin-left", "6px"), rem)

    def _label_font(self):
        font = QFont(self.font())
        font.setBold(True)
        return font

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(hint.width(), QFontMetrics(self._label_font()).height() + 2 * self._pad_v)

    def paintSection(self, painter, rect, index):
        painter.save()
        painter.fillRect(rect, QColor(self._background))
        if not self.isEnabled():
            painter.setOpacity(0.5)
        if index in self._check_columns:
            font = QFont(icons.font_family())
            font.setPixelSize(self._check_px)
            painter.setFont(font)
            painter.setPen(QColor(self._check_color))
            painter.drawText(rect.adjusted(self._pad_h + self._check_margin, 0, 0, 0),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._check_glyph)
        else:
            painter.setFont(self._label_font())
            painter.setPen(QColor(self._color))
            label = self.model().headerData(index, Qt.Orientation.Horizontal) or ""
            painter.drawText(rect.adjusted(self._pad_h, 0, -self._pad_h, 0),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), str(label))
        painter.restore()


class _Delegate(QStyledItemDelegate):
    def __init__(self, tree):
        super().__init__(tree)
        self._tree = tree
        cell = _rule("treechildren::-moz-tree-cell")
        text = _rule("treechildren::-moz-tree-cell-text")
        rem = qss.rem_px()
        self._cell_margin = qss._px(cell.get("margin-left", "4px"), rem)
        self._text_padding = qss._px(text.get("padding-left", "2px"), rem)
        if tree.listbox:
            # listitem and listcell {padding: 0.2rem 4px}
            self._cell_margin = 2 * qss._px(_rule("listcell").get("padding", "0.2rem 4px").split()[-1], rem)
            self._text_padding = 0
        selected = _rule("treechildren::-moz-tree-row(selected)")
        self._selected_background = selected.get("background", "#3f8aff")
        self._selected_color = selected.get("color", "#ffffff")
        self._color = _rule("tree:not(.bg_transparent)").get("color", "#ffffff")
        checkbox = _rule("treechildren::-moz-tree-checkbox")
        self._checkbox_margin = qss._px(checkbox.get("margin-left", "-2px"), rem)
        self._icon_color = _rule("dropmarker:before").get("color", "#ffffff")  # @icons

    def sizeHint(self, option, index):
        return QSize(super().sizeHint(option, index).width(), self._tree.row_height)

    def paint(self, painter, option, index):
        painter.save()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            painter.fillRect(option.rect, QColor(self._selected_background))
        if not self._tree.isEnabled() or not index.flags() & Qt.ItemFlag.ItemIsEnabled:
            painter.setOpacity(0.5)
        if index.column() in self._tree.check_columns:
            checked = index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
            pixmap = _checkbox_pixmap(checked, self._icon_color)
            x = (option.rect.left() + (option.rect.width() - CHECKBOX_PX) // 2
                 + self._cell_margin + self._checkbox_margin)
            y = option.rect.top() + (option.rect.height() - CHECKBOX_PX) // 2
            painter.drawPixmap(x, y, pixmap)
        else:
            text = index.data(Qt.ItemDataRole.DisplayRole) or ""
            painter.setPen(QColor(self._selected_color if selected else self._color))
            rect = option.rect.adjusted(self._cell_margin, 0, 0, 0)
            icon = index.data(Qt.ItemDataRole.DecorationRole)
            if isinstance(icon, QIcon) and not icon.isNull():
                # ::-moz-tree-image, e.g. languages.less's Language<name>
                top = rect.top() + (rect.height() - CELL_IMAGE_PX) // 2
                painter.drawPixmap(rect.left(), top, icon.pixmap(CELL_IMAGE_PX, CELL_IMAGE_PX))
                rect.setLeft(rect.left() + CELL_IMAGE_PX + CELL_IMAGE_GAP)
            rect.setLeft(rect.left() + self._text_padding)
            elided = option.fontMetrics.elidedText(str(text), self._tree.textElideMode(), rect.width())
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elided)
        painter.restore()


class PrefTree(QTreeWidget):
    """columns: [(label, is_checkbox, flex)]."""

    toggled = Signal()  # a check column changed by the user

    def __init__(self, columns, multiple=False, parent=None, listbox=False):
        """listbox: a XUL listbox's metrics (listitem, listcell and
        listheader padding) instead of a tree's."""
        super().__init__(parent)
        self.listbox = listbox
        self.row_height = ROW_HEIGHT
        if listbox:
            pad = lambda selector: _length(_rule(selector).get("padding", "0.2rem 4px").split()[0])
            line = _length(_rule("label").get("line-height", "1.5rem"))
            # Gecko adds the fractional lengths up, then truncates.
            self.row_height = int(2 * pad("listitem") + 2 * pad("listcell") + line)
            # measured: Komodo's association listbox body (no rows attribute)
            self.body_height_hint = 160
        self.check_columns = {i for i, (_label, check, _flex) in enumerate(columns) if check}
        self.setColumnCount(len(columns))
        self.setHeader(_Header(self.check_columns, self, listbox=listbox))
        self.setHeaderLabels([label for label, _check, _flex in columns])
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setUniformRowHeights(True)
        self.setAllColumnsShowFocus(True)
        self.setItemDelegate(_Delegate(self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if multiple
                              else QAbstractItemView.SelectionMode.SingleSelection)
        header = self.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(1)
        flexible = [i for i, (_l, _c, flex) in enumerate(columns) if flex]
        for i, (_label, check, _flex) in enumerate(columns):
            if check:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
                header.resizeSection(i, CHECK_COLUMN_WIDTH)
            elif i in flexible:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
        if not flexible and columns:
            header.setStretchLastSection(True)
        self.itemDoubleClicked.connect(lambda *_: self.toggle_selected())
        # Gecko's scrollbar starts below the column headers; above it the
        # header row goes on.
        corner = QWidget()
        corner.setFixedHeight(self.header().sizeHint().height())
        corner.setStyleSheet(f"background: {self.header()._background};")
        self.addScrollBarWidget(corner, Qt.AlignmentFlag.AlignTop)

    def add_row(self, values, checked=None):
        """values: the text columns' texts in order; checked: the check
        column's state."""
        item = QTreeWidgetItem()
        texts = iter(values)
        for column in range(self.columnCount()):
            if column in self.check_columns:
                item.setData(column, Qt.ItemDataRole.CheckStateRole,
                             Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            else:
                item.setText(column, str(next(texts, "")))
        self.addTopLevelItem(item)
        return item

    @staticmethod
    def is_checked(item, column):
        return item.data(column, Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked

    def set_checked(self, item, column, on):
        item.setData(column, Qt.ItemDataRole.CheckStateRole,
                     Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def toggle_selected(self):
        """koPrefWindow.toggleTreeItems."""
        if not self.check_columns:
            return
        column = min(self.check_columns)
        items = [item for item in self.selectedItems()
                 if not item.isHidden() and item.flags() & Qt.ItemFlag.ItemIsEnabled]
        if not items:
            return
        target = not all(self.is_checked(item, column) for item in items)
        for item in items:
            self.set_checked(item, column, target)
        self.toggled.emit()

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if (index.isValid() and index.column() in self.check_columns and self.isEnabled()
                and index.flags() & Qt.ItemFlag.ItemIsEnabled):
            item = self.itemFromIndex(index)
            self.set_checked(item, index.column(), not self.is_checked(item, index.column()))
            self.toggled.emit()
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space and self.check_columns:
            self.toggle_selected()
            return
        super().keyPressEvent(event)

    body_height_hint = 8 * ROW_HEIGHT  # rows="8" (the language tree's)

    def sizeHint(self):
        hint = super().sizeHint()
        header = 0 if self.isHeaderHidden() else self.header().sizeHint().height()
        return QSize(hint.width(), header + self.body_height_hint)
