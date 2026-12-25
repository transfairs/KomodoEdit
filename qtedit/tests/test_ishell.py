import os
import shutil
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import ishell  # noqa: E402
from qtedit.ishell import pane as ishell_pane  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


def wait_for(condition, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return condition()


def python3_prefs():
    prefs = PrefSet()
    prefs.set("python3DefaultInterpreter", sys.executable)
    return prefs


def key(widget, code, text="", modifiers=Qt.KeyboardModifier.NoModifier):
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, code, modifiers, text))


class ReadyParserTestCase(unittest.TestCase):
    def test_output_and_markers(self):
        parser = ishell.ReadyParser()
        events = parser.feed("hello\n\x02ISHELL\x1f0\x1f>>> \x03more")
        self.assertEqual(events, [("output", "hello\n"), ("ready", (False, ">>> ")), ("output", "more")])

    def test_a_marker_split_across_reads(self):
        parser = ishell.ReadyParser()
        self.assertEqual(parser.feed("out\x02ISH"), [("output", "out")])
        self.assertEqual(parser.feed("ELL\x1f1"), [])
        self.assertEqual(parser.feed("\x1f... \x03"), [("ready", (True, "... "))])

    def test_a_lone_stx_is_output_once_it_cant_be_a_marker(self):
        parser = ishell.ReadyParser()
        self.assertEqual(parser.feed("a\x02"), [("output", "a")])
        self.assertEqual(parser.feed("b"), [("output", "\x02b")])


class SettingsTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def test_working_directory(self):
        prefs = PrefSet()
        project = os.path.join(self.dir, "p.komodoproject")
        sub = os.path.join(self.dir, "sub")
        os.mkdir(sub)
        path = os.path.join(sub, "a.py")
        prefs.set(ishell.CWD_TYPE_PREF, "project")
        self.assertEqual(ishell.working_directory(prefs, project, path), self.dir)
        self.assertEqual(ishell.working_directory(prefs, "", path), sub)
        prefs.set(ishell.CWD_TYPE_PREF, "file")
        self.assertEqual(ishell.working_directory(prefs, project, path), sub)
        prefs.set(ishell.CWD_TYPE_PREF, "specific")
        prefs.set(ishell.CWD_SPECIFIC_PREF, sub)
        self.assertEqual(ishell.working_directory(prefs, project, path), sub)
        prefs.set(ishell.CWD_SPECIFIC_PREF, os.path.join(self.dir, "gone"))
        self.assertEqual(ishell.working_directory(prefs, project, path), os.path.expanduser("~"))

    def test_default_language(self):
        prefs = python3_prefs()
        prefs.set(ishell.DEFAULT_LANGUAGE_PREF, "Python3")
        self.assertEqual(ishell.default_language(prefs), "Python3")
        prefs.set(ishell.DEFAULT_LANGUAGE_PREF, "Klingon")
        self.assertIn(ishell.default_language(prefs), ishell.LANGUAGES)

    def test_command(self):
        args = ishell.command("Python3", python3_prefs())
        self.assertEqual(args[:2], [sys.executable, "-u"])
        self.assertTrue(args[2].endswith("ishell_python.py"))

    def test_menu(self):
        node = ishell.menu_node()
        self.assertEqual(node["id"], "menu_interactiveShell")
        commands = [c.get("command") for c in node["children"] if c.get("type") == "menuitem"]
        self.assertEqual(commands, ["cmd_toggleInteractiveShell", "cmd_startPythonInteractiveShell",
                                    "cmd_startPython3InteractiveShell", "cmd_startTclInteractiveShell",
                                    "cmd_startPerlInteractiveShell", "cmd_startRubyInteractiveShell",
                                    "cmd_configureInteractiveShell"])
        nodes = ishell.insert_menu([{"type": "menu", "id": "menu_tools", "children": [
            {"type": "menuitem", "id": "menu_toolsRunCommand"},
            {"type": "separator", "id": "menu_addons_separator"}]}])
        self.assertEqual([c.get("id") for c in nodes[0]["children"]],
                         ["menu_toolsRunCommand", "menu_interactiveShell", "menu_addons_separator"])


