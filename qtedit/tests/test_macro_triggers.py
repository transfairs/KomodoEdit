import json
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import macros, main_window  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402
from qtedit.toolbox import model as toolbox_model  # noqa: E402
from qtedit.toolbox.macro_dialog import MacroPropertiesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])


def write_macro(folder, name, code, **fields):
    path = os.path.join(folder, name + toolbox_model.ITEM_EXTENSION)
    data = {"name": name, "type": "macro", "value": code.splitlines(), "language": "JavaScript",
            "async": False, "trigger_enabled": False, "trigger": "trigger_postopen", **fields}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return path


class ModelTestCase(unittest.TestCase):
    def test_hooked_macros_by_rank(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_macro(tmp, "a", "", trigger_enabled=True, trigger="trigger_postsave")
            write_macro(tmp, "b", "", trigger_enabled="true", trigger="trigger_postsave", rank=5)
            write_macro(tmp, "c", "", trigger_enabled=True, trigger="trigger_postsave", rank=1)
            write_macro(tmp, "d", "", trigger_enabled=False, trigger="trigger_postsave")
            write_macro(tmp, "e", "", trigger_enabled=True, trigger="trigger_presave")
            tree = toolbox_model.scan_toolbox(tmp)
            names = [m.name for m in toolbox_model.hooked_macros([tree], "trigger_postsave")]
            self.assertEqual(names, ["c", "b", "a"])

    def test_return_statement(self):
        self.assertTrue(macros.run("komodo.assertMacroVersion(3);\nreturn true;", None, print))
        self.assertFalse(macros.run("return false;", None, print))
        self.assertFalse(macros.run("// nothing", None, print))

    def test_properties_dialog(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_macro(tmp, "m", "")
            item = toolbox_model.scan_toolbox(tmp).items[0]
            dialog = MacroPropertiesDialog(item)
            self.assertFalse(dialog._radios["trigger_postopen"].isEnabled())
            dialog.enabled.setChecked(True)
            dialog._radios["trigger_presave"].setChecked(True)
            dialog.rank.setText("3")
            toolbox_model.set_item_fields(path, dialog.fields())
            dialog.deleteLater()
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual((data["trigger_enabled"], data["trigger"], data["rank"]), (True, "trigger_presave", 3))
            dialog = MacroPropertiesDialog(toolbox_model.scan_toolbox(tmp).items[0])
            dialog.rank.setText("")
            toolbox_model.set_item_fields(path, dialog.fields())
            dialog.deleteLater()
            with open(path, encoding="utf-8") as f:
                self.assertNotIn("rank", json.load(f))


class WindowTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.window = main_window.MainWindow()
        self.toolbox = self.window._toolbox_root
        self.written = []

    def tearDown(self):
        for path in self.written:
            os.remove(path)
        get_global_prefs().set("triggering_macros_enabled", True)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def macro(self, name, code, trigger):
        self.written.append(write_macro(self.toolbox, name, code, trigger_enabled=True, trigger=trigger))
        self.window._refresh_toolbox()

    def open(self, name, text="x\n"):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w") as f:
            f.write(text)
        self.window.open_file(path)
        return path, self.window._editor()

    def test_post_open_and_pre_save(self):
        self.macro("stamp", "komodo.view.selection = 'opened ';", "trigger_postopen")
        path, editor = self.open("a.txt")
        self.assertEqual(editor.current_text(), "opened x\n")
        self.macro("veto", "return true;", "trigger_presave")
        self.assertFalse(self.window._save_editor(editor))
        with open(path) as f:
            self.assertEqual(f.read(), "x\n")
        self.assertEqual(self.window.status_bar.currentMessage(), "Macro interrupted file saving procedure.")
        get_global_prefs().set("triggering_macros_enabled", False)
        self.assertTrue(self.window._save_editor(editor))

    def test_pre_close_can_cancel(self):
        _path, editor = self.open("b.txt")
        self.macro("keep", "return true;", "trigger_preclose")
        self.assertFalse(self.window._close_tab(self.window.tabs.indexOf(editor)))
        self.assertGreaterEqual(self.window.tabs.indexOf(editor), 0)


if __name__ == "__main__":
    unittest.main()
