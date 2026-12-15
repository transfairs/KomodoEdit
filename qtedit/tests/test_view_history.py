import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import main_window, view_history  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])


class WindowTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.window = main_window.MainWindow()
        self.paths = []
        for name in "abcd":
            path = os.path.join(self.tmp.name, name + ".txt")
            with open(path, "w") as f:
                f.write(name)
            self.paths.append(path)
            self.window.open_file(path)  # a, b, c, d: d current

    def tearDown(self):
        get_global_prefs().delete("select_most_recent_buffer_on_buffer_close")
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def current(self):
        return os.path.basename(self.window._editor().filepath)[0]

    def go(self, name):
        self.window.open_file(self.paths["abcd".index(name)])

    def run_command(self, command):
        self.window._run_command_id(command)

    def test_commands_have_window_shortcuts(self):
        # No menu item carries them, so the window must bind the keys.
        shortcuts = self.window._window_shortcuts
        self.assertIn("Ctrl+PgDown", [k.toString() for k in shortcuts["cmd_bufferNext"].shortcuts()])
        self.assertIn("Ctrl+PgUp", [k.toString() for k in shortcuts["cmd_bufferPrevious"].shortcuts()])
        self.assertIn("Ctrl+Tab", [k.toString() for k in shortcuts["cmd_bufferNextMostRecent"].shortcuts()])

    def test_next_and_previous_wrap(self):
        self.run_command("cmd_bufferNext")
        self.assertEqual(self.current(), "a")
        self.run_command("cmd_bufferPrevious")
        self.assertEqual(self.current(), "d")
        self.run_command("cmd_bufferPrevious")
        self.assertEqual(self.current(), "c")

    def test_most_recent_session(self):
        self.go("a")
        self.go("c")  # recent: c, a, d, b
        with mock.patch.object(QApplication, "queryKeyboardModifiers",
                               return_value=Qt.KeyboardModifier.ControlModifier):
            self.run_command("cmd_bufferNextMostRecent")
            self.assertEqual(self.current(), "a")
            self.run_command("cmd_bufferNextMostRecent")  # still held: further back
            self.assertEqual(self.current(), "d")
        QTest.keyRelease(self.window, Qt.Key.Key_Control)
        self.assertEqual([os.path.basename(v.filepath)[0] for v in self.window._view_history.views],
                         ["d", "c", "a", "b"])
        self.run_command("cmd_bufferNextMostRecent")  # Ctrl already up: one step
        self.assertEqual(self.current(), "c")
        self.run_command("cmd_bufferNextLeastRecent")
        self.assertEqual(self.current(), "b")

    def test_close_selects_most_recent(self):
        self.go("a")
        self.go("c")
        self.window._close_tab(self.window.tabs.currentIndex())
        self.assertEqual(self.current(), "d")  # the neighbour
        get_global_prefs().set("select_most_recent_buffer_on_buffer_close", True)
        self.go("b")
        self.go("d")
        self.window._close_tab(self.window.tabs.currentIndex())
        self.assertEqual(self.current(), "b")


class HistoryTestCase(unittest.TestCase):
    def test_stack(self):
        made = []
        history = view_history.ViewHistory(made.append)
        for view in ("x", "y", "z"):
            history.view_opened(view)
        history.view_changed("z")
        self.assertEqual(history.next_most_recent(), "y")
        self.assertEqual(history.next_least_recent(), "x")
        history.view_closed("y")
        self.assertEqual(history.next_most_recent(), "x")


if __name__ == "__main__":
    unittest.main()
