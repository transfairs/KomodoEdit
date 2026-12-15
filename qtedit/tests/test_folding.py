import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import folding, prefs  # noqa: E402
from qtedit.editor import FOLD_MARGIN, CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FoldingTestCase(unittest.TestCase):
    """Fold levels for Pygments-lexed buffers, as Scintilla's LexPython
    and LexCPP set them in Komodo."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._saved = prefs._global_prefs
        prefs._global_prefs = prefs.GlobalPrefSet(os.path.join(self._dir.name, "prefs.json"))
        self.editor = CodeEditor()

    def tearDown(self):
        self.editor.deleteLater()
        _app.processEvents()
        prefs._global_prefs = self._saved
        self._dir.cleanup()

    def levels(self, language, text):
        """Each line as "<depth><H if a fold header>"."""
        self.editor.set_komodo_language(language)
        self.editor.setText(text)
        out = []
        for line in range(self.editor.lineCount()):
            level = self.editor.foldLevel(line)
            out.append(f"{(level & folding.NUMBER_MASK) - folding.BASE}"
                       f"{'H' if level & folding.HEADER else ''}")
        return " ".join(out)

    def test_python_indentation(self):
        # Komodo 12.10's fold points for this file: lines 1, 2, 3, 10, 11.
        text = ("def outer(x):\n    if x:\n        return [\n            1,\n            2,\n"
                "        ]\n    return None\n\n\nclass Thing:\n    def method(self):\n"
                "        pass\n")
        self.assertEqual(self.levels("Python", text), "0H 4H 8H 12 12 8 4 0 0 0H 4H 8 8")

    def test_python_comments_and_quotes(self):
        text = 'def f():\n    """Doc\n    string.\n    """\n    # c\n\n    return 1\n# end\nx = 1\n'
        self.assertEqual(self.levels("Python", text), "0H 4H 5 5 4 4 4 0 0 0")

    def test_braces(self):
        text = ("/* a\n * b */\nfunction f() {\n    // {\n    if (a) {\n        x();\n"
                "    } else {\n        y();\n    }\n}\n")
        self.assertEqual(self.levels("JavaScript", text), "0H 1 0H 1 1H 2 2 2 2 1 0")
        self.assertEqual(self.levels("CSS", "a {\n  color: red;\n}"), "0H 1 1")

    def test_fold_at_else(self):
        # foldSeparateBlockParts: "} else {" heads its own fold, at the
        # level before its "{" (LexCPP's levelMinCurrent).
        text = "if (a) {\n    x();\n} else {\n    y();\n}\n"
        self.assertEqual(self.levels("JavaScript", text), "0H 1 1 1 1 0")
        prefs.get_global_prefs().set("foldSeparateBlockParts", True)
        self.assertEqual(self.levels("JavaScript", text), "0H 1 0H 1 1 0")
        self.assertEqual(self.levels("CSS", "a {\n  color: red;\n}"), "0H 1 1")

    def test_fold_margin_for_foldable_languages(self):
        for language, width in (("Python", 15), ("C++", 15), ("Ruby", 15), ("Text", 0),
                                ("JavaScript", 15), ("Makefile", 0)):
            self.levels(language, "x\n")
            self.assertEqual(self.editor.marginWidthN(FOLD_MARGIN), width, language)
        prefs.get_global_prefs().set("editFoldStyle", "none")
        self.levels("Python", "if x:\n    y\n")
        self.assertEqual(self.editor.marginWidthN(FOLD_MARGIN), 0)


if __name__ == "__main__":
    unittest.main()
