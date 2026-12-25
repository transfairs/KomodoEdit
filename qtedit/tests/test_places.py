import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import places  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


class HelpersTestCase(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "POSIX paths")
    def test_parent_directories(self):
        self.assertEqual(places.parent_directories("/home/mause/src"), [
            ("src", "/home/mause/src"), ("mause", "/home/mause"), ("home", "/home"), ("/", "/")])
        self.assertEqual(places.parent_directories("/"), [("/", "/")])

    def test_parent_directories_windows(self):
        import ntpath
        from unittest import mock
        with mock.patch.object(places.os, "path", ntpath):
            self.assertEqual(places.parent_directories("C:\\Users\\x"), [
                ("x", "C:\\Users\\x"), ("Users", "C:\\Users"), ("C:\\", "C:\\")])

    def test_default_view_filter(self):
        excludes = places.split_patterns(places.DEFAULT_EXCLUDES)
        self.assertTrue(places.name_passes_filter(".config", True, excludes, []))
        self.assertFalse(places.name_passes_filter(".git", True, excludes, []))
        self.assertFalse(places.name_passes_filter("x.pyc", False, excludes, []))
        self.assertFalse(places.name_passes_filter("p.komodoproject", False, excludes, []))

    def test_include_patterns_keep_folders(self):
        self.assertTrue(places.name_passes_filter("src", True, [], ["*.py"]))
        self.assertTrue(places.name_passes_filter("a.py", False, [], ["*.py"]))
        self.assertFalse(places.name_passes_filter("a.js", False, [], ["*.py"]))

    def test_sort_keys(self):
        entries = [("b.txt", False), ("A", True), ("a.txt", False), ("c", True)]

        def order(direction):
            return [n for n, d in sorted(entries, key=lambda e: places.sort_key(*e, direction))]
        self.assertEqual(order(places.SORT_NATURAL), ["A", "c", "a.txt", "b.txt"])
        self.assertEqual(order(places.SORT_ASCENDING), ["A", "a.txt", "b.txt", "c"])


class HistoryTestCase(unittest.TestCase):
    def test_back_and_forward(self):
        h = places.PlaceHistory()
        h.push("/a", "/b")
        h.push("/b", "/c")
        self.assertEqual(h.prev, ["/a", "/b"])
        self.assertEqual(h.back("/c"), "/b")
        self.assertEqual((h.prev, h.forward), (["/a"], ["/c"]))
        self.assertEqual(h.go_forward("/b"), "/c")
        self.assertEqual((h.prev, h.forward), (["/a", "/b"], []))

    def test_new_place_moves_forward_places_back(self):
        """pushHistoryInfo: leaving for a new place keeps the forward
        places, now as previous ones."""
        h = places.PlaceHistory()
        h.prev, h.forward = ["/a"], ["/c", "/d"]
        h.push("/b", "/e")
        self.assertEqual((h.prev, h.forward), (["/a", "/c", "/d", "/b"], []))

    def test_prev_is_capped(self):
        h = places.PlaceHistory()
        for i in range(30):
            h.push(f"/p{i}", f"/p{i + 1}")
        self.assertEqual(len(h.prev), places.HISTORY_MAX_PREV)
        self.assertEqual(h.prev[-1], "/p29")


class PanelTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "sub", "deeper"))
        self.prefs = PrefSet()
        self.panel = places.PlacesPanel(self.prefs)

    def tearDown(self):
        self.panel.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def test_set_place_and_navigate(self):
        sub = os.path.join(self.root, "sub")
        self.assertTrue(self.panel.set_place(self.root, record=False))
        self.assertTrue(self.panel.set_place(sub))
        self.assertEqual(self.panel.root_button.text(), "sub")
        self.assertEqual(self.prefs.get(places.PLACE_PREF), sub)
        self.panel.go_back()
        self.assertEqual(self.panel.place(), self.root)
        self.panel.go_forward()
        self.assertEqual(self.panel.place(), sub)
        self.panel.go_up()
        self.assertEqual(self.panel.place(), self.root)
        self.assertFalse(self.panel.set_place(os.path.join(self.root, "missing")))

    def test_root_menu_lists_parents(self):
        self.panel.set_place(os.path.join(self.root, "sub", "deeper"), record=False)
        self.panel._fill_root_menu()
        labels = [a.text() for a in self.panel._root_menu.actions()]
        self.assertEqual(labels[:3], ["deeper", "sub", os.path.basename(self.root)])
        self.assertEqual(labels[-1], os.path.splitdrive(self.root)[0] + os.sep)  # C:\ on Windows

    def test_tools_menu(self):
        self.panel.set_place(self.root, record=False)
        self.panel._fill_tools_menu()
        labels = [a.text() for a in self.panel._tools_menu.actions() if not a.isSeparator()]
        self.assertEqual(labels, [
            "Open Directory...", "Open Remote Directory...", "Move Up One Directory", "Previous directory in history",
            "Next directory in history", "Show Icons", "Click to Expand", "Default View",
            "Current Project View", "View All", "Sort", "Manage Views...", "Undo"])

    def test_subpanel_toggle(self):
        self.panel.resize(200, 600)
        self.panel.show()
        _app.processEvents()
        default = places.SUBPANEL_DEFAULT_HEIGHT  # as measured in Komodo
        self.assertEqual(self.panel.splitter.sizes()[1], default)
        self.panel.splitter.toggle_subpanel()
        self.assertEqual(self.panel.splitter.sizes()[1], 0)
        self.panel.splitter.toggle_subpanel()
        self.assertEqual(self.panel.splitter.sizes()[1], default)

    def test_indentation_and_toolbar_colour(self):
        # Measured in Komodo 12.10: 18px a level, 10px without icons.
        self.assertEqual(self.panel.tree.delegate.INDENT, 18)
        self.panel.set_show_icons(False)
        self.assertEqual(self.panel.tree.delegate.INDENT, 10)
        self.panel.set_show_icons(True)
        self.assertEqual(self.panel.tree.delegate.INDENT, 18)
        # The toolbar's inner box keeps .status-toolbar's background.
        toolbar = self.panel.findChild(places._ClippingBar, "placesToolbar")
        self.assertTrue(toolbar.inner.property("koStatusToolbar"))


if __name__ == "__main__":
    unittest.main()
