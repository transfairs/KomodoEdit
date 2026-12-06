import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFontMetrics, QFontMetricsF  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QStyleFactory, QStyleOptionMenuItem  # noqa: E402

from qtedit.skin import qss  # noqa: E402
from qtedit.skin.menu_style import KomodoMenuStyle, split_accel, strip_mnemonic  # noqa: E402
from qtedit.skin.menulist import Menulist  # noqa: E402

_app = QApplication.instance() or QApplication([])


class HelpersTestCase(unittest.TestCase):
    def test_split_and_strip(self):
        self.assertEqual(split_accel("&Close\tCtrl+W"), ("&Close", "Ctrl+W"))
        self.assertEqual(split_accel("Fold"), ("Fold", ""))
        self.assertEqual(strip_mnemonic("Tabs && &Sidebars"), "Tabs & Sidebars")

    def test_spec_from_komodo_css(self):
        spec = qss.menu_spec(14.67)
        self.assertEqual((spec.background, spec.separator, spec.active_background),
                         ("#202024", "#2c2c33", "#3f8aff"))
        self.assertEqual((spec.item_height, spec.padding, spec.accel_margin), (23, 6, 29))
        self.assertEqual((spec.accel_opacity, spec.glyph_px, spec.arrow), (0.6, 14, ""))
        self.assertEqual(spec.checkbox, ("", ""))


class LayoutTestCase(unittest.TestCase):
    def setUp(self):
        self.style = KomodoMenuStyle(qss.menu_spec(14.67), QStyleFactory.create("Fusion"))
        self.menu = QMenu()
        self.menu.setStyle(self.style)

    def tearDown(self):
        self.menu.deleteLater()
        _app.processEvents()

    def test_items_lay_out_like_menuitem_hboxes(self):
        """Width: the widest item's own hbox (an item without accelerator
        keeps only the accelerator's margin), plus the border."""
        m = self.menu
        close = m.addAction("&Close\tCtrl+W")
        m.addSeparator()
        long_label = m.addAction("Copy &Directory Name")
        refresh = m.addAction("Refresh Status\tCtrl+K, R")
        sub = m.addMenu("Placement")
        sub.addAction("x")
        m.ensurePolished()
        size = m.sizeHint()
        fm = QFontMetricsF(m.font())
        column = fm.horizontalAdvance("Ctrl+K, R")
        refresh_width = int(12 + fm.horizontalAdvance("Refresh Status") + 29 + column + 0.999)
        self.assertGreater(refresh_width, int(12 + fm.horizontalAdvance("Copy Directory Name") + 29 + 0.999))
        self.assertEqual(size.width(), refresh_width + 2)
        self.assertEqual(size.height(), 4 * 23 + 1 + 2)
        for action in (close, long_label, refresh, sub.menuAction()):
            self.assertFalse(m.actionGeometry(action).isEmpty())
        self.assertEqual(m.actionGeometry(m.actions()[1]).height(), 1)  # separator

    def test_checkable_items_get_the_checker(self):
        plain = QMenu()
        plain.setStyle(self.style)
        plain.addAction("Word Wrap")
        self.menu.addAction("Word Wrap").setCheckable(True)
        glyph = QFontMetricsF(self.style._glyph_font()).horizontalAdvance("")
        self.assertEqual(self.menu.sizeHint().width() - plain.sizeHint().width(),
                         int(12 + glyph + 4 + QFontMetrics(plain.font()).horizontalAdvance("Word Wrap") + 0.999)
                         - int(12 + QFontMetrics(plain.font()).horizontalAdvance("Word Wrap") + 0.999))
        plain.deleteLater()

    def test_item_without_accel_keeps_the_accel_margin(self):
        """View As Language: Komodo's popup is 175px wide although no item
        has an accelerator (.menu-accel-container's margin-left stays)."""
        self.menu.addAction("Reset to best guess")
        fm = QFontMetricsF(self.menu.font())
        self.assertEqual(self.menu.sizeHint().width(),
                         int(12 + fm.horizontalAdvance("Reset to best guess") + 29 + 0.999) + 2)

    def test_menulist(self):
        """Gecko's SizeToPopup: the widest popup item plus the menulist's
        padding (4 + 4) and margin (2 + 2); popup items show no checker."""
        saved = qss._menu_style
        qss._menu_style = self.style
        try:
            combo = Menulist()
            combo.setStyle(self.style)
            combo.addItems(["UNIX (\\n)", "LaravelBlade"])
            item = self.style.menu_item_width(combo.font(), "LaravelBlade")
            self.assertEqual(item, int(12 + QFontMetricsF(combo.font()).horizontalAdvance("LaravelBlade") + 29 + 0.999))
            self.assertEqual(combo.sizeHint().width(), item + 12)
            option = QStyleOptionMenuItem()
            option.checkType = QStyleOptionMenuItem.CheckType.Exclusive
            self.assertEqual(self.style._menulist_item(option, combo).checkType,
                             QStyleOptionMenuItem.CheckType.NotCheckable)
            self.assertFalse(combo.grab().isNull())
            combo.deleteLater()
        finally:
            qss._menu_style = saved

    def test_paints(self):
        self.menu.addAction("&Close\tCtrl+W")
        self.menu.addSeparator()
        self.menu.addAction("Off").setEnabled(False)
        self.assertFalse(self.menu.grab().isNull())


if __name__ == "__main__":
    unittest.main()
