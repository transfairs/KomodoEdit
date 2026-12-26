"""Komodo IDE's formatters in the main window: the commands, Code >
Format, the editor context menu's Format, the side toolbar's button,
format on save, the Eclipse key binding and the Preferences page."""

import os
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PySide6.QtCore import QCoreApplication, QEvent, QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from qtedit import keybindings, prefs_panels, toolbar  # noqa: E402
from qtedit.formatters import prefs_ui, view as formatters  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])

CSS_ID = "{d800c5d0-4d6e-4160-9d0b-a5b6437a640a}"


class WindowTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.main_window import MainWindow
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.window = MainWindow(restore=False)
        self.addCleanup(self._close)

    def _close(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def open(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "w", newline="") as f:
            f.write(text)
        self.window.open_file(path)
        return path, self.window._editor()

    def text(self, editor):
        return editor.textRange(0, editor.length())

    def test_commands(self):
        commands = self.window._komodo_commands()
        path, editor = self.open("a.css", "a{color:red}")
        command = commands[formatters.COMMAND]
        self.assertTrue(command.enabled())
        command.run()
        self.assertEqual(self.text(editor), "a {\n    color: red\n}")
        self.assertTrue(commands[formatters.COMMAND_BLOCK].enabled())
        editor.setSelectionMode(1)  # rectangular
        self.assertFalse(command.enabled())
        editor.setSelectionMode(0)

    def test_rectangular_selection_warned(self):
        path, editor = self.open("a.css", "a{color:red}\nb{color:blue}\n")
        messages = []
        self.window.notifier.send = lambda message, category=None, **opts: messages.append((message, category))
        editor.setRectangularSelectionAnchor(1)
        editor.setRectangularSelectionCaret(15)
        self.assertTrue(editor.selectionIsRectangle())
        self.window.format_view()
        self.assertEqual(self.text(editor), "a{color:red}\nb{color:blue}\n")
        self.assertEqual(messages[0][1], "formatting")

    def test_sub_language_block(self):
        page = "<html><head><style>\nbody{margin:0}\n</style></head></html>\n"
        path, editor = self.open("a.html", page)
        editor.gotoPos(page.index("margin"))
        self.window.format_sub_language_block()
        self.assertEqual(self.text(editor), page.replace("body{margin:0}", "body {\n    margin: 0\n}"))

    def test_code_menu(self):
        path, editor = self.open("a.css", "a{color:red}")
        code = self.window.menuBar().findChild(QMenu, formatters.CODE_MENU_ID)
        self.assertIsNotNone(code)
        parent = code.menuAction().associatedObjects()
        owner = next(o for o in parent if isinstance(o, QMenu) and o is not code)
        names = [a.menu().objectName() if a.menu() else a.objectName() for a in owner.actions()]
        self.assertEqual(names.index(formatters.CODE_MENU_ID), names.index(formatters.CODE_MENU_ANCHOR) + 1)
        code.aboutToShow.emit()
        labels = [a.text().replace("&", "") for a in code.actions() if not a.isSeparator()]
        self.assertIn("Document using CSS Beautify", labels)
        item = next(a for a in code.actions() if a.text().replace("&", "") == "Document using CSS Beautify")
        item.trigger()
        self.assertEqual(self.text(editor), "a {\n    color: red\n}")

    def test_editor_context_menu(self):
        path, editor = self.open("a.css", "a{color:red}")
        menus = []
        original = self.window._menu_builder.context_menu

        def capture(*args, **kwargs):
            menu = original(*args, **kwargs)
            menu.exec = lambda *a: None
            menus.append(menu)
            return menu
        self.window._menu_builder.context_menu = capture
        self.window._show_editor_context_menu(editor, QPoint(5, 5))
        sub = menus[0].findChild(QMenu, formatters.CONTEXT_MENU_ID)
        self.assertIsNotNone(sub)
        sub.aboutToShow.emit()
        labels = [a.text().replace("&", "") for a in sub.actions() if not a.isSeparator()]
        self.assertIn("On File Save using CSS Beautify", labels)

    def test_button(self):
        button = next(b for b in toolbar.DYNAMIC if b.id == formatters.BUTTON_ID)
        self.assertEqual(button.group, "linters")
        self.open("a.css", "a{color:red}")
        self.assertTrue(button.is_enabled(self.window))
        labels = [i["label"] for i in button.menuitems(self.window) if i]
        self.assertIn("Document using CSS Beautify", labels)

    def test_format_on_save(self):
        path, editor = self.open("a.css", "a{color:red}")
        formatters.set_on_save(editor.prefs, "CSS", CSS_ID, True)
        editor.appendText("b{color:blue}")
        self.window.save_current()
        with open(path, newline="") as f:
            saved = f.read()
        self.assertEqual(saved, "a {\n    color: red\n}\n\nb {\n    color: blue\n}")
        self.assertFalse(editor.modify())
        # The file's own choice: other CSS files save unformatted.
        path2, editor2 = self.open("b.css", "c{color:green}")
        editor2.appendText(" ")
        self.window.save_current()
        with open(path2, newline="") as f:
            self.assertEqual(f.read(), "c{color:green} ")
        formatters.use_from_parent(editor.prefs, "CSS")
        self.assertEqual(formatters.on_save_choices(editor.prefs, "CSS"), {})


class KeyBindingTestCase(unittest.TestCase):
    def test_eclipse_binds_cmd_format(self):
        scheme = keybindings.load("Eclipse")
        keys = scheme.active_keys(formatters.COMMAND)
        self.assertTrue(keys)
        self.assertIn("Ctrl+Shift+F", [str(k) for k in keys])


class PrefsDialogTestCase(unittest.TestCase):
    def test_page_after_find(self):
        from qtedit.prefs_dialog import PreferencesDialog
        formatters.ensure_registered()
        # Registered again: an earlier test may have registered the page
        # before Interactive Shell's (MainWindow registers it after).
        prefs_ui.register_panel()
        ids = [e.get("id") for e in prefs_panels.load_ui()["tree"]]
        self.assertEqual(ids.index(prefs_ui.PANEL_ENTRY["id"]), ids.index("findItem") + 1)
        dialog = PreferencesDialog(prefs=PrefSet(PrefSet()), current_language="CSS")
        self.addCleanup(dialog.deleteLater)
        self.assertIsNotNone(dialog.item_for(prefs_ui.PANEL_ENTRY["id"]))
        dialog.show_panel(prefs_ui.PANEL_ENTRY["id"])
        panel = dialog.panel(prefs_ui.PANEL_URL)
        self.assertIsInstance(panel._script, prefs_ui.FormattersPanelScript)
        self.assertEqual(panel._script.selected().id, CSS_ID)


if __name__ == "__main__":
    unittest.main()
