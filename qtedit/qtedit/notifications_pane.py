"""The Notifications widget in the bottom pane (notifications-widget,
chrome/komodo/content/notifications/notificationsWidget.{xul,js} and
notification.xml): the session's notifications (notify.notifications()),
oldest first, at most notifications.ui.maxItems (50).

Each row has the severity icon, the text (summary: description), the
progress, the tags and the time; one with details opens to show them
(the first 10 and last 30 lines of long ones). The filter field matches
the text or a tag prefix of any word; the error/warning/info toggles
limit the severities when any is on, the progress toggle to unfinished
tasks. Copy (Ctrl+C, context menu) copies the selected notifications
with their time right-aligned to 80 columns and the details indented;
Left/Right/Return close, open or toggle the selected ones.
"""
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QLineEdit, QMenu,
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from qtedit import icons, notify
from qtedit.prefs import get_global_prefs
from qtedit.skin.css import komodo_stylesheet, load_colors

WIDGET_ID = "notifications-widget"
LABEL = "Notifications"
MAX_ITEMS_PREF = "notifications.ui.maxItems"
FILTER_EMPTY = "Filter messages"
_FILTERS = (
    ("error", notify.P_ERROR, "Toggle whether errors are shown", "state-error"),
    ("warning", notify.P_WARNING, "Toggle whether warnings are shown", "state-warning"),
    ("info", notify.P_INFO, "Toggle whether informational messages are shown", "state-info"),
)
PROGRESS_TOOLTIP = "Toggle whether to limit to in-progress tasks"
TYPES = {notify.P_INFO: "info", notify.P_WARNING: "warning", notify.P_ERROR: "error"}
CHUNK_START, CHUNK_END, CHUNK_SKIP_MIN = 10, 30, 10
TEXT_COL, PROGRESS_COL, TAGS_COL, TIME_COL = range(4)


def _glyph(name, color):
    content = komodo_stylesheet().value(f"#notificationWidget #filter-{name}:before", "content")
    return icons.glyph(icons.css_glyph(content) if content else "?", 16, QColor(color))


def detail_text(details):
    """notification.xml's details setter: long details are cut."""
    lines = details.split("\n")
    if len(lines) > CHUNK_START + CHUNK_END + CHUNK_SKIP_MIN:
        filler = (f"(...{len(lines) - CHUNK_START - CHUNK_END} more lines; "
                  "copy to clipboard to view full text...)")
        lines = lines[:CHUNK_START] + [filler] + lines[-CHUNK_END:]
    return "\n".join(lines)


def search_text(text):
    return "".join(c for c in text.lower() if c.isalnum() or c == "_")


def matches(notification, search, severities, progress_only):
    """NotificationsWidgetController.shouldShowItem."""
    if severities and notification.severity not in severities:
        return False
    if progress_only and not notification.in_progress():
        return False
    wanted = search_text(search)
    if wanted:
        if wanted in search_text(notification.text()):
            return True
        words = [w for w in "".join(c if c.isalnum() or c == "_" else " " for c in search.lower()).split()]
        for word in words:
            for tag in notification.tags:
                if search_text(tag)[:len(word)] == word:
                    return True
        return False
    return True


def copy_text(notifications):
    """notificationsController.do_cmd_copy for selected notifications."""
    entries = []
    for item in notifications:
        stamp = time.strftime("%a %b %d %Y %H:%M:%S", time.localtime(item.time))
        entry = [item.text(), stamp.rjust(80)]
        if item.details:
            entry += ["  " + line for line in item.details.split("\n")]
        entries.append("\n".join(entry))
    return ("\n" + "-" * 80 + "\n").join(entries)


