"""Komodo's pane, tab group and window commands that no menu item runs:
Open Files and Places options, focusing panes, tab N, the other tab
group, other windows, Help > List Key Bindings, backwards incremental
search and the minimap's commands."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import keybindings, minimap, openfiles, places  # noqa: E402
from qtedit.main_window import PROJECT_SORT_PREF, MainWindow  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])


class PaneCommandsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = []
        for name in ("a.txt", "b.py", "c.txt"):
            path = os.path.join(self.tmp.name, name)
            with open(path, "w") as f:
                f.write(f"text of {name}\nfoo bar foo\n")
            self.paths.append(path)
        self.window = MainWindow(restore=False)
        for path in self.paths:
            self.window.open_file(path)
        self.commands = self.window._komodo_commands()
        prefs = get_global_prefs()
        for name in (openfiles.PREF_GROUPING, openfiles.PREF_GROUPING_TYPE, openfiles.PREF_SORTING_TYPE,
                     openfiles.PREF_SORTING_DIR, places.SORT_PREF, PROJECT_SORT_PREF):
            self.addCleanup(prefs.delete, name)

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        # Gone for good, its toolbar's timer and pref hooks with it.
        _app.sendPostedEvents(self.window, QEvent.Type.DeferredDelete)
        _app.processEvents()
        self.tmp.cleanup()

    def run_command(self, name):
        command = self.commands[name]
        self.assertTrue(command.enabled is None or command.enabled(), name)
        command.run()

    def test_open_files_options(self):
        prefs = get_global_prefs()
        self.run_command("cmd_openfilesGroupByExt")
        self.assertEqual(prefs.get(openfiles.PREF_GROUPING_TYPE), "byExt")
        self.run_command("cmd_openfilesSortLastOpened")
        self.assertEqual(prefs.get(openfiles.PREF_SORTING_TYPE), "byLastOpen")
        self.assertEqual(prefs.get(openfiles.PREF_SORTING_DIR), "DESC")
        self.run_command("cmd_openfilesSortAscending")
        self.assertEqual(prefs.get(openfiles.PREF_SORTING_DIR), "ASC")
        self.run_command("cmd_openfilesGrouping")  # off: the group options go grey
        self.assertFalse(prefs.get(openfiles.PREF_GROUPING))
        self.assertFalse(self.commands["cmd_openfilesGroupByLang"].enabled())

    def test_places_options(self):
        tree = self.window._places.tree
        shown = tree.delegate.show_icons
        self.run_command("cmd_places_showFileIcons")
        self.assertEqual(tree.delegate.show_icons, not shown)
        self.run_command("cmd_placeView_sortDescending")
        self.assertEqual(self.window._places.filter_model.direction(), places.SORT_DESCENDING)
        self.window._places.set_place(self.tmp.name)
        self.run_command("cmd_places_goUpOneFolder")
        self.assertEqual(self.window._places.place(), os.path.dirname(self.tmp.name))
        self.run_command("cmd_goPreviousPlace")
        self.assertEqual(self.window._places.place(), self.tmp.name)

    def test_tab_number_and_switch_pane(self):
        group = self.window.tabs.active
        self.run_command("cmd_buffer1")
        self.assertIs(self.window._editor(), group.widget(0))
        self.run_command("cmd_buffer3")
        self.assertIs(self.window._editor(), group.widget(2))
        self.assertFalse(self.commands["cmd_buffer9"].enabled())
        self.assertFalse(self.commands["cmd_switchpane"].enabled())
        moved = self.window._editor()
        self.commands["cmd_movetab"].run()  # the current file to the other group
        self.run_command("cmd_buffer1")
        self.assertIs(self.window._editor(), moved)
        self.run_command("cmd_switchpane")
        self.assertIsNot(self.window._editor(), moved)
        self.run_command("cmd_switchpane")
        self.assertIs(self.window._editor(), moved)

    def test_toggle_panels(self):
        panes = [self.window.left_pane, self.window.bottom_pane, self.window.right_pane]
        self.window.show()
        self.window.left_pane.setVisible(True)
        self.run_command("cmd_togglePanels")
        self.assertFalse(any(p.isVisible() for p in panes))
        self.run_command("cmd_togglePanels")
        self.assertTrue(all(p.isVisible() for p in panes))

    def test_focus_pane_never_collapses(self):
        self.window.show()
        self.run_command("cmd_focusProjectPane")
        self.assertTrue(self.window.left_pane.isVisible())
        self.run_command("cmd_focusProjectPane")
        self.assertTrue(self.window.left_pane.isVisible())

    def test_show_keybindings(self):
        with mock.patch("qtedit.main_window.QDesktopServices.openUrl") as open_url:
            path = self.window.show_keybindings()
        self.addCleanup(os.remove, path)
        open_url.assert_called_once()
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("Komodo Keybindings [", text)
        self.assertIn("<h2>Editor</h2>", text)
        self.assertIn("Ctrl+S", text)

    def test_key_table_lists_bound_commands_only(self):
        bindings = keybindings.Bindings("binding cmd_save Ctrl+S\n")
        text = keybindings.key_table_html("Mine", bindings)
        self.assertIn("Komodo Keybindings [Mine]", text)
        self.assertEqual(text.count("<tr><td><p>"), 1)

    def test_incremental_search_backwards(self):
        ed = self.window._editor()
        ed.setText("foo x foo y foo")
        ed.gotoPos(11)
        self.run_command("cmd_startIncrementalSearchBackwards")
        self.window._isearch_bar._textbox.setText("foo")
        self.window._isearch_bar._on_input("foo")
        self.assertEqual((ed.selectionStart(), ed.selectionEnd()), (6, 9))

    def test_minimap_commands(self):
        ed = self.window._editor()
        self.assertFalse(self.commands["cmd_minimap_hide"].enabled())
        minimap.set_visible(ed, True)
        self.run_command("cmd_minimap_fontZoomIn")
        self.assertEqual(ed.minimap.zoom(), minimap.DEFAULT_ZOOM + 1)
        self.run_command("cmd_minimap_fontZoomReset")
        self.assertEqual(ed.minimap.zoom(), minimap.DEFAULT_ZOOM)
        self.run_command("cmd_minimap_hide")
        self.assertFalse(minimap.is_visible(ed))
        self.assertFalse(ed.prefs.get(minimap.PREF))

    def test_other_window(self):
        other = MainWindow(restore=False)
        self.addCleanup(other.deleteLater)
        self.addCleanup(other.close_without_asking)
        self.assertIs(self.window.focus_other_window(1), other)
        self.assertIs(other.focus_other_window(1), self.window)


if __name__ == "__main__":
    unittest.main()
