import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit.editor import STYLE_DEFAULT, CodeEditor, language_for_filename  # noqa: E402
from qtedit.file_associations import suggest_language_for_file  # noqa: E402

_app = QApplication.instance() or QApplication([])


class SuggestTestCase(unittest.TestCase):
    def test_factory_associations(self):
        self.assertEqual(suggest_language_for_file("/x/dosbox.conf"), "Apache")
        self.assertEqual(suggest_language_for_file("RUN.BAT"), "Batch")
        self.assertEqual(suggest_language_for_file("Makefile"), "Makefile")

    def test_longest_compound_extension_wins(self):
        self.assertEqual(suggest_language_for_file("a.django.html"), "Django")
        self.assertEqual(suggest_language_for_file("a.html"), "HTML")

    def test_default_extension_and_extra_associations(self):
        self.assertEqual(suggest_language_for_file("a.haml"), "Haml")
        self.assertEqual(suggest_language_for_file("Dockerfile"), "Docker")

    def test_unknown(self):
        self.assertEqual(suggest_language_for_file("a.nosuchext"), "")


class EditorLanguageTestCase(unittest.TestCase):
    def setUp(self):
        self.editor = CodeEditor()

    def tearDown(self):
        self.editor.deleteLater()
        _app.processEvents()

    def test_conf_is_apache(self):
        self.editor.set_lexer_for_filename("dosbox.conf", "[sdl]\n")
        self.assertEqual(self.editor.language_name(), "Apache")
        self.assertEqual(language_for_filename("dosbox.conf"), "Apache")

    def test_komodo_name_kept_for_renamed_pygments_lexer(self):
        self.editor.set_lexer_for_filename("a.ml", "let x = 1\n")
        self.assertEqual(self.editor.language_name(), "Objective Caml")
        self.assertIsNotNone(self.editor._lexer)

    def test_language_without_lexer_is_unstyled(self):
        self.editor.setText("x = 1\n")
        self.editor.set_lexer_for_filename("a.py", "x = 1\n")
        self.assertNotEqual({self.editor.styleAt(i) for i in range(5)}, {STYLE_DEFAULT})
        self.editor.set_lexer_for_filename("a.mixal", "x = 1\n")  # MMIXAL
        self.assertEqual(self.editor.language_name(), "MMIXAL")
        self.assertEqual({self.editor.styleAt(i) for i in range(5)}, {STYLE_DEFAULT})
