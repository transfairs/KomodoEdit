import datetime
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import macros  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])


class RecorderTestCase(unittest.TestCase):

    def test_recording(self):
        r = macros.MacroRecorder()
        r.record_key("x")  # not recording
        r.start()
        for ch in "it's":
            r.record_typed(ord(ch))
        r.record_typed(ord("\n"))  # Return comes as cmd_newline
        self.assertTrue(r.record_key_event(Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
        self.assertFalse(r.record_key_event(Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier))
        r.append_command("cmd_stopMacroMode")  # not recorded
        r.pause()
        r.append_command("cmd_copy")  # paused
        r.start()
        r.append_command("cmd_selectAll")
        r.stop()
        lines = r.code().splitlines()
        self.assertTrue(lines[0].startswith("// Macro recorded on: "))
        self.assertEqual(lines[1:], ["komodo.assertMacroVersion(3);",
                                     "if (komodo.view) { komodo.view.setFocus(); }",
                                     "komodo.view.selection = 'it\\'s';",
                                     "ko.commands.doCommand('cmd_newline')",
                                     "ko.commands.doCommand('cmd_selectAll')"])

    def test_js_date(self):
        tz = datetime.timezone(datetime.timedelta(hours=1), "CET")
        self.assertEqual(macros.js_date(datetime.datetime(2026, 12, 12, 7, 5, 3, tzinfo=tz)),
                         "Sat Dec 12 2026 07:05:03 GMT+0100 (CET)")


class RunTestCase(unittest.TestCase):

    def test_run_replays_text_editor_keys_and_commands(self):
        editor = CodeEditor()
        editor.setText("")
        ran = []
        code = ("// Macro recorded on: x\nkomodo.assertMacroVersion(3);\n"
                "if (komodo.view) { komodo.view.setFocus(); }\n"
                "komodo.view.selection = 'a\\\\b';\nko.commands.doCommand('cmd_left')\n"
                "komodo.view.selection = 'X';\nko.commands.doCommand('cmd_end')\n"
                "ko.commands.doCommand('cmd_newline')\nko.commands.doCommand('cmd_save')\n")
        macros.run(code, editor, ran.append)
        self.assertEqual(editor.current_text(), "a\\Xb\n")
        self.assertEqual(ran, ["cmd_save"])
        editor.undo()  # one undo action
        self.assertEqual(editor.current_text(), "")

    def test_other_javascript_is_refused(self):
        with self.assertRaises(macros.MacroError):
            macros.parse("alert('hi');\n")
        with self.assertRaises(macros.MacroError):
            macros.parse("komodo.assertMacroVersion(4);\n")
        self.assertEqual(macros.parse("setTimeout(function() {\n}, 100); // cmd_paste is async\n"), [])


if __name__ == "__main__":
    unittest.main()
