"""ui.hide.chrome: the main window without the window manager's frame, as
Komodo draws it (uilayout.p.js, komodo.p.xul's #windowButtons and
resizers, chromeless.less).

- The minimize, maximize and close buttons (#windowButtons) sit at the
  end of the toolbar, or at its start with ui.windowbuttons.left, in the
  order of the ui.windowbuttons.*.ordinal prefs.
- With the toolbar hidden a title bar (#titlebar: the title and the
  buttons) takes its place.
- The toolbar's and the title bar's free space moves the window, a double
  click maximizes or restores it, and thin resizers along the edges
  resize it (none while maximized).
"""
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolBar, QToolButton, QWidget

from qtedit import icons
from qtedit.skin.css import load_colors

PREF = "ui.hide.chrome"
LEFT_PREF = "ui.windowbuttons.left"
ORDINAL_PREFS = {"min": "ui.windowbuttons.min.ordinal", "max": "ui.windowbuttons.max.ordinal",
                 "close": "ui.windowbuttons.close.ordinal"}
PREFS = (PREF, LEFT_PREF) + tuple(ORDINAL_PREFS.values())
_DEFAULT_ORDER = ("min", "max", "close")
# .icon-minus-circle2, .icon-plus-circle2, .icon-cancel-circle2
_GLYPHS = {"min": "", "max": "", "close": ""}
_COLORS = {"min": "window-button-minimize", "max": "window-button-maximize", "close": "window-button-close"}
_FALLBACK_COLORS = {"min": "#ddac2e", "max": "#d8e778", "close": "#ff6a44"}
_TIPS = {"min": "Minimize", "max": "Maximize", "close": "Close"}
RESIZER = 4  # px: the top resizer's height in chromeless.less


def _int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def button_order(prefs):
    """updateWindowButtons: the buttons by their ordinal prefs (XUL keeps
    the document order for equal ordinals)."""
    return sorted(_DEFAULT_ORDER, key=lambda name: (
        _int(prefs.get(ORDINAL_PREFS[name]), _DEFAULT_ORDER.index(name)), _DEFAULT_ORDER.index(name)))


def edges_at(width, height, x, y, margin=RESIZER):
    """The window edges a point near the border resizes, as Qt.Edges."""
    edges = Qt.Edge(0)
    if x < margin:
        edges |= Qt.Edge.LeftEdge
    elif x >= width - margin:
        edges |= Qt.Edge.RightEdge
    if y < margin:
        edges |= Qt.Edge.TopEdge
    elif y >= height - margin:
        edges |= Qt.Edge.BottomEdge
    return edges


_CURSORS = {
    Qt.Edge.LeftEdge: Qt.CursorShape.SizeHorCursor, Qt.Edge.RightEdge: Qt.CursorShape.SizeHorCursor,
    Qt.Edge.TopEdge: Qt.CursorShape.SizeVerCursor, Qt.Edge.BottomEdge: Qt.CursorShape.SizeVerCursor,
    Qt.Edge.TopEdge | Qt.Edge.LeftEdge: Qt.CursorShape.SizeFDiagCursor,
    Qt.Edge.BottomEdge | Qt.Edge.RightEdge: Qt.CursorShape.SizeFDiagCursor,
    Qt.Edge.TopEdge | Qt.Edge.RightEdge: Qt.CursorShape.SizeBDiagCursor,
    Qt.Edge.BottomEdge | Qt.Edge.LeftEdge: Qt.CursorShape.SizeBDiagCursor,
}


def toggle_maximized(window):
    """window.windowState === 1 ? window.restore() : window.maximize()"""
    if window.isMaximized():
        window.showNormal()
    else:
        window.showMaximized()


class WindowButtons(QWidget):
    """#windowButtons: minimize, maximize and close."""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.setObjectName("windowButtons")
        self._window = window
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(2)
        try:
            colors = load_colors()
        except OSError:
            colors = {}
        self.buttons = {}
        for name in _DEFAULT_ORDER:
            button = QToolButton(self)
            button.setObjectName(name)
            button.setToolTip(_TIPS[name])
            button.setAutoRaise(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            color = QColor(colors.get(_COLORS[name], _FALLBACK_COLORS[name]))
            button.setIcon(icons.glyph(_GLYPHS[name], 18, color))
            button.setStyleSheet("QToolButton { border: 0; background: transparent; padding: 2px; }")
            self.buttons[name] = button
        self.buttons["min"].clicked.connect(lambda: self._window.showMinimized())
        self.buttons["max"].clicked.connect(lambda: toggle_maximized(self._window))
        self.buttons["close"].clicked.connect(lambda: self._window.close())

    def apply(self, prefs):
        layout = self.layout()
        while layout.count():
            layout.takeAt(0)
        for name in button_order(prefs):
            layout.addWidget(self.buttons[name])

    def order(self):
        layout = self.layout()
        return [layout.itemAt(i).widget().objectName() for i in range(layout.count())]


class _Resizer(QWidget):
    """A <resizer dir="..."/> along one edge or in one corner."""

    def __init__(self, window, edges):
        super().__init__(window)
        self.edges = edges
        self.setCursor(_CURSORS[edges])
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)

    def mousePressEvent(self, event):
        handle = self.window().windowHandle()
        if event.button() == Qt.MouseButton.LeftButton and handle is not None:
            handle.startSystemResize(self.edges)
            event.accept()
            return
        super().mousePressEvent(event)