class NotificationsWidget(QWidget):
    def __init__(self, notifications=None, prefs=None, parent=None):
        super().__init__(parent)
        self.setObjectName("notificationWidget")
        self._list = notifications or notify.notifications()
        self._prefs = prefs
        self._items = {}  # id(notification) -> QTreeWidgetItem
        colors = load_colors()
        self._icons = {severity: _glyph(name, colors.get(color, "#3f8aff"))
                       for name, severity, _tip, color in _FILTERS}

        self.tree = QTreeWidget()
        self.tree.setObjectName("message-container")
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(4)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.installEventFilter(self)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(TEXT_COL, header.ResizeMode.Stretch)
        for column in (PROGRESS_COL, TAGS_COL, TIME_COL):
            header.setSectionResizeMode(column, header.ResizeMode.ResizeToContents)

        self.search = QLineEdit()
        self.search.setObjectName("filter-search")
        self.search.setPlaceholderText(FILTER_EMPTY)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.update_filters)
        self.filters = {}
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(4, 2, 4, 2)
        toolbar.addWidget(self.search, 1)
        toolbar.addStretch(1)
        for name, severity, tooltip, color in _FILTERS:
            self.filters[severity] = self._toggle(f"filter-{name}", tooltip, self._icons[severity])
            toolbar.addWidget(self.filters[severity])
        toolbar.addSpacing(6)
        self.progress_filter = self._toggle(
            "filter-progress", PROGRESS_TOOLTIP, _glyph("progress", colors.get("icons", "#28282e")))
        toolbar.addWidget(self.progress_filter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.tree, 1)
        layout.addLayout(toolbar)

        for notification in self._list.items():
            self._add(notification)
        self._list.added.connect(self._add)
        self._list.updated.connect(self._update)
        self._list.removed.connect(self._remove)

    @property
    def prefs(self):
        return self._prefs or get_global_prefs()

    def _toggle(self, name, tooltip, icon):
        button = QToolButton()
        button.setObjectName(name)
        button.setCheckable(True)
        button.setToolTip(tooltip)
        button.setIcon(icon)
        button.setAutoRaise(True)
        button.toggled.connect(self.update_filters)
        return button

    # --- the list

    def _add(self, notification):
        item = QTreeWidgetItem()
        item.setData(TEXT_COL, Qt.ItemDataRole.UserRole, notification)
        self._items[id(notification)] = item
        self.tree.addTopLevelItem(item)
        self._fill(item, notification)
        item.setHidden(not self._shown(notification))
        limit = int(self.prefs.get(MAX_ITEMS_PREF) or 50)
        while self.tree.topLevelItemCount() > limit:
            self._drop(self.tree.topLevelItem(0))

    def _fill(self, item, notification):
        text = notification.text()
        item.setText(TEXT_COL, text)
        item.setToolTip(TEXT_COL, text)
        item.setIcon(TEXT_COL, self._icons.get(min(notification.severity, notify.P_ERROR)))
        if notification.max_progress is None:
            item.setText(PROGRESS_COL, "")
        elif notification.max_progress == notify.PROGRESS_INDETERMINATE:
            item.setText(PROGRESS_COL, "...")
        else:
            item.setText(PROGRESS_COL, f"{round(100 * notification.progress / max(notification.max_progress, 1))}%")
        item.setText(TAGS_COL, "  ".join(sorted(notification.tags)))
        stamp = time.localtime(notification.time)
        item.setText(TIME_COL, time.strftime("%H:%M:%S", stamp))
        item.setToolTip(TIME_COL, time.strftime("%c", stamp))
        item.takeChildren()
        if notification.details:
            child = QTreeWidgetItem([detail_text(notification.details)])
            child.setFirstColumnSpanned(True)
            child.setFlags(child.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            font = child.font(TEXT_COL)
            font.setFamily("monospace")
            child.setFont(TEXT_COL, font)
            item.addChild(child)
            child.setFirstColumnSpanned(True)

    def _update(self, notification):
        item = self._items.get(id(notification))
        if item is None:
            return
        if not notification.summary:
            # koIStatusMessage being cleared: keep the old text.
            return
        self._fill(item, notification)
        item.setHidden(not self._shown(notification))

    def _remove(self, notification):
        item = self._items.get(id(notification))
        if item is not None:
            self._drop(item)

    def _drop(self, item):
        notification = item.data(TEXT_COL, Qt.ItemDataRole.UserRole)
        self._items.pop(id(notification), None)
        self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(item))

    def notifications(self):
        """The listed notifications, oldest first."""
        return [self.tree.topLevelItem(i).data(TEXT_COL, Qt.ItemDataRole.UserRole)
                for i in range(self.tree.topLevelItemCount())]

    def visible_notifications(self):
        return [self.tree.topLevelItem(i).data(TEXT_COL, Qt.ItemDataRole.UserRole)
                for i in range(self.tree.topLevelItemCount())
                if not self.tree.topLevelItem(i).isHidden()]

    # --- filters

    def _shown(self, notification):
        severities = {s for s, button in self.filters.items() if button.isChecked()}
        return matches(notification, self.search.text(), severities, self.progress_filter.isChecked())

    def update_filters(self, *_args):
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            item.setHidden(not self._shown(item.data(TEXT_COL, Qt.ItemDataRole.UserRole)))

    def focus_notification(self, notification):
        """focusNotification: open and select it, close the others."""
        item = self._items.get(id(notification))
        if item is None:
            return
        for i in range(self.tree.topLevelItemCount()):
            other = self.tree.topLevelItem(i)
            other.setExpanded(other is item)
        self.tree.setCurrentItem(item)
        self.tree.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtTop)

    # --- commands

    def _selected(self):
        return [item.data(TEXT_COL, Qt.ItemDataRole.UserRole) for item in self.tree.selectedItems()
                if item.parent() is None]

    def copy(self):
        selected = self._selected()
        if selected:
            QApplication.clipboard().setText(copy_text(selected))

    def select_all(self):
        self.tree.selectAll()

    def _context_menu(self, pos):
        menu = QMenu(self)
        copy = menu.addAction("Copy")
        copy.setEnabled(bool(self._selected()))
        copy.triggered.connect(self.copy)
        menu.addAction("Select All").triggered.connect(self.select_all)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def eventFilter(self, obj, event):
        if obj is self.tree and event.type() == event.Type.KeyPress:
            if event.matches(QKeySequence.StandardKey.Copy):
                self.copy()
                return True
            if event.matches(QKeySequence.StandardKey.SelectAll):
                self.select_all()
                return True
            key = event.key()
            items = [i for i in self.tree.selectedItems() if i.parent() is None]
            if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter) and items:
                for item in items:
                    if key == Qt.Key.Key_Left:
                        item.setExpanded(False)
                    elif key == Qt.Key.Key_Right:
                        item.setExpanded(True)
                    else:
                        item.setExpanded(not item.isExpanded())
                return True
        return super().eventFilter(obj, event)
