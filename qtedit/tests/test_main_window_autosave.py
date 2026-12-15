"""Auto-recovery in the real main window (autosave.py)."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import autosave, main_window  # noqa: E402

_app = QApplication.instance() or QApplication([])


class MainWindowAutosaveTestCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._dir.name, "notes.txt")
        with open(self.path, "w") as f:
            f.write("saved\n")
        self.window = main_window.MainWindow()

    def tearDown(self):
        autosave.remove(self.path)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self._dir.cleanup()

    def edit(self):
        self.window.open_file(self.path)
        editor = self.window._editor()
        editor.insertText(0, "unsaved ")
        return editor

    def test_dirty_files_get_a_backup_until_saved(self):
        editor = self.edit()
        self.window._autosave()
        self.assertTrue(autosave.have(self.path))
        self.assertEqual(autosave.read(self.path), "unsaved saved\n")
        self.window._save_editor(editor)
        self.assertFalse(autosave.have(self.path))

    def test_undo_to_the_saved_text_removes_the_backup(self):
        editor = self.edit()
        self.window._autosave()
        editor.undo()
        self.assertFalse(autosave.have(self.path))

    def test_no_backup_while_disabled(self):
        self.edit()
        main_window.get_global_prefs().set(autosave.PREF, 0)
        try:
            self.window._autosave()
        finally:
            main_window.get_global_prefs().set(autosave.PREF, 30)
        self.assertFalse(autosave.have(self.path))

    def test_closing_without_saving_discards_the_backup(self):
        self.edit()
        self.window._autosave()
        index = self.window.tabs.currentIndex()
        self.window._close_tab(index, offer_to_save=False)
        self.assertFalse(autosave.have(self.path))

    def test_a_left_backup_is_offered_on_open(self):
        autosave.save(self.path, "recovered\n")
        with mock.patch.object(main_window, "yes_no", return_value="Yes") as ask:
            self.window.open_file(self.path)
        self.assertIn("was not properly saved", ask.call_args[0][1])
        editor = self.window._editor()
        self.assertEqual(editor.current_text(), "recovered\n")
        self.assertTrue(editor.modify())

    def test_a_declined_backup_goes(self):
        autosave.save(self.path, "recovered\n")
        with mock.patch.object(main_window, "yes_no", return_value="No"):
            self.window.open_file(self.path)
        self.assertEqual(self.window._editor().current_text(), "saved\n")
        self.assertFalse(autosave.have(self.path))


if __name__ == "__main__":
    unittest.main()
