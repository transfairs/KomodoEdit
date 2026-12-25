import json
import os
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import js_macros, macro_api, macros, main_window  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.toolbox import model as toolbox_model  # noqa: E402

_app = QApplication.instance() or QApplication([])


class JsMacroTestCase(unittest.TestCase):
    def setUp(self):
        self.editor = CodeEditor()
        self.addCleanup(self.editor.deleteLater)
        self.editor.setText("hello world\nsecond\n")
        self.editor.setSavePoint()
        self.commands = []
        self.opened = []
        self.messages = []
        self.prefs = PrefSet()
        self.host = macro_api.MacroHost(
            run_command=self.commands.append, open_uri=self.opened.append, toolbox_trees=lambda: [],
            current_editor=lambda: self.editor, editors=lambda: [self.editor],
            editor_title=lambda editor: "Untitled-1", global_prefs=self.prefs,
            status_message=lambda message, timeout=0: self.messages.append(message))

    def run_js(self, code, **kw):
        return js_macros.run(code, macro_api.KomodoAPI(self.host, **kw), "test")

    def test_editor_through_komodo(self):
        self.run_js("var ed = komodo.editor;\n"
                    "ed.currentPos = ed.anchor = 6;\n"
                    "ed.wordRightEndExtend();\n"
                    "ed.replaceSel(ed.selText.toUpperCase());\n"
                    "komodo.doCommand('cmd_save');\n")
        self.assertEqual(self.editor.getText(), "hello WORLD\nsecond\n")
        self.assertEqual(self.commands, ["cmd_save"])

    def test_out_parameter(self):
        self.run_js("var text = {}; var n = komodo.editor.getLine(1, text);\n"
                    "komodo.editor.text = n + ':' + text.value;")
        self.assertEqual(self.editor.getText(), "7:second\n")

    def test_return_value_and_constants(self):
        self.assertTrue(self.run_js("return komodo.editor.SC_EOL_LF == 2;"))
        self.assertFalse(self.run_js("var x = 1;"))

    def test_view_document_and_ko(self):
        self.editor.filepath = "/tmp/dir/a.js"
        self.assertTrue(self.run_js(
            "return komodo.view.koDoc.baseName == 'a.js' && komodo.koDoc.file.dirName == '/tmp/dir'"
            " && ko.views.manager.currentView.title == 'Untitled-1'"
            " && ko.views.manager.getAllViews().length == 1"
            " && komodo.view.getAttribute('type') == 'editor'"
            " && ('koDoc' in komodo.view);"))
        self.run_js("ko.commands.doCommand('cmd_find'); ko.open.URI('file:///tmp/x');"
                    " ko.statusBar.AddMessage('hi', 'macro', 3000);")
        self.assertEqual(self.commands, ["cmd_find"])
        self.assertEqual(self.opened, ["file:///tmp/x"])
        self.assertEqual(self.messages, ["hi"])

    def test_errors_name_the_line(self):
        with self.assertRaises(macros.MacroError) as cm:
            self.run_js("var a = 1;\nnoSuchFunction();\n")
        self.assertIn("Line 2", str(cm.exception))
        self.assertIn("noSuchFunction", str(cm.exception))
        with self.assertRaises(macros.MacroError) as cm:
            self.run_js("var = ;")
        self.assertIn("SyntaxError", str(cm.exception))
        with self.assertRaises(macros.MacroError) as cm:
            self.run_js("komodo.editor.hookEvents(null, 0);")
        self.assertIn("isn't available", str(cm.exception))

    def test_dialogs(self):
        with mock.patch.object(js_macros.dialogs, "prompt", return_value="typed") as prompt, \
                mock.patch.object(js_macros.dialogs, "yes_no", return_value="No"), \
                mock.patch.object(js_macros.dialogs, "alert") as alert:
            self.run_js("var v = ko.dialogs.prompt('Name?', null, 'x');\n"
                        "if (ko.dialogs.yesNo('Sure?') == 'No') alert(v);")
        self.assertEqual(prompt.call_args[0][:2], ("Name?", "x"))
        self.assertEqual(alert.call_args[0][1], "typed")

    def test_prefs(self):
        self.prefs.set("someNumber", 5)
        self.assertTrue(self.run_js("return ko.prefs.getLong('someNumber') == 5"
                                    " && require('ko/prefs').getLongPref('someNumber') == 5;"))

    def test_komodo_sdk_editor(self):
        """require("ko/editor") is Komodo's own sdk/editor.js."""
        self.editor.gotoPos(8)
        self.assertTrue(self.run_js(
            "var editor = require('ko/editor');\n"
            "var pos = editor.getCursorPosition();\n"
            "editor.setCursor({line: 2, ch: 3});\n"
            "editor.insert('X');\n"
            "return pos.line == 1 && pos.ch == 8 && editor.lineCount() == 3"
            " && editor.getLine(2) == 'secXond';"))
        self.assertEqual(self.run_js("return require('ko/views').current().title == 'Untitled-1';"), True)

    def test_set_timeout_runs_later(self):
        self.run_js("setTimeout(function () { komodo.editor.text = 'later'; }, 10);")
        self.assertEqual(self.editor.getText(), "hello world\nsecond\n")
        deadline = time.monotonic() + 2
        while self.editor.getText() != "later" and time.monotonic() < deadline:
            _app.processEvents()
            time.sleep(0.01)
        self.assertEqual(self.editor.getText(), "later")
        self.assertFalse(js_macros._ACTIVE)

    def test_observer_arguments(self):
        view = macro_api.View(self.host, self.editor)
        self.assertTrue(self.run_js("return subject.title == 'Untitled-1' && komodo.view.title == subject.title;",
                                    subject=view, topic=""))

    def test_components_and_new_tools(self):
        added = []
        self.host.add_tool = lambda data: added.append(data) or "/toolbox/new.komodotool"
        self.assertTrue(self.run_js(
            "var info = Components.classes['@activestate.com/koInfoService;1'].getService();\n"
            "var part = ko.toolbox2.createPartFromType('macro');\n"
            "part.setStringAttribute('name', 'Made');\n"
            "part.value = 'alert(1);\\nalert(2);';\n"
            "part.setLongAttribute('rank', 5);\n"
            "ko.toolbox2.addItem(part);\n"
            "return Number(info.version.split('.')[0]) >= 12 && part.id == '/toolbox/new.komodotool'"
            " && Components.interfaces.ISciMoz.SC_EOL_CRLF == 0;"))
        self.assertEqual((added[0]["name"], added[0]["value"], added[0]["rank"], added[0]["language"]),
                         ("Made", ["alert(1);", "alert(2);"], 5, "JavaScript"))
        with self.assertRaises(macros.MacroError) as cm:
            self.run_js("Components.classes['@mozilla.org/preferences-service;1'].getService();")
        self.assertIn("isn't available", str(cm.exception))

    def test_filepicker(self):
        with mock.patch("PySide6.QtWidgets.QFileDialog.getOpenFileNames", return_value=(["/a", "/b"], "")):
            self.run_js("ko.open.multipleURIs(ko.filepicker.browseForFiles('/tmp'));")
        self.assertEqual(self.opened, ["/a", "/b"])
        with mock.patch("PySide6.QtWidgets.QFileDialog.getExistingDirectory", return_value=""):
            self.assertTrue(self.run_js("return ko.filepicker.getFolder(null, 'Pick') === null;"))

    def test_unknown_module(self):
        with self.assertRaises(macros.MacroError) as cm:
            self.run_js("require('ko/dom');")
        self.assertIn("ko/dom", str(cm.exception))


class WindowTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.window = main_window.MainWindow()
        self.written = []

    def tearDown(self):
        for path in self.written:
            os.remove(path)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def macro(self, name, code, **fields):
        path = os.path.join(self.window._toolbox_root, name + toolbox_model.ITEM_EXTENSION)
        data = {"name": name, "type": "macro", "value": code.splitlines(), "language": "JavaScript",
                "async": False, "trigger_enabled": False, "trigger": "trigger_postopen", **fields}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        self.written.append(path)
        self.window._refresh_toolbox()
        return next(i for i in toolbox_model.iter_items(toolbox_model.scan_toolbox(self.window._toolbox_root))
                    if i.path == path)

    def open(self, name, text="x\n"):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w") as f:
            f.write(text)
        self.window.open_file(path)
        return path, self.window._editor()

    def test_toolbox_javascript_macro(self):
        _path, editor = self.open("a.txt", "abc\n")
        item = self.macro("upper", "var ed = komodo.editor;\n"
                                   "ed.selectAll();\n"
                                   "ed.replaceSel(ed.selText.toUpperCase() + komodo.macro.name);\n")
        self.window.invoke_tool(item)
        self.assertEqual(editor.current_text(), "ABC\nupper")

    def test_presave_gets_the_view(self):
        _path, editor = self.open("b.txt")
        self.macro("veto", "return subject.koDoc.baseName == 'b.txt';",
                   trigger_enabled=True, trigger="trigger_presave")
        with mock.patch.object(main_window, "alert") as alert:
            self.assertFalse(self.window._save_editor(editor), alert.call_args)

    def test_recorded_macros_still_take_the_recording_path(self):
        self.open("c.txt", "")
        with mock.patch.object(js_macros, "run") as js_run:
            self.window.run_macro_item(self.macro("rec", "komodo.assertMacroVersion(3);\n"
                                                         "komodo.view.selection = 'typed';\n"))
        js_run.assert_not_called()
        self.assertEqual(self.window._editor().current_text(), "typed")

    def test_recording_a_tool_and_playing_it_back(self):
        _path, editor = self.open("r.txt", "")
        tool = self.macro("insert", "komodo.view.selection = 'tool';")
        recorder = self.window._macro_recorder
        recorder.start()
        editor_keys = recorder.record_typed
        editor_keys("a")
        self.window.invoke_tool(tool)
        recorder.stop(quiet=True)
        code = recorder.code()
        self.assertIn("komodo.findPart('macro', 'insert')", code)
        self.assertIn("ko.projects.invokePart(_part);", code)
        editor.setText("")
        with mock.patch.object(main_window, "alert") as alert:
            self.window._run_macro(code)
        alert.assert_not_called()
        self.assertEqual(editor.current_text(), "atool")

    def test_editor_commands_in_written_macros(self):
        _path, editor = self.open("e.txt", "abc")
        self.window.run_macro_item(self.macro("keys", "ko.commands.doCommand('cmd_documentEnd');\n"
                                                      "ko.commands.doCommand('cmd_backSmart');\n"
                                                      "var unused = 1;"))
        self.assertEqual(editor.current_text(), "ab")

    def test_komodo_sample_directory_shortcut(self):
        """Komodo's sample macro makes a macro that opens files from a
        folder; both run."""
        tree = toolbox_model.scan_toolbox(self.window._toolbox_root)
        samples = next(f for f in tree.folders if f.name == "Sample Macros")
        sample = next(i for i in samples.items if i.name == "Create Directory Shortcut")
        with mock.patch("PySide6.QtWidgets.QFileDialog.getExistingDirectory", return_value=self.tmp.name):
            self.window.invoke_tool(sample)
        made = next(i for i in toolbox_model.scan_toolbox(self.window._toolbox_root).items
                    if i.name == self.tmp.name)
        self.written.append(made.path)
        path = os.path.join(self.tmp.name, "picked.txt")
        with open(path, "w") as f:
            f.write("picked\n")
        with mock.patch("PySide6.QtWidgets.QFileDialog.getOpenFileNames", return_value=([path], "")):
            self.window.invoke_tool(made)
        self.assertEqual(self.window._editor().filepath, path)

    def test_errors_are_reported(self):
        with mock.patch.object(main_window, "alert") as alert:
            self.window.run_macro_item(self.macro("broken", "var a;\nthrow new Error('nope');"))
        self.assertIn("broken", alert.call_args[0][1])
        self.assertIn("Line 2", alert.call_args[0][2])


if __name__ == "__main__":
    unittest.main()
