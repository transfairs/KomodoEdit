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


class MiddleClickTestCase(TabInNewWindowTestCase):
    """views-tabbed tabClicked: the middle button closes the tab."""

    def test_middle_click_closes(self):
        from unittest import mock
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        other = os.path.join(self.tmp.name, "b.txt")
        with open(other, "w") as f:
            f.write("two\n")
        self.window.resize(800, 600)
        self.window.show()
        self.window.open_file(self.path)
        self.window.open_file(other)
        bar = self.window.tabs.tabBar()
        index = self.paths(self.window).index(self.path)
        point = bar.tabRect(self.window.tabs.local_index(index)).center()
        # Pressed on one tab, released on another: nothing.
        QTest.mousePress(bar, Qt.MouseButton.MiddleButton, pos=point)
        QTest.mouseRelease(bar, Qt.MouseButton.MiddleButton, pos=bar.rect().bottomRight() * 2)
        self.assertIn(self.path, self.paths(self.window))
        QTest.mouseClick(bar, Qt.MouseButton.MiddleButton, pos=point)
        self.assertNotIn(self.path, self.paths(self.window))
        self.assertIn(other, self.paths(self.window))
        # A modified file is offered to save first.
        editor = self.window.tabs.widget(self.paths(self.window).index(other))
        editor.insertText(0, "x")
        point = bar.tabRect(self.window.tabs.local_index(self.window.tabs.indexOf(editor))).center()
        with mock.patch.object(self.window, "_offer_to_save_editor", return_value=False) as offer:
            QTest.mouseClick(bar, Qt.MouseButton.MiddleButton, pos=point)
        offer.assert_called()
        self.assertIn(other, self.paths(self.window))
