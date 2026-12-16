"""notify/notify (src/modules/notify/content/sdk/notify.js), its
categories (sdk/categories.js) and the notification list it feeds
(ko.notifications, chrome/komodo/content/notifications/notifications.js),
which the Notifications widget shows (notifications_pane.py).

Notifier.send() picks where a notification shows: in the toolbar's
notification box while that is visible ("widget"), else in a bubble at the
bottom right of the editor area ("bottom-right"), at the caret ("editor",
the autoComplete category) or centred above the bottom (interact()). Each
place has a queue: one notification shows at a time, for its duration
(the category's, else notify_duration, 4 s); hovering a bubble keeps it,
leaving it hides it a second later. A notification with the id of a queued
or showing one replaces it; more than notify_max_queue_length waiting are
dropped with one "truncated" notice. Notifications go to the list
(opts panel) unless their category is disabled for their priority
(notify_disabled_categories[_warning|_error], which the bubble's
"Disable notifications of this type" adds to). While the window is not
active, info notifications that are not alwaysShow are dropped and the
others wait for it, except in the notification box.

notify_use_animations slides bubbles in from 30px below (200 ms) and out
again (100 ms); notify_use_opacity also fades them in (Komodo turned it
off on Linux, where some window managers hid translucent popups; qtedit's
bubbles are child widgets, so it works everywhere).
"""
import itertools
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from PySide6.QtCore import (QEasingCurve, QEvent, QObject, QParallelAnimationGroup, QPoint,
                            QPropertyAnimation, Qt, QTimer, Signal)
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QMenu, QToolButton

from qtedit import icons
from qtedit.prefs import get_global_prefs

# koINotification severities, plus notify.js's P_NOW.
P_INFO, P_WARNING, P_ERROR, P_NOW = 0, 1, 2, 10
_PRIORITIES = {"info": P_INFO, "notification": P_INFO, "warning": P_WARNING,
               "error": P_ERROR, "now": P_NOW}

DURATION_PREF = "notify_duration"
DEFAULT_DURATION = 4000
MAX_QUEUE_PREF = "notify_max_queue_length"
OPACITY_PREF = "notify_use_opacity"
ANIMATIONS_PREF = "notify_use_animations"
# Per priority; prefs.p.xml's defaults.
DISABLED_PREFS = {P_INFO: "notify_disabled_categories",
                  P_WARNING: "notify_disabled_categories_warning",
                  P_ERROR: "notify_disabled_categories_error"}
DISABLED_DEFAULTS = {P_INFO: ["codeintel-verbose", "codeintel-event"],
                     P_WARNING: ["codeintel-event"],
                     P_ERROR: ["codeintel-event"]}
TRUNCATED = "Repeat notifications truncated, please check your Notifications panel"
DISABLE_CATEGORY_LABEL = "Disable Notifications of This Type"


# --- categories.js --------------------------------------------------------

_categories = {}


def register_category(key, label, **opts):
    """categories.register(key, {label, opts}): opts are send()'s keyword
    arguments, the defaults for that category's notifications."""
    _categories[key] = {"id": key, "label": label, "opts": opts}


def unregister_category(key):
    _categories.pop(key, None)


def category(key):
    return _categories.get(key)


def categories():
    """All categories, sorted by label as pref-notify.js lists them."""
    return sorted(_categories.values(), key=lambda c: c["label"])


for _key, _label, _opts in (
    ("autoComplete", "Auto Completions", {"duration": 3000, "from_": "editor"}),
    ("autoUpdate", "Auto Update", {"icon": ("icomoon", "notification2"), "duration": 10000}),
    ("linter", "Linter Messages", {}),
    ("browser", "Browser", {}),
    ("bookmark", "Bookmarks", {}),
    ("editor", "Editor", {}),
    ("workspace", "Workspace", {}),
    ("commands", "Commands", {}),
    ("remote", "Remote (Servers)", {}),
    ("codeintel", "CodeIntel", {}),
    ("toolbox", "Toolbox", {}),
    ("tools", "Tools", {}),
    ("formatting", "Formatting", {}),
    ("keybindings", "Keybindings", {}),
    ("viEmulation", "Vi Emulation", {}),
    ("scc", "Source Code Control", {}),
    ("projects", "Projects", {}),
    ("history", "History", {}),
    ("macros", "Macro's", {}),
    ("customization", "Customization", {}),
    ("mark", "Transient Marks (emacs)", {}),
    ("debugger", "Debugger", {}),
    ("searchReplace", "Search / Replace", {}),
    ("unittest", "Unit Testing", {}),
    ("lint", "Linter", {"priority": "info", "classes": ("lint",), "duration": 6000,
                        "icon": ("icomoon", "cancel-circle2")}),
    ("refactoring", "Refactoring", {}),
    ("publishing", "Publishing", {}),
    ("places", "Places", {}),
    ("fs", "Filesystem", {}),
    ("dev", "Development", {}),
    ("packages", "Packages", {"duration": 5000, "always_show": True}),
    ("find", "Find/Replace", {}),
    ("status-message", "Status Message", {}),
    ("progress-message", "Progress Message", {"duration": 10000}),
):
    register_category(_key, _label, **_opts)


