"""Default-scheme keys of commands that have no menu item: word parts,
line transposition, Find Next Selected, find results, zoom reset and
the Places / Toolbox toggles."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import editor_commands, keybindings  # noqa: E402
from qtedit.find_in_files import FileHit  # noqa: E402
from qtedit.main_window import MainWindow  # noqa: E402

_app = QApplication.instance() or QApplication([])


class EditingKeysTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.txt")
        with open(self.path, "w") as f:
            f.write("one\ntwo\nthree\n")
        self.window = MainWindow(restore=False)
        self.window.open_file(self.path)
        self.ed = self.window._editor()
        self.commands = self.window._komodo_commands()

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def text(self):
        return bytes(self.ed.getText(self.ed.length() + 1)).decode().rstrip("\0")

    def test_keys_are_bound(self):
        tree = keybindings.current().tree
        for key, command_id in (("Alt+Up", "cmd_lineTransposeUp"), ("Ctrl+F3", "cmd_findNextSelected"),
                                ("Ctrl+0", "cmd_fontZoomReset"), ("Ctrl+Shift+P", "cmd_viewPlaces")):
            self.assertEqual(tree.get(tuple(keybindings.sequence_of(key))), command_id)
            self.assertTrue(self.window._window_shortcuts[command_id].shortcuts())

    def test_transpose_keeps_column(self):
        self.ed.gotoPos(self.ed.positionFromLine(1) + 2)
        self.commands["cmd_lineTransposeUp"].run()
        self.assertEqual(self.text(), "two\none\nthree\n")
        self.assertEqual(self.ed.currentPos(), 2)
        self.commands["cmd_lineTransposeDown"].run()
        self.commands["cmd_lineTransposeDown"].run()
        self.assertEqual(self.text(), "one\nthree\ntwo\n")
        self.assertEqual(self.ed.currentPos(), self.ed.positionFromLine(2) + 2)
        self.ed.undo()
        self.assertEqual(self.text(), "one\ntwo\nthree\n")

    def test_transpose_selection(self):
        self.ed.setSel(self.ed.positionFromLine(1), self.ed.positionFromLine(3))
        self.assertTrue(editor_commands.transpose_line(self.ed, True))
        self.assertEqual(self.text(), "two\nthree\none\n")

    def test_find_next_selected(self):
        self.ed.setText("foo bar foo bar Foo")
        self.ed.gotoPos(1)
        self.commands["cmd_findNextSelected"].run()
        self.assertEqual((self.ed.selectionStart(), self.ed.selectionEnd()), (8, 11))
        self.commands["cmd_findNextSelected"].run()  # smart case: wraps past "Foo"
        self.assertEqual((self.ed.selectionStart(), self.ed.selectionEnd()), (16, 19))
        self.commands["cmd_findPreviousSelected"].run()
        self.assertEqual((self.ed.selectionStart(), self.ed.selectionEnd()), (8, 11))

    def test_find_selected_is_literal(self):
        self.ed.setText("a.c abc a.c")
        self.ed.setSel(0, 3)
        self.window.find_selected(False)
        self.assertEqual((self.ed.selectionStart(), self.ed.selectionEnd()), (8, 11))

    def test_zoom_reset(self):
        self.ed.setZoom(5)
        self.commands["cmd_fontZoomReset"].run()
        self.assertEqual(self.ed.zoom(), 0)

    def test_overtype(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QWidget
        self.window.show()
        QWidget.setFocus(self.ed)
        _app.processEvents()
        QTest.keyClick(self.ed, Qt.Key.Key_Insert)  # once, not by both Scintilla and the shortcut
        self.assertTrue(self.ed.overtype())
        self.assertTrue(self.commands["cmd_toggleOvertype"].checked())
        self.commands["cmd_toggleOvertype"].run()
        self.assertFalse(self.ed.overtype())

    def test_word_parts(self):
        self.ed.setText("fooBarBaz")
        self.ed.gotoPos(0)
        self.commands["cmd_wordPartRight"].run()
        self.assertEqual(self.ed.currentPos(), 3)
        self.commands["cmd_wordPartRightExtend"].run()
        self.assertEqual((self.ed.selectionStart(), self.ed.selectionEnd()), (3, 6))

    def test_toggle_places(self):
        self.window.show()
        pane = self.window.pane_with("placesViewbox")
        pane.setVisible(False)
        self.commands["cmd_viewPlaces"].run()
        self.assertTrue(pane.isVisible())
        self.assertEqual(pane.current_widget_id(), "placesViewbox")
        self.commands["cmd_viewPlaces"].run()
        self.assertFalse(pane.isVisible())

    def test_next_result(self):
        hits = [FileHit(self.path, n + 1, 0, text, 0, 2) for n, text in enumerate(("one", "two", "three"))]
        self.window.show()
        self.window._on_find_in_files_hits(hits)
        self.assertTrue(self.commands["cmd_findNextResult"].run() is not False)
        self.assertEqual(self.ed.lineFromPosition(self.ed.currentPos()), 0)
        self.window.jump_to_find_result(1)
        self.window.jump_to_find_result(1)
        self.assertEqual(self.ed.lineFromPosition(self.ed.currentPos()), 2)
        self.window.jump_to_find_result(1)  # wraps
        self.assertEqual(self.ed.lineFromPosition(self.ed.currentPos()), 0)
        self.window.jump_to_find_result(-1)
        self.assertEqual(self.ed.lineFromPosition(self.ed.currentPos()), 2)

    def test_next_result_empty(self):
        self.window.show()
        self.window._on_find_in_files_hits([])
        with mock.patch("qtedit.main_window.alert") as alert:
            self.assertFalse(self.window.jump_to_find_result(1))
        alert.assert_called_once()

    def test_next_result_needs_the_tab(self):
        self.window.pane_with("findresults_tabpanel").setVisible(False)
        with mock.patch("qtedit.main_window.alert") as alert:
            self.assertFalse(self.window.jump_to_find_result(1))
        alert.assert_not_called()


class AccesskeysTestCase(unittest.TestCase):
    def test_disable_accesskeys(self):
        from qtedit.prefs import get_global_prefs
        window = MainWindow(restore=False)
        try:
            titles = lambda: [a.text() for a in window.menuBar().actions()]  # noqa: E731
            self.assertIn("&File", titles())
            get_global_prefs().set("keybindingDisableAccesskeys", True)
            self.assertIn("File", titles())
            self.assertFalse(any("&" in t for t in titles()))
            get_global_prefs().set("keybindingDisableAccesskeys", False)
            self.assertIn("&File", titles())
        finally:
            get_global_prefs().set("keybindingDisableAccesskeys", False)
            window.close_without_asking()
            window.deleteLater()
            _app.processEvents()


class PaneLayoutTestCase(unittest.TestCase):
    def test_layout_prefs_switch_the_panes(self):
        """uilayout's ui.tabs.sidepanes.*.layout observer."""
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
        window = MainWindow(restore=False)
        try:
            self.assertEqual(window.left_pane.pane_type(), "icons")
            prefs.set("ui.tabs.sidepanes.left.layout", "vertical")
            prefs.set("ui.tabs.sidepanes.bottom.layout", "sidebar")
            self.assertEqual(window.left_pane.pane_type(), "vertical")
            self.assertEqual(window.bottom_pane.pane_type(), "sidebar")
            self.assertEqual(window.right_pane.pane_type(), "icons")
        finally:
            prefs.set("ui.tabs.sidepanes.left.layout", "icons")
            prefs.set("ui.tabs.sidepanes.bottom.layout", "horizontal")
            window.close_without_asking()
            window.deleteLater()
            _app.processEvents()


