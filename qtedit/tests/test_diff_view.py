import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialogButtonBox  # noqa: E402

from qtedit import diff_view  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])

DIFF = """--- a/x.py
+++ b/x.py
@@ -1,4 +1,4 @@
 one
-two
+TWO
 three
 four
@@ -10,2 +10,3 @@
 ten
+ten and a half
 eleven
"""


class DiffFunctionsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, name, text):
        path = os.path.join(self.tmp, name)
        with open(path, "w", newline="") as f:
            f.write(text)
        return path

    def test_unified_diff_marks_a_missing_newline(self):
        text = diff_view.unified_diff("a\nb", "a\nc", "l", "r")
        self.assertTrue(text.startswith("--- l\n+++ r\n@@ -1,2 +1,2 @@\n a\n-b\n"))
        self.assertIn("\\ No newline at end of file\n", text)
        self.assertEqual(diff_view.unified_diff("a\r\n", "a\n"), "")

    def test_diff_files_warns_about_line_endings(self):
        a = self.write("a.txt", "x\r\ny\r\n")
        b = self.write("b.txt", "x\ny\n")
        self.assertEqual(diff_view.diff_files(a, b), ("", "ignoring end-of-line differences"))

    def test_file_pos_from_diff_pos(self):
        lines = DIFF.split("\n")
        self.assertEqual(diff_view.file_pos_from_diff_pos(lines, 4, 3), ("b/x.py", 1, 2))  # -two: before file
        self.assertEqual(diff_view.file_pos_from_diff_pos(lines, 5, 0), ("b/x.py", 1, 0))  # +TWO
        self.assertEqual(diff_view.file_pos_from_diff_pos(lines, 7, 0), ("b/x.py", 3, 0))
        self.assertEqual(diff_view.file_pos_from_diff_pos(lines, 10, 1), ("b/x.py", 10, 0))
        with self.assertRaises(diff_view.DiffError):
            diff_view.file_pos_from_diff_pos(lines, 0, 0)

    def test_resolve_path_strips_git_prefixes(self):
        path = self.write("x.py", "")
        self.assertEqual(diff_view.resolve_path("b/x.py", self.tmp), path)
        self.assertIsNone(diff_view.resolve_path("b/none.py", self.tmp))