def disabled_categories(prefs, priority):
    priority = priority if priority in DISABLED_PREFS else P_INFO
    value = prefs.get(DISABLED_PREFS[priority])
    return list(DISABLED_DEFAULTS[priority] if value is None else value)


def disable_category(prefs, priority, key):
    """The bubble's "Disable notifications of this type"."""
    priority = priority if priority in DISABLED_PREFS else P_INFO
    disabled = disabled_categories(prefs, priority)
    if key not in disabled:
        prefs.set(DISABLED_PREFS[priority], disabled + [key])


# --- ko.notifications -----------------------------------------------------

PROGRESS_INDETERMINATE = -1


@dataclass
class Notification:
    """koINotification (+ Progress, Text, Actionable)."""
    summary: str
    tags: List[str] = field(default_factory=list)
    identifier: str = ""
    severity: int = P_INFO
    description: str = ""
    details: str = ""
    icon: Optional[tuple] = None
    time: float = field(default_factory=time.time)
    max_progress: Optional[int] = None  # None: no progress
    progress: int = 0
    actions: list = field(default_factory=list)  # [(label, callable)]

    def text(self):
        """NotificationsWidgetController.updateNotification's elem.text."""
        return ": ".join(t for t in (self.summary, self.description) if t)

    def in_progress(self):
        return self.max_progress is not None and self.progress != self.max_progress


_FIELDS = {"tags", "severity", "description", "details", "icon", "max_progress", "progress",
           "actions", "summary"}
LIST_LIMIT = 500


class NotificationList(QObject):
    """koINotificationManager: the notifications of the session, which the
    Notifications widgets show. Adding one with the identifier of another
    updates that one."""

    added = Signal(object)
    updated = Signal(object)
    removed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []

    def items(self):
        return list(self._items)

    def find(self, identifier):
        for item in self._items:
            if item.identifier == identifier:
                return item
        return None

    def add(self, summary, tags=(), identifier=None, **fields):
        unknown = set(fields) - _FIELDS
        if unknown:
            raise TypeError(f"unknown notification fields: {sorted(unknown)}")
        identifier = identifier or _unique_id()
        existing = self.find(identifier)
        if existing is not None:
            self.update(existing, summary=summary, tags=list(tags), **fields)
            return existing
        item = Notification(summary, [t for t in tags if t], identifier, **fields)
        self._items.append(item)
        self.added.emit(item)
        while len(self._items) > LIST_LIMIT:
            self.remove(self._items[0])
        return item

    def update(self, item, **fields):
        for name, value in fields.items():
            if name not in _FIELDS:
                raise TypeError(f"unknown notification field: {name}")
            setattr(item, name, value)
        self.updated.emit(item)

    def remove(self, item):
        if item in self._items:
            self._items.remove(item)
            self.removed.emit(item)

    def clear(self):
        for item in list(self._items):
            self.remove(item)


_list = None
_ids = itertools.count(1)


def _unique_id():
    return f"notify-{next(_ids)}"


def notifications():
    global _list
    if _list is None:
        _list = NotificationList()
    return _list


# --- notify.js ------------------------------------------------------------

@dataclass
class _Notif:
    message: str
    category: Optional[str]
    id: str
    priority: int
    from_: str
    icon: Optional[tuple] = None
    duration: Optional[int] = None
    command: Optional[Callable] = None
    undo: Optional[Callable] = None
    generic: bool = True
    always_show: bool = False
    ignore_focus: bool = False
    force: bool = False
    classes: tuple = ()

    @property
    def no_menu(self):
        return self.priority == P_NOW or "lint" in self.classes


def priority_color(priority, colors):
    """notify.less: .p-notification/.p-info, .p-warning, .p-error, .p-now."""
    return colors.get({P_WARNING: "state-warning", P_ERROR: "state-error",
                       P_NOW: "state-ok"}.get(priority, "state-info"))