class FindResultsInViewTestCase(unittest.TestCase):
    """find_in_view: "Open find results as file tabs"."""

    def setUp(self):
        from qtedit.prefs import get_global_prefs
        self.prefs = get_global_prefs()
        self.prefs.set("find_in_view", True)
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.txt")
        with open(self.path, "w") as f:
            f.write("one\n")
        self.window = MainWindow(restore=False)

    def tearDown(self):
        self.prefs.set("find_in_view", False)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def test_tab_and_back(self):
        from qtedit.main_window import FindResultsView
        window = self.window
        window._on_find_in_files_hits([FileHit(self.path, 1, 0, "one", 0, 3)])
        view = window.tabs.currentWidget()
        self.assertIsInstance(view, FindResultsView)
        self.assertNotIn("findresults_tabpanel", window.bottom_pane.widget_ids())
        self.assertEqual(view.findChild(type(window._results_view)), window._results_view)
        self.assertEqual(window._results_view.topLevelItemCount(), 1)
        window._on_find_in_files_hits([])  # the same tab again
        self.assertEqual([w for w in (window.tabs.widget(i) for i in range(window.tabs.count()))
                          if isinstance(w, FindResultsView)], [view])
        window._close_tab(window.tabs.indexOf(view))
        self.assertIn("findresults_tabpanel", window.bottom_pane.widget_ids())
        self.assertIsNone(window._find_results_tab)
        self.prefs.set("find_in_view", False)
        window._on_find_in_files_hits([FileHit(self.path, 1, 0, "one", 0, 3)])
        self.assertEqual(window.bottom_pane.current_widget_id(), "findresults_tabpanel")
