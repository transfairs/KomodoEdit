import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from qtedit import catalogs  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.prefs_dialog import PreferencesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])

URL = "chrome://komodo/content/pref/pref-codeintel.xul"
CIX = """<?xml version="1.0" encoding="UTF-8"?>
<codeintel version="2.0" name="{name}" description="{name} things">
  <file lang="{lang}" path="x"><scope ilk="blob" lang="{lang}" name="{name}"/></file>
</codeintel>
"""


class CatalogsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.user_dir = os.path.join(self.tmp, "apicatalogs")
        patcher = mock.patch.object(catalogs, "user_catalog_dir", return_value=self.user_dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_cix(self, directory, filename, name, lang):
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, filename)
        with open(path, "w") as f:
            f.write(CIX.format(name=name, lang=lang))
        return path


class CatalogFunctionsTestCase(CatalogsTestCase):
    def test_komodo_catalogs_are_listed(self):
        rows = {r["name"]: r for r in catalogs.available_catalogs([catalogs.KOMODO_CATALOG_DIR])}
        self.assertEqual(rows["PyWin32"]["lang"], "Python")
        self.assertEqual(rows["jQuery"]["lang"], "JavaScript")
        self.assertEqual(rows["PyWin32"]["selection"], "PyWin32")

    def test_selections_pref(self):
        prefs = PrefSet()
        self.assertEqual(catalogs.selections(prefs), [])
        prefs.set(catalogs.PREF, "['b', 'a']")
        self.assertEqual(catalogs.selections(prefs), ["b", "a"])
        prefs.set(catalogs.PREF, "garbage(")
        self.assertEqual(catalogs.selections(prefs), [])
        self.assertEqual(catalogs.selection_string(["b", "a"]), "['a', 'b']")

    def test_add_and_remove_only_user_catalogs(self):
        source = self.write_cix(os.path.join(self.tmp, "src"), "mine.cix", "Mine", "Python")
        added, errors = catalogs.add_catalogs([source])
        self.assertEqual((added, errors), ([os.path.join(self.user_dir, "mine.cix")], []))
        self.assertTrue(catalogs.is_removable(added[0]))
        self.assertFalse(catalogs.is_removable(source))
        removed, errors = catalogs.remove_catalogs([added[0], source])
        self.assertEqual(removed, added)
        self.assertEqual(len(errors), 1)
        self.assertTrue(os.path.exists(source))


class CodeIntelPanelTestCase(CatalogsTestCase):
    def setUp(self):
        super().setUp()
        self.prefs = PrefSet()
        self.prefs.set(catalogs.PREF, "['PyWin32']")
        self.dialog = PreferencesDialog(prefs=self.prefs)
        self.addCleanup(self.dialog.deleteLater)
        self.panel = self.dialog.panel(URL)
        self.tree = self.panel.elements["catalogs"]

    def rows(self):
        return {self.tree.topLevelItem(i).text(1): self.tree.topLevelItem(i)
                for i in range(self.tree.topLevelItemCount())}

    def test_lists_catalogs_with_selection(self):
        rows = self.rows()
        self.assertTrue(self.tree.isEnabled())
        self.assertEqual(self.tree.columnCount(), 4)  # the Path column is hidden
        self.assertTrue(self.tree.is_checked(rows["PyWin32"], 0))
        self.assertFalse(self.tree.is_checked(rows["jQuery"], 0))
        self.assertTrue(rows["jQuery"].flags() & Qt.ItemFlag.ItemIsEnabled)
        self.assertFalse(rows["Rails"].flags() & Qt.ItemFlag.ItemIsEnabled)  # no Ruby codeintel
        langs = [self.tree.topLevelItem(i).text(2) for i in range(self.tree.topLevelItemCount())]
        self.assertEqual(langs, sorted(langs))  # (lang, name) order
        self.assertFalse(self.panel.elements["remove-catalog"].isEnabled())
        self.assertTrue(self.panel.elements["add-catalog"].isEnabled())
        self.assertEqual(self.dialog.changes(), {})

    def test_toggle_saves_selection(self):
        self.tree.clearSelection()
        self.rows()["PyWin32"].setSelected(True)
        self.tree.toggle_selected()
        self.assertEqual(self.dialog.changes(), {catalogs.PREF: "[]"})
        self.dialog.accept()
        self.assertEqual(self.prefs.get(catalogs.PREF), "[]")

    def test_add_selects_and_remove_deletes(self):
        source = self.write_cix(os.path.join(self.tmp, "src"), "mine.cix", "Mine", "Python")
        script = self.panel._script
        notified = []
        catalogs.listeners.append(lambda: notified.append(True))
        self.addCleanup(catalogs.listeners.clear)
        with mock.patch("qtedit.prefs_panels.QFileDialog.getOpenFileNames", return_value=([source], "")):
            script.add_catalog()
        mine = self.rows()["Mine"]
        self.assertTrue(self.tree.is_checked(mine, 0))
        self.assertTrue(mine.isSelected())
        self.assertTrue(self.panel.elements["remove-catalog"].isEnabled())
        self.assertEqual(self.dialog.changes(), {catalogs.PREF: "['Mine', 'PyWin32']"})
        with mock.patch("qtedit.prefs_panels.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            script.remove_catalog()
        self.assertNotIn("Mine", self.rows())
        self.assertFalse(os.path.exists(os.path.join(self.user_dir, "mine.cix")))
        self.assertEqual(notified, [True, True])

    def test_header_click_sorts(self):
        self.tree.header().sectionClicked.emit(1)
        names = [self.tree.topLevelItem(i).text(1).lower() for i in range(self.tree.topLevelItemCount())]
        self.assertEqual(names, sorted(names))
        self.tree.header().sectionClicked.emit(1)
        names = [self.tree.topLevelItem(i).text(1).lower() for i in range(self.tree.topLevelItemCount())]
        self.assertEqual(names, sorted(names, reverse=True))


if __name__ == "__main__":
    unittest.main()