class DriverMixin:
    """A driver: lines in, output and prompts out."""

    language = None
    exe = None

    def setUp(self):
        prefs = PrefSet()
        if self.language == "Python3":
            prefs.set("python3DefaultInterpreter", sys.executable)
        if not ishell.available(self.language, prefs):
            self.skipTest(f"no {self.language}")
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.shell = ishell.ShellProcess(self.language, prefs, self.dir)
        self.output = []
        self.prompts = []
        self.shell.output.connect(lambda text, category: self.output.append((category, text)))
        self.shell.ready.connect(lambda more, prompt: self.prompts.append((more, prompt)))
        self.shell.start()
        self.addCleanup(self.shell.stop)
        self.assertTrue(wait_for(lambda: self.prompts), self.output)

    def enter(self, *lines):
        for line in lines:
            count = len(self.prompts)
            self.shell.send(line)
            self.assertTrue(wait_for(lambda: len(self.prompts) > count), self.output)
        return self.prompts[-1]

    def text(self, category=None):
        return "".join(t for c, t in self.output if category is None or c == category)


class PythonDriverTestCase(DriverMixin, unittest.TestCase):
    language = "Python3"

    def test_statements(self):
        self.assertEqual(self.prompts[0], (False, ">>> "))
        self.enter("x = 20")
        self.assertEqual(self.enter("def f():"), (True, "... "))
        self.enter("    return x + 1")
        self.assertEqual(self.enter(""), (False, ">>> "))
        self.enter("f() * 2")
        self.assertIn("42\n", self.text("stdout"))
        self.enter("1/0")
        self.assertIn("ZeroDivisionError", self.text("stderr"))

    def test_cwd_and_path(self):
        self.enter("import os, sys", "print(os.getcwd())", "print(repr(sys.path[0]))")
        out = self.text("stdout")
        self.assertIn(os.path.realpath(self.dir), out)
        self.assertIn("''", out)

    def test_input_reads_the_next_line(self):
        self.shell.send("name = input()")
        self.shell.send("Ada")
        self.assertTrue(wait_for(lambda: len(self.prompts) >= 2))
        self.enter("print(name.upper())")
        self.assertIn("ADA", self.text("stdout"))

    def test_interrupt(self):
        self.shell.send("import time; time.sleep(30)")
        count = len(self.prompts)
        wait_for(lambda: False, 0.3)
        self.shell.interrupt()
        self.assertTrue(wait_for(lambda: len(self.prompts) > count, 5))
        self.assertIn("KeyboardInterrupt", self.text("stderr"))
        self.assertTrue(self.shell.is_running())

    def test_end_of_input_ends_it(self):
        codes = []
        self.shell.finished.connect(codes.append)
        self.shell.close_input()
        self.assertTrue(wait_for(lambda: codes))
        self.assertEqual(codes, [0])


class PerlDriverTestCase(DriverMixin, unittest.TestCase):
    language = "Perl"

    def test_statements(self):
        self.assertEqual(self.prompts[0], (False, "% "))
        self.enter("$x = 20;")
        self.assertEqual(self.enter("sub f {"), (True, "> "))
        self.enter("  return $x + 1;")
        self.assertEqual(self.enter("}"), (False, "% "))
        self.enter('print f() * 2, "\\n";')
        self.assertIn("42\n", self.text("stdout"))
        self.enter('die "boom";')
        self.assertIn("boom", self.text("stderr"))


class RubyDriverTestCase(DriverMixin, unittest.TestCase):
    language = "Ruby"

    def test_statements(self):
        self.assertEqual(self.prompts[0], (False, ">> "))
        self.enter("x = 20")
        self.assertEqual(self.enter("[1, 2].map do |n|"), (True, "?> "))
        self.assertEqual(self.enter("  n + x"), (True, "?> "))
        self.assertEqual(self.enter("end"), (False, ">> "))
        self.assertIn("=> [21, 22]", self.text("stdout"))
        self.enter('raise "boom"')
        self.assertIn("RuntimeError: boom", self.text("stderr"))


class TclDriverTestCase(DriverMixin, unittest.TestCase):
    language = "Tcl"

    def test_statements(self):
        self.assertEqual(self.prompts[0], (False, "% "))
        self.enter("set x 20")
        self.assertEqual(self.enter("proc f {} {"), (True, "> "))
        self.enter("  return [expr {$::x + 1}]")
        self.assertEqual(self.enter("}"), (False, "% "))
        self.enter("expr {[f] * 2}")
        self.assertIn("42\n", self.text("stdout"))
        self.enter("error boom")
        self.assertIn("boom", self.text("stderr"))


class PaneTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = python3_prefs()
        self.pane = ishell_pane.ShellPane("Python3", self.prefs, tempfile.gettempdir())
        self.pane.resize(600, 300)
        self.pane.show()
        self.view = self.pane.view
        self.pane.start()
        self.addCleanup(self.pane.deleteLater)
        self.addCleanup(self.pane.stop)
        self.assertTrue(wait_for(lambda: self.pane.state == ishell_pane.STATE_READY))

    def type_line(self, text):
        self.view.set_input(text)
        count = self.prompt_count()
        key(self.view, Qt.Key.Key_Return, "\r")
        self.assertTrue(wait_for(lambda: self.prompt_count() > count), self.view.current_text())

    def prompt_count(self):
        return sum(1 for line in range(self.view.lineCount()) if self.view.marginText(line))

    def test_entering_lines(self):
        self.assertEqual(self.pane.label, "Python3 Shell")
        self.assertIn("Python", self.view.current_text())
        self.type_line("6 * 7")
        self.type_line("for i in range(2):")
        self.type_line("    print('row', i)")
        self.type_line("")
        text = self.view.current_text()
        self.assertIn("6 * 7\n42\n", text)
        self.assertIn("row 0\nrow 1\n", text)
        prompts = [self.view.marginText(line) for line in range(self.view.lineCount())
                   if self.view.marginText(line)]
        self.assertEqual(prompts, [">>> ", ">>> ", "... ", "... ", ">>> "])
        self.assertEqual(self.view.history, ["6 * 7", "for i in range(2):", "    print('row', i)"])

    def test_the_session_is_read_only(self):
        self.type_line("1 + 1")
        self.view.gotoPos(0)
        QCoreApplication.processEvents()
        self.assertTrue(self.view.readOnly())
        key(self.view, Qt.Key.Key_X, "x")
        self.assertEqual(self.view.input_text(), "x")
        self.assertFalse(self.view.readOnly())
        key(self.view, Qt.Key.Key_Backspace)
        key(self.view, Qt.Key.Key_Backspace)
        self.assertEqual(self.view.input_text(), "")
        self.assertIn("1 + 1\n2\n", self.view.current_text())

    def test_history(self):
        self.type_line("a = 1")
        self.type_line("b = 2")
        self.view.set_input("dra")
        key(self.view, Qt.Key.Key_Up)
        self.assertEqual(self.view.input_text(), "b = 2")
        key(self.view, Qt.Key.Key_Up)
        key(self.view, Qt.Key.Key_Up)
        self.assertEqual(self.view.input_text(), "a = 1")
        key(self.view, Qt.Key.Key_Down)
        key(self.view, Qt.Key.Key_Down)
        self.assertEqual(self.view.input_text(), "dra")

    def test_paste_enters_line_by_line(self):
        QGuiApplication.clipboard().setText("x = 5\nif x:\n    print(x * 2)\n\nunfinished")
        self.view.paste()
        self.assertTrue(wait_for(lambda: "10\n" in self.view.current_text()), self.view.current_text())
        self.assertTrue(wait_for(lambda: self.view.input_text() == "unfinished"))
        self.assertEqual(self.pane._queue, [])

    def test_edit_keys_stay_in_the_view(self):
        from PySide6.QtGui import QKeySequence
        for sequence in (QKeySequence.StandardKey.Paste, QKeySequence.StandardKey.Copy,
                         QKeySequence.StandardKey.Undo):
            combo = QKeySequence(sequence)[0]
            event = QKeyEvent(QEvent.Type.ShortcutOverride, combo.key(), combo.keyboardModifiers())
            QApplication.sendEvent(self.view, event)
            self.assertTrue(event.isAccepted(), sequence)
        event = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_F12, Qt.KeyboardModifier.NoModifier)
        event.ignore()
        QApplication.sendEvent(self.view, event)
        self.assertFalse(event.isAccepted())
        QGuiApplication.clipboard().setText("pasted")
        key(self.view, Qt.Key.Key_V, "", Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.view.input_text(), "pasted")

    def test_undo_doesnt_touch_the_session(self):
        self.type_line("print('kept')")
        key(self.view, Qt.Key.Key_A, "a")
        self.view.undo()
        self.view.undo()
        self.view.undo()
        self.assertIn("kept\n", self.view.current_text())
        self.assertEqual(self.view.input_text(), "")

    def test_output_comes_before_typed_input(self):
        self.view.set_input("typed")
        self.view.append_output("late output", "stderr")
        self.assertEqual(self.view.input_text(), "typed")
        self.assertIn("late output\n", self.view.current_text())
        line = self.view.lineFromPosition(self.view.input_start)
        self.assertEqual(self.view.marginText(line), ">>> ")

    def test_clear_buffer_keeps_the_input(self):
        self.type_line("print('old')")
        self.view.set_input("keep")
        self.pane.clear_buffer()
        self.assertEqual(self.view.current_text(), "keep")
        self.assertEqual(self.view.marginText(0), ">>> ")
        self.type_line("")

    def test_interrupt_by_ctrl_c(self):
        self.view.set_input("import time; time.sleep(30)")
        key(self.view, Qt.Key.Key_Return, "\r")
        self.assertTrue(wait_for(lambda: self.pane.state == ishell_pane.STATE_RUNNING))
        self.assertTrue(self.pane.interrupt_button.isEnabled())
        wait_for(lambda: False, 0.3)
        key(self.view, Qt.Key.Key_C, "", Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(wait_for(lambda: self.pane.state == ishell_pane.STATE_READY, 5))
        self.assertIn("KeyboardInterrupt", self.view.current_text())

    def test_stop_ends_the_session(self):
        ended = []
        self.pane.ended.connect(lambda: ended.append(True))
        self.pane.stop()
        self.assertTrue(wait_for(lambda: ended))
        self.assertEqual(self.pane.state, ishell_pane.STATE_DONE)
        self.assertTrue(self.view.readOnly())
        self.assertIn("Python3 Shell ended", self.view.current_text())
        self.assertFalse(self.pane.stop_button.isEnabled())


class MainWindowTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.main_window import MainWindow
        from qtedit.prefs import get_global_prefs
        self.prefs = get_global_prefs()
        self._saved = {name: self.prefs.get(name) for name in (
            "python3DefaultInterpreter", ishell.DEFAULT_LANGUAGE_PREF, ishell.CLOSE_ON_END_PREF,
            ishell.CWD_TYPE_PREF, ishell.CWD_SPECIFIC_PREF)}
        self.addCleanup(self._restore)
        self.prefs.set("python3DefaultInterpreter", sys.executable)
        self.prefs.set(ishell.DEFAULT_LANGUAGE_PREF, "Python3")
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.prefs.set(ishell.CWD_TYPE_PREF, "specific")
        self.prefs.set(ishell.CWD_SPECIFIC_PREF, self.dir)
        self.window = MainWindow(restore=False)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close_without_asking)
        self.addCleanup(lambda: self.window.shells().shutdown())
        self.commands = self.window._komodo_commands()

    def _restore(self):
        for name, value in self._saved.items():
            self.prefs.set(name, value)

    def test_menu_and_toolbar(self):
        from PySide6.QtWidgets import QMenu
        from qtedit import toolbar
        tools = self.window.menuBar().findChild(QMenu, "menu_tools")
        titles = [a.menu().objectName() if a.menu() else a.objectName() for a in tools.actions()]
        self.assertIn("menu_interactiveShell", titles)
        shell_menu = self.window.menuBar().findChild(QMenu, "menu_interactiveShell")
        data = [a.data() for a in shell_menu.actions() if not a.isSeparator()]
        self.assertEqual(data[0], "cmd_toggleInteractiveShell")
        self.assertIn("cmd_startPython3InteractiveShell", data)
        self.assertEqual(data[-1], "cmd_configureInteractiveShell")
        shell_menu.aboutToShow.emit()
        toggle = next(a for a in shell_menu.actions() if a.data() == "cmd_toggleInteractiveShell")
        self.assertIn("(Python3)", toggle.text())
        self.assertTrue(toggle.text().endswith("\tF12"), toggle.text())
        self.assertIsNotNone(toolbar.find_button("buttonInteractiveShell"))
        button = self.window._toolbar.buttons["buttonInteractiveShell"]
        menu = button.menu()
        menu.aboutToShow.emit()
        self.assertIn("(Python3)", menu.actions()[0].text())
        self.assertTrue(self.commands["cmd_startPython3InteractiveShell"].enabled())

    def test_toggle_starts_finds_and_hides(self):
        shells = self.window.shells()
        self.commands["cmd_toggleInteractiveShell"].run()
        pane = shells.find("Python3")
        self.assertIsNotNone(pane)
        self.assertEqual(pane.cwd, self.dir)
        self.assertTrue(wait_for(lambda: pane.state == ishell_pane.STATE_READY))
        self.assertIs(self.window.bottom_pane.widget(pane.widget_id), pane)
        # Again: the same shell; a new one only with Start.
        self.commands["cmd_toggleInteractiveShell"].run()
        self.assertEqual(shells.panes, [pane])
        self.commands["cmd_startInteractiveShell"].run()
        self.assertEqual(len(shells.panes), 2)
        second = shells.panes[1]
        self.assertTrue(wait_for(lambda: second.state == ishell_pane.STATE_READY))
        second.view.set_input("print('hi')")
        key(second.view, Qt.Key.Key_Return, "\r")
        self.assertTrue(wait_for(lambda: "hi\n" in second.view.current_text()))
        shells.close_pane(second, ask=False)
        self.assertEqual(shells.panes, [pane])

    def test_close_on_end(self):
        self.prefs.set(ishell.CLOSE_ON_END_PREF, True)
        shells = self.window.shells()
        pane = shells.start("Python3")
        self.assertTrue(wait_for(lambda: pane.state == ishell_pane.STATE_READY))
        wait_for(lambda: False, ishell_pane.MIN_SESSION_MS / 1000 + 0.1)
        pane.view.set_input("exit()")
        key(pane.view, Qt.Key.Key_Return, "\r")
        self.assertTrue(wait_for(lambda: pane not in shells.panes))

    def test_stays_open_when_the_pref_is_off(self):
        self.prefs.set(ishell.CLOSE_ON_END_PREF, False)
        shells = self.window.shells()
        pane = shells.start("Python3")
        self.assertTrue(wait_for(lambda: pane.state == ishell_pane.STATE_READY))
        pane.stop()
        self.assertTrue(wait_for(lambda: pane.state == ishell_pane.STATE_DONE))
        wait_for(lambda: False, 0.2)
        self.assertIn(pane, shells.panes)
        self.assertIsNone(shells.find("Python3"))

    def test_preferences_page(self):
        from qtedit.prefs_dialog import PreferencesDialog
        dialog = PreferencesDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertIsNotNone(dialog.item_for("ishellItem"))
        dialog.show_panel("ishellItem")
        panel = dialog.panel(ishell.PANEL_URL)
        self.assertTrue(all(binding.supported for binding in panel.bindings))
        self.assertIn("F12", panel.elements["preferred_lang_desc"].text())
        self.assertEqual(panel.elements["prefered_language"].currentData(), "Python3")
        self.assertTrue(panel.elements["specific"].isChecked())
        self.assertTrue(panel.elements["browse"].isEnabled())
        panel.elements["file"].setChecked(True)
        self.assertFalse(panel.elements[ishell.CWD_SPECIFIC_PREF].isEnabled())
        self.assertFalse(panel.elements["browse"].isEnabled())
        confirm = panel.elements["interactiveshell_confirm_close"]
        self.assertEqual(confirm.currentText(), "No")
        confirm.setCurrentIndex(confirm.findText("Ask me each time"))
        changes = dialog.changes()
        self.assertEqual(changes[ishell.CWD_TYPE_PREF], "file")
        self.assertIs(changes[ishell.CONFIRM_CLOSE_PREF], False)
        self.assertEqual(changes[ishell.CONFIRM_CLOSE_ACTION_PREF], "")

    def test_closing_the_window_asks_about_running_shells(self):
        from unittest import mock
        pane = self.window.shells().start("Python3")
        self.assertTrue(wait_for(lambda: pane.state == ishell_pane.STATE_READY))
        with mock.patch("qtedit.dialogs.custom_buttons", return_value="Cancel") as ask:
            self.assertFalse(self.window.shells().can_close_window())
        ask.assert_called_once()
        self.assertTrue(pane.is_running())
        self.assertTrue(self.window.shells().can_close_window())  # donotask: kill
        self.assertTrue(wait_for(lambda: not pane.is_running()))


if __name__ == "__main__":
    unittest.main()
