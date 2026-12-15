import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import calltips, main_window  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FitTestCase(unittest.TestCase):
    def test_lines_and_width(self):
        prefs = PrefSet()
        prefs.set("codeintel_calltip_max_line_width", 10)
        prefs.set("codeintel_calltip_max_lines", 2)
        self.assertEqual(calltips.fit("f(a, b)\none two three four", prefs), "f(a, b)\none two")
        self.assertEqual(calltips.break_up_lines("a\n\nb", 5), "a\n\nb")


class CallTipsTestCase(unittest.TestCase):
    def setUp(self):
        self.ed = CodeEditor()
        self.ed.show()
        self.ed.setText("x = f(1, 2)")
        self.ranges = {}
        self.tips = calltips.CallTips(self.ed, self.arg_range)

    def tearDown(self):
        self.ed.deleteLater()

    def arg_range(self, trigger_pos, calltip, pos, callback):
        callback(*self.ranges.get(pos, (-1, -1)))

    def test_shown_while_in_the_call(self):
        self.ed.gotoPos(6)
        self.ranges = {6: (2, 3), 9: (5, 6)}
        self.tips.set_info("f(a, b)", 6, PrefSet())
        self.assertTrue(self.ed.callTipActive())
        self.ed.gotoPos(9)
        self.tips.update()
        self.assertTrue(self.ed.callTipActive())
        self.ed.gotoPos(11)
        self.tips.update()
        self.assertFalse(self.ed.callTipActive())

    def test_not_before_the_trigger(self):
        self.ed.gotoPos(2)
        self.tips.set_info("f(a, b)", 6, PrefSet())
        self.assertFalse(self.ed.callTipActive())


class AutoCompletionTestCase(unittest.TestCase):
    def setUp(self):
        self.window = main_window.MainWindow()
        self.editor = self.window.new_file("Python")

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def test_list_follows_what_was_typed(self):
        self.editor.setText("os.pa")
        self.editor.gotoPos(5)
        self.window._show_auto_completions(self.editor, 3, [("function", "path"), ("function", "pathsep"),
                                                            ("variable", "name")])
        self.assertTrue(self.editor.autoCActive())
        self.assertEqual(self.editor.autoCCurrent(), 1)  # name, [path], pathsep: matching "pa"
        self.editor.autoCCancel()
        # The caret left the identifier: nothing.
        self.editor.setText("os.pa(")
        self.editor.gotoPos(6)
        self.window._show_auto_completions(self.editor, 3, [("function", "path")])
        self.assertFalse(self.editor.autoCActive())

    def test_fillups(self):
        from PySide6.QtTest import QTest
        for enabled, expected in ((True, "os.path("), (False, "os.pa(")):
            self.editor.prefs.set("codeintel_completion_auto_fillups_enabled", enabled)
            self.editor.setText("os.pa")
            self.editor.gotoPos(5)
            self.window._show_auto_completions(self.editor, 3, [("function", "path"), ("function", "pathsep")])
            self.assertTrue(self.editor.autoCActive())
            QTest.keyClick(self.editor, "(")
            self.assertFalse(self.editor.autoCActive())
            self.assertTrue(self.editor.current_text().startswith(expected), self.editor.current_text())

    def test_triggering_prefs(self):
        calls = []
        self.window._codeintel_trigger = calls.append
        self.editor.filepath = "/tmp/x.py"
        self.editor.prefs.set("codeintel_completion_triggering_enabled", False)
        self.editor.prefs.set("codeintel_calltip_triggering_enabled", False)
        self.window.codeintel_char_added(self.editor, ".")
        self.assertEqual(calls, [])
        self.editor.prefs.set("codeintel_calltip_triggering_enabled", True)
        self.window.codeintel_char_added(self.editor, "(")
        self.assertEqual(calls, [self.editor])

    def test_codeintel_off_for_the_file(self):
        # File Properties > Advanced: codeintel_enabled.
        calls, defns = [], []
        self.window._codeintel_trigger = calls.append
        self.editor.filepath = "/tmp/x.py"
        self.editor.prefs.set("codeintel_enabled", False)
        self.window.codeintel_char_added(self.editor, "(")
        self.assertEqual(calls, [])
        self.assertFalse(self.window.codeintel_enabled(self.editor))
        self.window.definition_info(self.editor, 0, lambda d, m: defns.append((d, m)))
        self.assertEqual(defns, [([], None)])
        self.window.go_to_definition(self.editor)
        self.assertEqual(self.window.status_bar.currentMessage(), "Go to definition not available for this file")


if __name__ == "__main__":
    unittest.main()
