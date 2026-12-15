import json
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit.snippets import ANCHOR_MARKER, CURRENTPOS_MARKER  # noqa: E402
from qtedit.toolbox import model  # noqa: E402

_app = QApplication.instance() or QApplication([])


class ModelTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_display_name(self):
        self.assertEqual(model.snippet_display_name("  print(x)\n"), "print(x)")
        self.assertEqual(model.snippet_display_name("for i in range(10):\n    total += values[i]\n"),
                         "for i in range(10): ... values[i]")

    def test_unique_path(self):
        folder = self.tmp.name
        self.assertEqual(model.unique_item_path(folder, "a b/c"), os.path.join(folder, "a_b_c.komodotool"))
        open(os.path.join(folder, "a_b_c.komodotool"), "w").close()
        self.assertEqual(model.unique_item_path(folder, "a b/c"), os.path.join(folder, "a_b_c-1.komodotool"))
        long_name = "abcdefghij" * 3 + "xyzzy plugh"
        self.assertEqual(os.path.basename(model.unique_item_path(folder, long_name)),
                         "abcdefghij" * 3 + "xyzzy_plugh.komodotool")  # cut after the word at 32
        self.assertEqual(os.path.basename(model.unique_item_path(folder, "a" * 45)), "a" * 32 + ".komodotool")

    def test_snippet(self):
        path = model.create_snippet_from_text(self.tmp.name, "100% [[%s]] done")
        with open(path) as f:
            data = json.load(f)
        self.assertEqual(data["type"], "snippet")
        self.assertEqual(data["name"], "100% [[%s]] done")
        self.assertEqual(data["set_selection"], "true")
        self.assertEqual("".join(data["value"]), ANCHOR_MARKER + "100%% [[%s]] done" + CURRENTPOS_MARKER)


class WindowTestCase(unittest.TestCase):
    def test_command(self):
        from qtedit.main_window import MainWindow
        window = MainWindow()
        try:
            command = window._komodo_commands()["cmd_makeSnippetFromSelection"]
            editor = window.new_file("Python")
            editor.setText("x = 1\n")
            self.assertFalse(command.enabled())
            editor.setSel(0, 5)
            self.assertTrue(command.enabled())
            path = window.make_snippet_from_selection()
            self.assertEqual(os.path.dirname(path), window._toolbox_root)
            self.assertEqual(os.path.basename(path), "x_=_1.komodotool")
            os.remove(path)
        finally:
            window.close_without_asking()
            window.deleteLater()
            _app.processEvents()
