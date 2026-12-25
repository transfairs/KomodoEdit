import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QWidget  # noqa: E402

from qtedit import toolbar  # noqa: E402
from qtedit.customize import CustomizeView  # noqa: E402
from qtedit.menus import Command  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


class ToolbarTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        self.ran = []
        self.can_save = True
        self.left_shown = False
        commands = {
            "cmd_save": Command(lambda: self.ran.append("cmd_save"), enabled=lambda: self.can_save),
            "cmd_viewLeftPane": Command(lambda: self.ran.append("cmd_viewLeftPane")),
        }
        self.filled = []
        self.window = QWidget()
        self.bar = toolbar.KomodoToolbar(
            self.prefs, commands, checked={"toggleLeftPane": lambda: self.left_shown},
            menus={"tabPicker": lambda menu: self.filled.append(menu)}, parent=self.window)
        # Wide enough that no button moves into a row's overflow menu.
        self.window.resize(1600, 60)
        self.bar.resize(1600, 46)
        self.window.show()

    def tearDown(self):
        # Gone for good: a toolbar left behind keeps updating from the
        # (global) toolbar rows and the prefs in later tests.
        self.bar._timer.stop()
        self.window.close()
        self.window.deleteLater()
        QApplication.sendPostedEvents(self.window, QEvent.Type.DeferredDelete)

    def test_default_hidden_buttons_and_groups(self):
        self.assertTrue(self.bar.buttons["saveAllButton"].isHidden())
        self.assertFalse(self.bar.buttons["saveButton"].isHidden())
        # Cut/copy/paste are all hidden, so their group is too.
        self.assertTrue(self.bar.groups["standard-toolbaritem3"].isHidden())
        self.assertFalse(self.bar.groups["standard-toolbaritem1"].isHidden())

    def test_buttons_run_commands_and_follow_their_state(self):
        self.bar.buttons["saveButton"].click()
        self.assertEqual(self.ran, ["cmd_save"])
        self.can_save = False
        self.left_shown = True
        self.bar.update_states()
        self.assertFalse(self.bar.buttons["saveButton"].isEnabled())
        self.assertTrue(self.bar.buttons["toggleLeftPane"].isChecked())

    def test_menu_button(self):
        menu = self.bar.buttons["tabPicker"].menu()
        self.assertIsInstance(menu, QMenu)
        menu.aboutToShow.emit()
        self.assertEqual(self.filled, [menu])

    def test_mode(self):
        self.prefs.set(toolbar.MODE_PREF, "text")
        self.bar.apply_prefs()
        from PySide6.QtCore import Qt
        self.assertEqual(self.bar.buttons["saveButton"].toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonTextOnly)

    def test_customize_hides_and_shows(self):
        view = CustomizeView(self.prefs, self.bar)
        view.toggles["saveButton"].click()
        self.assertTrue(self.bar.buttons["saveButton"].isHidden())
        self.assertEqual(self.prefs.get(toolbar.HIDDEN_PREF), {"saveButton": True})
        # A group with every button hidden hides too, and comes back with one.
        group = "standard-toolbaritem2"
        for button_id in ("newButton", "openButton"):
            view.toggles[button_id].click()
        self.assertTrue(self.bar.groups[group].isHidden())
        view.toggles["openButton"].click()
        self.assertFalse(self.bar.groups[group].isHidden())
        # Hiding a group keeps its buttons' own state.
        view.toggles[group].click()
        self.assertTrue(self.bar.groups[group].isHidden())
        self.assertFalse(toolbar.is_hidden(self.prefs, next(
            b for g in toolbar.LEFT for b in g.buttons if b.id == "openButton")))
        view.toggles[group].click()
        self.assertFalse(self.bar.groups[group].isHidden())

    def test_customize_options(self):
        view = CustomizeView(self.prefs, self.bar)
        view.mode.setCurrentIndex(2)
        self.assertEqual(self.prefs.get(toolbar.MODE_PREF), "full")
        view.notification.setChecked(False)
        self.assertTrue(self.bar.notification_box.isHidden() or not self.bar.notification_box.isVisibleTo(self.bar))
        self.assertTrue(self.prefs.get(toolbar.CLASSIC_PREF))
        view.show_toolbar.setChecked(False)
        self.assertTrue(self.bar.isHidden())


if __name__ == "__main__":
    unittest.main()


class ToolbarSizeTestCase(unittest.TestCase):
    """Sizes measured against Komodo 12.10 and its toolboxrow-overflow."""

    def setUp(self):
        self.prefs = PrefSet()
        self.window = QWidget()
        self.bar = toolbar.KomodoToolbar(self.prefs, {}, parent=self.window)
        self.window.resize(1600, 60)
        self.bar.resize(1600, 46)
        self.window.show()
        QApplication.processEvents()

    def tearDown(self):
        # Gone for good: a toolbar left behind keeps updating from the
        # (global) toolbar rows and the prefs in later tests.
        self.bar._timer.stop()
        self.window.close()
        self.window.deleteLater()
        QApplication.sendPostedEvents(self.window, QEvent.Type.DeferredDelete)

    def test_button_sizes(self):
        save = self.bar.buttons["saveButton"]
        self.assertEqual((save.width(), save.height()), (toolbar.BUTTON_SIZE, toolbar.BUTTON_SIZE))
        recent = self.bar.buttons["historyRecentLocations"]
        self.assertEqual(recent.width(), toolbar.NARROW_WIDTHS["historyRecentLocations"])

    def test_rows_overflow_into_a_menu(self):
        self.assertEqual(self.bar.overflown_buttons(), [])
        self.bar.resize(1000, 46)
        QApplication.processEvents()
        overflown = self.bar.overflown_buttons()
        self.assertTrue(overflown)
        self.assertTrue(all(self.bar.buttons[name].isHidden() for name in overflown
                            if name in self.bar.buttons))
        # The left row loses its last buttons first; its first one stays.
        self.assertNotIn("newButton", overflown)
        menu = QMenu()
        for row_id, _title, _groups in toolbar.ROWS:
            self.bar._fill_overflow_menu(menu, row_id)
            if menu.actions():
                break
        self.assertTrue([a for a in menu.actions() if not a.isSeparator()])
        self.bar.resize(1600, 46)
        QApplication.processEvents()
        self.assertEqual(self.bar.overflown_buttons(), [])
        self.assertFalse(self.bar.buttons["saveButton"].isHidden())
