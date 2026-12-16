"""ui.hide.chrome: Komodo's own window frame (chromeless.py)."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import chromeless  # noqa: E402
from qtedit.main_window import MainWindow  # noqa: E402
from qtedit.prefs import PrefSet, get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])


class HelpersTestCase(unittest.TestCase):
    def test_button_order(self):
        prefs = PrefSet()
        self.assertEqual(chromeless.button_order(prefs), ["min", "max", "close"])
        prefs.set("ui.windowbuttons.close.ordinal", 0)
        prefs.set("ui.windowbuttons.min.ordinal", 2)
        self.assertEqual(chromeless.button_order(prefs), ["close", "max", "min"])
        # equal ordinals keep the document order; junk counts as the default
        prefs.set("ui.windowbuttons.min.ordinal", "x")
        self.assertEqual(chromeless.button_order(prefs), ["min", "close", "max"])

    def test_edges_at(self):
        E = Qt.Edge
        self.assertEqual(chromeless.edges_at(100, 50, 50, 25), E(0))
        self.assertEqual(chromeless.edges_at(100, 50, 0, 25), E.LeftEdge)
        self.assertEqual(chromeless.edges_at(100, 50, 99, 49), E.RightEdge | E.BottomEdge)
        self.assertEqual(chromeless.edges_at(100, 50, 2, 1), E.LeftEdge | E.TopEdge)


class WindowTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = get_global_prefs()
        self.window = MainWindow(restore=False)
        self.window.resize(1600, 600)
        self.window.show()
        self.window._toolbar.setVisible(True)
        self.chrome = self.window._chromeless

    def tearDown(self):
        for pref in chromeless.PREFS:
            self.prefs.delete(pref)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def set(self, pref, value):
        self.prefs.set(pref, value)
        _app.processEvents()  # the toolbar lays its actions out

    def frameless(self):
        return bool(self.window.windowFlags() & Qt.WindowType.FramelessWindowHint)

    def test_native_borders_by_default(self):
        self.assertFalse(self.frameless())
        self.assertIsNone(self.chrome.toolbar_buttons())
        self.assertFalse(self.chrome.leading_buttons.isVisible())
        self.assertFalse(self.chrome.trailing_buttons.isVisible())
        self.assertFalse(self.chrome.titlebar.isVisible())
        self.assertFalse(any(r.isVisible() for r in self.chrome.resizers))

    def test_hide_chrome(self):
        self.set("ui.hide.chrome", True)
        self.assertTrue(self.frameless())
        self.assertTrue(self.window.isVisible())
        toolbar = self.window._toolbar
        buttons = self.chrome.toolbar_buttons()
        self.assertIs(buttons, self.chrome.trailing_buttons)
        self.assertTrue(buttons.isVisible())
        # at the end of the toolbar
        self.assertIs(toolbar.widgetForAction(toolbar.actions()[-1]), buttons)
        self.assertTrue(all(r.isVisible() for r in self.chrome.resizers))
        right = next(r for r in self.chrome.resizers if r.edges == Qt.Edge.RightEdge)
        self.assertEqual(right.geometry().right(), self.window.width() - 1)
        self.set("ui.hide.chrome", False)
        self.assertFalse(self.frameless())
        self.assertIsNone(self.chrome.toolbar_buttons())
        self.assertFalse(buttons.isVisible())

    def test_window_buttons_prefs(self):
        self.set("ui.hide.chrome", True)
        self.set("ui.windowbuttons.close.ordinal", 0)
        self.assertEqual(self.chrome.toolbar_buttons().order(), ["min", "close", "max"])
        self.assertEqual(self.chrome.title_buttons.order(), ["min", "close", "max"])
        self.set("ui.windowbuttons.left", True)
        toolbar = self.window._toolbar
        self.assertIs(toolbar.widgetForAction(toolbar.actions()[0]), self.chrome.toolbar_buttons())
        self.assertTrue(self.chrome.leading_buttons.isVisible())
        self.assertFalse(self.chrome.trailing_buttons.isVisible())
        self.set("ui.windowbuttons.left", False)
        self.assertTrue(self.chrome.trailing_buttons.isVisible())
        self.assertFalse(self.chrome.leading_buttons.isVisible())

    def test_titlebar_without_toolbar(self):
        self.set("ui.hide.chrome", True)
        self.window._toolbar.setVisible(False)
        _app.processEvents()
        self.assertTrue(self.chrome.titlebar.isVisible())
        self.assertEqual(self.chrome.title_label.text(), self.window.windowTitle())
        self.window.setWindowTitle("other - Komodo")
        self.assertEqual(self.chrome.title_label.text(), "other - Komodo")
        self.window._toolbar.setVisible(True)
        self.assertFalse(self.chrome.titlebar.isVisible())

    def test_buttons(self):
        self.set("ui.hide.chrome", True)
        buttons = self.chrome.toolbar_buttons().buttons
        buttons["max"].click()
        self.assertTrue(self.window.isMaximized())
        self.assertFalse(any(r.isVisible() for r in self.chrome.resizers))
        buttons["max"].click()
        self.assertFalse(self.window.isMaximized())
        buttons["close"].click()
        self.assertFalse(self.window.isVisible())


if __name__ == "__main__":
    unittest.main()
