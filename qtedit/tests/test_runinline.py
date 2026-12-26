"""Komodo IDE's Run In-line: the file, the unsaved buffer or the
selection under its interpreter, the output in the HUD."""

import os
import shutil
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import runinline  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


def wait_for(condition, timeout=20.0):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.01)
    return condition()


def _drop(widget):
    """A test's editor really goes: a shown one left for later would be the
    focus a main window takes for its current editor."""
    from PySide6.QtCore import QCoreApplication, QEvent
    widget.close()
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    _app.processEvents()


class FakeNotifier:
    def __init__(self):
        self.messages = []

    def interact(self, message, category=None, **opts):
        self.messages.append((message, category, opts.get("priority")))


class FakeWindow:
    def __init__(self):
        self.notifier = FakeNotifier()


class RunInlineTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.editor import CodeEditor
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.prefs = PrefSet()
        self.prefs.set("python3DefaultInterpreter", sys.executable)
        self.window = FakeWindow()
        self.editor = CodeEditor()
        self.editor.resize(600, 400)
        self.editor.show()
        self.addCleanup(_drop, self.editor)
        self.addCleanup(self._close_hud)

    def _close_hud(self):
        hud = runinline.current_hud()
        if hud is not None:
            hud.close()
        _app.processEvents()

    def python_file(self, text):
        path = os.path.join(self.dir, "script.py")
        with open(path, "w") as f:
            f.write(text)
        self.editor.setText(text)
        self.editor.setSavePoint()
        self.editor.filepath = path
        self.editor.set_komodo_language("Python3")
        return path

    def run_and_wait(self):
        hud = runinline.run(self.window, self.editor, self.prefs)
        self.assertIsNotNone(hud)
        self.assertTrue(wait_for(lambda: not hud.running))
        return hud

    def test_runs_the_saved_file_in_its_directory(self):
        self.python_file("import os, sys\nprint('cwd', os.getcwd())\nprint('args', sys.argv[1:])\n")
        self.editor.prefs.set(runinline.OPTIONS_PREF, {"args": ["one", "two"]})
        hud = self.run_and_wait()
        self.assertEqual(hud.label.text(), "$ Running script.py")
        self.assertIn(f"cwd {os.path.realpath(self.dir)}", hud.text())
        self.assertIn("args ['one', 'two']", hud.text())
        self.assertEqual(hud.button.text(), "close")

    def test_unsaved_buffer_and_failure(self):
        self.python_file("print('saved')\n")
        self.editor.setText("import sys\nprint('unsaved')\nsys.exit(3)\n")
        hud = self.run_and_wait()
        self.assertEqual(hud.label.text(), "$ Running buffer (unsaved)")
        self.assertIn("unsaved", hud.text())
        self.assertTrue(hud.text().rstrip().endswith("FAIL: 3"))
        self.assertEqual(sorted(os.listdir(self.dir)), ["script.py"])

    def test_selection(self):
        self.python_file("print('first')\nprint('second')\n")
        self.editor.setSel(0, len("print('first')"))
        hud = self.run_and_wait()
        self.assertEqual(hud.label.text(), "$ Running selection")
        self.assertEqual(hud.text().strip(), "first")
        self.assertIsNone(hud.temp_dir)

    def test_stop_then_close(self):
        self.python_file("import time\nprint('start', flush=True)\ntime.sleep(30)\n")
        hud = runinline.run(self.window, self.editor, self.prefs)
        self.assertTrue(wait_for(lambda: "start" in hud.text()))
        self.assertEqual(hud.button.text(), "stop")
        hud.button.click()
        self.assertTrue(wait_for(lambda: not hud.running))
        self.assertIn("FAIL", hud.text())
        hud.button.click()
        _app.processEvents()
        self.assertIsNone(runinline.current_hud())

    def test_messages(self):
        self.assertIsNone(runinline.run(self.window, None, self.prefs))
        self.editor.setText("plain")
        self.editor.set_komodo_language("Text")
        self.assertFalse(runinline.is_enabled(self.editor))
        self.assertIsNone(runinline.run(self.window, self.editor, self.prefs))
        self.assertEqual(self.window.notifier.messages, [
            (runinline.NO_FILE, "commands", "warning"), (runinline.NOT_SUPPORTED, "commands", "warning")])

    def test_javascript_runs_under_node(self):
        self.editor.set_komodo_language("JavaScript")
        self.assertEqual(runinline.language_of(self.editor), "Node.js")
        self.assertTrue(runinline.is_enabled(self.editor))


class MainWindowTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.main_window import MainWindow
        from qtedit.prefs import get_global_prefs
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        prefs = get_global_prefs()
        saved = prefs.get("python3DefaultInterpreter")
        self.addCleanup(prefs.set, "python3DefaultInterpreter", saved)
        prefs.set("python3DefaultInterpreter", sys.executable)
        self.window = MainWindow(restore=False)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close_without_asking)
        self.window.show()

    def test_command_button_and_keys(self):
        from qtedit import clipboard_manager, keybindings, toolbar
        path = os.path.join(self.dir, "hello.py")
        with open(path, "w") as f:
            f.write("print('hello from', 'qtedit')\n")
        self.window.open_file(path)
        commands = self.window._komodo_commands()
        self.assertTrue(commands[runinline.COMMAND].enabled())
        self.assertIn(runinline.BUTTON_ID, [b.id for b in toolbar.DYNAMIC])
        commands[runinline.COMMAND].run()
        hud = runinline.current_hud()
        self.addCleanup(lambda: runinline.current_hud() and runinline.current_hud().close())
        self.assertTrue(wait_for(lambda: not hud.running))
        self.assertEqual(hud.text().strip(), "hello from qtedit")
        self.assertIn("Ctrl+Shift+V", keybindings.load("Default").active_keys(clipboard_manager.COMMAND_PASTE))
        self.assertTrue(commands[clipboard_manager.COMMAND_PASTE].enabled())
        commands[clipboard_manager.COMMAND_CLEAR].run()
        self.assertEqual(clipboard_manager.history().entries(), [])


if __name__ == "__main__":
    unittest.main()
