"""Commando ("Go to Anything"), after src/modules/commando/content/sdk/commando.js.

A floating panel with a search box: the selected scope's handler
(commando_scopes.py) renders results for the query, Enter acts on the
selection, Right "expands" it, directory-like results are subscopes
that the search moves into. The Everything scope (the quick scope,
opened from the toolbar's notification box) searches all the others.
"""
import copy
import itertools
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QKeySequence, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from qtedit import icons
from qtedit.skin.css import load_colors
from qtedit.skin import qss

PANEL_WIDTH = 500  # #commando-panel-wrapper
BORDER = 5  # #commando-panel border: 5px solid @contrast
SEARCH_HEIGHT = 32  # #commando-search-wrapper
TOP_OFFSET = 100  # center(): 100px below the editor's top
DEFAULT_TIP = 'TIP: Hit the right arrow key to "expand" your selection'
FAVOURITES_PREF = "commando_favourites"

_uuids = itertools.count(1)


@dataclass
class Result:
    """A rendered result (the resultData of a richlistitem)."""
    id: Any
    name: str
    scope: str = ""
    description: str = ""
    description_prefix: str = ""
    icon: Optional[QIcon] = None
    small_icon: bool = False
    weight: float = 0
    is_scope: bool = False
    data: dict = field(default_factory=dict)
    allow_multi: bool = False
    allow_expand: bool = True
    command: Optional[Callable[[], None]] = None
    accesskey: str = ""
    placeholder: str = ""
    tip: str = ""
    non_interact: bool = False
    favourite: bool = False
    is_expanded: bool = False

    def tip_text(self):
        """navDown: "name - description", or the result's own tip."""
        text = self.tip or self.name
        if self.description:
            text = f"{self.name} - {self.description}"
        return text


@dataclass
class Scope:
    """registerScope's opts."""
    id: str
    name: str
    handler: Any
    icon: tuple = ("icomoon", "search3")  # koicon://ko-svg/chrome/<kind>/skin/<name>.svg
    description: str = ""
    weight: Optional[int] = None
    quickscope: bool = False
    accesskey: str = ""
    invisible: bool = False

    def qicon(self, size=16, color=None):
        return icons.ko_svg(self.icon[0], self.icon[1], size, color)


def filter_results(results, query, field_name="name"):
    """commando.filter: every word of the query in the field."""
    words = query.lower().split()
    return [r for r in results if all(w in getattr(r, field_name, "").lower() for w in words)]


def sort_results(results, by_name=False):
    """sortResult, as one stable sort: favourites first, then weight,
    then (for scopes with a sort handler) name."""
    keyed = list(enumerate(results))

    def key(item):
        index, result = item
        return (not result.favourite, -(result.weight or 0),
                result.name.lower() if by_name else "", index)
    return [r for _i, r in sorted(keyed, key=key)]


def highlight_runs(text, words):
    """(segment, matched) runs: the renderResults wordRx highlighting."""
    if not words or not text:
        return [(text, False)]
    rx = re.compile("(" + "|".join(re.escape(w) for w in words) + ")", re.IGNORECASE)
    runs = []
    pos = 0
    for match in rx.finditer(text):
        if match.start() == match.end():
            continue
        if match.start() > pos:
            runs.append((text[pos:match.start()], False))
        runs.append((match.group(0), True))
        pos = match.end()
    if pos < len(text):
        runs.append((text[pos:], False))
    return runs


