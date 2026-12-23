"""#unifiedMenuPopup (komodo.p.xul, uilayout cloneUnifiedMenuItems): the
menubar in one popup while the menubar is hidden. The primary pane on
the left holds the File menu's items; the secondary pane the other
menus, then the recently used menu items (UpdateUnifiedMenuMru)."""

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMenu

MRU_PREF = "mruMenuItemList"
MRU_SIZE_PREF = "mruMenuItemSize"  # prefs.p.xml: 10
MRU_SIZE = 10


def add_mru(prefs, item_id):
    """ko.mru.add: most recent first, once, at most mruMenuItemSize."""
    if not item_id:
        return
    try:
        size = int(prefs.get(MRU_SIZE_PREF, MRU_SIZE))
    except (TypeError, ValueError):
        size = MRU_SIZE
    items = [i for i in (prefs.get(MRU_PREF) or []) if i != item_id]
    prefs.set(MRU_PREF, ([item_id] + items)[:max(size, 0)])


def mru_ids(prefs):
    return list(prefs.get(MRU_PREF) or [])


class _Pane(QMenu):
    """A menu drawn inside the popup instead of as its own window."""

    def __init__(self, name, parent):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Widget)
        self.setObjectName(name)
        self.setToolTipsVisible(True)


class UnifiedMenuPopup(QFrame):
    triggered = Signal(QAction)
    about_to_show = Signal()
    about_to_hide = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("unifiedMenuPopup")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.primary = _Pane("unifiedMenuPrimaryPane", self)
        divider = QFrame(self)
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setObjectName("unifiedMenuDivider")
        self.secondary = _Pane("unifiedMenuSecondaryPane", self)
        layout.addWidget(self.primary, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(divider)
        layout.addWidget(self.secondary, 0, Qt.AlignmentFlag.AlignTop)
        for pane in (self.primary, self.secondary):
            pane.triggered.connect(self._on_triggered)

    def fill(self, primary, secondary, mru):
        """primary, secondary: QActions (separators included); mru: the
        recently used items' QActions, after a separator."""
        for pane in (self.primary, self.secondary):
            # Not clear(): PySide invalidates every listed action's
            # wrapper, the menubar's own included.
            for action in pane.actions():
                pane.removeAction(action)
                if action.parent() is pane:
                    action.deleteLater()
        for action in primary:
            self.primary.addAction(action)
        for action in secondary:
            self.secondary.addAction(action)
        if mru:
            self.secondary.addSeparator()  # unifiedMenuMruSeparator
            for action in mru:
                self.secondary.addAction(action)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.about_to_hide.emit()

    def _on_triggered(self, action):
        self.close()
        self.triggered.emit(action)

    def popup_below(self, button):
        """position="after_end": below the button, right edges aligned."""
        self.about_to_show.emit()
        for pane in (self.primary, self.secondary):
            pane.show()  # a picked item hid it (hideUpToMenuBar)
            pane.adjustSize()
        self.adjustSize()
        corner = button.mapToGlobal(QPoint(button.width(), button.height()))
        pos = QPoint(corner.x() - self.width(), corner.y())
        screen = button.screen().availableGeometry() if button.screen() else None
        if screen is not None:
            pos.setX(max(screen.left(), min(pos.x(), screen.right() - self.width())))
            if pos.y() + self.height() > screen.bottom():
                pos.setY(max(screen.top(), button.mapToGlobal(QPoint(0, 0)).y() - self.height()))
        self.move(pos)
        self.show()
