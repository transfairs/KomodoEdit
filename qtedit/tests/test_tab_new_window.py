import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit.main_window import MainWindow  # noqa: E402

_app = QApplication.instance() or QApplication([])


class TabInNewWindowTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.txt")
        with open(self.path, "w") as f:
            f.write("one\n")
        self.window = MainWindow(restore=False)
        self.others = []

    def tearDown(self):
        for window in [self.window] + self.others:
            window.close_without_asking()
            window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def paths(self, window):
        return [getattr(window.tabs.widget(i), "filepath", None) for i in range(window.tabs.count())]

    def test_open_and_move(self):
        self.window.open_file(self.path)
        commands = self.window._komodo_commands()
        self.assertTrue(commands["cmd_openTabInNewWindow"].enabled())
        other = self.window.open_tab_in_new_window()
        self.others.append(other)
        self.assertEqual(self.paths(other), [self.path])
        self.assertIn(self.path, self.paths(self.window))
        other = self.window.open_tab_in_new_window(move=True)
        self.others.append(other)
        self.assertEqual(self.paths(other), [self.path])
        self.assertNotIn(self.path, self.paths(self.window))

    def test_untitled_cannot(self):
        self.window.new_file("Text")
        self.assertFalse(self.window._komodo_commands()["cmd_moveTabToNewWindow"].enabled())
        self.assertIsNone(self.window.open_tab_in_new_window())
