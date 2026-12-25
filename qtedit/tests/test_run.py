import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QWidget  # noqa: E402

from qtedit import run  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])

# The commands the runner tests run: /bin/sh's, or cmd.exe's on Windows.
WINDOWS = sys.platform.startswith("win")
OUTPUT_COMMAND = "echo %f& echo oops>&2& exit /b 3" if WINDOWS else "echo %f; echo oops >&2; exit 3"
PARSED_COMMAND = ("echo x.py:2:bad& echo ok& echo y.py:5:worse" if WINDOWS
                  else "printf 'x.py:2:bad\\nok\\ny.py:5:worse'")
ENV_COMMAND = "echo %%FOO%%" if WINDOWS else "echo $FOO"  # %% : interpolation's escape
SLEEP_COMMAND = "ping -n 11 127.0.0.1 > NUL" if WINDOWS else "sleep 10"


def _text(editor):
    return editor.getText().rstrip("\0")


class EncodeTestCase(unittest.TestCase):
    """koRunService Encode/Decode."""

    def test_plain_command(self):
        self.assertEqual(run.encode("ls -l"), "ls -l")
        self.assertEqual(run.decode("ls -l"), ("ls -l", run.DEFAULTS))

    def test_options_round_trip(self):
        encoded = run.encode("echo {x}", cwd="/tmp", insertOutput=True, runIn=run.NEW_CONSOLE,
                             parseRegex="(?P<file>.+):(?P<line>\\d+)")
        self.assertTrue(encoded.startswith("echo \\{x\\} {"))
        command, options = run.decode(encoded)
        self.assertEqual(command, "echo {x}")
        self.assertEqual(options["cwd"], "/tmp")
        self.assertTrue(options["insertOutput"])
        self.assertEqual(options["runIn"], run.NEW_CONSOLE)
        self.assertEqual(options["parseRegex"], "(?P<file>.+):(?P<line>\\d+)")
        self.assertFalse(options["operateOnSelection"])

    def test_komodo_python2_encoding(self):
        command, options = run.decode("make {u'cwd': u'/src', 'insertOutput': 1}")
        self.assertEqual((command, options["cwd"], options["insertOutput"]), ("make", "/src", 1))

    def test_old_style(self):
        command, options = run.decode("[il] sort")
        self.assertEqual(command, "sort")
        self.assertTrue(options["insertOutput"] and options["operateOnSelection"])
        self.assertEqual(run.display_command("[] ls"), "ls")

    def test_braces_that_are_not_options(self):
        self.assertEqual(run.decode("awk {print $1")[0], "awk {print $1")


class MenuTestCase(unittest.TestCase):

    def test_mrus_and_recent_commands(self):
        prefs = PrefSet()
        menu = QMenu()
        run.fill_recent_commands_menu(menu, prefs, lambda e: None)
        self.assertEqual([a.text() for a in menu.actions()], ["(Empty)"])
        self.assertFalse(menu.actions()[0].isEnabled())
        for i in range(11):
            run.update_mrus(prefs, f"cmd{i}", f"cmd{i}", "/tmp" if i == 0 else "", "")
        run.update_mrus(prefs, "cmd3", "cmd3", "", "x")
        self.assertEqual(prefs.get(run.COMMAND_MRU)[:2], ["cmd3", "cmd10"])
        self.assertEqual(prefs.get(run.CWD_MRU), ["/tmp"])
        self.assertEqual(prefs.get(run.PARSE_REGEX_MRU), ["x"])
        ran = []
        menu = QMenu()
        run.fill_recent_commands_menu(menu, prefs, ran.append)
        labels = [a.text() for a in menu.actions()]
        self.assertEqual(labels[0], "&1 cmd3")
        self.assertEqual(labels[9], "1&0 cmd1")
        self.assertEqual(labels[10], "11 cmd0")
        menu.actions()[1].trigger()
        self.assertEqual(ran, ["cmd10"])


class ParseTestCase(unittest.TestCase):

    def test_parse_line(self):
        regex = run.compile_parse_regex(r"^(?P<file>[^:]+):(?P<line>\d+):(?P<content>.*)$")
        self.assertEqual(run.parse_line(regex, "a.py:3: oops", "/src"),
                         (os.path.normpath("/src/a.py"), "3", "", " oops"))
        self.assertIsNone(run.parse_line(regex, "nothing here"))

    def test_env_dict(self):
        self.assertEqual(run.env_dict("A=1\nB=x=y\n\nC"), {"A": "1", "B": "x=y"})


def _wait(signal, ms=30000):
    loop = QEventLoop()
    signal.connect(loop.quit)
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class _Pane:
    def __init__(self):
        self.shown = []

    def show_widget(self, widget_id):
        self.shown.append(widget_id)


