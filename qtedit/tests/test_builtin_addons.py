"""The add-ons qtedit ships (qtedit/addons: Focus Mode, Track Changes,
.editorconfig Support), the add-on API they use, and Editor > Save
Options (save_cleanup.py)."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu, QTabWidget  # noqa: E402

from qtedit import addons, keybindings, prefs, prefs_panels, save_cleanup, toolbar  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.menus import Command  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

from tests.test_addons import FakeWindow  # noqa: E402

_app = QApplication.instance() or QApplication([])

FOCUSMODE = "focusmode@activestate.com"
TRACKCHANGES = "trackchanges@activestate.com"
EDITORCONFIG = "editorconfig@activestate.com"
EDITSMART = "chrome://komodo/content/pref/pref-editsmart.xul"


class Window(FakeWindow):
    """FakeWindow with tabs, a toolbar and the View menu."""
    NODES = FakeWindow.NODES + [{"type": "menu", "id": "menu_view", "label": "View", "children": [
        {"type": "menuitem", "id": "c", "label": "Full Screen", "command": "cmd_viewFullScreen"},
        {"type": "menu", "id": "menu_view_tabs", "label": "Tabs & Sidebars", "children": [
            {"type": "menuitem", "id": "d", "label": "Places", "command": "cmd_places"}]}]}]

    def __init__(self, prefs_):
        super().__init__()
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        # Shown panes would be top-level windows otherwise.
        for pane in (self.left_pane, self.right_pane, self.bottom_pane):
            pane.setParent(self)
        self.commands["cmd_toggleToolbars"] = Command(
            lambda: self._toolbar.setVisible(self._toolbar.isHidden()))
        self.commands["cmd_toggleMenubar"] = Command(
            lambda: self.menuBar().setVisible(self.menuBar().isHidden()))
        self._toolbar = toolbar.KomodoToolbar(prefs_, self.commands, parent=self)

    def _editor(self):
        return self.tabs.currentWidget()

    def open(self, path, text=None):
        editor = CodeEditor()
        if text is None:
            with open(path, encoding="utf-8", newline="") as f:
                text = f.read()
        editor.setText(text)
        editor.emptyUndoBuffer()
        editor.setSavePoint()
        editor.filepath = path
        editor.use_prefs(PrefSet(prefs.get_global_prefs()))
        self.tabs.addTab(editor, os.path.basename(path))
        addons.manager().emit("view_opened", self, editor)
        self.tabs.setCurrentWidget(editor)
        addons.manager().emit("current_view_changed", self, editor)
        return editor


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.prefs = PrefSet()
        saved = prefs._global_prefs
        prefs._global_prefs = self.prefs
        self.addCleanup(setattr, prefs, "_global_prefs", saved)
        patcher = mock.patch.object(addons, "data_dir_for",
                                    side_effect=lambda i: os.path.join(self.tmp, "data", i))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.manager = addons.AddonManager(addons.SYSTEM_DIR, lambda: os.path.join(self.tmp, "user"),
                                           self.prefs)
        addons.set_manager(self.manager)
        self.addCleanup(addons.set_manager, None)
        keybindings.clear_cache()
        self.addCleanup(keybindings.clear_cache)
        self.addCleanup(self.manager.stop_all)
        self.window = Window(self.prefs)
        self.manager.window_opened(self.window)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close_window)

    def write(self, name, text):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return path


class SystemAddonsTestCase(_Base):
    def test_shipped_and_active(self):
        for addon_id in (FOCUSMODE, TRACKCHANGES, EDITORCONFIG):
            package = self.manager.get(addon_id)
            self.assertTrue(package.system, addon_id)
            self.assertTrue(package.active, (addon_id, package.error))

    def test_disabling_undoes_everything(self):
        editor = self.window.open(self.write("a.txt", "one\n"))
        self.manager.disable(TRACKCHANGES)
        self.assertEqual(editor.marginWidthN(2), 0)
        self.assertNotIn("cmd_trackchanges_nextChange", self.window.commands)
        self.assertNotIn("trackchanges_enabled", prefs.ADDON_DEFAULTS)
        self.manager.disable(FOCUSMODE)
        self.assertNotIn("toggleFocusMode", self.window._toolbar.buttons)
        self.assertIsNone(toolbar.find_button("toggleFocusMode"))
        self.manager.enable(TRACKCHANGES)
        self.assertEqual(editor.marginWidthN(2), 6)


class FocusModeTestCase(_Base):
    def test_menu_button_and_command(self):
        view = self.window.menuBar().findChild(QMenu, "menu_view")
        labels = [a.text().replace("&&", "&") for a in view.actions()]
        self.assertEqual(labels.index("Toggle Focus Mode") + 1, labels.index("Tabs & Sidebars"))
        group, _button = toolbar.find_button("toggleFocusMode")
        self.assertEqual([b.id for b in group.buttons][:2], ["toggleFocusMode", "toggleLeftPane"])
        self.assertIn("toggleFocusMode", self.window._toolbar.buttons)
        self.assertIn("cmd_focusmode", self.window.commands)

    def test_toggle_hides_and_restores(self):
        w = self.window
        w.left_pane.setVisible(True)
        w.right_pane.setVisible(False)
        w.bottom_pane.setVisible(True)
        w._run_command_id("cmd_focusmode")
        self.assertTrue(self.prefs.get("focusmode_on"))
        self.assertTrue(w._toolbar.isHidden())
        self.assertTrue(all(p.isHidden() for p in (w.left_pane, w.right_pane, w.bottom_pane)))
        state = json.loads(self.prefs.get("focusmode_state"))
        self.assertEqual((state["leftPane"], state["rightPane"], state["bottomPane"]), (True, False, True))
        w._run_command_id("cmd_focusmode")
        self.assertFalse(self.prefs.get("focusmode_on"))
        self.assertFalse(w._toolbar.isHidden())
        self.assertFalse(w.menuBar().isHidden())
        self.assertFalse(w.left_pane.isHidden())
        self.assertTrue(w.right_pane.isHidden())
        self.assertFalse(w.bottom_pane.isHidden())


class TrackChangesTestCase(_Base):
    def setUp(self):
        super().setUp()
        self.path = self.write("file.txt", "one\ntwo\nthree\nfour\n")
        self.editor = self.window.open(self.path)
        self.module = self.manager.get(TRACKCHANGES).addon.module
        self.tracker = self.module.tracker_for(self.editor)

    def markers(self):
        result = {}
        for line in range(self.editor.lineCount()):
            kind = self.tracker.change_type_at_line(line)
            if kind:
                result[line] = kind
        return result

    def edit(self, text):
        self.editor.setText(text)
        self.tracker.update()

    def test_margin(self):
        self.assertEqual(self.editor.marginWidthN(2), 6)
        self.assertTrue(self.editor.marginSensitiveN(2))
        self.assertEqual(self.markers(), {})

    def test_insert_replace_delete(self):
        m = self.module
        self.edit("one\nTWO\nthree\nnew\nfour\n")
        self.assertEqual(self.markers(), {1: m.CHANGES_REPLACE, 3: m.CHANGES_INSERT})
        self.edit("one\nthree\nfour\n")
        self.assertEqual(self.markers(), {1: m.CHANGES_DELETE})

    def test_clean_buffer_has_no_marks(self):
        self.edit("one\nTWO\nthree\nfour\n")
        self.assertTrue(self.markers())
        self.editor.setSavePoint()
        self.tracker.update()
        self.assertEqual(self.markers(), {})

    def test_hunk_and_revert(self):
        self.edit("one\nTWO\n2b\nthree\nfour\n")
        old_range, new_range, old, new = self.tracker.old_and_new_lines(1, self.module.CHANGES_REPLACE)
        self.assertEqual((old_range, new_range, old, new), ([1, 2], [1, 3], ["two"], ["TWO", "2b"]))
        self.assertIn("@@ -2,1 +2,2 @@\n-two\n+TWO\n+2b\n", self.tracker.patch(1))
        panel = self.tracker.show_changes(1)
        self.assertIn("-two", panel.browser.toPlainText())
        panel.revert_button.click()
        self.assertEqual(self.editor.current_text(), "one\ntwo\nthree\nfour\n")
        self.editor.undo()
        self.assertEqual(self.editor.current_text(), "one\nTWO\n2b\nthree\nfour\n")

    def test_revert_deletion_and_insertion_at_the_end(self):
        self.edit("one\nthree\nfour\n")
        self.assertTrue(self.tracker.revert(1))
        self.assertEqual(self.editor.current_text(), "one\ntwo\nthree\nfour\n")
        self.edit("one\ntwo\nthree\nfour\nfive")
        self.assertEqual(self.markers(), {4: self.module.CHANGES_INSERT})
        self.tracker.revert(4)
        self.assertEqual(self.editor.current_text(), "one\ntwo\nthree\nfour\n")
        path = self.write("noeol.txt", "a\nb")
        editor = self.window.open(path)
        tracker = self.module.tracker_for(editor)
        editor.setText("a")
        tracker.update()
        self.assertEqual(tracker.change_type_at_line(0), self.module.CHANGES_DELETE)
        tracker.revert(0)
        self.assertEqual(editor.current_text(), "a\nb")

    def test_revert_keeps_the_final_eol_as_on_disk(self):
        for disk, edited in (("a\n", "a\nb"), ("a\n", "a\nb\n"), ("a\nb", "a\nB"), ("a\nb", "a\nB\n"),
                             ("a\nb\n", "a\n"), ("a\nb", "a\n"), ("a\nb\nc", "a\nc")):
            editor = self.window.open(self.write("eol.txt", disk))
            tracker = self.module.tracker_for(editor)
            editor.setText(edited)
            tracker.update()
            line = next(n for n in range(editor.lineCount()) if tracker.change_type_at_line(n))
            tracker.revert(line)
            self.assertEqual(editor.current_text(), disk, (disk, edited))
            self.manager.emit("view_closed", self.window, editor)

    def test_next_and_previous_change(self):
        self.edit("ONE\ntwo\nthree\nFOUR\n")
        self.editor.gotoPos(0)
        self.window._run_command_id("cmd_trackchanges_nextChange")
        self.assertEqual(self.editor.lineFromPosition(self.editor.currentPos()), 3)
        self.window._run_command_id("cmd_trackchanges_previousChange")
        self.assertEqual(self.editor.lineFromPosition(self.editor.currentPos()), 0)

    def test_pref_turns_it_off(self):
        self.edit("one\nTWO\nthree\nfour\n")
        self.prefs.set("trackchanges_enabled", False)
        self.assertEqual(self.editor.marginWidthN(2), 0)
        self.assertEqual(self.markers(), {})
        self.prefs.set("trackchanges_enabled", True)
        self.assertEqual(self.editor.marginWidthN(2), 6)
        self.assertEqual(self.markers(), {1: self.module.CHANGES_REPLACE})

    def test_saving_updates(self):
        self.edit("one\nTWO\nthree\nfour\n")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(self.editor.current_text())
        self.editor.setSavePoint()
        self.manager.emit("file_saved", self.window, self.editor, self.path)
        self.tracker.update()
        self.assertEqual(self.markers(), {})

    def test_closed_editor_is_forgotten(self):
        self.manager.emit("view_closed", self.window, self.editor)
        self.assertIsNone(self.module.tracker_for(self.editor))
        self.assertEqual(self.editor.marginWidthN(2), 0)

    def test_pref_page_overlay(self):
        panel = prefs_panels.Panel(EDITSMART)
        panel.load(self.prefs)
        bindings = [b for b in panel.bindings if b.ids == ["trackchanges_enabled"]]
        self.assertEqual(len(bindings), 1)
        self.assertTrue(bindings[0].supported)
        self.assertTrue(bindings[0].widget.isChecked())
        bindings[0].widget.setChecked(False)
        self.assertEqual(panel.changes(self.prefs), {"trackchanges_enabled": False})
        self.manager.disable(TRACKCHANGES)
        panel = prefs_panels.Panel(EDITSMART)
        self.assertFalse([b for b in panel.bindings if b.ids == ["trackchanges_enabled"]])


class EditorConfigTestCase(_Base):
    def setUp(self):
        super().setUp()
        self.module = self.manager.get(EDITORCONFIG).addon.module
        self.write(".editorconfig", "root = true\n[*]\nindent_style = tab\ntab_width = 3\n"
                                    "[*.py]\nindent_style = space\nindent_size = 2\n"
                                    "end_of_line = crlf\ntrim_trailing_whitespace = true\n"
                                    "insert_final_newline = true\nmax_line_length = 79\n"
                                    "[*.md]\nmax_line_length = off\n")

    def test_properties(self):
        items = self.module.get_properties(os.path.join(self.tmp, "a.py"))
        self.assertEqual(items, {"useTabs": False, "indentWidth": 2, "tabWidth": 3, "endOfLine": "CRLF",
                                 "cleanLineEnds": True, "ensureFinalEOL": True,
                                 "editAutoWrapColumn": 79})
        self.assertNotIn("editAutoWrapColumn", self.module.get_properties(os.path.join(self.tmp, "a.md")))
        self.assertEqual(self.module.get_properties(os.path.join(self.tmp, "sub", "b.txt")),
                         {"useTabs": True, "tabWidth": 3, "indentWidth": 3})

    def test_applied_to_the_view(self):
        editor = self.window.open(self.write("a.py", "x = 1\n"))
        self.assertTrue(editor.prefs.has_local("indentWidth"))
        self.assertEqual(editor.prefs.get("cleanLineEnds"), True)
        self.assertFalse(editor.useTabs())
        self.assertEqual(editor.indent(), 2)
        self.assertEqual(editor.eOLMode(), 0)  # CRLF
        # Once per view, as editorConfigProcessed.
        self.assertFalse(self.module.apply(editor))

    def test_broken_file_is_ignored(self):
        self.write(os.path.join("broken", ".editorconfig"), "root = true\n[*\nindent_style = tab\n")
        editor = self.window.open(self.write(os.path.join("broken", "x.txt"), "x\n"))
        self.assertFalse(editor.prefs.has_local("useTabs"))


class SaveCleanupTestCase(unittest.TestCase):
    def editor(self, text, **values):
        editor = CodeEditor()
        editor.setText(text)
        editor.setEOLMode(2)
        for name, value in values.items():
            editor.prefs.set(name, value)
        return editor

    def test_off_by_default(self):
        editor = self.editor("a  \n\n\n")
        self.assertFalse(save_cleanup.clean_before_save(editor))
        self.assertEqual(editor.current_text(), "a  \n\n\n")

    def test_final_eol(self):
        editor = self.editor("a\nb", ensureFinalEOL=True)
        self.assertTrue(save_cleanup.clean_before_save(editor))
        self.assertEqual(editor.current_text(), "a\nb\n")

    def test_trailing_whitespace_and_empty_lines(self):
        editor = self.editor("a  \nb\t\r\nc\n\n\n\n", cleanLineEnds=True, cleanLineEnds_CleanCurrentLine=True)
        save_cleanup.clean_before_save(editor)
        self.assertEqual(editor.current_text(), "a\nb\nc\n")
        editor.undo()
        self.assertEqual(editor.current_text(), "a  \nb\t\r\nc\n\n\n\n")

    def test_keeps_whitespace_before_the_caret(self):
        editor = self.editor("a  \nb  ", cleanLineEnds=True)
        editor.gotoPos(editor.length() - 1)  # between the two spaces
        save_cleanup.clean_before_save(editor)
        self.assertEqual(editor.current_text(), "a\nb ")

    def test_changed_lines_only(self):
        editor = self.editor("old  \nnew  \n", cleanLineEnds=True, cleanLineEnds_ChangedLinesOnly=True,
                             cleanLineEnds_CleanCurrentLine=True)
        save_cleanup.clean_before_save(editor, "old  \n")
        self.assertEqual(editor.current_text(), "old  \nnew\n")

    def test_significant_whitespace(self):
        editor = self.editor("a  \nb", cleanLineEnds=True, ensureFinalEOL=True)
        with mock.patch.object(save_cleanup, "significant_trailing_ws", return_value=True):
            self.assertFalse(save_cleanup.clean_before_save(editor))
        self.assertEqual(editor.current_text(), "a  \nb")


class ApiTestCase(unittest.TestCase):
    def test_pref_overlay_placement(self):
        owner = object()
        self.addCleanup(prefs_panels.remove_overlays, owner)
        node = {"tag": "vbox", "children": [{"tag": "groupbox", "attrs": {"id": "g1"}},
                                            {"tag": "groupbox", "attrs": {"id": "g2"}}]}
        root = {"tag": "window", "children": [node]}
        prefs_panels.add_overlay(owner, "x", {"tag": "label", "attrs": {"id": "before"}}, before="g2")
        prefs_panels.add_overlay(owner, "x", {"tag": "label", "attrs": {"id": "after"}}, after="g1")
        prefs_panels.add_overlay(owner, "x", {"tag": "label", "attrs": {"id": "last"}})
        result = prefs_panels.with_overlays(prefs_panels.panel_url("x"), root)
        ids = [c.get("attrs", {}).get("id") for c in result["children"][0]["children"]]
        self.assertEqual(ids, ["g1", "after", "before", "g2", "last"])
        self.assertEqual(len(node["children"]), 2)  # the snapshot is left alone
        self.assertEqual(prefs_panels.panel_url("pref-editsmart.xul"), EDITSMART)


if __name__ == "__main__":
    unittest.main()
