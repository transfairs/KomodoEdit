"""Komodo IDE's framework toolboxes in the main window: Import > Django,
Flask, Rails, Drupal, WordPress and Laravel Tools, importing each, an EJS
snippet from the toolbox and as an abbreviation, a debugging userscript
and the Mapped URIs it adds to the open project."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from qtedit import framework_tools, mapped_uris  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402
from qtedit.projects import model as project_model  # noqa: E402
from qtedit.toolbox import model as toolbox_model  # noqa: E402

_app = QApplication.instance() or QApplication([])
ORDER = ["Django", "Flask", "Rails", "Drupal", "WordPress", "Laravel"]


def find(folder, name):
    return next(i for i in toolbox_model.iter_items(toolbox_model.scan_toolbox(folder)) if i.name == name)


class FrameworkToolsWindowTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.main_window import MainWindow
        self.alerts = []
        for target in ("qtedit.dialogs.alert", "qtedit.main_window.alert"):
            patcher = mock.patch(target, side_effect=lambda prefs, prompt, text=None, *a, **k:
                                 self.alerts.append((prompt, text)))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.window = MainWindow(restore=False)
        self.addCleanup(self._close)

    def _close(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def text(self, editor):
        return editor.getText().rstrip("\0")

    def test_import_menu(self):
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        self.window._fill_toolbox_cog_menu(menu)
        import_menu = next(a.menu() for a in menu.actions() if a.menu() and a.text() == "Import")
        actions = [a for a in import_menu.actions() if a.objectName().startswith("toolbox2ContextMenu_import")]
        self.assertEqual([a.objectName() for a in actions],
                         [f"toolbox2ContextMenu_import{name}Tools" for name in ORDER])
        self.assertEqual([a.text() for a in actions], [f"{name} Tools" for name in ORDER])
        # The cog menu's item imports into the standard toolbox (no project open).
        drupal = actions[ORDER.index("Drupal")]
        target = os.path.join(self.window._toolbox_root, "Drupal")
        self.addCleanup(shutil.rmtree, target, True)
        drupal.trigger()
        self.assertEqual(len(list(toolbox_model.iter_items(toolbox_model.scan_toolbox(target)))), 7)

    def test_import_each(self):
        destination = os.path.join(self.tmp, "toolbox")
        for name, _label in framework_tools.FRAMEWORKS:
            with self.subTest(name):
                result = self.window.toolbox_import_framework(name, destination)
                self.assertEqual(result, os.path.join(destination, name))
                self.assertTrue(os.listdir(result))
        self.assertEqual(self.alerts, [])

    def test_ejs_snippet_from_the_toolbox(self):
        editor = self.window.new_file()
        target = self.window.toolbox_import_framework("Flask", os.path.join(self.tmp, "toolbox"))
        self.window._insert_snippet(find(target, "config"))
        text = self.text(editor)
        self.assertTrue(text.startswith("class Config(object):\n"), text)
        self.assertNotIn("<%", text)
        self.assertEqual(self.alerts, [])
        # A broken one says where.
        self.window._insert_snippet(toolbox_model.ToolboxItem(
            name="broken", type=toolbox_model.SNIPPET, value="<% if ( %>",
            data={"treat_as_ejs": "true"}))
        self.assertIn("In snippet: broken", self.alerts[-1][0])
        self.assertEqual(self.text(editor), text)

    def test_ejs_abbreviation(self):
        target = self.window.toolbox_import_framework("Laravel", self.window._toolbox_root)
        self.addCleanup(shutil.rmtree, target, True)
        path = os.path.join(self.tmp, "routes.php")
        with open(path, "w", encoding="utf-8") as f:
            f.write("<?php\ndd")
        self.window.open_file(path)
        editor = self.window._editor()
        self.assertEqual(editor.language_name(), "PHP")
        editor.gotoPos(editor.length())
        self.assertTrue(self.window.expand_abbreviation())
        text = self.text(editor)
        self.assertIn("dd(", text)
        self.assertNotIn("<%", text)
        self.assertNotIn("\ndd\n", text)

    def test_debug_file_without_a_file(self):
        target = self.window.toolbox_import_framework("WordPress", os.path.join(self.tmp, "toolbox"))
        self.window.new_file()
        self.window.run_macro_item(find(target, "Debug File"))
        self.assertIn("Open the PHP file to debug first", self.alerts[-1][0])

    def test_configure_mapped_uri_into_the_project(self):
        project = project_model.create_project(os.path.join(self.tmp, "site.komodoproject"), "site")
        self.window.open_project_path(project.path, skip_recent_open=True)
        target = self.window.toolbox_import_framework("Drupal", os.path.join(self.tmp, "toolbox"))
        webroot = os.path.join(self.tmp, "www")
        os.makedirs(webroot)
        answers = ["Local", "Correct"]
        with mock.patch("qtedit.dialogs.custom_buttons", side_effect=lambda *a, **k: answers.pop(0)), \
                mock.patch("PySide6.QtWidgets.QFileDialog.getExistingDirectory", return_value=webroot), \
                mock.patch("qtedit.dialogs.prompt", return_value="localhost"), \
                mock.patch("qtedit.mapped_uris.add_mapped_uri",
                           side_effect=lambda uri, path, *a, **k: (uri, path, True)) as dialog:
            self.window.run_macro_item(find(target, "Configure Mapped URI"))
        self.assertEqual(answers, [])
        self.assertEqual(dialog.call_args[0][:2], ("http://localhost", mapped_uris.path_to_uri(webroot)))
        pairs = mapped_uris.parse(self.window._project_prefs.get("mappedPaths") or "")
        self.assertIn(("http://localhost", mapped_uris.path_to_uri(webroot)), pairs)
        self.assertNotIn("http://localhost", get_global_prefs().get("mappedPaths") or "")
        # Debug File for a file under it opens the mapped address.
        page = os.path.join(webroot, "index.php")
        with open(page, "w", encoding="utf-8") as f:
            f.write("<?php\n")
        self.window.open_file(page)
        get_global_prefs().set("browser", "/usr/bin/firefox")
        self.addCleanup(get_global_prefs().set, "browser", "")
        with mock.patch("qtedit.preview.open_external") as external:
            self.window.run_macro_item(find(target, "Debug File"))
        external.assert_called_once_with("http://localhost/index.php?XDEBUG_SESSION_START=1", "/usr/bin/firefox")


if __name__ == "__main__":
    unittest.main()
