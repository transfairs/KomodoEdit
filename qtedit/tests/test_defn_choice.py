import unittest

from PySide6.QtWidgets import QApplication

from qtedit.defn_choice import DefinitionChoiceDialog

_app = QApplication.instance() or QApplication([])


class DefinitionChoiceTestCase(unittest.TestCase):
    def test_rows_and_selection(self):
        defns = [{"name": "f", "ilk": "function", "path": "/a.py", "line": 3},
                 {"name": "f", "ilk": "function", "path": "/b.py", "line": 9}]
        dialog = DefinitionChoiceDialog(defns)
        self.assertEqual(dialog.windowTitle(), "Multiple Possible Definitions")
        self.assertEqual(dialog.tree.topLevelItemCount(), 2)
        self.assertIsNone(dialog.selected())
        dialog.tree.setCurrentItem(dialog.tree.topLevelItem(1))
        self.assertEqual(dialog.selected()["path"], "/b.py")
        dialog.deleteLater()
