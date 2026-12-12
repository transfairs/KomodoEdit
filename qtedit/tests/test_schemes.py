import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import editor as editor_module, prefs, schemes  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])

KSF = """
Version = 13
Booleans = {'preferFixed': True}
CommonStyles = {'default_fixed': {'back': 0x112233, 'fore': 0xAABBCC, 'face': 'Mono', 'size': 11},
                'comments': {'fore': 0x00FF00, 'italic': 1},
                'linenumbers': {'fore': 0x808080}}
LanguageStyles = {'Python': {'comments': {'fore': 0x0000FF}}}
Colors = {'caretFore': 0x00FFFF}
Indicators = {'find_highlighting': {'style': 7, 'color': 0x123456, 'alpha': 50}}
__import__('os').system('false')
"""


class SchemeFileTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(schemes, "user_scheme_dir", return_value=self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        with open(os.path.join(self.tmp.name, "Mine.ksf"), "w", encoding="utf-8") as f:
            f.write(KSF)

    def test_parse_reads_literals_only(self):
        values = schemes.parse(KSF)
        self.assertEqual(values["Version"], 13)
        self.assertNotIn("__import__", str(values))

    def test_style_resolution(self):
        scheme = schemes.load("Mine")
        self.assertTrue(schemes.is_user_scheme("Mine"))
        self.assertTrue(scheme.is_dark)
        comments = scheme.style("comments")
        self.assertEqual((comments["fore"], comments["back"], comments["italic"]), (0x00FF00, 0x112233, 1))
        self.assertEqual(scheme.style("comments", "Python")["fore"], 0x0000FF)
        self.assertIsNone(scheme.style("linenumbers")["back"])  # bug 71202
        self.assertEqual(scheme.indicator("find_highlighting"), (7, 0x123456, 50, 50, False))

    def test_unknown_name_falls_back_to_default(self):
        self.assertEqual(schemes.load("No Such Scheme").name, "Default")

    def test_menu_order(self):
        order = [(name, user) for name, user, _ in schemes.menu_order()]
        self.assertEqual(order[-1], ("Mine", True))  # after Komodo's own
        darks = [scheme.is_dark for _, user, scheme in schemes.menu_order() if not user]
        self.assertEqual(darks, sorted(darks, reverse=True))

    def test_is_light(self):
        self.assertTrue(schemes.is_light(0xFFFFFF))
        self.assertFalse(schemes.is_light(0x0000FF))
        self.assertEqual(schemes.to_css(0x0000FF), "#ff0000")


class EditorSchemeTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        saved = prefs._global_prefs
        prefs._global_prefs = self.prefs
        self.addCleanup(setattr, prefs, "_global_prefs", saved)
        self.editor = editor_module.CodeEditor()
        self.addCleanup(self.editor.deleteLater)

    def test_pref_change_restyles(self):
        for name in ("Tomorrow_Light", "Monokai"):
            self.prefs.set("editor-scheme", name)
            scheme = schemes.load(name)
            self.assertEqual(self.editor.styleBack(editor_module.STYLE_DEFAULT), scheme.background)
            self.assertEqual(self.editor.styleFore(1), scheme.style("comments")["fore"])
            self.assertEqual(self.editor.styleBack(1), scheme.style("comments")["back"])


if __name__ == "__main__":
    unittest.main()
