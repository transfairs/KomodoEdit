"""The Places context menu (places-files-popup) and the keys that act on
the Places tree while it has the focus."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from qtedit.find_bar import SEARCH_FILES  # noqa: E402
from qtedit.main_window import MainWindow  # noqa: E402

_app = QApplication.instance() or QApplication([])


class PlacesMenuTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.src = os.path.join(self.root, "src")
        self.dst = os.path.join(self.root, "dst")
        os.mkdir(self.src)
        os.mkdir(self.dst)
        self.a = os.path.join(self.src, "a.txt")
        self.b = os.path.join(self.src, "b.txt")
        for path, text in ((self.a, "one\n"), (self.b, "two\n")):
            with open(path, "w") as f:
                f.write(text)
        self.window = MainWindow(restore=False)
        self.window._places.set_place(self.root)

    def tearDown(self):
        QApplication.clipboard().clear()
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def labels(self, paths):
        menu = QMenu()
        self.window._fill_places_context_menu(menu, paths)
        return {a.text(): a.isEnabled() for a in menu.actions() if not a.isSeparator()}

    def test_menu_items(self):
        labels = self.labels([self.a])
        for label in ("Open", "Compare File With…", "Cut", "Copy", "Find...", "Replace...",
                      "Rename...", "Delete", "Refresh Status", "File Preferences"):
            self.assertIn(label, labels)
        self.assertFalse(labels["Paste"])  # disableIf="file"
        self.assertFalse(labels["Undo"])
        self.assertNotIn("Compare Files...", labels)
        self.assertNotIn("New File From Template...", labels)
        self.assertIn("Compare Files...", self.labels([self.a, self.b]))
        folder = self.labels([self.src])
        self.assertIn("New File From Template...", folder)
        self.assertIn("Make This Folder Root", folder)
        self.assertFalse(folder["File Preferences"])

    def test_cut_paste_undo(self):
        self.window.places_copy([self.a], copying=False)
        self.assertEqual(self.window._places_clipboard(), ([self.a], False))
        self.assertTrue(self.labels([self.dst])["Paste"])
        self.assertTrue(self.window.places_paste([self.dst]))
        moved = os.path.join(self.dst, "a.txt")
        self.assertTrue(os.path.exists(moved))
        self.assertFalse(os.path.exists(self.a))
        self.assertEqual(self.window._places_clipboard()[0], [])  # emptied after a cut
        self.assertTrue(self.labels([self.dst])["Undo"])
        self.assertTrue(self.window.places_undo())
        self.assertTrue(os.path.exists(self.a))
        self.assertFalse(os.path.exists(moved))
        self.assertFalse(self.window.places_undo())

    def test_copy_paste_into_a_files_folder(self):
        self.window.places_copy([self.a, self.b])
        target = os.path.join(self.dst, "c.txt")
        with open(target, "w") as f:
            f.write("")
        self.window.places_paste([target])  # into the file's folder
        self.assertTrue(os.path.exists(os.path.join(self.dst, "a.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.dst, "b.txt")))
        self.assertTrue(os.path.exists(self.a))
        self.assertEqual(self.window._places_clipboard()[1], True)
        self.assertIsNone(self.window._places_undo)

    def test_open_file_follows_undo(self):
        self.window.open_file(self.a)
        editor = self.window._editor()
        self.window.places_copy([self.src], copying=False)
        self.window.places_paste([self.dst])
        moved = os.path.join(self.dst, "src", "a.txt")
        self.assertEqual(editor.filepath, moved)
        self.window.places_undo()
        self.assertEqual(editor.filepath, self.a)

    def test_find_in_folder(self):
        self.window.places_find([self.a])
        bar = self.window._find_bar
        self.assertEqual(bar.search_in(), SEARCH_FILES)
        self.assertEqual(bar._dirs.text(), self.src)
        self.window.places_find([], replace=True)
        self.assertEqual(bar._dirs.text(), self.root)
        self.assertTrue(bar._opt_repl.isChecked())

    def test_compare_file_with(self):
        with mock.patch.object(self.window, "open_diff_window") as diff:
            self.assertTrue(self.window.places_compare_file_with(self.a, ask=lambda _d: self.b))
        diff.assert_called_once_with(self.a, self.b)

    def test_new_file_from_template(self):
        item = mock.Mock(value="hello\n", language="Text")
        editor = self.window.places_new_file_from_template(self.dst, choose=lambda: item,
                                                           ask_name=lambda: "new.txt")
        path = os.path.join(self.dst, "new.txt")
        self.assertEqual(editor.filepath, path)
        with open(path) as f:
            self.assertEqual(f.read(), "hello\n")

    def test_keys_act_on_places_when_focused(self):
        commands = self.window._komodo_commands()
        with mock.patch.object(self.window, "_places_focused", return_value=True), \
                mock.patch.object(self.window._places, "selected_paths", return_value=[self.b]):
            commands["cmd_copy"].run()
            self.assertEqual(self.window._places_clipboard(), ([self.b], True))
            with mock.patch.object(self.window, "open_find_bar") as find:
                commands["cmd_find"].run()
            find.assert_called_once_with(replace=False, search_in=SEARCH_FILES, dirs=self.src)
        self.window.new_file("Text")
        self.window._editor().setText("x")
        self.window._editor().selectAll()
        commands["cmd_copy"].run()  # the editor's selection again
        self.assertEqual(QApplication.clipboard().text(), "x")
