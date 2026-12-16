"""ui.classic.statusbar: the statusbar below the views or above the editor
(MainWindow._apply_statusbar_mode)."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QStackedWidget  # noqa: E402

from qtedit.main_window import MainWindow  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])
PREF = "ui.classic.statusbar"


class StatusbarModeTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = get_global_prefs()
        self.window = MainWindow(restore=False)
        self.window.resize(1000, 600)
        self.window.show()
        self.first = self.window.new_file("Python")
        self.second = self.window.new_file("Text")
        _app.processEvents()

    def tearDown(self):
        self.prefs.delete(PREF)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def set_classic(self, classic):
        self.prefs.set(PREF, classic)
        _app.processEvents()

    def test_classic_by_default(self):
        bar = self.window.status_bar
        self.assertTrue(bar.property("koClassic"))
        self.assertGreaterEqual(self.window._editor_layout.indexOf(bar), 0)
        self.assertEqual(self.window.tabs.active.styleSheet(), "")

    def test_above_the_editor(self):
        self.set_classic(False)
        bar, group = self.window.status_bar, self.window.tabs.active
        self.assertFalse(bar.property("koClassic"))
        self.assertIs(bar.parent(), group)
        self.assertTrue(bar.isVisible())
        tab_bar = group.tabBar()
        self.assertEqual(bar.y(), tab_bar.geometry().bottom() + 1)
        self.assertEqual(bar.width(), group.width())
        # the editor starts below it
        stack = group.findChild(QStackedWidget)
        self.assertGreaterEqual(stack.y(), bar.geometry().bottom())
        self.window.resize(800, 600)
        _app.processEvents()
        self.assertEqual(bar.width(), group.width())
        self.set_classic(True)
        self.assertGreaterEqual(self.window._editor_layout.indexOf(bar), 0)
        self.assertEqual(group.styleSheet(), "")
        self.assertTrue(bar.isVisible())

    def test_follows_the_current_group(self):
        self.set_classic(False)
        tabs = self.window.tabs
        tabs.move_to_other_group(self.second)
        _app.processEvents()
        bar = self.window.status_bar
        self.assertIs(tabs.active, tabs.groups[1])
        self.assertIs(bar.parent(), tabs.groups[1])
        self.assertEqual(tabs.groups[0].styleSheet(), "")
        tabs.activate_group_of(self.first)
        _app.processEvents()
        self.assertIs(bar.parent(), tabs.groups[0])
        self.assertEqual(tabs.groups[1].styleSheet(), "")


if __name__ == "__main__":
    unittest.main()
