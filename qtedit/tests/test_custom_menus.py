"""Custom menus and toolbars from the toolbox (peMenu.js), and the
toolbar area's context menu (#context-toolbox-menu)."""
import json
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu, QToolBar, QToolButton  # noqa: E402

from qtedit.main_window import MainWindow  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402
from qtedit.toolbox import custom_menus, model, operations as ops  # noqa: E402

_app = QApplication.instance() or QApplication([])


def set_priority(path, priority, **fields):
    ops.set_folder_data(path, {"priority": priority, **fields})


class CustomMenusTestCase(unittest.TestCase):
    def setUp(self):
        get_global_prefs().set(custom_menus.HIDDEN_PREF, "")
        self.window = MainWindow(restore=False)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.window._toolbox_root = os.path.join(self.tmp.name, "toolbox")
        os.makedirs(self.root)
        self.late = ops.create_container(self.root, "Late", ops.MENU)
        set_priority(self.late, 300)
        self.menu_dir = ops.create_container(self.root, "My Menu", ops.MENU)
        set_priority(self.menu_dir, 50, accesskey="y")
        self.sub = ops.create_container(self.menu_dir, "Sub")
        self.snippet = model.create_item(self.menu_dir, "beta", model.SNIPPET, "hi")
        model.create_item(self.menu_dir, "Alpha", model.URL, "https://example.com")
        model.create_item(self.sub, "Inner", model.SNIPPET, "x")
        self.toolbar_dir = ops.create_container(self.root, "Bar", ops.TOOLBAR)
        model.create_item(self.toolbar_dir, "Run", model.COMMAND, "true")
        model.create_item(ops.create_container(self.toolbar_dir, "More"), "Deep", model.SNIPPET, "d")
        self.window._refresh_toolbox()

    def tearDown(self):
        get_global_prefs().set(custom_menus.HIDDEN_PREF, "")
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def menubar_labels(self):
        return [a.text() for a in self.window.menuBar().actions()]

    def custom_toolbars(self):
        return [t for t in self.window.findChildren(QToolBar) if t.objectName().startswith("ko_custom_")]

    def test_menus_follow_the_menubar_by_priority(self):
        labels = self.menubar_labels()
        self.assertEqual(labels[-2:], ["M&y Menu", "Late"])
        menu = self.window.menuBar().actions()[-2].menu()
        # Folders first, then by type (URL before snippet), then by name.
        self.assertEqual([a.text() for a in menu.actions()], ["Sub", "Alpha", "beta"])
        self.assertEqual([a.text() for a in menu.actions()[0].menu().actions()], ["Inner"])
        with mock.patch.object(self.window, "invoke_tool") as invoke:
            menu.actions()[2].trigger()
        self.assertEqual(invoke.call_args[0][0].name, "beta")

    def test_menus_change_with_the_toolbox(self):
        later = self.window.toolbox_rename(self.late, ask=lambda *_a, **_k: "Later")
        self.assertEqual(self.menubar_labels()[-1], "Later")
        self.window.toolbox_delete([later], ask=lambda *_a, **_k: "Yes")
        self.assertEqual(self.menubar_labels()[-1], "M&y Menu")
        self.assertEqual(self.menubar_labels().count("M&y Menu"), 1)

    def test_toolbar(self):
        toolbars = self.custom_toolbars()
        self.assertEqual([t.windowTitle() for t in toolbars], ["Bar"])
        bar = toolbars[0]
        self.assertTrue(self.window.toolBarBreak(bar))
        button = bar.findChild(QToolButton, custom_menus.custom_id(
            model.scan_toolbox(self.toolbar_dir).folders[0]))
        self.assertEqual([a.text() for a in button.menu().actions()], ["Deep"])
        run = [a for a in bar.actions() if a.text() == "Run"][0]
        with mock.patch.object(self.window, "invoke_tool") as invoke:
            run.trigger()
        self.assertEqual(invoke.call_args[0][0].value, "true")
        self.window._refresh_toolbox()
        self.assertEqual(len(self.custom_toolbars()), 1)

    def test_toolbars_menu_and_context_menu(self):
        self.window.show()
        toggle = self.window._komodo_commands()["cmd_toggleToolbars"].run
        if self.window._toolbar.isHidden():
            self.assertFalse(self.custom_toolbars()[0].isVisible())
            toggle()
        toolbars_menu = self.window.menuBar().findChild(QMenu, "menu_toolbars")
        toolbars_menu.aboutToShow.emit()
        labels = [a.text() for a in toolbars_menu.actions() if a.isVisible()]
        self.assertEqual(labels[-2:], ["Bar", "&Customize..."])
        self.assertEqual(labels[-3], "")  # the separator shows with custom toolbars
        bar = self.custom_toolbars()[0]
        self.assertTrue(bar.isVisible())
        [a for a in toolbars_menu.actions() if a.text() == "Bar"][0].trigger()
        self.assertFalse(bar.isVisible())
        self.assertEqual(custom_menus.hidden_ids(get_global_prefs()), [bar.objectName()])
        self.window._refresh_toolbox()
        self.assertFalse(self.custom_toolbars()[0].isVisible())
        menu = self._menu = self.window.createPopupMenu()
        texts = [a.text() for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(texts[0], "Show Toolbars")
        self.assertIn("Show Menubar", texts)
        item = [a for a in menu.actions() if a.text() == "Bar"][0]
        self.assertFalse(item.isChecked())
        item.trigger()
        self.assertTrue(self.custom_toolbars()[0].isVisible())
        toggle()
        self.assertFalse(self.custom_toolbars()[0].isVisible())
        toggle()
        self.assertTrue(self.custom_toolbars()[0].isVisible())

    def test_without_custom_toolbars_the_separator_hides(self):
        self.window.toolbox_delete([self.toolbar_dir], ask=lambda *_a, **_k: "Yes")
        menu = self._menu = self.window.createPopupMenu()
        self.assertEqual([a.text() for a in menu.actions() if a.isVisible()][-1], "&Customize...")
        self.assertFalse([a for a in menu.actions() if a.isVisible()][-2].isSeparator())


class HelpersTestCase(unittest.TestCase):
    def test_priority_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = ops.create_container(tmp, "M", ops.MENU)
            with open(os.path.join(path, ops.FOLDER_DATA), encoding="utf-8") as f:
                data = json.load(f)
            data.pop("priority")
            with open(os.path.join(path, ops.FOLDER_DATA), "w", encoding="utf-8") as f:
                json.dump(data, f)
            folder = model.scan_toolbox(tmp).folders[0]
            self.assertEqual(custom_menus.priority(folder), 100)
            self.assertEqual(custom_menus.containers([model.scan_toolbox(tmp)], ops.MENU), [folder])


if __name__ == "__main__":
    unittest.main()
