import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import places_dnd  # noqa: E402
from qtedit.prefs import PrefSet, get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])


def write(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


class LogicTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def p(self, *parts):
        return os.path.join(self.root, *parts)

    def test_drop_problems(self):
        a, b = self.p("a"), self.p("a", "b")
        self.assertIn("onto itself", places_dnd.drop_problem([a], a, False))
        self.assertIn("onto its parent", places_dnd.drop_problem([b], a, False))
        self.assertIsNone(places_dnd.drop_problem([b], a, True))  # copying next to itself
        self.assertIn("onto its descendant", places_dnd.drop_problem([a], b, True))
        self.assertIsNone(places_dnd.drop_problem([b], self.p("c"), False))
        self.assertIsNone(places_dnd.drop_problem([self.p("ab")], a, False))

    def test_conflicts(self):
        src = write(self.p("src", "f.txt"))
        os.makedirs(self.p("dst"))
        self.assertEqual(places_dnd.conflict(src, self.p("dst"), False), places_dnd.OK)
        self.assertEqual(places_dnd.conflict(src, self.p("src"), False), places_dnd.MOVE_SAME_DIR)
        self.assertEqual(places_dnd.conflict(src, self.p("src"), True), places_dnd.COPY_FILENAME_CONFLICT)
        write(self.p("dst", "f.txt"))
        self.assertEqual(places_dnd.conflict(src, self.p("dst"), False),
                         places_dnd.MOVE_OTHER_DIR_FILENAME_CONFLICT)
        self.assertEqual(places_dnd.conflict(src, self.p("dst"), True), places_dnd.COPY_FILENAME_CONFLICT)
        os.makedirs(self.p("src", "d"))
        os.makedirs(self.p("dst", "d"))
        self.assertEqual(places_dnd.conflict(self.p("src", "d"), self.p("dst"), False),
                         places_dnd.COPY_MOVE_WOULD_KILL_DIR)
        self.assertEqual(places_dnd.conflict(self.p("src", "d"), self.p("dst"), True), places_dnd.OK)

    def test_suggested_name(self):
        taken = {"a Copy.txt", "a Copy 2.txt"}
        self.assertEqual(places_dnd.suggested_name("a.txt", "", lambda n: n in taken), ("a Copy 3.txt", 1, 8))
        self.assertEqual(places_dnd.suggested_name("a.txt", "", lambda n: False), ("a Copy.txt", 1, 6))
        self.assertEqual(places_dnd.suggested_name("Makefile", "", lambda n: False),
                         ("Makefile Copy", 8, 13))
        self.assertEqual(places_dnd.suggested_name("a Copy 7.py", "", lambda n: False), ("a Copy 8.py", 1, 8))

    def test_first_use_means_dont_ask(self):
        prefs = PrefSet()
        places_dnd.first_use(prefs)
        self.assertEqual((prefs.get(places_dnd.ALLOW_PREF), prefs.get("donotask_placesAllowDragDropItemsToFolders"),
                          prefs.get("donotask_action_placesAllowDragDropItemsToFolders")), (False, True, "Yes"))
        prefs.set("donotask_placesAllowDragDropItemsToFolders", False)
        places_dnd.first_use(prefs)
        self.assertFalse(prefs.get("donotask_placesAllowDragDropItemsToFolders"))

    def test_transfer_merges_copied_folders(self):
        write(self.p("src", "d", "one"))
        write(self.p("dst", "d", "two"))
        places_dnd.transfer(self.p("src", "d"), self.p("dst"), True)
        self.assertEqual(sorted(os.listdir(self.p("dst", "d"))), ["one", "two"])
        self.assertTrue(os.path.exists(self.p("src", "d", "one")))
        os.makedirs(self.p("x"))
        moved = places_dnd.transfer(self.p("src", "d"), self.p("x"), False)
        self.assertEqual(moved, self.p("x", "d"))
        self.assertFalse(os.path.exists(self.p("src", "d")))


class WindowDropTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.main_window import MainWindow
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.window = MainWindow()
        prefs = get_global_prefs()
        for name in ("placesAllowDragDropItemsToFolders", "donotask_placesAllowDragDropItemsToFolders",
                     "donotask_action_placesAllowDragDropItemsToFolders"):
            prefs.delete(name)

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def p(self, *parts):
        return os.path.join(self.root, *parts)

    def test_first_move_doesnt_ask_and_moves_the_open_view(self):
        src = write(self.p("src", "f.py"), "print(1)\n")
        os.makedirs(self.p("dst"))
        self.window.open_file(src)
        editor = self.window._editor()
        with mock.patch("qtedit.dialogs.MessageDialog.ask", side_effect=AssertionError("asked")):
            self.assertTrue(self.window.places_drop([src], self.p("dst"), False))
        self.assertFalse(os.path.exists(src))
        self.assertEqual(editor.filepath, self.p("dst", "f.py"))
        self.assertIn("Moved", self.window.status_bar.currentMessage())

    def test_never_drag(self):
        prefs = get_global_prefs()
        places_dnd.first_use(prefs)
        prefs.set("donotask_action_placesAllowDragDropItemsToFolders", "No")
        src = write(self.p("src", "f"))
        os.makedirs(self.p("dst"))
        self.assertFalse(self.window.places_drop([src], self.p("dst"), False))
        self.assertTrue(os.path.exists(src))
        self.assertEqual(self.window.status_bar.currentMessage(), places_dnd.DRAG_SUPPRESSED)

    def test_problem_is_reported(self):
        a = self.p("a")
        os.makedirs(a)
        self.assertFalse(self.window.places_drop([a], a, True))
        self.assertIn("onto itself", self.window.status_bar.currentMessage())

    def test_copy_with_new_name(self):
        src = write(self.p("f.txt"), "one")
        with mock.patch("qtedit.main_window.custom_buttons", return_value=places_dnd.COPY_WITH_NEW_NAME) as ask, \
                mock.patch("qtedit.main_window.prompt", return_value="g.txt") as name:
            self.assertTrue(self.window.places_drop([src], self.root, True))
        self.assertEqual(ask.call_args.args[1], "Save file f.txt with a new name, or overwrite?")
        self.assertEqual(name.call_args.args[:4], ("File f Copy.txt exists", "f Copy.txt",
                                                   places_dnd.NEW_NAME_TITLE, (1, 6)))
        with open(self.p("g.txt")) as f:
            self.assertEqual(f.read(), "one")
        self.assertTrue(os.path.exists(src))

    def test_unsaved_changes_question(self):
        src = write(self.p("src", "f.txt"), "one")
        os.makedirs(self.p("dst"))
        self.window.open_file(src)
        self.window._editor().insertText(0, "zero ")
        with mock.patch("qtedit.main_window.yes_no", return_value="No") as ask:
            self.assertFalse(self.window.places_drop([src], self.p("dst"), True))
        self.assertEqual(ask.call_args.args[1], f"The file {src} has unsaved changes. Copy without saving?")
        self.assertFalse(os.path.exists(self.p("dst", "f.txt")))

    def test_files_of_a_moved_folder_follow(self):
        src = write(self.p("src", "d", "f.txt"), "one")
        os.makedirs(self.p("dst"))
        self.window.open_file(src)
        editor = self.window._editor()
        self.window.places_drop([self.p("src", "d")], self.p("dst"), False)
        self.assertEqual(editor.filepath, self.p("dst", "d", "f.txt"))

    def test_tree_drop_targets(self):
        write(self.p("d", "inner.txt"))
        write(self.p("top.txt"))
        places = self.window._places
        places.set_place(self.root)
        tree = places.tree
        tree.files_dropped.disconnect(self.window.places_drop)
        seen = []
        tree.files_dropped.connect(lambda paths, target, copying: seen.append((paths, target, copying)))
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(self.p("top.txt"))])
        event = QDropEvent(QPoint(1, 1000), Qt.DropAction.MoveAction, data, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.ControlModifier)
        tree.dropEvent(event)
        self.assertEqual(seen, [([self.p("top.txt")], self.root, True)])
        index = places.filter_model.mapFromSource
        self.assertEqual(places.drop_target(index(places._fs_model.index(self.p("d")))), self.p("d"))
        self.assertEqual(places.drop_target(index(places._fs_model.index(self.p("d", "inner.txt")))), self.p("d"))
        self.assertEqual(places.drop_target(index(places._fs_model.index(self.p("top.txt")))), self.root)
