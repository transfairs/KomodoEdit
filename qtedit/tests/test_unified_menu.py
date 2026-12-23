"""#unifiedMenuPopup: File's items beside the other menus, then the
recently used menu items (mruMenuItemList)."""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import unified_menu  # noqa: E402
from qtedit.main_window import MainWindow  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])


class UnifiedMenuTestCase(unittest.TestCase):
    def setUp(self):
        get_global_prefs().set(unified_menu.MRU_PREF, [])
        self.window = MainWindow(restore=False)
        self.window.show()
        self.window._set_menubar_visibility(False)
        self.popup = self.window._unified_menu

    def tearDown(self):
        get_global_prefs().set(unified_menu.MRU_PREF, [])
        self.popup.close()
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def open(self):
        self.window._unified_menu_button.click()
        _app.processEvents()
        return ([a.text() for a in self.popup.primary.actions() if not a.isSeparator()],
                [a.text() for a in self.popup.secondary.actions()])

    def test_panes(self):
        primary, secondary = self.open()
        self.assertTrue(self.popup.isVisible())
        self.assertEqual(primary[0], "&New")
        self.assertIn("&Quit", primary)
        tops = [a.text() for a in self.window.menuBar().actions() if a.menu() is not None]
        self.assertEqual(secondary, tops[1:])

    def test_recently_used_items(self):
        prefs = get_global_prefs()
        find = self.window._menu_builder.actions["cmd_findInFiles"]
        self.window.menuBar().triggered.emit(find)
        self.window.menuBar().triggered.emit(self.window._menu_builder.actions["cmd_viewLineNumbers"])
        self.window.menuBar().triggered.emit(find)
        self.assertEqual(unified_menu.mru_ids(prefs), ["cmd_findInFiles", "cmd_viewLineNumbers"])
        _primary, secondary = self.open()
        self.assertEqual(secondary[-3:], ["", find.text(),
                                          self.window._menu_builder.actions["cmd_viewLineNumbers"].text()])
        # A picked item runs, closes the popup and moves to the front.
        with mock.patch.object(self.window, "open_find_in_files") as run:
            pane = self.popup.secondary
            target = pane.actions()[-1]
            QTest.mouseClick(pane, Qt.MouseButton.LeftButton, pos=pane.actionGeometry(target).center())
        self.assertFalse(self.popup.isVisible())
        run.assert_not_called()
        self.assertEqual(unified_menu.mru_ids(prefs), ["cmd_viewLineNumbers", "cmd_findInFiles"])
        # The panes come back after a pick.
        primary, _secondary = self.open()
        self.assertTrue(self.popup.primary.isVisible())
        self.assertTrue(primary)

    def test_size_limit(self):
        prefs = get_global_prefs()
        prefs.set(unified_menu.MRU_SIZE_PREF, 2)
        try:
            for item in ("a", "b", "c"):
                unified_menu.add_mru(prefs, item)
            self.assertEqual(unified_menu.mru_ids(prefs), ["c", "b"])
        finally:
            prefs.set(unified_menu.MRU_SIZE_PREF, 10)

    def test_items_are_enabled_again_after_closing(self):
        self.open()
        greyed = [a for a in self.popup.primary.actions() if not a.isSeparator() and not a.isEnabled()]
        self.assertTrue(greyed)  # Revert, with no file open
        self.popup.close()
        self.assertTrue(all(a.isEnabled() for a in greyed))


if __name__ == "__main__":
    unittest.main()