class Chromeless(QObject):
    """ui.hide.chrome for one main window and its toolbar."""

    def __init__(self, window, toolbar, prefs):
        super().__init__(window)
        self._window = window
        self._toolbar = toolbar
        self._prefs = prefs
        self.hidden = False
        # Two sets, so that switching sides only shows one and hides the
        # other (a widget taken out of a QToolBar and put back stays hidden).
        self.leading_buttons = WindowButtons(window)
        self.trailing_buttons = WindowButtons(window)
        actions = toolbar.actions()
        self._leading_action = (toolbar.insertWidget(actions[0], self.leading_buttons) if actions
                                else toolbar.addWidget(self.leading_buttons))
        self._trailing_action = toolbar.addWidget(self.trailing_buttons)
        self._leading_action.setVisible(False)
        self._trailing_action.setVisible(False)
        self.titlebar = QToolBar("Title Bar", window)
        self.titlebar.setObjectName("titlebar")
        self.titlebar.setMovable(False)
        self.titlebar.setFloatable(False)
        self.titlebar.toggleViewAction().setVisible(False)
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        self._title_spacer = QWidget()
        self._title_spacer.setFixedWidth(90)
        self.title_label = QLabel(window.windowTitle())
        self.title_label.setObjectName("alt-title")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_buttons = WindowButtons(window)
        self.title_buttons.setMinimumWidth(90)
        self._title_row = row_layout
        self.titlebar.addWidget(row)
        self.titlebar.setVisible(False)
        window.insertToolBar(toolbar, self.titlebar)
        window.insertToolBarBreak(toolbar)
        window.windowTitleChanged.connect(self.title_label.setText)
        self.resizers = [_Resizer(window, edges) for edges in _CURSORS]
        for resizer in self.resizers:
            resizer.hide()
        self._draggable = {toolbar, self.titlebar, row, self.title_label, self._title_spacer}
        self._draggable.update(toolbar.findChildren(QWidget, "main-toolboxrow-wrapper"))
        for name in ("main-toolboxrow", "middle-toolboxrow", "second-toolboxrow"):
            self._draggable.update(toolbar.findChildren(QWidget, name))
        for widget in self._draggable:
            widget.installEventFilter(self)
        window.installEventFilter(self)
        toolbar.visibilityChanged.connect(lambda _v: self._update_titlebar())

    def apply(self):
        """uilayout's ui.hide.chrome and updateWindowButtons."""
        prefs = self._prefs
        hide = bool(prefs.get(PREF))
        window = self._window
        if hide != bool(window.windowFlags() & Qt.WindowType.FramelessWindowHint):
            shown = window.isVisible()
            window.setWindowFlag(Qt.WindowType.FramelessWindowHint, hide)
            if shown:
                window.show()
        self.hidden = hide
        left = bool(prefs.get(LEFT_PREF))
        for buttons in (self.leading_buttons, self.trailing_buttons, self.title_buttons):
            buttons.apply(prefs)
        self._leading_action.setVisible(hide and left)
        self._trailing_action.setVisible(hide and not left)
        while self._title_row.count():
            self._title_row.takeAt(0)
        first, last = (self.title_buttons, self._title_spacer) if left else (self._title_spacer, self.title_buttons)
        self._title_row.addWidget(first)
        self._title_row.addWidget(self.title_label, 1)
        self._title_row.addWidget(last)
        self._update_titlebar()
        self._place_resizers()

    def toolbar_buttons(self):
        """The toolbar's #windowButtons in use, None with native borders."""
        if self._leading_action.isVisible():
            return self.leading_buttons
        if self._trailing_action.isVisible():
            return self.trailing_buttons
        return None

    def _update_titlebar(self):
        # [show-toolbar="false"] #titlebar { visibility: visible }
        self.titlebar.setVisible(self.hidden and not self._toolbar.isVisibleTo(self._window))

    def _place_resizers(self):
        window = self._window
        show = self.hidden and not (window.isMaximized() or window.isFullScreen())
        w, h, m = window.width(), window.height(), RESIZER
        for resizer in self.resizers:
            edges = resizer.edges
            x = 0 if edges & Qt.Edge.LeftEdge else (w - m if edges & Qt.Edge.RightEdge else m)
            y = 0 if edges & Qt.Edge.TopEdge else (h - m if edges & Qt.Edge.BottomEdge else m)
            rw = m if edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge) else max(0, w - 2 * m)
            rh = m if edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge) else max(0, h - 2 * m)
            resizer.setGeometry(x, y, rw, rh)
            resizer.setVisible(show)
            if show:
                resizer.raise_()

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self._window:
            if kind in (QEvent.Type.Resize, QEvent.Type.WindowStateChange):
                self._place_resizers()
            return False
        if not self.hidden or obj not in self._draggable:
            return False
        if kind == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
            toggle_maximized(self._window)
            return True
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None and handle.startSystemMove():
                return True
        return False
