import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtWidgets import QApplication, QMainWindow  # noqa: E402

from qtedit.menus import (  # noqa: E402
    Command, MenuBuilder, _with_accesskey, kkf_to_sequence, load_context_menu, load_menus)

_app = QApplication.instance() or QApplication([])


class KkfTestCase(unittest.TestCase):
    def test_chords_and_special_keys(self):
        self.assertEqual(kkf_to_sequence("Ctrl+K Ctrl+J"), QKeySequence("Ctrl+K, Ctrl+J"))
        self.assertEqual(kkf_to_sequence("Ctrl++"), QKeySequence("Ctrl++"))
        self.assertEqual(kkf_to_sequence("Shift+Page_Down"), QKeySequence("Shift+PgDown"))


class MenuBuilderTestCase(unittest.TestCase):
    NODES = [{
        "type": "menu", "id": "menu_file", "label": "File", "accesskey": "F",
        "children": [
            {"type": "menuitem", "id": "a", "label": "Save", "command": "cmd_save", "shortcut": "Ctrl+S"},
            {"type": "separator"},
            {"type": "menuitem", "id": "b", "label": "Revert", "command": "cmd_revert", "shortcut": "Ctrl+K R"},
            {"type": "menuitem", "id": "c", "label": "Hidden", "hidden": True},
        ],
    }]

    def setUp(self):
        self.window = QMainWindow()
        self.saved = []
        self.builder = MenuBuilder(self.window, {"cmd_save": Command(lambda: self.saved.append(1))})
        self.builder.build(self.window.menuBar(), self.NODES)
        self.items = [a for a in self.window.menuBar().actions()[0].menu().actions()]

    def tearDown(self):
        self.window.deleteLater()
        _app.processEvents()

    def test_accesskey_becomes_mnemonic(self):
        self.assertEqual(self.window.menuBar().actions()[0].text(), "&File")

    def test_accesskey_prefers_same_case(self):
        self.assertEqual(_with_accesskey("View Line Numbers", "N"), "View Line &Numbers")
        self.assertEqual(_with_accesskey("View EOL Markers", "E"), "View &EOL Markers")
        self.assertEqual(_with_accesskey("Close Others", "h"), "Close Ot&hers")
        self.assertEqual(_with_accesskey("Save", "S"), "&Save")
        self.assertEqual(_with_accesskey("Fold", "o"), "F&old")

    def test_implemented_command_is_bound(self):
        save = self.builder.actions["cmd_save"]
        self.assertEqual(save.shortcut(), QKeySequence("Ctrl+S"))
        save.trigger()
        self.assertEqual(self.saved, [1])

    def test_unimplemented_command_is_disabled_and_unbound(self):
        revert = [a for a in self.items if a.data() == "cmd_revert"][0]
        self.assertFalse(revert.isEnabled())
        self.assertTrue(revert.shortcut().isEmpty())
        self.assertTrue(revert.text().endswith("\tCtrl+K, R"))

    def test_hidden_items_are_skipped(self):
        self.assertEqual(len([a for a in self.items if not a.isSeparator()]), 2)

    def test_add_on_items_show_while_their_command_exists(self):
        """An item from an add-on's overlay (the spellchecker's Check
        Spelling) is there only while the add-on registers its command,
        which can happen after the menus were built."""
        commands = {}
        window = QMainWindow()
        self.addCleanup(window.deleteLater)
        builder = MenuBuilder(window, commands)
        builder.build(window.menuBar(), [{"type": "menu", "id": "menu_tools", "label": "Tools", "children": [
            {"type": "menuitem", "id": "s", "label": "Check Spelling...", "command": "cmd_checkSpelling",
             "package": "komodospellchecker"}]}])
        menu = window.menuBar().actions()[0].menu()
        item = menu.actions()[0]
        self.assertFalse(item.isVisible())
        checked = []
        commands["cmd_checkSpelling"] = Command(lambda: checked.append(1))
        menu.aboutToShow.emit()
        self.assertTrue(item.isVisible())
        item.trigger()
        self.assertEqual(checked, [1])
        del commands["cmd_checkSpelling"]
        menu.aboutToShow.emit()
        self.assertFalse(item.isVisible())


