import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import minimap  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])


class MinimapTestCase(unittest.TestCase):

    def setUp(self):
        self.editor = CodeEditor()
        self.editor.resize(800, 400)
        self.editor.setText("\n".join(f"line {i}" for i in range(600)))
        self.editor.show()

    def tearDown(self):
        self.editor.close()

    def test_shares_document_and_shows_the_editors_lines(self):
        minimap.set_visible(self.editor, True)
        mm = self.editor.minimap
        self.assertTrue(minimap.is_visible(self.editor))
        self.assertEqual(mm.docPointer(), self.editor.docPointer())
        self.assertEqual(mm.width(), minimap.WIDTH)
        self.assertEqual(mm.geometry().left(), self.editor.viewport().geometry().right() + 1 + minimap.BORDER)
        self.editor.setFirstVisibleLine(300)
        mm.sync_from_editor()
        first, last = mm.editor_boundaries()
        self.assertEqual(first, 300)
        self.assertEqual(mm.selectionStart(), self.editor.positionFromLine(300))
        self.assertEqual(mm.selectionEnd(), self.editor.positionFromLine(last + 1))
        self.assertGreater(mm.firstVisibleLine(), 0)

    def test_click_scrolls_editor_and_hide(self):
        minimap.set_visible(self.editor, True)
        mm = self.editor.minimap
        mm.scroll_editor_to(400)
        half = round(self.editor.linesOnScreen() / 2)
        self.assertEqual(self.editor.firstVisibleLine(), 400 - half)
        minimap.set_visible(self.editor, False)
        self.assertFalse(minimap.is_visible(self.editor))

    def test_folds_follow_the_editor(self):
        ed = self.editor
        ed.setFoldLevel(0, 0x400 | 0x2000)
        for line in range(1, 5):
            ed.setFoldLevel(line, 0x401)
        minimap.set_visible(ed, True)
        ed.toggleFold(0)
        ed.minimap.sync_folds()
        self.assertFalse(ed.minimap.foldExpanded(0))


if __name__ == "__main__":
    unittest.main()
