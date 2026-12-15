"""Toolbox snippets and Tab in the real main window."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import main_window  # noqa: E402
from qtedit.toolbox import model as toolbox_model  # noqa: E402

_app = QApplication.instance() or QApplication([])


class MainWindowSnippetTestCase(unittest.TestCase):
    def setUp(self):
        self.window = main_window.MainWindow()
        self.editor = self.window.new_file()

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def text(self):
        return bytes(self.editor.getText(self.editor.length() + 1)).decode().rstrip("\0")

    def test_snippet_fields_and_tab(self):
        item = toolbox_model.ToolboxItem(
            name="def", type=toolbox_model.SNIPPET,
            value="def [[%tabstop1:name]]([[%tabstop2:args]]):\n    [[%tabstop]]",
            data={"set_selection": "false", "indent_relative": "true"})
        self.window._insert_snippet(item)
        # An empty field at the end of the buffer marks an added newline.
        self.assertEqual(self.text(), "def name(args):\n    \n")
        self.assertEqual((self.editor.selectionStart(), self.editor.selectionEnd()), (4, 8))
        self.window._run_command_id("cmd_indent")
        self.assertEqual((self.editor.selectionStart(), self.editor.selectionEnd()), (9, 13))
        self.window._run_command_id("cmd_indent")
        self.assertEqual(self.editor.currentPos(), self.editor.length() - 1)

    def test_set_selection_from_markers(self):
        item = toolbox_model.ToolboxItem(
            name="sel", type=toolbox_model.SNIPPET, value="a!@#_anchorbc!@#_currentPosd",
            data={"set_selection": "true"})
        self.window._insert_snippet(item)
        self.assertEqual(self.text(), "abcd")
        self.assertEqual((self.editor.anchor(), self.editor.currentPos()), (1, 3))


if __name__ == "__main__":
    unittest.main()