class SnapshotTestCase(unittest.TestCase):
    def test_komodo_menubar_order(self):
        labels = [m["label"] for m in load_menus() if not m.get("hidden")]
        self.assertEqual(
            labels,
            ["File", "Edit", "Code", "Navigation", "View", "Project", "Tools", "Help"],
        )

    def test_tab_context_menu_order(self):
        """Komodo 12.10's tabContextMenu as dumped from a running instance
        (overlays from morekomodo and places included)."""
        def labels(nodes):
            return [n["label"] if n["type"] != "separator" else "-" for n in nodes
                    if not n.get("hidden")]
        nodes = load_context_menu("tabContextMenu")
        self.assertEqual(labels(nodes), [
            "Close", "Close Others", "Close All", "-", "Move to ..", "Copy to ..", "Rename",
            "Delete", "-", "Placement", "File Actions", "-", "Copy Full Path", "Copy File Name",
            "Copy Directory Name", "-", "Show In Places", "Refresh Status", "File Preferences"])
        actions = [n for n in nodes if n.get("label") == "File Actions"][0]["children"]
        self.assertEqual(labels(actions), [
            "Save", "Save As...", "Save As Other", "Show Unsaved Changes", "Revert", "-", "-",
            "Create Mapped URI"])


class ContextMenuTestCase(unittest.TestCase):
    def setUp(self):
        self.window = QMainWindow()
        self.ran = []
        self.builder = MenuBuilder(self.window, {
            "cmd_bufferClose": Command(lambda: self.ran.append("close")),
            "cmd_save": Command(lambda: None, enabled=lambda: False),
            "places_trackCurrentTab": Command(lambda: None, checked=lambda: True),
        })

    def tearDown(self):
        self.window.deleteLater()
        _app.processEvents()

    def test_states_and_no_window_shortcuts(self):
        before = len(self.window.actions())
        menu = self.builder.context_menu("tabContextMenu", self.window)
        self.assertEqual(len(self.window.actions()), before)
        close = menu.actions()[0]
        self.assertEqual(close.text(), "&Close\tCtrl+W")
        self.assertTrue(close.shortcut().isEmpty())
        close.trigger()
        self.assertEqual(self.ran, ["close"])
        self.assertFalse(menu.actions()[1].isEnabled())  # Close Others: not implemented here
        file_actions = [a for a in menu.actions() if a.text() == "File Actions"][0].menu()
        self.assertFalse(file_actions.actions()[0].isEnabled())  # cmd_save disabled now

    def test_items_without_command_use_their_id(self):
        nodes = [{"type": "menu", "id": "m", "label": "Navigation", "children": [
            {"type": "menuitem", "id": "places_trackCurrentTab", "label": "Synchronize",
             "checkable": "checkbox", "oncommand": "ko.places.manager.trackCurrentTab(this);"}]}]
        self.builder.build(self.window.menuBar(), nodes)
        action = self.builder.actions["places_trackCurrentTab"]
        self.assertTrue(action.isEnabled())
        self.window.menuBar().actions()[0].menu().aboutToShow.emit()
        self.assertTrue(action.isChecked())


class EnabledStateTestCase(unittest.TestCase):
    NODES = [{
        "type": "menu", "id": "menu_code", "label": "Code", "accesskey": "C",
        "children": [
            {"type": "menuitem", "id": "a", "label": "Comment", "command": "cmd_comment", "shortcut": "Ctrl+/"},
        ],
    }]

    def setUp(self):
        self.window = QMainWindow()
        self.ran = []
        builder = MenuBuilder(self.window, {
            "cmd_comment": Command(lambda: self.ran.append(1), enabled=lambda: False),
        })
        builder.build(self.window.menuBar(), self.NODES)
        self.menu = self.window.menuBar().actions()[0].menu()
        self.action = builder.actions["cmd_comment"]

    def tearDown(self):
        self.window.deleteLater()
        _app.processEvents()

    def test_shortcut_works_again_after_menu_closes(self):
        self.menu.aboutToShow.emit()
        self.assertFalse(self.action.isEnabled())
        self.menu.aboutToHide.emit()
        self.assertTrue(self.action.isEnabled())