class _Window(QWidget):
    def __init__(self, editor=None):
        super().__init__()
        self.editor = editor
        self._project = None
        self.bottom_pane = _Pane()
        self.opened = []

    def _editor(self):
        return self.editor

    def pane_with(self, widget_id):
        return self.bottom_pane

    def open_file(self, path):
        self.opened.append(path)
        return self.editor


class RunnerTestCase(unittest.TestCase):

    def setUp(self):
        self.prefs = PrefSet()
        self.editor = CodeEditor()
        self.window = _Window(self.editor)
        self.pane = run.RunOutputPane()
        self.runner = run.Runner(self.window, self.pane, self.prefs)
        self.alerts = []
        self.runner._alert = lambda text, detail=None: self.alerts.append(text)

    def test_output_context_menu(self):
        view = self.pane.view
        self.pane.append("a\tb\n")
        self.pane.append("oops\n", stderr=True)
        self.assertEqual(view.output_text(), "a\tb\noops\n")
        self.assertEqual(view.styleAt(0), 0)
        self.assertEqual(view.styleAt(len("a\tb\n")), run.STDERR_STYLE)
        self.assertTrue(view.readOnly())
        menu = self._menu = self.pane.build_context_menu()
        items = {a.text(): a for a in menu.actions() if not a.isSeparator()}
        self.assertEqual(list(items), ["Copy", "Paste", "Select All", "View Whitespace", "View Indentation Guides",
                                       "View Line Numbers", "View EOL Markers", "Word Wrap",
                                       "Go to corresponding line"])
        self.assertFalse(items["Copy"].isEnabled())
        self.assertFalse(items["Paste"].isEnabled())
        self.assertFalse(items["Go to corresponding line"].isEnabled())
        items["Select All"].trigger()
        self.assertNotEqual(view.selectionStart(), view.selectionEnd())
        self.assertTrue(items["Word Wrap"].isChecked())
        self.assertFalse(items["View Line Numbers"].isChecked())
        states = {"View Whitespace": view.viewWS, "View Indentation Guides": view.indentationGuides,
                  "View Line Numbers": lambda: view.marginWidthN(1), "View EOL Markers": view.viewEOL,
                  "Word Wrap": view.wrapMode}
        for label, state in states.items():
            before = items[label].isChecked()
            self.assertEqual(bool(state()), before, label)
            items[label].trigger()
            self.assertEqual(bool(state()), not before, label)
        menu = self._menu = self.pane.build_context_menu()
        items = {a.text(): a for a in menu.actions() if not a.isSeparator()}
        self.assertTrue(items["Copy"].isEnabled())
        self.pane.clear_output()
        self.assertEqual(view.output_text(), "")

    def test_output_pane(self):
        self.editor.filepath = "/tmp/some file.txt"
        self.assertTrue(self.runner.command(OUTPUT_COMMAND, saveInMRU=True))
        self.assertEqual(self.pane.desc.text(), "Running...")
        self.assertTrue(self.pane.close_button.isEnabled())
        self.assertFalse(self.runner.command("echo again"))
        self.assertIn("previous command", self.alerts[0])
        _wait(self.runner.finished)
        self.assertEqual(self.pane.view.output_text(), "some file.txt\noops\n")
        self.assertEqual(self.pane.desc.text(), "Returned 3 ")
        self.assertFalse(self.pane.close_button.isEnabled())
        self.assertEqual(self.window.bottom_pane.shown, ["runoutput-desc-tabpanel"])
        self.assertEqual(self.prefs.get(run.COMMAND_MRU), [OUTPUT_COMMAND])

    def test_parsed_output_and_jump(self):
        with tempfile.TemporaryDirectory() as cwd:
            self.runner.command(PARSED_COMMAND, cwd=cwd,
                                parseRegex=r"^(?P<file>[^:]+):(?P<line>\d+):(?P<content>.*)$",
                                showParsedOutputList=True)
            _wait(self.runner.finished)
            self.assertEqual(self.pane.tree.topLevelItemCount(), 2)
            self.assertEqual(self.pane.deck.currentIndex(), 1)
            self.assertTrue(self.pane.tree.isColumnHidden(2))
            item = self.pane.tree.topLevelItem(1)
            self.assertEqual(item.text(0), os.path.join(cwd, "y.py"))
            self.editor.setText("1\n2\n3\n4\n5\n")
            self.pane._tree_activated(item)
            self.assertEqual(self.window.opened, [os.path.join(cwd, "y.py")])
            self.assertEqual(self.editor.lineFromPosition(self.editor.currentPos()), 4)
            self.pane.toggle_view()
            self.assertEqual(self.pane.deck.currentIndex(), 0)

    def test_insert_output_with_selection_as_input(self):
        self.editor.setText("b\na\nkeep")
        self.editor.setSel(0, 4)
        self.assertTrue(self.runner.command("sort", insertOutput=True, operateOnSelection=True))
        self.assertEqual(_text(self.editor), "a\nb\nkeep")

    def test_selection_needed(self):
        self.editor.setText("x")
        self.assertFalse(self.runner.command("sort", operateOnSelection=True))
        self.assertIn("does not have a selection", self.alerts[0])

    def test_cancelled_query(self):
        self.assertFalse(self.runner.command("echo %(ask:Name)", ask=lambda q, t: False))
        self.assertFalse(self.pane.running)

    def test_env(self):
        self.runner.command(ENV_COMMAND, env="FOO=bar\n")
        _wait(self.runner.finished)
        self.assertEqual(self.pane.view.output_text(), "bar\n")

    def test_kill(self):
        self.runner.command(SLEEP_COMMAND)
        self.runner.kill()
        self.assertFalse(self.pane.running)
        self.assertEqual(self.pane.desc.text(), "Terminated by signal 15.")

    def test_run_encoded(self):
        self.runner.run_encoded(run.encode("echo hi", doNotOpenOutputWindow=True))
        _wait(self.runner.finished)
        self.assertEqual(self.pane.view.output_text(), "hi\n")
        self.assertEqual(self.window.bottom_pane.shown, [])