class ResultDelegate(QStyledItemDelegate):
    """The tpl-co-result richlistitem, as commando.less draws it."""

    PADDING = 4
    ICON_MARGIN = 6
    ACTION_MARGIN = (6, 22)
    COG = QSize(26, 22)

    def __init__(self, commando):
        super().__init__(commando)
        self.commando = commando
        colors = load_colors()
        self.colors = colors
        rem = qss.rem_px()
        self.rem = rem
        base = QApplication.font()
        self.font = QFont(base)
        self.font.setPixelSize(round(rem))
        self.title_font = QFont(base)
        self.title_font.setPixelSize(round(rem * 1.1))
        self.strong_font = QFont(self.title_font)
        self.strong_font.setBold(True)
        self.prefix_font = QFont(self.font)
        self.prefix_font.setItalic(True)
        self.number_font = QFont(base)
        self.number_font.setPixelSize(round(rem * 1.5))
        self.desc_strong_font = QFont(self.font)
        self.desc_strong_font.setPixelSize(round(rem * 1.1))
        self.desc_strong_font.setBold(True)
        self.cog = icons.ko_svg("fontawesome", "cog", 14, colors["textbox-foreground"])

    def _line(self, font):
        return QFontMetrics(font).height()

    def sizeHint(self, option, index):
        result = index.data(Qt.ItemDataRole.UserRole)
        height = self.PADDING * 2 + max(self._line(self.title_font), 16)
        if result is not None and result.description:
            height += 2 + self._line(self.font)
        return QSize(PANEL_WIDTH, height + 1)

    def cog_rect(self, rect):
        right = rect.right() - self.ACTION_MARGIN[1]
        return QRect(right - self.COG.width(), rect.center().y() - self.COG.height() // 2,
                     self.COG.width(), self.COG.height())

    def _draw_runs(self, painter, x, y, max_x, runs, font, strong_font, color, strong_color, ascent_line):
        for text, matched in runs:
            if x >= max_x:
                break
            f = strong_font if matched else font
            metrics = QFontMetrics(f)
            width = metrics.horizontalAdvance(text)
            if x + width > max_x:
                text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max_x - x)
                width = metrics.horizontalAdvance(text)
            painter.setFont(f)
            painter.setPen(strong_color if matched else color)
            painter.drawText(x, ascent_line, text)
            x += width
        return x

    def paint(self, painter, option, index):
        result = index.data(Qt.ItemDataRole.UserRole)
        if result is None:
            return
        painter.save()
        rect = option.rect
        colors = self.colors
        selected = bool(option.state & QStyle.StateFlag.State_Selected) and not result.non_interact
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.fillRect(rect, QColor(colors["selected"] if selected else colors["textbox"]))
        if index.row() < index.model().rowCount() - 1:
            painter.fillRect(QRect(rect.left(), rect.bottom(), rect.width(), 1), QColor(colors["contrast"]))
        foreground = QColor(colors["selected-foreground"] if selected else colors["textbox-foreground"])
        faded = QColor(foreground)
        faded.setAlphaF(0.7)
        strong = foreground if selected else QColor(colors["secondary-special"])

        x = rect.left() + self.PADDING + (6 if self.commando.subscope is not None else 0)
        content_top = rect.top() + self.PADDING
        content_bottom = rect.bottom() - self.PADDING
        if not result.non_interact:
            number = QColor(foreground)
            number.setAlphaF(0.4)
            painter.setFont(self.number_font)
            painter.setPen(number)
            text = str(index.row() + 1)
            metrics = QFontMetrics(self.number_font)
            painter.drawText(QRect(x, rect.top(), metrics.horizontalAdvance(text), rect.height()),
                             Qt.AlignmentFlag.AlignCenter, text)
            x += metrics.horizontalAdvance(text)
        x += self.ICON_MARGIN
        icon_size = 14 if result.small_icon else 16
        icon = result.icon
        if result.favourite:
            icon = icons.ko_svg("fontawesome", "star", icon_size, foreground)
        if icon is not None and not icon.isNull():
            icon.paint(painter, QRect(x, rect.center().y() - icon_size // 2, icon_size, icon_size))
        x += 16 + self.ICON_MARGIN

        show_cog = (selected or hovered) and not result.non_interact
        max_x = rect.right() - self.ACTION_MARGIN[1] - self.COG.width() - self.ACTION_MARGIN[0]
        words = self.commando.query_words()
        title_line = self._line(self.title_font)
        if result.description:
            title_top = content_top
        else:
            title_top = content_top + (content_bottom - content_top - title_line) // 2
        baseline = title_top + QFontMetrics(self.title_font).ascent()
        title_max = min(max_x, x + 375)
        if result.accesskey and not words:
            end = self._draw_accesskey(painter, x, baseline, title_max, result, foreground)
        else:
            end = self._draw_runs(painter, x, baseline, title_max, highlight_runs(result.name, words),
                                  self.title_font, self.strong_font, foreground, strong, baseline)
        if result.description_prefix:
            prefix_x = end + 6
            metrics = QFontMetrics(self.prefix_font)
            text = metrics.elidedText(f"({result.description_prefix})", Qt.TextElideMode.ElideRight, 100)
            painter.setFont(self.prefix_font)
            painter.setPen(faded)
            if prefix_x < max_x:
                painter.drawText(prefix_x, baseline, text)
        if result.description:
            desc_top = title_top + title_line + 2
            desc_baseline = desc_top + QFontMetrics(self.font).ascent()
            self._draw_runs(painter, x, desc_baseline, max_x, highlight_runs(result.description, words),
                            self.font, self.desc_strong_font, faded, strong if not selected else foreground,
                            desc_baseline)
        if show_cog:
            cog = self.cog_rect(rect)
            hover_cog = self.commando.results.hover_cog == index.row()
            painter.fillRect(cog, QColor(colors["contrast-special"] if hover_cog else colors["contrast"]))
            self.cog.paint(painter, cog.adjusted(6, 4, -6, -4))
        painter.restore()

    def _draw_accesskey(self, painter, x, baseline, max_x, result, color):
        """A <description accesskey>: the access key's first occurrence
        underlined."""
        text = result.name
        metrics = QFontMetrics(self.title_font)
        painter.setFont(self.title_font)
        painter.setPen(color)
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max_x - x)
        painter.drawText(x, baseline, text)
        pos = text.lower().find(result.accesskey.lower())
        if pos >= 0:
            start = x + metrics.horizontalAdvance(text[:pos])
            width = metrics.horizontalAdvance(text[pos])
            painter.setPen(QPen(color, 1))
            painter.drawLine(start, baseline + 2, start + width, baseline + 2)
        return x + metrics.horizontalAdvance(text)


class ResultList(QListWidget):
    """#commando-results."""

    expand_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("commando-results")
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setUniformItemSizes(False)
        self.hover_cog = -1

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        delegate = self.itemDelegate()
        if index.isValid() and isinstance(delegate, ResultDelegate):
            if delegate.cog_rect(self.visualRect(index)).contains(event.position().toPoint()):
                self.setCurrentRow(index.row())
                self.expand_requested.emit(index.row())
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        delegate = self.itemDelegate()
        hover = -1
        if index.isValid() and isinstance(delegate, ResultDelegate):
            if delegate.cog_rect(self.visualRect(index)).contains(event.position().toPoint()):
                hover = index.row()
        if hover != self.hover_cog:
            self.hover_cog = hover
            self.viewport().update()
        super().mouseMoveEvent(event)


class ScopeButton(QPushButton):
    """A tpl-co-subscope / tpl-co-scopefilter button."""

    def __init__(self, text, icon=None, count=None, accesskey="", parent=None):
        super().__init__(parent)
        label = text.replace("&", "&&")
        pos = label.lower().find(accesskey.lower()) if accesskey else -1
        if pos >= 0:
            label = label[:pos] + "&" + label[pos:]
        self.setText(label if count is None else f"{count}  {label}")
        if icon is not None:
            self.setIcon(icon)
            self.setIconSize(QSize(16, 16))
        self.setToolTip(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)


class Commando(QFrame):
    """#commando-panel and the commando module's state."""

    def __init__(self, window, prefs, scopes=(), parent=None):
        super().__init__(parent or window, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("commando-panel")
        self.window = window
        self.prefs = prefs
        self.scopes = {}  # id -> Scope, in registration order
        self.scope = None  # the selected Scope
        self.subscope = None  # Result
        self.history = []  # [(subscope, query)]
        self.quick_scope = None
        self.use_quick_scope = False
        self.scope_opener = None
        self.first_show = True
        self.quick_search = False
        self.searching_uuid = None
        self.result_uuid = None
        self.prev_search_value = None
        self.results_received = 0
        self._pending = []
        self._rendered = []
        self._alt_number = ""
        self._alt_pressed = False
        self._tip_pinned = None
        self._search_done = None
        self.colors = load_colors()

        self._search_timer = QTimer(self, singleShot=True)
        self._search_timer.timeout.connect(self._run_search)
        self._render_timer = QTimer(self, singleShot=True)
        self._render_timer.timeout.connect(self._flush_results)
        self._number_timer = QTimer(self, singleShot=True)
        self._number_timer.timeout.connect(self._on_number_select)

        self._build()
        for scope in scopes:
            self.register_scope(scope)
        # The add-ons' scopes (Addon.register_scope).
        from qtedit import commando_scopes
        for scope in list(commando_scopes.ADDON_SCOPES.values()):
            if scope.id not in self.scopes:
                self.register_scope(scope)

    # -- UI -------------------------------------------------------------

    def _build(self):
        c = self.colors
        rem = qss.rem_px()
        self.setStyleSheet(
            f"QFrame#commando-panel {{ background: {c['contrast']}; border: {BORDER}px solid {c['contrast']}; }}"
            f" QWidget#commando-search-wrapper {{ background: {c['textbox']}; }}"
            f" QLineEdit#commando-search {{ background: transparent; border: 0; color: {c['textbox-foreground']};"
            f" font-size: {round(rem * 1.4)}px; padding: 0; }}"
            f" QToolButton#commando-scope {{ background: transparent; border: 0; padding: 0; }}"
            f" QToolButton#commando-scope::menu-indicator {{ image: none; width: 0; }}"
            f" QListWidget#commando-results {{ background: {c['textbox']}; border: 0; outline: 0; }}"
            f" QLabel#commando-tip {{ background: {c['contrast']}; color: {c['foreground']};"
            f" font-size: {round(rem)}px; margin-top: 4px; }}"
            f" QLabel#commando-tip[tipType=\"error\"] {{ color: {c.get('state-error', '#ff6060')}; }}"
            f" QWidget#commando-subscope-wrap QPushButton, QWidget#commando-scope-filter-wrapper QPushButton"
            f" {{ background: {c['button']}; color: {c['button-foreground']}; border: 0;"
            f" padding: 3px {round(rem * 0.5)}px; margin: 0 5px 0 0; font-size: {round(rem)}px; }}"
            f" QWidget#commando-subscope-wrap QPushButton:hover,"
            f" QWidget#commando-scope-filter-wrapper QPushButton:hover {{ background: {c['special']}; }}")
        self.setFixedWidth(PANEL_WIDTH + 2 * BORDER)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(BORDER, BORDER, BORDER, BORDER)
        layout.setSpacing(0)

        wrapper = QWidget()
        wrapper.setObjectName("commando-search-wrapper")
        wrapper.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        wrapper.setFixedHeight(SEARCH_HEIGHT)
        row = QHBoxLayout(wrapper)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.scope_button = QToolButton()
        self.scope_button.setObjectName("commando-scope")
        self.scope_button.setFixedWidth(40)
        self.scope_button.setIconSize(QSize(16, 16))
        self.scope_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.scope_menu = QMenu(self.scope_button)
        self.scope_menu.aboutToShow.connect(self._fill_scope_menu)
        self.scope_button.setMenu(self.scope_menu)
        row.addWidget(self.scope_button)
        self.search_box = QLineEdit()
        self.search_box.setObjectName("commando-search")
        self.search_box.textEdited.connect(self._on_input)
        self.search_box.installEventFilter(self)
        row.addWidget(self.search_box, 1)
        layout.addWidget(wrapper)
        layout.addSpacing(BORDER)  # border-bottom: 5px solid @contrast

        self.subscope_wrap = QWidget()
        self.subscope_wrap.setObjectName("commando-subscope-wrap")
        self.subscope_layout = QHBoxLayout(self.subscope_wrap)
        self.subscope_layout.setContentsMargins(0, 0, 0, 5)
        self.subscope_layout.setSpacing(0)
        self.subscope_wrap.hide()
        layout.addWidget(self.subscope_wrap)

        self.scope_filter = QWidget()
        self.scope_filter.setObjectName("commando-scope-filter-wrapper")
        self.scope_filter_layout = QHBoxLayout(self.scope_filter)
        self.scope_filter_layout.setContentsMargins(0, 0, 0, 5)
        self.scope_filter_layout.setSpacing(0)
        self.scope_filter.hide()
        layout.addWidget(self.scope_filter)

        self.results = ResultList()
        self.results.setItemDelegate(ResultDelegate(self))
        self.results.itemDoubleClicked.connect(lambda _item: self._on_select_result())
        self.results.itemClicked.connect(lambda _item: self._on_mouse_click())
        self.results.expand_requested.connect(lambda _row: self.expand_result())
        self.results.hide()
        layout.addWidget(self.results)

        self.tip_label = QLabel(DEFAULT_TIP)
        self.tip_label.setObjectName("commando-tip")
        self.tip_label.setWordWrap(True)
        layout.addWidget(self.tip_label)

    def _fill_scope_menu(self):
        menu = self.scope_menu
        menu.clear()
        color = self.colors["textbox-foreground"]
        for scope in self.sorted_scopes():
            action = menu.addAction(scope.qicon(16, color), scope.name)
            keys = self._scope_keys(scope.id)
            if keys:
                action.setShortcut(QKeySequence(keys))
                action.setShortcutVisibleInContextMenu(True)
            action.setCheckable(True)
            action.setChecked(scope is self.scope)
            action.triggered.connect(lambda _c=False, s=scope.id: self._on_change_scope(s))
        menu.addSeparator()
        menu.addAction("Clear Cache", self.clear_cache)
        menu.addAction("Preferences", self._open_prefs)

    def _scope_keys(self, scope_id):
        keys = getattr(self.window, "command_keys", None)
        return keys(f"cmd_{scope_id}") if keys else ""

    def _open_prefs(self):
        self.hide()
        opener = getattr(self.window, "open_preferences", None)
        if opener:
            opener("commandoItem")

    # -- scopes ---------------------------------------------------------

    def register_scope(self, scope):
        self.scopes[scope.id] = scope
        if scope.quickscope:
            self.quick_scope = scope.id
        if not scope.accesskey:
            used = {s.accesskey.upper() for s in self.scopes.values() if s is not scope}
            for ch in scope.name:
                if ch.upper() not in used and ch.strip():
                    scope.accesskey = ch.upper()
                    break
        if self.scope is None or self.sorted_scopes()[0] is scope:
            self._select_scope(scope.id)

    def unregister_scope(self, scope_id):
        """commando unregisterScope."""
        scope = self.scopes.pop(scope_id, None)
        if scope is None:
            return
        if self.quick_scope == scope_id:
            self.quick_scope = None
        if self.scope is scope:
            self.scope = None
            if self.isVisible():
                self.hide()
            remaining = self.sorted_scopes()
            if remaining:
                self._select_scope(remaining[0].id)

    def sorted_scopes(self):
        """The scope menulist's order: weighted scopes first, then by name."""
        return sorted(self.scopes.values(),
                      key=lambda s: (-(s.weight or 0), s.name.lower()))

    def _select_scope(self, scope_id):
        scope = self.scopes.get(scope_id)
        if scope is None:
            return
        self.scope = scope
        self.scope_button.setIcon(scope.qicon(16, self.colors["textbox-foreground"]))
        self.scope_button.setToolTip(scope.name)

    def select_scope(self, scope_id, callback=None):
        self._select_scope(scope_id)
        self.history = []
        self.stop()
        self.empty()
        self.set_subscope(None, True, callback)

    def _on_change_scope(self, scope_id):
        self.select_scope(scope_id)
        self.search_box.setFocus()

    def handler(self, scope=None):
        return (scope or self.scope).handler

    # -- show / hide ----------------------------------------------------

    def isOpen(self):
        return self.isVisible()

    def toggle(self, scope=None):
        if self.isVisible() and (not scope or scope == self.scope_opener):
            self.hide()
            return
        self.show_commando(scope)

    def show_commando(self, scope=None, quick=None):
        box = self._notify_widget()
        if quick is None:
            quick = box is not None and box.isVisible()
        self.quick_search = quick
        if not scope or scope == self.quick_scope:
            self.use_quick_scope = True
        preserve = self.prefs.get("commando_preserve_query", True)
        scope_changed = False
        if scope and (scope != self.scope_opener or not preserve):
            scope_changed = True
            self.select_scope(scope)
        elif not scope and self.quick_scope and self.scope_opener and not preserve:
            scope_changed = True
            self.select_scope(self.quick_scope)
        self.scope_opener = scope
        self.adjustSize()
        self.move(self._position())
        self.show()
        self.raise_()
        self.activateWindow()
        self.search_box.setFocus()
        self.tip()
        dirty = getattr(self.handler(), "is_dirty", lambda: False)()
        if scope_changed or self.first_show or dirty:
            self.first_show = False
            self.search()
        self.search_box.selectAll()

    def _notify_widget(self):
        toolbar = getattr(self.window, "_toolbar", None)
        return getattr(toolbar, "notification_box", None)

    def _position(self):
        """center(): under the notification widget for a quick search
        (centered on it, or right-aligned in the classic layout), else
        100px below the top of the editor area, centered on it."""
        width = self.width()
        box = self._notify_widget()
        if self.quick_search and box is not None and box.isVisible():
            top_left = box.mapToGlobal(QPoint(0, 0))
            if self.prefs.get("ui.classic.toolbar", False):
                left = top_left.x() + box.width() - width
            else:
                left = top_left.x() + box.width() // 2 - width // 2
            return QPoint(left, top_left.y())
        anchor = getattr(self.window, "_editor_deck", None) or self.window
        top_left = anchor.mapToGlobal(QPoint(0, 0))
        return QPoint(top_left.x() + anchor.width() // 2 - width // 2, top_left.y() + TOP_OFFSET)

    def hideEvent(self, event):
        self.stop()
        self.use_quick_scope = False
        super().hideEvent(event)
        focus = getattr(self.window, "_return_focus_to_editor", None)
        if focus is not None and self.window.isActiveWindow():
            focus()

    def center(self):
        if self.isVisible():
            self.adjustSize()
            self.move(self._position())

    # -- search ---------------------------------------------------------

    def search_value(self):
        return self.search_box.text()

    def query_words(self):
        return self.search_box.text().split()

    def _on_input(self, _text):
        if self.isVisible():
            self.search()

    def search(self, value=None, callback=None, no_delay=False):
        """commando.search: after commando_search_delay, the scope's
        onSearch (or expandSearch for an expanded result). Returns the
        search's uuid."""
        if value is not None:
            self.search_box.setText(value)
        self.stop()
        self._search_done = callback
        self._search_uuid_next = next(_uuids)
        delay = 0 if no_delay else int(self.prefs.get("commando_search_delay", 50))
        self._search_timer.start(delay)
        return self._search_uuid_next

    def _run_search(self):
        uuid = self._search_uuid_next
        value = self.search_box.text()
        self.searching_uuid = uuid
        self.prev_search_value = value
        callback = self._search_done

        def done():
            if callback:
                callback()
            self._on_search_complete(uuid)

        subscope = self.subscope
        if subscope is not None and subscope.is_expanded:
            self.expand_search(value, uuid, done)
        else:
            self.handler().search(self, value, uuid, done)

    def re_search(self):
        query = self.prev_search_value
        self.stop()
        self.search(query)

    def _on_search_complete(self, uuid):
        if self.searching_uuid != uuid:
            return
        if self._render_timer.isActive():
            self._flush_results()
        if self.result_uuid != uuid or self.results_received == 0:
            self.render_results([Result(id="", name="No Results", non_interact=True,
                                        allow_expand=False)], uuid, no_delay=True)

    def stop(self):
        self.prev_search_value = None
        self.searching_uuid = None
        self._search_timer.stop()
        self._render_timer.stop()
        self._pending = []

    def empty(self):
        self.results.clear()
        self._rendered = []
        self.results.hide()
        self.scope_filter.hide()

    def clear(self, callback=None):
        self.search_box.setText("")
        self.stop()
        self.empty()
        self.search("", callback or (lambda: None))

    def render_result(self, result, uuid):
        self.render_results([result], uuid)

    def render_results(self, results, uuid, no_delay=False):
        """renderResults: results of the current search, batched for
        commando_result_render_delay before they are drawn."""
        if not results:
            return
        if uuid != self.searching_uuid:
            return
        if self.result_uuid != uuid:
            self.result_uuid = uuid
            self.results_received = 0
            self._rendered = []
            self._pending = []
        if not (len(results) == 1 and results[0].non_interact):
            self.results_received += len(results)
        self._pending.extend(results)
        if no_delay:
            self._flush_results()
        elif not self._render_timer.isActive():
            self._render_timer.start(int(self.prefs.get("commando_result_render_delay", 50)))

    def _flush_results(self):
        self._render_timer.stop()
        favourites = set(self.prefs.get(FAVOURITES_PREF) or [])
        for result in self._pending:
            if str(result.id) in favourites:
                result.favourite = True
            if result.description and len(result.description) > 300:
                result.description = result.description[:300] + " [..]"
        rendered = self._rendered + self._pending
        self._pending = []
        rendered = [r for r in rendered if not r.non_interact] or rendered[-1:]
        rendered = sort_results(rendered, getattr(self.handler(), "sort_by_name", False))
        max_results = int(self.prefs.get("commando_search_max_results", 50))
        rendered = rendered[:max_results]
        self._rendered = rendered
        self.results.clear()
        for result in rendered:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, result)
            if result.non_interact:
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.results.addItem(item)
        self.results.setCurrentRow(0)
        self.results.scrollToTop()
        self._fit_results()
        self.results.show()
        self.render_scope_filters()
        self.tip()
        self.center()

    def _fit_results(self):
        screen = self.screen() or QApplication.primaryScreen()
        max_height = screen.availableGeometry().height() // 2 if screen else 600
        height = sum(self.results.sizeHintForRow(i) for i in range(self.results.count()))
        height = max(100, height)  # min-height: 100px
        self.results.setFixedHeight(min(max_height, height + 2 * self.results.frameWidth()))

    def render_scope_filters(self):
        layout = self.scope_filter_layout
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        if self.scope is None or not self.scope.quickscope:
            self.scope_filter.hide()
            return
        counts = {}
        for result in self._rendered:
            if result.scope and result.scope in self.scopes and not self.scopes[result.scope].quickscope:
                counts[result.scope] = counts.get(result.scope, 0) + 1
        if not counts:
            self.scope_filter.hide()
            return
        max_results = int(self.prefs.get("commando_search_max_results", 50))
        for scope_id, count in counts.items():
            scope = self.scopes[scope_id]
            label = f"{max_results}+" if count == max_results else str(count)
            button = ScopeButton(scope.name, scope.qicon(16, self.colors["textbox-foreground"]), label,
                                 accesskey=scope.accesskey)
            button.clicked.connect(lambda _c=False, s=scope_id: self._on_command_filter(s))
            layout.addWidget(button)
        layout.addStretch(1)
        self.scope_filter.show()

    def _on_command_filter(self, scope_id):
        value = self.search_value()
        self.scope_filter.hide()
        self.select_scope(scope_id, lambda: None)
        self.search(value, lambda: None, True)
        self.search_box.setFocus()

    # -- subscopes ------------------------------------------------------

    def show_subscope(self, scope_id, *ids):
        """showSubscope: Commando at this scope, entering the results with
        these ids one after another; a callable ends the chain."""
        pending = list(ids)
        delay = int(self.prefs.get("commando_result_render_delay", 0)) + 10

        def select_next():
            def pick():
                if not pending:
                    return
                subscope_id = pending.pop(0)
                if callable(subscope_id):
                    subscope_id()
                    return
                if self._render_timer.isActive():
                    self._flush_results()
                for result in self._rendered:
                    if result.id == subscope_id:
                        if result.is_scope:
                            self.set_subscope(result, True, select_next)
                        return
            QTimer.singleShot(delay, pick)

        self.show_commando(scope_id)
        self.select_scope(scope_id, select_next)

    def set_subscope(self, subscope=None, record=True, callback=None):
        if subscope is not None and subscope.scope not in self.scopes:
            return False
        self.search_box.setPlaceholderText("")
        if subscope is not None:
            if self.subscope is not None and subscope.id == self.subscope.id \
                    and subscope.is_expanded == self.subscope.is_expanded:
                return False
            if self.subscope is not None and record:
                self.history.append((self.subscope, self.prev_search_value))
            self.search_box.setPlaceholderText(subscope.placeholder or "")
        self.subscope = subscope
        self.clear(callback)
        self.render_subscopes()
        return True

    def render_subscopes(self):
        layout = self.subscope_layout
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        scope = self.scope
        if scope.quickscope and self.subscope is None:
            self.subscope_wrap.hide()
            return
        color = self.colors["textbox-foreground"]
        entries = [("Go", icons.ko_svg("fontawesome", "search", 16, color), None, "")]
        if not scope.quickscope:
            entries.append((scope.name, scope.qicon(16, color), ("scope", scope.id), scope.accesskey))
        for index, (subscope, _query) in enumerate(self.history):
            entries.append((subscope.name, self._subscope_icon(subscope), ("history", index), ""))
        if self.subscope is not None and scope.id != getattr(self.subscope, "id", None):
            entries.append((self.subscope.name, self._subscope_icon(self.subscope), None, ""))
        for name, icon, target, accesskey in entries:
            button = ScopeButton(name, icon, accesskey=accesskey)
            if name == "Go":
                target = ("quick", None)
            button.clicked.connect(lambda _c=False, t=target: self._on_command_subscope(t))
            layout.addWidget(button)
        layout.addStretch(1)
        self.subscope_wrap.show()

    def _subscope_icon(self, subscope):
        if subscope.favourite:
            return icons.ko_svg("fontawesome", "star", 16, self.colors["textbox-foreground"])
        return subscope.icon

    def _on_command_subscope(self, target):
        if target is None:
            return  # clicking the tail does nothing
        kind, value = target
        if kind == "quick":
            if self.quick_scope:
                self.select_scope(self.quick_scope)
        elif kind == "scope":
            self.select_scope(value)
        else:
            subscope, _query = self.history[value]
            self.history = self.history[:value]
            self.set_subscope(subscope, False)
            self.search()
        self.search_box.setFocus()

    def nav_back(self):
        if self.subscope is None and self.quick_scope and self.use_quick_scope \
                and self.quick_scope != self.scope.id:
            self.select_scope(self.quick_scope)
            return True
        if self.subscope is None:
            return False
        if not self.history:
            self.set_subscope(None)
            self.clear()
        else:
            subscope, _query = self.history.pop()
            self.set_subscope(subscope, False)
            self.search()
        return True

    # -- selection ------------------------------------------------------

    def selected_results(self):
        rows = sorted(self.results.row(item) for item in self.results.selectedItems())
        results = [self.results.item(row).data(Qt.ItemDataRole.UserRole) for row in rows]
        return [r for r in results if not r.non_interact]

    def selected_result(self):
        item = self.results.currentItem()
        if item is None or not item.isSelected():
            selected = self.selected_results()
            return selected[0] if selected else None
        result = item.data(Qt.ItemDataRole.UserRole)
        return None if result.non_interact else result

    def _on_select_result(self):
        selected = self.selected_results()
        if selected:
            self.select_results(selected)

    def select_results(self, selected):
        first = selected[0]
        if len(selected) == 1 and first.is_scope:
            if not self.set_subscope(first):
                self.clear()
            return
        if len(selected) > 1:
            selected = [r for r in selected if r.allow_multi]
        remaining = []
        for result in selected:
            if result.command is not None:
                result.command()
            else:
                remaining.append(result)
        if remaining:
            self.handler().select(self, remaining)

    def expand_result(self, result=None):
        result = result or self.selected_result()
        if result is None or not result.allow_expand:
            return
        expanded = copy.copy(result)
        expanded.is_expanded = True
        self.set_subscope(expanded)

    def expand_search(self, query, uuid, done):
        """Open and (Un-)Favourite, plus the scope's onExpandSearch."""
        subscope = self.subscope
        favourites = list(self.prefs.get(FAVOURITES_PREF) or [])

        def open_():
            subscope.is_expanded = False
            self.select_results([subscope])

        def favourite(on):
            ids = [f for f in favourites if f != str(subscope.id)]
            if on:
                ids.append(str(subscope.id))
            subscope.favourite = on
            self.prefs.set(FAVOURITES_PREF, ids)
            self.re_search()

        results = [Result(id="open", name="Open", weight=50, allow_expand=False, command=open_)]
        if str(subscope.id) not in favourites:
            results.append(Result(id="favourite", name="Favourite", weight=40, allow_expand=False,
                                  command=lambda: favourite(True)))
        else:
            results.append(Result(id="unfavourite", name="Un-Favourite", weight=40, allow_expand=False,
                                  command=lambda: favourite(False)))
        for result in results:
            result.scope = subscope.scope
        results = filter_results(results, query)
        self.render_results(results, uuid)
        handler = self.handler(self.scopes.get(subscope.scope))
        expand = getattr(handler, "expand_search", None)
        if expand is None or expand(self, query, uuid, done) is False:
            done()

    def clear_cache(self):
        for scope in self.scopes.values():
            clear = getattr(scope.handler, "clear_cache", None)
            if clear:
                clear()
        self.tip("Cache Cleared")
        self.re_search()
        self.search_box.setFocus()

    def prompt(self, message, label="", value=""):
        """commando.prompt: a prompt dialog over the panel (which, as a
        popup, closes for it and is shown again afterwards)."""
        from qtedit.dialogs import prompt
        text = (message + "\n\n" + label) if message and label else (message or label)
        answer = prompt(text, value or "", parent=self.window)
        self.adjustSize()
        self.move(self._position())
        self.show()
        self.activateWindow()
        self.search_box.setFocus()
        return answer

    # -- tips -----------------------------------------------------------

    def tip(self, message=None, kind="normal"):
        if self._tip_pinned:
            message = self._tip_pinned
        self.tip_label.setProperty("tipType", kind)
        self.tip_label.style().unpolish(self.tip_label)
        self.tip_label.style().polish(self.tip_label)
        self.tip_label.setText(message or DEFAULT_TIP)

    def pin_tip(self, message):
        self._tip_pinned = message
        self.tip()

    def unpin_tip(self):
        self._tip_pinned = None

    def _on_mouse_click(self):
        selected = self.results.selectedItems()
        if len(selected) > 1:
            results = [i.data(Qt.ItemDataRole.UserRole) for i in selected]
            files = [r for r in results if r.allow_multi]
            others = len(results) - len(files)
            self.tip(f"Selected {len(files)} file{'' if len(files) == 1 else 's'}; "
                     f"ignoring {others} folder{'' if others == 1 else 's'}")
        else:
            result = self.selected_result()
            if result is not None:
                self.tip(result.tip_text())
        self.search_box.setFocus()

    # -- keyboard -------------------------------------------------------

    def nav(self, step, append=False):
        count = self.results.count()
        if not count:
            return
        rows = sorted(self.results.row(i) for i in self.results.selectedItems())
        if append and rows:
            row = rows[-1] if step > 0 else rows[0]
            current = self.results.item(row).data(Qt.ItemDataRole.UserRole)
            sibling_row = row + step
            sibling = self.results.item(sibling_row) if 0 <= sibling_row < count else None
            sibling_data = sibling.data(Qt.ItemDataRole.UserRole) if sibling else None
            if sibling and current.allow_multi and sibling_data.allow_multi:
                sibling.setSelected(True)
                self.results.scrollToItem(sibling)
                self.tip(f"Selected {len(self.results.selectedItems())} items")
            else:
                tip = "Cannot expand selection to item meant for single selection only"
                if len(rows) > 1 and current.allow_multi:
                    tip += f", selected {len(rows)} items"
                self.tip(tip)
            return
        row = self.results.currentRow()
        if rows:
            row = rows[-1] if step > 0 else rows[0]
        row = (row + step) % count
        self.results.setCurrentRow(row)
        self.results.scrollToItem(self.results.item(row))
        result = self.results.item(row).data(Qt.ItemDataRole.UserRole)
        self.tip(result.tip_text())

    def eventFilter(self, obj, event):
        if obj is self.search_box:
            if event.type() == QEvent.Type.KeyPress:
                if self._on_key_nav(event):
                    return True
            elif event.type() == QEvent.Type.KeyRelease:
                if self._on_key_up(event):
                    return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if not self._on_key_nav(event):
            super().keyPressEvent(event)

    def _on_key_nav(self, event):
        key = event.key()
        mods = event.modifiers()
        box = self.search_box
        handled = False
        if key == Qt.Key.Key_Escape:
            if self.search_value() != "":
                self.clear()
            elif self.subscope is not None:
                self.nav_back()
            elif self.quick_scope and self.use_quick_scope and self.quick_scope != self.scope.id:
                self.select_scope(self.quick_scope)
            else:
                self.hide()
            handled = True
        elif key in (Qt.Key.Key_Backspace, Qt.Key.Key_Left):
            if not box.hasSelectedText() and box.cursorPosition() == 0:
                self.nav_back()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._on_select_result()
            handled = True
        elif key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self._on_tab()
            handled = True
        elif key == Qt.Key.Key_Down:
            self.nav(1, bool(mods & Qt.KeyboardModifier.ShiftModifier))
            handled = True
        elif key == Qt.Key.Key_Up:
            if mods & Qt.KeyboardModifier.ControlModifier:
                self.nav_back()
            else:
                self.nav(-1, bool(mods & Qt.KeyboardModifier.ShiftModifier))
            handled = True
        elif key == Qt.Key.Key_Right:
            if not box.hasSelectedText() and box.cursorPosition() >= len(box.text()):
                self.expand_result()
                handled = True
        elif key == Qt.Key.Key_Alt:
            self._alt_pressed = True

        number_nav = bool(self.prefs.get("commando_navigate_by_number", True)) and not self.prev_search_value
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        if Qt.Key.Key_0 <= key <= Qt.Key.Key_9 and (number_nav or alt):
            self._alt_number += chr(key)
            handled = True
            if number_nav and not alt:
                self._number_timer.start(int(self.prefs.get("commando_number_select_delay", 200)))
        elif key != Qt.Key.Key_Alt:
            self._alt_number = ""
        if alt and key not in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
                self._on_accesskey(chr(key))
                handled = True
        return handled

    def _on_key_up(self, event):
        if event.key() == Qt.Key.Key_Alt and self._alt_pressed:
            self._alt_pressed = False
            self._on_number_select()
            return True
        return False

    def _on_number_select(self):
        if self._alt_number and self.results.isVisible():
            index = int(self._alt_number) - 1
            if 0 <= index < self.results.count():
                self.results.setCurrentRow(index)
                self._on_select_result()
        self._alt_number = ""

    def _on_accesskey(self, key):
        """onAccessKeySelect: the first visible element with that key."""
        for wrap in (self.subscope_wrap, self.scope_filter):
            if not wrap.isVisible():
                continue
            for button in wrap.findChildren(QPushButton):
                if not button.isHidden() and f"&{key.lower()}" in button.text().lower():
                    button.click()
                    return
        for row in range(self.results.count()):
            result = self.results.item(row).data(Qt.ItemDataRole.UserRole)
            if result.accesskey and result.accesskey.upper() == key.upper():
                self.results.setCurrentRow(row)
                self._on_select_result()
                return

    def _on_tab(self):
        selected = self.selected_result()
        if selected is None:
            return
        if selected.is_scope:
            self.set_subscope(selected)
        else:
            self.search_box.setText(str(selected.id))
