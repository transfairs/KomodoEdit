"""A XUL menulist as a QComboBox.

Gecko sizes a menulist to its popup (nsMenuFrame::SizeToPopup, the
default sizetopopup="pref"): the widest popup item plus the menulist's
own horizontal padding; the dropmarker sits inside that padding box, over
the label's room. QComboBox sizes itself to the widest label plus a
drop-down button instead, so Menulist computes Gecko's width.

The dropmarker is an IcoMoon glyph (icons.less: dropmarker). The
stylesheet style draws a drop-down's arrow only as an image, or with a
native bevel around it, so qss.py leaves the drop-down empty and
paintEvent adds the glyph.
"""
from PySide6.QtCore import QSize, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QComboBox

from qtedit.skin import qss


class Menulist(QComboBox):
    def popup_labels(self):
        """[(label, is_submenu)] of the popup's top-level items."""
        return [(self.itemText(i), False) for i in range(self.count())]

    def _gecko_width(self):
        style = qss.menu_style()
        if style is None:
            return None
        widths = [style.menu_item_width(self.font(), label.replace("&", "&&"), submenu)
                  for label, submenu in self.popup_labels()]
        metrics = qss.menulist_metrics(qss.rem_px())
        return (max(widths, default=0) + sum(metrics["padding"]) + sum(metrics["margin"]))

    def sizeHint(self):
        hint = super().sizeHint()
        width = self._gecko_width()
        return hint if width is None else QSize(width, hint.height())

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        width = self._gecko_width()
        return hint if width is None else QSize(width, hint.height())

    def paintEvent(self, event):
        super().paintEvent(event)
        style = qss.menu_style()
        if style is not None:
            painter = QPainter(self)
            style.draw_dropmarker(painter, self.rect(), self.isEnabled())
            painter.end()


class FontMenulist(Menulist):
    """pref-ui.xul's font menulists: a "Monospace" and an "All Fonts"
    submenu (ko/fonts getMonoFonts/getSystemFonts); the label is the
    chosen family, shown in that family (populateFontList)."""

    fontChosen = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.addItem("")

    def popup_labels(self):
        return [("Monospace", True), ("All Fonts", True)]

    def value(self):
        return self.itemText(0)

    def setValue(self, family):
        self.setItemText(0, family)
        font = self.font()
        font.setFamily(family)
        self.setFont(font)

    def showPopup(self):
        from PySide6.QtGui import QFontDatabase
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        families = sorted(QFontDatabase.families(), key=str.lower)
        for title, names in (("Monospace", [f for f in families if QFontDatabase.isFixedPitch(f)]),
                             ("All Fonts", families)):
            submenu = menu.addMenu(title)
            for family in names:
                action = submenu.addAction(family)
                action.triggered.connect(lambda _checked=False, f=family: self._choose(f))
        menu.exec(self.mapToGlobal(self.rect().bottomLeft()))

    def _choose(self, family):
        self.setValue(family)
        self.fontChosen.emit(family)
