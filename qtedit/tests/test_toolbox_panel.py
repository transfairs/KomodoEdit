"""The Toolbox widget: filter, gear menu and toolbox2Context."""
import os
import tempfile
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from qtedit.main_window import MainWindow  # noqa: E402
from qtedit.toolbox import model, operations as ops  # noqa: E402
from qtedit.toolbox.tree_model import KIND_ROLE, PATH_ROLE  # noqa: E402

_app = QApplication.instance() or QApplication([])


class ToolboxPanelTestCase(unittest.TestCase):
    def setUp(self):
        self.window = MainWindow(restore=False)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.window._toolbox_root = os.path.join(self.tmp.name, "toolbox")
        os.makedirs(self.root)
        self.folder = ops.create_container(self.root, "Zeta folder")
        self.menu_dir = ops.create_container(self.root, "Custom", ops.MENU)
        self.tool = model.create_item(self.folder, "Alpha snippet", model.SNIPPET, "hi")
        self.url = model.create_item(self.root, "Docs", model.URL, "https://example.com")
        self.window._refresh_toolbox()

    def tearDown(self):
        QApplication.clipboard().clear()
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def index_of(self, path):
        model_ = self.window._toolbox_view.model()

        def find(parent):
            for row in range(model_.rowCount(parent)):
                index = model_.index(row, 0, parent)
                if index.data(PATH_ROLE) == path:
                    return index
                found = find(index)
                if found is not None:
                    return found
            return None
        from PySide6.QtCore import QModelIndex
        return find(QModelIndex())

    def labels(self, index):
        menu = self._menu = QMenu()
        self.window._fill_toolbox_context_menu(menu, index)
        return {a.text(): a for a in menu.actions() if not a.isSeparator()}

    def top_names(self):
        m = self.window._toolbox_view.model()
        return [m.index(r, 0).data() for r in range(m.rowCount())]

    def test_sort_and_filter(self):
        names = self.top_names()
        # Natural: folders first.
        self.assertLess(names.index("Zeta folder"), names.index("Docs"))
        self.window._toolbox_panel.set_sort_direction(ops.SORT_ASCENDING)
        names = self.top_names()
        self.assertLess(names.index("Docs"), names.index("Zeta folder"))
        cog = self.window._toolbox_panel.cog_menu
        self.window._toolbox_panel._fill_cog()
        texts = [a.text() for a in cog.actions()]
        self.assertEqual(texts[:3], ["Sort Natural", "Sort Ascending", "Sort Descending"])
        self.assertTrue(cog.actions()[1].isChecked())
        self.assertIn("New Custom Toolbar", texts)
        self.assertEqual(texts[-1], "Import")

        self.window._toolbox_panel.filter_box.setText("alpha")
        self.window._toolbox_panel._filter_now()
        self.assertEqual(self.top_names(), ["Zeta folder"])
        index = self.index_of(self.tool)
        self.assertIsNotNone(index)
        self.assertTrue(self.window._toolbox_view.isExpanded(index.parent()))

    def test_menus_by_type(self):
        below = self.labels(None)
        self.assertEqual(list(below), ["Add", "Import", "Cut", "Copy", "Paste", "Show in File Manager",
                                       "Save As...", "Rename...", "Reload", "Delete"])
        self.assertFalse(below["Cut"].isEnabled())
        self.assertFalse(below["Delete"].isEnabled())
        snippet = self.labels(self.index_of(self.tool))
        self.assertEqual(list(snippet)[:3], ["Insert Snippet", "Edit Snippet", "Edit Tool (advanced)"])
        self.assertIn("Properties", snippet)
        url = self.labels(self.index_of(self.url))
        self.assertIn("Open URL In Browser", url)
        self.assertIn("Open URL In Tab", url)
        menu = self.labels(self.index_of(self.menu_dir))
        self.assertIn("Export as Zip File...", menu)
        adds = {a.text(): a for a in menu["Add"].menu().actions()}
        self.assertFalse(adds["New Custom Menu"].isEnabled())  # disableIfInMenu
        self.assertTrue(adds["New URL..."].isEnabled())
        folder = self.labels(self.index_of(self.folder))
        self.assertNotIn("Properties", folder)

    def test_new_rename_delete(self):
        path = self.window.toolbox_new(self.root, ops.TOOLBAR, ask_name=lambda _t: "Bar")
        self.assertEqual(ops.container_type(path), ops.TOOLBAR)
        with mock.patch("qtedit.main_window.alert") as alert:
            self.assertIsNone(self.window.toolbox_new(self.menu_dir, ops.MENU, ask_name=lambda _t: "x"))
        alert.assert_called_once()
        new = self.window.toolbox_rename(self.tool, ask=lambda old: "Beta")
        self.assertEqual(model._read_data(new)["name"], "Beta")
        self.assertTrue(self.window.toolbox_delete([new, path], ask=lambda q: "Yes"))
        self.assertFalse(os.path.exists(new))
        self.assertFalse(os.path.exists(path))

    def test_copy_paste(self):
        self.window.toolbox_copy([self.tool], copying=True)
        # The name is taken there: asked for another.
        self.assertEqual(self.window.toolbox_paste(self.folder, ask=lambda value, sel: value),
                         [os.path.join(self.folder, "Alpha snippet_Copy.komodotool")])
        self.window.toolbox_copy([self.tool], copying=False)
        self.assertEqual(self.window.toolbox_paste(self.root), [os.path.join(self.root, "Alpha snippet.komodotool")])
        self.assertFalse(os.path.exists(self.tool))
        self.assertEqual(self.window._toolbox_clipboard()[0], [])

    def test_export_import(self):
        archive = os.path.join(self.tmp.name, "tools")
        self.assertEqual(self.window.toolbox_export_zip([self.folder], ask=lambda: archive), 2)
        self.assertTrue(zipfile.is_zipfile(archive + ".zip"))
        target = ops.create_container(self.root, "Imported")
        self.assertTrue(self.window.toolbox_import(target, "files", ask=lambda: [archive + ".zip"]))
        self.assertTrue(os.path.exists(os.path.join(target, "Zeta_folder", "Alpha snippet.komodotool")))
        with mock.patch("qtedit.main_window.alert") as alert:
            self.assertFalse(self.window.toolbox_import(target, "package", ask=lambda: archive + ".zip"))
        alert.assert_called_once()
        # cmd_toolboxExportPackage
        commands = self.window._komodo_commands()
        self.assertIn("cmd_toolboxExportPackage", commands)

    def test_properties(self):
        index = self.index_of(self.menu_dir)
        self.assertEqual(index.data(KIND_ROLE), ops.MENU)

        class Dialog:
            def __init__(self, kind, name, data, parent=None):
                self.kind, self.data = kind, data

            def exec(self):
                from PySide6.QtWidgets import QDialog
                return QDialog.DialogCode.Accepted

            def fields(self):
                return {"priority": 7, "accesskey": "C"}

            def name(self):
                return "Custom"

            def deleteLater(self):
                pass
        with mock.patch("qtedit.main_window.ToolPropertiesDialog", Dialog):
            self.assertTrue(self.window.toolbox_properties(index))
        self.assertEqual(ops.folder_data(self.menu_dir)["priority"], 7)
        self.assertEqual(ops.folder_data(self.menu_dir)["accesskey"], "C")