class DiffWindowTestCase(unittest.TestCase):
    def setUp(self):
        self.window = diff_view.DiffWindow(DIFF, "T", "ignoring end-of-line differences", cwd="/nonexistent")
        self.addCleanup(self.window.deleteLater)
        self.v = self.window.view

    def selected_lines(self):
        return self.v.lineFromPosition(self.v.anchor()), self.v.lineFromPosition(self.v.currentPos())

    def test_next_and_previous_diff(self):
        self.assertTrue(self.window._message_action.isVisible())
        self.window.jump_to_next_diff()
        self.assertEqual(self.selected_lines(), (4, 6))
        self.window.jump_to_next_diff()
        self.assertEqual(self.selected_lines(), (10, 11))
        self.window.jump_to_next_diff()  # none left
        self.assertEqual(self.selected_lines(), (10, 11))
        self.window.jump_to_previous_diff()
        self.assertEqual(self.selected_lines(), (4, 6))
        self.assertTrue(self.v.readOnly())

    def test_reveal_and_move(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        open(os.path.join(tmp, "x.py"), "w").close()
        self.window.cwd = tmp
        revealed, moved = [], []
        self.window.revealRequested.connect(lambda *a: revealed.append(a))
        self.window.moveToEditorRequested.connect(moved.append)
        self.v.gotoPos(self.v.positionFromLine(5) + 2)
        self.window.reveal_position_in_editor()
        self.assertEqual(revealed, [(os.path.join(tmp, "x.py"), 1, 1, 1, 1)])
        self.window.move_to_editor()
        self.assertEqual(moved, [DIFF])

    def test_context_menu_view_toggles(self):
        menu = self.window.build_context_menu()
        self.addCleanup(menu.deleteLater)
        items = {a.text(): a for a in menu.actions() if not a.isSeparator()}
        # The toggles, then Share once a sharing tool is registered.
        toggles = [name for name in items if name != "Share"][-5:]
        self.assertEqual(toggles, ["View Whitespace", "View Indentation Guides", "View Line Numbers",
                                   "View EOL Markers", "Word Wrap"])
        wrap = items["Word Wrap"]
        self.assertEqual(wrap.isChecked(), bool(self.v.wrapMode()))
        wrap.trigger()
        self.assertEqual(bool(self.v.wrapMode()), wrap.isChecked())
        eol_item = items["View EOL Markers"]
        eol_item.trigger()
        self.assertEqual(bool(self.v.viewEOL()), eol_item.isChecked())
        items["View Whitespace"].trigger()
        self.assertEqual(bool(self.v.viewWS()), items["View Whitespace"].isChecked())
        numbers = items["View Line Numbers"]
        numbers.trigger()
        self.assertEqual(bool(self.v.marginWidthN(1)), numbers.isChecked())
        guides = items["View Indentation Guides"]
        guides.trigger()
        self.assertEqual(bool(self.v.indentationGuides()), guides.isChecked())


class CompareDialogTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.a = os.path.join(self.tmp, "a.txt")
        self.b = os.path.join(self.tmp, "b.txt")
        with open(self.a, "w") as f:
            f.write("1\n2\n")
        with open(self.b, "w") as f:
            f.write("1\n3\n")

    def test_ok_needs_two_existing_files_and_fills_the_mrus(self):
        prefs = PrefSet()
        dialog = diff_view.CompareDialog(self.a, self.tmp, prefs=prefs)
        self.addCleanup(dialog.deleteLater)
        ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.assertFalse(ok.isEnabled())
        dialog.edits["second"].setText("none.txt")
        with mock.patch("qtedit.diff_view.QMessageBox.warning") as warn:
            dialog.accept()
        warn.assert_called_once()
        dialog.edits["second"].setText("b.txt")  # relative to the cwd
        dialog.accept()
        self.assertEqual(dialog.paths(), [self.a, self.b])
        self.assertEqual(prefs.get("compare_files_second"), [self.b])
        again = diff_view.CompareDialog(None, prefs=prefs)
        self.addCleanup(again.deleteLater)
        self.assertEqual(again.edits["first"].text(), self.a)

    def test_show_diffs(self):
        window = diff_view.show_diffs(self.a, self.b)
        self.addCleanup(window.deleteLater)
        self.assertEqual(window.windowTitle(), "Comparing files: 'a.txt' and 'b.txt'")
        with mock.patch("qtedit.diff_view.QMessageBox.information") as info:
            self.assertIsNone(diff_view.show_diffs(self.a, self.a))
        self.assertIn("no differences", info.call_args[0][2])


if __name__ == "__main__":
    unittest.main()


class DiffLexingTestCase(unittest.TestCase):
    def test_line_styles(self):
        from qtedit import editor as e
        styles = [e.diff_line_style(line) for line in DIFF.split("\n")[:6]] + [
            e.diff_line_style("diff --git a/x b/x"), e.diff_line_style("\\ No newline at end of file")]
        self.assertEqual(styles, [e.DIFF_HEADER_STYLE, e.DIFF_HEADER_STYLE, e.DIFF_POSITION_STYLE,
                                  e.STYLE_DEFAULT, e.DIFF_DELETED_STYLE, e.DIFF_ADDED_STYLE,
                                  e.STYLE_DEFAULT, e.DIFF_COMMENT_STYLE])
        window = diff_view.DiffWindow(DIFF)
        self.addCleanup(window.deleteLater)
        v = window.view
        self.assertEqual(v.styleAt(v.positionFromLine(4)), e.DIFF_DELETED_STYLE)
