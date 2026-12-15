"""editRestoreFoldPoints and editEnableMouseZoom in the real main window."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import main_window  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])

SOURCE = "def a():\n    return 1\n\n\ndef b():\n    return 2\n"


class FoldPointsTestCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._dir.name, "folds.py")
        with open(self.path, "w") as f:
            f.write(SOURCE)
        get_global_prefs().set("editRestoreFoldPoints", True)
        self.window = main_window.MainWindow()

    def tearDown(self):
        get_global_prefs().delete("editRestoreFoldPoints")
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self._dir.cleanup()

    def test_folds_come_back(self):
        self.window.open_file(self.path)
        editor = self.window._editor()
        editor.toggleFold(4)
        self.window._close_tab(self.window.tabs.currentIndex(), offer_to_save=False)
        self.window.open_file(self.path)
        editor = self.window._editor()
        self.assertFalse(editor.foldExpanded(4))
        self.assertTrue(editor.foldExpanded(0))
        self.assertEqual(editor.prefs.get("foldPoints"), [4])

    def test_bookmarks_come_back(self):
        from qtedit import editor_commands
        self.window.open_file(self.path)
        editor = self.window._editor()
        for line in (1, 4):
            editor.gotoLine(line)
            editor_commands.toggle_bookmark(editor)
        editor_commands.toggle_quick_bookmark(editor, 2)  # quick ones are for the session
        self.window._close_tab(self.window.tabs.currentIndex(), offer_to_save=False)
        self.window.open_file(self.path)
        editor = self.window._editor()
        self.assertEqual(editor.prefs.get("bookmarks"), [1, 4])
        mask = 1 << editor_commands.MARKNUM_BOOKMARK
        self.assertEqual([editor.markerNext(0, mask), editor.markerNext(2, mask)], [1, 4])
        self.assertEqual(editor.markerGet(4), mask)
        editor_commands.remove_all_bookmarks(editor)
        self.window._close_tab(self.window.tabs.currentIndex(), offer_to_save=False)
        self.window.open_file(self.path)
        self.assertIsNone(self.window._editor().prefs.get("bookmarks"))

    def test_mouse_zoom_off_scrolls(self):
        self.window.open_file(self.path)
        editor = self.window._editor()
        editor.setText("\n".join(map(str, range(300))))
        editor.prefs.set("editEnableMouseZoom", False)
        event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False)
        editor.wheelEvent(event)
        self.assertEqual(editor.zoom(), 0)
        self.assertGreater(editor.firstVisibleLine(), 0)


if __name__ == "__main__":
    unittest.main()
