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
from PySide6.QtCore import QSize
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
