import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402
from pyside6_scintilla import Scintilla  # noqa: E402

from qtedit import prefs  # noqa: E402
from qtedit.editor import FOLD_MARGIN, LINE_NUMBER_MARGIN, CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])


class EditorPrefsTestCase(unittest.TestCase):
    """koDocumentSettingsManager._apply_*: prefs set up each view and
    reach open views when they change."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._saved = prefs._global_prefs
        prefs._global_prefs = prefs.GlobalPrefSet(os.path.join(self._dir.name, "prefs.json"))
        self.prefs = prefs._global_prefs

    def tearDown(self):
        prefs._global_prefs = self._saved
        self._dir.cleanup()

    def test_komodo_defaults(self):
        editor = CodeEditor()
        self.assertEqual((editor.useTabs(), editor.tabWidth(), editor.indent()), (False, 4, 4))
        self.assertEqual((editor.viewWS(), editor.viewEOL()), (0, False))
        self.assertGreater(editor.marginWidthN(LINE_NUMBER_MARGIN), 0)
        self.assertEqual(editor.indentationGuides(), Scintilla.IndentView.Real)
        self.assertEqual((editor.caretStyle(), editor.caretWidth()), (1, 1))
        self.assertEqual((editor.wrapMode(), editor.edgeMode()), (0, 0))
        self.assertEqual((editor.scrollWidth(), editor.endAtLastLine()), (2000, False))

    def test_changes_reach_open_editors(self):
        editor = CodeEditor()
        self.prefs.set("showWhitespace", True)
        self.prefs.set("showEOL", True)
        self.prefs.set("showLineNumbers", False)
        self.prefs.set("caretWidth", 3)
        self.prefs.set("editUseEdge", True)
        self.prefs.set("editAutoWrapColumn", 100)
        self.prefs.set("editWrapType", 1)
        self.assertEqual((editor.viewWS(), editor.viewEOL()), (1, True))
        self.assertEqual(editor.marginWidthN(LINE_NUMBER_MARGIN), 0)
        self.assertEqual(editor.caretWidth(), 3)
        self.assertEqual((editor.edgeMode(), editor.edgeColumn()), (Scintilla.EdgeVisualStyle.Line, 100))
        self.assertEqual(editor.wrapMode(), 1)
        self.assertEqual(CodeEditor().viewWS(), 1)  # new views too

    def test_fold_style(self):
        editor = CodeEditor()
        editor.set_komodo_language("HTML")
        editor.setText("<html>\n  <body>\n  </body>\n</html>\n")
        self.assertEqual(editor.marginWidthN(FOLD_MARGIN), 15)  # squaretree by default
        self.assertEqual(editor.markerSymbolDefined(Scintilla.MarkerOutline.FolderOpen),
                         Scintilla.MarkerSymbol.BoxMinus)
        self.prefs.set("editFoldStyle", "arrows")
        self.assertEqual(editor.markerSymbolDefined(Scintilla.MarkerOutline.FolderOpen),
                         Scintilla.MarkerSymbol.ArrowDown)
        self.assertEqual(editor.markerSymbolDefined(Scintilla.MarkerOutline.FolderSub),
                         Scintilla.MarkerSymbol.Empty)
        self.prefs.set("editFoldStyle", "none")
        self.assertEqual(editor.marginWidthN(FOLD_MARGIN), 0)
        editor.setText("<p>\n</p>\n")
        self.assertEqual(editor.marginWidthN(FOLD_MARGIN), 0)
        self.assertEqual(CodeEditor().marginWidthN(FOLD_MARGIN), 0)  # no fold levels


if __name__ == "__main__":
    unittest.main()
