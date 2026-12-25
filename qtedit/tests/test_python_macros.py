import json
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import macro_api, macros, main_window  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.toolbox import model as toolbox_model  # noqa: E402
from qtedit.toolbox.macro_dialog import MacroPropertiesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])


def write_macro(folder, name, code, language="Python", **fields):
    path = os.path.join(folder, name + toolbox_model.ITEM_EXTENSION)
    data = {"name": name, "type": "macro", "value": code.splitlines(), "language": language,
            "async": False, "trigger_enabled": False, "trigger": "trigger_postopen", **fields}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return path


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.editor = CodeEditor()
        self.addCleanup(self.editor.deleteLater)
        self.editor.setText("hello world\nsecond\n")
        self.editor.setSavePoint()
        self.commands = []
        self.host = macro_api.MacroHost(run_command=self.commands.append, open_uri=print,
                                        toolbox_trees=lambda: [], current_editor=lambda: self.editor,
                                        editor_title=lambda editor: "Untitled-1", global_prefs=PrefSet())

    def run_macro(self, code, **kw):
        return macro_api.run_python(code, macro_api.KomodoAPI(self.host, **kw), "test")

    def test_editor_and_commands(self):
        result = self.run_macro(
            "from komodo import editor\n"
            "editor.currentPos = editor.anchor = 6\n"
            "editor.wordRightEndExtend()\n"
            "word = editor.selText\n"
            "editor.replaceSel(word.upper())\n"
            "komodo.doCommand('cmd_save')\n"
            "return editor.getLine(0)[1]\n")
        self.assertEqual(result, "hello WORLD\n")
        self.assertEqual(self.commands, ["cmd_save"])

    def test_view_and_document(self):
        self.editor.filepath = "/tmp/some/file.py"
        result = self.run_macro("return (komodo.koDoc.baseName, komodo.koDoc.file.dirName,"
                                " komodo.view.koDoc.isDirty, komodo.document.isUntitled,"
                                " komodo.view.getAttribute('type'))")
        self.assertEqual(result, ("file.py", "/tmp/some", False, False, "editor"))
        self.editor.filepath = None
        self.assertEqual(self.run_macro("return komodo.koDoc.displayPath"), "Untitled-1")

    def test_word_under_cursor(self):
        self.editor.gotoPos(8)
        self.assertEqual(self.run_macro("return komodo.getWordUnderCursor()"), "world")

    def test_errors_name_the_macro_line(self):
        with self.assertRaises(macros.MacroError) as cm:
            self.run_macro("x = 1\ny = x / 0\n")
        self.assertIn("Line 2: ZeroDivisionError", str(cm.exception))
        self.assertIn("y = x / 0", str(cm.exception))
        with self.assertRaises(macros.MacroError) as cm:
            self.run_macro("print 'python 2'\n")
        self.assertIn("Line 1", str(cm.exception))
        with self.assertRaises(macros.MacroError) as cm:
            self.run_macro("komodo.components.classes['@mozilla.org/x;1'].getService()\n")
        self.assertIn("XPCOM", str(cm.exception))

    def test_info_service(self):
        self.assertEqual(self.run_macro(
            "return komodo.components.classes['@activestate.com/koInfoService;1'].getService().version"),
            macro_api.KOMODO_VERSION)

    def test_observer_arguments(self):
        self.assertEqual(self.run_macro("return (subject, topic)", subject="s", topic="t"), ("s", "t"))

    def test_no_view(self):
        self.host.current_editor = lambda: None
        self.assertEqual(self.run_macro("return (komodo.editor, komodo.view)"), (None, None))

    def test_prefs(self):
        self.editor.prefs.set("tabWidth", 7)
        self.assertEqual(self.run_macro("return komodo.view.prefs.getLong('tabWidth')"), 7)
        self.assertEqual(self.run_macro("return komodo.view.prefs.getLongPref('tabWidth')"), 7)


class WindowTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.window = main_window.MainWindow()
        self.toolbox = self.window._toolbox_root
        self.written = []

    def tearDown(self):
        for path in self.written:
            os.remove(path)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def macro(self, name, code, **fields):
        path = write_macro(self.toolbox, name, code, **fields)
        self.written.append(path)
        self.window._refresh_toolbox()
        return next(i for i in toolbox_model.iter_items(toolbox_model.scan_toolbox(self.toolbox))
                    if i.path == path)

    def open(self, name, text="x\n"):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w") as f:
            f.write(text)
        self.window.open_file(path)
        return path, self.window._editor()

    def test_toolbox_python_macro(self):
        _path, editor = self.open("a.txt", "abc\n")
        item = self.macro("upper", "komodo.editor.selectAll()\n"
                                   "komodo.editor.replaceSel(komodo.editor.selText.upper())\n")
        self.window.invoke_tool(item)
        self.assertEqual(editor.current_text(), "ABC\n")

    def test_python_presave_gets_the_view(self):
        path, editor = self.open("b.txt")
        self.macro("veto", "return subject.koDoc.baseName == 'b.txt'",
                   trigger_enabled=True, trigger="trigger_presave")
        with mock.patch.object(main_window, "alert") as alert:
            self.assertFalse(self.window._save_editor(editor), alert.call_args)

    def test_errors_are_reported(self):
        item = self.macro("broken", "raise ValueError('nope')")
        with mock.patch.object(main_window, "alert") as alert:
            self.assertFalse(self.window.run_macro_item(item))
        self.assertIn("broken", alert.call_args[0][1])
        self.assertIn("ValueError: nope", alert.call_args[0][2])

    def test_async_javascript_runs_later(self):
        _path, editor = self.open("c.txt", "")
        item = self.macro("later", "komodo.view.selection = 'later';", language="JavaScript", **{"async": True})
        self.assertFalse(self.window.run_macro_item(item))
        self.assertEqual(editor.current_text(), "")
        for _ in range(20):
            _app.processEvents()
            if editor.current_text():
                break
            import time
            time.sleep(0.01)
        self.assertEqual(editor.current_text(), "later")

    def test_recording_suspended_while_a_macro_runs(self):
        self.open("d.txt", "")
        recorder = self.window._macro_recorder
        recorder.start()
        item = self.macro("cmd", "komodo.doCommand('cmd_selectAll')")
        self.window.run_macro_item(item)
        recorder.stop(quiet=True)
        self.assertNotIn("cmd_selectAll", recorder.code())

    def test_properties_language_switches_the_editor(self):
        item = self.macro("m", "pass")
        self.window._open_snippet_editor(item)
        editor = self.window._editor()
        self.assertEqual(editor.language_name(), "Python")
        dialog = MacroPropertiesDialog(item)
        self.assertTrue(dialog._language_radios["Python"].isChecked())
        dialog._language_radios["JavaScript"].setChecked(True)
        dialog.run_in_background.setChecked(True)
        fields = dialog.fields()
        dialog.deleteLater()
        self.assertEqual((fields["language"], fields["async"]), ("JavaScript", True))
        with mock.patch.object(main_window, "MacroPropertiesDialog") as cls:
            cls.return_value.exec.return_value = main_window.QDialog.DialogCode.Accepted
            cls.return_value.fields.return_value = fields
            self.window._edit_macro_properties(item)
        self.assertEqual(editor.language_name(), "JavaScript")
        with open(item.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["language"], "JavaScript")


if __name__ == "__main__":
    unittest.main()