class _Bubble(QFrame):
    """#tpl-notify-panel: icon, description, undo, the menu and close."""

    hovered = Signal(bool)
    closed = Signal()

    def __init__(self, notif, menu, parent):
        super().__init__(parent)
        from qtedit.skin.css import load_colors
        from qtedit.skin import qss
        self.setObjectName("notify-panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        colors = load_colors()
        background = priority_color(notif.priority, colors) or "#3f8aff"
        foreground = colors.get("state-foreground", "#ffffff")
        small = notif.generic or "lint" in notif.classes
        padding = 4 if small else 6
        font_px = round((0.9 if small else 1.0) * qss.rem_px())
        self.setStyleSheet(
            f"QFrame#notify-panel {{ background: {background}; border-radius: 1px; }}"
            f" QLabel {{ color: {foreground}; background: transparent; font-size: {font_px}px; }}"
            " QLabel[clickable=\"true\"]:hover { text-decoration: underline; }"
            " QToolButton { background: transparent; border: 0; padding: 0; margin: 0 6px; }"
            " QToolButton::menu-indicator { image: none; width: 0; }")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(padding, padding, padding, padding)
        layout.setSpacing(0)
        if notif.icon:
            icon = QLabel()
            icon.setPixmap(icons.ko_svg(*notif.icon, 16, colors.get("icons-special")).pixmap(16, 16))
            layout.addWidget(icon)
        self.label = QLabel(notif.message)
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setContentsMargins(0, 0, 25, 0)
        # description max-width: one line up to it, wrapped beyond.
        font = self.label.font()
        font.setPixelSize(font_px)
        widest = max((QFontMetrics(font).horizontalAdvance(line) for line in notif.message.split("\n")),
                     default=0)
        self.label.setFixedWidth(min(widest + 2, 350 if small else 500) + 25)
        if notif.command:
            self.label.setProperty("clickable", True)
            self.label.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.label)
        self.undo_button = self.menu_button = None
        if notif.undo:
            self.undo_button = self._button("undo2", foreground)
            layout.addWidget(self.undo_button)
        if menu is not None:
            self.menu_button = self._button("cog2", foreground)
            self.menu_button.setMenu(menu)
            self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            layout.addWidget(self.menu_button)
        self.close_button = self._button("close2", foreground)
        self.close_button.clicked.connect(self.closed)
        layout.addWidget(self.close_button)
        self.adjustSize()

    def _button(self, name, color):
        button = QToolButton(self)
        button.setIcon(icons.ko_svg("icomoon", name, 14, color))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def enterEvent(self, event):
        self.hovered.emit(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered.emit(False)
        super().leaveEvent(event)


class _Place:
    """queue[from]."""

    def __init__(self):
        self.items = []
        self.active = None  # the showing _Notif
        self.view = None  # its _Bubble, or the notification box
        self.animation = None
        self.timer = None


class Notifier(QObject):
    """notify.js for one main window. box() gives the toolbar's
    notification box while it is visible, else None; area() the widget
    bubbles sit at the bottom right of; editor() the current editor."""

    def __init__(self, window, box, area, editor, prefs=None):
        super().__init__(window)
        self._window = window
        self._box = box
        self._area = area
        self._editor = editor
        self._prefs = prefs
        self._places = {}
        self._waiting = set()  # places waiting for the window to be active
        window.installEventFilter(self)

    @property
    def prefs(self):
        return self._prefs or get_global_prefs()

    # --- sending

    def send(self, message, category=None, *, id=None, list_id=None, priority=None,
             icon=None, duration=None, from_=None, command=None, undo=None, generic=True,
             panel=True, panel_only=False, always_show=False, force=False, classes=()):
        """notify.send. id replaces a queued or showing notification with
        the same id (and the list entry, unless list_id names another)."""
        # The category's opts are the defaults of what the call leaves out.
        opts = dict((category and _categories.get(category, {}).get("opts")) or {})
        given = {"priority": priority, "icon": icon, "duration": duration, "from_": from_,
                 "always_show": always_show, "classes": classes}
        opts.update({name: value for name, value in given.items() if value not in (None, False, ())})
        priority = opts.get("priority", "notification")
        if isinstance(priority, str):
            priority = _PRIORITIES.get(priority.lower(), P_INFO)
        from_ = opts.get("from_")
        ignore_focus = False
        if not from_ and generic and self._box() is not None:
            from_, ignore_focus = "widget", True
        if not from_:
            from_ = "bottom-right" if generic else "center"
        notif = _Notif(message, category, id or _unique_id(), priority, from_,
                       icon=opts.get("icon"), duration=opts.get("duration"), command=command,
                       undo=undo, generic=generic, always_show=bool(opts.get("always_show")),
                       ignore_focus=ignore_focus, force=force, classes=tuple(opts.get("classes", ())))
        if panel:
            notifications().add(message, [category] if category else [],
                                list_id if list_id is not None else (id or notif.id),
                                severity=min(priority, P_ERROR), icon=notif.icon)
        if panel_only:
            return
        if category and category in disabled_categories(self.prefs, priority):
            return
        self._queue(notif)

    def interact(self, message, category=None, **opts):
        """notify.interact: not generic, not in the list, centred."""
        opts.setdefault("panel", False)
        self.send(message, category, generic=False, **opts)

    def warn(self, message, category=None):
        self.send(message, category, priority="warning")

    def error(self, message, category=None):
        self.send(message, category, priority="error")

    # --- the queue

    def _place(self, from_):
        return self._places.setdefault(from_, _Place())

    def _queue(self, notif):
        place = self._place(notif.from_)
        waiting = len(place.items) + (1 if place.active else 0)
        limit = int(self.prefs.get(MAX_QUEUE_PREF) or 3)
        replaces = (place.active is not None and place.active.id == notif.id) or any(
            n.id == notif.id for n in place.items)
        if waiting >= limit and not notif.force and not replaces:
            if waiting == limit:
                self.send(TRUNCATED, "internal", id="notify-repeat", priority="info", force=True)
            return
        index = len(place.items)
        for i, queued in enumerate(place.items):
            if queued.id == notif.id:
                index = i
                del place.items[i]
                break
            if queued.priority < notif.priority:
                index = min(index, i)
        place.items.insert(index, notif)
        if notif.priority == P_NOW:
            self.hide()
        if place.active is None or place.active.id == notif.id:
            self._process(notif.from_)

    def _process(self, from_):
        place = self._place(from_)
        if not place.items:
            place.active = None
            return
        notif = place.items[0]
        if not self._window.isActiveWindow() and not notif.ignore_focus:
            if notif.priority < P_WARNING and not notif.always_show:
                place.items.pop(0)
                self._process(from_)
            else:
                self._waiting.add(from_)
            return
        place.items.pop(0)
        self._show(place, notif)

    def eventFilter(self, obj, event):
        if obj is self._window and event.type() == QEvent.Type.WindowActivate and self._waiting:
            waiting, self._waiting = self._waiting, set()
            for from_ in waiting:
                place = self._place(from_)
                if place.active is None:
                    self._process(from_)
        return False

    # --- showing

    def _animate(self):
        return bool(self.prefs.get(ANIMATIONS_PREF, True))

    def _show(self, place, notif):
        replace = place.view is not None
        if replace:
            self._discard(place)
        place.active = notif
        duration = notif.duration or int(self.prefs.get(DURATION_PREF) or DEFAULT_DURATION)
        if notif.from_ == "widget":
            box = self._box()
            if box is None:  # hidden since; show it as a bubble instead
                notif.from_ = "bottom-right"
                place.active = None
                self._queue(notif)
                return
            place.view = box
            box.show_notification(notif, self._menu(notif), lambda: self._clicked(notif))
        else:
            bubble = _Bubble(notif, self._menu(notif), self._window)
            place.view = bubble
            bubble.closed.connect(lambda: self.hide(notif))
            bubble.hovered.connect(lambda inside: self._hovered(place, notif, inside))
            if notif.command:
                bubble.label.mousePressEvent = lambda _e: self._clicked(notif)
            if notif.undo:
                bubble.undo_button.clicked.connect(notif.undo)
            self._place_bubble(bubble, notif.from_, animate=self._animate() and not replace)
            if notif.from_ == "editor":
                editor = self._editor()
                if editor is not None and hasattr(editor, "updateUi"):
                    editor.updateUi.connect(self._editor_scrolled)
        place.timer = QTimer(self)
        place.timer.setSingleShot(True)
        place.timer.timeout.connect(lambda: self.hide(notif))
        place.timer.start(duration)

    def _menu(self, notif):
        if notif.no_menu or not notif.category:
            return None
        menu = QMenu(self._window)
        menu.addAction(DISABLE_CATEGORY_LABEL).triggered.connect(
            lambda: disable_category(self.prefs, notif.priority, notif.category))
        return menu

    def _clicked(self, notif):
        if notif.command is None:
            return
        self.hide(notif, animate=False)
        QTimer.singleShot(100, notif.command)

    def _hovered(self, place, notif, inside):
        if place.active is not notif or place.timer is None:
            return
        if inside:
            place.timer.stop()
        else:
            place.timer.start(1000)

    def _editor_scrolled(self, updated):
        # SC_UPDATE_V_SCROLL | SC_UPDATE_H_SCROLL
        if updated & 0xC:
            place = self._places.get("editor")
            if place is not None and place.active is not None:
                self.hide(place.active)

    def _position(self, bubble, from_):
        """notify.js _calculatePosition, in window coordinates."""
        size = bubble.sizeHint()
        if from_ == "editor":
            editor = self._editor()
            if editor is not None:
                pos = editor.currentPos()
                point = QPoint(editor.pointXFromPosition(0, pos), editor.pointYFromPosition(0, pos))
                point = editor.mapTo(self._window, point)
                return QPoint(point.x(), point.y() - size.height())
        area = self._area()
        if area is None:
            area = self._window
        rect = area.rect()
        bottom_right = area.mapTo(self._window, QPoint(rect.width(), rect.height()))
        if from_ == "bottom-right":
            return QPoint(bottom_right.x() - size.width() - 5, bottom_right.y() - size.height())
        top_left = area.mapTo(self._window, rect.topLeft())
        return QPoint(top_left.x() + (rect.width() - size.width()) // 2,
                      bottom_right.y() - 100 - size.height())

    def _place_bubble(self, bubble, from_, animate):
        bubble.resize(bubble.sizeHint())
        pos = self._position(bubble, from_)
        place = self._place(from_)
        if not animate:
            bubble.move(pos)
            bubble.show()
            bubble.raise_()
            return
        group = QParallelAnimationGroup(bubble)
        slide = QPropertyAnimation(bubble, b"pos", bubble)
        slide.setStartValue(pos + QPoint(0, 30))
        slide.setEndValue(pos)
        slide.setDuration(200)
        slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(slide)
        if self.prefs.get(OPACITY_PREF):
            effect = QGraphicsOpacityEffect(bubble)
            effect.setOpacity(0.0)
            bubble.setGraphicsEffect(effect)
            fade = QPropertyAnimation(effect, b"opacity", bubble)
            fade.setStartValue(0.0)
            fade.setEndValue(1.0)
            fade.setDuration(200)
            group.addAnimation(fade)
        bubble.move(pos + QPoint(0, 30))
        bubble.show()
        bubble.raise_()
        place.animation = group
        group.start()

    # --- hiding

    def active(self, from_):
        """The notification showing at a place, or None."""
        place = self._places.get(from_)
        return place.active if place else None

    def hide(self, notif=None, animate=None):
        """notify.hideNotification: notif, or every showing one."""
        if notif is None:
            for place in list(self._places.values()):
                if place.active is not None:
                    self.hide(place.active, animate)
            return
        place = self._places.get(notif.from_)
        if place is None or place.active is not notif:
            return
        if animate is None:
            animate = self._animate()
        if place.timer is not None:
            place.timer.stop()
        view = place.view
        if notif.from_ == "widget" or not animate or not isinstance(view, _Bubble):
            self._discard(place)
            place.active = None
            self._process(notif.from_)
            return
        group = QParallelAnimationGroup(view)
        slide = QPropertyAnimation(view, b"pos", view)
        slide.setEndValue(view.pos() + QPoint(0, 30))
        slide.setDuration(100)
        group.addAnimation(slide)
        if self.prefs.get(OPACITY_PREF):
            effect = view.graphicsEffect() or QGraphicsOpacityEffect(view)
            view.setGraphicsEffect(effect)
            fade = QPropertyAnimation(effect, b"opacity", view)
            fade.setEndValue(0.0)
            fade.setDuration(100)
            group.addAnimation(fade)

        def finished():
            if place.view is view:
                self._discard(place)
                place.active = None
                self._process(notif.from_)
        group.finished.connect(finished)
        if place.animation is not None:
            place.animation.stop()
        place.animation = group
        group.start()

    def _discard(self, place):
        if place.timer is not None:
            place.timer.stop()
            place.timer = None
        if place.animation is not None:
            place.animation.stop()
            place.animation = None
        view, place.view = place.view, None
        if isinstance(view, _Bubble):
            view.hide()
            view.deleteLater()
        elif view is not None:
            view.clear_notification()
        if place.active is not None and place.active.from_ == "editor":
            editor = self._editor()
            if editor is not None and hasattr(editor, "updateUi"):
                try:
                    editor.updateUi.disconnect(self._editor_scrolled)
                except (RuntimeError, TypeError):
                    pass

    def bubbles(self):
        """The bubbles showing (for tests)."""
        return [p.view for p in self._places.values() if isinstance(p.view, _Bubble)]