class DialogTestCase(unittest.TestCase):

    def setUp(self):
        self.prefs = PrefSet()

    def test_defaults_and_mru(self):
        self.prefs.set(run.COMMAND_STRING_MRU, ["make", "ls"])
        dialog = run.RunCommandDialog(self.prefs)
        self.assertEqual(dialog.command_box.currentText(), "make")
        self.assertTrue(dialog.more_box.isHidden())
        self.assertEqual(dialog.more_button.text(), "&More")
        self.assertEqual(dialog.run_in.currentData(), run.OUTPUT_WINDOW)
        self.assertFalse(dialog.parse_regex.isEnabled())
        dialog.command_box.setEditText("")
        self.assertFalse(dialog.run_button.isEnabled())

    def test_selection_presets(self):
        editor = CodeEditor()
        editor.setText("one\ntwo\n")
        editor.setSel(0, 5)
        dialog = run.RunCommandDialog(self.prefs, editor)
        self.assertTrue(dialog.op_on_sel.isChecked() and dialog.insert_output.isChecked())
        self.assertFalse(dialog.run_in.isEnabled())

    def test_more_options_and_saved_defaults(self):
        dialog = run.RunCommandDialog(self.prefs, command="ls")
        dialog.toggle_more_options()
        self.assertEqual(dialog.more_button.text(), "Less (&M)")
        dialog.run_in.setCurrentIndex(1)
        self.assertFalse(dialog.do_not_open.isEnabled())
        dialog.run_in.setCurrentIndex(0)
        dialog.parse_output.setChecked(True)
        self.assertTrue(dialog.parse_regex.isEnabled())
        alerts = []
        dialog.alert = alerts.append
        launched = []
        dialog.launch = lambda cmd, opts: launched.append((cmd, opts)) or True
        dialog.run_and_exit()
        self.assertIn("regular expression", alerts[0])
        dialog.parse_regex.setEditText("(?P<file>.*)")
        dialog.cwd_box.setEditText("/tmp")
        dialog.save_options.setChecked(True)
        dialog.run_and_exit()
        self.assertEqual(launched[0][0], "ls")
        self.assertEqual(launched[0][1]["parseRegex"], "(?P<file>.*)")
        self.assertEqual(launched[0][1]["cwd"], "/tmp")
        self.assertTrue(self.prefs.get("runShowMoreOptions"))
        self.assertEqual(self.prefs.get("runCwd"), "/tmp")
        self.assertTrue(self.prefs.get("runParseOutput"))

    def test_failed_launch_keeps_dialog(self):
        dialog = run.RunCommandDialog(self.prefs, command="ls")
        dialog.launch = lambda cmd, opts: False
        dialog.show()
        dialog.run_and_exit()
        self.assertTrue(dialog.isVisible())
        dialog.close()

    def test_insert_shortcut(self):
        dialog = run.RunCommandDialog(self.prefs, command="cat ")
        edit = dialog.command_box.lineEdit()
        edit.setCursorPosition(4)
        run.insert_shortcut(edit, "%F")
        self.assertEqual(edit.text(), "cat %F")
        self.assertEqual(edit.selectedText(), "%F")


if __name__ == "__main__":
    unittest.main()
