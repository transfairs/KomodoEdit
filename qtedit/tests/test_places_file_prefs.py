import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from qtedit.main_window import MainWindow  # noqa: E402
from qtedit.prefs import get_document_store  # noqa: E402

_app = QApplication.instance() or QApplication([])


class PlacesFilePrefsTestCase(unittest.TestCase):
    """Places' File Preferences... (cmd_editProperties, Alt+Return)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.py")
        with open(self.path, "w") as f:
            f.write("x = 1\n")
        self.window = MainWindow(restore=False)
        self.dialogs = []

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def ask(self, dialog):
        self.dialogs.append(dialog)
        dialog._prefs.set("tabWidth", 3)

    def test_closed_file_keeps_its_prefs(self):
        self.assertTrue(self.window.edit_file_properties([self.path], ask=self.ask))
        self.assertEqual(self.dialogs[0].windowTitle(), "File Preferences")
        self.assertEqual(get_document_store().get(os.path.abspath(self.path)).get("tabWidth"), 3)

    def test_open_file_uses_the_view(self):
        self.window.open_file(self.path)
        editor = self.window._editor()
        self.window.edit_file_properties([self.path], ask=self.ask)
        self.assertIs(self.dialogs[0]._prefs, editor.prefs)

    def test_folders_are_not(self):
        self.assertFalse(self.window.edit_file_properties([self.tmp.name], ask=self.ask))
        self.assertEqual(self.dialogs, [])
        menu = QMenu()
        self.window._fill_places_context_menu(menu, [self.tmp.name])
        action = next(a for a in menu.actions() if a.text() == "File Preferences...")
        self.assertFalse(action.isEnabled())

    def test_key_needs_places_focus(self):
        self.assertFalse(self.window.edit_file_properties(ask=self.ask))
        self.assertTrue(self.window._window_shortcuts["cmd_editProperties"].shortcuts())
