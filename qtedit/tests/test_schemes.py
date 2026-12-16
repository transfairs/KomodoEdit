import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from pyside6_scintilla import colour_to_scintilla  # noqa: E402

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

    def test_edit_and_save(self):
        scheme = schemes.editable("Default")
        self.assertFalse(scheme.writeable)
        with self.assertRaises(PermissionError):
            scheme.save()
        mine = scheme.clone("Mine2")
        self.assertTrue(mine.writeable)
        mine.set("", "comments", "fore", 0x0000FF)
        mine.set("Python", "comments", "bold", 1)
        mine.set("", "default", "size", 15)  # default -> default_fixed
        mine.set_color("caretFore", 0x00FF00)
        mine.set_indicator("linter_error", 1, 0xFF0000, 80, False)
        mine.save()
        loaded = schemes.load("Mine2")
        self.assertEqual(loaded.aspect("", "comments", "fore"), 0x0000FF)
        self.assertEqual(loaded.aspect("Python", "comments", "bold"), 1)
        self.assertEqual(loaded.aspect("Python", "comments", "fore"), 0x0000FF)  # common
        self.assertEqual(loaded.aspect("", "default_fixed", "size"), 15)
        self.assertEqual(loaded.color("caretFore"), 0x00FF00)
        self.assertEqual(loaded.indicator("linter_error"), (1, 0xFF0000, 80, 80, False))
        self.assertEqual(loaded.version, schemes.CURRENT_VERSION)
        self.assertEqual(schemes.load("Default").aspect("", "comments", "fore"),
                         scheme.aspect("", "comments", "fore"))  # untouched
        mine.reset_style("", "comments")
        self.assertEqual(mine.aspect("", "comments", "fore"), mine.default_style()["fore"])
        mine.remove()
        self.assertNotIn("Mine2", schemes.scheme_names())

    def test_name_is_valid(self):
        self.assertTrue(schemes.name_is_valid("My Scheme-2.0"))
        self.assertFalse(schemes.name_is_valid("a/b"))
        self.assertFalse(schemes.name_is_valid(""))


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
            # The scheme keeps Scintilla's 0xBBGGRR; the editor gives QColors.
            self.assertEqual(colour_to_scintilla(self.editor.styleBack(editor_module.STYLE_DEFAULT)),
                             scheme.background)
            self.assertEqual(colour_to_scintilla(self.editor.styleFore(1)), scheme.style("comments")["fore"])
            self.assertEqual(colour_to_scintilla(self.editor.styleBack(1)), scheme.style("comments")["back"])


if __name__ == "__main__":
    unittest.main()
