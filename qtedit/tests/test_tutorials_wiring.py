"""The tutorials wired into MainWindow: Help > Tutorials, the Tutorials
folder imported into the toolbox, a tutorial tool started from the
toolbox, its context menu and the toolbox's New Tutorial entry."""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

import qtedit.tutorials as tutorials  # noqa: E402
from qtedit.main_window import MainWindow  # noqa: E402
from qtedit.toolbox import model  # noqa: E402

_app = QApplication.instance() or QApplication([])


class TutorialsWiringTestCase(unittest.TestCase):
    def setUp(self):
        self.window = MainWindow()
        self.addCleanup(self.window.close_without_asking)

    def test_help_menu_and_commands(self):
        menu = self.window.menuBar().findChild(QMenu, tutorials.HELP_MENU_ID)
        self.assertIsNotNone(menu)
        labels = [a.text().replace("&", "") for a in menu.actions() if a.text()]
        self.assertIn("Python Tutorial", labels)
        self.assertIn("cmd_helpPythonTutorial", self.window._commands)

    def test_toolbox_tutorial_tools(self):
        folder = os.path.join(self.window._toolbox_root, "Tutorials")
        path = os.path.join(folder, "The_Toolbox.ktf")
        self.assertTrue(os.path.isfile(path))
        item = model._parse_item(path)
        self.assertEqual(item.type, model.TUTORIAL)
        with mock.patch.object(tutorials, "start_item") as start:
            self.window.invoke_tool(item)
        start.assert_called_once_with(self.window, item)

        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        self.window._fill_toolbox_add_menu(menu, folder)
        self.assertIn("New Tutorial...", [a.text() for a in menu.actions()])
        with mock.patch.object(tutorials, "add_tutorial", return_value=None) as add:
            self.assertIsNone(self.window.toolbox_new(folder, model.TUTORIAL))
        add.assert_called_once_with(self.window, folder)

    def test_yaml_and_logic_tabs(self):
        path = os.path.join(self.window._toolbox_root, "Tutorials", "The_Toolbox.ktf")
        item = model._parse_item(path)
        self.window._open_snippet_editor(item)
        count = self.window.tabs.count()
        self.window._open_snippet_editor(tutorials.logic_item(item))
        self.assertEqual(self.window.tabs.count(), count + 1)
        titles = [self.window.tabs.tabText(i) for i in range(self.window.tabs.count())]
        self.assertIn(f"Tutorial: {item.name}", titles)
        self.assertIn(f"Tutorial Logic: {item.name}", titles)
        self.window._open_snippet_editor(item)
        self.assertEqual(self.window.tabs.count(), count + 1)

    def test_focus_mode_callout_element(self):
        host = tutorials.controller(self.window).host
        button = host.find_element("#sdk_button_toggleLeftPanetoggleFocusMode")
        self.assertIsNotNone(button)
        self.assertEqual(button.objectName(), "toggleFocusMode")


if __name__ == "__main__":
    unittest.main()
